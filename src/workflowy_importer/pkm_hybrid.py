"""Constrained semantic proposals for the weekly and monthly Codex review."""
from __future__ import annotations

import collections
import copy
import re
from bisect import bisect_left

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
KINDS = {"duplicate", "link", "archive", "route", "group", "merge", "retire", "topic_group", "secondary"}
WEEK = {"duplicate", "link", "archive", "route"}
MONTH = {"group", "merge", "retire", "topic_group", "secondary"}
GENERIC_SECURITY_LABEL = re.compile(
    r"(?i)(?:gestione (?:delle )?password|gestori? (?:di )?password|password manager|"
    r"password e autenticazione|autenticazione e password)"
)
ADDRESS = re.compile(r"""(?i)(?:https?://|workflowy://)[^\s<>"']+""")


def redacted(value):
    return ADDRESS.sub("[link]", value or "")


def visible(value):
    return redacted(text({"name": value or ""}))


def safe_category_label(label):
    """Generic security topics are legitimate labels, never credential values."""
    return bool(LABEL.fullmatch(label) and not OWNER.search(label)
                and (GENERIC_SECURITY_LABEL.fullmatch(label)
                     or not (PRIVATE.search(label) or RISK.search(label))))


def backlink_only_children(key, by, kids, automatic, files):
    containers = kids.get(key, ())
    return bool(containers and any(kids.get(c["id"]) for c in containers)
                and all(c["id"] not in files and not c["name"] and not c.get("note")
                        and not c["completed"] and origin(c) == c["id"] and not c["data"].get("mirror")
                        and c["data"]["layoutMode"] == "bullets"
                        and all(n["id"] in automatic and n["id"] not in files
                                for n in kids.get(c["id"], ())) for c in containers))


def mirror_locations(by):
    views = collections.defaultdict(list)
    for n in by.values():
        source = origin(n)
        if source is not None and source != n["id"]:
            views[source].append(n)
    return views


def secondary_destinations(key, by, kids, automatic=None, views=None):
    if automatic is None:
        automatic = backlink_views(by, kids)
    if views is None:
        views = mirror_locations(by)
    return [n["parent_id"] for n in views.get(key, ()) if n["id"] not in automatic]


def reference_subjects(by, kids, roots, files, managed):
    """Canonical references and linked-topic branches with safe secondary views."""
    automatic = backlink_views(by, kids)
    views = mirror_locations(by)
    owned = managed.get("categories", {})
    results = set()
    for k, row in by.items():
        parent = row["parent_id"]
        if (k in roots.values() or k in owned or k in files or origin(row) != k
                or not text(row) or row["completed"]
                or parent not in by or row["data"]["layoutMode"] not in {"bullets", "todo", "h1", "h2", "h3"}):
            continue
        if parent != roots["reference"] and (
            parent not in owned or by[parent]["parent_id"] != roots["reference"]
            or by[parent]["name"] != owned[parent] or origin(by[parent]) != parent
            or by[parent]["completed"]
        ):
            continue
        if kids.get(k) and not backlink_only_children(k, by, kids, automatic, files):
            continue
        declared = set(row["data"].get("mirror", {}).get("mirror_ids", []))
        observed = {n["id"] for n in views.get(k, ())}
        if declared - observed:
            continue
        results.add(k)
    return results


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
        if backlink_only_children(k, by, kids, automatic, protected):
            result.add(k)
    return result


def candidates(rows, roots, at, files, managed, *, requested=()):
    by = index(rows)
    validate_roots(by, roots)
    kids = children_of(rows)
    incoming = {handle for n in rows for handle in links(n)}
    origins = {origin(n) for n in rows if origin(n) != n["id"]}
    routing = routing_origins(by, kids)
    loose_topics = loose_linked_topics(by, kids, roots, files)
    linked_topics = set()
    secondary_subjects = reference_subjects(by, kids, roots, files, managed)
    eligible_secondary = set()
    requested = set(requested)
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
        abstract_title = (k in owned and owned[k] == n["name"] and not n.get("note")
                          and safe_category_label(n["name"]))
        if ((not abstract_title and (RISK.search(scrubbed) or PRIVATE.search(scrubbed)
                                    or OWNER.search(raw)))
                or n["data"]["layoutMode"] in PROTECTED_LAYOUTS):
            blocked.add(k)
    for k, n in by.items():
        path = ancestry(by, k)
        if k in root_ids or path[0] == roots["archive"] or any(a in blocked for a in path):
            continue
        if not text(n) or origin(n) != k:
            continue
        if k not in loose_topics and k not in secondary_subjects and (k not in routing or k[-12:] in incoming):
            continue
        # The owner may request an immediate secondary review of a specific ID.
        # All other operations keep the normal quiet interval and exact CAS.
        recent = n.get("modifiedAt") is None or n["modifiedAt"] > at - 900
        if recent and not (k in requested and k in secondary_subjects):
            continue
        if len(path) >= 2 and path[0] == roots["calendar"]:
            depth = next((i for i in (1, 3) if len(path) > i
                          and by[path[i]]["name"].strip().startswith("<time ")), None)
            if depth is None or len(path) != depth + 2:
                continue
            direct_days.add(k)
        if k in loose_topics:
            linked_topics.add(k)
        elif k in secondary_subjects:
            eligible_secondary.add(k)
            if not recent and k not in origins and k in routing and k[-12:] not in incoming and not kids.get(k):
                leaves.add(k)
                if ADDRESS.search((n["name"] or "") + (n["note"] or "")):
                    route_only.add(k)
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
            eligible_secondary.discard(k)
            continue
        data[k] = (name, note)
    cats = categories
    all_ids = sorted(leaves | cats | linked_topics | eligible_secondary)
    aliases = {key: f"n{i}" for i, key in enumerate(all_ids, 1)}
    aliases.update({key: label for label, key in roots.items()})
    automatic = backlink_views(by, kids) if eligible_secondary else set()
    views = mirror_locations(by) if eligible_secondary else {}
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
                       "linked_topic": key in linked_topics,
                       "secondary_subject": key in eligible_secondary}
        if key in eligible_secondary:
            labels[key]["primary_category"] = visible(by[parent]["name"])
            existing = secondary_destinations(key, by, kids, automatic, views)
            labels[key]["secondary_categories"] = [
                visible(by[p]["name"]) for p in existing
                if p in by and blocked.isdisjoint(ancestry(by, p))
            ]
            excluded = [owned[p] for p in managed.get("excluded_secondary", {}).get(key, ())
                        if p in cats and safe_category_label(owned[p])]
            if excluded:
                labels[key]["excluded_secondary_categories"] = excluded
    return by, kids, leaves, cats, direct_days, aliases, labels


def readonly_context(rows, roots, files, actionable, *, omit_links_to=()):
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
        # A note mentioning a subject is evidence about the note's own activity.
        if omit_links_to and any(handle in omit_links_to for handle in links(n)):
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


def review_fingerprints(by, kids, keys, managed, at):
    """Private decision inputs, independent of sync timestamps, ranks and prompt aliases."""
    automatic = backlink_views(by, kids)
    views = mirror_locations(by)
    categories = managed.get("categories", {})
    excluded = managed.get("excluded_secondary", {})
    result = {}
    for key in keys:
        n = by[key]
        parent = n["parent_id"]
        destinations = secondary_destinations(key, by, kids, automatic, views)
        paths = sorted((p or "", text(by[p]) if p in by else "") for p in destinations)
        members = []
        can_retire = False
        if key in categories:
            members = sorted((child["id"], origin(child), text(child)) for child in kids.get(key, ()))
            can_retire = not members and (n.get("modifiedAt") or at) <= at - 90 * DAY
        result[key] = digest(encode([
            n["name"], n.get("note") or "", n["data"]["layoutMode"], n["completed"],
            bool(n.get("completedAt") and n["completedAt"] <= at - 90 * DAY),
            parent, text(by[parent]) if parent in by else "", paths,
            sorted(excluded.get(key, ())), members, can_retire,
        ]))
    return result


def remember_reviews(managed, rows, at, reviewed):
    """Commit only acknowledged decisions, using real post-write mirror and category IDs."""
    by = index(rows)
    keys = {k for group in reviewed.values() for k in group if k in by}
    stamps = review_fingerprints(by, children_of(rows), keys, managed, at)
    seen = {}
    for period in ("week", "month"):
        previous = managed.get("reviewed", {}).get(period, {})
        seen[period] = {k: value for k, value in previous.items() if k in by}
        seen[period].update({k: stamps[k] for k in reviewed.get(period, ()) if k in stamps})
    return {**managed, "reviewed": seen}


def review_scope(by, kids, leaves, labels, managed, at, periods, requested):
    if requested:
        return {"month": set(requested)}
    eligible = {}
    if "week" in periods:
        eligible["week"] = leaves
    if "month" in periods:
        eligible["month"] = {k for k, item in labels.items()
                             if item["secondary_subject"] or item["category"] or item["linked_topic"]}
    stamps = review_fingerprints(by, kids, set().union(*eligible.values()), managed, at)
    seen = managed.get("reviewed", {})
    return {p: {k for k in ids if seen.get(p, {}).get(k) != stamps[k]} for p, ids in eligible.items()}


def payloads(rows, roots, at, files, managed, periods, *, hints=None):
    hints = hints or {}
    by, kids, leaves, cats, _, aliases, labels = candidates(rows, roots, at, files, managed, requested=hints)
    reverse = {alias: key for key, alias in aliases.items()}
    for key, suggestions in hints.items():
        require(key in labels and labels[key]["secondary_subject"] and isinstance(suggestions, list)
                and all(isinstance(s, str) and safe_category_label(s) for s in suggestions),
                "Invalid requested secondary classification")
        # An empty list selects the subject without suggesting any destinations.
        if suggestions:
            labels[key]["owner_category_hints"] = suggestions
    if hints:
        require(set(periods) == {"month"}, "Expected a focused monthly review")
    scope = review_scope(by, kids, leaves, labels, managed, at, periods, hints)
    week, month = scope.get("week", set()), scope.get("month", set())
    if not (week or month):
        return [], reverse

    # Older items can be comparison targets for a new relation, never a new
    # classification just because another row in the outline changed.
    peers = set(cats) if month else set()
    if not hints:
        direct = {roots["active"], roots["reference"]}
        compare_links = any(by[k]["parent_id"] in direct and not labels[k]["route_only"] for k in week)
        compare_group = any(by[k]["parent_id"] == roots["reference"] for k in month - cats)
        changed_categories = month & cats
        times = collections.defaultdict(list)
        for k in week:
            if not labels[k]["route_only"]:
                times[by[k]["parent_id"]].append(by[k]["createdAt"])
        for group in times.values():
            group.sort()
        for k in leaves - week:
            parent = by[k]["parent_id"]
            if labels[k]["route_only"]:
                continue
            group = times.get(parent, ())
            pos = bisect_left(group, by[k]["createdAt"] - 600)
            if ((compare_links and parent in direct) or (compare_group and parent == roots["reference"])
                    or parent in changed_categories or (pos < len(group) and group[pos] <= by[k]["createdAt"] + 600)):
                peers.add(k)
    records = []
    for k in week | month | peers:
        record = dict(labels[k], review=sorted(p for p, ids in scope.items() if k in ids))
        if k not in month:
            record["secondary_subject"] = False
            for name in ("primary_category", "secondary_categories", "excluded_secondary_categories"):
                record.pop(name, None)
        records.append(record)
    # Keep siblings together where possible, and bound each request including notes.
    records.sort(key=lambda n: (not n["category"], n["parent"], n["id"]))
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
    result = [p for p in result if any(n["review"] for n in p["items"])]
    # Read-only context has no mutable IDs. Bound its size independently of actionable material.
    subjects = {k[-12:] for k, item in labels.items()
                if "month" in periods and (item["secondary_subject"] or item["linked_topic"])}
    seen = set().union(*managed.get("reviewed", {}).values())
    context = [] if hints else readonly_context(rows, roots, files, set(labels) | seen,
                                               omit_links_to=subjects)
    for i, batch in enumerate(result):
        if i * 80 < len(context):
            batch["readonly_context"] = context[i*80:(i+1)*80]
    return result, reverse


def consolidate(rows, roots, at, files, managed, daily, proposal, *, limit=10):
    """Apply validated model decisions to the same reversible local Draft."""
    require(0 <= at - proposal["at"] <= 900, "Codex proposal clock is stale")
    by, kids, leaves, cats, day_entries, aliases, labels = candidates(
        rows, roots, proposal["at"], files, managed, requested=proposal.get("requested_secondary", ()))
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
    secondary_written = set()
    requested_secondary = set(proposal.get("requested_secondary", ()))
    if requested_secondary:
        require(periods == {"month"} and not daily["changes"]
                and all(k in labels and labels[k]["secondary_subject"] for k in requested_secondary),
                "Invalid focused review")
    scope = review_scope(by, kids, leaves, labels, managed, proposal["at"], periods, requested_secondary)
    if "reviewed" in proposal:
        require(proposal["reviewed"] == {p: sorted(ids) for p, ids in scope.items()}
                and bool(proposal["calls"]) == any(scope.values()), "Codex review coverage differs")
    finished = {p: ids.copy() for p, ids in scope.items()}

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

    def category_destination(d, dest, label, subjects):
        if dest != roots["reference"]:
            category(dest)
            return dest
        label = re.sub(" +", " ", label.strip(" "))
        require(safe_category_label(label)
                and all(text(by[k]).casefold() != label.casefold() for k in subjects),
                "Invalid or redundant category")
        matching = [n for n in d.by.values() if n["parent_id"] == roots["reference"]
                    and text(n).casefold() == label.casefold()]
        if not matching:
            target = d.create(roots["reference"], label)
            d.changes[-1]["detail"]["managed_category"] = True
            return target
        require(len(matching) == 1, "Ambiguous category")
        n = matching[0]
        target = n["id"]
        existing = own.get("categories", {}).get(target)
        created = any(c["kind"] == "create" and c["id"] == target
                      and c["detail"].get("managed_category") for c in d.changes)
        require(existing == n["name"] or created, "Unowned category")
        require(origin(n) == target and not n["completed"] and not n.get("note")
                and target not in files, "Protected category")
        return target

    for op in proposal["operations"]:
        d = copy.deepcopy(draft)
        try:
            require(set(op) == {"kind", "source", "target", "items", "label"}, "Malformed model operation")
            kind = op["kind"]
            require(not requested_secondary or kind == "secondary", "Outside focused review")
            require((kind in WEEK and "week" in periods) or (kind in MONTH and "month" in periods),
                    "Operation outside period")
            src, dst = lookup.get(op["source"]), lookup.get(op["target"])
            members = [lookup.get(k) for k in op["items"]]
            require(len(set(members)) == len(members), "Repeated member")
            period = "week" if kind in WEEK else "month"
            subjects = ({src, dst} if kind in {"duplicate", "link", "merge"} else
                        set(members) if kind in {"topic_group", "group"} else {src})
            require(subjects & scope[period], "No changed subject or relationship")
            if kind == "topic_group":
                require(subjects <= scope[period], "Unchanged linked topic")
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
                target = category_destination(d, dst, op["label"], members)
                for k in members:
                    d.move(k, target)
            elif kind == "secondary":
                require(src in labels and labels[src]["secondary_subject"]
                        and (src not in used or src in secondary_written)
                        and (not requested_secondary or src in requested_secondary)
                        and not members, "Protected secondary source")
                # A previous secondary operation in this batch changes only the
                # mirror index. All content and the primary location must agree.
                original = copy.deepcopy(by[src])
                current = copy.deepcopy(d.by[src])
                original["data"].pop("mirror", None)
                current["data"].pop("mirror", None)
                require(original == current, "Secondary subject changed")
                require(src in reference_subjects(d.by, children_of(d.by.values()), roots, files, managed),
                        "Secondary subject is no longer eligible")
                primary = by[src]["parent_id"]
                # "reference" can mean create a subcategory, even for a loose reference.
                target = category_destination(d, dst, op["label"], [src])
                # Check after resolving both an existing ID and a proposed label.
                require(target not in managed.get("excluded_secondary", {}).get(src, ()),
                        "Owner rejected this subject/category pair")
                require(target != primary and text(d.by[target]).casefold() != text(by[primary]).casefold(),
                        "Primary category cannot be a secondary view")
                require(target not in secondary_destinations(
                    src, d.by, children_of(d.by.values())), "Duplicate secondary view")
                d.mirror(src, target)
            elif kind == "group":
                require(4 <= len(members) <= 8 and safe_category_label(op["label"]), "Invalid category")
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
            if accepted >= limit or len(d.changes) > limit + 2:
                deferred.add(period)
                finished[period].difference_update(subjects)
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
        if kind == "secondary":
            secondary_written.add(src)
        if kind == "topic_group":
            # The newly placed subject still needs its first secondary review.
            finished[period].difference_update(members)
        draft = d
        reasons["codex_" + kind] += 1
        accepted += 1
    plan = draft.plan()
    # Older private proposals lack coverage evidence. Never infer it from the outline.
    plan["codex_reviewed"] = {p: sorted(ids) for p, ids in finished.items()} if "reviewed" in proposal else {}
    plan.update(reasons=dict(reasons), deferred=daily["deferred"],
                codex={"accepted": accepted, "rejected": rejected, "calls": proposal["calls"],
                       "reviewed": {p: len(ids) for p, ids in plan["codex_reviewed"].items()},
                       "periods": sorted(periods), "deferred_periods": sorted(deferred)})
    return plan
