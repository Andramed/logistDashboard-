"""Importuri Toyota pe disc, într-un singur spațiu local."""
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib
import secrets
import sqlite3
from threading import Lock

from domain import Confirm, Job, Problem, Start, Update, issues_for
from local_recognition import extract
from pdf_worker import OcrError, process_pdf
from pilot import SAMPLE_SHA, make_review, new_job, require_sample, sample_result
from toyota_rules import operations, sync_trailer


class ImportErrorResponse(Exception):
    def __init__(self, status, code, message, issues=()):
        super().__init__(message)
        self.status = status
        self.problem = Problem(code=code, message=message, issues=list(issues))


class Store:
    def __init__(self, path: Path):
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

    @contextmanager
    def connection(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                if write:
                    # Serializăm citirea reviziei și scrierea în toate procesele.
                    db.execute("BEGIN IMMEDIATE")
                yield db

    @staticmethod
    def row(db, job_id):
        row = db.execute("SELECT job, confirmation FROM imports WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise ImportErrorResponse(404, "NOT_FOUND", "Import inexistent.")
        return Job.model_validate_json(row[0]), row[1]

    def upload(self, pdf, mode="demo"):
        if mode == "demo":
            try:
                require_sample(pdf)
            except ValueError:
                raise ImportErrorResponse(422, "DEMO_ONLY", "În simulare se acceptă doar PDF-ul de test.")
            digest, count = SAMPLE_SHA, None
        elif mode == "local_review":
            digest = "local:" + hashlib.sha256(pdf).hexdigest()
            with self.connection() as db:
                row = db.execute("SELECT job FROM imports WHERE digest=?", (digest,)).fetchone()
                if row:
                    return 200, Job.model_validate_json(row[0])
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
                return 200, Job.model_validate_json(row[0])
            prefix = "demo-" if mode == "demo" else "local-"
            job = new_job(mode, prefix + secrets.token_hex(12), count)
            db.execute("INSERT INTO imports(id,digest,pdf,job) VALUES(?,?,?,?)",
                       (job.id, digest, pdf, job.model_dump_json()))
            return 201, job

    def get(self, job_id):
        with self.connection() as db:
            return self.row(db, job_id)[0]

    def source(self, job_id):
        with self.connection() as db:
            row = db.execute("SELECT pdf FROM imports WHERE id=?", (job_id,)).fetchone()
            if row is None:
                raise ImportErrorResponse(404, "NOT_FOUND", "Import inexistent.")
            return row[0]

    def finish(self, job_id):
        # Nu ținem tranzacția de scriere deschisă în timpul recunoașterii.
        job = self.get(job_id)
        if job.status != "processing":
            return
        revision = job.revision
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
            ids = [row[0] for row in db.execute(
                "SELECT id FROM imports WHERE json_extract(job,'$.status')='processing'")]
        for job_id in ids:
            if local is None or (self.get(job_id).mode == "local_review") == local:
                self.finish(job_id)

    def apply(self, job_id, command):
        with self.connection(write=True) as db:
            job, confirmation = self.row(db, job_id)
            if isinstance(command, Confirm) and confirmation and Confirm.model_validate_json(confirmation) == command:
                return job
            if command.revision != job.revision:
                raise ImportErrorResponse(409, "STALE_REVISION", "Reîncarcă versiunea curentă.")
            if isinstance(command, Start) and (job.status == "uploaded" or
                    (job.status == "failed" and job.mode == "local_review")):
                if command.approve_external:
                    raise ImportErrorResponse(422, "LOCAL_ONLY", "Procesarea externă nu este disponibilă.")
                job.error_code = None
                job.status = "processing"
            elif job.status != "review" or isinstance(command, Start):
                raise ImportErrorResponse(409, "WRONG_STATE", "Acțiune indisponibilă în această stare.")
            elif isinstance(command, Update):
                origins = command.draft.source_orders
                if origins is not None and (len(origins) != len(command.draft.orders)
                        or any(i < 0 or i >= len(job.extraction.orders) for indices in origins for i in indices)):
                    raise ImportErrorResponse(422, "SOURCE_ORDERS", "Verifică asocierea cu fișele originale.")
                job.draft = command.draft
                for order in job.draft.orders:
                    sync_trailer(order)
                job.operations = operations(job.draft)
                job.issues = issues_for(job.extraction, job.draft, job.page_count)
            elif isinstance(command, Confirm):
                job.issues = issues_for(job.extraction, job.draft, job.page_count)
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
            else:
                raise TypeError("Comandă necunoscută")
            job.revision += 1
            db.execute("UPDATE imports SET job=?,confirmation=? WHERE id=?",
                       (job.model_dump_json(), confirmation, job.id))
            return job
