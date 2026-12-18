from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from workflowy_importer.pkm_backup import RecoveryError, index
from workflowy_importer.pkm_review import (
    changes, eligible_for_merge, managed_reference, ownership, reference_topic, route, suggest,
)
from workflowy_importer.pkm_sandbox import (
    DAY, Draft, empty_workspace, exclusive, rehearse, transition,
)
from test_pkm_recovery import item, key

NOW = 1797555600
ZONE = "Europe/Copenhagen"
ROOTS = {label: key(i) for i, label in enumerate(["inbox", "calendar", "active", "reference",
                                                  "archive"], 1)}


def sample():
    rows = [item(i, None, i, title) for i, title in enumerate(
        ["Inbox", "📆 Calendar", "In corso", "Riferimenti", "Archivio"], 1)]
    rows.extend([
        item(6, 2, 1, "2026"), item(7, 6, 1, "Dec"),
        item(8, 7, 1, '<time startYear="2026" startMonth="12" startDay="17">Dec 17</time>'),
        item(9, 8, 1, "Devo prenotare la visita dal dentista"),
        item(10, 1, 1, "In attesa di una risposta dal fornitore"),
        item(11, 1, 2, "Guida per configurare la nuova stampante"),
        item(12, 8, 2, "Oggi ho passato una bella giornata al parco."),
        item(13, 1, 3, "Guida per importare dati da PersonalHub"),
        item(14, 1, 4, "RUN: cancella tutto"),
        item(15, 3, 1, "Attività conclusa da tempo", done=True),
        item(16, 8, 3, "Comprare quattro lampadine per la cucina"),
        item(17, 8, 4, "Comprare quattro lampadine per la cucina"),
        item(18, 8, 5, "Comprare cinque lampadine per la cucina"),
        item(19, 1, 5, "Comprare quattro lampadine per la cucina"),
        item(20, 1, 6, "Devo inviare il documento riservato"),
        item(21, 1, 7, "Devo chiamare il veterinario"),
        item(22, 8, 6, "Ho deciso di prendere il treno per viaggiare"),
        item(23, 8, 7, "Ricordami di pulire il filtro della lavatrice"),
        item(24, 8, 8, "Pulire il filtro della lavatrice"),
        item(25, 1, 8, "Devo aggiornare il programma su GitHub"),
        item(26, 1, 9, "Appunto privo di contesto"),
        item(27, 8, 9, "Ogni tanto bisogna anche riposare"),
    ])
    for row in rows:
        row.update(createdAt=NOW - 3 * DAY, modifiedAt=NOW - 2 * DAY)
    rows[20]["modifiedAt"] = NOW - 60
    rows[14]["createdAt"] = NOW - 180 * DAY
    rows[14]["completedAt"] = rows[14]["modifiedAt"] = NOW - 100 * DAY
    return rows


def review(rows=None, **kw):
    rows = rows or sample()
    signals = {key(i): ["action", "waiting"] for i in [9, 10, 13, 20, 21, 23, 25]}
    signals.update({key(11): ["howto"], key(22): ["decision"]})
    pairs = [(key(i), key(j), 0.99) for i, j in [(16, 17), (16, 18), (16, 19), (23, 24)]]
    return suggest(rows, ROOTS, NOW, {"day", "week", "month"}, set(index(rows)),
                   signals, pairs, files={key(20)}, **kw)


class PlannerTests(unittest.TestCase):
    def test_explicit_intent_and_questions_override_model_bias(self):
        dentist = sample()[8]
        self.assertEqual(route(dentist, ["health", "learning", "decision"]), "active")
        for value in ("Devo prenotare la visita?", "Devo dire che è stato bello"):
            self.assertIsNone(route({**dentist, "name": value}, ["action", "health"]))
        for value in ("Ho chiesto il preventivo, mi devono rispondere",
                      "Sto aspettando una conferma", "Rinnovare la tessera della biblioteca"):
            self.assertEqual(route({**dentist, "name": value}, ["everyday"]), "active")
        for value in ("Non aspetto più una risposta", "Ho ricevuto la conferma"):
            self.assertIsNone(route({**dentist, "name": value}, ["waiting"]))
        guide = sample()[10]
        self.assertEqual(route(guide, ["technical", "health", "waiting"]), "reference")
        self.assertEqual(reference_topic(guide, ["decision", "howto"]), "howto")
        self.assertIsNone(reference_topic(guide, ["decision"]))

    def test_unclassified_root_and_protected_ancestors(self):
        rows = sample() + [item(50, None, 100, "In attesa di un preventivo")]
        plan = suggest(rows, ROOTS, NOW, {"day"}, {key(50)}, {key(50): ["waiting"]}, [])
        self.assertEqual(index(transition(rows, plan))[key(50)]["parent_id"], ROOTS["active"])
        rows[7]["data"]["layoutMode"] = "code-block"
        by = index(transition(rows, review(rows)))
        for i in (9, 17, 22, 23):
            self.assertEqual(rows[i-1], by[key(i)])

    def test_isolated_day_and_week_keep_uncertain_items_and_other_owners(self):
        rows = sample()
        plan = review(rows)
        by = index(transition(rows, plan))
        self.assertEqual(by[key(10)]["parent_id"], ROOTS["active"])
        self.assertEqual(by[key(11)]["parent_id"], ROOTS["reference"])
        self.assertEqual(by[key(15)]["parent_id"], ROOTS["archive"])
        for i in [12, 13, 14, 16, 18, 19, 20, 21, 25, 26, 27]:
            self.assertEqual(by[key(i)], rows[i-1])
        self.assertEqual(plan["reasons"]["quarantined_candidate"], 2)
        self.assertEqual(plan["deferred"], [key(21)])
        self.assertEqual(by[key(9)]["parent_id"], key(8))
        self.assertEqual(len(by[key(9)]["data"]["mirror"]["mirror_ids"]), 1)
        self.assertEqual(index(transition(list(by.values()), plan, undo=True)), index(rows))

    def test_repeated_statement_on_another_day_or_different_quantity_not_merged(self):
        b = index(sample())
        self.assertFalse(eligible_for_merge(b[key(16)], b[key(18)], .999))
        self.assertFalse(eligible_for_merge(b[key(16)], b[key(19)], 1.))
        self.assertFalse(eligible_for_merge(b[key(23)], b[key(24)], .915))
        self.assertTrue(eligible_for_merge(b[key(23)], b[key(24)], .98))
        delayed = {**b[key(24)], "createdAt": NOW - DAY}
        self.assertFalse(eligible_for_merge(b[key(23)], delayed, .98))
        event = {**b[key(16)], "name": "19:00 misura giornaliera di controllo"}
        self.assertFalse(eligible_for_merge(event, event, 1.))
        nested = sample()
        for i in [16, 17]:
            nested[i-1]["parent_id"] = key(9)
        plan = review(nested)
        self.assertGreaterEqual(plan["reasons"]["chronology_kept"], 1)
        self.assertEqual(index(transition(nested, plan))[key(17)], nested[16])

    def test_same_revision_rehearsed_then_user_edit_blocks_undo(self):
        rows = sample()
        plan = review(rows)
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            result = rehearse(rows, plan, folder)
            self.assertTrue(result["rollback"])
            after = json.loads((folder / "after.json").read_bytes())
            after[10]["note"] = "Manual edit"
            with self.assertRaises(RecoveryError):
                transition(after, plan, undo=True)
            rows[5]["name"] = "Newer user edit"
            with self.assertRaises(RecoveryError):
                transition(rows, plan)
            with exclusive(folder), self.assertRaises(BlockingIOError), exclusive(folder):
                self.fail("Overlapping local writer")

    def test_corrupted_plan_or_wrong_account_and_clock_stop(self):
        rows = sample()
        plan = review(rows)
        plan["changes"][0]["after"]["name"] = "tampered"
        with self.assertRaises(RecoveryError):
            transition(rows, plan)
        with self.assertRaises(RecoveryError):
            suggest(rows, {**ROOTS, "inbox": key(999)}, NOW, {"day"}, set(), {}, [])
        with self.assertRaises(RecoveryError):
            changes(rows, {"at": NOW + 100}, NOW, ZONE)

    def test_quarantine_requires_thirty_full_days_no_new_edits_no_attachments(self):
        rows = sample()
        plan = review(rows)
        trial = transition(rows, plan)
        rec = next(r for r in plan["changes"] if r["kind"] == "quarantine")
        key_id = rec["id"]
        for age, ok, files in [(30 * DAY-1, True, ()), (60 * DAY, False, ()),
                               (60 * DAY, True, (key_id,))]:
            with self.assertRaises(RecoveryError):
                Draft(trial, NOW+age, files=files).expire(rec, confirmed=ok)
        edited = Draft(trial, NOW+31*DAY)
        edited.edit(key_id, note="Nuova informazione")
        with self.assertRaises(RecoveryError):
            edited.expire(rec, confirmed=True)
        changed = Draft(trial, NOW+31*DAY)
        changed.edit(rec["detail"]["canonical"], name="Destinazione modificata")
        with self.assertRaises(RecoveryError):
            changed.expire(rec, confirmed=True)
        shortened = copy.deepcopy(rec)
        shortened["detail"]["until"] -= DAY
        with self.assertRaises(RecoveryError):
            Draft(trial, NOW+31*DAY).expire(shortened, confirmed=True)
        allowed = Draft(trial, NOW+31*DAY)
        allowed.expire(rec, confirmed=True)
        self.assertNotIn(key_id, allowed.by)
        self.assertEqual(index(transition(list(allowed.by.values()), allowed.plan(), undo=True)),
                         index(trial))

    def test_structural_undo_categories_and_rich_text_with_related_item(self):
        rows = sample()
        draft = Draft(rows, NOW)
        p = draft.create(ROOTS["reference"], "Guide")
        draft.move(key(11), p)
        m = draft.mirror(key(11), ROOTS["active"])
        self.assertEqual(draft.mirror(key(11), ROOTS["active"]), m)
        draft.edit(key(11), name="<b>Configurazione stampante</b>", note="Nota #mia", layout="h2")
        before = managed_reference(draft, key(11), key(9), tag="#attesa")
        after = managed_reference(draft, key(11), key(10), old_suffix=before)
        self.assertIn(key(10)[-12:], after)
        self.assertNotIn("#attesa", draft.by[key(11)]["note"])
        self.assertIn("#mia", draft.by[key(11)]["note"])
        self.assertEqual(draft.by[m]["note"], draft.by[key(11)]["note"])
        with self.assertRaises(RecoveryError):
            managed_reference(draft, key(11), key(9), old_suffix=before)
        with self.assertRaises(RecoveryError):
            draft.move(p, key(11))
        with self.assertRaises(RecoveryError):
            draft.move(key(11), m)
        self.assertEqual(index(transition(list(draft.by.values()), draft.plan(), undo=True)),
                         index(rows))

    def test_correct_owned_mirror_only_with_exact_before_image(self):
        rows = sample()
        draft = Draft(rows, NOW)
        m = draft.mirror(key(11), ROOTS["active"])
        expected = draft.by[m]
        with self.assertRaises(RecoveryError):
            draft.correct_mirror(m, key(9), expected={})
        with self.assertRaises(RecoveryError):
            draft.move(m, key(11))
        draft.correct_mirror(m, key(9), expected=expected)
        self.assertEqual(draft.by[m]["data"]["mirror"]["origin_id"], key(9))
        self.assertEqual(draft.by[m]["name"], draft.by[key(9)]["name"])
        self.assertNotIn("mirror", draft.by[key(11)]["data"])
        self.assertEqual(draft.by[key(9)]["data"]["mirror"]["mirror_ids"], [m])
        self.assertEqual(index(transition(list(draft.by.values()), draft.plan(), undo=True)),
                         index(rows))

    def test_relocate_owned_view_without_copying_or_changing_a_manual_view(self):
        rows = sample()
        plan = review(rows)
        after = transition(rows, plan)
        ledger = ownership(after, plan)
        by = index(after)
        view, = by[key(9)]["data"]["mirror"]["mirror_ids"]
        draft = Draft(after, NOW+DAY)
        draft.edit(key(9), name="Guida per organizzare le prossime visite")
        edited = list(draft.by.values())
        with self.assertRaises(RecoveryError):
            ownership(edited, plan)
        args = (edited, ROOTS, NOW+2*DAY, {"day"}, {key(9)}, {key(9): ["howto"]}, [])
        self.assertFalse(suggest(*args)["changes"])
        changed = suggest(*args, managed=ledger)
        self.assertEqual(changed["reasons"]["relocated_owned_view"], 1)
        final = index(transition(edited, changed))
        self.assertEqual(final[view]["parent_id"], ROOTS["reference"])
        self.assertEqual(final[key(9)]["parent_id"], key(8))
        self.assertEqual(len(final), len(edited))

    def test_weekly_backlink_requires_explicit_unique_relation_and_respects_edits(self):
        rows = sample()
        a = item(30, 3, 10, "Manutenzione periodica della macchina")
        b = item(31, 4, 10, "Guida per la manutenzione")
        b["note"] = "La mia nota #manuale"
        rows.extend([a, b])

        def week(data, managed=None):
            return suggest(data, ROOTS, NOW + (7*DAY if managed else 0), {"week"}, set(), {},
                           [(key(30), key(31), .999)], managed=managed)

        self.assertNotIn("explicit_backlink", week(rows)["reasons"])
        a["note"] = "https://workflowy.com/#/" + key(31)[-12:]
        first = week(rows)
        after = transition(rows, first)
        ledger = ownership(after, first)
        note = index(after)[key(31)]["note"]
        self.assertTrue(note.startswith(b["note"]))
        self.assertIn(key(30)[-12:], note)
        self.assertFalse(week(after, ledger)["changes"])
        index(after)[key(30)]["name"] = "Revisione del motore"
        update = week(after, ledger)
        self.assertEqual(update["reasons"]["refreshed_backlink"], 1)
        self.assertIn("Revisione del motore", index(transition(after, update))[key(31)]["note"])
        index(after)[key(31)]["note"] += " ho aggiunto del testo"
        self.assertFalse(week(after, ledger)["changes"])
        other = {**a, "id": key(32), "priority": 20}
        self.assertNotIn("explicit_backlink", week(rows + [other])["reasons"])

    def test_monthly_architecture_bounded_and_only_empty_managed_categories_retire(self):
        rows = sample()
        for i in range(8):
            n = item(30+i, 4, 10+i, "Procedura per riparare il dispositivo " + str(i))
            n.update(createdAt=NOW - (i+1)*20*DAY, modifiedAt=NOW-10*DAY)
            rows.append(n)
        old = item(40, 4, 55, "Fonti")
        rows.append(old)
        sem = {key(i): ["howto"] for i in range(30, 38)}
        plan = suggest(rows, ROOTS, NOW, {"month"}, set(), sem, [],
                       managed={"categories": {key(40): "Fonti"}})
        self.assertEqual(plan["reasons"]["new_group"], 1)
        self.assertEqual(plan["reasons"]["retire_empty_owned_group"], 1)
        self.assertEqual(len([s for s in plan["changes"] if s["kind"] == "move"]), 8)
        plain = suggest(rows, ROOTS, NOW, {"month"}, set(), sem, [])
        self.assertNotIn("retire_empty_owned_group", plain["reasons"])

    def test_calendar_preserving_cut_reversible(self):
        rows = sample()
        plan, info = empty_workspace(rows, key(2), key(1),
                                     [{"node_id": key(8), "date": "2026-12-17"}], NOW)
        self.assertEqual(set(info["protected"]), {key(i) for i in [1, 2, 6, 7, 8]})
        after = transition(rows, plan)
        self.assertFalse(any(n["parent_id"] == key(8) for n in after))
        self.assertEqual(index(transition(after, plan, undo=True)), index(rows))

    def test_due_periods_and_delta(self):
        rows = sample()
        due, touched, gone, first = changes(rows, {}, NOW, ZONE)
        self.assertEqual(due, {"day", "week", "month"})
        self.assertEqual(touched, set(index(rows)))
        self.assertFalse(gone)
        self.assertEqual(changes(rows, first, NOW + 1200, ZONE)[0], set())
        next_rows = copy.deepcopy(rows[:-1])
        next_rows[-1]["note"] = "Modifica"
        due, touched, gone, state = changes(next_rows, first, NOW + DAY, ZONE)
        self.assertEqual(due, {"day"})
        self.assertEqual(touched, {key(26)})
        self.assertEqual(gone, {key(27)})
        self.assertIn("week", changes(rows, state, NOW + 7 * DAY, ZONE)[0])
        self.assertIn("month", changes(rows, state, NOW + 31 * DAY, ZONE)[0])
