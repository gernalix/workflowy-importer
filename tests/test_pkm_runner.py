"""Offline driver checks. No optional model packages, network, credentials or services."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_pkm_review import DAY, NOW, ROOTS, ZONE, index, key, sample
from workflowy_importer.cache import connect, refresh_cache
from workflowy_importer.pkm_backup import RecoveryError, digest
from workflowy_importer.pkm_sandbox import ancestry

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
    import workflowy_pkm_review as runner
    import workflowy_pkm_codex as advisor
    from workflowy_pkm_live import managed_after
    from workflowy_pkm_semantic import documents, windows


def native_rows(rows):
    by = index(rows)
    return [{"id": n["id"], "name": n["name"], "note": n["note"],
             "depth": len(ancestry(by, n["id"])) - 1, "parent_id": n["parent_id"] or "None",
             "metadata": {"s3_file_name": "example.png"} if n["id"] == key(20) else {},
             "completed_at": n["completedAt"]} for n in rows]


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.rows = sample()

    def drive(self, at=NOW, *, read=None, paired=True):
        topics = {key(i): ["action", "howto"] for i in [9, 10, 11, 20, 21]}
        pairs = [(key(16), key(17), 1.)]
        with patch.object(runner, "analyze", return_value={"computed": 1}), \
                patch.object(runner, "classify", return_value=(topics, pairs)):
            return runner.run(read or (lambda: self.rows), ROOTS, self.root, self.root / "model",
                              at, ZONE, native=native_rows(self.rows) if paired else None)

    def test_one_run_per_period_backup_then_reversal(self):
        result = self.drive()
        self.assertEqual(result["status"], "dry_run")
        self.assertTrue(result["rollback"])
        self.assertEqual(result["live_writes"], 0)
        self.assertEqual(result["deferred"], 1)
        cursor = self.root / "last.json"
        initial = cursor.read_bytes()
        run = self.root / json.loads(initial)["generation"]
        for file in ("export.json", "receipt.json", "trial/before.json",
                     "trial/journal.json", "trial/after.json"):
            self.assertEqual((run / file).stat().st_mode & 0o777, 0o400)
        self.assertEqual(json.loads((run / "export.json").read_bytes())["nodes"], self.rows)
        self.assertEqual(self.drive(NOW+1)["status"], "not_due")
        self.assertEqual(initial, cursor.read_bytes())
        self.assertEqual(self.drive(NOW+DAY)["touched"], 1)
        self.assertEqual(self.drive(NOW+2*DAY)["new_windows"], 0)
        self.assertEqual(self.drive(NOW+8*DAY)["effective"], ["day", "week"])
        self.assertEqual(self.drive(NOW+32*DAY)["effective"], ["day", "month", "week"])

    def test_deferred_week_month_can_resume_without_losing_new_daily_edits(self):
        self.assertEqual(self.drive(paired=False)["effective"], ["day"])
        self.assertEqual(self.drive(NOW+100, paired=False)["awaiting_native"], ["month", "week"])
        self.rows[9]["note"] = "Un altro dettaglio"
        resumed = self.drive(NOW+200)
        self.assertEqual(resumed["effective"], ["month", "week"])
        self.assertEqual(resumed["deferred"], 2)
        self.assertEqual(self.drive(NOW+DAY)["touched"], 2)

    def test_scoped_assessment_without_hints_does_not_consume_due_periods(self):
        self.drive()
        cursor = self.root / "last.json"
        previous = json.loads(cursor.read_bytes())
        index(self.rows)[key(11)]["parent_id"] = ROOTS["reference"]
        at = NOW + 32*DAY
        focus = {key(11): []}
        assessment = "Le categorie attuali coprono gli usi documentati."
        output = {"operations": [], "assessment": assessment}
        events = [{"type": "item.completed",
                   "item": {"type": "agent_message", "text": json.dumps(output)}},
                  {"type": "turn.completed"}]
        proc = SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, events)))
        with patch.object(advisor.subprocess, "run", return_value=proc) as call:
            path = advisor.advise(self.rows, ROOTS, at, {key(20)}, {}, {"month"},
                                  self.root / "advisor", hints=focus)
        prompt = call.call_args.kwargs["input"]
        info = json.loads((path.parent / "call-000.json").read_bytes())
        self.assertEqual(info["prompt_sha256"], digest(prompt.encode()))
        self.assertEqual(info["assessment"], assessment)
        self.assertNotIn(key(11), prompt)
        self.assertNotIn("secondary_slots", prompt)
        self.assertNotIn("owner_category_hints", json.loads(prompt.splitlines()[-1])["items"][0])
        proposal = json.loads(path.read_bytes())
        self.assertEqual(proposal["requested_secondary"], list(focus))
        with patch.object(runner, "paired_backup", return_value="paired"), \
                patch.object(runner, "read_native", return_value=native_rows(self.rows)), \
                patch.object(runner, "analyze", side_effect=AssertionError("Unrelated daily work")):
            result = runner.run(lambda: self.rows, ROOTS, self.root, self.root / "model", at, ZONE,
                                desktop=self.root / "pair", hybrid=True, force=True, codex=proposal)
        self.assertEqual(result["effective"], ["month"])
        self.assertEqual(result["changes"], 0)
        current = json.loads(cursor.read_bytes())
        self.assertEqual(current["clock"], previous["clock"])
        self.assertIn(key(11), current["deferred"])
        self.assertEqual(runner.changes(self.rows, current, at, ZONE)[0], {"day", "week", "month"})

    def test_completed_noop_skips_codex_until_a_real_change(self):
        rows = self.rows
        index(rows)[key(11)]["parent_id"] = ROOTS["reference"]
        at = NOW + DAY
        events = [{"type": "item.completed",
                   "item": {"type": "agent_message", "text": '{"operations":[]}'}},
                  {"type": "turn.completed"}]
        proc = SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, events)))
        periods = {"week", "month"}
        ledger = {}

        def invoke(n, when):
            path = advisor.advise(rows, ROOTS, when, {key(20)}, ledger, periods, self.root / str(n))
            return json.loads(path.read_bytes())

        def plan(proposal, when):
            daily = runner.suggest(rows, ROOTS, when, set(), set(), {}, [], files={key(20)}, managed=ledger)
            return runner.consolidate(rows, ROOTS, when, {key(20)}, ledger, daily, proposal)

        with patch.object(advisor.subprocess, "run", return_value=proc) as call:
            proposal = invoke(1, at)
            self.assertEqual(call.call_count, 1)
            self.assertEqual(ledger, {})
            with self.assertRaises(RecoveryError):
                plan({**proposal, "reviewed": {"week": [], "month": []}}, at)
            initial = plan(proposal, at)
            self.assertFalse(initial["changes"])
            self.assertEqual(initial["codex_reviewed"]["month"], [key(11)])
            self.assertEqual(ledger, {})
            ledger = managed_after(rows, initial, {"mapping": {}, "rows": rows}, ledger)
            for n in (2, 3, 4):
                when = at + n*32*DAY
                again = invoke(n, when)
                self.assertEqual(again["calls"], 0)
                self.assertFalse(plan(again, when)["changes"])
            self.assertEqual(call.call_count, 1)
            index(rows)[key(10)]["note"] = "Una nuova informazione"
            updated = invoke(5, when)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(updated["reviewed"], {"week": [key(10)], "month": []})
            with patch.object(advisor.subprocess, "run", side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    invoke(6, when)
            self.assertEqual(invoke(7, when)["reviewed"], updated["reviewed"])

    def test_reject_crossed_native_snapshot_and_concurrent_edit(self):
        other = copy.deepcopy(self.rows)
        other[10]["note"] = "Conflitto"
        with self.assertRaises(RecoveryError):
            self.drive(read=lambda: other)
        reads = iter([self.rows, other])
        with self.assertRaises(RecoveryError):
            self.drive(read=lambda: next(reads))
        self.assertFalse((self.root / "last.json").exists())
        self.assertEqual(self.drive()["touched"], len(self.rows))

    def test_previous_receipt_corruption_blocks_new_runs(self):
        self.drive()
        cursor = self.root / "last.json"
        previous = cursor.read_bytes()
        receipt = self.root / json.loads(previous)["generation"] / "receipt.json"
        receipt.unlink()
        receipt.write_text("{}")
        with self.assertRaises(RecoveryError):
            self.drive(NOW+DAY)
        self.assertEqual(cursor.read_bytes(), previous)

    def test_cache_snapshot_age_integrity_and_read_only(self):
        path = self.root / "cache.sqlite3"
        db = connect(path)
        self.addCleanup(db.close)
        with patch("workflowy_importer.cache.time.time", return_value=NOW):
            refresh_cache(db, self.rows)
        before = path.read_bytes()
        self.assertEqual(runner.cache_input(path, NOW + 30), self.rows)
        for t in (NOW-1, NOW+3601):
            with self.assertRaises(RecoveryError):
                runner.cache_input(path, t)
        self.assertEqual(path.read_bytes(), before)
        with db:
            db.execute("DELETE FROM nodes WHERE id=?", (key(10),))
        with self.assertRaises(RecoveryError):
            runner.cache_input(path, NOW+1)
        with self.assertRaises(RecoveryError):
            runner.cache_input(self.root / "no-cache", NOW)
        self.assertFalse((self.root / "no-cache").exists())

    def test_full_windows_for_long_unbroken_text_and_low_score_ocr_exclusion(self):
        tokenizer = SimpleNamespace(encode=lambda s: SimpleNamespace(ids=list(s)))
        long = "αβγ求" * 1500
        parts = list(windows(long, tokenizer))
        self.assertTrue(all(len(piece) <= 96 for piece in parts))
        self.assertEqual("".join(p.removeprefix("passage: ") for p in parts), long)
        evidence = {key(9): {"kind": "ocr", "score": 59, "text": "UNRELIABLE"},
                    key(10): {"kind": "pdf", "text": "DOCUMENT"}}
        docs = dict(documents(self.rows, evidence))
        self.assertNotIn("UNRELIABLE", docs[key(9)])
        self.assertIn("DOCUMENT", docs[key(10)])
