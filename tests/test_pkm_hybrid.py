import copy
import unittest

from test_pkm_review import sample, ROOTS, NOW
from test_pkm_recovery import item, key
from workflowy_importer.pkm_backup import index, RecoveryError
from workflowy_importer.pkm_hybrid import candidates, consolidate, payloads
from workflowy_importer.pkm_review import ownership, suggest
from workflowy_importer.pkm_sandbox import DAY, revision, transition


def operation(kind, source="", target="", items=(), label=""):
    return {"kind": kind, "source": source, "target": target,
            "items": list(items), "label": label}


class HybridTests(unittest.TestCase):
    def setUp(self):
        self.rows = sample()
        for i, title in enumerate(("Guida alla fotografia notturna", "Usare un treppiede",
                                   "Bilanciamento del bianco", "Fotografare le stelle"), 40):
            n = item(i, 4, i, title)
            n.update(createdAt=NOW - 60*DAY, modifiedAt=NOW - 3*DAY)
            self.rows.append(n)
        self.files = {key(20)}
        self.managed = {}

    def prepare(self):
        _, _, _, _, _, aliases, labels = candidates(
            self.rows, ROOTS, NOW, self.files, self.managed)
        daily = suggest(self.rows, ROOTS, NOW, set(), set(), {}, [],
                        files=self.files, managed=self.managed)
        return aliases, labels, daily

    def test_week_and_month_proposals_with_actual_draft_rollback(self):
        a, _, daily = self.prepare()
        ops = [
            operation("duplicate", a[key(17)], a[key(16)]),
            operation("duplicate", a[key(18)], a[key(16)]),  # different quantity
            operation("group", items=[a[key(i)] for i in range(40, 44)], label="Fotografia"),
            operation("route", a[key(9)], "active"),
        ]
        proposal = {"base": revision(index(self.rows)), "at": NOW, "periods": ["week", "month"],
                    "calls": 1, "operations": ops}
        plan = consolidate(self.rows, ROOTS, NOW, self.files, self.managed, daily, proposal)
        self.assertEqual(plan["codex"]["accepted"], 3)
        self.assertEqual(plan["codex"]["rejected"], 1)
        after = transition(self.rows, plan)
        restored = transition(after, plan, undo=True)
        self.assertEqual(index(restored), index(self.rows))
        ledger = ownership(after, plan)
        self.assertIn("Fotografia", ledger["categories"].values())
        self.assertEqual(index(after)[key(18)], index(self.rows)[key(18)])

    def test_private_and_external_notes_excluded_and_stale_plan_refused(self):
        self.rows[11]["note"] = "password sintetica"
        a, labels, daily = self.prepare()
        for k in (key(12), key(13), key(14), key(20), key(21), key(25)):
            self.assertNotIn(k, labels)
        requests, _ = payloads(self.rows, ROOTS, NOW, self.files, {}, {"week"})
        self.assertNotIn("password sintetica", str(requests))
        self.assertNotIn(key(9), str(requests))
        for payload in requests:
            self.assertTrue(all("id" not in row for row in payload.get("readonly_context", [])))
        wrong = {"base": "bad", "at": NOW, "periods": ["week"], "calls": 1,
                 "operations": [operation("route", a[key(9)], "active")]}
        with self.assertRaises(RecoveryError):
            consolidate(self.rows, ROOTS, NOW, self.files, {}, daily, wrong)


    def test_readonly_context_redacts_urls_and_never_grants_write_handles(self):
        row = self.rows[11]
        row["name"] = '<a href="https://example.test/a?token=abc">Articolo collegato</a>'
        row["note"] = "Source https://example.test/private"
        requests, _ = payloads(self.rows, ROOTS, NOW, self.files, {}, {"week"})
        self.assertNotIn("example.test", str(requests))
        context = [n for p in requests for n in p.get("readonly_context", [])]
        self.assertTrue(any(n["title"] == "Articolo collegato" and "id" not in n for n in context))
        self.assertNotIn(key(12), str(requests))

    def test_period_isolation_and_unknown_id(self):
        a, _, daily = self.prepare()
        proposal = {"base": revision(index(self.rows)), "at": NOW, "periods": ["week"],
                    "calls": 1, "operations": [
                        operation("group", items=[a[key(i)] for i in range(40, 44)],
                                  label="Fotografia"),
                        operation("route", "invented", "active")]}
        plan = consolidate(self.rows, ROOTS, NOW, self.files, {}, daily, proposal)
        self.assertEqual(plan["codex"]["accepted"], 0)
        self.assertEqual(plan["codex"]["rejected"], 2)
        self.assertEqual(plan["changes"], [])
