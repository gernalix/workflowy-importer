"""Private Workflowy recovery inputs. No tree mutations or writes to the live cache."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .mcp_client import NativeMCPError, short_id


class RecoveryError(ValueError):
    """Fixed diagnostic only. Never include a path, tree content or provider response."""


def require(condition, reason: str) -> None:
    if not condition:
        raise RecoveryError(reason)


def private_directory(path: Path) -> Path:
    path = path.expanduser().absolute()
    require(path.resolve() == path, "Indirect path")
    require(not any((p / ".git").exists() for p in (path, *path.parents)), "Git destination")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    s = path.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & 0o077,
            "Expected an owner-only directory")
    return path


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode()


def save(path: Path, data: bytes) -> None:
    """Publish a complete file exclusively. A different existing file is never replaced."""
    folder = private_directory(path.parent)
    require(not path.is_symlink(), "Indirect output")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fchmod(tmp.fileno(), 0o400)
            os.fsync(tmp.fileno())
            os.link(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    require(path.read_bytes() == data, "Readback mismatch")


def index(rows: list[dict]) -> dict[str, dict]:
    require(isinstance(rows, list) and rows, "Empty or invalid export")
    require(all(isinstance(n, dict) and isinstance(n.get("id"), str) for n in rows),
            "Malformed node")
    require(len({short_id(n["id"]) for n in rows}) == len(rows), "Ambiguous identifiers")
    return {n["id"]: n for n in rows}


def read_native(folder: Path) -> list[dict]:
    with (folder / "stream.jsonl").open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def attachment_rows(native: list[dict]) -> list[dict]:
    return [n for n in native if any(k.startswith("s3_file_") for k in n["metadata"])]


def read_attachment(cache: Path, handle: str, result: dict) -> bytes:
    """Do not open arbitrary filenames returned by a provider or taken from notes."""
    require(isinstance(result, dict) and not result.get("err")
            and isinstance(result.get("res"), dict), "Attachment unavailable")
    path = cache / handle
    require(result["res"].get("local_file_path") == str(path)
            and path.resolve() == path, "Unexpected attachment path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                and before.st_size > 0, "Invalid attachment")
        data = stream.read()
        after = os.fstat(fd)
        require(len(data) == before.st_size == after.st_size
                and before.st_mtime_ns == after.st_mtime_ns, "Attachment changed")
        return data


async def pull_attachments(client, native: list[dict], cloud: list[dict], folder: Path,
                           cache: Path, batch_size: int = 4) -> list[dict]:
    """Use only IDs common to the authenticated REST and paired Desktop snapshots."""
    require(index(native).keys() == index(cloud).keys(), "Snapshot identity mismatch")
    require(1 <= batch_size <= 16, "Unsafe batch size")
    dest = private_directory(folder)
    rows = attachment_rows(native)
    records = []
    for pos in range(0, len(rows), batch_size):
        batch = rows[pos:pos + batch_size]
        requests = [{"tree_item_id": short_id(n["id"])} for n in batch]
        try:
            reply = await client._call("attachments_pull", {"requests": requests})
            results = reply.get("results")
            require(isinstance(results, list) and len(results) == len(batch),
                    "Unexpected attachment count")
        except NativeMCPError:
            results = [None] * len(batch)
        for node, req, result in zip(batch, requests, results, strict=True):
            record = {"id": node["id"], "deleted": bool(node["metadata"].get("s3_file_is_deleted"))}
            try:
                data = read_attachment(cache, req["tree_item_id"], result)
            except (OSError, RecoveryError):
                record["state"] = "unavailable"
            else:
                target = dest / node["id"]
                if not target.exists():
                    save(target, data)
                require(not target.is_symlink() and target.read_bytes() == data, "File conflict")
                record.update(state="verified", bytes=len(data), sha256=digest(data))
            records.append(record)
    return records
