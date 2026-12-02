"""Explicit, disposable benchmark; never touch pre-existing nodes."""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from .api import WorkflowyAPIError
from .mcp_client import connect_native, handles, named_handles, short_id
from .router import index_children, wait_cloud


async def run_benchmark(api, *, nodes: int = 16, emit=print):
    if not 16 <= nodes <= 1024:
        raise ValueError("Benchmark requires 16–1024 nodes")
    label = "WF BENCH MCP TEMP " + uuid.uuid4().hex[:12]
    root_id = None
    root_handle = None
    fixture_ids = {}
    allowed = re.compile(r"WF BENCH (?:init|rest-seq|rest-par4|mcp-single|mcp-bulk) [0-9]{4}")
    results = []
    async with connect_native() as native:
        async def find_root():
            txt = await native.seek("root", limit=3, depth=1,
                                    filters={"text_contains_any": [label]}, truncate=100)
            ids = [m.group(1) for m in re.finditer(r"^\s*\[([0-9a-f]{12})\].*$", txt, re.M)
                   if label in m.group(0)]
            if len(ids) != 1:
                return None
            return ids[0]

        async def measure(method, changes, write):
            start = time.perf_counter()
            await write()
            elapsed = time.perf_counter() - start
            local_verified = None
            if method.startswith("mcp"):
                txt = await native.seek(root_handle, limit=nodes + 2, truncate=100)
                current = named_handles(txt)
                local_verified = sum(current.get(short_id(k)) == v for k, v in changes.items())
                if local_verified != len(changes):
                    raise RuntimeError("Native benchmark readback incomplete; no replay")
            count, _, sync_s = await wait_cloud(api, root_id, changes)
            row = {"method": method, "nodes": len(changes),
                   "verified": count, "local_verified": local_verified, "mutation_s": round(elapsed, 4),
                   "cloud_verify_s": round(sync_s, 4),
                   "nodes_per_minute": round(60 * count / max(elapsed, 1e-9), 1),
                   "cloud_inclusive_per_minute": round(60 * count / max(elapsed + sync_s, 1e-9), 1)}
            emit(row)
            if count != len(changes):
                raise RuntimeError("Benchmark readback incomplete; no replay")
            results.append(row)

        try:
            anchors = handles(await native.seek("root", limit=2, depth=1, truncate=1))
            if not anchors:
                raise RuntimeError("No verified root-level insertion anchor")
            # Insertion adds a sibling only. No existing title/content is changed.
            emit({"fixture_label": label, "nodes": nodes})
            await native.patch([{"insert_before": anchors[0], "items": [
                {"name": label, "expanded": False, "children": [
                    {"name": f"WF BENCH init {i:04}"} for i in range(nodes)
                ]}
            ]}])
            root_handle = await find_root()
            if not root_handle:
                raise RuntimeError("Benchmark root not uniquely located")
            for _ in range(50):
                rows = await asyncio.to_thread(api.list_nodes, "None")
                roots = [r for r in rows if r.get("name") == label]
                if len(roots) == 1 and short_id(roots[0]["id"]) == root_handle:
                    root_id = roots[0]["id"]
                    break
                await asyncio.sleep(0.5)
            if not root_id:
                raise RuntimeError("Benchmark root not confirmed in cloud")
            for _ in range(50):
                rows = await asyncio.to_thread(api.list_nodes, root_id)
                actual = index_children(rows)
                initial = {f"WF BENCH init {i:04}" for i in range(nodes)}
                if len(actual) == nodes and set(actual.values()) == initial:
                    fixture_ids = {int(name.rsplit(" ", 1)[-1]): node for node, name in actual.items()}
                    break
                await asyncio.sleep(0.5)
            if set(fixture_ids) != set(range(nodes)):
                raise RuntimeError("Benchmark children not confirmed in cloud")

            def changes(prefix, count):
                return {fixture_ids[i]: f"WF BENCH {prefix} {i:04}" for i in range(count)}

            seq = changes("rest-seq", 16)
            async def rest_seq():
                for node_id, name in seq.items():
                    await asyncio.to_thread(api.update_node, node_id, name)
            await measure("rest-seq16", seq, rest_seq)

            par = changes("rest-par4", 16)
            def parallel():
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(lambda p: api.update_node(*p), par.items()))
            await measure("rest-par4-16", par, lambda: asyncio.to_thread(parallel))

            # Verify Desktop has caught up with the API changes before writing.
            target_ids = {short_id(node_id) for node_id in par}
            for _ in range(50):
                txt = await native.seek(root_handle, limit=nodes + 2)
                if target_ids <= set(handles(txt)) and all(name in txt for name in par.values()):
                    break
                await asyncio.sleep(0.5)
            else:
                raise RuntimeError("Desktop did not confirm REST edits")

            single = changes("mcp-single", 16)
            async def native_single():
                for node_id, name in single.items():
                    await native.patch([{"replace": short_id(node_id), "name": name}])
            await measure("mcp-single16", single, native_single)

            for count in sorted({16, nodes}):
                bulk = changes("mcp-bulk", count)
                # Change text even in the larger batch; avoid measuring no-ops.
                if count > 16:
                    bulk = changes("mcp-single", count)
                await measure(f"mcp-bulk{count}", bulk, lambda: native.patch([
                    {"replace": short_id(node_id), "name": name} for node_id, name in bulk.items()
                ]))
        finally:
            # Cleanup only the uniquely identified synthetic fixture, with an
            # exact set of descendants and expected benchmark-only cloud names.
            if root_handle is None:
                root_handle = await find_root()
            if root_handle and root_id and fixture_ids:
                txt = await native.seek(root_handle, limit=nodes + 2, truncate=100)
                expected_ids = {root_handle} | {short_id(n) for n in fixture_ids.values()}
                rows = await asyncio.to_thread(api.list_nodes, root_id)
                actual = index_children(rows)
                if (set(handles(txt)) == expected_ids and len(handles(txt)) == len(expected_ids)
                        and set(actual) == set(fixture_ids.values())
                        and all(allowed.fullmatch(name) for name in actual.values())
                        and label in txt
                        and (await asyncio.to_thread(api.get_node, root_id)).get("name") == label):
                    await native.patch([{"delete": root_handle, "recursively": True}])
                    for _ in range(50):
                        try:
                            await asyncio.to_thread(api.get_node, root_id)
                        except WorkflowyAPIError as error:
                            if error.status_code != 404:
                                raise
                            emit({"cleanup": "HTTP 404", "removed": nodes + 1})
                            break
                        await asyncio.sleep(0.5)
                    else:
                        raise RuntimeError(f"Cleanup not confirmed: {label}")
                else:
                    raise RuntimeError(f"Cleanup guard refused: {label}")
            elif root_handle:
                raise RuntimeError(f"Fixture may remain; inspect manually: {label}")
    return results
