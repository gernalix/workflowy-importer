from __future__ import annotations

import json
import unittest
from contextlib import asynccontextmanager
from unittest import mock

from workflowy_importer.api import WorkflowyAPIError
from workflowy_importer.benchmark import run_benchmark
from workflowy_importer.mcp_client import short_id

ANCHOR = "00000000-0000-4000-8000-000000000001"
ROOT = "00000000-0000-4000-8000-000000000002"


class FakeTree:
    def __init__(self):
        self.root_name = None
        self.children = {}
        self.deleted = False

    def list_nodes(self, parent):
        if parent == "None":
            result = [{"id": ANCHOR, "name": "untouched"}]
            if self.root_name is not None:
                result.append({"id": ROOT, "name": self.root_name})
            return result
        assert parent == ROOT
        return [{"id": k, "name": v} for k, v in self.children.items()]

    def get_node(self, node):
        assert node == ROOT
        if self.deleted:
            raise WorkflowyAPIError("not found", status_code=404)
        return {"id": ROOT, "name": self.root_name}

    def update_node(self, node, name):
        assert node in self.children
        self.children[node] = name

    async def patch(self, requests):
        for req in requests:
            if "insert_before" in req:
                assert req["insert_before"] == short_id(ANCHOR)
                assert self.root_name is None
                item = req["items"][0]
                self.root_name = item["name"]
                for i, child in enumerate(item["children"]):
                    self.children[f"00000000-0000-4000-8000-{i+100:012x}"] = child["name"]
            elif "replace" in req:
                targets = [k for k in self.children if short_id(k) == req["replace"]]
                assert len(targets) == 1
                self.children[targets[0]] = req["name"]
            else:
                assert req == {"delete": short_id(ROOT), "recursively": True}
                self.deleted = True
                self.root_name = None
                self.children.clear()

    async def seek(self, start, **kwargs):
        if start == "root":
            if kwargs.get("filters"):
                return "" if self.root_name is None else f"[{short_id(ROOT)}]·bullets {json.dumps(self.root_name)}"
            return f'[None]bullets "Home"\n[{short_id(ANCHOR)}]·bullets "untouched"'
        assert start == short_id(ROOT)
        return "\n".join([f"[{short_id(ROOT)}]bullets {json.dumps(self.root_name)}"] + [
            f"[{short_id(k)}]·bullets {json.dumps(v)}" for k, v in self.children.items()
        ])


class BenchmarkTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_benchmark_logic_offline_and_guarded_cleanup(self):
        tree = FakeTree()

        @asynccontextmanager
        async def open_native():
            yield tree

        output = []
        with mock.patch("workflowy_importer.benchmark.connect_native", open_native):
            results = await run_benchmark(tree, nodes=32, emit=output.append)
        self.assertEqual([r["method"] for r in results], [
            "rest-seq16", "rest-par4-16", "mcp-single16", "mcp-bulk16", "mcp-bulk32",
        ])
        self.assertEqual([r["verified"] for r in results], [16, 16, 16, 16, 32])
        self.assertEqual([r["local_verified"] for r in results], [None, None, 16, 16, 32])
        self.assertEqual(output[-1], {"cleanup": "HTTP 404", "removed": 33})
        self.assertEqual(tree.list_nodes("None"), [{"id": ANCHOR, "name": "untouched"}])

    async def test_cleanup_refuses_unexpected_descendant(self):
        tree = FakeTree()
        original = tree.patch

        async def patch(requests):
            await original(requests)
            if requests[0].get("replace") and requests[0]["name"].startswith("WF BENCH mcp-bulk"):
                tree.children["00000000-0000-4000-8000-000000009999"] = "not benchmark data"

        tree.patch = patch

        @asynccontextmanager
        async def open_native():
            yield tree

        with mock.patch("workflowy_importer.benchmark.connect_native", open_native):
            with self.assertRaisesRegex(RuntimeError, "Cleanup guard refused"):
                await run_benchmark(tree, nodes=16, emit=lambda _: None)
        self.assertFalse(tree.deleted)
        self.assertIn("not benchmark data", tree.children.values())
