"""Importuri Toyota pe disc, într-un singur spațiu local."""
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib
import secrets
import sqlite3
from threading import Lock

from domain import Confirm, Problem, Start, Update, issues_for, read_stored_job
from local_recognition import extract
from pdf_worker import OcrError, process_pdf
from openai_orders import OpenAIOrders, ServiceError, append_orders, total_usage
from pilot import SAMPLE_SHA, make_review, new_job, require_sample, sample_result
from toyota_rules import operations, sync_trailer
import vehicle_catalog
import dkv_points
import compact_review


class ImportErrorResponse(Exception):
    def __init__(self, status, code, message, issues=()):
        super().__init__(message)
        self.status = status
        self.problem = Problem(code=code, message=message, issues=list(issues))


class Store:
    def __init__(self, path: Path, provider: OpenAIOrders | None = None):
        self.provider = provider
        self._ai_lock = Lock()
        self._ocr_lock = Lock()
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS imports (
                    id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
                    pdf BLOB NOT NULL, job TEXT NOT NULL, confirmation TEXT
                );
                CREATE TABLE IF NOT EXISTS confirmed_orders (
                    id TEXT PRIMARY KEY, import_id TEXT NOT NULL REFERENCES imports(id),
                    order_index INTEGER NOT NULL, data TEXT NOT NULL,
                    UNIQUE(import_id, order_index)
                );
            """)
        if self.provider is not None:
            with self.connection(write=True) as db:
                vehicle_catalog.migrate(db)
                dkv_points.migrate(db)

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                if write:
                    # Serializăm citirea reviziei și scrierea în toate procesele.
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def row(self, db, job_id):
        row = db.execute("SELECT job, confirmation FROM imports WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise ImportErrorResponse(404, "NOT_FOUND", "Import inexistent.")
        job = read_stored_job(row[0])
        if job.mode == 'private' and self.provider is None:
            raise ImportErrorResponse(403, "PRIVATE_ONLY", "Deschide importul cu PORNESTE-OPENAI.bat.")
        return job, row[1]

    @staticmethod
    def current_review(db, job):
        # O ciornă din versiunea anterioară poate conține avertismente pentru
        # colectări inactive. Recalculăm doar afișarea, fără a rescrie importul.
        dkv_points.refresh_issues(db, job)
        return job

    def upload(self, pdf, mode="demo"):
        if mode == "demo":
            try:
                require_sample(pdf)
            except ValueError:
                raise ImportErrorResponse(422, "DEMO_ONLY", "În simulare se acceptă doar PDF-ul de test.")
            digest, count = SAMPLE_SHA, None
        elif mode in ("local_review", "private"):
            if mode == "private" and self.provider is None:
                raise ImportErrorResponse(403, "PRIVATE_ONLY", "Pornește PORNESTE-OPENAI.bat.")
            digest = ("openai:" if mode == "private" else "local:") + hashlib.sha256(pdf).hexdigest()
            with self.connection() as db:
                row = db.execute("SELECT job FROM imports WHERE digest=?", (digest,)).fetchone()
                if row:
                    return 200, self.current_review(db, read_stored_job(row[0]))
            try:
                count = process_pdf(pdf)
            except OcrError as error:
                code = str(error)
                message = {
                    "NOT_PDF": "Alege un document PDF.",
                    "INVALID_PDF": "Documentul PDF este deteriorat sau incomplet.",
                    "LOCKED_PDF": "PDF criptat. Alege o copie fără parolă.",
                    "PAGE_LIMIT": "Documentul trebuie să conțină între 1 și 100 de pagini.",
                    "FILE_TOO_LARGE": "Fișierul depășește 10 MiB.",
                    "PDF_ISOLATION": "Windows nu a permis pornirea procesului izolat pentru PDF.",
                    "OCR_TIMEOUT": "Verificarea PDF a durat prea mult. Încearcă un fișier mai mic.",
                }.get(code, "PDF-ul nu a putut fi verificat local.")
                raise ImportErrorResponse(422, code, message) from None
        else:
            raise ImportErrorResponse(422, "INVALID_MODE", "Mod de import necunoscut.")
        with self.connection(write=True) as db:
            row = db.execute("SELECT job FROM imports WHERE digest=?", (digest,)).fetchone()
            if row:
                return 200, self.current_review(db, read_stored_job(row[0]))
            prefix = {"demo": "demo-", "local_review": "local-", "private": "ai-"}[mode]
            job = new_job(mode, prefix + secrets.token_hex(12), count)
            db.execute("INSERT INTO imports(id,digest,pdf,job) VALUES(?,?,?,?)",
                       (job.id, digest, pdf, job.model_dump_json()))
            return 201, job

    def get(self, job_id):
        with self.connection() as db:
            return self.current_review(db, self.row(db, job_id)[0])

    def compact(self, job_id):
        with self.connection() as db:
            db.execute("BEGIN")
            job, _ = self.row(db, job_id)
            if job.mode != "private":
                raise ImportErrorResponse(403, "PRIVATE_ONLY", "Lista compactă este disponibilă în modul privat.")
            if job.status != "review" or not job.draft or not job.extraction:
                raise ImportErrorResponse(409, "WRONG_STATE", "Deschide un import în verificare.")
            return compact_review.review(db, job)

    @staticmethod
    def accept_group(db, job, command):
        if job.mode != "private":
            raise ImportErrorResponse(403, "PRIVATE_ONLY", "Selectarea în grup este disponibilă în modul privat.")
        ids = [item.order_index for item in command.reviewed]
        if (not ids or len(ids) != len(set(ids)) or
                any(i < 0 or i >= len(job.draft.orders) for i in ids)):
            raise ImportErrorResponse(422, "INVALID_GROUP", "Selectează ordere distincte din lista curentă.")
        # În aceeași tranzacție cu salvarea, inclusiv când alt import a modificat
        # catalogul sau referințele fără să schimbe revizia acestei ciorne.
        rows = compact_review.review(db, job).items
        for selected in command.reviewed:
            row = rows[selected.order_index]
            version = row.points.reference_version if row.points else None
            if selected.reference_version != version:
                raise ImportErrorResponse(409, "STALE_REFERENCE", "Referința s-a schimbat. Verifică din nou lista.")
            if not row.eligible:
                raise ImportErrorResponse(422, "NOT_ELIGIBLE",
                                          f"Verifică individual orderul {row.order_index + 1}.", row.issues)
        for i in ids:
            job.draft.orders[i].decision = "include"
        job.issues = issues_for(job.extraction, job.draft, job.page_count)
        dkv_points.refresh_issues(db, job)

    def dkv_review(self, job_id, command=None):
        with self.connection(write=command is not None) as db:
            if command is None:
                db.execute("BEGIN")
            job, _ = self.row(db, job_id)
            if job.mode != "private":
                raise ImportErrorResponse(403, "PRIVATE_ONLY", "Referințele DKV sunt disponibile doar în modul privat.")
            if job.status not in ("review", "confirmed") or not job.draft:
                raise ImportErrorResponse(409, "WRONG_STATE", "Punctele sunt disponibile după citirea documentului.")
            view = dkv_points.review(db, job)
            if command is None:
                return view
            if job.status != "confirmed":
                raise ImportErrorResponse(409, "WRONG_STATE", "Confirmă întâi importul.")
            item = next((v for v in view.items if v.order_index == command.order_index), None)
            if not item:
                raise ImportErrorResponse(422, "DKV_SOURCE", "Alege un order DKV1 sau DKV5 inclus în import.")
            if command.revision != job.revision or command.reference_version != item.reference_version:
                raise ImportErrorResponse(409, "STALE_REFERENCE", "Referința s-a schimbat. Reîncarcă și verifică punctele.")
            if not dkv_points.replace(db, job, item):
                raise ImportErrorResponse(422, "DKV_INCOMPLETE", "Referința necesită un traseu complet și clar, în ordine.")
            return dkv_points.review(db, job)

    def catalog(self, job_id, order_index):
        with self.connection() as db:
            db.execute("BEGIN")
            job, _ = self.row(db, job_id)
            if job.mode != "private":
                raise ImportErrorResponse(403, "PRIVATE_ONLY", "Catalogul este disponibil doar în modul privat.")
            if job.status != "review" or not job.draft:
                raise ImportErrorResponse(409, "WRONG_STATE", "Deschide un import în verificare.")
            if not 0 <= order_index < len(job.draft.orders):
                raise ImportErrorResponse(404, "NOT_FOUND", "Order inexistent.")
            return vehicle_catalog.suggestions(db, job, order_index)

    def source(self, job_id):
        with self.connection() as db:
            self.row(db, job_id)
            row = db.execute("SELECT pdf FROM imports WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise ImportErrorResponse(404, "NOT_FOUND", "Import inexistent.")
            return row[0]

    def _finish_private(self, job, revision):
        # Numai sarcina creată la aprobarea acestei revizii are voie să inițieze apelul.
        with self._ai_lock:
            if self.get(job.id).revision != revision:
                return
            batch = job.openai_batches[-1]
            try:
                result = self.provider.recognize(self.source(job.id), batch)
                append_orders(job, result)
            except ServiceError as error:
                job.error_code = batch.error_code = str(error)
            except Exception:
                # Un răspuns neașteptat nu trebuie să publice un rezultat parțial sau date brute.
                job = self.get(job.id)
                job.openai_batches[-1].usage = batch.usage
                job.error_code = job.openai_batches[-1].error_code = 'CHECK_USAGE_BEFORE_RETRY'
            job.usage = total_usage(job.openai_batches)
            job.status = 'review' if job.draft is not None else 'failed'
            job.revision += 1
            self._publish(job, revision)

    def finish(self, job_id, approved_revision=None):
        # Nu ținem tranzacția de scriere deschisă în timpul recunoașterii.
        job = self.get(job_id)
        if job.status != "processing":
            return
        revision = job.revision
        if job.mode == "private":
            if approved_revision == revision:
                self._finish_private(job, revision)
            return
        if job.mode == "demo":
            make_review(job, sample_result())
            self._publish(job, revision)
            return
        with self._ocr_lock:
            if self.get(job_id).revision != revision:
                return
            try:
                rows = process_pdf(self.source(job_id), job.page_count)
                result, job.ocr_pages = extract(rows, job.page_count)
                make_review(job, result)
            except (OcrError, ValueError, TypeError, KeyError, IndexError) as error:
                job.error_code = str(error) if isinstance(error, OcrError) else "OCR_INVALID"
                job.status = "failed"
                job.revision += 1
            self._publish(job, revision)

    def _publish(self, job, revision):
        with self.connection(write=True) as db:
            current, _ = self.row(db, job.id)
            if current.status == "processing" and current.revision == revision:
                db.execute("UPDATE imports SET job=? WHERE id=?", (job.model_dump_json(), job.id))

    def resume(self, local=None):
        with self.connection() as db:
            pending = db.execute(
                "SELECT id, json_extract(job,'$.mode') FROM imports "
                "WHERE json_extract(job,'$.status')='processing'").fetchall()
        for job_id, mode in pending:
            if mode == "private":
                if self.provider is None or local is True:
                    continue
                # Un apel întrerupt ar putea fi deja facturat. Nu îl reluăm la pornire.
                job = self.get(job_id)
                if job.status != 'processing':
                    continue
                revision = job.revision
                job.status = 'review' if job.draft is not None else 'failed'
                job.error_code = 'CHECK_USAGE_BEFORE_RETRY'
                if job.openai_batches:
                    job.openai_batches[-1].error_code = job.error_code
                job.revision += 1
                self._publish(job, revision)
            elif local is None or (mode == "local_review") == local:
                self.finish(job_id)

    def apply(self, job_id, command):
        with self.connection(write=True) as db:
            job, confirmation = self.row(db, job_id)
            if isinstance(command, Confirm) and confirmation and Confirm.model_validate_json(confirmation) == command:
                return job
            if command.revision != job.revision:
                raise ImportErrorResponse(409, "STALE_REVISION", "Reîncarcă versiunea curentă.")
            if isinstance(command, Start) and job.mode == "private":
                if job.status not in ("uploaded", "review", "failed"):
                    raise ImportErrorResponse(409, "WRONG_STATE", "Acțiune indisponibilă în această stare.")
                if not command.approve_external:
                    raise ImportErrorResponse(422, "APPROVAL_REQUIRED", "Aprobă separat trimiterea paginilor și costul posibil.")
                try:
                    batch = self.provider.prepare(job, command.pages, command.model)
                except ServiceError as error:
                    messages = {
                        'MISSING_KEY': 'Configurează cheia OpenAI pe server și repornește aplicația.',
                        'MODEL_UNAVAILABLE': 'Verifică accesul și alege un model disponibil în proiect.',
                        'INVALID_PAGES': 'Selectează pagini distincte, disponibile, în ordinea PDF-ului.',
                        'DAILY_LIMIT': 'Bugetul zilnic este epuizat sau dezactivat.',
                        'REQUEST_LIMIT': 'Plafonul pe cerere este prea mic pentru acest model.',
                        'UTC_RESET_NEAR': 'Reîncearcă după ora 00:00 UTC.',
                    }
                    code = str(error)
                    raise ImportErrorResponse(422, code, messages.get(code, "Registrul de buget este indisponibil."))
                job.openai_batches.append(batch)
                job.error_code = None
                job.status = "processing"
            elif isinstance(command, Start) and (job.status == "uploaded" or
                    (job.status == "failed" and job.mode == "local_review")):
                if command.approve_external or command.pages is not None or command.model is not None:
                    raise ImportErrorResponse(422, "LOCAL_ONLY", "Procesarea externă nu este disponibilă.")
                job.error_code = None
                job.status = "processing"
            elif job.status != "review" or isinstance(command, Start):
                raise ImportErrorResponse(409, "WRONG_STATE", "Acțiune indisponibilă în această stare.")
            elif isinstance(command, compact_review.AcceptGroup):
                self.accept_group(db, job, command)
            elif isinstance(command, Update):
                origins = command.draft.source_orders
                if origins is not None and (len(origins) != len(command.draft.orders)
                        or any(i < 0 or i >= len(job.extraction.orders) for indices in origins for i in indices)):
                    raise ImportErrorResponse(422, "SOURCE_ORDERS", "Verifică asocierea cu orderele originale.")
                job.draft = command.draft
                for order in job.draft.orders:
                    sync_trailer(order)
                job.operations = operations(job.draft)
                job.issues = issues_for(job.extraction, job.draft, job.page_count)
                dkv_points.refresh_issues(db, job)
            elif isinstance(command, Confirm):
                if job.mode == "private" and compact_review.unprocessed(job):
                    raise ImportErrorResponse(422, "UNPROCESSED_PAGES", "Mai sunt pagini de analizat înainte de confirmare.")
                job.issues = issues_for(job.extraction, job.draft, job.page_count)
                dkv_points.refresh_issues(db, job)
                if any(issue.level == "block" for issue in job.issues):
                    raise ImportErrorResponse(422, "BLOCKED", "Corectează erorile.", job.issues)
                if (sorted(command.checked_orders) != list(range(len(job.draft.orders)))
                        or (job.issues and not command.accept_warnings)):
                    raise ImportErrorResponse(422, "NOT_REVIEWED", "Verifică deciziile și avertismentele.", job.issues)
                for index, order in enumerate(job.draft.orders):
                    if order.decision == "include":
                        record_id = f"{job.id}-order-{index+1}"
                        db.execute("INSERT INTO confirmed_orders VALUES(?,?,?,?)",
                                   (record_id, job.id, index, order.model_dump_json()))
                        job.saved_ids.append(record_id)
                job.status = "confirmed"
                confirmation = command.model_dump_json()
                vehicle_catalog.learn(db, job)
                dkv_points.learn(db, job)
            else:
                raise TypeError("Comandă necunoscută")
            job.revision += 1
            db.execute("UPDATE imports SET job=?,confirmation=? WHERE id=?",
                       (job.model_dump_json(), confirmation, job.id))
            return job
