"""Recunoaștere vizuală privată. Niciun apel la inițializare sau la încărcarea PDF-ului."""
from dataclasses import dataclass, field
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from dotenv import dotenv_values

from budget import Ledger
from domain import (Extraction, Job, OpenAIAccess, OpenAIBatch, Order, Reading, Usage,
                    check_evidence, draft_of, issues_for, readings)
from pdf_worker import OcrError, process_pdf
from pilot import NoRedirect, decode
from routing import MODELS, PRIVATE_MODELS, Plan, decision
from toyota_rules import CORNERS, clock_time, marked_time, markers, operations

ROOT = Path(__file__).resolve().parent
API = 'https://api.openai.com/v1'
MAX_PAGES = 3
TIER = 'full'
MODEL = MODELS[TIER]


@dataclass(frozen=True)
class Credentials:
    key: str = field(repr=False)
    project: str = field(default='', repr=False)

    @property
    def configured(self):
        return bool(self.key) and all(
            part.isascii() and all(33 <= ord(ch) <= 126 for ch in part)
            for part in (self.key, self.project)
        )


def credentials(path=ROOT / '.env', env=None):
    """Proiect privat separat dacă există. Nu amestecăm cheia privată cu ID-ul de test."""
    env = os.environ if env is None else env
    values = dotenv_values(path, interpolate=False, encoding='utf-8-sig')

    def read(key):
        return (env.get(key) or values.get(key) or '').strip()

    if read('OPENAI_PRIVATE_API_KEY') or read('OPENAI_PRIVATE_PROJECT_ID'):
        return Credentials(read('OPENAI_PRIVATE_API_KEY'), read('OPENAI_PRIVATE_PROJECT_ID'))
    return Credentials(read('OPENAI_API_KEY'), read('OPENAI_PROJECT_ID'))


class ServiceError(Exception):
    """Numai coduri locale, fără textul furnizorului sau datele documentului."""


def available_pages(job):
    # Un order corectat sau adăugat de dispecer nu se rescrie la extinderea importului.
    used = {p for b in job.openai_batches if b.error_code is None for p in b.pages}
    if job.draft:
        used.update(p for order in job.draft.orders for p in order.pages)
    return [n for n in range(1, job.page_count + 1) if n not in used]


def recognition_plan(job, model=MODEL):
    return Plan(basis='selected_pages', external_call=False, items=[
        decision(TIER, available_pages(job), [], ['DISPATCH_HANDWRITING'], model=model)
    ])


def _uncertain(reading: Reading):
    # Validăm propunerea înainte de salvare. Păstrăm textul, pagina și sursa.
    if reading.quality in ('clear', 'uncertain'):
        reading.value = None
        reading.quality = 'uncertain'


def _check_time(note: Reading, reading: Reading) -> bool:
    if reading.quality != 'clear' or reading.page != note.page or not clock_time(reading.value):
        return False
    # Nu confundăm „Check 2026-12-17” cu 20:26 sau „17.12.2026” cu 17:12.
    text = re.sub(r'\b\d{1,4}([./-])\d{1,2}\1\d{1,4}\b', ' ', note.raw or '')
    hour, minute = reading.value.split(':')
    hour = '0?' + hour[1] if hour.startswith('0') else hour
    raised = minute.translate(str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹'))
    return (marked_time(text, reading.value, 'check')
            or bool(re.search(rf'(?<!\w){hour}(?:\s*[:.]\s*{minute}|{raised})(?!\w)', text)))


def _validate_private_fields(order: Order):
    identifiers = [order.order_ref, order.route, order.truck, order.trailer, *order.references]
    identifiers.extend(code.reading for code in order.header_codes)
    for reading in identifiers:
        if '?' in unicodedata.normalize('NFKC', (reading.raw or '') + (reading.value or '')):
            _uncertain(reading)
    for action in order.actions:
        note = action.note
        if action.origin not in CORNERS or (markers(note.raw) or [action.kind]) != ['check']:
            continue
        if note.quality == 'clear':
            note.value = note.raw
        if action.date.raw and (action.date.page != note.page or action.date.raw not in (note.raw or '')):
            _uncertain(action.date)
        if not _check_time(note, action.time):
            _uncertain(action.time)
            _uncertain(action.time_to)
            action.time_role = 'unknown'
        elif not _check_time(note, action.time_to):
            _uncertain(action.time_to)


def source_pages(result: Extraction, pages: list[int]):
    """Schema numerotează doar imaginile trimise. Mapăm dovezile în PDF-ul local."""
    check_evidence(result, len(pages))
    occupied = {p for order in result.orders for p in order.pages}
    if occupied.intersection(result.unassigned_pages):
        raise ValueError('INVALID_SOURCE_PAGE')
    for _, reading in readings(result):
        if reading.page is not None:
            reading.page = pages[reading.page - 1]
    for order in result.orders:
        order.pages = sorted({pages[i - 1] for i in order.pages})
        _validate_private_fields(order)
    result.unassigned_pages = [pages[i - 1] for i in result.unassigned_pages]
    return result


def append_orders(job: Job, result: Extraction):
    """Păstrăm orderele, corecturile și legăturile existente la lotul următor."""
    fresh = draft_of(result)
    if job.draft is None:
        job.draft, job.extraction = fresh, result
    else:
        start = len(job.extraction.orders)
        job.extraction.orders.extend(result.orders)
        job.extraction.unassigned_notes.extend(result.unassigned_notes)
        if job.draft.source_orders is not None:
            job.draft.source_orders.extend([[start + i] for i in range(len(fresh.orders))])
        job.draft.orders.extend(fresh.orders)
        job.draft.unassigned_notes.extend(fresh.unassigned_notes)
    for obj in (job.extraction, job.draft):
        assigned = {p for o in obj.orders for p in o.pages}
        obj.unassigned_pages = sorted(set(range(1, job.page_count + 1)) - assigned)
    job.operations = operations(job.draft)
    job.issues = issues_for(job.extraction, job.draft, job.page_count)


def total_usage(batches):
    entries = [b.usage for b in batches if b.usage is not None]
    if not entries:
        return None
    inputs = sum(e.input_tokens for e in entries)
    outputs = sum(e.output_tokens for e in entries)
    models = {e.model for e in entries}
    return Usage(model=entries[0].model if len(models) == 1 else None,
                 group=MODEL.group, input_tokens=inputs,
                 output_tokens=outputs, total_tokens=inputs + outputs)


class OpenAIOrders:
    def __init__(self, config: Credentials, ledger: Ledger):
        self.config = config
        self.ledger = ledger
        self.models: list[str] | None = None
        self._access_lock = Lock()
        self.instructions = (ROOT / 'prompt.txt').read_text(encoding='utf-8') + (
            '\nThe document is supplied as one or more page images. Number ONLY the supplied '
            'images consecutively from 1 in input order, for every page reference. '
            'Ignore printed page numbers. Retain all readable handwritten dispatch notes '
            'including superscript minutes. Identify each line first, then inspect the upper '
            'corners of that order before reading its timetable.'
        )
        self.prompt_version = hashlib.sha256(self.instructions.encode()).hexdigest()

    def _request(self, path, payload=None):
        if not self.config.configured:
            raise ServiceError('MISSING_KEY')
        headers = {'Authorization': 'Bearer ' + self.config.key}
        if self.config.project:
            headers['OpenAI-Project'] = self.config.project
        data = None
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = Request(API + path, data=data, headers=headers)
        try:
            # Unele cereri sunt facturabile. Nu reluăm și nu redirecționăm.
            with build_opener(NoRedirect()).open(req, timeout=120 if data else 15) as reply:
                value = json.load(reply)
        except HTTPError as exc:
            exc.close()
            raise ServiceError('OPENAI_HTTP_' + str(exc.code)) from None
        except (HTTPException, URLError, TimeoutError, OSError):
            raise ServiceError('CHECK_USAGE_BEFORE_RETRY' if path == '/responses'
                               else 'OPENAI_CONNECTION') from None
        except (ValueError, RecursionError):
            raise ServiceError('USAGE_UNKNOWN' if path == '/responses' else 'INVALID_OUTPUT') from None
        if not isinstance(value, dict):
            raise ServiceError('USAGE_UNKNOWN' if path == '/responses' else 'INVALID_OUTPUT')
        return value

    def check_access(self):
        # Doar o interogare de metadate. Nu expunem alte modele ale proiectului.
        # None permite modelul inițial. După o eroare trebuie să rămână lista goală.
        pending: list[str] = []
        with self._access_lock:
            self.models = pending
        data = self._request('/models').get('data')
        if not isinstance(data, list):
            raise ServiceError('INVALID_MODEL_LIST')
        listed = {item['id'] for item in data if isinstance(item, dict)
                  and isinstance(item.get('id'), str)}
        if MODEL.name in listed:
            listed.discard('gpt-5.4')  # O singură opțiune 5.4, preferăm versiunea fixată.
        allowed = [key for key in PRIVATE_MODELS if key in listed]
        with self._access_lock:
            # Ignorăm un răspuns întârziat dacă altă filă a început o verificare nouă.
            if self.models is not pending or not allowed:
                raise ServiceError('MODEL_UNAVAILABLE')
            self.models = allowed
        return OpenAIAccess(model=MODEL.name if MODEL.name in allowed else None, models=allowed)

    def resolve(self, name):
        # Clienții T07 cereau numai versiunea fixată. GPT-6 necesită verificare explicită.
        name = MODEL.name if name is None else name
        allowed = self.models if self.models is not None else [MODEL.name]
        if name not in allowed or name not in PRIVATE_MODELS:
            raise ServiceError('MODEL_UNAVAILABLE')
        return PRIVATE_MODELS[name]

    def prepare(self, job, pages, model=None):
        if not self.config.configured:
            raise ServiceError('MISSING_KEY')
        if (not pages or len(pages) > MAX_PAGES or pages != sorted(set(pages))
                or not set(pages) <= set(available_pages(job))):
            raise ServiceError('INVALID_PAGES')
        chosen = self.resolve(model)
        try:
            self.ledger.precheck(chosen.name)
        except ValueError as exc:
            raise ServiceError(str(exc)) from None
        except (OSError, sqlite3.Error):
            raise ServiceError('LEDGER_UNAVAILABLE') from None
        return OpenAIBatch(pages=pages, model=chosen.name, prompt_version=self.prompt_version)

    def _body(self, images, model):
        content = [{'type': 'input_text',
                    'text': 'Extract the Toyota transport orders from these page images.'}]
        for n, image in enumerate(images, start=1):
            content.append({'type': 'input_text', 'text': f'Page {n}'})
            content.append({'type': 'input_image', 'detail': model.detail,
                            'image_url': 'data:image/jpeg;base64,' + image})
        return {
            'model': model.name, 'instructions': self.instructions,
            'input': [{'role': 'user', 'content': content}],
            'text': {'format': {'type': 'json_schema', 'strict': True, 'name': 'toyota_orders_v3',
                                'schema': Extraction.model_json_schema()}},
        }

    def recognize(self, pdf, batch):
        # Păstrăm alegerea din lot, independent de selecțiile făcute în alte file.
        model = self.resolve(batch.model)
        try:
            images = process_pdf(pdf, render=batch.pages)
            if len(images) != len(batch.pages):
                raise ServiceError('RENDER_FAILED')
            body = self._body(images, model)
            self.ledger.precheck(model.name)
            count = self._request('/responses/input_tokens', body)
            if count.get('object') != 'response.input_tokens':
                raise ServiceError('INVALID_INPUT_COUNT')
            reservation = self.ledger.reserve(model.name, count.get('input_tokens'))
            response = self._request('/responses', {**body, 'max_output_tokens': model.max_output,
                                                    'store': False})
            # Înregistrăm inclusiv un răspuns incomplet sau un refuz, înainte de validare.
            self.ledger.settle(reservation, response)
            usage = response['usage']
            batch.usage = Usage(model=model.name, group=model.group, input_tokens=usage['input_tokens'],
                                output_tokens=usage['output_tokens'],
                                total_tokens=usage['input_tokens'] + usage['output_tokens'])
            result, _ = decode(response)
            return source_pages(result, batch.pages)
        except OcrError:
            raise ServiceError('RENDER_FAILED') from None
        except (sqlite3.Error, OSError):
            raise ServiceError('LEDGER_UNAVAILABLE') from None
        except (KeyError, AttributeError, TypeError, IndexError, RecursionError):
            raise ServiceError('INVALID_OUTPUT') from None
        except ValueError as exc:
            known = {'INCOMPLETE', 'REFUSED', 'INVALID_INPUT_COUNT', 'USAGE_UNKNOWN',
                     'DAILY_LIMIT', 'REQUEST_LIMIT', 'UTC_RESET_NEAR', 'INVALID_SOURCE_PAGE'}
            raise ServiceError(str(exc) if str(exc) in known else 'INVALID_OUTPUT') from None
