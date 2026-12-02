from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from workflowy_importer.credentials import CredentialError
from workflowy_importer.mcp_client import (
    NativeMCP, NativeMCPError, NativeUnavailable, handles, named_handles,
    short_id, validate_url,
)
from workflowy_importer.router import Rename, RenamePlan, load_plan, rename

PARENT = "00000000-0000-4000-8000-000000000001"
NODE = "00000000-0000-4000-8000-000000000002"
LINK = "http://127.0.0.1:42973/mcp/synthetic_token"


class FakeAPI:
    def __init__(self):
        self.current = {NODE: "old"}
        self.writes = []

    def list_nodes(self, parent):
        assert parent == PARENT
        return [{"id": k, "name": v} for k, v in self.current.items()]

    def update_node(self, node_id, name):
        self.writes.append((node_id, name))
        self.current[node_id] = name


class FakeNative:
    def __init__(self, api):
        self.api = api
        self.title = "old"
        self.writes = []
        self.failure = None

    async def seek(self, start, **kwargs):
        assert start == short_id(PARENT)
        return '[000000000001]bullets "parent"\n[000000000002]·bullets ' + json.dumps(self.title)

    async def patch(self, requests):
        self.writes.extend(requests)
        if self.failure:
            raise self.failure
        self.api.current[NODE] = requests[0]["name"]


class NativeTests(unittest.IsolatedAsyncioTestCase):
    def test_validate_only_loopback(self):
        self.assertEqual(validate_url(LINK), LINK)
        for link in [
            "https://127.0.0.1:42973/mcp/token",
            "http://192.168.1.1:42973/mcp/token",
            "http://127.0.0.1:42973/mcp/token?x=1",
            "http://127.0.0.1:42973/mcp/token#x",
            "http://127.0.0.1:80/mcp/token",
            "http://127.0.0.1:42973@evil.example/mcp/token",
            "http://localhost:42973/mcp/token",
        ]:
            with self.subTest(link=link), self.assertRaises(CredentialError):
                validate_url(link)

    def test_handle_format_and_names(self):
        self.assertEqual(short_id(NODE), "000000000002")
        with self.assertRaises(ValueError):
            short_id("000000000002")
        raw = '[None]bullets "Home"\n[000000000001]·bullets "parent"\n[000000000002]··todo "a \\"quote\\""'
        self.assertEqual(handles(raw), [short_id(PARENT), short_id(NODE)])
        self.assertEqual(named_handles(raw)[short_id(NODE)], 'a "quote"')
        with self.assertRaises(NativeMCPError):
            named_handles(raw + "\n[000000000002]·bullets \"duplicate\"")

    async def test_structured_content_and_sanitized_error(self):
        session = mock.Mock()
        session.call_tool = mock.AsyncMock(return_value=SimpleNamespace(
            isError=False, structuredContent={"results": ["[000000000002]·bullets \"new\""]}
        ))
        client = NativeMCP(session)
        self.assertIn("new", await client.seek(short_id(PARENT), limit=3))
        await client.patch([{"replace": short_id(NODE), "name": "new"}])
        session.call_tool.side_effect = RuntimeError(LINK)
        with self.assertRaises(NativeMCPError) as caught:
            await client.patch([{"replace": short_id(NODE), "name": "new"}])
        self.assertNotIn(LINK, str(caught.exception))
        self.assertEqual(session.call_tool.await_count, 3)


class PlanTests(unittest.TestCase):
    def test_plan_rejects_duplicate_and_short_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "plan.json"
            edit = {"id": NODE, "expected_name": "old", "name": "new"}
            p.write_text(json.dumps({"parent_id": PARENT, "edits": [edit]}))
            self.assertEqual(load_plan(p).edits[0].node_id, NODE)
            for edits in ([edit, edit], [dict(edit, id=short_id(NODE))], [dict(edit, id=PARENT)]):
                p.write_text(json.dumps({"parent_id": PARENT, "edits": edits}))
                with self.assertRaises(ValueError):
                    load_plan(p)


class RouterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.native = FakeNative(self.api)
        self.plan = RenamePlan(PARENT, (Rename(NODE, "old", "new"),))
        self.configured = mock.patch("workflowy_importer.router.mcp_reference_configured", return_value=True)
        self.configured.start()
        self.addCleanup(self.configured.stop)

    def connector(self, error=None):
        @asynccontextmanager
        async def open_native():
            if error is not None:
                raise error
            yield self.native
        return mock.patch("workflowy_importer.router.connect_native", open_native)

    async def test_dry_run_no_write(self):
        with self.connector(AssertionError("no MCP on preview")):
            result = await rename(self.api, self.plan)
        self.assertEqual(result["planned"], 1)
        self.assertFalse(self.api.writes)

    async def test_native_first_verified(self):
        with self.connector():
            result = await rename(self.api, self.plan, apply=True)
        self.assertEqual((result["backend"], result["verified"]), ("mcp", 1))
        self.assertEqual(self.native.writes, [{"replace": short_id(NODE), "name": "new"}])
        self.assertFalse(self.api.writes)

    async def test_refused_before_write_falls_back(self):
        with self.connector(NativeUnavailable("refused")):
            result = await rename(self.api, self.plan, apply=True)
        self.assertEqual((result["backend"], result["verified"]), ("rest", 1))
        self.assertEqual(self.api.writes, [(NODE, "new")])

    async def test_forced_mcp_does_not_fall_back(self):
        with self.connector(NativeUnavailable("refused")), self.assertRaises(NativeUnavailable):
            await rename(self.api, self.plan, backend="mcp", apply=True)
        self.assertFalse(self.api.writes)

    async def test_vault_failure_and_stale_desktop_never_fall_back(self):
        with self.connector(CredentialError("vault unavailable")), self.assertRaises(CredentialError):
            await rename(self.api, self.plan, apply=True)
        self.native.title = "unsynced user edit"
        with self.connector(), self.assertRaisesRegex(RuntimeError, "Native target"):
            await rename(self.api, self.plan, apply=True)
        self.assertFalse(self.api.writes or self.native.writes)

    async def test_ambiguous_patch_never_falls_back(self):
        for error in (NativeMCPError("unknown result"), NativeUnavailable("lost after dispatch")):
            self.native.failure = error
            with self.connector(), self.assertRaises(NativeMCPError):
                await rename(self.api, self.plan, apply=True)
            self.assertFalse(self.api.writes)

    async def test_stale_cloud_aborts_before_native(self):
        self.api.current[NODE] = "changed"
        with self.connector(AssertionError("native not needed")), self.assertRaisesRegex(RuntimeError, "precondition"):
            await rename(self.api, self.plan, apply=True)
        self.assertFalse(self.api.writes or self.native.writes)
