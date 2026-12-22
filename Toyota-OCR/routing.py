"""Planificare locală din OCR preliminar. Nu face apeluri AI și nu modifică orderele."""
from dataclasses import dataclass, replace
from typing import Literal
from domain import Extraction, Model, readings
from toyota_rules import CORNERS, trailer_role

Group = Literal['standard','advanced']
Tier = Literal['local','mini','full','review']

@dataclass(frozen=True)
class ModelConfig:
    name: str
    group: Group
    detail: str
    max_output: int

MODELS={
    'mini':ModelConfig('gpt-5.4-mini-2026-03-17','standard','high',4000),
    'full':ModelConfig('gpt-5.4-2026-03-05','advanced','high',8000)
}

# Modele generale documentate în SDK-ul OpenAI. Lista contului este filtrată
# separat, la cerere. Plafonul local comun nu reprezintă tarife sau cote API.
PRIVATE_MODELS = {
    name: replace(MODELS['full'], name=name) for name in (
        MODELS['full'].name, 'gpt-5.4',
        'gpt-6.3-astra', 'gpt-6.2-astra', 'gpt-6-astra',
        'gpt-6.2-sol', 'gpt-6.1-sol', 'gpt-6-sol',
        'gpt-6.1-terra', 'gpt-6-luna',
    )
}

class Decision(Model):
    pages: list[int]
    order_indices: list[int]
    tier: Tier
    model: str | None
    group: Group | None
    max_output_tokens: int
    reasons: list[str]

class Plan(Model):
    basis: Literal['original_ocr','selected_pages']
    external_call: bool
    items: list[Decision]

def decision(tier,pages,orders,reasons, *, model=None):
    m=model or MODELS.get(tier)
    return Decision(tier=tier,pages=sorted(pages),order_indices=sorted(orders),
                    model=m.name if m else None,group=m.group if m else None,
                    max_output_tokens=m.max_output if m else 0,reasons=sorted(set(reasons)))

def assess(o):
    # Nu promova un order pentru lipsa anului, Check fără oră sau o oprire anulată.
    corners=[a for a in o.actions if a.origin in CORNERS]
    fields=[o.truck,o.trailer,o.route,o.order_ref]+[h.reading for h in o.header_codes]
    for a in corners:
        fields.extend((a.note,a.time,a.time_to))
    if any(v.quality=='illegible' for v in fields):
        return 'review','ILLEGIBLE'
    roles={}
    for c in o.header_codes:
        role=trailer_role(c.label)
        if role and c.reading.value:
            roles.setdefault(role,set()).add(c.reading.value.strip())
    if any(len(v)>1 for v in roles.values()):
        return 'full','SAME_ROLE_CONFLICT'
    if any(a.origin=='unknown' for a in o.actions):
        return 'full','POSITION_UNCLEAR'
    if any(v.quality=='uncertain' for v in fields):
        return 'full','FIELD_UNCERTAIN'
    if any('?' in (v.raw or '') for v in fields):
        return 'full','PARTIAL_NOTE'
    if len(corners)>1:
        # Un start urmat de orele clienților este o listă obișnuită.
        simple=(corners[0].kind=='start' and all(a.kind=='other' for a in corners[1:])
                and all(a.time.quality=='clear' for a in corners))
        if not simple:
            return 'full','MULTIPLE_INSTRUCTIONS'
    if len(o.pages)>1:
        return 'full','MULTI_PAGE'
    if o.template=='UNKNOWN' or not (o.route.value or o.order_ref.value):
        return 'mini','TEMPLATE_OR_LINE'
    if not o.truck.value:
        return 'mini','CHECK_TRUCK'
    if any(v.source in ('mixed','handwritten') and v.quality!='missing' for v in fields):
        return 'mini','HANDWRITING'
    if not corners and any(r.quality in ('uncertain','illegible') or r.source in ('mixed','handwritten')
                           for s in o.stops for _,r in readings(s)):
        return 'mini','CHECK_STOPS'
    return 'local','CLEAR_PRINT'

def plan(x: Extraction):
    # Grupăm orderele legate prin pagini comune o singură dată.
    sets=[]
    for i,o in enumerate(x.orders):
        pages,orders=set(o.pages),{i}
        kept=[]
        for group,indices in sets:
            if group & pages:
                pages.update(group)
                orders.update(indices)
            else:
                kept.append((group,indices))
        sets=kept+[(pages,orders)]
    orphan=set(x.unassigned_pages)|{v.page for v in x.unassigned_notes if v.page is not None}
    occupied=set()
    out=[]
    for pages,indices in sets:
        occupied.update(pages)
        choices=[assess(x.orders[i]) for i in sorted(indices)]
        if len(indices)>1:
            choices.append(('full','SHARED_PAGE'))
        if pages & orphan or not pages:
            choices.append(('review','UNASSIGNED'))
        tier=max((t for t,_ in choices),key=('local','mini','full','review').index)
        out.append(decision(tier,pages,indices,[reason for _,reason in choices]))
    for p in sorted(orphan-occupied):
        out.append(decision('review',[p],[],['UNASSIGNED']))
    if any(v.page is None for v in x.unassigned_notes):
        out.append(decision('review',[],[],['UNASSIGNED_NOTE']))
    return Plan(basis='original_ocr',external_call=False,items=sorted(out,key=lambda a:a.pages))
