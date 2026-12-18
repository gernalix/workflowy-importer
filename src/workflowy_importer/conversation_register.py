"""Private, forward-only conversation metadata projection into the calendar."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time
from html import escape, unescape
import json
from pathlib import Path
import re
import sqlite3
from uuid import UUID
from zoneinfo import ZoneInfo

from .api import WorkflowyClient
from .cache import connect, refresh_cache
from .credentials import load_api_key
from .writer import writer

CUTOFF = date(2026, 12, 18)
MARKER = "conversation-register:v1:"
ZONE = ZoneInfo("Europe/Copenhagen")
DAY = re.compile(r'^<time\s+startYear="(\d{4})"\s+startMonth="(\d{1,2})"\s+startDay="(\d{1,2})">')
NAMESPACE = "conversation-register.v1"
EMBEDDED_URL = re.compile(r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.)[^\s]+")


@dataclass(frozen=True)
class Conversation:
    source: str
    id: str
    day: date
    title: str

    @property
    def key(self):
        return f"{self.source}:{self.id}"

    @property
    def url(self):
        return ("https://chatgpt.com/c/" if self.source == "chatgpt" else "codex://threads/") + self.id

    @property
    def label(self):
        # Workflowy auto-links URLs even inside an existing anchor, which
        # can split the conversation link. Keep the descriptive title while
        # replacing embedded addresses with a non-link label.
        title = EMBEDDED_URL.sub("[link]", self.title)
        return f'<a href="{self.url}">{escape(title)}</a>'

    @property
    def note(self):
        return MARKER + self.key


def read_only(path):
    return sqlite3.connect(Path(path).expanduser().resolve().as_uri() + "?mode=ro", uri=True)


def canonical_id(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        return None


def local_day(value):
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(ZONE).date() if stamp.tzinfo else None
    except (ValueError, TypeError):
        return None



def codex_named_threads(path):
    names = {}
    if not path.is_file():
        return names
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                # The producer may be appending the final line.
                continue
            if not isinstance(entry, dict):
                continue
            ident = canonical_id(entry.get("id"))
            name = entry.get("thread_name")
            if ident and isinstance(name, str) and name.strip():
                names[ident] = " ".join(name.split())
    return names


def collect(history, state):
    results = {}
    cutoff = datetime.combine(CUTOFF, time.min, tzinfo=ZONE)
    # All indexed messages, not just recent messages: reopening a pre-cutoff
    # conversation must not turn it into a new one.
    with closing(read_only(history)) as db:
        rows = db.execute("""
            WITH firsts AS (
                SELECT conversation_id, min(created_at) AS first_at
                FROM prompts WHERE source='chatgpt' AND conversation_id IS NOT NULL
                  AND created_at IS NOT NULL GROUP BY conversation_id
            )
            SELECT f.conversation_id, f.first_at,
                   (SELECT title FROM prompts p WHERE p.source='chatgpt'
                    AND p.conversation_id=f.conversation_id AND trim(coalesce(title,''))<>''
                    ORDER BY updated_at DESC, created_at DESC LIMIT 1)
            FROM firsts f WHERE f.first_at>=?
            """, (cutoff.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S"),))
        for ident, created, title in rows:
            key, day = canonical_id(ident), local_day(created)
            if key and day and CUTOFF <= day <= datetime.now(ZONE).date() and title and title.strip():
                item = Conversation("chatgpt", key, day, " ".join(title.split()))
                results[item.key] = item
    # 'title' is often the entire first user message, not the UI name.
    # The session index mirrors the native display name and is a fallback
    # only; a blank not-yet-named thread never exposes the prompt.
    index = codex_named_threads(Path(state).expanduser().with_name("session_index.jsonl"))
    with closing(read_only(state)) as db:
        rows = db.execute("""
            SELECT id, coalesce(created_at_ms, created_at*1000), name,
                   trim(coalesce(title,''))<>''
            FROM threads WHERE coalesce(created_at_ms,created_at*1000)>=?
              AND attached_thread_parent_id IS NULL
            """, (int(cutoff.timestamp()*1000),))
        for ident, millis, name, started in rows:
            key = canonical_id(ident)
            day = datetime.fromtimestamp(millis/1000, ZONE).date()
            named = " ".join((name or "").split()) or index.get(key, "")
            if key and CUTOFF <= day <= datetime.now(ZONE).date() and (named or started):
                item = Conversation("codex", key, day, named or "Conversazione Codex (titolo in attesa)")
                results[item.key] = item
    return sorted(results.values(), key=lambda c: (c.day, c.source, c.id))


def parsed_day(node):
    match = DAY.match(str(node.get("name") or ""))
    if match:
        try:
            return date(*map(int, match.groups()))
        except ValueError:
            pass
    return None


def day_parent(nodes, root, day):
    by = {str(n["id"]): n for n in nodes}
    if root not in by or by[root].get("parent_id") is not None:
        raise ValueError("Calendar binding unavailable or moved")
    matches = []
    for node in nodes:
        if parsed_day(node) != day:
            continue
        parent = node.get("parent_id")
        if parent == root:
            matches.append(str(node["id"]))
        elif parent in by:
            grand = by[parent].get("parent_id")
            if grand in by and by[grand].get("parent_id") == root:
                matches.append(str(node["id"]))
    if len(matches) > 1:
        raise ValueError("Ambiguous calendar date")
    return matches[0] if matches else None


def matching(nodes, note):
    return [n for n in nodes if unescape(str(n.get("note") or "")) == note]


def _mapping(db, key):
    return db.execute("SELECT node_id,metadata_json FROM mappings WHERE namespace=? AND external_key=?",
                      (NAMESPACE, key)).fetchone()


def _record(db, key, node, name):
    with db:
        db.execute("""INSERT INTO mappings(namespace,external_key,node_id,metadata_json)
                    VALUES(?,?,?,?) ON CONFLICT(namespace,external_key) DO UPDATE SET
                    node_id=excluded.node_id,metadata_json=excluded.metadata_json""",
                   (NAMESPACE, key, node, json.dumps({"name": name})))


def same_name(left, right):
    # The API canonicalizes HTML entities (e.g. quotes and apostrophes).
    # Decode once and require exact remainder, including the complete href.
    return unescape(str(left or "")) == unescape(str(right or ""))


def pending_autolink(prior, actual, wanted):
    if not prior or prior[0] != "pending":
        return False
    previous = json.loads(prior[1])["name"]
    match = re.fullmatch(r'<a href="([^"]+)">(.*)</a>', previous, re.S)
    return bool(match and EMBEDDED_URL.search(unescape(match[2]))
                and f'href="{match[1]}"' in actual
                and f'href="{match[1]}"' in wanted)


def ensure(client, db, nodes, key, parent, name, note, apply, counts):
    hits = matching(nodes, note)
    prior = _mapping(db, key)
    if len(hits) > 1:
        raise ValueError("Duplicate managed marker")
    if hits:
        existing = hits[0]
        ident = str(existing["id"])
        if prior and prior[0] not in ("pending", ident):
            raise ValueError("Managed node identity changed")
        if existing.get("parent_id") != parent:
            raise ValueError("Managed node moved; refusing to move or duplicate")
        actual = str(existing.get("name") or "")
        if not same_name(actual, name):
            if (not prior or not same_name(json.loads(prior[1])["name"], actual)) and not pending_autolink(prior, actual, name):
                raise ValueError("Managed name edited outside the register")
            counts["update"] += 1
            if apply:
                before = client.get_node(ident)
                if (before.get("parent_id") != parent or before.get("note") != note
                        or not same_name(before.get("name"), actual)):
                    raise ValueError("Managed node changed before update")
                client.update_node(ident, name=name)
                observed = client.get_node(ident)
                if not same_name(observed.get("name"), name) or observed.get("note") != note:
                    raise ValueError("Update readback mismatch")
        if apply:
            _record(db, key, ident, name)
        return ident
    if prior:
        # A previous create may have succeeded. Never blindly replay it, or
        # recreate a deliberately removed node.
        raise ValueError("Managed node missing or create outcome uncertain")
    counts["create"] += 1
    if not apply:
        return None
    # Check the immediate parent immediately before create; the initial
    # export detects moved/duplicate markers across the rest of the outline.
    if matching(client.list_nodes(parent), note):
        raise ValueError("Concurrent managed create")
    _record(db, key, "pending", name)
    ident = client.create_node(parent, name, note=note)
    observed = client.get_node(ident)
    if (observed.get("parent_id") != parent or not same_name(observed.get("name"), name)
            or observed.get("note") != note):
        raise ValueError("Create readback mismatch")
    _record(db, key, ident, name)
    nodes.append({**observed, "id": ident})
    return ident


def native_day(client, db, nodes, root, day, apply, counts):
    key = f"calendar-date:{day}"
    parent = day_parent(nodes, root, day)
    prior = _mapping(db, key)
    if parent:
        if prior and prior[0] not in ("pending", parent):
            raise ValueError("Calendar identity changed")
        if apply and prior:
            _record(db, key, parent, "")
        return parent
    if prior:
        raise ValueError("Calendar creation outcome uncertain")
    counts["create"] += 1
    if not apply:
        return None
    # Match the verified native direct Calendar/day format, without adding an
    # ownership note to the date itself (it may contain other user content).
    label = (f'<time startYear="{day.year}" startMonth="{day.month}" '
             f'startDay="{day.day}">{day:%a, %b} {day.day}, {day.year}</time>')
    if any(parsed_day(n) == day for n in client.list_nodes(root)):
        raise ValueError("Concurrent calendar create")
    _record(db, key, "pending", "")
    ident = client.create_node(root, label)
    observed = client.get_node(ident)
    if observed.get("parent_id") != root or parsed_day(observed) != day:
        raise ValueError("Native date readback mismatch")
    _record(db, key, ident, "")
    nodes.append({**observed, "id": ident})
    return ident


def project(client, db, items, root, *, apply=False):
    counts = {"create": 0, "update": 0, "deferred": 0, "conversations": len(items)}
    sections = {}
    with writer():
        nodes = client.export_nodes()
        if apply and items:
            refresh_cache(db, nodes)  # Existing private cache snapshot before any mutation.
        for item in items:
            if item.day < CUTOFF or item.day > datetime.now(ZONE).date():
                continue
            if item.day not in sections:
                parent = native_day(client, db, nodes, root, item.day, apply, counts)
                if parent is None:
                    counts["create"] += 1
                    sections[item.day] = None
                else:
                    sections[item.day] = ensure(
                        client, db, nodes, f"day:{item.day}", parent,
                        "Conversazioni AI", MARKER + f"day:{item.day}", apply, counts)
            section = sections[item.day]
            if section is None:
                counts["create"] += 1
                continue
            ensure(client, db, nodes, item.key, section, item.label, item.note, apply, counts)
        if apply and (counts["create"] or counts["update"]):
            refresh_cache(db, client.export_nodes(), keep_snapshot=False)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=Path.home()/".local/share/prompt-history/prompt_history.sqlite")
    parser.add_argument("--state", type=Path, default=Path.home()/".codex/state_5.sqlite")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        root = json.loads(args.bindings.read_text())["calendar"]
        rows = collect(args.history, args.state)
        with closing(connect(args.cache)) as db, WorkflowyClient(load_api_key()) as client:
            print(json.dumps(project(client, db, rows, root, apply=args.apply)))
    except Exception as exc:
        # Never log identifiers, titles, remote payloads or credentials.
        print("conversation-register blocked: " + type(exc).__name__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
