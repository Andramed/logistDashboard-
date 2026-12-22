"""Contractul comun pentru Toyota OCR. Fără rețea sau acces la DB."""
from typing import Literal
from datetime import datetime
import re
from toyota_rules import (Operation, seed_ids, markers, identifiers, line_code, parts,
                          TimeRole, ActionKind, Origin, trailers, numbers, corner_indices, written_deadline)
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
        for src,a in zip(original.actions,o.actions):
            for key in ('date','time','time_to'):
                if getattr(src,key).quality!='clear':
                    setattr(a,key,None)
            if src.note.quality!='clear':
                a.kind='unknown'
                continue
            if a.origin=='corner' and written_deadline(src.note.raw,a.time):
                a.time_role='deadline'
                if a.kind=='start' and 'start' not in (src.note.raw or '').casefold():
                    a.kind='unknown'
            if a.origin!='corner' or a.kind=='unload_reload':
                continue
            tags=markers(src.note.raw)
            if len(tags)==1:
                a.kind=tags[0]
            elif len(tags)>1 and a.kind not in tags:
                proposed={'loading':'zagruzka','delivery':'dostavka'}.get(a.kind)
                a.kind=proposed if proposed in tags else 'unknown'
            elif not tags and a.kind in ('dostavka','zagruzka'):
                a.kind='unknown'
        # A combined header may reach us as a single note. Never copy a shared
        # time or stop to both steps. Keep the unmodified evidence above.
        stages=[]
        for src,a in zip(original.actions,o.actions):
            tags=markers(src.note.raw) if (src.note.quality=='clear' and a.origin=='corner' and a.kind!='unload_reload') else []
            if len(tags)>1 and sum(v.note==a.note and v.origin==a.origin for v in o.actions)==1:
                for tag in tags:
                    stages.append(a.model_copy(update=dict(kind=tag,date=None,time=None,time_to=None,
                        time_role='unknown',stop_index=None)))
            else:
                stages.append(a)
        o.actions=stages
    return draft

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
        active=corner_indices(o)
        if not active:
            add(p+'/actions','NO_CORNER','Fără instrucțiune sigură în colț. Verifică manual programul.','review')
        for k,a in enumerate(o.actions):
            if active and k not in active:
                continue
            ap=p+f'/actions/{k}'
            tags=markers(a.note) if a.origin=='corner' and a.kind!='unload_reload' else []
            if k in active and written_deadline(a.note,a.time) and a.time_role!='deadline':
                add(ap+'/time_role','DEADLINE','Verifică termenul „până la” și corectează rolul orei sau textul notei.')
            if tags and a.kind not in tags:
                add(ap+'/kind','TASK_CONFLICT','Verifică acțiunea și nota originală.','review')
            if len(tags)>1 and not set(tags).issubset({v.kind for v in o.actions if v.note==a.note and v.origin==a.origin}):
                add(ap,'COMBINED_ACTION','Verifică separat toate etapele din notă.','review')
            if a.stop_index is not None and not 0<=a.stop_index<len(o.stops):
                add(ap+'/stop_index','LINK','Oprire inexistentă.')
            if a.time is not None and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',a.time):
                add(ap+'/time','TIME','Folosește HH:MM sau lasă ora necompletată.')
            if a.time_to is not None:
                if not a.time or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',a.time_to):
                    add(ap+'/time_to','TIME','Completează ambele ore ale intervalului în format HH:MM.')
                elif a.time_to<a.time:
                    add(ap+'/time_to','INTERVAL','Verifică dacă intervalul trece peste miezul nopții.','review')
            if a.date is not None:
                try:
                    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',a.date):
                        raise ValueError()
                    datetime.strptime(a.date,'%Y-%m-%d')
                except ValueError:
                    add(ap+'/date','DATE','Dată completă sau valoare necompletată.')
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
            q=p+f'/stops/{j}'
            if s.kind=='unknown':
                add(q+'/kind','KIND','Alege operațiunea.')
            if not (s.site or '').strip():
                add(q+'/site','REQUIRED','Completează locul operațiunii.')
            if active or (s.date is None and s.time_from is None and s.time_to is None):
                continue
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s.date or ''):
                    raise ValueError()
                dt=datetime.strptime(s.date,'%Y-%m-%d')
            except ValueError:
                add(q+'/date','DATE','Verifică data completă în format AAAA-LL-ZZ.','review' if s.date is None else 'block')
                dt=None
            good=True
            for key in ('time_from','time_to'):
                t=getattr(s,key)
                if t is None and (key=='time_to' or s.time_to is None):
                    continue
                if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',t or ''):
                    add(q+'/'+key,'TIME','Verifică ora în format HH:MM.')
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
