"""Reguli ale dispecerului Toyota. Fără acces la rețea sau inferență GPS."""
from __future__ import annotations

import re
import unicodedata
from typing import Literal, TYPE_CHECKING
from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from domain import OrderDraft, Draft

ActionKind = Literal['parking','dostavka','zagruzka','check','loading','delivery','start','trailer_swap','unload_reload','other','unknown']
TimeRole = Literal['appointment','arrival','eta','actual','check','start','deadline','unknown']
ArrivalRole = Literal['arrival','eta','deadline']
Origin = Literal['corner','upper_left','body','unknown']
CORNERS = ('corner', 'upper_left')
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
    destination_type: Literal['loading_point','delivery_point'] | None
    source_stop_index: int | None = None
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
    dkv_dispatch: bool = False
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

def dkv_line(route):
    # „DKV5” sau „DKV1” fără sufix sunt citiri parțiale.
    return bool(re.fullmatch(r'DKV[15][0-9]{2,}', line_code(route) or ''))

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

MARKER=re.compile(r'(?<!\w)(dostavka|dostavca|доставка|zagruzka|zagruzca|загрузка|check)(?!\w)',re.I)
KEYS={'доставка':'dostavka','загрузка':'zagruzka','dostavka':'dostavka',
      'zagruzka':'zagruzka','dostavca':'dostavka','zagruzca':'zagruzka','check':'check'}

def clock_time(time):
    return bool(re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', time or ''))

def marked_time(note, time, marker):
    if not clock_time(time):
        return False
    # „до 4³⁰” și „до 04:30” sunt același termen. Nu atașăm „до парковки”
    # sau un termen diferit începutului unui interval.
    normalized = unicodedata.normalize('NFKC', note or '')
    hour, minute = time.split(':')
    hour = '0?' + hour[-1] if hour[0] == '0' else hour
    return bool(re.search(r'(?<!\w)(?:' + marker + r')\s*' + hour
                          + r'[\s:.]?' + minute + r'(?!\d)', normalized, re.I))

def written_deadline(note, time):
    return marked_time(note, time, r'до|do|până\s+la')

def markers(text):
    return list(dict.fromkeys(KEYS[m[1].casefold()] for m in MARKER.finditer(text or '')))

def corner_indices(o: OrderDraft):
    # Inclusiv o instrucțiune ilizibilă localizată în colț are prioritate.
    # Un colț alb nu produce nicio acțiune în etapa de recunoaștere.
    return [i for i,a in enumerate(o.actions) if a.origin in CORNERS]

def dispatch_indices(o: OrderDraft):
    """Instrucțiunea din antet alege sursa orei pentru fiecare order în parte."""
    corners = corner_indices(o)
    dkv = dkv_line(o.route) and any(
        o.actions[i].kind in ('zagruzka', 'dostavka') for i in corners
    )
    if dkv:
        corners = [i for i in corners if o.actions[i].kind in ('zagruzka', 'dostavka', 'check')]
    return dkv, corners

def first_loading(o: OrderDraft):
    # Ordinea din traseu contează inclusiv după miezul nopții. Nu sărim o
    # încărcare fără oră și nu alegem ora minimă din tabel.
    return next((i for i, stop in enumerate(o.stops) if stop.kind == 'loading'), None)

def stage(index, a, order, dkv):
    task=a.kind
    if dkv and task == 'zagruzka':
        position = first_loading(order)
        stop = order.stops[position] if position is not None else None
        timed = stop is not None and stop.arrival_role is not None and clock_time(stop.time_from)
        return Stage(action_index=index, task=task, source_stop_index=position, load_state='empty',
                     destination=stop.site if stop else None, destination_type='loading_point',
                     date=stop.date if stop else None, time=stop.time_from if timed else None,
                     time_to=stop.time_to if timed and clock_time(stop.time_to) else None,
                     time_role=stop.arrival_role if timed else 'unknown',
                     needs_stage_check=False)
    if dkv and task == 'dostavka':
        timed = a.time_role not in ('start', 'check', 'unknown') and clock_time(a.time)
        return Stage(action_index=index, task=task, load_state='loaded', destination='TMMF',
                     destination_type='delivery_point', date=a.date, time=a.time if timed else None,
                     time_to=a.time_to if timed and clock_time(a.time_to) else None,
                     time_role=a.time_role if timed else 'unknown', needs_stage_check=False)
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
        dkv, active = dispatch_indices(o)
        stages = [stage(k, o.actions[k], o, dkv) for k in active]
        out.append(Operation(order_index=i,company=company,fleet_number=number,
            line_number=line_code(o.route) or (o.route or '').strip() or None,
            trailers=entries,current_trailer=unique(entries,'current'),
            next_trailer=unique(entries,'next'),tour_trailer=unique(entries,'tour'),
            priority_source='corner' if active else 'review',
            suppressed_action_indices=[k for k in range(len(o.actions)) if active and k not in active],
            dkv_dispatch=dkv, stages=stages,
            stop_times_suppressed=bool(active) and all(s.source_stop_index is None for s in stages)))
    return out
