"""Reguli ale dispecerului Toyota. Fără acces la rețea sau inferență GPS."""
from __future__ import annotations

import re
from typing import Literal, TYPE_CHECKING
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from domain import OrderDraft, Draft

ActionKind = Literal['parking','dostavka','zagruzka','check','loading','delivery','start','trailer_swap','unload_reload','other','unknown']
TimeRole = Literal['appointment','eta','actual','check','start','deadline','unknown']
Origin = Literal['corner','body','unknown']
Role = Literal['current','next','tour']

class View(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')

class TrailerNumber(View):
    label: str
    number: str | None
    role: Role

class Stage(View):
    action_index: int
    task: ActionKind
    date: str | None
    time: str | None
    time_to: str | None
    time_role: TimeRole
    load_state: Literal['loaded','empty','unknown']
    destination: str | None
    destination_type: Literal['loading_point'] | None
    needs_stage_check: bool

class Operation(View):
    order_index: int
    company: str | None
    fleet_number: str | None
    line_number: str | None
    trailers: list[TrailerNumber]
    current_trailer: str | None
    next_trailer: str | None
    tour_trailer: str | None
    priority_source: Literal['corner','review']
    suppressed_action_indices: list[int]
    stop_times_suppressed: bool
    stages: list[Stage]

def clean(text):
    return (text or '').strip().upper()

COMPANIES=('LTM','ZTM','TCL','RTS')
LINES=('DKV','DDV','CAP','DAS','DDP')

def parts(text):
    match=re.fullmatch(r'('+'|'.join(COMPANIES)+r')[\s-]*([0-9]+)',clean(text))
    return (match[1],match[2]) if match else (None,None)

def line_code(text):
    m=re.fullmatch(r'('+'|'.join(LINES)+r')[\s-]*([0-9]+(?:\s+[0-9]+)*)',clean(text))
    return m[1]+''.join(m[2].split()) if m else None

def trailer_role(label):
    # Se interpretează numai eticheta câmpului, separat de valoarea OCR.
    key=re.sub(r'\s+','',clean(label).rstrip(':'))
    return {'CEV':'tour','GEF':'tour','GEF1':'current','GEF(1)':'current',
            'GEF2':'next','GEF(2)':'next'}.get(key)

def trailers(o: OrderDraft):
    return [TrailerNumber(label=c.label,number=(c.reading or '').strip() or None,role=role)
            for c in o.header_codes if (role:=trailer_role(c.label))]

def numbers(entries,role):
    return {v.number for v in entries if v.role==role and v.number}

def unique(entries,role):
    values=numbers(entries,role)
    return next(iter(values)) if len(values)==1 else None

def sync_trailer(o: OrderDraft):
    entries=trailers(o)
    if entries:
        # GEF 2 nu poate completa o remorcă actuală lipsă.
        indexed=any(v.role in ('current','next') for v in entries)
        o.trailer=unique(entries,'current' if indexed else 'tour')

def identifiers(o: OrderDraft):
    trucks,lines=set(),set()
    for c in o.header_codes:
        label=clean(c.label).rstrip(':')
        text=clean(c.reading)
        if not text:
            continue
        if label in COMPANIES:
            company,number=parts(text if text.startswith(label) else label+text)
            if number is not None:
                trucks.add(company+number)
        if label in LINES:
            line=line_code(text if text.startswith(label) else label+text)
            if line:
                lines.add(line)
    return trucks,lines

def seed_ids(o: OrderDraft):
    trucks,lines=identifiers(o)
    if not o.truck and len(trucks)==1:
        o.truck=next(iter(trucks))
    if not o.route and len(lines)==1:
        o.route=next(iter(lines))
    sync_trailer(o)

MARKER=re.compile(r'(?<!\w)(dostavka|доставка|zagruzka|загрузка|check)(?!\w)',re.I)
KEYS={'доставка':'dostavka','загрузка':'zagruzka','dostavka':'dostavka',
      'zagruzka':'zagruzka','check':'check'}

def written_deadline(note,time):
    if not time:
        return False
    # Nu schimbă „до парковки” și nu confunda un termen cu începutul intervalului.
    return bool(re.search(r'(?<!\w)(?:до|do|până\s+la)\s*'+re.escape(time)+r'(?!\d)',note or '',re.I))

def markers(text):
    return list(dict.fromkeys(KEYS[m[1].casefold()] for m in MARKER.finditer(text or '')))

def corner_indices(o: OrderDraft):
    # Inclusiv o instrucțiune ilizibilă localizată în colț are prioritate.
    # Un colț alb nu produce nicio acțiune în etapa de recunoaștere.
    return [i for i,a in enumerate(o.actions) if a.origin=='corner']

def stage(index,a):
    task=a.kind
    return Stage(action_index=index,task=task,date=a.date,time=a.time,time_to=a.time_to,
        time_role=a.time_role,load_state={'dostavka':'loaded','zagruzka':'empty'}.get(task,'unknown'),
        destination='TMMF' if task=='dostavka' else None,
        destination_type='loading_point' if task=='dostavka' else None,
        needs_stage_check=task=='check')

def operations(draft: Draft):
    out=[]
    for i,o in enumerate(draft.orders):
        company,number=parts(o.truck)
        entries=trailers(o)
        active=corner_indices(o)
        out.append(Operation(order_index=i,company=company,fleet_number=number,
            line_number=line_code(o.route) or (o.route or '').strip() or None,
            trailers=entries,current_trailer=unique(entries,'current'),
            next_trailer=unique(entries,'next'),tour_trailer=unique(entries,'tour'),
            priority_source='corner' if active else 'review',
            suppressed_action_indices=[k for k in range(len(o.actions)) if active and k not in active],
            stop_times_suppressed=bool(active),stages=[stage(k,o.actions[k]) for k in active]))
    return out
