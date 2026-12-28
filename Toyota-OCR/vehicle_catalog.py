"""Catalog local Toyota. Propunerile nu se scriu în ciornă sau în extracție."""
import re
import sqlite3
from typing import Literal, NamedTuple
import unicodedata

from pydantic import ValidationError

from domain import Confirm, Job, Model, OrderDraft
from pilot import SAMPLE_SHA
from toyota_rules import COMPANIES, clean, line_code, parts, trailer_role

Kind = Literal["truck", "trailer"]


class VehicleMatch(Model):
    kind: Kind
    header_index: int | None
    observed: str | None
    status: Literal["known", "new", "conflict", "single", "ambiguous", "unmatched", "empty"]
    candidates: list[str]


class VehicleCatalog(Model):
    revision: int
    order_index: int
    enabled: bool
    line: str | None
    items: list[VehicleMatch]
    trucks: list[str]
    trailers: list[str]


class _Field(NamedTuple):
    kind: Kind
    header_index: int | None
    value: str | None


def _fields(order):
    yield _Field("truck", None, order.truck)
    coded = False
    for i, code in enumerate(order.header_codes):
        if trailer_role(code.label):
            coded = True
            yield _Field("trailer", i, code.reading)
    if not coded:
        yield _Field("trailer", None, order.trailer)


def _line(order):
    code = line_code(order.route)
    if code and code.startswith("DKV") and len(code) < 6:
        return None
    return code


def _key(field):
    if field.kind == "truck":
        company, number = parts(field.value)
        return company + number if company else None
    # Păstrăm prefixele și zerourile. O mască sau o notă nu devine identificator.
    value = clean(field.value)
    if re.fullmatch(r"[A-Z0-9]+(?:[ -]+[A-Z0-9]+)*", value) and re.search("[0-9]", value):
        return re.sub("[ -]", "", value)
    return None


def _operational(digest):
    # Același PDF de probă poate fi încărcat și prin fluxul privat.
    return digest.startswith("openai:") and digest != "openai:" + SAMPLE_SHA


def _entries(orders):
    """Nu alegem arbitrar o linie pentru un identificator cu atribuiri contradictorii."""
    entries = {}
    for order in orders:
        line = _line(order)
        if order.decision != "include" or not line:
            continue
        for field in _fields(order):
            key = _key(field)
            if key:
                lines = entries.setdefault((field.kind, key), {})
                lines.setdefault(line, field.value.strip())
    return entries


def _insert(db, orders):
    for (kind, key), lines in _entries(orders).items():
        if len(lines) == 1:
            line, value = next(iter(lines.items()))
            db.execute("""INSERT INTO vehicle_catalog(kind, identifier, line, value)
                          VALUES (?, ?, ?, ?) ON CONFLICT(kind, identifier) DO NOTHING""",
                       (kind, key, line, value))


def _history(db):
    # Citim numai înregistrările salvate la confirmare, fără PDF-uri sau ciorne în lucru.
    for job_id, digest, raw, receipt in db.execute(
            "SELECT id, digest, job, confirmation FROM imports "
            "WHERE confirmation IS NOT NULL AND digest LIKE 'openai:%'"):
        if not _operational(digest):
            continue
        try:
            job = Job.model_validate_json(raw)
            command = Confirm.model_validate_json(receipt)
            if (job.id != job_id or job.mode != "private" or job.status != "confirmed" or not job.draft
                    or job.revision != command.revision + 1
                    or any(issue.level == "block" for issue in job.issues)
                    or (job.issues and not command.accept_warnings)
                    or sorted(command.checked_orders) != list(range(len(job.draft.orders)))):
                continue
            for record, index, data in db.execute(
                    "SELECT id, order_index, data FROM confirmed_orders WHERE import_id=?", (job_id,)):
                if (record in job.saved_ids and isinstance(index, int) and 0 <= index < len(job.draft.orders)
                        and OrderDraft.model_validate_json(data) == job.draft.orders[index]):
                    yield job.draft.orders[index]
        except ValidationError:
            # Un format vechi nerecunoscut rămâne intact și nu furnizează valori.
            continue


def migrate(db: sqlite3.Connection):
    """Crearea și popularea inițială au loc în aceeași tranzacție BEGIN IMMEDIATE."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vehicle_catalog'").fetchone():
        return
    db.execute("""CREATE TABLE vehicle_catalog (
        kind TEXT NOT NULL CHECK(kind IN ('truck','trailer')),
        identifier TEXT NOT NULL, line TEXT NOT NULL, value TEXT NOT NULL,
        PRIMARY KEY(kind, identifier)
    )""")
    db.execute("CREATE INDEX vehicle_catalog_line ON vehicle_catalog(line, kind)")
    _insert(db, _history(db))


def learn(db, job):
    if job.mode == "private" and job.status == "confirmed":
        digest, = db.execute("SELECT digest FROM imports WHERE id=?", (job.id,)).fetchone()
        if _operational(digest):
            _insert(db, job.draft.orders)


def _source(job, index):
    origins = job.draft.source_orders
    if origins is not None and index >= len(origins):
        return None
    ids = origins[index] if origins is not None else [index]
    if len(ids) == 1 and job.extraction and 0 <= ids[0] < len(job.extraction.orders):
        return job.extraction.orders[ids[0]]
    return None


def _observed(order, source, field):
    if field.value or not source:
        return field.value
    i = field.header_index
    if i is not None:
        if i >= len(source.header_codes) or source.header_codes[i].label != order.header_codes[i].label:
            return None
        reading = source.header_codes[i].reading
    else:
        reading = getattr(source, field.kind)
        if field.kind == "truck":
            headers = [c for c in source.header_codes if clean(c.label).rstrip(":") in COMPANIES
                       and c.reading.raw and c.reading.quality in ("uncertain", "illegible")]
            if len(headers) == 1:
                header = headers[0]
                label = clean(header.label).rstrip(":")
                raw = header.reading.raw
                if not reading.raw or (reading.quality == "uncertain" and clean(raw) == clean(reading.raw)):
                    return raw if clean(raw).startswith(label) else label + " " + raw
    return reading.raw if reading.quality in ("uncertain", "illegible") else None


def _matches(kind, observed, keys):
    mask = unicodedata.normalize("NFKC", clean(observed))
    mask = re.sub(r"[\s-]", "", mask).replace("*", "?").replace("_", "?")
    if not re.fullmatch("[A-Z0-9?]+", mask) or not mask.strip("?"):
        return []
    # Compania singură nu identifică un camion. Un fragment al bordului
    # se compară numai cu numărul, respectând compania când este cunoscută.
    if kind == "truck" and not re.search("[0-9]", mask):
        return []
    company = mask[:3] if kind == "truck" and mask[:3] in COMPANIES else None
    number_only = kind == "truck" and re.fullmatch("[0-9?]+", mask)
    if company:
        mask = mask[3:]
    result = []
    for key, value in keys:
        if company and key[:3] != company:
            continue
        text = key
        if company or (number_only and not (mask.startswith("???") and len(mask) == len(key))):
            text = key[3:]
        if "?" in mask:
            match = len(text) == len(mask) and all(
                a == "?" or a == b for a, b in zip(mask, text))
        else:
            match = mask in text
        if match:
            result.append(value)
    return result


def suggestions(db, job, index):
    digest, = db.execute("SELECT digest FROM imports WHERE id=?", (job.id,)).fetchone()
    order = job.draft.orders[index]
    line = _line(order)
    view = VehicleCatalog(revision=job.revision, order_index=index, line=line,
                          enabled=job.mode == "private" and _operational(digest),
                          items=[], trucks=[], trailers=[])
    if not view.enabled or not line:
        return view
    source = _source(job, index)
    entries = _entries(job.draft.orders)
    known = {"truck": [], "trailer": []}
    for kind, key, value in db.execute(
            "SELECT kind, identifier, value FROM vehicle_catalog WHERE line=? ORDER BY identifier", (line,)):
        known[kind].append((key, value))
    view.trucks = [value for _, value in known["truck"]]
    view.trailers = [value for _, value in known["trailer"]]
    for field in _fields(order):
        key = _key(field)
        observed = _observed(order, source, field)
        candidates = []
        if key:
            owner = db.execute("SELECT line FROM vehicle_catalog WHERE kind=? AND identifier=?",
                               (field.kind, key)).fetchone()
            if owner:
                status = "known" if owner[0] == line else "conflict"
            elif any(other != line for other in entries.get((field.kind, key), {})):
                status = "conflict"
            else:
                status = "new"
        elif observed:
            candidates = _matches(field.kind, observed, known[field.kind])
            status = "ambiguous" if len(candidates) > 1 else "single" if candidates else "unmatched"
        else:
            status = "empty"
        view.items.append(VehicleMatch(kind=field.kind, header_index=field.header_index,
                                       observed=observed, status=status, candidates=candidates))
    return view
