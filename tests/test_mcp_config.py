import json
import os
import subprocess
import unittest
from unittest import mock

from workflowy_importer import mcp_config
from workflowy_importer.credentials import CredentialError, MCP_REFERENCE, MCP_FIELD

LINK = "http://127.0.0.1:42973/mcp/synthetic_token"
OLD = "http://127.0.0.1:42973/mcp/previous_token"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        environment = mock.patch.dict(os.environ, {"HOME": "/tmp"}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        def patch(attr, **kwargs):
            context = mock.patch.object(mcp_config, attr, **kwargs)
            self.addCleanup(context.stop)
            return context.start()

        self.configured = patch("mcp_reference_configured", return_value=True)
        self.reader = patch("load_mcp_url", return_value=LINK)
        self.proc = patch("subprocess")
        self.proc.TimeoutExpired = subprocess.TimeoutExpired
        self.run = self.proc.run

    def receipt(self, action):
        self.run.return_value = mock.Mock(returncode=0, stdout=json.dumps({
            "ref": MCP_REFERENCE, "field": MCP_FIELD, "action": action,
        }))

    def test_create_and_update_separate_entry_without_exposing_link(self):
        for existing in (True, False):
            with self.subTest(existing=existing), mock.patch.dict(os.environ, {
                "WORKFLOWY_API_KEY": "stale",
            }):
                self.reader.side_effect = [OLD, LINK] if existing else [LINK]
                self.receipt("updated" if existing else "created")
                self.run.reset_mock()
                mcp_config.store_mcp_link(LINK, prepared_create=not existing)
                self.run.assert_called_once()
                argv = self.run.call_args.args[0]
                self.assertTrue(argv[0].endswith("/.local/bin/op-runtime-set"))
                self.assertEqual(argv[1:], ["--ref", MCP_REFERENCE, "--field", MCP_FIELD,
                                            "--mode", "update" if existing else "create"])
                self.assertNotIn(LINK, str(argv))
                kwargs = self.run.call_args.kwargs
                self.assertEqual(kwargs["input"], LINK)
                self.assertTrue(kwargs["capture_output"])
                self.assertNotIn("timeout", kwargs)
                self.assertEqual(kwargs["encoding"], "utf-8")
                self.assertFalse({"OP_SERVICE_ACCOUNT_TOKEN", "WORKFLOWY_API_KEY"} & kwargs["env"].keys())

    def test_remote_or_automated_write_is_rejected(self):
        self.reader.return_value = OLD
        for marker in ("OP_SERVICE_ACCOUNT_TOKEN", "SSH_CLIENT", "SSH_CONNECTION", "OP_SESSION_mock"):
            with mock.patch.dict(os.environ, {marker: "synthetic"}), self.assertRaises(CredentialError):
                mcp_config.store_mcp_link(LINK)
        self.run.assert_not_called()

    def test_missing_reference_is_not_a_creation_request(self):
        self.configured.return_value = False
        for prepared in (False, True):
            with self.assertRaises(CredentialError):
                mcp_config.store_mcp_link(LINK, prepared_create=prepared)
        self.run.assert_not_called()

    def test_unchanged_link_skips_write(self):
        mcp_config.store_mcp_link(LINK)
        self.run.assert_not_called()

    def test_foreign_identity_stops_update(self):
        self.reader.return_value = OLD
        self.run.return_value = mock.Mock(returncode=0, stdout='{"ref":"unrelated"}')
        with self.assertRaises(CredentialError):
            mcp_config.store_mcp_link(LINK)
        self.run.assert_called_once()

    def test_readback_required(self):
        self.reader.return_value = OLD
        self.receipt("updated")
        with self.assertRaises(CredentialError):
            mcp_config.store_mcp_link(LINK)
        self.run.assert_called_once()

    def test_timeout_not_retried_or_disclosed(self):
        self.reader.return_value = OLD
        self.run.side_effect = subprocess.TimeoutExpired([LINK], 10)
        with self.assertRaises(CredentialError) as err:
            mcp_config.store_mcp_link(LINK)
        self.assertNotIn(LINK, str(err.exception))
        self.run.assert_called_once()
