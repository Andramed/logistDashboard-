"""Importuri Toyota Demo pe disc, într-un singur spațiu local."""
from contextlib import closing, contextmanager
from pathlib import Path
import secrets
import sqlite3

from domain import Confirm, Job, Problem, Start, Update, issues_for
from pilot import SAMPLE_SHA, make_review, new_job, require_sample, sample_result
from toyota_rules import operations, sync_trailer


class ImportErrorResponse(Exception):
    def __init__(self, status, code, message, issues=()):
        super().__init__(message)
        self.status = status
        self.problem = Problem(code=code, message=message, issues=list(issues))


class Store:
    def __init__(self, path: Path):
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

    def upload(self, pdf):
        try:
            require_sample(pdf)
        except ValueError:
            raise ImportErrorResponse(422, "DEMO_ONLY", "În simulare se acceptă doar PDF-ul de test.")
        with self.connection(write=True) as db:
            row = db.execute("SELECT job FROM imports WHERE digest=?", (SAMPLE_SHA,)).fetchone()
            if row:
                return 200, Job.model_validate_json(row[0])
            job = new_job(job_id="demo-" + secrets.token_hex(12))
            db.execute("INSERT INTO imports(id,digest,pdf,job) VALUES(?,?,?,?)",
                       (job.id, SAMPLE_SHA, pdf, job.model_dump_json()))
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
        with self.connection(write=True) as db:
            job, _ = self.row(db, job_id)
            if job.status == "processing":
                make_review(job, sample_result())
                db.execute("UPDATE imports SET job=? WHERE id=?", (job.model_dump_json(), job.id))

    def resume(self):
        with self.connection() as db:
            ids = [row[0] for row in db.execute(
                "SELECT id FROM imports WHERE json_extract(job,'$.status')='processing'")]
        for job_id in ids:
            self.finish(job_id)

    def apply(self, job_id, command):
        with self.connection(write=True) as db:
            job, confirmation = self.row(db, job_id)
            if isinstance(command, Confirm) and confirmation and Confirm.model_validate_json(confirmation) == command:
                return job
            if command.revision != job.revision:
                raise ImportErrorResponse(409, "STALE_REVISION", "Reîncarcă versiunea curentă.")
            if isinstance(command, Start) and job.status == "uploaded":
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
