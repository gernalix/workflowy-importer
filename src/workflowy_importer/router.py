"""Guarded bulk renames with native-first routing and independent cloud readback."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path

from .credentials import mcp_reference_configured
from .mcp_client import NativeUnavailable, connect_native, named_handles, short_id

MAX_EDITS = 1024


@dataclass(frozen=True)
class Rename:
    node_id: str
    expected_name: str
    name: str


@dataclass(frozen=True)
class RenamePlan:
    parent_id: str
    edits: tuple[Rename, ...]


def load_plan(path: Path) -> RenamePlan:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Could not read the rename plan as JSON") from None
    if not isinstance(data, dict) or set(data) != {"parent_id", "edits"}:
        raise ValueError("Plan requires exactly parent_id and edits")
    parent = data["parent_id"]
    if parent != "None":
        short_id(parent)
    raw = data["edits"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_EDITS:
        raise ValueError(f"Plan must contain 1–{MAX_EDITS} edits")
    edits = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"id", "expected_name", "name"}:
            raise ValueError("Each edit requires exactly id, expected_name and name")
        node_id = item["id"]
        handle = short_id(node_id)
        if (parent != "None" and handle == short_id(parent)) or handle in seen:
            raise ValueError("Duplicate or ambiguous edit ID")
        seen.add(handle)
        for key in ("expected_name", "name"):
            if not isinstance(item[key], str) or "\x00" in item[key]:
                raise ValueError("Node names must be strings without NUL")
        edits.append(Rename(node_id, item["expected_name"], item["name"]))
    return RenamePlan(parent, tuple(edits))


def index_children(rows: list[dict]) -> dict[str, str]:
    result = {}
    for row in rows:
        node_id, name = row.get("id"), row.get("name")
        if not isinstance(node_id, str) or not isinstance(name, str) or node_id in result:
            raise RuntimeError("Invalid or duplicate node IDs in cloud readback")
        result[node_id] = name
    return result


async def wait_cloud(api, parent: str, expected: dict[str, str], *, timeout: float = 25.0):
    """Poll only reads; never replay a write. Return counts and elapsed time."""
    start = time.perf_counter()
    while True:
        actual = index_children(await asyncio.to_thread(api.list_nodes, parent))
        count = sum(actual.get(k) == v for k, v in expected.items())
        elapsed = time.perf_counter() - start
        if count == len(expected) or elapsed >= timeout:
            return count, len(actual), elapsed
        await asyncio.sleep(min(0.5, max(0, timeout - elapsed)))


async def preflight_native(native, plan: RenamePlan, edits: tuple[Rename, ...]):
    expected = {short_id(edit.node_id): edit.expected_name for edit in edits}
    parent = "root" if plan.parent_id == "None" else short_id(plan.parent_id)
    got = named_handles(await native.seek(
        parent, limit=len(expected) + 2, depth=1,
        filters={"id_is_any": sorted(expected)},
        truncate=max(100, max(len(name) for name in expected.values()) + 1),
    ))
    if any(got.get(handle) != name for handle, name in expected.items()):
        raise RuntimeError("Native target or current name mismatch; no edits sent")


async def rename(api, plan: RenamePlan, *, backend: str = "auto", apply: bool = False):
    if backend not in {"auto", "mcp", "rest"}:
        raise ValueError("Unknown rename backend")
    actual = index_children(await asyncio.to_thread(api.list_nodes, plan.parent_id))
    if any(actual.get(edit.node_id) != edit.expected_name for edit in plan.edits):
        raise RuntimeError("Cloud precondition mismatch; no edits sent")
    edits = tuple(edit for edit in plan.edits if edit.name != edit.expected_name)
    if not apply or not edits:
        return {"apply": apply, "planned": len(edits), "verified": 0, "backend": None}
    expected = {e.node_id: e.name for e in edits}
    selected = "rest"
    start = time.perf_counter()
    if backend != "rest" and (backend == "mcp" or mcp_reference_configured()):
        mutation_started = False
        try:
            async with connect_native() as native:
                await preflight_native(native, plan, edits)
                start = time.perf_counter()
                mutation_started = True
                await native.patch([{"replace": short_id(e.node_id), "name": e.name} for e in edits])
                selected = "mcp"
        except NativeUnavailable:
            if backend == "mcp" or mutation_started:
                raise
            # This exception is reserved for failures before any mutation.
            selected = "rest"
    if selected == "rest":
        start = time.perf_counter()
        for edit in edits:
            await asyncio.to_thread(api.update_node, edit.node_id, edit.name)
    elapsed = time.perf_counter() - start
    verified, _, cloud_s = await wait_cloud(api, plan.parent_id, expected)
    if verified != len(expected):
        raise RuntimeError(f"{selected}: cloud confirmed {verified}/{len(expected)} changes; do not retry blindly")
    return {"apply": True, "backend": selected, "planned": len(edits),
            "verified": verified, "mutation_s": round(elapsed, 4),
            "cloud_verify_s": round(cloud_s, 4)}
