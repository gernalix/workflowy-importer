"""Existing cache service post-sync maintenance. Plans locally, applies through REST."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from functools import partial
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time

from workflowy_importer.api import WorkflowyClient
from workflowy_importer.credentials import load_api_key
from workflowy_importer.pkm_backup import (RecoveryError, attachment_rows, digest, encode, index, private_directory,
                                           pull_attachments, read_native, require, save)
from workflowy_importer.pkm_live import apply, rollback
from workflowy_importer.pkm_hybrid import remember_reviews
from workflowy_importer.pkm_recovery import paired_backup, verify
from workflowy_importer.pkm_review import changes, ownership
from workflowy_importer.pkm_sandbox import exclusive, transition
from workflowy_importer.mcp_client import NativeUnavailable, connect_native
from workflowy_pkm_review import cache_input, checkpoint, prepare_desktop, latest_desktop_pair
from workflowy_pkm_codex import advise


def read(path):
    return json.loads(path.read_bytes())


def managed_after(rows, plan, result, managed):
    simulated = transition(rows, plan)
    ledger = ownership(simulated, plan, managed)
    mapping = result["mapping"]

    def remap(value):
        if isinstance(value, str):
            return mapping.get(value, value)
        if isinstance(value, list):
            return [remap(v) for v in value]
        if isinstance(value, dict):
            return {remap(k): remap(v) for k, v in value.items()}
        return value

    ledger = remap(ledger)
    if plan.get("codex_reviewed"):
        ledger = remember_reviews(ledger, result["rows"], plan["at"], plan["codex_reviewed"])
    return ledger


class DesktopClosed(RuntimeError):
    """Keep the review due. Do not select another transport or read a credential."""


def desktop_absent():
    """A missing marker alone cannot prove that the local app is closed."""
    profile = Path.home() / ".config/WorkFlowy"
    try:
        if (profile.resolve() != profile or not profile.is_dir()
                or profile.stat().st_uid != os.getuid()):
            return False
        for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            try:
                (profile / name).lstat()
            except FileNotFoundError:
                continue
            return False
        # Match only this user's process names. Never examine command lines.
        check = subprocess.run(
            ["/usr/bin/pgrep", "-i", "-u", str(os.getuid()), "^workflowy"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={"LC_ALL": "C"}, timeout=2, check=False,
        )
        return check.returncode == 1
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return False


def last_refusal(marker):
    """Zero for no previous failure, None when the hint must be left alone."""
    try:
        info = marker.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o077 or info.st_size > 64):
            return None
        value = read(marker)
        if (isinstance(value, dict) and set(value) == {"at"}
                and type(value["at"]) is int and value["at"] > 0):
            return value["at"]
    except FileNotFoundError:
        return 0
    except (OSError, ValueError):
        pass
    return None


@asynccontextmanager
async def review_desktop(state):
    """Only delay repeat scheduled lookups after an unavailable native connection."""
    marker = state / "desktop-unavailable.json"
    previous = last_refusal(marker)
    if previous and 0 <= time.time() - previous < 7200 and desktop_absent():
        raise DesktopClosed
    async with AsyncExitStack() as stack:
        try:
            client = await stack.enter_async_context(connect_native())
        except NativeUnavailable:
            if previous is not None:
                with suppress(OSError, RecoveryError):
                    checkpoint(marker, {"at": int(time.time())})
            raise
        if previous:
            with suppress(OSError):
                marker.unlink()
        # A failure during an operation cannot be classified as an absent app.
        yield client


def desktop_connector(state, *, hybrid, force):
    if (hybrid and not force and os.environ.get("INVOCATION_ID")
            and os.environ.get("SYSTEMD_EXEC_PID") == str(os.getpid())):
        return partial(review_desktop, state)
    return connect_native


async def file_evidence(rows, pair, state, *, connector=connect_native):
    native = read_native(pair)
    if not attachment_rows(native):
        return None
    async with connector() as client:
        stage = Path(tempfile.mkdtemp(prefix="attachments-", dir=state))
        records = await pull_attachments(client, native, rows, stage / "pulled",
                                         Path.home() / ".config/WorkFlowy/attachments")
    package = stage / "verified"
    sha = paired_backup(rows, pair, package, fresh=(stage / "pulled", records))
    return package, sha


def restore_cursor(cursor, prior):
    if prior:
        checkpoint(cursor, prior)
    else:
        cursor.unlink(missing_ok=True)


def cycle(args):
    state = private_directory(args.state)
    review = private_directory(state / "review")
    with exclusive(state):
        pending = state / "pending.json"
        cursor = review / "last.json"
        if pending.exists():
            interrupted = read(pending)
            current = read(cursor) if cursor.exists() else {}
            if current != interrupted["prior"]:
                folder = review / current["generation"]
                require(not (folder / "live/started.json").exists(),
                        "Unresolved maintenance transaction")
            restore_cursor(cursor, interrupted["prior"])
            pending.unlink()
        prior = read(cursor) if cursor.exists() else {}
        rows = cache_input(args.cache, int(time.time()))
        now = int(time.time())
        force_file = state / "force-review.json"
        force = force_file.is_file()
        require(not force_file.is_symlink(), "Invalid force marker")
        hints = read(force_file).get("secondary_hints", {}) if force else {}
        require(isinstance(hints, dict) and (not hints or args.hybrid), "Invalid secondary hints")
        due = changes(rows, prior, now, args.zone)[0]
        if force:
            due = {"month"} if hints else {"day", "week", "month"}
        if not due:
            return {"status": "not_due", "live_writes": 0}
        roots = read(args.bindings)
        connector = desktop_connector(state, hybrid=args.hybrid, force=force)
        asyncio.run(prepare_desktop(args.cache, args.desktop_root, review, roots, args.zone,
                                    force=force, connector=connector))
        pair = latest_desktop_pair(args.desktop_root)
        evidence = asyncio.run(file_evidence(rows, pair, state, connector=connector))
        ledger = state / "managed.json"
        managed = read(ledger) if ledger.exists() else {}
        codex_plan = None
        codex_due = due & {"week", "month"}
        if args.hybrid and codex_due:
            native = read_native(pair)
            files = {r["id"] for r in attachment_rows(native)}
            # Use only the paired snapshot, filtered content and pseudonymous handles.
            try:
                from workflowy_importer.pkm_recovery import reconcile
                reconcile(native, rows, [n for n in rows if n["parent_id"] is None],
                          (pair / "backup.opml").read_bytes())
                attempt = Path(tempfile.mkdtemp(prefix="codex-", dir=state))
                codex_plan = advise(rows, roots, now, files, managed, codex_due, attempt, hints=hints)
            except Exception:
                if "day" not in due or force:
                    raise
                # Preserve the weekly and monthly clocks, but complete local daily work.
        # The pending marker covers crashes anywhere from planning through cursor publication.
        save(pending, encode({"prior": prior, "at": int(time.time())}))
        command = [str(Path(__file__).with_name("workflowy-semantic")), "--review",
                   "--cache", str(args.cache), "--desktop-root", str(args.desktop_root),
                   "--bindings", str(args.bindings), "--state", str(review),
                   "--model", str(args.model), "--zone", args.zone, "--limit", "10"]
        if args.hybrid:
            command += ["--hybrid"]
        if force:
            command += ["--force"]
        if codex_plan:
            command += ["--codex-plan", str(codex_plan)]
        if ledger.exists():
            command += ["--managed", str(ledger)]
        if evidence:
            command += ["--evidence", str(evidence[0]), "--sha256", evidence[1]]
        elif args.evidence:
            command += ["--evidence", str(args.evidence), "--sha256", args.sha256]
        isolated = ["/usr/bin/bwrap", "--die-with-parent", "--unshare-net",
                    "--unshare-pid", "--new-session", "--ro-bind", "/", "/",
                    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                    "--bind", str(review), str(review), *command]
        try:
            proc = subprocess.run(isolated, capture_output=True, text=True, timeout=600)
            require(proc.returncode == 0, "Semantic planner failed")
        except Exception:
            # The isolated planner has no access to the mutation client.
            restore_cursor(cursor, prior)
            pending.unlink()
            raise
        new = read(cursor)
        require(new != prior, "No new verified review")
        folder = review / new["generation"]
        report = read(folder / "receipt.json")
        plan = read(folder / "trial/journal.json")
        before = read(folder / "trial/before.json")
        if isinstance(before, dict):
            before = before["nodes"]
        require(report["status"] == "dry_run" and report["paired_backup"]
                and digest((folder / "receipt.json").read_bytes()) == new["receipt"]
                and digest(encode(plan)) == report["journal_sha256"], "Unverified proposal")
        verify(folder / "backup", report["backup_sha256"])
        require(index(before) == index(read(folder / "backup/export.json")["nodes"]),
                "Backup differs from proposed input")
        journal = private_directory(folder / "live")
        try:
            with WorkflowyClient(load_api_key(provider="1password"), timeout=90) as api:
                # A no-op cycle still verifies the authenticated outline.
                result = apply(api, before, plan, journal)
        except Exception:
            if not (journal / "started.json").exists():
                restore_cursor(cursor, prior)
                pending.unlink()
            raise
        checkpoint(ledger, managed_after(before, plan, result, managed))
        save(folder / "live-receipt.json", encode({"status": "applied", "writes": result["writes"],
                                                  "receipt": new["receipt"]}))
        pending.unlink()
        if force:
            force_file.unlink()
        outcome = {"status": "applied", "live_writes": result["writes"],
                   "due": report["effective"], "new_windows": report["new_windows"]}
        if args.hybrid:
            outcome.update(codex=report["codex"], awaiting_codex=report["awaiting_codex"])
        return outcome


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--desktop-root", type=Path)
    parser.add_argument("--bindings", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--zone", default="Europe/Copenhagen")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--hybrid", action="store_true")
    parser.add_argument("--rollback", type=Path)
    args = parser.parse_args()
    if args.rollback:
        with WorkflowyClient(load_api_key(provider="1password"), timeout=90) as api:
            print(json.dumps({"rolled_back": rollback(api, args.rollback)}))
        return
    require(all((args.cache, args.desktop_root, args.bindings, args.state, args.model)),
            "Missing configuration")
    require(bool(args.evidence) == bool(args.sha256), "Incomplete attachment evidence")
    print(json.dumps(cycle(args)))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "blocked", "type": type(exc).__name__}))
        raise SystemExit(2) from None
