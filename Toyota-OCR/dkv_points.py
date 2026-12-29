"""Puncte fixe DKV. Comparăm traseul verificat fără să modificăm documentul."""
import json
import re
from typing import Literal
import unicodedata

from pydantic import ValidationError

from domain import Confirm, Issue, Job, Model, OrderDraft
from pilot import SAMPLE_SHA
from toyota_rules import dkv_line, line_code

Family = Literal["DKV1", "DKV5"]
ROLES = {"DKV1": ("pickup", "pickup", "delivery"), "DKV5": ("pickup", "delivery")}
TRANSIT = {"start", "driver_change", "parking", "trailer_drop", "trailer_pickup", "trailer_swap"}
MASK = re.compile(r"[?？*…]|\.\.\.")


class DkvPoint(Model):
    stop_index: int
    role: Literal["pickup", "delivery", "unknown"]
    site: str | None
    uncertain: bool


class DkvComparison(Model):
    order_index: int
    family: Family
    points: list[DkvPoint]
    reference: list[str]
    reference_version: int
    observations: int
    eligible: bool
    status: Literal["unconfigured", "match", "different", "reversed", "missing",
                    "extra", "sequence", "uncertain", "conflict"]
    message: str


class DkvReview(Model):
    revision: int
    items: list[DkvComparison]


class SetDkvReference(Model):
    revision: int
    order_index: int
    reference_version: int


def family(route):
    return line_code(route)[:4] if dkv_line(route) else None


def _name(site):
    # Identitatea nu se deduce din similitudine, codul liniei, oră sau poziția GPS.
    return " ".join(unicodedata.normalize("NFC", site or "").casefold().split())


def _signature(points):
    return json.dumps([(p.role, _name(p.site)) for p in points], ensure_ascii=False)


def _points(job, index):
    origins = job.draft.source_orders
    ids = origins[index] if origins is not None else [index]
    # La reunirea orderelor, ciorna păstrează opririle în ordinea surselor.
    # După ștergerea unei opriri nu mai putem lega o citire neclară doar de poziția sa.
    unclear = {_name(text) for k in ids if 0 <= k < len(job.extraction.orders)
               for s in job.extraction.orders[k].stops
               if s.site.quality != "clear" or MASK.search(s.site.raw or "")
               for text in (s.site.raw, s.site.value) if text}
    points = []
    for j, stop in enumerate(job.draft.orders[index].stops):
        if stop.kind in TRANSIT:
            continue
        role = {"loading": "pickup", "delivery": "delivery", "unloading": "delivery"}.get(stop.kind, "unknown")
        site = (stop.site or "").strip() or None
        unresolved = not site or _name(site) in unclear or bool(MASK.search(site))
        points.append(DkvPoint(stop_index=j, role=role, site=site,
                               uncertain=role == "unknown" or unresolved))
    return points


def _compare(fam, points, reference):
    expected = ROLES[fam]
    roles = tuple(p.role for p in points)
    if any(p.uncertain for p in points):
        return "uncertain", "Loc sau tip de oprire neclar. Verifică originalul."
    if len(roles) < len(expected):
        return "missing", "Lipsesc puncte din traseu. Verifică originalul."
    if len(roles) > len(expected):
        return "extra", "Există puncte în plus. Verifică traseul."
    if roles != expected:
        return "sequence", "Verifică tipul și ordinea colectărilor și a livrării."
    if not reference:
        return "unconfigured", "Prima confirmare a traseului complet va stabili referința locală."
    actual = [_name(p.site) for p in points]
    fixed = [_name(s) for s in reference]
    if actual == fixed:
        return "match", "Punctele și ordinea corespund referinței."
    if fam == "DKV1" and actual[:2] == fixed[1::-1] and fixed[0] != fixed[1]:
        message = "Colectările apar în ordine inversă."
        if actual[2] != fixed[2]:
            message += " Și punctul de livrare diferă."
        return "reversed", message
    labels = ["colectarea 1", "colectarea 2", "livrarea"] if fam == "DKV1" else ["colectarea", "livrarea"]
    changed = [name for name, a, b in zip(labels, actual, fixed) if a != b]
    return "different", "Diferență față de referință la " + " și ".join(changed) + "."


def _operational(db, job):
    if job.mode != "private" or not job.draft or not job.extraction or job.status not in ("review", "confirmed"):
        return False
    origins = job.draft.source_orders
    if origins is not None and (len(origins) != len(job.draft.orders) or
                                any(not 0 <= k < len(job.extraction.orders) for group in origins for k in group)):
        return False
    digest, = db.execute("SELECT digest FROM imports WHERE id=?", (job.id,)).fetchone()
    return digest.startswith("openai:") and digest != "openai:" + SAMPLE_SHA


def _known_sequences(db, fam):
    return {row[0] for row in db.execute(
        "SELECT DISTINCT sequence FROM dkv_point_observations WHERE family=? AND eligible=1 LIMIT 2", (fam,))}


def review(db, job):
    view = DkvReview(revision=job.revision, items=[])
    if not _operational(db, job):
        return view
    pending = {}
    for i, order in enumerate(job.draft.orders):
        fam = family(order.route)
        if not fam or (job.status == "confirmed" and order.decision != "include"):
            continue
        row = db.execute("SELECT sites, version FROM dkv_point_references WHERE family=?", (fam,)).fetchone()
        reference, version = (json.loads(row[0]), row[1]) if row else ([], 0)
        points = _points(job, i)
        status, message = _compare(fam, points, reference)
        eligible = status in ("match", "different", "reversed", "unconfigured")
        observed = 0
        if points and not any(p.uncertain for p in points):
            observed, = db.execute("SELECT count(*) FROM dkv_point_observations WHERE family=? AND sequence=?",
                                   (fam, _signature(points))).fetchone()
        if not reference and eligible:
            if fam not in pending:
                pending[fam] = _known_sequences(db, fam)
            if order.decision == "include":
                pending[fam].add(_signature(points))
        view.items.append(DkvComparison(order_index=i, family=fam, points=points, reference=reference,
                                        reference_version=version, observations=observed, eligible=eligible,
                                        status=status, message=message))
    for item in view.items:
        if item.status == "unconfigured" and len(pending[item.family] | {_signature(item.points)}) > 1:
            item.status = "conflict"
            item.message = "Există mai multe variante. Alege referința după confirmarea importului."
    return view


def warnings(db, job):
    """Folosim acordul existent pentru avertismentele orderelor incluse."""
    for item in review(db, job).items:
        if job.draft.orders[item.order_index].decision != "include" or item.status in ("match", "unconfigured"):
            continue
        yield Issue(code="DKV_POINTS", path=f"/orders/{item.order_index}/dkv-points", level="review",
                    message=f"{item.family} · {item.message}")


def _record(db, job, candidates):
    if not _operational(db, job) or job.status != "confirmed":
        return
    for record, index, data in db.execute(
            "SELECT id, order_index, data FROM confirmed_orders WHERE import_id=?", (job.id,)):
        if record not in job.saved_ids or not isinstance(index, int) or not 0 <= index < len(job.draft.orders):
            continue
        order = job.draft.orders[index]
        fam = family(order.route)
        if not fam or order.decision != "include" or OrderDraft.model_validate_json(data) != order:
            continue
        points = _points(job, index)
        if not points or any(p.uncertain for p in points):
            continue
        eligible = tuple(p.role for p in points) == ROLES[fam]
        db.execute("""INSERT INTO dkv_point_observations(order_id, family, sequence, eligible)
                      VALUES(?,?,?,?) ON CONFLICT(order_id) DO NOTHING""",
                   (record, fam, _signature(points), eligible))
        if eligible:
            candidates.setdefault(fam, [p.site for p in points])


def _initialize(db, candidates):
    # O primă serie cu variante diferite cere alegerea explicită a referinței.
    for fam, sites in candidates.items():
        if not db.execute("SELECT 1 FROM dkv_point_references WHERE family=?", (fam,)).fetchone():
            if len(_known_sequences(db, fam)) == 1:
                db.execute("INSERT INTO dkv_point_references(family, sites, version) VALUES(?,?,1)",
                           (fam, json.dumps(sites, ensure_ascii=False)))


def learn(db, job):
    candidates = {}
    _record(db, job, candidates)
    _initialize(db, candidates)


def migrate(db):
    """Migrare aditivă, în tranzacția locală. Nu se deschid PDF-urile."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dkv_point_references'").fetchone():
        return
    db.execute("""CREATE TABLE dkv_point_references(
        family TEXT PRIMARY KEY CHECK (family IN ('DKV1','DKV5')),
        sites TEXT NOT NULL, version INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE dkv_point_observations(
        order_id TEXT PRIMARY KEY REFERENCES confirmed_orders(id),
        family TEXT NOT NULL CHECK (family IN ('DKV1','DKV5')),
        sequence TEXT NOT NULL, eligible INTEGER NOT NULL CHECK(eligible IN (0,1)))""")
    db.execute("CREATE INDEX dkv_sequence ON dkv_point_observations(family, sequence)")
    candidates = {}
    for ident, raw, receipt in db.execute(
            "SELECT id, job, confirmation FROM imports WHERE confirmation IS NOT NULL AND digest LIKE 'openai:%'"):
        try:
            job = Job.model_validate_json(raw)
            cmd = Confirm.model_validate_json(receipt)
            if (job.id == ident and job.draft and job.revision == cmd.revision + 1
                    and sorted(cmd.checked_orders) == list(range(len(job.draft.orders)))
                    and not any(i.level == "block" for i in job.issues)
                    and (not job.issues or cmd.accept_warnings)):
                _record(db, job, candidates)
        except ValidationError:
            continue
    _initialize(db, candidates)


def replace(db, job, item):
    """Denumirile provin exclusiv din orderul deja confirmat, niciodată din corpul cererii."""
    exists = db.execute("""SELECT 1 FROM dkv_point_observations o JOIN confirmed_orders c ON c.id=o.order_id
                           WHERE c.import_id=? AND c.order_index=? AND o.family=? AND o.sequence=? AND o.eligible=1""",
                        (job.id, item.order_index, item.family, _signature(item.points))).fetchone()
    if not exists or not item.eligible or job.status != "confirmed":
        return False
    if item.status != "match":
        db.execute("""INSERT INTO dkv_point_references(family, sites, version) VALUES(?,?,1)
                      ON CONFLICT(family) DO UPDATE SET sites=excluded.sites, version=version+1""",
                   (item.family, json.dumps([p.site for p in item.points], ensure_ascii=False)))
    return True
