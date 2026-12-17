"""Regresii T06. Fără chei, fișiere de tură sau servicii externe."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pypdf import PdfWriter

from domain import Start, Update, issues_for
from local_recognition import extract
from local_store import ImportErrorResponse, Store
from pdf_worker import OcrError, process_pdf
from pilot import SAMPLE, make_review, new_job


def row(page, *lines, status="review", russian=()):
    def positioned(items):
        return [dict(text=text, x=x, y=y) for text, x, y in items]
    return dict(page=page, lines=positioned(lines), russian=positioned(russian), status=status)


def review(*rows):
    data, pages = extract(rows, len(rows))
    return make_review(new_job('local_review', page_count=len(rows)), data), pages


class RecognitionTests(unittest.TestCase):
    def test_index_and_partial_failure(self):
        rows = [row(i, ('L TM 007', .1, .1), ('DKV5 09 KOITO', .1, .23)) for i in range(1, 27)]
        rows[1] = row(2, status="failed")
        rows[7] = row(8, ("Observație", .2, .5))
        job, pages = review(*rows)
        self.assertEqual([p.page for p in pages], list(range(1, 27)))
        self.assertEqual(pages[1].status, 'failed')
        self.assertEqual(pages[7].text, "Observație")
        self.assertEqual(job.draft.unassigned_pages, [2, 8])
        self.assertEqual(len(job.draft.orders), 24)
        self.assertTrue(all(o.decision == 'pending' and o.route == 'DKV509'
                            and o.truck == 'LTM007' and o.template == 'DKV_KOITO' for o in job.draft.orders))
        self.assertEqual(job.extraction.orders[0].truck.raw, 'L TM 007')
        with self.assertRaises(ValueError):
            extract(rows[1:], 26)

    def test_corners_and_evidence(self):
        job, _ = review(row(1, ('LTM 014 CAP007', .1, .1), ('Check', .85, .05),
                            ('GEF 2 0081', .15, .16), ('Zagruzka 06:00', .1, .79)))
        op = job.operations[0]
        self.assertIsNone(op.current_trailer)
        self.assertEqual(op.next_trailer, '0081')
        self.assertEqual(op.suppressed_action_indices, [1])
        self.assertEqual(op.stages[0].task, 'check')
        self.assertIsNone(op.stages[0].time)
        self.assertEqual(job.draft.orders[0].actions[1].time, "06:00")

    def test_shared_page_and_second_language(self):
        job, _ = review(row(1, ('Order TEST-01', .1, .03), ('LTM112 DKV5', .1, .1),
                            ('GEF(2) 0021 GEF(1) 0011', .1, .14),
                            ('Order TEST-02', .1, .52), ('LTM112 DKV509', .2, .55),
                            ('CEV 0007', .1, .58), ('Check', .78, .54),
                            russian=[('Доставка до 23:00', .8, .06)]))
        first, second = job.draft.orders
        self.assertEqual(first.pages, second.pages)
        self.assertEqual(first.trailer, '0011')
        self.assertEqual(second.trailer, '0007')
        self.assertIsNone(first.route)
        self.assertEqual(job.extraction.orders[0].route.raw, 'DKV5')
        self.assertEqual(job.operations[0].stages[0].time_role, 'deadline')
        self.assertEqual(job.operations[0].stages[0].task, 'dostavka')
        self.assertEqual(job.operations[1].stages[0].task, 'check')

    def test_two_passes_and_text_layer(self):
        job, pages = review(dict(row(1, ('GEF(I) 0041', .2, .1), ('GEF(2) 0081', .1, .2),
                                      ('AOCTaBKa AO 23:00', .7, .07),
                                      russian=[('GEF(1) 0041', .2, .1), ('GEF(2) 0081', .1, .2),
                                               ('Доставка до 23:00', .7, .07)]),
                                  layer='DDV104'))
        op = job.operations[0]
        self.assertEqual((op.current_trailer, op.next_trailer), ('0041', '0081'))
        self.assertEqual(job.extraction.orders[0].trailer.raw, '0041')
        self.assertEqual(len(op.trailers), 2)
        self.assertEqual(op.line_number, 'DDV104')
        self.assertEqual([s.time_role for s in op.stages], ['deadline'])
        self.assertIn('GEF(I)', pages[0].text)

    def test_unassigned_only_and_text_without_position(self):
        job, _ = review(row(1), dict(row(2), layer="DDV104\nCheck"))
        self.assertEqual(job.draft.unassigned_pages, [1])
        self.assertEqual(job.draft.orders[0].route, 'DDV104')
        self.assertFalse(job.operations[0].stages)
        job.draft.unassigned_pages.append(2)
        self.assertIn("COVERAGE", [x.code for x in issues_for(job.extraction, job.draft, 2)])


class LocalImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "imports.sqlite3"
        self.store = Store(self.db)
        self.pdf = SAMPLE.read_bytes()

    def test_validation(self):
        for count, password, code in [(0, None, "PAGE_LIMIT"), (101, None, "PAGE_LIMIT"),
                                      (1, "secret", "LOCKED_PDF")]:
            writer = PdfWriter()
            for _ in range(count):
                writer.add_blank_page(10, 10)
            if password:
                writer.encrypt(password)
            data = BytesIO()
            writer.write(data)
            with self.assertRaisesRegex(OcrError, code):
                process_pdf(data.getvalue())
        with self.assertRaisesRegex(OcrError, 'NOT_PDF'):
            process_pdf(b'hello')
        with self.assertRaisesRegex(OcrError, 'FILE_TOO_LARGE'):
            process_pdf(b' ' * (10*1024**2+1))

    def test_resume_retry_and_persistence(self):
        _, demo = self.store.upload(self.pdf)
        _, local = self.store.upload(self.pdf, "local_review")
        self.assertNotEqual(demo.id, local.id)
        self.assertIsNone(local.extraction)
        with self.assertRaises(ImportErrorResponse):
            self.store.apply(local.id, Start(revision=1, approve_external=True))
        self.store.apply(local.id, Start(revision=1, approve_external=False))
        with patch('local_store.process_pdf', side_effect=OcrError('OCR_TIMEOUT')):
            Store(self.db).resume()
        failed = self.store.get(local.id)
        self.assertEqual((failed.status, failed.error_code), ('failed', 'OCR_TIMEOUT'))
        self.store.apply(local.id, Start(revision=failed.revision, approve_external=False))
        with patch('local_store.process_pdf', return_value=[row(1, ('LTM 007 DDV104', .1, .1))]) as scan:
            self.store.finish(local.id)
            self.store.finish(local.id)
            scan.assert_called_once()
        job = self.store.get(local.id)
        self.assertEqual(job.status, 'review')
        self.assertIsNone(job.error_code)
        job.draft.orders[0].truck = 'LTM011'
        saved = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        self.assertEqual(Store(self.db).upload(self.pdf, "local_review"), (200, saved))
        self.assertEqual(saved.extraction.orders[0].truck.raw, "LTM 007")
        self.assertEqual(saved.ocr_pages[0].text, "LTM 007 DDV104")
        self.assertEqual(self.store.get(demo.id), demo)
