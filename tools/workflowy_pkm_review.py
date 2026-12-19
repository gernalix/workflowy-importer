"""Unattended dry-run consumer. Reads the existing cache or an isolated snapshot only."""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path

from workflowy_importer.pkm_backup import (
    digest, encode, index, private_directory, read_native, require, save,
)
from workflowy_importer.pkm_recovery import origin, paired_backup, reconcile
from workflowy_importer.pkm_review import changes, signature, suggest, text, validate_roots
from workflowy_importer.pkm_hybrid import consolidate
from workflowy_importer.pkm_sandbox import exclusive, rehearse, revision, validate
from workflowy_pkm_semantic import analyze


def latest_desktop_pair(root: Path) -> Path:
    """Select a complete Desktop generation. Pairing still checks the current sync."""
    root = root.expanduser().absolute()
    require(root.resolve() == root and root.is_dir() and root.stat().st_uid == os.getuid(),
            "Invalid Desktop backup root")
    candidates = []
    for folder in root.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        files = [folder / name for name in ("stream.jsonl", "backup.opml")]
        if all(not f.is_symlink() and f.is_file() for f in files):
            candidates.append((max(f.stat().st_mtime_ns for f in files), folder))
    require(candidates, "No complete Desktop pair")
    candidates.sort(reverse=True)
    require(len(candidates) == 1 or candidates[0][0] != candidates[1][0],
            "Ambiguous Desktop generation")
    return candidates[0][1]


async def prepare_desktop(cache, root, state, roots, zone, *, force=False, connector=None):
    """Host preflight only. Request a local Desktop export if a due sync outpaced it."""
    from workflowy_importer.mcp_client import connect_native, handles, short_id
    from workflowy_importer.pkm_backup import RecoveryError

    def matches(folder, rows):
        reconcile(read_native(folder), rows, [n for n in rows if n["parent_id"] is None],
                  (folder / "backup.opml").read_bytes())

    with exclusive(state):
        now = int(time.time())
        rows = cache_input(cache, now)
        validate_roots(index(rows), roots)
        cursor = state / "last.json"
        require(not cursor.is_symlink(), "Indirect cursor")
        previous = json.loads(cursor.read_bytes()) if cursor.is_file() else {}
        require(not previous or previous["roots"] == digest(encode([roots, zone])),
                "Unexpected account")
        if not force and not changes(rows, previous, now, zone)[0]:
            return "not_due"
        require(root == root.resolve() == Path.home() / "Downloads/Workflowy Backup"
                and root.stat().st_uid == os.getuid(), "Unexpected Desktop root")
        try:
            matches(latest_desktop_pair(root), rows)
            return "already_paired"
        except RecoveryError:
            pass
        async with (connector or connect_native)() as client:
            status = await client._call("local_backup_status", {})
            require(status["on"] and not status["in_progress"] and not status["problems"]
                    and not status["refuses_to_continue"]
                    and Path(status["folder"]) / "Workflowy Backup" == root, "Desktop unavailable")
            top = sorted((n for n in rows if n["parent_id"] is None), key=lambda n: n["priority"])
            require(handles(await client.seek("root", depth=1, limit=500, truncate=8))
                    == [short_id(n["id"]) for n in top], "Desktop roots differ")
            before = set(root.glob("*.manual"))
            response = await client._session.call_tool("local_backup_now", {})
            require(not response.isError, "Native export failed")
            for _ in range(60):
                status = await client._call("local_backup_status", {})
                created = set(root.glob("*.manual")) - before
                if created and not status["in_progress"]:
                    require(len(created) == 1 and not status["problems"]
                            and latest_desktop_pair(root) in created, "Unproven export")
                    matches(next(iter(created)), rows)
                    require(index(cache_input(cache, int(time.time()))) == index(rows),
                            "Cache changed during Desktop export")
                    return "fresh_local_pair"
                await asyncio.sleep(.5)
        raise RecoveryError("Local export not confirmed")


def cache_input(path: Path, now: int):
    """Use a snapshot committed by sync. No CREATE, ATTACH, writes or vault access."""
    require(path.is_file() and not path.is_symlink(), "Cache not available")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        snap = db.execute("SELECT captured_at,node_count,payload_json FROM snapshots "
                          "ORDER BY captured_at DESC LIMIT 1").fetchone()
        require(snap and 0 <= now - snap[0] <= 3600, "Absent, stale or future snapshot")
        rows = json.loads(snap[2])
        require(len(index(rows)) == snap[1], "Snapshot count mismatch")
        current = {i: json.loads(raw) for i, raw in db.execute("SELECT id,raw_json FROM nodes")}
        require(current == index(rows), "Cache was not committed as a single outline")
        return rows
    finally:
        db.close()


def neighbors(rows, vectors, kinds):
    """Block by sibling group first. Keep exact repeats even when they are not top-k."""
    import numpy as np
    parents = collections.defaultdict(list)
    for i, n in enumerate(rows):
        if kinds[i] == "text" and origin(n) == n["id"] and len(text(n)) >= 15:
            parents[n["parent_id"]].append(i)
    for members in parents.values():
        if len(members) < 2:
            continue
        found = set()
        sigs = {}
        for i in members:
            sig = signature(rows[i])
            if sig in sigs:
                found.add((sigs[sig], i))
            else:
                sigs[sig] = i
        matrix = vectors[members]
        for offset in range(0, len(members), 128):
            sim = matrix[offset:offset+128] @ matrix.T
            for j, scores in enumerate(sim):
                i = members[offset+j]
                k = min(len(scores), 5)
                for x in np.argpartition(scores, -k)[-k:]:
                    b = members[x]
                    if b != i and scores[x] >= 0.93:
                        found.add(tuple(sorted((i, b))))
        for a, b in sorted(found):
            yield rows[a]["id"], rows[b]["id"], round(float(vectors[a] @ vectors[b]), 6)


def classify(rows, path, weekly):
    import numpy as np
    with np.load(path, allow_pickle=False) as data:
        ids = data["ids"].tolist()
        vec = data["vectors"]
        kinds = data["kinds"]
        query = data["probe_vectors"]
        labels = data["probes"].tolist()
    require(ids == [n["id"] for n in rows] and np.isfinite(vec).all(),
            "Invalid semantic frame")
    scores = vec @ query.T
    valid = kinds == "text"
    # Per-probe centering prevents a single broadly worded intent dominating a large corpus.
    if valid.sum() >= 8:
        scores -= scores[valid].mean(axis=0)
    top = np.argsort(scores, axis=1)[:, -4:][:, ::-1]
    topics = {key: [labels[j] for j in top[i]] for i, key in enumerate(ids) if valid[i]}
    return topics, list(neighbors(rows, vec, kinds)) if weekly else []


def checkpoint(path, data):
    blob = encode(data)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)
    require(path.read_bytes() == blob, "Checkpoint readback failed")


def run(read, roots, state, model, now, zone, *, native=None, managed=None, desktop=None,
        evidence=None, limit=50, hybrid=False, codex=None, force=False):
    """Rehearse in private state, rechecking the input just before committing the cursor."""
    start = time.monotonic()
    with exclusive(state) as state:
        rows = read()
        by = index(rows)
        validate(by)
        validate_roots(by, roots)
        binding = digest(encode([roots, zone]))
        cursor = state / "last.json"
        require(not cursor.is_symlink(), "Indirect cursor")
        previous = json.loads(cursor.read_bytes()) if cursor.is_file() else {}
        require(not previous or previous["roots"] == binding, "Account or binding changed")
        if previous:
            folder = state / previous["generation"]
            require(folder.parent == state and not folder.is_symlink() and folder.is_dir()
                    and folder.name not in (".", ".."), "Unexpected generation")
            receipt = folder / "receipt.json"
            require(not receipt.is_symlink() and digest(receipt.read_bytes()) == previous["receipt"],
                    "Previous receipt changed")
            proof = json.loads(receipt.read_bytes())
            require(proof["backup_sha256"] == previous["backup_sha256"]
                    and proof["journal_sha256"] == digest((folder / "trial/journal.json").read_bytes()),
                    "Previous journal changed")
            if previous["backup_sha256"]:
                require(digest((folder / "backup/manifest.json").read_bytes())
                        == previous["backup_sha256"], "Previous backup manifest changed")
        due, touched, removed, new = changes(rows, previous, now, zone)
        focused = bool(codex and codex.get("requested_secondary"))
        if focused:
            require(force and hybrid and desktop, "Focused review requires a paired forced run")
            due = {"month"}
            # A single subject cannot discharge any whole-outline maintenance period.
            new["clock"] = dict(previous.get("clock", {}))
        elif force:
            due = {'day', 'week', 'month'}
            touched = set(by)
        require(not (desktop and native is not None), "Conflicting Desktop sources")
        require(not evidence or desktop, "Attachment evidence needs a full pair")
        if not due or (native is None and not desktop and "day" not in due):
            return {"status": "not_due", "changes": 0, "live_writes": 0,
                    "awaiting_native": sorted(due) if not native and not desktop else []}
        folder = Path(tempfile.mkdtemp(prefix=new["clock"]["day"] + "-", dir=state))
        backup = None
        if desktop:
            backup = paired_backup(rows, desktop, folder / "backup", evidence=evidence)
            native = read_native(folder / "backup")
        if native is None:
            files = set()
            metadata = "not_supplied"
        else:
            require(index(native).keys() == by.keys(), "Native snapshot is not paired")
            for n in native:
                row = by[n["id"]]
                require((n["parent_id"] if n["depth"] else None) == row["parent_id"],
                        "Desktop path changed")
                if origin(row) == n["id"]:
                    require(all((n.get(k) or "") == (row.get(k) or "") for k in ("name", "note"))
                            and bool(n.get("completed_at")) == row["completed"]
                            and n["metadata"].get("layout_mode", "bullets") == row["data"]["layoutMode"]
                            and not n["metadata"].get("is_mirror_root"),
                            "Desktop content changed")
                else:
                    require(n["metadata"].get("is_mirror_root") and
                            origin(row) in (None, n["metadata"].get("original_id")),
                            "Desktop mirror changed")
            files = {r["id"] for r in native if any(name.startswith("s3_file_")
                                                     for name in r["metadata"])}
            metadata = "paired"
        save(folder / "export.json", encode({"nodes": rows}))
        unchanged = previous.get("revision") == revision(by)
        needs_semantics = (not hybrid or "day" in due) and (
            not unchanged or (not hybrid and bool(due & {"week", "month"})) or bool(touched)
        )
        if needs_semantics:
            stats = analyze(folder / "export.json", state / "vectors.sqlite3", folder, model, {}, 3)
            topics, pairs = classify(rows, folder / "vectors.npz", not hybrid and "week" in due)
            save(folder / "signals.json", encode({"topics": topics, "pairs": pairs}))
            computed = stats["computed"]
        else:
            topics, pairs, computed = {}, [], 0
        # The API omits attachment metadata. An unpaired snapshot must not propose destructive work.
        effective = due if metadata == "paired" else due - {"week", "month"}
        codex_due = effective & {"week", "month"}
        if hybrid:
            effective = effective - codex_due
            if codex is not None:
                require(set(codex["periods"]) == codex_due, "Codex period mismatch")
                effective |= codex_due
        daily_limit = max(1, limit // 2) if codex and codex["operations"] else limit
        plan = suggest(rows, roots, now, effective & {"day"} if hybrid else effective,
                       touched, topics, pairs, files=files, managed=managed, limit=daily_limit)
        if hybrid and codex is not None:
            save(folder / "codex-proposal.json", encode(codex))
            plan = consolidate(rows, roots, now, files, managed or {}, plan, codex, limit=limit)
            effective -= set(plan["codex"]["deferred_periods"])
            plan["codex"]["context_items"] = codex.get("context_items", 0)
        if "day" not in effective:
            # A second pass on the same day must not consume unreviewed daily changes.
            plan["deferred"] = sorted(set(plan["deferred"]) | touched)
        if metadata != "paired":
            require(all(c["kind"] in {"move", "mirror", "index-mirror"} for c in plan["changes"]),
                    "No file evidence")
        receipt = rehearse(rows, plan, folder / "trial")
        require(revision(index(read())) == plan["base"], "Concurrent edit during analysis")
        result = {"status": "dry_run", "live_writes": 0, "due": sorted(due),
                  "effective": sorted(effective), "file_metadata": metadata, "nodes": len(by),
                  "paired_backup": backup is not None,
                  "touched": len(touched), "removed_from_source": len(removed),
                  "deferred": len(plan["deferred"]), "new_windows": computed,
                  "candidate_pairs": len(pairs), "changes": receipt["steps"],
                  "reasons": plan["reasons"], "rollback": receipt["rollback"],
                  "elapsed_s": round(time.monotonic() - start, 3)}
        if hybrid:
            result["codex"] = plan.get("codex", {"periods": [], "calls": 0, "accepted": 0,
                                                "rejected": 0})
            result["awaiting_codex"] = sorted(codex_due - effective)
            if codex is not None:
                result["codex_proposal_sha256"] = digest(encode(codex))
        proof = dict(result, backup_sha256=backup, journal_sha256=digest(encode(plan)),
                     previous=previous.get("receipt"))
        save(folder / "receipt.json", encode(proof))
        # A skipped weekly/monthly pass must remain due. A later paired input can recover it.
        for key in due - effective:
            new["clock"][key] = None if force else previous.get("clock", {}).get(key)
        new.update(roots=binding, revision=plan["base"], deferred=plan["deferred"],
                   generation=folder.name, receipt=digest(encode(proof)), backup_sha256=backup)
        checkpoint(cursor, new)
        return result


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--cache", type=Path)
    desktop = ap.add_mutually_exclusive_group()
    desktop.add_argument("--native", type=Path, help="Paired JSONL for file exclusions only")
    desktop.add_argument("--desktop", type=Path, help="Desktop OPML + JSONL directory for recovery")
    desktop.add_argument("--desktop-root", type=Path, help="Newest completed Desktop pair after sync")
    ap.add_argument("--evidence", type=Path, help="Verified recovery package for attachment bytes")
    ap.add_argument("--sha256", help="Previously recorded SHA-256 for the evidence manifest")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--hybrid", action="store_true")
    ap.add_argument("--codex-plan", type=Path)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--managed", type=Path, help="Private acknowledged ownership ledger")
    ap.add_argument("--bindings", type=Path, required=True)
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--model", type=Path)
    ap.add_argument("--prepare-desktop", action="store_true",
                    help="Before a due review, refresh stale local Desktop files only")
    ap.add_argument("--zone", required=True)
    ap.add_argument("--at", type=int, help="Local snapshot rehearsal only")
    args = ap.parse_args()
    require(not args.cache or args.at is None, "Clock injection forbidden for cache input")
    now = args.at if args.at is not None else int(time.time())

    def read():
        if args.cache:
            return cache_input(args.cache, int(time.time()))
        return json.loads(args.snapshot.read_bytes())["nodes"]

    bindings = json.loads(args.bindings.read_bytes())
    if args.prepare_desktop:
        require(args.cache and args.desktop_root and not args.at,
                "Desktop preparation requires a real sync")
        status = asyncio.run(prepare_desktop(args.cache, args.desktop_root, args.state,
                                             bindings, args.zone, force=args.force))
        print(json.dumps({"desktop": status, "live_writes": 0}))
        return
    require(args.model, "Review requires a local model")
    require(bool(args.evidence) == bool(args.sha256), "Incomplete attachment evidence")
    evidence = (args.evidence, args.sha256) if args.evidence else None
    native = [json.loads(row) for row in args.native.open(encoding="utf-8")] if args.native else None
    pair = latest_desktop_pair(args.desktop_root) if args.desktop_root else args.desktop
    print(json.dumps(run(read, bindings, private_directory(args.state), args.model, now,
                         args.zone, native=native, desktop=pair, evidence=evidence,
                         managed=json.loads(args.managed.read_bytes()) if args.managed else None,
                         limit=args.limit, hybrid=args.hybrid, force=args.force,
                         codex=json.loads(args.codex_plan.read_bytes()) if args.codex_plan else None)))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never pass file contents, paths or model/provider messages to service logs.
        print(json.dumps({"status": "blocked", "type": type(exc).__name__, "live_writes": 0}))
        raise SystemExit(2) from None
