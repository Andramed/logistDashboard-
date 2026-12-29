"""Probe izolate cu trasee inventate. Niciun furnizor de recunoaștere nu este apelat."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dkv_points import SetDkvReference
from domain import Confirm, Reading, Update
from export import header_test, r
from local_store import ImportErrorResponse, Store
from pilot import SAMPLE_SHA, make_review, new_job
from test_dkv import loading_example


class PointTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "imports.sqlite3"
        self.store = Store(self.path, provider=object())
        self.n = 0

    def read(self, source=None, mode="private", digest=None):
        self.n += 1
        name = f"order-test-{self.n}"
        job = make_review(new_job(mode, name, 1), source or loading_example())
        payload = name.encode()
        digest = digest or "openai:" + sha256(payload).hexdigest()
        with self.store.connection(write=True) as db:
            db.execute("INSERT INTO imports(id, digest, pdf, job) VALUES(?,?,?,?)",
                       (job.id, digest, payload, job.model_dump_json()))
        return job

    def save(self, job):
        for order in job.draft.orders:
            if order.decision == "pending":
                order.decision = "include"
        return self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))

    def confirm(self, saved):
        return self.store.apply(saved.id, Confirm(revision=saved.revision, accept_warnings=True,
                                checked_orders=list(range(len(saved.draft.orders)))))

    def view(self, job, index=0):
        return self.store.dkv_review(job.id).items[index]

    def set_reference(self, job, version, index=0):
        return self.store.dkv_review(job.id, SetDkvReference(
            revision=job.revision, order_index=index, reference_version=version))

    def rows(self, table):
        with self.store.connection() as db:
            return db.execute("SELECT * FROM " + table + " ORDER BY 1").fetchall()

    def test_first_confirmed_order_per_family_preserves_source_clocks_and_catalog(self):
        job = self.read()
        self.assertEqual(self.view(job).status, "unconfigured")
        self.assertEqual([p.stop_index for p in self.view(job).points], [1, 2, 3])
        saved = self.save(job)
        self.assertEqual(self.rows("dkv_point_references"), [])
        self.assertEqual(self.rows("dkv_point_observations"), [])
        with self.assertRaises(ImportErrorResponse):
            self.set_reference(saved, 0)
        with self.assertRaises(ImportErrorResponse):
            self.store.apply(saved.id, Confirm(revision=saved.revision, checked_orders=[], accept_warnings=True))
        self.assertEqual(self.rows("dkv_point_observations"), [])
        done = self.confirm(saved)
        self.assertEqual((job.extraction, saved.draft, saved.operations), (done.extraction, done.draft, done.operations))
        item = self.view(done)
        self.assertEqual((item.family, item.status, item.reference_version, item.observations), ("DKV1", "match", 1, 1))
        self.assertEqual(item.reference, ["Depozit Nord", "Depozit Sud", "Test B"])
        self.assertNotIn("23:30", item.model_dump_json())
        self.assertNotIn("2026-", item.model_dump_json())
        other = self.read(header_test())
        self.assertEqual(self.view(other).status, "unconfigured")
        done5 = self.confirm(self.save(other))
        self.assertEqual(self.view(done5).reference, ["Test A", "Test B"])
        self.assertEqual(len(self.rows("dkv_point_references")), 2)
        other = self.read()
        other.draft.orders[0].route = "dkv-1 06"
        other.draft.orders[0].stops[1].site = "  DEPOZIT   NORD "
        same = self.save(other)
        self.assertEqual(self.view(same).status, "match")
        self.assertEqual(self.store.catalog(same.id, 0).line, "DKV106")
        self.assertEqual(self.store.catalog(same.id, 0).trucks, [])
        self.assertEqual(self.view(same).reference, item.reference)
        self.assertEqual(same.draft.orders[0].stops[1].site, "  DEPOZIT   NORD ")

    def test_alternative_is_an_observation_only_until_explicit_promotion_and_reopen(self):
        first = self.confirm(self.save(self.read()))
        second = self.read()
        order = second.draft.orders[0]
        order.route = "DKV1 99"
        order.stops[2].site = "Punct fictiv C"
        order.stops[3].site = "Punct fictiv D"
        saved = self.save(second)
        check = self.view(saved)
        self.assertEqual(check.status, "different")
        self.assertIn("colectarea 2", check.message)
        self.assertIn("livrarea", check.message)
        self.assertTrue(any(i.code == "DKV_POINTS" and i.level == "review" for i in saved.issues))
        with self.assertRaises(ImportErrorResponse):
            self.store.apply(saved.id, Confirm(revision=saved.revision, checked_orders=[0], accept_warnings=False))
        with ThreadPoolExecutor(max_workers=3) as pool:
            confirmed = list(pool.map(self.confirm, [saved] * 3))[0]
        self.assertEqual(self.view(confirmed).reference, self.view(first).reference)
        self.assertEqual(self.view(confirmed).observations, 1)
        self.assertEqual(len(self.rows("dkv_point_observations")), 2)
        self.store = Store(self.path, provider=object())
        self.assertEqual(self.confirm(saved), confirmed)
        again = self.read()
        again.draft.orders[0].stops[2].site = "Punct fictiv C"
        again.draft.orders[0].stops[3].site = "Punct fictiv D"
        approved = self.confirm(self.save(again))
        self.assertEqual(self.view(approved).observations, 2)
        self.assertEqual(self.view(approved).status, "different")
        vehicles = self.rows("vehicle_catalog")
        view = self.set_reference(confirmed, 1).items[0]
        self.assertEqual((view.reference_version, view.status), (2, "match"))
        self.assertEqual(view.reference[-2:], ["Punct fictiv C", "Punct fictiv D"])
        self.store = Store(self.path, provider=object())
        self.assertEqual(self.view(first).status, "different")
        self.assertEqual(self.rows("vehicle_catalog"), vehicles)
        self.assertEqual(self.store.get(first.id), first)
        self.assertEqual(self.store.get(confirmed.id), confirmed)
        with self.assertRaises(ImportErrorResponse) as conflict:
            self.set_reference(first, 1)
        self.assertEqual(conflict.exception.status, 409)
        self.assertEqual(self.view(confirmed).status, "match")

    def test_missing_extra_inverted_and_ambiguous_roles_never_create_invalid_reference(self):
        cases = [(loading_example, [1, 3], "missing"), (loading_example, [1, 2], "missing"),
                 (header_test, [0, 0, 1], "extra"), (header_test, [1, 0], "sequence"),
                 (loading_example, [1, 3, 2], "sequence"), (header_test, [], "missing")]
        for factory, indices, status in cases:
            with self.subTest(indices=indices):
                job = self.read(factory())
                order = job.draft.orders[0]
                order.stops = [order.stops[i] for i in indices]
                saved = self.save(job)
                self.assertEqual(self.view(saved).status, status)
                self.assertFalse(self.view(saved).eligible)
                confirmed = self.confirm(saved)
                with self.assertRaises(ImportErrorResponse):
                    self.set_reference(confirmed, 0)
        job = self.read()
        job.draft.orders[0].stops[2].kind = "unload_reload"
        self.assertEqual(self.view(self.save(job)).status, "uncertain")
        self.assertEqual(self.rows("dkv_point_references"), [])

    def test_reversed_collections_and_document_destination_without_a_dispatch_note(self):
        self.confirm(self.save(self.read()))
        x = loading_example()
        order = x.orders[0]
        order.actions.clear()
        order.stops[1], order.stops[2] = order.stops[2], order.stops[1]
        order.stops[-1].kind = "delivery"
        reversed_only = self.view(self.read(x))
        self.assertEqual(reversed_only.status, "reversed")
        self.assertNotIn("livrare", reversed_only.message)
        order.stops[-1].site = Reading.model_validate(r("Loc alternativ de test"))
        job = self.read(x)
        original = job.model_dump_json()
        view = self.view(job)
        self.assertEqual(view.status, "reversed")
        self.assertIn("livrare diferă", view.message)
        self.assertEqual([p.site for p in view.points], ["Depozit Sud", "Depozit Nord", "Loc alternativ de test"])
        self.assertEqual(original, self.store.get(job.id).model_dump_json())
        self.assertFalse(job.operations[0].dkv_dispatch)
        self.assertEqual(self.view(self.confirm(self.save(job))).status, "reversed")

    def test_partial_low_quality_and_corrected_sites(self):
        for label in ["Test ?", "Alt？", "Loc…", "A***"]:
            job = self.read(header_test())
            job.draft.orders[0].stops[1].site = label
            done = self.confirm(self.save(job))
            self.assertEqual(self.view(done).status, "uncertain")
        x = header_test()
        stop = x.orders[0].stops[0]
        stop.site.quality = "uncertain"
        job = self.read(x)
        self.assertEqual(self.view(job).status, "uncertain")
        self.confirm(self.save(job))
        self.assertFalse(self.rows("dkv_point_references") or self.rows("dkv_point_observations"))
        x.orders[0].stops[0].site = Reading.model_validate(r(None))
        job = self.read(x)
        saved = self.save(job)
        self.assertTrue(self.view(saved).points[0].uncertain)
        with self.assertRaises(ImportErrorResponse):
            self.confirm(saved)
        saved.draft.orders[0].stops[0].site = "Punct verificat"
        updated = self.confirm(self.save(saved))
        self.assertEqual(self.view(updated).reference, ["Punct verificat", "Test B"])
        self.assertIsNone(updated.extraction.orders[0].stops[0].site.value)

    def test_unclear_point_after_deletion_and_merge_keeps_its_source(self):
        x = loading_example()
        first = x.orders[0]
        second = first.model_copy(deep=True)
        first.stops, second.stops = first.stops[:2], second.stops[2:]
        second.stops[0].site.quality = "uncertain"
        x.orders.append(second)
        job = self.read(x)
        a, b = job.draft.orders
        a.stops = a.stops[1:] + b.stops
        # Copierea textului nesigur în poziția nouă nu constituie o corectură.
        a.stops[1].site = second.stops[0].site.raw
        job.draft.orders = [a]
        job.draft.source_orders = [[0, 1]]
        saved = self.save(job)
        check = self.view(saved)
        self.assertEqual([p.uncertain for p in check.points], [False, True, False])
        self.assertEqual(check.status, "uncertain")
        self.confirm(saved)
        self.assertEqual(self.rows("dkv_point_observations"), [])
        x = header_test()
        x.orders[0].stops[0].site.raw = "Test ?"
        job = self.confirm(self.save(self.read(x)))
        self.assertEqual(self.view(job).status, "uncertain")
        self.assertEqual(self.rows("dkv_point_references"), [])

    def test_no_family_from_partial_or_template_and_no_demo_or_unchecked_data(self):
        for line in ("DDV103", "CAP509", "DAS1", "DDP50", "DKV209", "DKV5", "DKV5 0", "DKV1?3"):
            job = self.read()
            job.draft.orders[0].route = line
            saved = self.save(job)
            self.assertEqual(self.store.dkv_review(saved.id).items, [])
            done = self.confirm(saved)
            with self.assertRaises(ImportErrorResponse):
                self.set_reference(done, 0)
        for mode in ("demo", "local_review", "openai_test"):
            done = self.confirm(self.save(self.read(mode=mode)))
            with self.assertRaises(ImportErrorResponse) as error:
                self.store.dkv_review(done.id)
            self.assertEqual(error.exception.status, 403)
        sample = self.confirm(self.save(self.read(digest="openai:" + SAMPLE_SHA)))
        self.assertEqual(self.store.dkv_review(sample.id).items, [])
        private = self.read()
        with self.assertRaises(ImportErrorResponse):
            Store(self.path).dkv_review(private.id)
        self.assertFalse(self.rows("dkv_point_references") or self.rows("dkv_point_observations"))

    def test_two_different_first_variants_require_a_choice_and_excluded_not_counted(self):
        x = header_test()
        other = header_test().orders[0]
        other.stops[0].site = Reading.model_validate(r("Alt loc fictiv"))
        x.orders.extend([other, other.model_copy(deep=True)])
        job = self.read(x)
        job.draft.orders[2].decision = "exclude"
        saved = self.save(job)
        self.assertEqual(self.view(saved).status, "conflict")
        done = self.confirm(saved)
        self.assertEqual(len(self.rows("dkv_point_observations")), 2)
        self.assertEqual(self.rows("dkv_point_references"), [])
        self.assertEqual(len(self.store.dkv_review(done.id).items), 2)
        with self.assertRaises(ImportErrorResponse):
            self.set_reference(done, 0, 2)
        self.assertEqual(self.set_reference(done, 0, 1).items[1].reference[0], "Alt loc fictiv")
        self.assertEqual(self.view(done).status, "different")
        self.assertEqual(self.view(done, 1).observations, 1)

    def test_atomic_confirmation_and_additive_legacy_migration(self):
        job = self.save(self.read())
        with self.store.connection() as db:
            db.execute("""CREATE TRIGGER stop_dkv BEFORE INSERT ON dkv_point_observations
                          BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.confirm(job)
        self.assertFalse(self.rows("confirmed_orders") or self.rows("vehicle_catalog") or self.rows("dkv_point_references"))
        self.assertEqual(self.store.get(job.id), job)
        with self.store.connection() as db:
            db.execute("DROP TRIGGER stop_dkv")
        done = self.confirm(job)
        self.confirm(self.save(self.read(header_test(), mode="demo")))
        self.confirm(self.save(self.read(header_test(), digest="openai:" + SAMPLE_SHA)))
        self.save(self.read(header_test()))
        bad = self.confirm(self.save(self.read(header_test())))
        with self.store.connection(write=True) as db:
            db.execute("UPDATE imports SET confirmation=NULL WHERE id=?", (bad.id,))
            db.execute("DROP TABLE dkv_point_observations")
            db.execute("DROP TABLE dkv_point_references")
        snapshot = {table: self.rows(table) for table in ["imports", "confirmed_orders", "vehicle_catalog"]}
        with patch("dkv_points._initialize", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                Store(self.path, provider=object())
        self.store = Store(self.path, provider=object())
        self.assertEqual(self.view(done).observations, 1)
        self.assertEqual([v[0] for v in self.rows("dkv_point_references")], ["DKV1"])
        self.assertEqual(len(self.rows("dkv_point_observations")), 1)
        self.store = Store(self.path, provider=object())
        for table, rows in snapshot.items():
            self.assertEqual(self.rows(table), rows)
        self.assertEqual(self.view(done).observations, 1)
        with self.store.connection() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_conflicting_history_is_not_silently_resolved_and_invalid_sources_are_ignored(self):
        first = self.confirm(self.save(self.read()))
        other = self.read()
        other.draft.orders[0].stops[1].site = "Alt punct confirmat"
        second = self.confirm(self.save(other))
        broken = self.confirm(self.save(self.read(header_test())))
        no_source = self.confirm(self.save(self.read(header_test())))
        broken.draft.source_orders = []
        no_source.extraction = None
        with self.store.connection(write=True) as db:
            for job in [broken, no_source]:
                db.execute("UPDATE imports SET job=? WHERE id=?", (job.model_dump_json(), job.id))
            db.execute("DROP TABLE dkv_point_observations")
            db.execute("DROP TABLE dkv_point_references")
        self.store = Store(self.path, provider=object())
        self.assertEqual(self.rows("dkv_point_references"), [])
        self.assertEqual(len(self.rows("dkv_point_observations")), 2)
        self.assertEqual(self.view(first).status, "conflict")
        third = self.confirm(self.save(self.read()))
        self.assertEqual(self.view(third).observations, 2)
        self.assertEqual(self.view(third).reference_version, 0)
        self.assertEqual(self.set_reference(second, 0).items[0].reference[0], "Alt punct confirmat")
        self.assertEqual(self.view(first).status, "different")
        self.assertEqual(self.view(self.read(header_test())).status, "unconfigured")

    def test_simultaneous_distinct_imports_do_not_overwrite_the_first_reference(self):
        first, second = self.read(header_test()), self.read(header_test())
        second.draft.orders[0].stops[0].site = "Altă colectare"
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.confirm, [self.save(first), self.save(second)]))
        views = [self.view(job) for job in results]
        self.assertEqual(sorted(v.status for v in views), ["different", "match"])
        self.assertEqual(views[0].reference, views[1].reference)
        self.assertTrue(all(v.reference_version == 1 and v.observations == 1 for v in views))
        self.assertEqual(len(self.rows("dkv_point_observations")), 2)
        self.assertEqual(len(self.rows("dkv_point_references")), 1)
