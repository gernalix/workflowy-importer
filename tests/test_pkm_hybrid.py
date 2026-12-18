import copy
import unittest

from test_pkm_review import sample, ROOTS, NOW
from test_pkm_recovery import item, key
from workflowy_importer.pkm_backup import index, RecoveryError
from workflowy_importer.pkm_hybrid import (
    candidates, consolidate, loose_linked_topics, payloads, reference_subjects,
    remember_reviews, secondary_destinations,
)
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

    def test_secondary_categories_preserve_primary_backlinks_and_remain_eligible(self):
        rows = self._linked_topics_fixture()
        stage = Draft(rows, NOW-2*DAY)
        primary = stage.create(ROOTS["reference"], "Sicurezza digitale")
        stage.move(key(51), primary)
        rows = list(stage.by.values())
        by = index(rows)
        managed = {"categories": {primary: "Sicurezza digitale"}}
        requested = {key(51): ["App Android", "Gestione password", "Estensioni browser"]}
        _, _, _, _, _, a, labels = candidates(rows, ROOTS, NOW, (), managed, requested=requested)
        self.assertTrue(labels[key(51)]["secondary_subject"])
        req, _ = payloads(rows, ROOTS, NOW, (), managed, {"month"}, hints=requested)
        hinted = [n for batch in req for n in batch["items"] if n.get("owner_category_hints")]
        self.assertEqual(len(hinted), 1)
        self.assertEqual(hinted[0]["owner_category_hints"], requested[key(51)])
        self.assertNotIn("secondary_slots", hinted[0])
        daily = suggest(rows, ROOTS, NOW, set(), set(), {}, [], managed=managed)
        proposal = {"base": revision(by), "at": NOW, "periods": ["month"], "calls": 1,
                    "requested_secondary": [key(51)], "operations": [
                        operation("secondary", a[key(51)], "reference", label="Sicurezza digitale"),
                        operation("secondary", a[key(51)], "reference", label="App Android"),
                        operation("secondary", a[key(51)], "reference", label="App  Android"),
                        operation("secondary", a[key(51)], "reference", label="Gestione password"),
                        operation("secondary", a[key(51)], "reference", label="Estensioni browser"),
                    ]}
        plan = consolidate(rows, ROOTS, NOW, (), managed, daily, proposal)
        self.assertEqual(plan["reasons"]["codex_secondary"], 3)
        self.assertEqual(plan["codex"]["rejected"], 2)
        after = index(transition(rows, plan))
        self.assertEqual(after[key(51)]["parent_id"], primary)
        self.assertEqual(after[key(51)]["name"], by[key(51)]["name"])
        views = secondary_destinations(key(51), after, children_of(after.values()))
        self.assertEqual({after[k]["name"] for k in views}, set(requested[key(51)]))
        self.assertEqual(backlink_views(after, children_of(after.values())), backlink_views(by, children_of(rows)))
        self.assertEqual(after[key(9)], by[key(9)])
        ledger = ownership(list(after.values()), plan, managed)
        self.assertIn(key(51), reference_subjects(after, children_of(after.values()), ROOTS, (), ledger))
        self.assertEqual(index(transition(list(after.values()), plan, undo=True)), by)

    def test_unhinted_review_with_existing_views_is_scoped_and_repeatable(self):
        stage = Draft(self._linked_topics_fixture(), NOW - DAY)
        primary = stage.create(ROOTS["reference"], "Software")
        stage.move(key(51), primary)
        managed = {"categories": {primary: "Software"}}
        for label in ("Fotografia", "Grafica"):
            target = stage.create(ROOTS["reference"], label)
            managed["categories"][target] = label
            stage.mirror(key(51), target)
        requested = {key(51): []}
        for attempt in range(2):
            rows = list(stage.by.values())
            req, lookup = payloads(rows, ROOTS, NOW, (), managed, {"month"}, hints=requested)
            subject, = [n for p in req for n in p["items"] if n["secondary_subject"]]
            self.assertEqual(lookup[subject["id"]], key(51))
            self.assertNotIn("owner_category_hints", subject)
            self.assertNotIn("secondary_slots", subject)
            self.assertEqual(len(subject["secondary_categories"]), 2 + attempt)
            self.assertNotIn(key(51), str(req))
            aliases = candidates(rows, ROOTS, NOW, (), managed, requested=requested)[-2]
            proposal = {"base": revision(stage.by), "at": NOW, "periods": ["month"],
                        "requested_secondary": [key(51)], "calls": 1, "operations": [
                            operation("secondary", subject["id"], "reference", label="Audio"),
                            operation("secondary", subject["id"], "reference", label="Grafica"),
                            operation("topic_group", target="reference", items=[aliases[key(54)]],
                                      label="Comunicazione")]}
            daily = suggest(rows, ROOTS, NOW, set(), set(), {}, [], managed=managed)
            plan = consolidate(rows, ROOTS, NOW, (), managed, daily, proposal)
            self.assertEqual(plan["codex"]["accepted"], 1 - attempt)
            self.assertEqual(plan["codex"]["rejected"], 2 + attempt)
            after = transition(rows, plan)
            self.assertEqual(index(transition(after, plan, undo=True)), stage.by)
            self.assertEqual(index(after)[key(54)], stage.by[key(54)])
            managed = ownership(after, plan, managed)
            stage = Draft(after, NOW)
        self.assertEqual(plan["changes"], [])

    def test_secondary_review_separates_reference_from_linked_event(self):
        stage = Draft(self._linked_topics_fixture(), NOW - DAY)
        main = stage.create(ROOTS["reference"], "Software")
        stage.move(key(51), main)
        stage.edit(key(9), name=f'Ho pagato la fattura per <a href="{workflowy_url(key(51))}">Applicazioni</a>')
        rows = list(stage.by.values())
        managed = {"categories": {main: "Software"}}
        focused, _ = payloads(rows, ROOTS, NOW, (), managed, {"month"}, hints={key(51): []})
        self.assertNotIn("readonly_context", focused[0])
        self.assertNotIn("fattura", str(focused))
        monthly, _ = payloads(rows, ROOTS, NOW, (), managed, {"month"})
        self.assertNotIn("fattura", str(monthly))
        weekly, _ = payloads(rows, ROOTS, NOW, (), managed, {"week"})
        self.assertIn("fattura", str(weekly))

    def test_corrected_pair_blocks_id_and_label_without_blacklisting_the_category(self):
        stage = Draft(self.rows, NOW - DAY)
        target = stage.create(ROOTS["reference"], "Tecniche fotografiche")
        managed = {"categories": {target: "Tecniche fotografiche"},
                   "excluded_secondary": {key(40): [target]}}
        rows = list(stage.by.values())
        a, labels = candidates(rows, ROOTS, NOW, self.files, managed)[-2:]
        self.assertEqual(labels[key(40)]["excluded_secondary_categories"], ["Tecniche fotografiche"])
        self.assertNotIn("excluded_secondary_categories", labels[key(41)])
        daily = suggest(rows, ROOTS, NOW, set(), set(), {}, [], files=self.files, managed=managed)
        ops = [operation("secondary", a[key(40)], a[target]),
               operation("secondary", a[key(40)], "reference", label="tecniche  FOTOGRAFICHE"),
               operation("secondary", a[key(41)], a[target]),
               operation("secondary", a[key(40)], "reference", label="Fotografia notturna")]
        proposal = {"base": revision(stage.by), "at": NOW, "periods": ["month"],
                    "calls": 1, "operations": ops}
        plan = consolidate(rows, ROOTS, NOW, self.files, managed, daily, proposal)
        self.assertEqual(plan["codex"]["rejected"], 2)
        self.assertEqual(plan["codex"]["accepted"], 2)
        result = transition(rows, plan)
        by, kids = index(result), children_of(result)
        self.assertEqual(secondary_destinations(key(41), by, kids), [target])
        self.assertEqual([by[p]["name"] for p in secondary_destinations(key(40), by, kids)],
                         ["Fotografia notturna"])
        self.assertEqual(ownership(result, plan, managed)["excluded_secondary"], {key(40): [target]})

    def test_periodic_secondary_review_resumes_after_batch_budget(self):
        rows = self.rows
        managed = {}
        labels = ["Fotografia", "Ottica", "Viaggi", "Paesaggi", "Astronomia", "Attrezzatura"]
        for i in range(3):
            at = NOW + i * DAY
            a, items = candidates(rows, ROOTS, at, self.files, managed)[-2:]
            existing = items[key(40)]["secondary_categories"]
            self.assertEqual(set(existing), set(labels[:2*i]))
            daily = suggest(rows, ROOTS, at, set(), set(), {}, [], managed=managed)
            requests, lookup = payloads(rows, ROOTS, at, self.files, managed, {"month"})
            reviewed = sorted(lookup[n["id"]] for p in requests for n in p["items"] if n["review"])
            proposal = {"base": revision(index(rows)), "at": at, "periods": ["month"],
                        "reviewed": {"month": reviewed},
                        "calls": 1, "operations": [
                            operation("secondary", a[key(40)], "reference", label=label)
                            for label in labels if label not in existing]}
            plan = consolidate(rows, ROOTS, at, self.files, managed, daily, proposal, limit=4)
            self.assertEqual(plan["codex"]["deferred_periods"], ["month"] if i < 2 else [])
            self.assertEqual(key(40) in plan["codex_reviewed"]["month"], i == 2)
            rows = transition(rows, plan)
            managed = ownership(rows, plan, managed)
            managed = remember_reviews(managed, rows, at, plan["codex_reviewed"])
        self.assertEqual(len(secondary_destinations(key(40), index(rows), children_of(rows))), 6)
        requests, lookup = payloads(rows, ROOTS, at + DAY, self.files, managed, {"month"})
        self.assertNotIn(key(40), [lookup[n["id"]] for p in requests for n in p["items"]])

    def test_decision_survives_timestamps_backlinks_and_unrelated_changes(self):
        stage = Draft(self._linked_topics_fixture(), NOW - DAY)
        primary = stage.create(ROOTS["reference"], "Software")
        stage.move(key(51), primary)
        rows = list(stage.by.values())
        state = remember_reviews({"categories": {primary: "Software"}}, rows, NOW,
                                 {"month": [key(51)]})
        source = stage.by[key(51)]
        source.update(modifiedAt=NOW, priority=200)
        incoming = stage.create(ROOTS["inbox"], f'Nuovo evento <a href="{workflowy_url(key(51))}">qui</a>')
        stage.mirror(incoming, key(52))
        stage.create(ROOTS["reference"], "Altra risorsa")
        rows = list(stage.by.values())

        def due(data, ledger=state, hints=None):
            requests, lookup = payloads(data, ROOTS, NOW + 100*DAY, (), ledger, {"month"}, hints=hints)
            return {lookup[n["id"]] for p in requests for n in p["items"] if "month" in n["review"]}

        self.assertNotIn(key(51), due(rows))
        self.assertEqual(due(rows, hints={key(51): []}), {key(51)})
        for field in ("name", "note"):
            updated = copy.deepcopy(rows)
            index(updated)[key(51)][field] = "Nuovo contenuto"
            self.assertIn(key(51), due(updated))
        self.assertIn(key(51), due(rows, {**state, "excluded_secondary": {key(51): [key(54)]}}))
        stage.mirror(key(51), ROOTS["active"])
        self.assertIn(key(51), due(list(stage.by.values())))

    def test_prior_item_can_be_compared_without_reclassifying_unrelated_items(self):
        rows = list(self.rows)
        at = NOW + DAY
        prior = [n for n in rows if n["id"] != key(17)]
        state = remember_reviews({}, prior, at, {"week": [n["id"] for n in prior]})
        requests, lookup = payloads(rows, ROOTS, at, self.files, state, {"week"})
        subjects = {lookup[n["id"]]: n["review"] for p in requests for n in p["items"]}
        self.assertEqual([k for k, due in subjects.items() if due], [key(17)])
        self.assertEqual(subjects[key(16)], [])
        a = {k: alias for alias, k in lookup.items()}
        daily = suggest(rows, ROOTS, at, set(), set(), {}, [], files=self.files, managed=state)
        proposal = {"base": revision(index(rows)), "at": at, "periods": ["week"], "calls": 1,
                    "reviewed": {"week": [key(17)]},
                    "operations": [operation("route", a[key(9)], "active"),
                                   operation("duplicate", a[key(17)], a[key(16)])]}
        plan = consolidate(rows, ROOTS, at, self.files, state, daily, proposal)
        self.assertEqual(plan["codex"]["rejected"], 1)
        self.assertEqual(plan["reasons"]["codex_duplicate"], 1)
        self.assertEqual(plan["codex_reviewed"], {"week": [key(17)]})

    def test_time_thresholds_reopen_only_the_affected_decision(self):
        stage = Draft(self.rows, NOW - 89*DAY)
        empty = stage.create(ROOTS["reference"], "Cartografia")
        stage.by[key(15)]["completedAt"] = NOW - 89*DAY
        rows = list(stage.by.values())
        ids = list(stage.by)
        state = remember_reviews({"categories": {empty: "Cartografia"}}, rows, NOW,
                                 {"week": ids, "month": ids})
        requests, reverse = payloads(rows, ROOTS, NOW + 2*DAY, self.files, state, {"week", "month"})
        actual = {reverse[n["id"]]: n["review"] for p in requests for n in p["items"] if n["review"]}
        self.assertEqual(actual, {empty: ["month"], key(15): ["week"]})

    def test_secondary_reuses_existing_category_and_respects_recent_request_scope(self):
        rows = self._linked_topics_fixture()
        stage = Draft(rows, NOW-60)
        primary = stage.create(ROOTS["reference"], "Software")
        target = stage.create(ROOTS["reference"], "App Android")
        stage.move(key(51), primary)
        stage.edit(key(51), name="Applicazioni")
        # Set the exact source's timestamp recent to exercise explicit request handling.
        stage.by[key(51)]["modifiedAt"] = NOW-60
        rows = list(stage.by.values())
        by = index(rows)
        managed = {"categories": {primary: "Software", target: "App Android"}}
        self.assertNotIn(key(51), candidates(rows, ROOTS, NOW, (), managed)[-1])
        _, _, _, _, _, a, labels = candidates(rows, ROOTS, NOW, (), managed, requested={key(51)})
        self.assertTrue(labels[key(51)]["secondary_subject"])
        # The target is recent, but explicit category-name reuse uses its owner ledger
        # and verifies its current primary placement without modifying the category.
        daily = suggest(rows, ROOTS, NOW, set(), set(), {}, [], managed=managed)
        proposal = {"base": revision(by), "at": NOW, "periods": ["month"], "calls": 1,
                    "requested_secondary": [key(51)], "operations": [
                        operation("secondary", a[key(51)], "reference", label="App Android")]}
        plan = consolidate(rows, ROOTS, NOW, (), managed, daily, proposal)
        self.assertEqual(plan["reasons"]["codex_secondary"], 1)
        self.assertFalse(any(c["kind"]=="create" for c in plan["changes"]))
        self.assertEqual(secondary_destinations(key(51), index(transition(rows, plan)),
                                               children_of(transition(rows, plan))), [target])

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
