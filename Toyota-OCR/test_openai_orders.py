"""Probe izolate pentru ordere, numai cu date fictive și transport HTTP înlocuit."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import IncompleteRead
from io import BytesIO
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image
from pydantic import ValidationError
from pypdf import PdfWriter

from budget import Ledger, Policy
from domain import Confirm, Extraction, Job, Start, Update
from export import fake, header_test
from local_server import create_app
from local_store import ImportErrorResponse, Store
from openai_orders import (API, MODEL, Credentials, OpenAIOrders, ServiceError, available_pages,
                           credentials, recognition_plan)
from pdf_worker import OcrError, process_pdf
from pilot import NoRedirect, SAMPLE, new_job

NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
COUNT = {'object': 'response.input_tokens', 'input_tokens': 1250}


def fixture_ledger(path):
    return Ledger(path, Policy(profile='build', toyota_percent=80, max_request_tokens=24000),
                  clock=lambda: NOW)


def document(n=5):
    writer = PdfWriter()
    for i in range(n):
        writer.add_blank_page(width=420, height=470 + 20 * i)
    writer.add_metadata({'/Title': 'hidden-test-metadata'})
    pdf = BytesIO()
    writer.write(pdf)
    return pdf.getvalue()


def completion(result=None, **changes):
    text = (result or header_test()).model_dump_json()
    return {
        'status': 'completed',
        'usage': {'input_tokens': 1250, 'output_tokens': 550, 'total_tokens': 1800},
        'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': text}]}],
        **changes,
    }


class PrivateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.ledger = fixture_ledger(self.path / "tokens.db")
        self.config = Credentials('unit-only', 'project-example')
        self.provider = OpenAIOrders(self.config, self.ledger)
        self.db = self.path / 'imports.db'
        self.store = Store(self.db, self.provider)
        self.pdf = document()
        self.transport = self.enterContext(patch('openai_orders.build_opener'))
        self.open = self.transport.return_value.open
        self.open.side_effect = AssertionError("Apel extern neașteptat")

    def replies(self, *values):
        self.open.side_effect = [
            x if isinstance(x, Exception) else BytesIO(json.dumps(x).encode()) for x in values
        ]

    def begin(self, job, pages, approve=True, model=None):
        return self.store.apply(job.id, Start(revision=job.revision, pages=pages, approve_external=approve, model=model))

    def finish(self, job, pages):
        active = self.begin(job, pages)
        self.store.finish(job.id, active.revision)
        return self.store.get(job.id)

    def rejected(self, code, fn, *args):
        with self.assertRaises(ImportErrorResponse) as error:
            fn(*args)
        self.assertEqual(error.exception.problem.code, code)

    def test_credentials_isolated_no_secrets_in_repr(self):
        path = self.path / 'temporary.env'
        path.write_text('OPENAI_API_KEY=file-only\nOPENAI_PROJECT_ID=ordinary\n', encoding='utf-8-sig')
        self.assertEqual(credentials(path, {}), Credentials('file-only', 'ordinary'))
        self.assertEqual(credentials(path, {'OPENAI_API_KEY': 'sys-only'}),
                         Credentials('sys-only', 'ordinary'))
        env = {'OPENAI_PRIVATE_API_KEY': 'unused-test-value'}
        self.assertEqual(credentials(path, env), Credentials('unused-test-value'))
        self.assertFalse(credentials(path, {'OPENAI_PRIVATE_PROJECT_ID': 'isolated'}).configured)
        self.assertFalse(credentials(path, {'OPENAI_API_KEY': 'x\nbad'}).configured)
        self.assertNotIn('unit-only', repr(self.config))
        self.assertNotIn('project-example', repr(self.config))
        with self.assertRaisesRegex(ValueError, 'PRIVATE_SESSION_REQUIRED'):
            create_app(self.path, config=self.config)
        self.open.assert_not_called()

    def test_access_check_model_only_and_sanitized_errors(self):
        self.replies({'data': [{'id': MODEL.name}]}, {'data': [{'id': 'other-model'}]},
                     IncompleteRead(b'not-for-user'))
        result = self.provider.check_access()
        self.assertEqual((result.model, result.models), (MODEL.name, [MODEL.name]))
        req = self.open.call_args.args[0]
        self.assertEqual(req.full_url, API + '/models')
        self.assertEqual(req.get_method(), 'GET')
        self.assertIsNone(req.data)
        self.assertEqual(req.get_header('Authorization'), 'Bearer unit-only')
        self.assertEqual(req.get_header('Openai-project'), 'project-example')
        self.assertIsInstance(self.transport.call_args.args[0], NoRedirect)
        self.assertIsNone(self.transport.call_args.args[0].redirect_request())
        for code in ('MODEL_UNAVAILABLE', 'OPENAI_CONNECTION'):
            with self.assertRaisesRegex(ServiceError, '^' + code + '$'):
                self.provider.check_access()
        for status in (401, 403, 404, 429, 503):
            self.replies(HTTPError('unused', status, 'unit-only', {}, BytesIO(b'not-for-user')))
            with self.assertRaisesRegex(ServiceError, '^OPENAI_HTTP_' + str(status) + '$'):
                self.provider.check_access()
        self.assertEqual(self.ledger.report().pools[1].reserved, 0)

    def test_project_list_filters_duplicates_and_never_changes_the_default_silently(self):
        allowed = ['gpt-6.3-astra', 'gpt-6.2-astra', 'gpt-6-astra', 'gpt-6.2-sol',
                   'gpt-6.1-sol', 'gpt-6-sol', 'gpt-6.1-terra', 'gpt-6-luna']
        names = [*allowed, 'gpt-6.3-astra', 'gpt-6', 'custom-model', 'gpt-6.2-sol-law',
                 'gpt-6.3-astra-healthcare', 'gpt-5.4-mini', 'gpt-6-astra/bad']
        self.replies({'data': [None, {}, {'id': []}, *({'id': n} for n in reversed(names))]},
                     {'data': [{'id': 'gpt-5.4'}]},
                     {'data': [{'id': 'gpt-5.4'}, {'id': MODEL.name}]}, {'data': {}})
        result = self.provider.check_access()
        self.assertEqual(result.models, allowed)
        self.assertIsNone(result.model)
        with self.assertRaisesRegex(ServiceError, 'MODEL_UNAVAILABLE'):
            self.provider.resolve(None)
        self.assertEqual(self.provider.check_access().models, ['gpt-5.4'])
        self.assertEqual(self.provider.check_access().models, [MODEL.name])
        with self.assertRaisesRegex(ServiceError, 'INVALID_MODEL_LIST'):
            self.provider.check_access()
        self.assertTrue(all(c.args[0].data is None for c in self.open.call_args_list))

    def test_failed_recheck_blocks_previous_and_default_model_until_success(self):
        job = self.store.upload(self.pdf, 'private')[1]
        other = 'gpt-6.2-sol'
        allowed = {'data': [{'id': MODEL.name}, {'id': other}]}
        for response, code in [
            (TimeoutError(), 'OPENAI_CONNECTION'),
            (HTTPError('unused', 401, 'test', {}, BytesIO()), 'OPENAI_HTTP_401'),
            ({'data': {}}, 'INVALID_MODEL_LIST'),
            ({'data': []}, 'MODEL_UNAVAILABLE'),
        ]:
            with self.subTest(code=code):
                self.replies(allowed, response)
                self.provider.check_access()
                self.assertEqual(self.provider.resolve(other).name, other)
                with self.assertRaisesRegex(ServiceError, code):
                    self.provider.check_access()
                self.assertEqual(self.provider.models, [])
                for model in (other, MODEL.name, None):
                    self.rejected('MODEL_UNAVAILABLE', self.begin, job, [1], True, model)
                self.assertEqual(self.store.get(job.id), job)
        self.replies(allowed)
        self.provider.check_access()
        self.rejected('APPROVAL_REQUIRED', self.begin, job, [1], False, other)
        self.assertEqual(self.provider.resolve(other).name, other)
        self.assertTrue(all(call.args[0].full_url == API + '/models' for call in self.open.call_args_list))
        self.assertEqual(self.ledger.report().pools[1].reserved, 0)

    def test_late_model_list_cannot_reverse_a_newer_failed_check(self):
        started, release = Event(), Event()

        def delayed(request, timeout):
            self.assertEqual(request.full_url, API + '/models')
            started.set()
            self.assertTrue(release.wait(5))
            return BytesIO(json.dumps({'data': [{'id': MODEL.name}]}).encode())

        self.open.side_effect = delayed
        with ThreadPoolExecutor(max_workers=1) as pool:
            previous = pool.submit(self.provider.check_access)
            try:
                self.assertTrue(started.wait(5))
                self.replies(TimeoutError())
                with self.assertRaisesRegex(ServiceError, 'OPENAI_CONNECTION'):
                    self.provider.check_access()
            finally:
                release.set()
            with self.assertRaisesRegex(ServiceError, 'MODEL_UNAVAILABLE'):
                previous.result()
        self.assertEqual(self.provider.models, [])
        self.assertEqual(self.open.call_count, 2)

    def test_question_marks_are_not_digits_in_private_identifiers(self):
        result = header_test()
        item = result.orders[0]

        # Simulăm un răspuns contradictoriu, cu cifre inventate și calitate „clear”.
        def guess(raw, value):
            return item.route.model_copy(update={'raw': raw, 'value': value})

        item.order_ref = guess('TEST-0?', 'TEST-09')
        item.route = guess('DKV5 0?', 'DKV509')
        item.truck = guess('LTM 0?7', 'LTM007')
        item.trailer = guess('00?7', '0007')
        item.header_codes[0].reading = item.truck.model_copy()
        item.header_codes[1].reading = item.trailer.model_copy()
        item.header_codes[2].reading = guess('0012', '0012')
        item.references = [guess('R?1', 'R01'), guess('R002', 'R002')]
        self.replies(COUNT, completion(result))
        job = self.finish(self.store.upload(self.pdf, 'private')[1], [3])
        draft, op = job.draft.orders[0], job.operations[0]
        self.assertEqual((draft.order_ref, draft.route, draft.truck, draft.trailer), (None,) * 4)
        self.assertEqual([c.reading for c in draft.header_codes], [None, None, '0012'])
        self.assertEqual(draft.references, [None, 'R002'])
        self.assertEqual((op.line_number, op.fleet_number, op.current_trailer), (None,) * 3)
        self.assertEqual(op.next_trailer, '0012')
        original = job.extraction.orders[0]
        self.assertEqual((original.route.raw, original.route.page), ('DKV5 0?', 3))
        self.assertEqual((original.route.quality, original.route.value), ('uncertain', None))
        self.assertEqual(original.header_codes[1].reading.raw, '00?7')
        self.assertIn('/extraction/orders/0/route', [i.path for i in job.issues if i.code == 'CHECK_SOURCE'])
        draft.route = 'DKV501'
        saved = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        restored = self.store.get(job.id)
        self.assertEqual(restored.draft.orders[0].route, 'DKV501')
        self.assertEqual(restored.extraction, saved.extraction)
        self.assertEqual(restored.extraction, job.extraction)
        self.assertEqual(self.open.call_count, 2)

    def test_check_without_written_time_cannot_inherit_another_interval(self):
        result = header_test()
        order = result.orders[0]
        check = order.actions[0]
        check.note.raw, check.note.value = 'Check', 'Check 23:40'
        check.kind = 'check'
        check.date = order.stops[0].date.model_copy()
        check.time = order.stops[0].time_from.model_copy()
        check.time_to = order.stops[1].time_from.model_copy()
        check.time_role = 'appointment'
        order.actions.append(check.model_copy(deep=True))
        other = order.actions[1]
        other.origin, other.kind = 'body', 'loading'
        other.note.raw = other.note.value = 'Loading 23:40 – 03:15'
        self.replies(COUNT, completion(result))
        job = self.finish(self.store.upload(self.pdf, 'private')[1], [1])
        draft, op = job.draft.orders[0], job.operations[0]
        action, = op.stages
        self.assertEqual((action.task, action.needs_stage_check), ('check', True))
        self.assertEqual(draft.actions[0].note, 'Check')
        self.assertIsNone(action.date)
        self.assertEqual((action.time, action.time_to, action.time_role), (None, None, 'unknown'))
        self.assertIsNone(draft.actions[0].time)
        self.assertEqual((draft.actions[1].time, draft.actions[1].time_to), ('23:40', '03:15'))
        self.assertEqual(op.suppressed_action_indices, [1])
        self.assertEqual(draft.stops[0].time_from, '23:40')
        self.assertEqual(job.extraction.orders[0].actions[0].time.raw, '23:40')
        draft.actions[0].time, draft.actions[0].time_role = '01:20', 'check'
        saved = self.store.apply(job.id, Update(revision=job.revision, draft=job.draft))
        self.assertEqual(saved.operations[0].stages[0].time, '01:20')
        self.assertEqual(saved.extraction, job.extraction)
        self.assertEqual(self.open.call_count, 2)

    def test_check_with_a_date_does_not_turn_it_into_a_time(self):
        result = header_test()
        order = result.orders[0]
        order.actions.append(order.actions[0].model_copy(deep=True))
        for action, day, guess in zip(order.actions, ['2026-12-17', '17.12.2026'], ['20:26', '17:12']):
            action.note.raw = action.note.value = 'Check ' + day
            action.date = order.stops[0].date.model_copy(update={'raw': day})
            action.time.raw = action.time.value = guess
            action.kind = 'check'
        self.replies(COUNT, completion(result))
        job = self.finish(self.store.upload(self.pdf, 'private')[1], [1])
        self.assertEqual([(s.date, s.time) for s in job.operations[0].stages], [('2026-12-17', None)] * 2)

    def test_check_preserves_its_own_written_time_only(self):
        result = header_test()
        for note, end in [('Check 00³⁰ – 01:05', '01:05'), ('Check 00:30', None)]:
            with self.subTest(note=note):
                check = result.orders[0].actions[0]
                check.origin, check.kind = 'upper_left', 'other'
                check.note.raw = check.note.value = note
                check.time_role = 'check'
                check.time_to = check.time.model_copy(update={'raw': '01:05', 'value': '01:05'})
                self.replies(COUNT, completion(result))
                job = self.finish(self.store.upload(document(2 if end else 3), 'private')[1], [1])
                stage, = job.operations[0].stages
                self.assertEqual((stage.task, stage.time, stage.time_to), ('check', '00:30', end))

    def test_private_model_bound_to_each_approved_batch_and_shared_ledger(self):
        job = self.store.upload(self.pdf, 'private')[1]
        chosen = 'gpt-6.3-astra'
        for name in (chosen, 'gpt-6', 'unknown', '', MODEL.name + '/other'):
            self.rejected('MODEL_UNAVAILABLE', self.begin, job, [1], True, name)
        demo = self.store.upload(SAMPLE.read_bytes(), 'demo')[1]
        self.rejected('LOCAL_ONLY', self.begin, demo, None, False, chosen)
        self.open.assert_not_called()
        self.replies({'data': [{'id': chosen}, {'id': MODEL.name}]}, COUNT, completion(),
                     COUNT, completion(), HTTPError('unused', 403, 'test', {}, BytesIO()))
        self.provider.check_access()
        self.rejected('MODEL_UNAVAILABLE', self.begin, job, [1], True, 'gpt-6-luna')
        self.rejected('APPROVAL_REQUIRED', self.begin, job, [1], False, chosen)
        with self.assertRaises(ValidationError):
            self.begin(job, [1], True, [chosen])
        plan = recognition_plan(job, self.provider.resolve(chosen))
        self.assertEqual((plan.items[0].model, plan.items[0].group), (chosen, 'advanced'))
        active = self.begin(job, [1], True, chosen)
        self.assertEqual(active.openai_batches[-1].model, chosen)
        self.store.finish(job.id, active.revision)
        first = self.store.get(job.id)
        self.assertEqual(first.usage.model, chosen)
        both = self.finish(first, [2])
        self.assertIsNone(both.usage.model)
        self.assertEqual(both.usage.total_tokens, 3600)
        self.assertEqual([b.usage.model for b in both.openai_batches], [chosen, MODEL.name])
        with self.ledger.transaction() as db:
            self.assertEqual(db.execute('SELECT model, pool FROM calls ORDER BY id').fetchall(),
                             [(chosen, 'advanced'), (MODEL.name, 'advanced')])
        active = self.begin(both, [3], True, chosen)
        self.store.finish(job.id, active.revision)
        failed = self.store.get(job.id)
        self.assertEqual(failed.error_code, 'OPENAI_HTTP_403')
        self.assertEqual(failed.openai_batches[-1].model, chosen)
        self.assertEqual(failed.draft, both.draft)
        posted = [json.loads(c.args[0].data)['model'] for c in self.open.call_args_list[1:]]
        self.assertEqual(posted, [chosen, chosen, MODEL.name, MODEL.name, chosen])

    def test_upload_local_until_approved_no_mode_switch(self):
        offline = Store(self.db)
        self.rejected('PRIVATE_ONLY', offline.upload, self.pdf, 'private')
        status, job = self.store.upload(self.pdf, 'private')
        self.assertEqual((status, job.page_count, job.status), (201, 5, 'uploaded'))
        self.assertEqual(self.store.upload(self.pdf, 'private'), (200, job))
        self.rejected('PRIVATE_ONLY', offline.source, job.id)
        self.rejected('PRIVATE_ONLY', offline.get, job.id)
        local = self.store.upload(self.pdf, 'local_review')[1]
        demo = self.store.upload(SAMPLE.read_bytes(), 'demo')[1]
        self.assertNotEqual(local.id, job.id)
        for other in (local, demo):
            self.rejected('LOCAL_ONLY', self.begin, other, [1])
            self.rejected('LOCAL_ONLY', self.begin, other, [1], False)
        plan = recognition_plan(job)
        self.assertFalse(plan.external_call)
        self.assertEqual(plan.items[0].pages, [1, 2, 3, 4, 5])
        self.rejected('APPROVAL_REQUIRED', self.begin, job, [1], False)
        for pages in (None, [], [0], [-1], [1, 2, 3, 4], [1, 1], [3, 1], [6]):
            self.rejected('INVALID_PAGES', self.begin, job, pages)
        for bad in ([True], ['1'], [1.0]):
            with self.assertRaises(ValidationError):
                self.begin(job, bad)
        self.provider.config = Credentials('')
        self.rejected('MISSING_KEY', self.begin, job, [1])
        self.assertEqual(self.store.get(job.id), job)
        self.open.assert_not_called()

    def test_only_selected_jpegs_count_before_generation_remap_and_merge(self):
        job = self.store.upload(self.pdf, 'private')[1]
        result = header_test()
        result.orders[0].pages = [1, 2]
        result.orders[0].actions[0].note.page = 2
        self.replies(COUNT, completion(result), COUNT, completion(fake()))
        done = self.finish(job, [2, 4])
        self.assertEqual((done.status, done.error_code, done.saved_ids), ('review', None, []))
        requests = [call.args[0] for call in self.open.call_args_list]
        self.assertEqual([req.full_url for req in requests],
                         [API + '/responses/input_tokens', API + '/responses'])
        count, generate = [json.loads(req.data) for req in requests]
        self.assertEqual(generate, {**count, 'store': False, 'max_output_tokens': MODEL.max_output})
        self.assertEqual(count['model'], MODEL.name)
        self.assertTrue(count['text']['format']['strict'])
        self.assertEqual(count['text']['format']['schema'], Extraction.model_json_schema())
        self.assertNotIn('hidden-test-metadata', str(count))
        self.assertNotIn('unit-only', str(count))
        self.assertNotIn('input_file', str(count))
        content = count['input'][0]['content']
        pictures = [v for v in content if v['type'] == 'input_image']
        self.assertEqual(len(pictures), 2)
        for picture, expected in zip(pictures, process_pdf(self.pdf, render=[2, 4])):
            self.assertEqual(picture['image_url'], 'data:image/jpeg;base64,' + expected)
            self.assertEqual(picture['detail'], 'high')
            with Image.open(BytesIO(base64.b64decode(expected))) as jpeg:
                self.assertEqual(jpeg.format, 'JPEG')
                self.assertFalse(jpeg.getexif())
        first = done.extraction.orders[0]
        self.assertEqual(first.pages, [2, 4])
        self.assertEqual(first.actions[0].note.page, 4)
        self.assertEqual(first.actions[0].time.page, 2)
        self.assertEqual(first.actions[0].time.raw, '00³⁰')
        self.assertEqual(done.operations[0].current_trailer, '0007')
        self.assertEqual(done.draft.orders[0].decision, 'pending')
        self.assertEqual(done.draft.unassigned_pages, [1, 3, 5])
        self.assertEqual(done.usage.total_tokens, 1800)
        self.assertNotIn('unit-only', done.model_dump_json())
        self.rejected('INVALID_PAGES', self.begin, done, [4])
        original = first.model_dump()
        draft = done.draft
        draft.orders[0].route = 'DKV007'
        draft.orders[0].pages.append(3)
        draft.unassigned_pages.remove(3)
        draft.orders[0].decision = 'include'
        draft.source_orders = [[0]]
        saved = self.store.apply(done.id, Update(revision=done.revision, draft=draft))
        self.assertEqual(available_pages(saved), [1, 5])
        self.rejected('INVALID_PAGES', self.begin, saved, [3])
        second = self.finish(saved, [5])
        self.assertEqual(second.extraction.orders[0].model_dump(), original)
        self.assertEqual(second.draft.orders[0].route, 'DKV007')
        self.assertEqual(second.draft.orders[0].decision, 'include')
        self.assertEqual(second.draft.source_orders, [[0], [1], [2]])
        self.assertEqual(second.draft.unassigned_pages, [1])
        self.assertEqual(second.extraction.unassigned_pages, [1, 3])
        self.assertEqual(second.draft.orders[1].pages, [5])
        self.assertEqual(second.draft.orders[2].pages, [5])
        self.assertEqual(second.usage.total_tokens, 3600)
        self.assertEqual([b.pages for b in second.openai_batches], [[2, 4], [5]])
        self.assertEqual(self.ledger.report().pools[1].reserved, 0)
        self.assertEqual(self.open.call_count, 4)
        self.assertEqual(Store(self.db, self.provider).upload(self.pdf, 'private'), (200, second))

    def test_concurrent_start_and_refresh_cannot_repeat_request(self):
        job = self.store.upload(self.pdf, 'private')[1]
        self.replies(COUNT, completion())
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(self.begin, job, [1]) for _ in range(2)]
            errors = [task.exception() for task in tasks if task.exception() is not None]
            self.assertEqual([error.problem.code for error in errors], ['STALE_REVISION'])
            active = next(task.result() for task in tasks if not task.exception())
            self.store.finish(job.id)
            self.store.finish(job.id, job.revision)
            self.open.assert_not_called()
            tasks = [pool.submit(self.store.finish, job.id, active.revision) for _ in range(2)]
            for task in tasks:
                task.result()
        self.assertEqual(self.store.get(job.id).status, 'review')
        self.assertEqual(self.open.call_count, 2)
        self.rejected('STALE_REVISION', self.begin, job, [1])

    def test_restart_does_not_generate_or_resume_external_request(self):
        job = self.store.upload(self.pdf, 'private')[1]
        active = self.begin(job, [1])
        Store(self.db).resume()
        self.assertEqual(self.store.get(job.id), active)
        Store(self.db, self.provider).resume()
        self.store.finish(job.id, active.revision)
        failed = self.store.get(job.id)
        self.assertEqual((failed.status, failed.error_code), ('failed', 'CHECK_USAGE_BEFORE_RETRY'))
        self.assertEqual(available_pages(failed), [1, 2, 3, 4, 5])
        self.open.assert_not_called()

    def test_budget_guard_before_count_and_before_response(self):
        job = self.store.upload(self.pdf, 'private')[1]
        self.ledger.policy.profile = 'off'
        self.rejected('DAILY_LIMIT', self.begin, job, [1])
        self.ledger.policy.profile = 'build'
        self.ledger.policy.max_request_tokens = MODEL.max_output
        self.rejected('REQUEST_LIMIT', self.begin, job, [1])
        self.ledger.policy.max_request_tokens = 24000
        self.ledger.clock = lambda: NOW.replace(hour=23, minute=59)
        self.rejected('UTC_RESET_NEAR', self.begin, job, [1])
        self.ledger.clock = lambda: NOW
        self.open.assert_not_called()
        self.replies({**COUNT, 'input_tokens': 16000}, {**COUNT, 'input_tokens': True}, {})
        for expected in ['REQUEST_LIMIT', 'INVALID_INPUT_COUNT', 'INVALID_INPUT_COUNT']:
            job = self.finish(job, [1])
            self.assertEqual(job.error_code, expected)
            self.assertIsNone(job.usage)
        self.assertEqual(self.open.call_count, 3)
        for call in self.open.call_args_list:
            self.assertTrue(call.args[0].full_url.endswith('/input_tokens'))
        self.assertEqual(self.ledger.report().pools[1].reserved, 0)

    def test_failed_second_batch_cannot_overwrite_first(self):
        job = self.store.upload(self.pdf, 'private')[1]
        self.replies(COUNT, completion(), COUNT, completion(status='incomplete'))
        first = self.finish(job, [1])
        fail = self.finish(first, [2])
        self.assertEqual(fail.error_code, 'INCOMPLETE')
        self.assertEqual(fail.status, 'review')
        self.assertEqual((fail.extraction, fail.draft), (first.extraction, first.draft))
        self.assertEqual(available_pages(fail), [2, 3, 4, 5])
        self.assertEqual(fail.usage.total_tokens, 3600)
        self.assertEqual(fail.openai_batches[-1].usage.output_tokens, 550)
        self.assertEqual(self.ledger.report().pools[1].reserved, 0)
        self.begin(fail, [2])
        self.store.resume()
        resumed = self.store.get(job.id)
        self.assertEqual(resumed.error_code, 'CHECK_USAGE_BEFORE_RETRY')
        self.assertEqual((resumed.draft, resumed.status), (first.draft, 'review'))
        self.assertEqual(self.open.call_count, 4)

    def test_invalid_evidence_refusal_and_bad_json_cannot_be_confirmed(self):
        job = self.store.upload(self.pdf, 'private')[1]
        outside = header_test()
        outside.orders[0].route.page = 2
        duplicate = header_test()
        duplicate.unassigned_pages = [1]
        refusal = [{'type': 'message', 'content': [{'type': 'refusal', 'refusal': 'not-for-user'}]}]
        cases = [
            ('INVALID_SOURCE_PAGE', completion(outside)), ('INVALID_SOURCE_PAGE', completion(duplicate)),
            ('REFUSED', completion(output=refusal)), ('INVALID_OUTPUT', completion(output=[])),
        ]
        for expected, value in cases:
            self.replies(COUNT, value)
            job = self.finish(job, [1])
            self.assertEqual((job.status, job.error_code), ('failed', expected))
            self.assertIsNone(job.extraction)
            self.assertIsNone(job.draft)
            self.assertEqual(job.openai_batches[-1].usage.total_tokens, 1800)
            self.assertNotIn('not-for-user', job.model_dump_json())
            self.rejected('WRONG_STATE', self.store.apply, job.id,
                          Confirm(revision=job.revision, checked_orders=[], accept_warnings=True))
        self.assertEqual(job.usage.total_tokens, len(cases) * 1800)
        self.assertEqual(self.ledger.report().pools[1].reserved, 0)

    def test_timeout_and_unknown_usage_hold_reservations_without_retry(self):
        job = self.store.upload(self.pdf, 'private')[1]
        self.replies(COUNT, TimeoutError('private-data'), COUNT, completion(usage=None))
        for i, code in enumerate(('CHECK_USAGE_BEFORE_RETRY', 'USAGE_UNKNOWN'), 1):
            job = self.finish(job, [1])
            self.assertEqual((job.status, job.error_code), ('failed', code))
            self.assertIsNone(job.usage)
            self.assertNotIn('private-data', job.model_dump_json())
            self.store.resume()
            self.assertEqual(self.open.call_count, i * 2)
            self.assertEqual(self.ledger.report().pools[1].reserved, i * (1250 + 63 + MODEL.max_output))

    def test_no_orders_no_fabrication_requires_manual_review(self):
        result = Extraction(orders=[], unassigned_notes=[], unassigned_pages=[])
        job = self.store.upload(self.pdf, 'private')[1]
        self.replies(COUNT, completion(result))
        done = self.finish(job, [4, 5])
        self.assertEqual(done.draft.orders, [])
        self.assertEqual(done.draft.unassigned_pages, [1, 2, 3, 4, 5])
        self.assertEqual(available_pages(done), [1, 2, 3])
        self.assertIn('NO_ORDERS', [issue.code for issue in done.issues])

    def test_bad_pdf_cannot_be_rendered_or_sent(self):
        self.rejected('INVALID_PDF', self.store.upload, b'%PDF-invalid', 'private')
        with self.assertRaisesRegex(OcrError, 'INVALID_PAGES'):
            process_pdf(self.pdf, render=[6])
        job = new_job('private', 'fake', 1)
        batch = self.provider.prepare(job, [1])
        with self.assertRaisesRegex(ServiceError, 'RENDER_FAILED'):
            self.provider.recognize(b'%PDF-bad', batch)
        self.open.assert_not_called()

    def test_dkv_reloads_legacy_review_without_retry_or_loss_of_corrections(self):
        from test_dkv import loading_example
        job = self.store.upload(self.pdf, 'private')[1]
        self.replies(COUNT, completion(loading_example()))
        done = self.finish(job, [3])
        original = done.extraction.model_copy(deep=True)
        raw = done.model_dump()
        item = raw['draft']['orders'][0]
        item['truck'] = 'LTM007'
        item['notes'] = ['Corectură locală']
        for stop in item['stops']:
            stop.pop('arrival_role')
        old = raw['operations'][0]
        old.pop('dkv_dispatch')
        old['stop_times_suppressed'] = True
        old['stages'][0].pop('source_stop_index')
        old['stages'][0].update(time=None, destination=None, destination_type=None)
        with self.store.connection(write=True) as db:
            db.execute('UPDATE imports SET job=? WHERE id=?', (json.dumps(raw), job.id))
        restarted = Store(self.db, self.provider)
        current = restarted.get(job.id)
        self.assertEqual(restarted.upload(self.pdf, 'private'), (200, current))
        self.assertEqual(current.extraction, original)
        self.assertEqual(current.extraction.orders[0].stops[1].time_from.page, 3)
        self.assertEqual(current.draft.orders[0].truck, 'LTM007')
        self.assertIn('Corectură locală', current.draft.orders[0].notes)
        self.assertEqual(current.operations[0].stages[0].time, '23:30')
        self.assertEqual(current.operations[0].stages[0].destination, 'Depozit Nord')
        self.assertEqual(current.revision, done.revision)
        self.assertEqual(current.usage, done.usage)
        current.draft.orders[0].stops[1].time_from = '22:35'
        saved = restarted.apply(job.id, Update(revision=current.revision, draft=current.draft))
        self.assertEqual(restarted.get(job.id).operations[0].stages[0].time, '22:35')
        self.assertEqual(saved.extraction, original)
        self.assertEqual(self.open.call_count, 2)

    def test_dkv_direct_images_and_status_correction_after_first_loading(self):
        from test_dkv import loading_example
        job = self.store.upload(self.pdf, 'private')[1]
        self.replies(COUNT, completion(loading_example()))
        result = self.finish(job, [2])
        self.assertIsNone(result.ocr_pages)
        request = json.loads(self.open.call_args.args[0].data)
        prompt = request['instructions']
        self.assertLess(prompt.index('FIRST identify the full transport line'), prompt.index('FIRST loading stop'))
        self.assertIn('upper left', prompt)
        self.assertIn('TMMF', prompt)
        self.assertIn('driver changes', prompt)
        self.assertEqual(sum(p['type']=='input_image' for p in request['input'][0]['content']), 1)
        self.assertEqual(result.operations[0].stages[0].time, '23:30')
        action = result.draft.orders[0].actions[0]
        action.kind, action.note = 'dostavka', 'Доставка'
        saved = self.store.apply(job.id, Update(revision=result.revision, draft=result.draft))
        stage = saved.operations[0].stages[0]
        self.assertEqual((stage.destination, stage.time), ('TMMF', None))
        self.assertTrue(saved.operations[0].stop_times_suppressed)
        self.assertEqual(saved.extraction.orders[0].actions[0].note.raw, 'Загрузка')
        self.assertEqual(self.open.call_count, 2)

    def test_old_job_deserializes_without_openai_fields(self):
        data = new_job().model_dump()
        del data['openai_batches']
        self.assertEqual(Job.model_validate(data).openai_batches, [])


if __name__ == '__main__':
    unittest.main()
