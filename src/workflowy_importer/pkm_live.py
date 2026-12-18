"""Guarded, journaled REST execution of reversible semantic review plans."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .pkm_backup import index, encode, require, save
from .pkm_recovery import children_of, origin
from .pkm_sandbox import transition, revision, validate
from .writer import writer


def logical(by):
    """Compare content, identity, layout and sibling order; server clocks and ranks vary."""
    rows = {}
    for key, row in by.items():
        n = copy.deepcopy(row)
        for field in ("priority", "createdAt", "modifiedAt"):
            n.pop(field, None)
        n["note"] = n.get("note") or ""
        n["data"].pop("mirror", None)
        n["origin"] = origin(row)
        rows[key] = n
    order = {str(parent): [n["id"] for n in group]
             for parent, group in children_of(by.values()).items()}
    return rows, order


def remap(by, ids):
    result = {}
    for key, row in by.items():
        n = copy.deepcopy(row)
        n["id"] = ids.get(key, key)
        n["parent_id"] = ids.get(n["parent_id"], n["parent_id"])
        mirror = n["data"].get("mirror", {})
        if "origin_id" in mirror:
            mirror["origin_id"] = ids.get(mirror["origin_id"], mirror["origin_id"])
        result[n["id"]] = n
    return result


def read_outline(api, expected):
    """List a small outline without spending the one-per-minute full-export allowance."""
    if len(expected) > 40:
        return index(api.export_nodes())
    rows = []
    stack = ["None"]
    visited = set()
    while stack:
        parent = stack.pop()
        require(parent not in visited and len(visited) <= 80, "Outline grew during readback")
        visited.add(parent)
        siblings = api.list_nodes(parent)
        for node in siblings:
            require(node["parent_id"] == (None if parent == "None" else parent),
                    "Unexpected listed parent")
            rows.append(node)
            if origin(node) == node["id"]:
                stack.append(node["id"])
    by = index(rows)
    validate(by)
    return by


def position(by, key):
    parent = by[key]["parent_id"]
    return [n["id"] for n in children_of(by.values())[parent]].index(key)


def write_step(api, kind, key, before, after):
    parent = after["parent_id"] if after else None
    target = parent or "None"
    if kind == "create":
        return api.create_node(target, after["name"], note=after.get("note"),
                               layout_mode=after["data"]["layoutMode"], position="bottom")
    if kind == "mirror":
        view, source = api.mirror_node(origin(after), target, position="bottom")
        require(source == origin(after), "Unexpected mirror source")
        return view
    if kind in {"move", "quarantine"}:
        api.move_node(key, target, "bottom")
    elif kind == "edit":
        fields = {}
        if before["name"] != after["name"]:
            fields["name"] = after["name"]
        if (before.get("note") or "") != (after.get("note") or ""):
            fields["note"] = after.get("note") or ""
        if before["data"]["layoutMode"] != after["data"]["layoutMode"]:
            fields["layout_mode"] = after["data"]["layoutMode"]
        require(fields, "No effective edit")
        api.update_node(key, **fields)
    else:
        raise ValueError("Unsupported live operation")
    return key


def apply(api, rows, plan, folder: Path):
    """One immutable before/intent/after record per write; ambiguity blocks replay."""
    original = index(rows)
    final = index(transition(rows, plan))
    allowed = {"create", "move", "quarantine", "edit", "index-mirror", "mirror"}
    require(all(step["kind"] in allowed for step in plan["changes"]), "Unsupported live plan")
    with writer():
        current = read_outline(api, original)
        require(current == original, "Live outline changed since backup")
        save(folder / "started.json", encode({"base": plan["base"], "rows": rows, "plan": plan}))
        simulated = copy.deepcopy(original)
        ids = {}
        confirmed = 0
        for step in plan["changes"]:
            kind, key, after = step["kind"], step["id"], step["after"]
            simulated[key] = after
            if kind == "index-mirror":
                continue
            require(read_outline(api, current) == current, "Concurrent cloud edit")
            mapped = remap(simulated, ids)
            actual_key = ids.get(key, key)
            n = mapped[actual_key]
            before = current.get(actual_key)
            intent = {"kind": kind, "key": actual_key, "before": before, "after": n,
                      "position": position(current, actual_key) if before else None,
                      "revision": revision(current)}
            save(folder / f"{confirmed:04d}-intent.json", encode(intent))
            returned = write_step(api, kind, actual_key, before, n)
            save(folder / f"{confirmed:04d}-returned.json", encode({"id": returned}))
            if returned != actual_key:
                require(kind in {"create", "mirror"} and returned not in current,
                        "Unexpected new identity")
                ids[key] = returned
                actual_key = returned
            observed = read_outline(api, current)
            expected = remap(simulated, ids)
            validate(observed)
            require(logical(observed) == logical(expected), "Cloud write readback differs")
            require(all(observed[k]["createdAt"] == row["createdAt"] for k, row in current.items()),
                    "Original creation metadata changed")
            save(folder / f"{confirmed:04d}-ack.json", encode(
                {"key": actual_key, "rows": list(observed.values()), "mapping": ids}))
            current = observed
            confirmed += 1
        require(logical(current) == logical(remap(final, ids)), "Final cloud verification failed")
        result = {"writes": confirmed, "mapping": ids, "rows": list(current.values())}
        save(folder / "applied.json", encode(result))
        return result


def rollback(api, folder: Path):
    """Reverse a fully acknowledged batch. Only delete objects created by this batch."""
    started = json.loads((folder / "started.json").read_bytes())
    if (folder / "applied.json").exists():
        applied = json.loads((folder / "applied.json").read_bytes())
    else:
        acks = sorted(folder.glob("*-ack.json"))
        intents = sorted(folder.glob("*-intent.json"))
        require(acks and len(acks) == len(intents), "Unacknowledged write")
        last = json.loads(acks[-1].read_bytes())
        applied = {"writes": len(acks), "rows": last["rows"]}
    original = index(started["rows"])
    current = index(applied["rows"])
    with writer():
        require(not (folder / "rollback-started.json").exists(), "Rollback already attempted")
        require(read_outline(api, current) == current, "Cloud changed after application")
        save(folder / "rollback-started.json", encode({"revision": revision(current)}))
        for i in reversed(range(applied["writes"])):
            intent = json.loads((folder / f"{i:04d}-intent.json").read_bytes())
            ack = json.loads((folder / f"{i:04d}-ack.json").read_bytes())
            target = original if i == 0 else index(json.loads(
                (folder / f"{i-1:04d}-ack.json").read_bytes())["rows"])
            require(read_outline(api, current) == current, "Concurrent edit during rollback")
            key, kind = ack["key"], intent["kind"]
            row = target.get(key)
            save(folder / f"{i:04d}-undo-intent.json", encode({"key": key, "kind": kind}))
            if kind == "mirror":
                api.delete_mirror(key)
            elif kind == "create":
                require(not any(n["parent_id"] == key for n in current.values()),
                        "Generated category is no longer empty")
                api.delete_node(key)
            elif kind in {"move", "quarantine"}:
                api.move_node(key, row["parent_id"] or "None", intent["position"])
            elif kind == "edit":
                write_step(api, kind, key, current[key], row)
            observed = read_outline(api, current)
            require(logical(observed) == logical(target), "Rollback readback differs")
            require(all(observed[k]["createdAt"] == row["createdAt"] for k, row in target.items()),
                    "Original creation metadata changed")
            save(folder / f"{i:04d}-undo-ack.json", encode({"rows": list(observed.values())}))
            current = observed
        require(logical(current) == logical(original), "Rollback incomplete")
        save(folder / "rolled-back.json", encode({"writes": applied["writes"],
                                                   "rows": list(current.values())}))
        return applied["writes"]
