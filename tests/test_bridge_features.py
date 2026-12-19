from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from workflowy_importer.automation import classify
from workflowy_importer.cache import connect, duplicate_groups, refresh_cache, search
from workflowy_importer.chatgpt import conversation_to_markdown
from workflowy_importer.credentials import CredentialError, load_api_key
from workflowy_importer.links import workflowy_url
from workflowy_importer.bridge_cli import _ensure_daily_mirrors, _ensure_mirror


class CredentialTests(unittest.TestCase):
    def setUp(self):
        # These tests exercise legacy file precedence, never desktop credentials.
        for name, kwargs in (
            ("_onepassword_configured", {"return_value": False}),
            ("_onepassword_credential", {"side_effect": AssertionError("live vault access forbidden in legacy tests")}),
            ("_systemd_credential", {"return_value": None}),
            ("_secret_service_lookup", {"return_value": None}),
        ):
            patcher = mock.patch("workflowy_importer.credentials." + name, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)
        environment = mock.patch.dict(os.environ, {"WORKFLOWY_CREDENTIAL_PROVIDER": "auto"})
        environment.start()
        self.addCleanup(environment.stop)

    def test_secret_file_0600_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "key"
            p.write_text("secret\n", encoding="utf-8")
            p.chmod(0o600)
            os.environ["WF_TEST_KEY"] = "env-secret"
            self.assertEqual(
                load_api_key(
                    secret_file=p,
                    env_var="WF_TEST_KEY",
                ),
                "secret",
            )

    def test_bad_permissions_do_not_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "key"
            p.write_text("secret", encoding="utf-8")
            p.chmod(0o644)
            os.environ["WF_TEST_KEY"] = "env-secret"
            with self.assertRaises(CredentialError):
                load_api_key(
                    secret_file=p,
                    env_var="WF_TEST_KEY",
                )


class CacheTests(unittest.TestCase):
    def test_connection_waits_for_transient_writer_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "cache.sqlite")
            self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0], 30000)
            db.close()

    def test_refresh_search_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "cache.sqlite")
            refresh_cache(
                db,
                [
                    {
                        "id": "11111111-1111-1111-1111-111111111111",
                        "parent_id": None,
                        "name": "Alpha",
                        "note": "needle",
                        "priority": 1,
                        "completed": False,
                        "data": {"layoutMode": "bullets"},
                    },
                    {
                        "id": "22222222-2222-2222-2222-222222222222",
                        "parent_id": None,
                        "name": " alpha ",
                        "note": None,
                        "priority": 2,
                        "completed": False,
                        "data": {"layoutMode": "bullets"},
                    },
                ],
            )
            self.assertEqual(search(db, "needle")[0]["name"], "Alpha")
            self.assertEqual(len(duplicate_groups(db)[0][1]), 2)
            db.close()


class RoutingTests(unittest.TestCase):
    def test_explicit_rule_then_safe_default(self):
        cfg = {
            "default": "inbox",
            "rules": [
                {
                    "name": "bug",
                    "contains": ["personalhub", "bug"],
                    "destination": "ph",
                    "mirror_today": True,
                }
            ],
        }
        decision = classify("Bug in PersonalHub", cfg)
        self.assertEqual(decision.destination, "ph")
        self.assertTrue(decision.mirror_today)
        self.assertEqual(
            classify("ambiguous thought", cfg).destination,
            "inbox",
        )


class LinkTests(unittest.TestCase):
    def test_full_uuid_to_short_workflowy_url(self):
        self.assertEqual(
            workflowy_url(
                "6ed4b9ca-256c-bf2e-bd70-d8754237b505"
            ),
            "https://workflowy.com/#/d8754237b505",
        )


class EnsureMirrorTests(unittest.TestCase):
    def test_repeat_run_reuses_same_daily_mirror(self):
        class FakeClient:
            def __init__(self):
                self.mirror_calls = 0

            def resolve_target_id(self, target):
                self.assert_target = target
                return "daily-parent"

            def mirror_node(self, node_id, parent_id):
                self.mirror_calls += 1
                return ("mirror-1", node_id)

            def get_node(self, node_id):
                return {"id": node_id, "parent_id": "daily-parent"}

        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "cache.sqlite3")
            client = FakeClient()
            first = _ensure_mirror(
                client,
                db,
                node_id="c2-root",
                parent="today",
            )
            second = _ensure_mirror(
                client,
                db,
                node_id="c2-root",
                parent="today",
            )
            self.assertTrue(first["created"])
            self.assertFalse(second["created"])
            self.assertEqual(client.mirror_calls, 1)
            db.close()


class ChatGPTTests(unittest.TestCase):
    def test_export_path_to_markdown(self):
        conv = {
            "title": "Example",
            "current_node": "a",
            "mapping": {
                "a": {
                    "parent": "b",
                    "message": {
                        "author": {"role": "assistant"},
                        "content": {"parts": ["answer"]},
                    },
                },
                "b": {
                    "parent": None,
                    "message": {
                        "author": {"role": "user"},
                        "content": {"parts": ["question"]},
                    },
                },
            },
        }
        md = conversation_to_markdown(conv)
        self.assertIn("# Example", md)
        self.assertLess(
            md.index("## User"),
            md.index("## Assistant"),
        )


if __name__ == "__main__":
    unittest.main()
