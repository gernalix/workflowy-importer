"""Local-only Workflowy sandbox. No API client, credentials, timers or remote apply."""
from __future__ import annotations

import collections
import copy
import fcntl
import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

from .pkm_backup import digest, encode, index, private_directory, require, save
from .pkm_recovery import children_of, links, origin

DAY = 86400


def revision(by):
    return digest(encode(by))


def ancestry(by, key):
    path = []
    while key is not None:
        require(key in by and key not in path, "Orphan or circular hierarchy")
        path.append(key)
        key = by[key]["parent_id"]
    return list(reversed(path))


def validate(by):
    require(index(list(by.values())) == by, "Invalid tree")
    children_of(by.values())
    for k, n in by.items():
        ancestry(by, k)
        p = n["parent_id"]
        require(p is None or origin(by[p]) == p, "Cannot own children under a mirror")
        o = origin(n)
        if o is not None and o != k:
            require(o in by and origin(by[o]) == o, "Broken origin")
            require(all(n[f] == by[o][f] for f in ("name", "note", "completed"))
                    and n["data"]["layoutMode"] == by[o]["data"]["layoutMode"],
                    "Mirror diverged from origin")


class Draft:
    """Track only changed rows, with exact before/after images. IDs here are synthetic."""

    def __init__(self, rows, at, *, files=()):
        self.by = index(copy.deepcopy(rows))
        validate(self.by)
        self.files = set(files)
        self.base = revision(self.by)
        self.at = at
        self.changes = []
        self._priority = collections.defaultdict(int)
        for n in self.by.values():
            self._priority[n["parent_id"]] = max(n["priority"], self._priority[n["parent_id"]])

    def _record(self, kind, key, after, **detail):
        before = self.by.get(key)
        if before == after:
            return
        self.changes.append({"kind": kind, "id": key, "before": before, "after": after,
                             "detail": detail})
        if after is None:
            del self.by[key]
        else:
            self.by[key] = after

    def _place(self, parent):
        if parent is not None:
            require(parent in self.by and origin(self.by[parent]) == parent, "Unsafe parent")
        self._priority[parent] += 100
        return {"parent_id": parent, "priority": self._priority[parent]}

    def create(self, parent, name):
        key = str(uuid.uuid4())
        self._record("create", key, {"id": key, **self._place(parent),
                     "name": name, "note": None, "createdAt": self.at, "modifiedAt": self.at,
                     "completed": False, "completedAt": None, "data": {"layoutMode": "bullets"}})
        return key

    def move(self, key, parent, *, quarantine=False):
        n = self.by[key]
        path = ancestry(self.by, parent)
        require(key not in path and origin(n) is not None and origin(n) not in path,
                "Move would create a cycle")
        if n["parent_id"] == parent:
            return
        self._record("quarantine" if quarantine else "move", key,
                     {**n, **self._place(parent)}, **({"since": self.at, "until": self.at + 30 * DAY}
                                                      if quarantine else {}))

    def edit(self, key, *, name=None, note=None, layout=None):
        require(origin(self.by[key]) == key, "Edit the canonical node only")
        for i, n in list(self.by.items()):
            if origin(n) != key:
                continue
            row = {**n}
            if name is not None:
                row["name"] = name
            if note is not None:
                row["note"] = note
            if layout is not None:
                row["data"] = {**row["data"], "layoutMode": layout}
            if row != n:
                self._record("edit", i, {**row, "modifiedAt": self.at})

    def _index_view(self, key, view, *, remove=False):
        row = self.by[key]
        data = dict(row["data"])
        info = dict(data.get("mirror", {}))
        reverse = list(info.get("mirror_ids", []))
        if remove:
            require(reverse.count(view) == 1, "Unproven mirror ownership")
            reverse.remove(view)
        else:
            require(view not in reverse, "Repeated mirror ID")
            reverse.append(view)
        if reverse:
            info["mirror_ids"] = reverse
        else:
            info.pop("mirror_ids", None)
        if info:
            data["mirror"] = info
        else:
            data.pop("mirror", None)
        self._record("index-mirror", key, {**row, "data": data})

    def mirror(self, key, parent):
        require(origin(self.by[key]) == key and parent and key not in ancestry(self.by, parent),
                "Unsafe mirror destination")
        for i, n in self.by.items():
            if n["parent_id"] == parent and origin(n) == key:
                return i
        k = str(uuid.uuid4())
        row = self.by[key]
        self._index_view(key, k)
        self._record("mirror", k, {**row, "id": k, "createdAt": self.at, **self._place(parent),
                     "data": {"layoutMode": row["data"]["layoutMode"], "mirror": {"origin_id": key}}})
        return k

    def correct_mirror(self, view, target, *, expected):
        """Local model only. An online replacement may receive a new ID."""
        old = self.by[view]
        source = origin(old)
        parent = old["parent_id"]
        require(old == expected and source and source != view and source != target
                and origin(self.by[target]) == target and target not in ancestry(self.by, parent),
                "Unexpected mirror or target")
        require(not self.files.intersection({view, source, target})
                and not any((n["parent_id"] == parent and origin(n) == target)
                            or view[-12:] in links(n) for n in self.by.values()),
                "Referenced or duplicate view")
        target_row = self.by[target]
        self._index_view(source, view, remove=True)
        self._index_view(target, view)
        self._record("correct-mirror", view, {**old, **{k: target_row[k] for k in
                     ("name", "note", "modifiedAt", "completed", "completedAt")},
                     "data": {"layoutMode": target_row["data"]["layoutMode"],
                              "mirror": {"origin_id": target}}})

    def expire(self, record, *, confirmed=False):
        """Only for an unchanged isolated leaf after its full quarantine. Default is keep."""
        key = record["id"]
        require(confirmed and record["kind"] == "quarantine" and
                record["detail"]["until"] >= record["detail"]["since"] + 30 * DAY and
                self.at >= record["detail"]["until"] and record["after"] == self.by.get(key),
                "Quarantine still protected")
        if "canonical" in record["detail"]:
            kept = self.by.get(record["detail"]["canonical"])
            require(kept and digest(encode(kept)) == record["detail"]["expected"],
                    "Canonical copy changed or missing")
        require(key not in self.files and not self.by[key]["data"].get("mirror")
                and not self.by[key]["note"],
                "Referenced or annotated node")
        require(not any(n["parent_id"] == key or (origin(n) == key and n["id"] != key)
                        or key[-12:] in links(n) for n in self.by.values()),
                "Has children, mirrors or links")
        self._record("expire", key, None)

    def plan(self):
        validate(self.by)
        return {"base": self.base, "result": revision(self.by), "at": self.at,
                "changes": self.changes}


def transition(rows, plan, *, undo=False):
    """CAS for the local rehearsal. Workflowy itself does not provide this transaction."""
    by = index(rows)
    require(revision(by) == plan["result" if undo else "base"], "Concurrent revision")
    for item in reversed(plan["changes"]) if undo else plan["changes"]:
        key = item["id"]
        before, after = item["before"], item["after"]
        if undo:
            before, after = after, before
        require(by.get(key) == before, "Transition conflict")
        if after is not None:
            by[key] = after
        else:
            del by[key]
    validate(by)
    require(revision(by) == plan["base" if undo else "result"], "Unexpected final revision")
    return list(by.values())


@contextmanager
def exclusive(directory: Path):
    folder = private_directory(directory)
    fd = os.open(folder / "writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield folder


def rehearse(rows, plan, dest: Path):
    """Atomic isolated before image, durable journal, fresh readback and reverse replay."""
    with exclusive(dest) as folder:
        save(folder / "before.json", encode(rows))
        save(folder / "journal.json", encode(plan))
        actual = transition(rows, plan)
        save(folder / "after.json", encode(actual))
        reread = json.loads((folder / "after.json").read_bytes())
        reverted = transition(reread, json.loads((folder / "journal.json").read_bytes()), undo=True)
        require(index(reverted) == index(json.loads((folder / "before.json").read_bytes())),
                "Rollback mismatch")
        return {"original": len(rows), "simulated": len(reread),
                "steps": len(plan["changes"]), "rollback": True, "live": False}


def empty_workspace(rows, calendar, inbox, days, at):
    """Preserve the exact Calendar feed skeleton, remap only the cut edges to an archive."""
    draft = Draft(rows, at)
    by = draft.by
    require(calendar != inbox and by[calendar]["parent_id"] is by[inbox]["parent_id"] is None,
            "Unexpected system roots")
    protected = {calendar, inbox}
    labels = {}
    for item in days:
        path = ancestry(by, item["node_id"])
        require(len(path) == 4 and path[0] == calendar, "Invalid calendar feed")
        protected.update(path)
        labels[path[-1]] = item["date"]
    require(days and all(not by[k].get("note") and origin(by[k]) == k
                         and not by[k]["completed"] and not list(links(by[k]))
                         for k in protected), "User content on a calendar header")
    siblings = children_of(rows)
    active = draft.create(None, "In corso")
    reference = draft.create(None, "Riferimenti")
    archive = draft.create(None, "Archivio")
    old = draft.create(archive, "Prima del riordino")
    quarantine = draft.create(archive, "Quarantena")
    buckets = {None: draft.create(old, "Altre raccolte")}

    def destination(k):
        if k not in buckets:
            parent = by[k]["parent_id"]
            p = old if parent is None else destination(parent)
            title = labels.get(k, by[k]["name"])
            if k == calendar:
                title = "Giorni archiviati"
            elif k == inbox:
                title = "Catture precedenti"
            buckets[k] = draft.create(p, title)
        return buckets[k]

    for p, children in siblings.items():
        if p is None or p in protected:
            for n in children:
                if n["id"] not in protected:
                    draft.move(n["id"], destination(p))
    plan = draft.plan()
    for n in rows:
        k = n["id"]
        path = ancestry(by, k)
        require((k in protected) == (archive not in path), "Active content not empty")
        require(all(by[k][f] == v for f, v in n.items() if f not in {"priority", "parent_id"}),
                "Content changed")
    return plan, {"active": active, "reference": reference, "archive": archive,
                  "past": old, "quarantine": quarantine, "protected": sorted(protected)}
