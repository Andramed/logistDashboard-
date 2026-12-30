"""Catalog Toyota pe o bază temporară, cu ordere integral fictive."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from domain import CodeDraft, Confirm, OpenAIBatch, Reading, Update
from export import header_test, r
from local_store import ImportErrorResponse, Store
from pilot import SAMPLE_SHA, make_review, new_job


def uncertain(text):
    return Reading.model_validate(r(text, "handwritten", "uncertain"))


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "imports.sqlite3"
        self.store = Store(self.path, provider=object())
        self.serial = 0

    def review(self, *, mode="private", digest=None, extraction=None):
        self.serial += 1
        name = f"synthetic-{self.serial}"
        job = make_review(new_job(mode, name, 1), extraction or header_test())
        if mode == "private":
            job.openai_batches = [OpenAIBatch(pages=[1], model="test", prompt_version="test")]
        content = name.encode()
        digest = digest or ("openai:" + sha256(content).hexdigest())
        with self.store.connection(write=True) as db:
            db.execute("INSERT INTO imports(id,digest,pdf,job) VALUES(?,?,?,?)",
                       (name, digest, content, job.model_dump_json()))
        return job

    def update(self, job):
        return self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))

    def edit(self, job, truck="LTM 0013", current="0007", following="T02", line="DKV5 09"):
        order = job.draft.orders[0]
        order.route, order.truck = line, truck
        order.header_codes[1].reading, order.header_codes[2].reading = current, following
        order.decision = "include"
        return self.update(job)

    def confirm(self, job):
        return self.store.apply(job.id, Confirm(revision=job.revision, accept_warnings=True,
                                checked_orders=list(range(len(job.draft.orders)))))

    def rows(self):
        with self.store.connection() as db:
            return db.execute("SELECT kind, identifier, line, value FROM vehicle_catalog "
                              "ORDER BY kind, identifier").fetchall()

    def test_final_confirmation_only_replay_corrected_values_and_reopen(self):
        first = self.review()
        saved = self.edit(first, truck="LTM 9999", current="0900")
        self.assertEqual(self.rows(), [])
        corrected = self.edit(saved)
        self.assertEqual(self.rows(), [])
        for revision, checked, warnings in [(saved.revision, [0], True),
                                           (corrected.revision, [], True),
                                           (corrected.revision, [0], False)]:
            with self.assertRaises(ImportErrorResponse):
                self.store.apply(corrected.id, Confirm(revision=revision, checked_orders=checked,
                                                       accept_warnings=warnings))
            self.assertEqual(self.rows(), [])
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(self.confirm, [corrected] * 3))
        self.assertEqual(results, [results[0]] * 3)
        self.store = Store(self.path, provider=object())
        self.assertEqual(self.confirm(corrected), results[0])
        self.assertEqual(self.store.get(first.id).extraction, first.extraction)
        self.assertEqual(self.rows(), [
            ("trailer", "0007", "DKV509", "0007"),
            ("trailer", "T02", "DKV509", "T02"),
            ("truck", "LTM0013", "DKV509", "LTM 0013")])
        same = self.edit(self.review(), truck="ltm-0013", line="dkv509", current="t-02", following="0007")
        self.assertEqual([v.status for v in self.store.catalog(same.id, 0).items], ["known"] * 3)
        self.confirm(same)
        self.assertEqual(len(self.rows()), 3)

    def test_masks_partial_symbols_ambiguity_and_unchanged_source(self):
        self.confirm(self.edit(self.review()))
        x = header_test()
        order = x.orders[0]
        order.truck = uncertain("LTM 00？3")
        order.header_codes[0].reading = uncertain("00?3")
        order.header_codes[1].reading = uncertain("00?7")
        order.header_codes[2].reading = uncertain("T0")
        job = self.review(extraction=x)
        view = self.store.catalog(job.id, 0)
        self.assertEqual(view.line, "DKV509")
        self.assertEqual([(v.header_index, v.status, v.candidates) for v in view.items],
                         [(None, "single", ["LTM 0013"]), (1, "single", ["0007"]), (2, "single", ["T02"])])
        self.confirm(self.edit(self.review(), truck="LTM0023", current="0027", following="T07"))
        self.confirm(self.edit(self.review(), truck="ZTM0013", current="T97", following=None))
        changed = self.store.catalog(job.id, 0)
        self.assertEqual([v.status for v in changed.items], ["ambiguous"] * 3)
        self.assertEqual(changed.items[0].candidates, ["LTM 0013", "LTM0023"])
        self.assertEqual(changed.items[1].candidates, ["0007", "0027"])
        self.assertEqual(changed.items[2].candidates, ["T02", "T07"])
        self.assertEqual(self.store.get(job.id), job)
        self.assertIsNone(job.draft.orders[0].truck)
        self.assertIsNone(job.draft.orders[0].trailer)

    def test_header_fragment_company_and_trailer_letters(self):
        self.confirm(self.edit(self.review()))
        self.confirm(self.edit(self.review(), truck="TCL0013", current="T04", following=None))
        x = header_test()
        x.orders[0].header_codes[0].reading = uncertain("13")
        x.orders[0].header_codes[1].reading = uncertain("T??")
        job = self.review(extraction=x)
        view = self.store.catalog(job.id, 0)
        self.assertEqual(view.items[0].candidates, ["LTM 0013"])
        self.assertEqual(view.items[1].candidates, ["T02", "T04"])
        x.orders[0].truck = uncertain("13")
        job = self.review(extraction=x)
        self.assertEqual(self.store.catalog(job.id, 0).items[0].candidates, ["LTM 0013"])
        x.orders[0].truck = uncertain("???0013")
        x.orders[0].header_codes.pop(0)
        job = self.review(extraction=x)
        self.assertEqual(self.store.catalog(job.id, 0).items[0].candidates, ["LTM 0013", "TCL0013"])

    def test_reordering_uses_only_unambiguous_original_and_correct_header(self):
        self.confirm(self.edit(self.review()))
        x = header_test()
        x.orders[0].header_codes[0].reading = uncertain("77?8")
        x.orders.append(x.orders[0].model_copy(deep=True))
        x.orders[1].header_codes[0].reading = uncertain("00?3")
        x.orders[1].header_codes[2].reading = uncertain("T0?")
        x.orders[1].header_codes.reverse()
        job = self.review(extraction=x)
        job.draft.orders.reverse()
        job.draft.source_orders = [[1], [0]]
        saved = self.update(job)
        view = self.store.catalog(saved.id, 0)
        self.assertEqual(view.items[0].candidates, ["LTM 0013"])
        self.assertEqual((view.items[1].header_index, view.items[1].candidates), (0, ["T02"]))
        self.assertEqual(self.store.catalog(saved.id, 1).items[0].candidates, [])
        saved.draft.source_orders = [[1, 0], []]
        merged = self.update(saved)
        self.assertFalse(any(v.candidates for v in self.store.catalog(merged.id, 0).items))

    def test_unknown_incomplete_and_empty_are_never_automatically_assigned(self):
        self.confirm(self.edit(self.review()))
        unseen = self.edit(self.review(), truck="LTM 9910", current="0899", following=None)
        view = self.store.catalog(unseen.id, 0)
        self.assertEqual([v.status for v in view.items], ["new", "new", "empty"])
        self.assertTrue(all(not v.candidates for v in view.items))
        self.assertEqual(view.trailers, ["0007", "T02"])
        self.confirm(unseen)
        self.assertIn(("truck", "LTM9910", "DKV509", "LTM 9910"), self.rows())
        incomplete = self.edit(self.review(), truck="LTM ????", current="9?99", following="?")
        before = self.rows()
        self.assertEqual([v.status for v in self.store.catalog(incomplete.id, 0).items], ["unmatched"] * 3)
        self.confirm(incomplete)
        self.assertEqual(self.rows(), before)
        for line in ("DKV5", "DKV5 0", "DKV5??", "XY12"):
            job = self.edit(self.review(), truck="RTS0001", current="0023", line=line)
            view = self.store.catalog(job.id, 0)
            self.assertIsNone(view.line)
            self.assertFalse(view.items or view.trucks or view.trailers)
            self.confirm(job)
        self.assertEqual(self.rows(), before)

    def test_line_isolation_and_conflicting_owner(self):
        self.confirm(self.edit(self.review()))
        for other in ("DKV510", "DKV0509", "DKV1 03", "CAP009"):
            job = self.edit(self.review(), truck="LTM00?3", current="0?07", following=None, line=other)
            view = self.store.catalog(job.id, 0)
            self.assertFalse(view.trucks or view.trailers or any(v.candidates for v in view.items))
            self.assertNotIn("DKV509", view.model_dump_json())
        job = self.edit(job, truck="LTM0013", line="CAP009", current="0007", following="0009")
        view = self.store.catalog(job.id, 0)
        self.assertEqual([v.status for v in view.items], ["conflict", "conflict", "new"])
        self.confirm(job)
        self.assertEqual([row[1] for row in self.rows() if row[2] == "CAP009"], ["0009"])
        self.assertEqual(len(self.rows()), 4)

    def test_excluded_order_and_contradictory_batch(self):
        x = header_test()
        x.orders.append(x.orders[0].model_copy(deep=True))
        job = self.review(extraction=x)
        other = job.draft.orders[1]
        other.decision, other.truck, other.route = "exclude", "TCL003", "DDV099"
        other.header_codes[1].reading = "IGNORE99"
        self.confirm(self.edit(job))
        self.assertEqual(len(self.rows()), 3)
        self.assertFalse(any(row[2] == "DDV099" for row in self.rows()))
        job = self.review(extraction=x)
        other = job.draft.orders[1]
        other.decision, other.truck, other.route = "include", "TCL003", "DDV099"
        other.header_codes[1].reading = "0111"
        saved = self.edit(job, truck="TCL003", current="0111", following=None)
        self.assertEqual([v.status for v in self.store.catalog(saved.id, 0).items][:2], ["conflict"] * 2)
        self.confirm(saved)
        self.assertEqual(len(self.rows()), 3)

    def test_header_roles_fallback_and_independent_kinds(self):
        job = self.edit(self.review(), truck="RTS900", current=None, following="RTS900")
        self.assertIsNone(job.draft.orders[0].trailer)
        self.confirm(job)
        self.assertEqual([row[1] for row in self.rows()], ["RTS900", "RTS900"])
        for label, number in (("CEV", "C08"), ("GEF", "G04"), (None, "0002")):
            job = self.review()
            order = job.draft.orders[0]
            order.decision, order.truck = "include", None
            order.header_codes.clear()
            if label:
                order.header_codes.append(CodeDraft(label=label, reading=number))
            else:
                order.trailer = number
            self.confirm(self.update(job))
        job = self.review()
        self.assertEqual(self.store.catalog(job.id, 0).trailers, ["0002", "C08", "G04", "RTS900"])

    def test_demo_local_and_sample_never_read_or_feed_catalog(self):
        for mode in ("demo", "local_review", "openai_test"):
            job = self.edit(self.review(mode=mode))
            with self.assertRaises(ImportErrorResponse) as denied:
                self.store.catalog(job.id, 0)
            self.assertEqual(denied.exception.status, 403)
            self.confirm(job)
        sample = self.edit(self.review(digest="openai:" + SAMPLE_SHA))
        self.assertFalse(self.store.catalog(sample.id, 0).enabled)
        self.confirm(sample)
        self.assertEqual(self.rows(), [])
        real = self.review()
        with self.assertRaises(ImportErrorResponse) as denied:
            Store(self.path).catalog(real.id, 0)
        self.assertEqual(denied.exception.status, 403)
        for index in (-1, 1):
            with self.assertRaises(ImportErrorResponse):
                self.store.catalog(real.id, index)

    def test_failure_rolls_back_import_and_catalog(self):
        job = self.edit(self.review())
        with self.store.connection() as db:
            db.execute("""CREATE TRIGGER fail_vehicle BEFORE INSERT ON vehicle_catalog
                          WHEN NEW.kind='trailer' BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.confirm(job)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.store.get(job.id), job)
        with self.store.connection() as db:
            self.assertFalse(db.execute("SELECT 1 FROM confirmed_orders").fetchone())

    def test_upgrade_preserves_rows_backfills_once_and_skips_unverified_history(self):
        saved = self.confirm(self.edit(self.review()))
        self.edit(self.review(), truck="RTS0010", current="0999")
        self.confirm(self.edit(self.review(mode="demo"), truck="RTS0044", current="0055"))
        self.confirm(self.edit(self.review(digest="openai:" + SAMPLE_SHA), truck="RTS0077", current="0066"))
        bad = self.confirm(self.edit(self.review(), truck="TCL008", current="T03"))
        with self.store.connection(write=True) as db:
            db.execute("UPDATE imports SET confirmation=NULL WHERE id=?", (bad.id,))
            db.execute("DROP TABLE vehicle_catalog")
            prior = db.execute("SELECT * FROM imports ORDER BY id").fetchall()
            prior_orders = db.execute("SELECT * FROM confirmed_orders ORDER BY id").fetchall()
        Store(self.path)
        with self.store.connection() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='vehicle_catalog'").fetchone())
        with patch("vehicle_catalog._insert", side_effect=sqlite3.IntegrityError):
            with self.assertRaises(sqlite3.IntegrityError):
                Store(self.path, provider=object())
        self.store = Store(self.path, provider=object())
        self.assertEqual([row[1] for row in self.rows()], ["0007", "T02", "LTM0013"])
        with patch("vehicle_catalog._history", side_effect=AssertionError):
            reopened = Store(self.path, provider=object())
        self.assertEqual(reopened.get(saved.id), saved)
        with reopened.connection() as db:
            self.assertEqual(db.execute("SELECT * FROM imports ORDER BY id").fetchall(), prior)
            self.assertEqual(db.execute("SELECT * FROM confirmed_orders ORDER BY id").fetchall(), prior_orders)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
