"""Contractul comun pentru Toyota OCR. Fără rețea sau acces la DB."""
from typing import Literal
from datetime import datetime
import re
from toyota_rules import (Operation, operations, seed_ids, markers, identifiers, line_code, parts,
                          TimeRole, ArrivalRole, ActionKind, Origin, trailers, numbers, written_deadline,
                          CORNERS, dkv_line, dispatch_indices, first_loading, clock_time, marked_time)
from pydantic import BaseModel, ConfigDict, Field

class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

class Reading(Model):
    raw: str | None
    value: str | None
    page: int | None
    source: Literal['printed','handwritten','mixed','unknown']
    quality: Literal['clear','uncertain','illegible','missing']

Kind = Literal['start','unload_reload','delivery','loading','unloading','driver_change','parking','trailer_drop','trailer_pickup','trailer_swap','other','unknown']
Template = Literal['DKV_KOITO','DKV_DENSO','KRCD','PCD','DDV','DHL','GEFCO_24PLUS','GEFCO_DOURGES','DAS1_LESQUIN','CAP10_TRADISA','DDP30_ONCD','UNKNOWN']

class Code(Model):
    label: str
    reading: Reading

class CodeDraft(Model):
    label: str
    reading: str | None

class Action(Model):
    origin: Origin
    note: Reading
    kind: ActionKind
    date: Reading
    time: Reading
    time_to: Reading
    time_role: TimeRole
    stop_index: int | None

class ActionDraft(Model):
    origin: Origin
    note: str | None
    kind: ActionKind
    date: str | None
    time: str | None
    time_to: str | None
    time_role: TimeRole
    stop_index: int | None

class Stop(Model):
    kind: Kind
    site: Reading
    date: Reading
    time_from: Reading
    time_to: Reading

class Order(Model):
    template: Template
    header_codes: list[Code]
    actions: list[Action]
    pages: list[int]
    order_ref: Reading
    route: Reading
    truck: Reading
    trailer: Reading
    references: list[Reading]
    stops: list[Stop]
    notes: list[Reading]

class Extraction(Model):
    orders: list[Order]
    unassigned_notes: list[Reading]
    unassigned_pages: list[int]

class StopDraft(Model):
    # Numai o oră de sosire citită din scrisul de mână sau corectată explicit.
    arrival_role: ArrivalRole | None = None
    kind: Kind
    site: str | None
    date: str | None
    time_from: str | None
    time_to: str | None

class OrderDraft(Model):
    decision: Literal['pending','include','exclude']
    template: Template
    header_codes: list[CodeDraft]
    actions: list[ActionDraft]
    pages: list[int]
    order_ref: str | None
    route: str | None
    truck: str | None
    trailer: str | None
    references: list[str | None]
    stops: list[StopDraft]
    notes: list[str | None]

class Draft(Model):
    source_orders: list[list[int]] | None = None
    orders: list[OrderDraft]
    unassigned_notes: list[str | None]
    unassigned_pages: list[int]

class Issue(Model):
    path: str
    code: str
    level: Literal['block','review']
    message: str

class Usage(Model):
    model: str | None = None
    group: Literal['standard','advanced'] | None = None
    total_tokens: int | None = None
    input_tokens: int
    output_tokens: int

class OpenAIBatch(Model):
    pages: list[int]
    model: str
    prompt_version: str
    usage: Usage | None = None
    error_code: str | None = None

class OcrPage(Model):
    page: int
    rotation: int
    status: Literal['review','failed']
    template: Template
    text: str
    languages: list[str]

class Job(Model):
    openai_batches: list[OpenAIBatch] = Field(default_factory=list)
    ocr_pages: list[OcrPage] | None = None
    id: str
    status: Literal['uploaded','processing','review','failed','confirmed']
    revision: int
    page_count: int
    mode: Literal['demo','openai_test','private','local_review']
    extraction: Extraction | None
    draft: Draft | None
    issues: list[Issue]
    error_code: str | None
    usage: Usage | None
    saved_ids: list[str]
    operations: list[Operation]

class Settings(Model):
    openai_configured: bool = False
    openai_model: str | None = None
    openai_models: list[str] | None = None
    openai_max_pages: int = 0
    local_ocr: bool = False
    mode: Literal['demo','openai_test','private']
    max_bytes: int
    max_pages: int
    external_processing: bool
    may_incur_cost: bool

class OpenAIAccess(Model):
    model: str | None
    models: list[str]

class Start(Model):
    model: str | None = None
    pages: list[int] | None = None
    revision: int
    approve_external: bool

class Update(Model):
    revision: int
    draft: Draft

class Confirm(Model):
    revision: int
    checked_orders: list[int]
    accept_warnings: bool

class Problem(Model):
    code: str
    message: str
    issues: list[Issue]

def readings(x,path=''):
    if isinstance(x,Reading):
        yield path,x
    elif isinstance(x,BaseModel):
        for name,val in x:
            yield from readings(val,path+'/'+name)
    elif isinstance(x,list):
        for i,val in enumerate(x):
            yield from readings(val,path+'/'+str(i))

def dispatch_note(note, dkv):
    if note.quality != 'clear':
        return False
    if dkv and set(markers(note.raw)).intersection({'zagruzka', 'dostavka'}):
        return note.source in ('handwritten', 'mixed')
    return True

def pen_time(reading):
    return (reading.source in ('handwritten', 'mixed') and reading.quality == 'clear'
            and bool((reading.raw or '').strip()) and '?' not in reading.raw
            and not re.search(r'[\u0335-\u0338]|\b(?:tăiată?|anulată?|зач[её]ркнуто|crossed out)\b',
                              reading.raw, re.I)
            and clock_time(reading.value))

def arrival_role(reading):
    if not pen_time(reading):
        return None
    if written_deadline(reading.raw, reading.value):
        return 'deadline'
    if marked_time(reading.raw, reading.value, 'eta'):
        return 'eta'
    return 'arrival'

def prepare_arrivals(original, order):
    # Nu amestecăm o oră de mână cu limita tipărită a unui interval.
    for src, stop in zip(original.stops, order.stops):
        if stop.kind != 'loading':
            continue
        stop.arrival_role = arrival_role(src.time_from)
        if stop.arrival_role and not pen_time(src.time_to):
            stop.time_to = None
        if src.date.quality != 'clear':
            stop.date = None
        if src.site.quality != 'clear':
            stop.site = None

def delivery_arrival(src, action):
    # Ora din colț aparține livrării. O plecare sau un schimb de șofer
    # rămâne în citirea originală, fără să devină oră de sosire.
    role = arrival_role(src.time)
    if role is None or action.time_role in ('start', 'check'):
        action.time = action.time_to = None
        action.time_role = 'unknown'
        return
    if not pen_time(src.time_to):
        action.time_to = None
    if role == 'deadline' or written_deadline(src.note.raw, action.time):
        action.time_role = 'deadline'
    elif action.time_role != 'deadline' and (role == 'eta' or marked_time(src.note.raw, action.time, 'eta')):
        action.time_role = 'eta'
    elif action.time_role in ('unknown', 'appointment'):
        action.time_role = role

def dispatch_remarks(order):
    dkv, active = dispatch_indices(order)
    if not dkv:
        return
    remarks = [a.note for i, a in enumerate(order.actions)
               if i not in active and (a.origin in CORNERS or a.kind in ('other', 'trailer_swap', 'parking'))]
    for s in order.stops:
        if s.kind == 'driver_change':
            remarks.append(' · '.join(v for v in ('Schimb șofer', s.site, s.date, s.time_from, s.time_to) if v))
    for text in remarks:
        if text and text not in order.notes:
            order.notes.append(text)

def draft_of(x):
    def plain(v):
        if isinstance(v,Reading):
            return v.value if v.quality not in ('illegible','missing') else None
        if isinstance(v,BaseModel):
            return {k:plain(a) for k,a in v}
        if isinstance(v,list):
            return [plain(a) for a in v]
        return v
    raw=plain(x)
    for o in raw['orders']:
        o['decision']='pending'
    draft=Draft.model_validate(raw)
    for original,o in zip(x.orders,draft.orders):
        # Respect quality gates for codes, even when OCR proposes a partial value.
        for key in ('truck','route','trailer'):
            if getattr(original,key).quality!='clear':
                setattr(o,key,None)
        for src,entry in zip(original.header_codes,o.header_codes):
            if src.reading.quality!='clear':
                entry.reading=None
        seed_ids(o)
        dkv = dkv_line(o.route)
        for src,a in zip(original.actions,o.actions):
            for key in ('date','time','time_to'):
                if getattr(src,key).quality!='clear':
                    setattr(a,key,None)
            if not dispatch_note(src.note, dkv and a.origin in CORNERS):
                a.kind='unknown'
                continue
            if a.origin in CORNERS and written_deadline(src.note.raw,a.time):
                a.time_role='deadline'
                if a.kind=='start' and 'start' not in (src.note.raw or '').casefold():
                    a.kind='unknown'
            if a.origin not in CORNERS or a.kind=='unload_reload':
                continue
            tags=markers(src.note.raw)
            if len(tags)==1:
                a.kind=tags[0]
            elif len(tags)>1 and a.kind not in tags:
                proposed={'loading':'zagruzka','delivery':'dostavka'}.get(a.kind)
                a.kind=proposed if proposed in tags else 'unknown'
            elif not tags and a.kind in ('dostavka','zagruzka'):
                a.kind='unknown'
            if dkv and a.kind=='dostavka':
                delivery_arrival(src, a)
        # A combined header may reach us as a single note. Never copy a shared
        # time or stop to both steps. Keep the unmodified evidence above.
        stages=[]
        for src,a in zip(original.actions,o.actions):
            tags=markers(src.note.raw) if (a.origin in CORNERS and a.kind!='unload_reload'
                and dispatch_note(src.note, dkv)) else []
            if len(tags)>1 and sum(v.note==a.note and v.origin==a.origin for v in o.actions)==1:
                for tag in tags:
                    stages.append(a.model_copy(update=dict(kind=tag,date=None,time=None,time_to=None,
                        time_role='unknown',stop_index=None)))
            else:
                stages.append(a)
        o.actions=stages
        if dkv and any(a.kind=='zagruzka' and a.origin in CORNERS for a in stages):
            prepare_arrivals(original, o)
        dispatch_remarks(o)
    return draft

def read_stored_job(raw):
    """Recalculăm numai interpretarea importurilor private vechi, încă în verificare."""
    job = Job.model_validate_json(raw)
    if (job.mode != 'private' or job.status != 'review' or not job.draft or not job.extraction
            or (job.operations and all('dkv_dispatch' in op.model_fields_set for op in job.operations))):
        return job
    draft = job.draft
    for i, order in enumerate(draft.orders):
        if not dispatch_indices(order)[0]:
            continue
        # O reorganizare poate schimba indicii și paginile. Asociem ora numai
        # când ciorna corespunde încă dovezii, fără să refacem corecturile.
        ids = draft.source_orders[i] if draft.source_orders is not None else [i]
        sources = [job.extraction.orders[k] for k in ids if 0 <= k < len(job.extraction.orders)]
        stops = [s for original in sources for s in original.stops]
        for src, stop in zip(stops, order.stops):
            if (stop.kind == src.kind == 'loading' and src.time_from.page in order.pages
                    and stop.time_from == src.time_from.value
                    and (not stop.time_to or (stop.time_to == src.time_to.value and pen_time(src.time_to)))):
                stop.arrival_role = arrival_role(src.time_from)
        actions = [a for original in sources for a in original.actions]
        for src, action in zip(actions, order.actions):
            if (action.origin in CORNERS and action.kind == 'dostavka'
                    and src.note.page in order.pages and action.note == src.note.value
                    and action.time == src.time.value and action.time_to == src.time_to.value
                    and action.time_role == src.time_role):
                delivery_arrival(src, action)
        dispatch_remarks(order)
    job.operations = operations(draft)
    job.issues = issues_for(job.extraction, draft, job.page_count)
    return job

def check_evidence(x,n):
    valid=set(range(1,n+1))
    seen=set(x.unassigned_pages)
    for o in x.orders:
        if not o.pages or any(r.page is not None and r.page not in o.pages for _,r in readings(o)):
            raise ValueError('INVALID_SOURCE_PAGE')
        seen.update(o.pages)
    if not seen <= valid:
        raise ValueError('INVALID_SOURCE_PAGE')
    for _,r in readings(x):
        if r.page is not None and r.page not in valid:
            raise ValueError('INVALID_SOURCE_PAGE')
        if r.quality=='missing' and (r.raw is not None or r.value is not None or r.page is not None):
            raise ValueError('INVALID_MISSING')
        if r.quality!='missing' and r.page is None:
            raise ValueError('MISSING_SOURCE_PAGE')
        if r.quality=='clear' and (not (r.raw or '').strip() or not (r.value or '').strip()):
            raise ValueError('EMPTY_EVIDENCE')
        if r.quality=='illegible' and r.value is not None:
            raise ValueError('GUESSED_VALUE')
    x.unassigned_pages=sorted(set(x.unassigned_pages) | (valid-seen))

def issues_for(x,d,n):
    out=[]
    def add(path,code,msg,level='block'):
        out.append(Issue(path=path,code=code,message=msg,level=level))
    if not d.orders:
        add('/orders','NO_ORDERS','Adaugă cel puțin un order sau verifică documentul.')
    covered=set()
    seen=set()
    if d.orders and not any(o.decision=='include' for o in d.orders):
        add('/orders','EMPTY_SELECTION','Selectează cel puțin un order pentru import.')
    for i,o in enumerate(d.orders):
        p=f'/orders/{i}'
        if not o.pages or any(not 1<=v<=n for v in o.pages):
            add(p+'/pages','PAGE','Verifică paginile sursă.')
        covered.update(o.pages)
        if o.decision=='pending':
            add(p+'/decision','PENDING','Alege Include sau Exclude.')
        if o.decision!='include':
            continue
        if o.template=='UNKNOWN':
            add(p+'/template','TEMPLATE','Confirmă formularul necunoscut.','review')
        trucks,lines=identifiers(o)
        entries=trailers(o)
        company,fleet=parts(o.truck)
        if trucks and (not company or trucks!={company+fleet}):
            add(p+'/truck','TRUCK_CONFLICT','Compară compania și numărul de bord cu antetul.','review')
        if lines and lines!={line_code(o.route)}:
            add(p+'/route','LINE_CONFLICT','Verifică numărul complet al liniei.','review')
        for role in ('current','next','tour'):
            if len(numbers(entries,role))>1:
                add(p+'/header_codes','TRAILER_CONFLICT','Există numere diferite pentru același rol de remorcă. Corectează antetul.')
        if numbers(entries,'current') & numbers(entries,'next'):
            add(p+'/header_codes','GEF_SAME','Verifică de ce aceeași remorcă este în ambele poziții.','review')
        dkv, active = dispatch_indices(o)
        loading = first_loading(o) if dkv and any(o.actions[k].kind=='zagruzka' for k in active) else None
        if not active:
            add(p+'/actions','NO_CORNER','Fără instrucțiune sigură în colț. Verifică manual programul.','review')
        for k,a in enumerate(o.actions):
            if active and k not in active:
                continue
            ap=p+f'/actions/{k}'
            tags=markers(a.note) if a.origin in CORNERS and a.kind!='unload_reload' else []
            if tags and a.kind not in tags:
                add(ap+'/kind','TASK_CONFLICT','Verifică acțiunea și nota originală.','review')
            if len(tags)>1 and not set(tags).issubset({v.kind for v in o.actions if v.note==a.note and v.origin==a.origin}):
                add(ap,'COMBINED_ACTION','Verifică separat toate etapele din notă.','review')
            if a.stop_index is not None and not 0<=a.stop_index<len(o.stops):
                add(ap+'/stop_index','LINK','Oprire inexistentă.')
            if dkv and a.kind=='zagruzka':
                if loading is None:
                    add(p+'/stops','DKV_FIRST_LOADING','Verifică locul și ora primei încărcări din traseu.','review')
                elif not (o.stops[loading].arrival_role and o.stops[loading].time_from):
                    add(p+f'/stops/{loading}/time_from','DKV_LOADING_TIME',
                        'Verifică ora scrisă cu pixul la prima încărcare.','review')
                continue
            if dkv and a.kind=='dostavka':
                if not a.time:
                    add(ap+'/time','DKV_DELIVERY_TIME','Verifică sus în stânga ora de sosire la TMMF.','review')
                elif a.time_role in ('start','check','unknown'):
                    add(ap+'/time_role','DKV_TIME_ROLE','Verifică rolul orei de sosire la TMMF.')
            if k in active and written_deadline(a.note,a.time) and a.time_role!='deadline':
                add(ap+'/time_role','DEADLINE','Verifică termenul „până la” și corectează rolul orei sau textul notei.')
            if a.time is not None and not clock_time(a.time):
                add(ap+'/time','TIME','Scrie ora în format HH:MM (ex. 04:30) sau lasă câmpul gol.')
            if a.time_to is not None:
                if not a.time or not clock_time(a.time_to):
                    add(ap+'/time_to','TIME','Completează ambele ore ale intervalului în format HH:MM (ex. 04:30 și 05:15).')
                elif a.time_to<a.time:
                    add(ap+'/time_to','INTERVAL','Verifică dacă intervalul trece peste miezul nopții.','review')
            if a.date is not None:
                try:
                    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',a.date):
                        raise ValueError()
                    datetime.strptime(a.date,'%Y-%m-%d')
                except ValueError:
                    add(ap+'/date','DATE','Scrie o dată validă în format AAAA-LL-ZZ (ex. 2026-12-29) sau lasă câmpul gol.')
            if not a.date or not a.time or a.kind=='unknown' or a.time_role=='unknown':
                add(ap,'ACTION_REVIEW','Notă fără moment sau tip sigur. Nu se programează alerte.','review')
        ref=(o.order_ref or '').strip().upper()
        if not ref and not (o.route or '').strip():
            add(p+'/route','REQUIRED','Completează codul liniei sau referința orderului.')
        if ref and ref in seen:
            add(p+'/order_ref','DUPLICATE','Referința apare de două ori în PDF. Verifică separarea orderelor.')
        seen.add(ref)
        for field in ('truck','trailer'):
            if not (getattr(o,field) or '').strip():
                add(p+'/'+field,'UNASSIGNED','Alocare nespecificată. Verifică ulterior.','review')
        if not o.stops:
            add(p+'/stops','NO_STOPS','Order fără opriri identificate. Verifică sursa.','review')
        prev=None
        for j,s in enumerate(o.stops):
            if dkv and s.kind=='driver_change':
                continue
            q=p+f'/stops/{j}'
            if s.kind=='unknown':
                add(q+'/kind','KIND','Alege operațiunea.')
            if not (s.site or '').strip():
                add(q+'/site','REQUIRED','Completează locul operațiunii.')
            if active and (j!=loading or not s.arrival_role):
                continue
            if s.date is None and s.time_from is None and s.time_to is None:
                continue
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s.date or ''):
                    raise ValueError()
                dt=datetime.strptime(s.date,'%Y-%m-%d')
            except ValueError:
                add(q+'/date','DATE','Verifică data opririi în format AAAA-LL-ZZ (ex. 2026-12-29).','review' if s.date is None else 'block')
                dt=None
            good=True
            for key in ('time_from','time_to'):
                t=getattr(s,key)
                if t is None and (key=='time_to' or s.time_to is None):
                    continue
                if not clock_time(t):
                    add(q+'/'+key,'TIME','Verifică ora în format HH:MM (ex. 04:30).')
                    good=False
            if good and dt and s.time_from:
                if s.time_to and s.time_to<s.time_from:
                    add(q+'/time_to','INTERVAL','Intervalul poate traversa miezul nopții. Verifică data și ora de sfârșit.','review')
                if prev and (dt,s.time_from)<prev:
                    add(q+'/time_from','SEQUENCE','Verifică succesiunea datelor și fusurile locale.','review')
                prev=(dt,s.time_from)
    if (covered & set(d.unassigned_pages) or len(set(d.unassigned_pages)) != len(d.unassigned_pages)
            or (covered | set(d.unassigned_pages)) != set(range(1, n+1))):
        add('/unassigned_pages','COVERAGE','Fiecare pagină trebuie asociată unui order sau marcată separat.')
    if d.unassigned_pages or d.unassigned_notes:
        add('/unassigned_notes','UNASSIGNED','Confirmă separat paginile sau notele neatribuite.','review')
    for path,r in readings(x):
        if r.quality in ('uncertain','illegible') or r.source in ('mixed','handwritten'):
            add('/extraction'+path,'CHECK_SOURCE','Compară textul inițial cu documentul. Nu ghici valorile lipsă.','review')
    return out
