"""Verificare în grup pe ordere inventate, într-o bază izolată."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compact_review import AcceptGroup, ReviewedOrder
from domain import Confirm, OpenAIBatch, Reading, Update, readings
from export import r
from local_store import ImportErrorResponse, Store
from pilot import make_review, new_job
from test_dkv import ink, loading_example
from test_dkv_points import delivery_example, loading5


def compact_example(pages=1):
    """Două ordere clare. A doua pagină adaugă o mască și o livrare fără loc."""
    result = delivery_example()
    result.orders.append(loading5().orders[0])
    if pages == 2:
        result.orders.extend([delivery_example(present=False).orders[0], delivery_example().orders[0]])
    for i, order in enumerate(result.orders, 1):
        for code, value in zip(order.header_codes, (f"LTM 810{i}", f"010{i}", "0201" if i == 1 else None)):
            code.reading = ink(value)
        if i == 3:
            order.header_codes[0].reading = Reading.model_validate(r("LTM 81?3", "handwritten", "uncertain"))
        if i == 4:
            order.stops[-1].site = ink(None)
        if i >= 3:
            order.pages = [2]
            for _, reading in readings(order):
                if reading.page:
                    reading.page = 2
    return result


class CompactTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.sqlite3", provider=object())
        self.n = 0

    def read(self, source=None, pages=1, *, batches=None, mode="private"):
        self.n += 1
        name = f"test-compact-{self.n}"
        job = make_review(new_job(mode, name, pages), source or compact_example(pages))
        if mode == "private":
            job.openai_batches = [OpenAIBatch(pages=group, model="test", prompt_version="test", error_code=error)
                                  for group, error in (batches if batches is not None else
                                                       [(list(range(1, pages + 1)), None)])]
        payload = name.encode()
        with self.store.connection(write=True) as db:
            db.execute("INSERT INTO imports(id, digest, pdf, job) VALUES(?,?,?,?)",
                       (job.id, "openai:" + sha256(payload).hexdigest(), payload, job.model_dump_json()))
        return job

    def group(self, job, *indices):
        view = self.store.compact(job.id)
        return AcceptGroup(revision=view.revision, reviewed=[
            ReviewedOrder(order_index=i, reference_version=view.items[i].points.reference_version
                          if 0 <= i < len(view.items) and view.items[i].points else None)
            for i in indices])

    def final(self, job, checked=None, warnings=True):
        return Confirm(revision=job.revision, accept_warnings=warnings,
                       checked_orders=list(range(len(job.draft.orders))) if checked is None else checked)

    def rejected(self, job, command, code):
        with self.assertRaises(ImportErrorResponse) as raised:
            self.store.apply(job.id, command)
        self.assertEqual(raised.exception.problem.code, code)

    def counts(self):
        with self.store.connection() as db:
            return tuple(db.execute("SELECT count(*) FROM " + name).fetchone()[0] for name in (
                "confirmed_orders", "vehicle_catalog", "dkv_point_references", "dkv_point_observations"))

    def test_preview_uses_active_points_and_marks_unclear_values_without_writing(self):
        source = compact_example(2)
        source.orders[0].stops[0].site = Reading.model_validate(r("?", "printed", "illegible"))
        job = self.read(source, 2)
        view = self.store.compact(job.id)
        self.assertEqual([v.eligible for v in view.items], [True, True, False, False])
        delivery, loading, unclear, blocked = view.items
        self.assertEqual([p.site for p in delivery.points.points], ["Test B"])
        self.assertEqual([p.site for p in loading.points.points], ["Test A", "Test B"])
        self.assertEqual(job.operations[0].stages[0].time, "00:00")
        self.assertEqual(job.operations[1].stages[0].time, "23:40")
        self.assertTrue(delivery.new_vehicle and delivery.handwritten)
        self.assertEqual([i.code for i in delivery.issues], ["ACTION_REVIEW"])
        self.assertTrue({"UNCLEAR", "VEHICLE", "DKV_POINTS"} <= {i.code for i in unclear.issues})
        self.assertTrue(any(i.level == "block" for i in blocked.issues))
        self.assertEqual(self.store.get(job.id), job)
        self.assertEqual(self.counts(), (0, 0, 0, 0))

    def test_invalid_or_mixed_selection_is_atomic_and_pending_decisions_block_confirmation(self):
        job = self.read(pages=2)
        for ids in ((), (0, 0), (-1,), (4,)):
            self.rejected(job, self.group(job, *ids), "INVALID_GROUP")
        for ids in ((0, 2), (3, 1)):
            self.rejected(job, self.group(job, *ids), "NOT_ELIGIBLE")
        self.assertEqual(self.store.get(job.id), job)
        saved = self.store.apply(job.id, self.group(job, 1, 0))
        self.assertEqual([o.decision for o in saved.draft.orders], ["include", "include", "pending", "pending"])
        self.assertEqual(saved.revision, job.revision + 1)
        self.assertEqual(saved.extraction, job.extraction)
        self.assertEqual(saved.operations, job.operations)
        self.rejected(saved, self.final(saved), "BLOCKED")
        self.assertEqual(self.counts(), (0, 0, 0, 0))

    def test_decisions_are_separate_from_final_consent_and_learning(self):
        job = self.read()
        saved = self.store.apply(job.id, self.group(job, 0, 1))
        self.assertEqual(saved.status, "review")
        self.assertEqual(self.counts(), (0, 0, 0, 0))
        for ids in ([1], [0, 0], [0, 1, 1]):
            self.rejected(saved, self.final(saved, ids), "NOT_REVIEWED")
        self.rejected(saved, self.final(saved, warnings=False), "NOT_REVIEWED")
        self.rejected(saved, self.final(job), "STALE_REVISION")
        final = self.final(saved)
        done = self.store.apply(job.id, final)
        self.assertEqual(done.status, "confirmed")
        self.assertEqual(self.store.apply(job.id, final), done)
        self.assertEqual(self.counts(), (2, 5, 1, 2))
        self.assertEqual(done.extraction, job.extraction)
        with self.assertRaises(ImportErrorResponse):
            self.store.compact(job.id)

    def test_no_final_confirmation_for_missing_failed_or_manually_attached_pages(self):
        for batches in ([], [([1], None)], [([1], None), ([2], "TEST_ERROR")]):
            job = self.read(compact_example(1), 2, batches=batches)
            for o in job.draft.orders:
                o.decision = "include"
            saved = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
            self.rejected(saved, self.final(saved), "UNPROCESSED_PAGES")
            saved.draft.orders[0].pages.append(2)
            saved.draft.unassigned_pages = []
            saved = self.store.apply(job.id, Update(revision=saved.revision, draft=saved.draft))
            self.assertFalse(self.store.compact(job.id).items[0].eligible)
            self.rejected(saved, self.final(saved), "UNPROCESSED_PAGES")
        self.assertEqual(self.counts(), (0, 0, 0, 0))

    def test_edit_and_concurrent_saves_reject_stale_selections(self):
        job = self.read()
        old = self.group(job, 0, 1)
        job.draft.orders[0].actions[0].time = "00:15"
        edited = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        self.rejected(edited, old, "STALE_REVISION")
        command = self.group(edited, 0, 1)

        def apply(_):
            try:
                return self.store.apply(job.id, command).status
            except ImportErrorResponse as error:
                return error.problem.code

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(list(pool.map(apply, range(2))), ["review", "STALE_REVISION"])
        current = self.store.get(job.id)
        self.assertEqual(current.revision, edited.revision + 1)
        self.assertEqual(current.operations[0].stages[0].time, "00:15")
        self.assertEqual(current.extraction.orders[0].actions[0].time.value, "00:00")

    def test_reference_and_catalog_are_revalidated_inside_the_group_save(self):
        job = self.read()
        before = self.group(job, 0, 1)
        other = compact_example().orders[1]
        other.stops[0].site = ink("Punct test alternativ")
        other.header_codes[0].reading = ink("LTM 8101")
        x = loading5()
        x.orders = [other]
        separate = self.read(x)
        saved = self.store.apply(separate.id, self.group(separate, 0))
        self.store.apply(saved.id, self.final(saved))
        self.rejected(job, before.model_copy(update={"reviewed": before.reviewed[1:]}), "STALE_REFERENCE")
        self.rejected(job, before, "NOT_ELIGIBLE")
        rows = self.store.compact(job.id).items
        self.assertIn("VEHICLE_CONFLICT", [i.code for i in rows[0].issues])
        self.assertIn("DKV_POINTS", [i.code for i in rows[1].issues])
        self.assertEqual(self.store.get(job.id), job)

    def test_no_group_for_ambiguous_action_duplicate_source_or_missing_current_trailer(self):
        x = compact_example()
        x.orders[0].actions[0].note = ink("DOSTAVKA ZAGRUZKA")
        x.orders[1].header_codes[1].reading = ink(None)
        x.orders[1].header_codes[2].reading = ink("0999")
        job = self.read(x)
        rows = self.store.compact(job.id).items
        self.assertFalse(any(v.eligible for v in rows))
        self.assertIn("CURRENT_TRAILER", [i.code for i in rows[1].issues])
        job = self.read(loading_example())
        job.draft.orders.append(job.draft.orders[0].model_copy(deep=True))
        job.draft.source_orders = [[0], [0]]
        self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        self.assertTrue(all(not v.eligible and "SOURCE" in {i.code for i in v.issues}
                            for v in self.store.compact(job.id).items))

    def test_no_group_for_demo_or_explicitly_excluded_order(self):
        demo = self.read(mode="demo")
        with self.assertRaises(ImportErrorResponse) as error:
            self.store.compact(demo.id)
        self.assertEqual(error.exception.status, 403)
        self.rejected(demo, AcceptGroup(revision=demo.revision, reviewed=[]), "PRIVATE_ONLY")
        job = self.read()
        job.draft.orders[0].decision = "exclude"
        job = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        self.rejected(job, self.group(job, 0), "NOT_ELIGIBLE")

    def test_group_respects_pickup_sequence_and_does_not_supply_an_eta_from_the_table(self):
        first = self.read(loading_example())
        saved = self.store.apply(first.id, self.group(first, 0))
        self.store.apply(first.id, self.final(saved))
        match = self.read(loading_example())
        row, = self.store.compact(match.id).items
        self.assertTrue(row.eligible)
        self.assertFalse(row.new_vehicle)
        self.assertEqual(row.points.status, "match")
        self.assertEqual([p.role for p in row.points.points], ["pickup", "pickup", "delivery"])
        variant = loading_example()
        stops = variant.orders[0].stops
        stops[1], stops[2] = stops[2], stops[1]
        reversed_job = self.read(variant)
        row, = self.store.compact(reversed_job.id).items
        self.assertEqual(row.points.status, "reversed")
        self.rejected(reversed_job, self.group(reversed_job, 0), "NOT_ELIGIBLE")
        delivery = delivery_example()
        action = delivery.orders[0].actions[0]
        action.note = ink("DOSTAVKA")
        action.time = ink(None)
        missing_eta = self.read(delivery)
        row, = self.store.compact(missing_eta.id).items
        self.assertEqual(row.points.status, "match")
        self.assertIn("DKV_DELIVERY_TIME", {i.code for i in row.issues})
        self.assertIsNone(missing_eta.operations[0].stages[0].time)
        self.rejected(missing_eta, self.group(missing_eta, 0), "NOT_ELIGIBLE")

    def test_source_and_decision_are_checked_even_for_a_unique_catalog_suggestion(self):
        initial = self.read()
        saved = self.store.apply(initial.id, self.group(initial, 0, 1))
        self.store.apply(initial.id, self.final(saved))
        x = compact_example()
        x.orders[0].header_codes[0].reading = Reading.model_validate(r("LTM 81?1", "handwritten", "uncertain"))
        job = self.read(x)
        self.assertIsNone(job.draft.orders[0].truck)
        self.rejected(job, self.group(job, 0), "NOT_ELIGIBLE")
        job.draft.orders[0].truck = "LTM8101"
        edited = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        self.assertIn("UNCLEAR", {i.code for i in self.store.compact(job.id).items[0].issues})
        self.rejected(edited, self.group(edited, 0), "NOT_ELIGIBLE")
        edited.draft.orders[0].decision = "include"
        individual = self.store.apply(edited.id, Update(revision=edited.revision, draft=edited.draft))
        mixed = self.store.apply(individual.id, self.group(individual, 1))
        done = self.store.apply(mixed.id, self.final(mixed))
        self.assertEqual(len(done.saved_ids), 2)
        self.assertEqual(done.extraction, x)
