"""Upgrade local al tabelelor DKV existente. Numai ordere de test și baze temporare."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compact_review import AcceptGroup, ReviewedOrder
import dkv_points
from export import header_test
from local_store import ImportErrorResponse, Store
from pilot import SAMPLE_SHA
from test_compact_review import compact_example
from test_dkv import ink, loading_example
import test_dkv_points as samples
import vehicle_catalog


def example(family, task="zagruzka", pickup=None):
    source = loading_example() if family == "DKV1" else samples.loading5()
    order = source.orders[0]
    if task == "dostavka":
        order.actions = header_test().orders[0].actions
    if pickup is not None:
        next(s for s in order.stops if s.kind == "loading").site = ink(pickup)
    return source


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite3"
        # Start local fără inițializarea automată a punctelor. Acestea sunt
        # tabelele vechi, cu patru coloane în observații, înaintea upgrade-ului.
        self.p = samples.PointTests()
        self.p.n = 0
        self.p.store = Store(self.path)
        with self.p.store.connection(write=True) as db:
            vehicle_catalog.migrate(db)
            db.execute("""CREATE TABLE dkv_point_references(
                family TEXT PRIMARY KEY CHECK(family IN ('DKV1','DKV5')),
                sites TEXT NOT NULL, version INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE dkv_point_observations(
                order_id TEXT PRIMARY KEY REFERENCES confirmed_orders(id),
                family TEXT NOT NULL CHECK(family IN ('DKV1','DKV5')),
                sequence TEXT NOT NULL, eligible INTEGER NOT NULL CHECK(eligible IN (0,1)))""")
            db.execute("CREATE INDEX dkv_sequence ON dkv_point_observations(family, sequence)")
        self.p.store.provider = object()

    def legacy(self, source, *, reference=True, version=1):
        # Folosim confirmarea normală pentru datele orderului și chitanță.
        # Reproducem separat faptul că tabelele vechi ignorau statutul din antet.
        with patch("dkv_points.refresh_issues"), patch("dkv_points.learn"):
            job = self.p.confirm(self.p.save(self.p.read(source)))
        with self.p.store.connection(write=True) as db:
            for record, order in zip(job.saved_ids, job.draft.orders):
                fam = dkv_points.family(order.route)
                sites = [s.site for s in order.stops if s.kind in ("loading", "unloading", "delivery")]
                roles = dkv_points.ROLES[fam]
                self.assertEqual(len(sites), len(roles))
                sequence = json.dumps([(role, site.casefold()) for role, site in zip(roles, sites)], ensure_ascii=False)
                db.execute("INSERT INTO dkv_point_observations VALUES(?,?,?,1)", (record, fam, sequence))
                if reference:
                    db.execute("INSERT INTO dkv_point_references VALUES(?,?,?)",
                               (fam, json.dumps(sites, ensure_ascii=False), version))
        return job

    def snapshot(self):
        return {t: self.p.rows(t) for t in ("imports", "confirmed_orders", "vehicle_catalog",
                                           "dkv_point_observations", "dkv_point_references")}

    def reopen(self):
        self.p.store = Store(self.path, provider=object())
        with self.p.store.connection() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_old_delivery_is_preserved_but_not_counted_as_a_route(self):
        old = {fam: self.legacy(example(fam, "dostavka")) for fam in dkv_points.ROLES}
        before = self.snapshot()
        for _ in range(3):
            self.reopen()
            self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.p.rows("dkv_suspended_references"), before["dkv_point_references"])
        for _, _, sequence, eligible in self.p.rows("dkv_verified_observations"):
            self.assertEqual(json.loads(sequence), [["delivery", "test b"]])
            self.assertEqual(eligible, 0)
        for fam, delivery in old.items():
            view = self.p.view(delivery)
            self.assertEqual((view.task, view.status, view.observations), ("dostavka", "conflict", 1))
            self.assertFalse(view.eligible)
            self.assertEqual(view.reference, [])
            self.assertIn("suspendată", view.message)
            with self.assertRaises(ImportErrorResponse) as error:
                self.p.set_reference(delivery, 1)
            self.assertEqual(error.exception.status, 422)
            for pickup in (None, "Punct alternativ fictiv"):
                route = self.p.view(self.p.read(example(fam, pickup=pickup)))
                self.assertEqual((route.status, route.reference, route.observations), ("conflict", [], 0))
                self.assertIn("Stabilește referința " + fam, route.message)
                self.assertNotIn("Prima confirmare", route.message)
            missing = self.p.view(self.p.read(samples.delivery_example(fam, present=False)))
            self.assertEqual(missing.status, "missing")
            self.assertIn("livrarea lipsește", missing.message.casefold())
            self.assertIn("suspendată", missing.message)

    def test_matching_verified_loading_protects_the_exact_version_among_alternatives(self):
        self.legacy(example("DKV1", "dostavka"), version=4)
        same = self.legacy(example("DKV1"), reference=False)
        other = self.legacy(example("DKV1", pickup="Alt punct fictiv"), reference=False)
        good = self.legacy(example("DKV5"), version=7)
        self.legacy(example("DKV5", "dostavka"), reference=False)
        with self.p.store.connection(write=True) as db:
            db.execute("UPDATE dkv_point_references SET sites=? WHERE family='DKV5'",
                       (json.dumps([" TEST   A ", "Test B"]),))
            db.execute("UPDATE dkv_point_observations SET eligible=0 WHERE order_id=?", (good.saved_ids[0],))
        before = self.snapshot()
        self.reopen()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.p.rows("dkv_suspended_references"))
        for job, expected in ((same, 4), (good, 7)):
            view = self.p.view(job)
            self.assertTrue(view.eligible)
            self.assertEqual((view.status, view.reference_version, view.observations), ("match", expected, 1))
        self.assertEqual(self.p.view(other).status, "different")
        self.assertEqual(self.p.view(good).reference, [" TEST   A ", "Test B"])
        self.assertEqual(len(self.p.rows("dkv_verified_observations")), 5)

    def test_explicit_replacement_is_required_even_after_new_matching_confirmation(self):
        old = self.legacy(example("DKV5", "dostavka"), version=3)
        alternative = self.legacy(example("DKV5", pickup="Alt punct fictiv"), reference=False)
        self.reopen()
        current = self.p.save(self.p.read(example("DKV5")))
        self.assertTrue(any(i.code == "DKV_POINTS" and "suspendată" in i.message for i in current.issues))
        new = self.p.confirm(current)
        self.reopen()
        for job in (new, alternative):
            view = self.p.view(job)
            self.assertTrue(view.eligible)
            self.assertEqual((view.status, view.reference_version, view.reference), ("conflict", 3, []))
        before = self.snapshot()
        result = self.p.set_reference(alternative, 3).items[0]
        self.assertEqual((result.status, result.reference_version), ("match", 4))
        self.assertEqual(result.reference[0], "Alt punct fictiv")
        with self.assertRaises(ImportErrorResponse) as stale:
            self.p.set_reference(new, 3)
        self.assertEqual(stale.exception.status, 409)
        self.reopen()
        self.assertEqual(self.p.view(old).reference, ["Test B"])
        self.assertEqual(self.p.view(new).status, "different")
        self.assertEqual(self.p.rows("dkv_suspended_references"), before["dkv_point_references"])
        for table in ("imports", "confirmed_orders", "vehicle_catalog", "dkv_point_observations"):
            self.assertEqual(self.p.rows(table), before[table])

    def test_no_evidence_or_unreadable_reference_is_suspended_without_guessing(self):
        with self.p.store.connection(write=True) as db:
            db.execute("INSERT INTO dkv_point_references VALUES('DKV1',?,1)",
                       (json.dumps(["Test 1", "Test 2", "Test B"]),))
            db.execute("INSERT INTO dkv_point_references VALUES('DKV5','{',2)")
        before = self.snapshot()
        self.reopen()
        self.assertEqual(self.snapshot(), before)
        for fam in dkv_points.ROLES:
            view = self.p.view(self.p.read(example(fam)))
            self.assertEqual((view.status, view.reference), ("conflict", []))
            self.assertIn("suspendată", view.message)

    def test_missing_receipt_and_mismatched_record_cannot_support_or_replace(self):
        bad = self.legacy(example("DKV1"))
        mismatch = self.legacy(example("DKV5"))
        with self.p.store.connection(write=True) as db:
            db.execute("UPDATE imports SET confirmation=NULL WHERE id=?", (bad.id,))
            db.execute("UPDATE confirmed_orders SET data=? WHERE id=?",
                       (bad.draft.orders[0].model_dump_json(), mismatch.saved_ids[0]))
        before = self.snapshot()
        self.reopen()
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.p.rows("dkv_verified_observations"))
        for job in (bad, mismatch):
            view = self.p.view(job)
            self.assertFalse(view.eligible)
            self.assertIn("suspendată", view.message)
            with self.assertRaises(ImportErrorResponse) as error:
                self.p.set_reference(job, 1)
            self.assertEqual(error.exception.status, 422)

    def test_one_unreadable_record_keeps_the_other_verified_order_in_the_same_import(self):
        x = example("DKV1")
        x.orders.append(example("DKV5").orders[0])
        pair = self.legacy(x)
        with self.p.store.connection(write=True) as db:
            db.execute("UPDATE confirmed_orders SET data='{' WHERE id=?", (pair.saved_ids[0],))
        self.reopen()
        self.assertFalse(self.p.view(pair, 0).eligible)
        self.assertEqual(self.p.view(pair, 1).status, "match")
        self.assertEqual([row[0] for row in self.p.rows("dkv_suspended_references")], ["DKV1"])

    def test_unverified_receipts_invalid_sources_and_the_demo_are_not_evidence(self):
        for i, reason in enumerate(("demo", "receipt", "revision", "unchecked", "warnings", "source", "id")):
            job = self.legacy(example("DKV5"), reference=i == 0)
            with self.p.store.connection(write=True) as db:
                raw, = db.execute("SELECT confirmation FROM imports WHERE id=?", (job.id,)).fetchone()
                if reason == "demo":
                    db.execute("UPDATE imports SET digest=? WHERE id=?", ("openai:" + SAMPLE_SHA, job.id))
                elif reason == "receipt":
                    db.execute("UPDATE imports SET confirmation='{' WHERE id=?", (job.id,))
                elif reason in ("source", "id"):
                    if reason == "source":
                        job.draft.source_orders = [[99]]
                    else:
                        job.saved_ids = []
                    db.execute("UPDATE imports SET job=? WHERE id=?", (job.model_dump_json(), job.id))
                else:
                    receipt = json.loads(raw)
                    if reason == "revision":
                        receipt["revision"] += 1
                    elif reason == "unchecked":
                        receipt["checked_orders"] = []
                    else:
                        self.assertTrue(job.issues)
                        receipt["accept_warnings"] = False
                    db.execute("UPDATE imports SET confirmation=? WHERE id=?", (json.dumps(receipt), job.id))
        before = self.snapshot()
        self.reopen()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.p.rows("dkv_point_observations")), 7)
        self.assertFalse(self.p.rows("dkv_verified_observations"))
        self.assertEqual(self.p.rows("dkv_suspended_references"), before["dkv_point_references"])

    def test_invalid_legacy_delivery_does_not_create_a_conflict_for_an_unconfigured_family(self):
        self.legacy(example("DKV5", "dostavka"), reference=False)
        self.reopen()
        new = self.p.read(example("DKV5", pickup="Alt punct fictiv"))
        self.assertEqual(self.p.view(new).status, "unconfigured")
        current = self.p.confirm(self.p.save(new))
        self.assertEqual(self.p.view(current).status, "match")
        self.assertEqual(self.p.view(current).reference, ["Alt punct fictiv", "Test B"])

    def test_ambiguous_status_and_unclear_site_do_not_count(self):
        x = example("DKV1")
        x.orders[0].actions[0].note = ink("ZAGRUZKA DOSTAVKA")
        self.legacy(x)
        self.legacy(example("DKV5", pickup="Test ?"))
        self.reopen()
        self.assertFalse(self.p.rows("dkv_verified_observations"))
        self.assertEqual(len(self.p.rows("dkv_suspended_references")), 2)

    def test_legacy_variants_without_reference_still_require_a_choice(self):
        self.legacy(example("DKV1", "dostavka"), reference=False)
        a = self.legacy(example("DKV1"), reference=False)
        b = self.legacy(example("DKV1", pickup="Alt punct fictiv"), reference=False)
        self.reopen()
        self.assertFalse(self.p.rows("dkv_point_references"))
        self.assertEqual(self.p.view(a).status, "conflict")
        self.assertEqual(self.p.view(a).observations, 1)
        self.assertEqual(self.p.set_reference(b, 0).items[0].reference_version, 1)
        self.assertEqual(self.p.view(a).status, "different")
        self.assertEqual(self.p.view(b).status, "match")

    def test_suspension_is_visible_and_blocks_group_until_the_explicit_choice(self):
        self.legacy(example("DKV5", "dostavka"))
        candidate = self.legacy(example("DKV5", pickup="Alt punct fictiv"), reference=False)
        self.reopen()
        job = self.p.read(compact_example())
        first, second = self.p.store.compact(job.id).items
        self.assertTrue(first.eligible)
        self.assertFalse(second.eligible)
        self.assertTrue(any(p.code == "DKV_POINTS" and "suspendată" in p.message for p in second.issues))
        command = AcceptGroup(revision=job.revision, reviewed=[
            ReviewedOrder(order_index=0, reference_version=0), ReviewedOrder(order_index=1, reference_version=1)])
        with self.assertRaises(ImportErrorResponse) as error:
            self.p.store.apply(job.id, command)
        self.assertEqual(error.exception.problem.code, "NOT_ELIGIBLE")
        self.assertEqual(self.p.store.get(job.id), job)
        self.p.set_reference(candidate, 1)
        with self.assertRaises(ImportErrorResponse) as stale:
            self.p.store.apply(job.id, command)
        self.assertEqual(stale.exception.status, 409)
        self.assertEqual(self.p.store.compact(job.id).items[1].points.status, "different")

    def test_failed_upgrade_rolls_back_all_ddl_then_concurrent_restarts_run_it_once(self):
        self.legacy(example("DKV5", "dostavka"))
        before = self.snapshot()
        revalidate = dkv_points._revalidate

        def fail(db):
            self.assertTrue(db.in_transaction)
            revalidate(db)
            self.assertEqual(db.execute("SELECT count(*) FROM dkv_suspended_references").fetchone(), (1,))
            raise sqlite3.OperationalError("întrerupere simulată")

        with patch("dkv_points._revalidate", side_effect=fail):
            with self.assertRaises(sqlite3.OperationalError):
                self.reopen()
        self.assertEqual(self.snapshot(), before)
        with self.p.store.connection() as db:
            names = {name for name, in db.execute("SELECT name FROM sqlite_master")}
            self.assertTrue(names.isdisjoint({"dkv_observation_review", "dkv_suspended_references",
                                              "dkv_verified_observations"}))
        with patch("dkv_points._revalidate", wraps=revalidate) as run:
            with ThreadPoolExecutor(3) as pool:
                list(pool.map(lambda _: Store(self.path, provider=object()), range(3)))
            self.reopen()
            self.assertEqual(run.call_count, 1)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.p.rows("dkv_suspended_references")), 1)

    def test_direct_call_is_atomic_and_non_private_start_does_not_attempt_upgrade(self):
        self.legacy(example("DKV5", "dostavka"))
        store = Store(self.path)
        with store.connection() as db:
            with patch("dkv_points._supported", side_effect=sqlite3.OperationalError("test")):
                with self.assertRaises(sqlite3.OperationalError):
                    dkv_points.migrate(db)
            self.assertFalse(db.in_transaction)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='dkv_observation_review'").fetchone())
            dkv_points.migrate(db)
            self.assertFalse(db.in_transaction)
        self.reopen()
        self.assertEqual(len(self.p.rows("dkv_suspended_references")), 1)
