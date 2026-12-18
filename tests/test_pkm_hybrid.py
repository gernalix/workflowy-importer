import copy
import unittest

from test_pkm_review import sample, ROOTS, NOW
from test_pkm_recovery import item, key
from workflowy_importer.pkm_backup import index, RecoveryError
from workflowy_importer.pkm_hybrid import candidates, consolidate, loose_linked_topics, payloads
from workflowy_importer.pkm_review import backlink_views, ownership, routing_origins, suggest
from workflowy_importer.pkm_recovery import children_of, origin
from workflowy_importer.links import workflowy_url
from workflowy_importer.pkm_sandbox import DAY, Draft, revision, transition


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
        draft = Draft(self.rows, NOW - 2*DAY)
        draft.mirror(row["id"], ROOTS["active"])
        requests, _ = payloads(list(draft.by.values()), ROOTS, NOW, self.files, {}, {"week"})
        self.assertNotIn("example.test", str(requests))
        context = [n for p in requests for n in p.get("readonly_context", [])]
        self.assertTrue(any(n["title"] == "Articolo collegato" and "id" not in n for n in context))
        self.assertNotIn(key(12), str(requests))

    def test_automatic_backlink_allows_route_but_never_duplicate_or_edit(self):
        rows = sample()
        rows.extend([item(50, None, 100, "Notes"), item(51, 50, 100, "Supporto"),
                     item(52, 51, 100, ""), item(53, 50, 200, "Applicazione"),
                     item(54, 53, 100, "")])
        for n in rows[-5:]:
            n.update(createdAt=NOW-3*DAY, modifiedAt=NOW-3*DAY)
        src = key(9)
        original = index(rows)[src]
        original["name"] = (
            f'Devo contattare <a href="{workflowy_url(key(51))}">Supporto</a> '
            f'<a href="{workflowy_url(key(53))}">Applicazione</a> '
            '<a href="https://mail.example.test/private?token=abc">messaggio</a>'
        )
        draft = Draft(rows, NOW-2*DAY)
        views = {draft.mirror(src, key(52)), draft.mirror(src, key(54))}
        rows = list(draft.by.values())
        by = index(rows)
        self.assertEqual(backlink_views(by, children_of(rows)), views)
        self.assertIn(src, routing_origins(by, children_of(rows)))
        # Retain exact original rich text and both existing backlinks.
        requests, _ = payloads(rows, ROOTS, NOW, (), {}, {"week"})
        self.assertNotIn("mail.example.test", str(requests))
        self.assertNotIn("token=abc", str(requests))
        _, _, _, _, _, aliases, labels = candidates(rows, ROOTS, NOW, (), {})
        self.assertTrue(labels[src]["route_only"])
        daily = suggest(rows, ROOTS, NOW, set(), set(), {}, [])
        proposal = {"base": revision(by), "at": NOW, "periods": ["week"], "calls": 1,
                    "operations": [operation("duplicate", aliases[src], aliases[src]),
                                   operation("route", aliases[src], "active")]}
        plan = consolidate(rows, ROOTS, NOW, (), {}, daily, proposal)
        self.assertEqual(plan["codex"]["accepted"], 1)
        self.assertEqual(plan["codex"]["rejected"], 1)
        after = index(transition(rows, plan))
        self.assertEqual(after[src]["name"], by[src]["name"])
        self.assertEqual(after[src]["parent_id"], by[src]["parent_id"])
        self.assertTrue(all(after[k] == by[k] for k in views))
        self.assertEqual(len([n for n in after.values() if origin(n)==src and
                             n["parent_id"]==ROOTS["active"]]), 1)
        self.assertEqual(index(transition(list(after.values()), plan, undo=True)), by)
        # A normal user-created mirror (even if on a linked topic) remains protected.
        manual = Draft(rows, NOW-2*DAY)
        manual.mirror(src, key(51))
        mb = manual.by
        self.assertNotIn(src, routing_origins(mb, children_of(mb.values())))
        self.assertNotIn(src, candidates(list(mb.values()), ROOTS, NOW, (), {})[-1])

    def test_local_daily_route_ignores_only_verified_automatic_backlinks(self):
        rows = sample()
        rows.extend([item(50, None, 100, "Notes"), item(51, 50, 100, "Supporto"),
                     item(52, 51, 100, "")])
        for n in rows[-3:]:
            n.update(createdAt=NOW-3*DAY, modifiedAt=NOW-3*DAY)
        src = key(9)
        index(rows)[src]["name"] = f'Devo contattare <a href="{workflowy_url(key(51))}">Supporto</a>'
        draft = Draft(rows, NOW-2*DAY)
        view = draft.mirror(src, key(52))
        by = draft.by
        plan = suggest(list(by.values()), ROOTS, NOW, {"day"}, {src}, {src: ["action"]}, [])
        after = index(transition(list(by.values()), plan))
        self.assertEqual(plan["reasons"]["calendar_view"], 1)
        self.assertEqual(after[view], by[view])
        self.assertEqual(after[src]["name"], by[src]["name"])
        second = suggest(list(after.values()), ROOTS, NOW, {"day"}, {src}, {src: ["action"]}, [])
        self.assertFalse(second["changes"])
        # If the forward link disappears the location can no longer be proved automatic.
        wrong = Draft(list(by.values()), NOW-2*DAY)
        wrong.edit(src, name="Devo contattare il supporto")
        self.assertNotIn(src, routing_origins(wrong.by, children_of(wrong.by.values())))

    def _linked_topics_fixture(self):
        rows = sample() + [
            item(50, None, 100, "Notes"), item(51, 50, 100, "Applicazioni"),
            item(52, 51, 100, ""), item(53, 51, 200, ""),
            item(54, 50, 200, "Supporto"), item(55, 54, 100, ""),
        ]
        for n in rows[-6:]:
            n.update(createdAt=NOW-3*DAY, modifiedAt=NOW-3*DAY)
        index(rows)[key(9)]["name"] = (
            f'<a href="{workflowy_url(key(51))}">Applicazioni</a> '
            f'<a href="{workflowy_url(key(54))}">Supporto</a>')
        d = Draft(rows, NOW-2*DAY)
        d.mirror(key(9), key(52))
        d.mirror(key(9), key(55))
        return list(d.by.values())

    def test_monthly_linked_topics_move_preserving_uuid_links_and_backlink_children(self):
        rows = self._linked_topics_fixture()
        by = index(rows)
        old_views = backlink_views(by, children_of(rows))
        self.assertEqual(loose_linked_topics(by, children_of(rows), ROOTS, ()),
                         {key(51), key(54)})
        _, _, _, _, _, a, labels = candidates(rows, ROOTS, NOW, (), {})
        self.assertTrue(labels[key(51)]["linked_topic"])
        self.assertTrue(labels[key(54)]["linked_topic"])
        daily = suggest(rows, ROOTS, NOW, set(), set(), {}, [])
        proposal = {"base": revision(by), "at": NOW, "periods": ["month"], "calls": 1,
                    "operations": [
                        operation("topic_group", target="reference", items=[a[key(51)]],
                                  label="Servizi digitali"),
                        operation("topic_group", target="reference", items=[a[key(54)]],
                                  label="Contatti e assistenza"),
                    ]}
        plan = consolidate(rows, ROOTS, NOW, (), {}, daily, proposal)
        self.assertEqual(plan["reasons"]["codex_topic_group"], 2)
        after = index(transition(rows, plan))
        self.assertEqual(after[key(9)], by[key(9)])
        self.assertTrue(all(after[k] == by[k] for k in old_views))
        self.assertEqual(backlink_views(after, children_of(after.values())), old_views)
        self.assertEqual(after[after[key(51)]["parent_id"]]["name"], "Servizi digitali")
        self.assertEqual(after[after[key(54)]["parent_id"]]["name"], "Contatti e assistenza")
        self.assertFalse(loose_linked_topics(after, children_of(after.values()), ROOTS, ()))
        self.assertEqual(len(ownership(list(after.values()), plan)["categories"]), 2)
        self.assertEqual(index(transition(list(after.values()), plan, undo=True)), by)

    def test_linked_topic_with_user_content_or_attachment_is_protected(self):
        rows = self._linked_topics_fixture()
        rows.append(item(56, 51, 300, "Una nota reale da preservare"))
        by = index(rows)
        self.assertEqual(loose_linked_topics(by, children_of(rows), ROOTS, ()), {key(54)})
        self.assertFalse(loose_linked_topics(by, children_of(rows), ROOTS, {key(55)}))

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
