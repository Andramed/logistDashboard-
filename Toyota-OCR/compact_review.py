"""Verificare locală înaintea deciziei. Nu modifică citirile sau catalogul."""
from collections import Counter, defaultdict

from domain import Issue, Model, issues_for, readings
import dkv_points
import vehicle_catalog


class CompactOrder(Model):
    order_index: int
    eligible: bool
    issues: list[Issue]
    handwritten: int
    new_vehicle: bool
    points: dkv_points.DkvComparison | None


class CompactReview(Model):
    revision: int
    items: list[CompactOrder]


class ReviewedOrder(Model):
    order_index: int
    reference_version: int | None


class AcceptGroup(Model):
    revision: int
    reviewed: list[ReviewedOrder]


def unprocessed(job):
    # Asocierea manuală a unei pagini cu un order nu dovedește că a fost procesată.
    done = {p for batch in job.openai_batches if batch.error_code is None for p in batch.pages}
    return set(range(1, job.page_count + 1)) - done


def review(db, job):
    # issues_for verifică în detaliu doar orderele incluse. Simulăm includerea
    # celor încă nedecise, inclusiv conflictele între ele, fără a scrie ciorna.
    draft = job.draft.model_copy(deep=True)
    for order in draft.orders:
        if order.decision == "pending":
            order.decision = "include"
    preview = job.model_copy(update={"draft": draft, "issues": issues_for(job.extraction, draft, job.page_count)})
    points = {v.order_index: v for v in dkv_points.review(db, preview).items}
    dkv_points.refresh_issues(db, preview)
    warnings = defaultdict(list)
    for issue in preview.issues:
        if issue.path.startswith("/orders/"):
            warnings[int(issue.path.split("/")[2])].append(issue)

    references = Counter((o.order_ref or "").strip().upper() for o in draft.orders if o.decision == "include")
    origins = draft.source_orders
    copies = Counter(k for ids in (origins or []) for k in ids)
    operations = {op.order_index: op for op in job.operations}
    remaining = unprocessed(job)
    result = CompactReview(revision=job.revision, items=[])
    for i, order in enumerate(draft.orders):
        op = operations.get(i)
        stage = op.stages[0] if op and len(op.stages) == 1 else None
        comparison = points.get(i)
        problems = warnings[i]

        def flag(code, message):
            if not any(p.code == code for p in problems):
                problems.append(Issue(code=code, level="review", path=f"/orders/{i}", message=message))

        ids = origins[i] if origins is not None else [i]
        handwritten = 0
        if len(ids) != 1 or not 0 <= ids[0] < len(job.extraction.orders) or copies[ids[0]] > 1:
            flag("SOURCE", "Verifică individual asocierea cu originalul.")
        else:
            original = job.extraction.orders[ids[0]]
            if order.pages != original.pages:
                flag("SOURCE", "Verifică paginile reasociate.")
            for path, reading in readings(original):
                if comparison and comparison.task == "dostavka" and path.startswith("/stops/"):
                    stop = original.stops[int(path.split("/")[2])]
                    if stop.kind == "loading":
                        continue
                if reading.quality in ("illegible", "uncertain"):
                    flag("UNCLEAR", "Citiri neclare în original.")
                elif reading.source in ("handwritten", "mixed") and reading.quality == "clear":
                    handwritten += 1
        if remaining.intersection(order.pages):
            flag("UNPROCESSED", "Orderul conține pagini neanalizate.")
        ref = (order.order_ref or "").strip().upper()
        if ref and references[ref] > 1:
            flag("DUPLICATE", "Referința apare de mai multe ori în PDF.")
        if not stage or stage.needs_stage_check or stage.task in ("unknown", "other"):
            flag("STAGE", "Verifică individual etapa activă.")
        elif not stage.time or stage.time_role == "unknown":
            if not any(p.code in ("DKV_LOADING_TIME", "DKV_DELIVERY_TIME") for p in problems):
                flag("MOMENT", "Verifică ora etapei active.")
        if dkv_points.family(order.route) and not comparison:
            flag("DKV_POINTS", "Comparația punctelor nu este disponibilă.")

        catalog = vehicle_catalog.suggestions(db, preview, i)
        statuses = {v.status for v in catalog.items}
        if not catalog.enabled or not catalog.line:
            flag("LINE", "Verifică linia și catalogul în detalii.")
        if "conflict" in statuses:
            flag("VEHICLE_CONFLICT", "Identificator asociat altei linii.")
        if statuses.intersection(("single", "ambiguous", "unmatched")):
            flag("VEHICLE", "Verifică identificatorii în catalog.")
        if op and any(t.role == "current" for t in op.trailers) and not op.current_trailer:
            flag("CURRENT_TRAILER", "Verifică remorca actuală.")

        # Data nu este obligatorie la livrare. O oră clară fără dată rămâne
        # vizibilă ca atare și necesită acordul pentru avertismente din rezumat.
        time_without_date = (comparison and comparison.task == "dostavka" and stage and stage.time
                             and not stage.date and stage.time_role != "unknown")
        if time_without_date:
            for issue in problems:
                if issue.code == "ACTION_REVIEW":
                    issue.message = "Oră fără dată în antet"
        eligible = order.decision == "include" and all(
            issue.code == "ACTION_REVIEW" and time_without_date for issue in problems)
        result.items.append(CompactOrder(order_index=i, eligible=eligible, issues=problems,
                                         handwritten=handwritten, new_vehicle="new" in statuses, points=comparison))
    return result
