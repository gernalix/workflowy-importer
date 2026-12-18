"""Conservative semantic proposals for an isolated Draft. No online actions."""
from __future__ import annotations

import collections
import html
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .links import workflowy_url
from .pkm_backup import digest, encode, index, require
from .pkm_recovery import children_of, links, origin
from .pkm_sandbox import DAY, Draft, ancestry, transition

ACTION = re.compile(r"^(?:devo |ricordami di |da fare\b|to ?do\b|in attesa di |aspetto (?:la |una )?"
                    r"risposta|mi devono |prenotare |richiamare |contattare |i need to |waiting for )", re.I)
EXPLICIT_TASK = re.compile(r"^(?:(?:devo |ricordami di )[a-zàèéìòù]+(?:are|ere|ire)\b|"
                           r"in attesa di |da fare[: ]|to ?do[: ]|i need to |waiting for )", re.I)
PENDING = re.compile(r"(?:^|[,.!;]\s*|\s+e\s+)(?:mi devono (?:ancora )?\w+|"
                     r"(?:sto )?aspett(?:o|ando) (?:ancora )?(?:una |la |il |un )?"
                     r"(?:risposta|conferma|consegna|rimborso|preventivo)|"
                     r"(?:sono )?in attesa di |(?:mi )?resta da |devo ancora )", re.I)
ERRAND = re.compile(r"^(?:comprare|pagare|inviare|ritirare|rinnovare|chiamare|consegnare|"
                    r"ordinare|acquistare|restituire|prenotare)\s+", re.I)
UNCERTAIN = re.compile(r"\?|^(?:devo (?:dire|ammettere|riconoscere) che|come si sta\b)", re.I)
EVENT = re.compile(r"\b(?:\d{1,2}:\d{2}|\d{2}[./-]\d{2}|\d+\s*(?:mg|cm|kg))\b", re.I)
REFERENCE_KINDS = {
    "howto": re.compile(r"^(?:procedura|guida|istruzioni|how to)\b", re.I),
    "decision": re.compile(r"^(?:ho (?:scelto|deciso)|decisione)\b", re.I),
    "source": re.compile(r"^risorsa\b", re.I),
}
EXPLICIT_REFERENCE = re.compile(
    r"^(?:(?:guida|procedura|istruzioni) (?:per|di|a|al|alla|su|sul|sulla)\b|"
    r"(?:guida|procedura|istruzioni|risorsa|decisione)\s*[:–-]|ho deciso di |how to )", re.I)
REFERENCE = re.compile(r"^(?:come (?:fare|si |configurare|usare|ripristinare)|procedura\b|guida\b|"
                       r"ho (?:scelto|deciso) |decisione\b|how to |istruzioni\b|risorsa\b)", re.I)
OWNER = re.compile(r"\b(?:personalhub|github|gitlab|git|megavault|conversation-register)\b", re.I)
RISK = re.compile(r"(?:\b(?:password|token|segreto|credenzial\w*|otp|api[_ -]?key)\b|"
                  r"\bRUN:|https?://\S+[?&]\S+=|[\w.-]+@[\w.-]+\.\w+|<mention\b)", re.I)
PROTECTED_LAYOUTS = {"code-block", "board", "divider", "quote-block"}
ROOTS = {"inbox", "calendar", "active", "reference", "archive"}
TOPICS = {"howto": "Procedure", "decision": "Decisioni", "source": "Fonti"}


def clocks(epoch, tz):
    day = datetime.fromtimestamp(epoch, ZoneInfo(tz)).date()
    return {"day": day.isoformat(), "week": day.strftime("%G-W%V"), "month": day.strftime("%Y-%m")}


def changes(rows, previous, epoch, tz):
    now = clocks(epoch, tz)
    require(not previous or epoch >= previous["at"], "Clock moved backwards")
    due = {k for k in now if previous.get("clock", {}).get(k) != now[k]}
    before = previous.get("hashes", {})
    hashes = {n["id"]: digest(encode(n)) for n in rows}
    touched = {k for k in hashes if hashes[k] != before.get(k)}
    touched.update(set(previous.get("deferred", ())) & hashes.keys())
    return due, touched, set(before) - hashes.keys(), {"clock": now, "hashes": hashes, "at": epoch}


def validate_roots(by, roots):
    require(set(roots) == ROOTS and len(set(roots.values())) == len(ROOTS),
            "Need five pinned locations")
    require(all(i in by and by[i]["parent_id"] is None and origin(by[i]) == i
                and not by[i]["completed"] for i in roots.values()), "Missing or moved root")


def text(row):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", row["name"] or "")).split())


def backlink_views(by, kids):
    """Recognize backlink locations by a blank container and a verified forward link.

    Workflowy exposes its automatic backlink rows as mirrors. Matching the entire
    container protects against treating an arbitrary user-created mirror as an
    automatic backlink. These locations are never themselves modified.
    """
    result = set()
    for parent, members in kids.items():
        if parent is None or parent not in by or not members:
            continue
        container = by[parent]
        target = container["parent_id"]
        if (target is None or target not in by or origin(by[target]) != target
                or not text(by[target]) or container["name"] or container.get("note")
                or container["completed"] or origin(container) != parent
                or container["data"].get("mirror")
                or container["data"]["layoutMode"] != "bullets"):
            continue
        sources = [origin(n) for n in members]
        if len(set(sources)) != len(sources):
            continue
        if all(source in by and source != member["id"] and source != target
               and not kids.get(member["id"]) and target[-12:] in set(links(by[source]))
               for member, source in zip(members, sources, strict=True)):
            result.update(member["id"] for member in members)
    return result


def routing_origins(by, kids):
    """Allow an original with only verified backlink views to acquire a managed view."""
    automatic = backlink_views(by, kids)
    views = collections.defaultdict(set)
    for k, row in by.items():
        source = origin(row)
        if source is not None and source != k:
            views[source].add(k)
    result = set()
    for k, row in by.items():
        if origin(row) != k:
            continue
        info = row["data"].get("mirror", {})
        declared = set(info.get("mirror_ids", []))
        if views[k] <= automatic and declared <= views[k] and not (set(info) - {"mirror_ids"}):
            result.add(k)
    return result


def signature(row):
    # A small normalization for duplicate candidates, not general paraphrase equivalence.
    value = text(row).casefold().rstrip(".")
    return re.sub(r"^(?:devo |ricordami di |da fare[: ]+|to ?do[: ]+)", "", value)


def managed_reference(draft, key, target, *, old_suffix="", tag=None):
    """Only alter a known AI-owned suffix. Verify the previous note separately in the CAS."""
    row = draft.by[key]
    target_row = draft.by[target]
    require(key != target and target not in ancestry(draft.by, key) and
            key not in ancestry(draft.by, target), "Related nodes cannot be ancestors")
    require(origin(row) == key and origin(target_row) == target, "Use canonical destinations")
    require(tag in (None, "#attesa"), "Unknown generated tag")
    note = row["note"] or ""
    if old_suffix:
        require(note.endswith(old_suffix), "Manual edit to generated text")
        note = note[:-len(old_suffix)]
    label = html.escape(text(target_row)[:72] or "Appunto")
    url = workflowy_url(target)
    suffix = ""
    if url not in note and url not in row["name"]:
        suffix = ('\n\n' if note else '') + f'<a href="{url}">{label}</a>'
    if tag and tag not in note and tag not in row["name"]:
        suffix += (" " if suffix else "\n\n" if note else "") + tag
    if note + suffix != (row["note"] or ""):
        draft.edit(key, note=note + suffix)
        next(c for c in reversed(draft.changes) if c["id"] == key)["detail"].update(
            target=target, suffix=suffix)
    return suffix


def ownership(rows, plan, previous=None):
    """Derive a local ownership ledger only after an exact acknowledged readback.

    Dry-run results never count as an acknowledgement on the live account.
    """
    transition(rows, plan, undo=True)
    state = dict(previous or {})
    for field in ("categories", "views", "references"):
        state[field] = dict(state.get(field, {}))
    for c in plan["changes"]:
        k, n = c["id"], c["after"]
        if c["kind"] == "create":
            if n["name"] in TOPICS.values() or c["detail"].get("managed_category"):
                state["categories"][k] = n["name"]
            if n["name"] == "Quarantena":
                state["quarantine"] = k
        if c["kind"] in {"mirror", "correct-mirror"} or (c["kind"] == "move" and k in state["views"]):
            state["views"][k] = [origin(n), n["parent_id"]]
        if c["kind"] == "edit" and "suffix" in c["detail"]:
            state["references"][k] = dict(c["detail"])
        if c["kind"] in {"quarantine", "expire"}:
            for field in ("categories", "views", "references"):
                state[field].pop(k, None)
    return state


def route(row, signals):
    value = text(row)
    if row["completed"] or not value:
        return None
    if row["data"]["layoutMode"] == "todo":
        return "active"
    if not signals or UNCERTAIN.search(value):
        return None
    if EXPLICIT_TASK.search(value) or PENDING.search(value) or (
            ACTION.search(value) and set(signals) & {"action", "waiting", "calendar"}):
        return "active"
    if ERRAND.search(value) and set(signals) & {"everyday", "action", "waiting", "finance"}:
        return "active"
    if EXPLICIT_REFERENCE.search(value) or (
            REFERENCE.search(value) and set(signals) & {"howto", "decision", "source", "learning"}):
        return "reference"
    return None


def reference_topic(row, signals):
    """Reject model labels at odds with an explicit kind of reference."""
    for label, pattern in REFERENCE_KINDS.items():
        if pattern.search(text(row)):
            return label if label in signals else None
    if signals and signals[0] in TOPICS:
        return signals[0]
    return None


def eligible_for_merge(a, b, sim):
    """A repeat in a different day or an unsupported high similarity is not a duplicate."""
    if a["parent_id"] != b["parent_id"] or a["completed"] != b["completed"]:
        return False
    if a.get("note") or b.get("note") or a["data"] != b["data"]:
        return False
    if (a["data"]["layoutMode"] not in {"bullets", "todo"}
            or any(not n.get("createdAt") or n["name"].endswith(":")
                   or EVENT.search(n["name"]) for n in (a, b))
            or abs(a["createdAt"] - b["createdAt"]) > 600):
        return False
    if any(t in a["name"] + b["name"] for t in ("<", ">", "#", "@", "://", "?", "\n")):
        return False
    if len(signature(a)) < 22 or len(signature(a).split()) < 4:
        return False
    return (a["name"] == b["name"] or (sim >= 0.94 and signature(a) == signature(b)))


def suggest(rows, roots, epoch, due, touched, semantic, pairs, *, files=(), protected=(),
            managed=None, limit=50, quiet_seconds=900):
    """Produce a bounded reversible proposal. Uncertainty leaves the source in place."""
    by = index(rows)
    validate_roots(by, roots)
    require(0 < limit <= 500 and quiet_seconds >= 0, "Invalid review limits")
    draft = Draft(rows, epoch, files=files)
    kids = children_of(rows)
    blocked = set(files) | set(protected)
    excluded = blocked | set(roots.values())
    unsafe = {n["id"] for n in rows if n["data"]["layoutMode"] in PROTECTED_LAYOUTS
              or RISK.search(n["name"] + (n["note"] or ""))}
    other_owner = {n["id"] for n in rows if OWNER.search(n["name"] + (n["note"] or ""))}
    incoming = {h for n in rows for h in links(n)}
    origins = {origin(n) for n in rows if origin(n) != n["id"]}
    routing = routing_origins(by, kids)
    handles = {k[-12:]: k for k in by}
    managed = dict(managed or {})
    reasons = collections.Counter()
    pending = set()
    eligible = set()
    routes = {}
    groups = collections.defaultdict(list)
    already = set()
    day_entries = set()
    planned = 0

    for n in rows:
        k = n["id"]
        if k in excluded or k != origin(n) or not text(n):
            continue
        path = ancestry(by, k)
        if path[0] == roots["archive"] or any(a in blocked or a in unsafe for a in path):
            continue
        if path[0] == roots["calendar"]:
            # Desktop supports both Calendar/day and Calendar/year/month/day.
            depth = next((i for i in (1, 3) if len(path) > i
                          and by[path[i]]["name"].strip().startswith("<time ")), None)
            if depth is None or len(path) <= depth + 1 or "<time" in n["name"]:
                continue
            if len(path) == depth + 2:
                day_entries.add(k)
        if n.get("modifiedAt") is None or n["modifiedAt"] > epoch - quiet_seconds:
            if k in touched:
                pending.add(k)
            continue
        if any(a in other_owner for a in path):
            reasons["other_owner_kept"] += 1
            continue
        eligible.add(k)
        routes[k] = route(n, semantic.get(k, []))
        if n["parent_id"] == roots["reference"] and routes[k] == "reference":
            topic = reference_topic(n, semantic.get(k, ()))
            if topic:
                groups[topic].append(k)

    def untouched_leaf(k):
        return (k not in origins and k[-12:] not in incoming and not kids.get(k)
                and k not in excluded and not by[k]["data"].get("mirror"))

    def routing_leaf(k):
        return k in routing and k[-12:] not in incoming and not kids.get(k) and k not in excluded

    def bucket():
        key = managed.get("quarantine")
        if (key in draft.by and draft.by[key]["parent_id"] == roots["archive"]
                and draft.by[key]["name"] == "Quarantena" and not draft.by[key]["completed"]):
            require(key not in blocked and origin(draft.by[key]) == key, "Protected quarantine")
            return key
        require(not any(n["name"] == "Quarantena" for n in kids.get(roots["archive"], ())),
                "Unknown quarantine owner")
        managed["quarantine"] = draft.create(roots["archive"], "Quarantena")
        return managed["quarantine"]

    if "week" in due:
        retained = set()
        for a, b, sim in pairs:
            if a == b or a not in eligible or b not in eligible or {a, b} & already:
                continue
            if not (untouched_leaf(a) and untouched_leaf(b)):
                continue
            # A repeated phrase inside a dated conversation is part of its chronology.
            if any(ancestry(by, k)[0] == roots["calendar"] and k not in day_entries for k in (a, b)):
                reasons["chronology_kept"] += 1
                continue
            if not eligible_for_merge(by[a], by[b], sim):
                reasons["similar_only"] += 1
                continue
            if planned >= limit:
                pending.update((a, b))
                continue
            winner, other = sorted([a, b], key=lambda k: (by[k]["createdAt"], by[k]["priority"], k))
            if other in retained:
                continue
            draft.move(other, bucket(), quarantine=True)
            retained.add(winner)
            draft.changes[-1]["detail"]["canonical"] = winner
            already.add(other)
            reasons["quarantined_candidate"] += 1
            planned += 1

        # A unique, explicit active -> reference link can justify one backlink.
        # A semantic neighbor on its own cannot justify inventing a relationship.
        sources = collections.defaultdict(list)
        for k in sorted(eligible - already):
            if by[k]["parent_id"] != roots["active"] or by[k]["completed"] or k in origins:
                continue
            outgoing = set(links(by[k]))
            if len(outgoing) == 1:
                target = handles.get(next(iter(outgoing)))
                if (target in eligible and target not in already
                        and by[target]["parent_id"] == roots["reference"]):
                    sources[target].append(k)
        for target, candidates in sources.items():
            if (len(candidates) != 1 or target in origins or by[target]["completed"]
                    or kids.get(target) or planned >= limit):
                continue
            source = candidates[0]
            old = managed.get("references", {}).get(target, {})
            suffix = old.get("suffix", "")
            if old and (old.get("target") != source or not suffix or
                        not (by[target]["note"] or "").endswith(suffix)):
                continue
            if not old and list(links(by[target])):
                continue
            size = len(draft.changes)
            managed_reference(draft, target, source, old_suffix=suffix)
            if len(draft.changes) > size:
                reasons["refreshed_backlink" if old else "explicit_backlink"] += 1
                already.add(target)
                planned += 1

    for n in rows:
        k = n["id"]
        if k not in eligible or k in already:
            continue
        if planned >= limit:
            if k in touched:
                pending.add(k)
            continue
        p = n["parent_id"]
        if ("week" in due and p == roots["active"] and n["completed"]
                and n["completedAt"] and n["completedAt"] <= epoch - 90 * DAY and untouched_leaf(k)):
            draft.move(k, roots["archive"])
            reasons["archived_closed"] += 1
        elif k in touched and "day" in due and routes.get(k):
            dest = roots[routes[k]]
            if p in {None, roots["inbox"]} and routing_leaf(k):
                draft.move(k, dest)
                reasons["inbox_routed" if p else "root_routed"] += 1
            elif (k in day_entries and not kids.get(k)
                  and not any(origin(child) == k for child in kids.get(dest, []))):
                other = roots["reference"] if dest == roots["active"] else roots["active"]
                views = [n["id"] for n in kids.get(other, ()) if origin(n) == k]
                if not views and k in routing:
                    draft.mirror(k, dest)
                    reasons["calendar_view"] += 1
                elif (len(views) == 1 and managed.get("views", {}).get(views[0]) == [k, other]
                      and views[0] not in blocked and views[0][-12:] not in incoming):
                    draft.move(views[0], dest)
                    reasons["relocated_owned_view"] += 1
                else:
                    continue
            else:
                continue
        else:
            continue
        already.add(k)
        planned += 1

    if "month" in due:
        for topic, ids in sorted(groups.items()):
            # Narrow, bounded vocabulary. A single import cannot justify a new category.
            safe = [k for k in ids if k not in already and untouched_leaf(k)]
            months = {datetime.fromtimestamp(by[k]["createdAt"], ZoneInfo("UTC")).strftime("%Y-%m")
                      for k in safe if by[k].get("createdAt") is not None}
            if len(safe) < 8 or len(months) < 2 or len(safe) > limit - planned:
                continue
            if any(text(n).casefold() == TOPICS[topic].casefold()
                   for n in kids.get(roots["reference"], ())):
                continue
            target = draft.create(roots["reference"], TOPICS[topic])
            for k in safe:
                draft.move(k, target)
            planned += len(safe)
            reasons["new_group"] += 1
        for key, name in managed.get("categories", {}).items():
            if (key in eligible and name in TOPICS.values() and by[key]["name"] == name
                    and not by[key]["completed"] and not by[key]["data"].get("mirror")
                    and by[key]["parent_id"] == roots["reference"] and not by[key]["note"]
                    and by[key]["modifiedAt"] <= epoch - 90 * DAY and untouched_leaf(key)
                    and planned < limit):
                draft.move(key, bucket(), quarantine=True)
                reasons["retire_empty_owned_group"] += 1
                planned += 1
    # A retained original can itself acquire a view in this same transaction.
    # Pin its final, acknowledged image for the later expiry check.
    for step in draft.changes:
        if "canonical" in step["detail"]:
            kept = draft.by[step["detail"]["canonical"]]
            step["detail"]["expected"] = digest(encode(kept))
    plan = draft.plan()
    plan["reasons"] = dict(reasons)
    plan["deferred"] = sorted(pending)
    return plan
