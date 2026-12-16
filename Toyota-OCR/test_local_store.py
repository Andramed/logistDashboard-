from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from domain import Confirm, Start, Update
from local_store import ImportErrorResponse, Store
from pilot import SAMPLE


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "imports.sqlite3"
        self.store = Store(self.path)
        self.pdf = SAMPLE.read_bytes()
        _, self.job = self.store.upload(self.pdf)
        self.store.apply(self.job.id, Start(revision=self.job.revision, approve_external=False))
        self.store.resume()
        self.job = self.store.get(self.job.id)

    def save(self, include_both=False):
        self.job.draft.orders[0].truck = "LTM 007"
        self.job.draft.orders[0].decision = "include"
        self.job.draft.orders[1].decision = "include" if include_both else "exclude"
        return self.store.apply(self.job.id, Update(revision=self.job.revision, draft=self.job.draft))

    def test_revision_and_original_after_reopen(self):
        saved = self.save()
        reopened = Store(self.path)
        self.assertEqual(reopened.upload(self.pdf), (200, saved))
        self.assertEqual(reopened.source(saved.id), self.pdf)
        self.assertEqual(saved.extraction, self.job.extraction)
        self.assertEqual(saved.draft.orders[0].truck, 'LTM 007')
        with self.assertRaises(ImportErrorResponse) as error:
            self.save()
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(reopened.get(saved.id), saved)

    def test_concurrent_confirmation_and_replay(self):
        saved = self.save()
        cmd = Confirm(revision=saved.revision, checked_orders=[0, 1], accept_warnings=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = list(pool.map(lambda _: self.store.apply(saved.id, cmd), range(4)))
        self.assertEqual(len(jobs[0].saved_ids), 1)
        self.assertTrue(all(j == jobs[0] for j in jobs))
        self.assertEqual(Store(self.path).apply(saved.id, cmd), jobs[0])
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT id, import_id, order_index FROM confirmed_orders").fetchall(),
                             [(jobs[0].saved_ids[0], saved.id, 0)])

    def test_failure_after_first_order_rolls_back(self):
        saved = self.save(include_both=True)
        cmd = Confirm(revision=saved.revision, checked_orders=[0, 1], accept_warnings=True)
        with self.store.connection() as db:
            db.execute("""CREATE TRIGGER fail_second BEFORE INSERT ON confirmed_orders
                          WHEN NEW.order_index=1 BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.apply(saved.id, cmd)
        self.assertEqual(self.store.get(saved.id), saved)
        with self.store.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM confirmed_orders").fetchone()[0], 0)
            db.execute("DROP TRIGGER fail_second")
        self.assertEqual(len(self.store.apply(saved.id, cmd).saved_ids), 2)
