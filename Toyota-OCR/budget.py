"""Buget local per grupă, comun tuturor proceselor pilotului de pe acest cont OS."""
from contextlib import closing,contextmanager
from datetime import datetime,timezone,timedelta
from pathlib import Path
from typing import Literal
import sqlite3,os
from pydantic import Field
from domain import Model
from routing import Group, MODELS, PRIVATE_MODELS

# Pilotul folosește nivelurile mini/full. În privat înregistrăm ID-ul aprobat.
BUDGET_MODELS = {**MODELS, **PRIVATE_MODELS}

LIMITS={'build':{'standard':2500000,'advanced':250000},'off':{'standard':0,'advanced':0}}

class Policy(Model):
    profile: Literal['off','build']
    toyota_percent: int = Field(ge=0,le=100)
    max_request_tokens: int = Field(ge=1,le=24000)

class Pool(Model):
    group: Group
    models: list[str]
    daily_quota: int
    local_cap: int
    input_tokens: int
    output_tokens: int
    reserved: int
    other_usage: int
    available: int
    state: Literal['ok','warning','blocked']

class Snapshot(Model):
    day_utc: str
    reset_at: str
    profile: str
    toyota_percent: int
    max_request_tokens: int
    provider_verified: bool
    pools: list[Pool]

def policy():
    return Policy.model_validate_json(Path(__file__).with_name('budget.json').read_bytes())

def utc():
    return datetime.now(timezone.utc)

def positive(v):
    return type(v) is int and 0<v<10**9

class Ledger:
    def __init__(self,path=None,config=None,clock=utc):
        self.policy=config or policy()
        self.path=Path(path) if path else Path(os.environ.get('TOYOTA_OCR_DATA') or Path.home()/'.toyota-ocr')/'tokens.sqlite3'
        self.clock=clock

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=5)) as db:
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute("""CREATE TABLE IF NOT EXISTS calls(
                    id INTEGER PRIMARY KEY, day TEXT NOT NULL, pool TEXT NOT NULL,
                    model TEXT NOT NULL, held INTEGER NOT NULL, input INTEGER, output INTEGER,
                    CHECK(held>=0 AND (input IS NULL OR input>=0) AND (output IS NULL OR output>=0)))""")
                db.execute("""CREATE TABLE IF NOT EXISTS external(
                    day TEXT NOT NULL,pool TEXT NOT NULL,amount INTEGER NOT NULL CHECK(amount>=0),
                    PRIMARY KEY(day,pool))""")
                yield db

    def pool(self,db,day,key):
        quota=LIMITS[self.policy.profile][key]
        cap=quota*self.policy.toyota_percent//100
        i,o,h=db.execute("""SELECT coalesce(sum(input),0),coalesce(sum(output),0),coalesce(sum(held),0)
                            FROM calls WHERE day=? AND pool=?""",(day,key)).fetchone()
        row=db.execute('SELECT amount FROM external WHERE day=? AND pool=?',(day,key)).fetchone()
        other=row[0] if row else 0
        left=max(0,cap-i-o-h-other)
        minimum=min(m.max_output for m in BUDGET_MODELS.values() if m.group==key)+2
        state='blocked' if min(self.policy.max_request_tokens,left)<minimum else ('warning' if left*5<=cap else 'ok')
        return Pool(group=key,models=list(dict.fromkeys(m.name for m in BUDGET_MODELS.values() if m.group==key)),
                    daily_quota=quota,local_cap=cap,input_tokens=i,output_tokens=o,reserved=h,
                    other_usage=other,available=left,state=state)

    def report(self):
        with self.transaction() as db:
            today=self.clock().astimezone(timezone.utc).date()
            day=today.isoformat()
            return Snapshot(day_utc=day,reset_at=(today+timedelta(days=1)).isoformat()+'T00:00:00Z',
                profile=self.policy.profile,toyota_percent=self.policy.toyota_percent,
                max_request_tokens=self.policy.max_request_tokens,provider_verified=False,
                pools=[self.pool(db,day,k) for k in ('standard','advanced')])

    def external(self,group,amount):
        # Total observat în afara pilotului, în aceeași zi. Nu aduna raportările repetate.
        if group not in ('standard','advanced') or not (positive(amount) or type(amount) is int and amount==0):
            raise ValueError('INVALID_EXTERNAL_USAGE')
        with self.transaction() as db:
            day=self.clock().astimezone(timezone.utc).date().isoformat()
            db.execute("""INSERT INTO external VALUES(?,?,?) ON CONFLICT(day,pool)
                          DO UPDATE SET amount=max(amount,excluded.amount)""",(day,group,amount))

    def guard(self,db,tier,count):
        model=BUDGET_MODELS[tier]
        if not positive(count):
            raise ValueError('INVALID_INPUT_COUNT')
        now=self.clock().astimezone(timezone.utc)
        day=now.date().isoformat()
        if now.hour==23 and now.minute>=58:
            raise ValueError('UTC_RESET_NEAR')
        # Marjă de 5% pentru intrare, plus întreaga ieșire maximă.
        total=count+(count+19)//20+model.max_output
        if total>self.policy.max_request_tokens:
            raise ValueError('REQUEST_LIMIT')
        if self.pool(db,day,model.group).available<total:
            raise ValueError('DAILY_LIMIT')
        return day,total

    def precheck(self,tier):
        # Nu trimite nici măcar cererea de numărare când minimul nu încape.
        with self.transaction() as db:
            self.guard(db,tier,1)

    def reserve(self,tier,count):
        with self.transaction() as db:
            day,total=self.guard(db,tier,count)
            m=BUDGET_MODELS[tier]
            return db.execute('INSERT INTO calls(day,pool,model,held) VALUES(?,?,?,?)',
                              (day,m.group,m.name,total)).lastrowid

    def settle(self,rid,result):
        # Inclusiv refuzurile sau răspunsurile trunchiate pot consuma tokeni.
        u=result.get('usage') if isinstance(result,dict) else None
        if not isinstance(u,dict):
            raise ValueError('USAGE_UNKNOWN')
        i,o=u.get('input_tokens'),u.get('output_tokens')
        if not positive(i) or type(o) is not int or not 0<=o<10**9:
            raise ValueError('USAGE_UNKNOWN')
        if 'total_tokens' in u and u['total_tokens']!=i+o:
            raise ValueError('USAGE_UNKNOWN')
        with self.transaction() as db:
            old=db.execute('SELECT day,pool,model,held FROM calls WHERE id=? AND input IS NULL',(rid,)).fetchone()
            if old is None:
                raise ValueError('ALREADY_SETTLED')
            db.execute('UPDATE calls SET held=0,input=?,output=? WHERE id=?',(i,o,rid))
            day=self.clock().astimezone(timezone.utc).date().isoformat()
            if old[0]!=day:
                # Acoperă conservator un răspuns primit după schimbarea zilei.
                db.execute('INSERT INTO calls(day,pool,model,held) VALUES(?,?,?,?)',(day,old[1],old[2],i+o))
