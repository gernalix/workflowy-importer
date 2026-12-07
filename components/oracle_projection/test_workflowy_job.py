"""Integration contracts for the preserved Oracle entrypoint, no live adapters."""
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


class JobTests(unittest.TestCase):
    def run_job(self, root, *, payload=None, failure=False):
        root = Path(root)
        state = {
            "WORKFLOWY_API_KEY": "synthetic-not-a-credential",
            "WORKFLOWY_API_URL": "https://workflowy.invalid/fixture",
            "WORKFLOWY_JSON_DIR": str(root / "backups"),
            "WORKFLOWY_JSON_LATEST": str(root / "current.json"),
            "WORKFLOWY_DB_PATH": str(root / "warehouse.db"),
            "WORKFLOWY_DAYS_OUTPUT": str(root / "days.json"),
        }
        seen = {"queries": [], "notifications": []}

        def fetch(url, *, headers, timeout):
            self.assertEqual(url, state["WORKFLOWY_API_URL"])
            self.assertEqual(headers["Authorization"], "Bearer synthetic-not-a-credential")
            seen["queries"].append((url, timeout))
            return types.SimpleNamespace(status_code=503 if failure else 200, json=lambda: payload)

        spec = importlib.util.spec_from_file_location(
            "oracle_test_job", Path(__file__).with_name("workflowy_job.py")
        )
        self.assertIsNotNone(spec and spec.loader)
        requests = types.SimpleNamespace(get=fetch)
        telegram = types.SimpleNamespace(
            notify=lambda message, *, prefix: seen["notifications"].append((message, prefix))
        )
        with patch.dict(sys.modules, {"requests": requests, "telegram_notify": telegram}), patch.dict(
            os.environ, state, clear=True
        ):
            job = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(job)
            if failure:
                with self.assertRaises(job.ImportFailure) as error:
                    job.main()
                self.assertEqual(str(error.exception), job.FAILURE_MESSAGE)
            else:
                self.assertEqual(job.main(), 0)
        self.assertEqual(len(seen["queries"]), 1)
        self.assertEqual(len(seen["notifications"]), 1)
        return seen

    def test_api_snapshot_preserves_provenance_and_projects_the_same_calendar(self):
        day_id = "00000000-0000-0000-0000-000000000001"
        payload = {"items": [
            {"id": "calendar", "name": "📆 Calendar"},
            {"id": "year", "name": "2026", "parent_id": "calendar"},
            {"id": "month", "name": "Dec", "parent_id": "year"},
            {"id": day_id, "name": '<time startYear="2026" startMonth="12" startDay="4"></time>',
             "parent_id": "month", "modifiedAt": 5},
        ]}
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            self.run_job(root, payload=payload)
            backup, = (root / "backups").glob("*.json")
            self.assertEqual(json.loads(backup.read_text()), payload)
            self.assertEqual(json.loads((root / "current.json").read_text()), payload)
            self.assertEqual(json.loads((root / "days.json").read_text())["workflowy_days"],
                             [{"date": "2026-12-04", "node_id": day_id}])
            with closing(sqlite3.connect(root / "warehouse.db")) as db:
                self.assertEqual(db.execute(
                    "select source_json from workflowy_nodes where id=?", (day_id,)
                ).fetchone(), (str(backup),))
                self.assertEqual(db.execute("select date,node_id from workflowy_days").fetchall(),
                                 [("2026-12-04", day_id)])
                self.assertEqual(db.execute("select status,items_total from workflowy_import_runs").fetchone(),
                                 ("OK", 4))

    def test_api_failure_leaves_existing_feed_and_snapshot_untouched(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            for name in ("days.json", "current.json"):
                (root / name).write_text("fixture previous content")
            seen = self.run_job(root, failure=True)
            self.assertFalse((root / "backups").exists())
            for name in ("days.json", "current.json"):
                self.assertEqual((root / name).read_text(), "fixture previous content")
            with closing(sqlite3.connect(root / "warehouse.db")) as db:
                self.assertEqual(db.execute("select status from workflowy_import_runs").fetchone(), ("ERROR",))
            self.assertNotIn("synthetic-not-a-credential", str(seen["notifications"]))
