from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workflowy_importer.credentials import CredentialError, MCP_FIELD, MCP_REFERENCE
from workflowy_importer.mcp_config import store_mcp_link

LINK = "http://127.0.0.1:42973/mcp/synthetic_token"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.path = self.home / ".config/bws/references.json"
        self.path.parent.mkdir(parents=True)
        self.config = {"host": "fedora", "projectId": "project",
                       "references": {"FEDORA_WORKFLOWY_ENV": {"id": "existing"}},
                       "readOnlyReferences": {}}
        self.path.write_text(json.dumps(self.config))
        self.path.chmod(0o600)
        self.receipt = {"id": "native", "key": MCP_REFERENCE,
                        "projectId": "project", "revisionDate": "revision"}
        self.addCleanup(mock.patch.stopall)
        mock.patch("workflowy_importer.mcp_config.Path.home", return_value=self.home).start()
        self.entry = mock.patch("workflowy_importer.mcp_config._entry", return_value=self.receipt).start()
        mock.patch("workflowy_importer.mcp_config.load_mcp_url", return_value=LINK).start()

    def test_separate_reference_preserves_existing_and_never_stores_link_on_disk(self):
        store_mcp_link(LINK)
        self.entry.assert_called_once()
        self.assertEqual(self.entry.call_args.args, ("create",))
        self.assertEqual(self.entry.call_args.kwargs["payload"]["value"], f"{MCP_FIELD}={LINK}\n")
        data = self.path.read_text()
        self.assertNotIn(LINK, data)
        self.assertEqual(json.loads(data)["references"], {
            "FEDORA_WORKFLOWY_ENV": {"id": "existing"}, MCP_REFERENCE: {"id": "native"},
        })

    def test_rotation_uses_revision_and_preserves_reference(self):
        self.config["references"][MCP_REFERENCE] = {"id": "native"}
        self.path.write_text(json.dumps(self.config))
        before = self.path.read_bytes()
        store_mcp_link(LINK)
        self.assertEqual(self.entry.call_args_list[0].args, ("inspect",))
        self.assertEqual(self.entry.call_args_list[1].args, ("update",))
        self.assertEqual(self.entry.call_args_list[1].kwargs["payload"]["expectedRevision"], "revision")
        self.assertEqual(self.path.read_bytes(), before)

    def test_foreign_identity_stops_update(self):
        self.config["references"][MCP_REFERENCE] = {"id": "native"}
        self.path.write_text(json.dumps(self.config))
        self.entry.return_value = dict(self.receipt, key="unrelated")
        with self.assertRaises(CredentialError):
            store_mcp_link(LINK)
        self.assertEqual(self.entry.call_count, 1)
