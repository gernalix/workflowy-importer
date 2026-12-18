"""Constrained semantic proposals for the weekly and monthly Codex review."""
from __future__ import annotations

import collections
import copy
import re

from .pkm_backup import RecoveryError, digest, encode, index, require
from .pkm_recovery import children_of, links, origin
from .pkm_review import (
    EVENT, OWNER, PROTECTED_LAYOUTS, RISK, backlink_views, managed_reference, routing_origins,
    text, validate_roots,
)
from .pkm_sandbox import DAY, Draft, ancestry, revision, transition

PRIVATE = re.compile(
    r"(?i)(?:\b(?:password|passwd|bearer|secret|pin|iban|codice fiscale|cpr|"
    r"credit card|carta di credito|seed phrase|private key|diagnosi|referto|"
    r"cartella clinica|terapia|prescrizione|farmaco)\b|\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b|"
    r"\b\d{6,}\b|\b\d{6}-\d{4}\b|https?://|\b(?:sk-|ghp_|github_pat_)\S+)"
)
LABEL = re.compile(r"[\wÀ-ÿ][\wÀ-ÿ '’\-]{2,49}", re.UNICODE)
KINDS = {"duplicate", "link", "archive", "route", "group", "merge", "retire", "topic_group"}
WEEK = {"duplicate", "link", "archive", "route"}
MONTH = {"group", "merge", "retire", "topic_group"}
ADDRESS = re.compile(r"""(?i)(?:https?://|workflowy://)[^\s<>"']+""")


def redacted(value):
    return ADDRESS.sub("[link]", value or "")


def visible(value):
    return redacted(text({"name": value or ""}))


def loose_linked_topics(by, kids, roots, files):
    """Recognize topic branches created in the loose Notes root.

    The only descendants may be verified automatic backlink containers and
    their mirrors. Moving the canonical topic preserves its UUID and every
    backlink. An ordinary user-authored subtree is deliberately excluded.
    """
    automatic = backlink_views(by, kids)
    protected = set(roots.values()) | set(files)
    result = set()
    for k, row in by.items():
        parent = row["parent_id"]
        if (k in protected or parent is None or parent in protected
                or parent not in by or by[parent]["parent_id"] is not None
                or text(by[parent]).casefold() not in {"notes", "note", "appunti"}
                or origin(row) != k or row.get("note") or row["completed"]
                or row["data"].get("mirror") or not text(row)):
            continue
        containers = kids.get(k, ())
        if not any(kids.get(c["id"]) for c in containers):
            continue
        if all(c["id"] not in protected and not c["name"] and not c.get("note")
               and not c["completed"] and origin(c) == c["id"] and not c["data"].get("mirror")
               and c["data"]["layoutMode"] == "bullets"
               and all(n["id"] in automatic and n["id"] not in protected
                       for n in kids.get(c["id"], ()))
               for c in containers):
            result.add(k)
    return result


def candidates(rows, roots, at, files, managed):
    by = index(rows)
    validate_roots(by, roots)
    kids = children_of(rows)
    incoming = {handle for n in rows for handle in links(n)}
    origins = {origin(n) for n in rows if origin(n) != n["id"]}
    routing = routing_origins(by, kids)
    loose_topics = loose_linked_topics(by, kids, roots, files)
    linked_topics = set()
    owned = managed.get("categories", {})
    labels = {}
    leaves = set()
    categories = set()
    direct_days = set()
    root_ids = set(roots.values())
    data = {}
    route_only = set()
    blocked = set(files)
    for k, n in by.items():
        raw = (n.get("name") or "") + " " + (n.get("note") or "")
        scrubbed = redacted(raw)
        if (RISK.search(scrubbed) or PRIVATE.search(scrubbed) or OWNER.search(raw)
                or n["data"]["layoutMode"] in PROTECTED_LAYOUTS):
            blocked.add(k)
    for k, n in by.items():
        path = ancestry(by, k)
        if k in root_ids or path[0] == roots["archive"] or any(a in blocked for a in path):
            continue
        if not text(n) or origin(n) != k:
            continue
        if k not in loose_topics and (k not in routing or k[-12:] in incoming):
            continue
        if n.get("modifiedAt") is None or n["modifiedAt"] > at - 900:
            continue
        if len(path) >= 2 and path[0] == roots["calendar"]:
            depth = next((i for i in (1, 3) if len(path) > i
                          and by[path[i]]["name"].strip().startswith("<time ")), None)
            if depth is None or len(path) != depth + 2:
                continue
            direct_days.add(k)
        if k in loose_topics:
            linked_topics.add(k)
        elif k in owned and n["parent_id"] == roots["reference"] and n["name"] == owned[k] and not n["note"] and not n["completed"]:
            categories.add(k)
        elif not kids.get(k) and n["data"]["layoutMode"] in {"bullets", "todo", "h1", "h2", "h3"}:
            leaves.add(k)
            raw = (n.get("name") or "") + " " + (n.get("note") or "")
            if k in origins or n["data"].get("mirror") or ADDRESS.search(raw):
                route_only.add(k)
        else:
            continue
        # Long material stays local. Truncation could hide material differences.
        name = visible(n["name"])
        note = visible(n.get("note"))
        if len(name) + len(note) > 1600:
            leaves.discard(k)
            categories.discard(k)
            linked_topics.discard(k)
            continue
        data[k] = (name, note)
    cats = categories
    all_ids = sorted(leaves | cats | linked_topics)
    aliases = {key: f"n{i}" for i, key in enumerate(all_ids, 1)}
    aliases.update({key: label for label, key in roots.items()})
    for key in all_ids:
        n = by[key]
        path = ancestry(by, key)
        parent = n["parent_id"]
        # Opaque parent grouping preserves duplicate context without disclosing UUIDs.
        parent_alias = aliases.get(parent, "p" + digest(encode(parent))[:12])
        label, note = data[key]
        labels[key] = {"id": aliases[key], "parent": parent_alias,
                       "area": next((r for r, ident in roots.items() if ident == path[0]), "top"),
                       "title": label, "note": note, "category": key in cats,
                       "child_count": len(kids.get(key, ())), "completed": n["completed"],
                       "old_completed": bool(n.get("completedAt") and n["completedAt"] <= at - 90*DAY),
                       "created_minute": n.get("createdAt", 0) // 60,
                       "calendar_entry": key in direct_days, "route_only": key in route_only,
                       "linked_topic": key in linked_topics}
    return by, kids, leaves, cats, direct_days, aliases, labels


def readonly_context(rows, roots, files, actionable):
    """Provide safe structural context even when a row is linked or mirrored."""
    by = index(rows)
    kids = children_of(rows)
    root_ids = set(roots.values())
    context = []
    for k, n in by.items():
        path = ancestry(by, k)
        if k in root_ids or k in actionable or origin(n) != k or path[0] == roots["archive"]:
            continue
        if set(path) & set(files):
            continue
        # Strip addresses before evaluating safe, read-only display text. A secret or
        # sensitive term anywhere in the ancestor path still excludes the row.
        safe = True
        title = ""
        for a in path:
            row = by[a]
            raw = (row["name"] or "") + " " + (row.get("note") or "")
            stripped = re.sub(r"https?://[^\s<>]+", "[link]", raw)
            if (PRIVATE.search(stripped) or RISK.search(stripped) or OWNER.search(stripped)
                    or row["data"]["layoutMode"] in PROTECTED_LAYOUTS):
                safe = False
                break
            if a == k:
                title = re.sub(r"https?://[^\s<>]+", "[link]", text(row))
        if not safe or not title or len(title) > 400:
            continue
        context.append({"area": next((r for r, ident in roots.items() if ident == path[0]), "top"),
                        "depth": len(path), "title": title, "children": len(kids.get(k, ())),
                        "mirrored": bool(n["data"].get("mirror", {}).get("mirror_ids"))})
    return context


def payloads(rows, roots, at, files, managed, periods):
    _, _, _, _, _, aliases, labels = candidates(rows, roots, at, files, managed)
    # Keep siblings together where possible, and bound each request including notes.
    records = sorted(labels.values(), key=lambda n: (not n["category"], n["parent"], n["id"]))
    batch = []
    size = 0
    result = []
    for record in records:
        n = len(encode(record))
        if batch and (len(batch) >= 90 or size + n > 45000):
            result.append({"periods": sorted(periods), "items": batch})
            batch, size = [], 0
        batch.append(record)
        size += n
    result.append({"periods": sorted(periods), "items": batch})
    # Read-only context has no mutable IDs. Bound its size independently of actionable material.
    context = readonly_context(rows, roots, files, labels)
    for i in range(0, len(context), 80):
        chunk = context[i:i+80]
        if i // 80 < len(result):
            result[i//80]["readonly_context"] = chunk
        else:
            result.append({"periods": sorted(periods), "items": [], "readonly_context": chunk})
    return result, {alias: key for key, alias in aliases.items()}


def consolidate(rows, roots, at, files, managed, daily, proposal, *, limit=10):
    """Apply validated model decisions to the same reversible local Draft."""
    require(0 <= at - proposal["at"] <= 900, "Codex proposal clock is stale")
    by, kids, leaves, cats, day_entries, aliases, labels = candidates(
        rows, roots, proposal["at"], files, managed)
    require(proposal["base"] == revision(by), "Codex proposal is stale")
    lookup = {alias: key for key, alias in aliases.items()}
    periods = set(proposal["periods"])
    require(periods <= {"week", "month"} and periods, "Wrong Codex periods")
    start = index(transition(rows, daily))
    draft = Draft(list(start.values()), at, files=files)
    draft.base = daily["base"]
    draft.changes = copy.deepcopy(daily["changes"])
    used = {c["id"] for c in daily["changes"]}
    reasons = collections.Counter(daily["reasons"])
    own = copy.deepcopy(managed)
    rejected = 0
    accepted = 0
    deferred = set()

    def bucket(d):
        key = own.get("quarantine")
        if key in d.by:
            require(d.by[key]["parent_id"] == roots["archive"] and d.by[key]["name"] == "Quarantena"
                    and origin(d.by[key]) == key and not d.by[key]["completed"] and key not in files,
                    "Unknown quarantine")
            return key
        require(not any(n["parent_id"] == roots["archive"] and text(n) == "Quarantena"
                        for n in d.by.values()), "Unowned quarantine")
        return d.create(roots["archive"], "Quarantena")

    def leaf(key, *, routing=False):
        require(key in leaves and key not in used and key in draft.by
                and draft.by[key] == by[key], "Protected or changed leaf")
        require(routing or not labels[key]["route_only"], "Linked item is route-only")

    def category(key):
        require(key in cats and key not in used and draft.by[key] == by[key], "Unowned or changed category")

    def topic(key):
        require(key in labels and labels[key]["linked_topic"] and key not in used
                and draft.by[key] == by[key], "Protected or changed linked topic")
        require(key in loose_linked_topics(draft.by, children_of(draft.by.values()), roots, files),
                "Linked topic structure differs")

    for op in proposal["operations"]:
        d = copy.deepcopy(draft)
        try:
            require(set(op) == {"kind", "source", "target", "items", "label"}, "Malformed model operation")
            kind = op["kind"]
            require((kind in WEEK and "week" in periods) or (kind in MONTH and "month" in periods),
                    "Operation outside period")
            src, dst = lookup.get(op["source"]), lookup.get(op["target"])
            members = [lookup.get(k) for k in op["items"]]
            require(len(set(members)) == len(members), "Repeated member")
            if kind == "duplicate":
                leaf(src); leaf(dst)
                a, b = by[src], by[dst]
                require(src != dst and a["parent_id"] == b["parent_id"]
                        and a["completed"] == b["completed"] and a["data"] == b["data"]
                        and not a.get("note") and not b.get("note")
                        and abs(a["createdAt"] - b["createdAt"]) <= 600
                        and not EVENT.search(a["name"] + b["name"])
                        and not any(t in a["name"] + b["name"] for t in ("<", ">", "#", "@", "?", "\n")),
                        "Different context or protected duplicate")
                # Numeric differences are a common false positive; protect them independently.
                num = re.compile(r"\b(?:\d+|uno|una|due|tre|quattro|cinque|sei|sette|otto|nove|dieci)\b", re.I)
                require(num.findall(text(a).lower()) == num.findall(text(b).lower()), "Different quantities")
                target = bucket(d)
                d.move(src, target, quarantine=True)
                d.changes[-1]["detail"].update(canonical=dst, expected=digest(encode(d.by[dst])))
            elif kind == "link":
                leaf(src); leaf(dst)
                require(src != dst and by[src]["parent_id"] in {roots["active"], roots["reference"]}
                        and by[dst]["parent_id"] in {roots["active"], roots["reference"]}
                        and not list(links(by[src])) and not by[src]["completed"], "Unsafe backlink")
                managed_reference(d, src, dst)
            elif kind == "archive":
                leaf(src)
                n = by[src]
                require(n["parent_id"] == roots["active"] and n["completed"]
                        and n["completedAt"] <= at - 90*DAY, "Activity not long closed")
                d.move(src, roots["archive"])
            elif kind == "route":
                leaf(src, routing=True)
                require(dst in {roots["active"], roots["reference"]} and not by[src]["completed"],
                        "Invalid destination")
                if src in day_entries:
                    d.mirror(src, dst)
                else:
                    require(by[src]["parent_id"] in {None, roots["inbox"]}, "Preserve current context")
                    d.move(src, dst)
            elif kind == "topic_group":
                require(1 <= len(members) <= 8, "No linked topics")
                for k in members:
                    topic(k)
                if dst == roots["reference"]:
                    require(LABEL.fullmatch(op["label"]) and not PRIVATE.search(op["label"])
                            and not RISK.search(op["label"]) and not OWNER.search(op["label"])
                            and all(text(by[k]).casefold() != op["label"].casefold() for k in members),
                            "Invalid or redundant topic category")
                    # Reuse a matching owner-managed category, including one created
                    # earlier in the current transaction. Never duplicate its title.
                    matching = [n for n in d.by.values() if n["parent_id"] == roots["reference"]
                                and text(n).casefold() == op["label"].casefold()]
                    if matching:
                        require(len(matching) == 1, "Ambiguous topic category")
                        target = matching[0]["id"]
                        existing = own.get("categories", {}).get(target)
                        created = any(c["kind"] == "create" and c["id"] == target
                                      and c["detail"].get("managed_category") for c in d.changes)
                        require(existing == matching[0]["name"] or created,
                                "Unowned topic category")
                        n = d.by[target]
                        require(origin(n) == target and not n["completed"] and not n.get("note")
                                and target not in files, "Protected topic category")
                    else:
                        target = d.create(roots["reference"], op["label"])
                        d.changes[-1]["detail"]["managed_category"] = True
                else:
                    category(dst)
                    target = dst
                for k in members:
                    d.move(k, target)
            elif kind == "group":
                require(4 <= len(members) <= 8 and LABEL.fullmatch(op["label"])
                        and not PRIVATE.search(op["label"]) and not RISK.search(op["label"])
                        and not OWNER.search(op["label"]), "Invalid category")
                for k in members:
                    leaf(k)
                    require(by[k]["parent_id"] == roots["reference"] and not by[k]["completed"],
                            "Category member is not a loose reference")
                require(not any(n["parent_id"] == roots["reference"]
                                and text(n).casefold() == op["label"].casefold() for n in d.by.values()),
                        "Existing category")
                target = d.create(roots["reference"], op["label"])
                d.changes[-1]["detail"]["managed_category"] = True
                for k in members:
                    d.move(k, target)
            elif kind == "merge":
                category(src); category(dst)
                require(src != dst, "Same category")
                children = [n["id"] for n in kids.get(src, ())]
                require(children and set(children) == set(members), "Incomplete category merge")
                for k in children:
                    leaf(k)
                    d.move(k, dst)
                target = bucket(d)
                d.move(src, target, quarantine=True)
            elif kind == "retire":
                category(src)
                require(not kids.get(src) and by[src]["modifiedAt"] <= at - 90*DAY,
                        "Category is not empty and old")
                target = bucket(d)
                d.move(src, target, quarantine=True)
            added = d.changes[len(draft.changes):]
            require(added, "No effective change")
            if len(d.changes) > limit + 2:
                deferred.add("week" if kind in WEEK else "month")
                continue
            d.plan()
        except (RecoveryError, KeyError, TypeError, ValueError):
            rejected += 1
            continue
        for c in added:
            if c["kind"] == "create" and c["after"]["name"] == "Quarantena":
                own["quarantine"] = c["id"]
        used.update(c["id"] for c in added)
        if kind in {"duplicate", "link"}:
            used.add(dst)
        draft = d
        reasons["codex_" + kind] += 1
        accepted += 1
    plan = draft.plan()
    plan.update(reasons=dict(reasons), deferred=daily["deferred"],
                codex={"accepted": accepted, "rejected": rejected, "calls": proposal["calls"],
                       "periods": sorted(periods), "deferred_periods": sorted(deferred)})
    return plan
