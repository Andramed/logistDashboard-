"""Local demo, preflight and isolated OpenAI test. No web server in this file."""
from pathlib import Path
import sqlite3
import argparse, base64, hashlib, io, json, os, sys
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from pypdf import PdfReader
from pydantic import ValidationError
from routing import MODELS,plan
from budget import Ledger
from toyota_rules import operations, sync_trailer
from domain import Extraction, Usage, Job, Settings, draft_of, check_evidence, issues_for

HERE=Path(__file__).resolve().parent
SAMPLE=HERE/'examples'/'Toyota-DEMO.pdf'
SAMPLE_SHA='7087ff0083f44a470e6185952f61af157c09ad61d5f0f61cc6ceb90afa6d8a32'
SETTINGS=Settings(mode='demo',max_bytes=10*1024*1024,max_pages=100,external_processing=False,may_incur_cost=False)
URL='https://api.openai.com/v1/responses'

def preflight(data):
    if len(data)>SETTINGS.max_bytes:
        raise ValueError('FILE_TOO_LARGE')
    if not data.startswith(b'%PDF-'):
        raise ValueError('NOT_PDF')
    try:
        pdf=PdfReader(io.BytesIO(data),strict=True)
        if pdf.is_encrypted:
            raise PermissionError()
        n=len(pdf.pages)
    except PermissionError:
        raise ValueError('LOCKED_PDF') from None
    except Exception:
        raise ValueError('INVALID_PDF') from None
    if n<1 or n>SETTINGS.max_pages:
        raise ValueError('PAGE_LIMIT')
    return n

def require_sample(data):
    if hashlib.sha256(data).hexdigest()!=SAMPLE_SHA:
        raise ValueError('DEMO_ONLY')

def make_review(job,x,usage=None):
    check_evidence(x,job.page_count)
    d=draft_of(x)
    job.extraction=x
    job.draft=d
    job.operations=operations(d)
    job.issues=issues_for(x,d,job.page_count)
    job.status='review'
    job.revision+=1
    job.usage=usage
    return job

def new_job(mode='demo',job_id='demo-001', page_count=None):
    if page_count is None:
        data=SAMPLE.read_bytes()
        require_sample(data)
        page_count=preflight(data)
    return Job(id=job_id,revision=1,status='uploaded',page_count=page_count,mode=mode,
               extraction=None,draft=None,issues=[],usage=None,error_code=None,saved_ids=[],operations=[])

def local_review(raw,n):
    # Recalculăm întotdeauna efectele ciornei. Fișierul local nu poate confirma un import.
    data=json.loads(raw)
    draft=None
    if isinstance(data,dict) and 'extraction' in data:
        prior=Job.model_validate(data)
        if prior.mode!='local_review' or prior.page_count!=n or prior.extraction is None or prior.draft is None:
            raise ValueError('INVALID_REVIEW')
        x,draft=prior.extraction,prior.draft
    else:
        x=Extraction.model_validate(data)
    job=Job(id='local-review',revision=1,status='processing',page_count=n,mode='local_review',
            extraction=None,draft=None,issues=[],usage=None,error_code=None,saved_ids=[],operations=[])
    make_review(job,x)
    if draft is not None:
        for o in draft.orders:
            sync_trailer(o)
        job.draft=draft
        job.operations=operations(draft)
        job.issues=issues_for(x,draft,n)
    return job

def sample_result():
    return Extraction.model_validate_json((HERE/'examples'/'ocr.json').read_bytes())

def request_body(data,tier="mini"):
    m=MODELS[tier]
    require_sample(data)
    preflight(data)
    return {
        'model':m.name,'store':False,'max_output_tokens':m.max_output,
        'instructions':(HERE/'prompt.txt').read_text(encoding='utf-8'),
        'input':[{'role':'user','content':[
            {'type':'input_file','filename':'test.pdf','file_data':'data:application/pdf;base64,'+base64.b64encode(data).decode('ascii'),'detail':m.detail},
            {'type':'input_text','text':'Extract all transport orders using the provided schema.'}
        ]}],
        'text':{'format':{'type':'json_schema','name':'toyota_orders_v3','strict':True,
                          'schema':Extraction.model_json_schema()}}
    }

def decode(data):
    if data.get('status')!='completed':
        raise ValueError('INCOMPLETE')
    parts=[p for item in data.get('output',[]) if item.get('type')=='message' for p in item.get('content',[])]
    if any(p.get('type')=='refusal' for p in parts):
        raise ValueError('REFUSED')
    texts=[p['text'] for p in parts if p.get('type')=='output_text']
    if len(texts)!=1:
        raise ValueError('INVALID_OUTPUT')
    try:
        x=Extraction.model_validate_json(texts[0])
        usage=Usage(input_tokens=data['usage']['input_tokens'],output_tokens=data['usage']['output_tokens'])
    except (ValueError,TypeError,KeyError):
        raise ValueError('INVALID_OUTPUT') from None
    return x,usage

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def api_status():
    return dict(models={k:m.name for k,m in MODELS.items()},external_call=False,
                has_key=bool(os.environ.get('OPENAI_API_KEY','').strip()),
                has_project=bool(os.environ.get('OPENAI_PROJECT_ID','').strip()))

def read_hidden(prompt):
    import getpass, warnings
    if not sys.stdin.isatty():
        raise ValueError('INTERACTIVE_TERMINAL_REQUIRED')
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt).strip()
        except (getpass.GetPassWarning,EOFError):
            raise ValueError('INTERACTIVE_TERMINAL_REQUIRED') from None

def recognize_sample(approved,prompt=False,ledger=None):
    if not approved:
        raise ValueError('COST_NOT_ACCEPTED')
    key=os.environ.get('OPENAI_API_KEY','').strip()
    project=os.environ.get('OPENAI_PROJECT_ID','').strip()
    if prompt:
        project=read_hidden('ID proiect de test (ascuns) > ')
        key=read_hidden('Cheie API de test (ascunsă) > ')
    if not key or not project:
        raise ValueError('MISSING_KEY_OR_PROJECT')
    # Datele de orientare pentru fișierul fictiv sunt deja transcrise local.
    # Nu acceptăm de la client un nume de model și nu schimbăm grupele la epuizare.
    plans=plan(sample_result()).items
    if len(plans)!=1 or plans[0].tier not in MODELS:
        raise ValueError('LOCAL_OR_MANUAL')
    tier=plans[0].tier
    payload=request_body(SAMPLE.read_bytes(),tier)
    book=ledger or Ledger()
    book.precheck(tier)
    headers={'Content-Type':'application/json','Authorization':'Bearer '+key,'OpenAI-Project':project}
    opener=build_opener(NoRedirect())
    def post(url,body):
        req=Request(url,data=json.dumps(body).encode('utf-8'),headers=headers)
        try:
            with opener.open(req,timeout=90) as reply:
                return json.load(reply)
        except HTTPError as exc:
            raise ValueError('OPENAI_HTTP_'+str(exc.code)) from None
        except (URLError,TimeoutError,OSError):
            raise ValueError('CHECK_USAGE_BEFORE_RETRY') from None
        except ValueError:
            raise ValueError('INVALID_OUTPUT') from None
    counter=post(URL+'/input_tokens',{k:payload[k] for k in ('model','instructions','input','text')})
    if not isinstance(counter,dict) or counter.get('object')!='response.input_tokens':
        raise ValueError('INVALID_INPUT_COUNT')
    rid=book.reserve(tier,counter.get('input_tokens'))
    # După rezervare, absența unui răspuns cert nu eliberează tokenii.
    result=post(URL,payload)
    book.settle(rid,result)
    try:
        x,usage=decode(result)
    except (KeyError,AttributeError,TypeError):
        raise ValueError('INVALID_OUTPUT') from None
    usage.model=payload['model']
    usage.group=MODELS[tier].group
    usage.total_tokens=usage.input_tokens+usage.output_tokens
    return x,usage

def route_file(raw):
    obj=json.loads(raw)
    if isinstance(obj,dict) and 'extraction' in obj:
        job=Job.model_validate(obj)
        if job.extraction is None:
            raise ValueError('NO_EXTRACTION')
        x=job.extraction
        if not 1<=job.page_count<=SETTINGS.max_pages:
            raise ValueError('PAGE_LIMIT')
        check_evidence(x,job.page_count)
    else:
        x=Extraction.model_validate(obj)
        pages=x.unassigned_pages+[p for o in x.orders for p in o.pages]
        if not pages or not 1<=max(pages)<=SETTINGS.max_pages:
            raise ValueError('PAGE_LIMIT')
        check_evidence(x,max(pages))
    return plan(x)

def main():
    parser=argparse.ArgumentParser(description='Toyota OCR. Fără trimitere externă implicită.')
    cmd=parser.add_subparsers(dest='operation',required=True)
    cmd.add_parser('demo',help='Simulare locală pe exemplul inclus')
    cmd.add_parser('toyota',help='Simulează local acțiunile din antetul Toyota')
    cmd.add_parser('inspect',help='Verifică local formatul PDF').add_argument('pdf',type=Path)
    cmd.add_parser('api-status',help='Verifică exclusiv prezența configurării locale')
    cmd.add_parser('budget',help='Bugetele și rezervările de azi, fără interogarea OpenAI')
    cmd.add_parser('plan',help='Alege local modelul pentru fiecare grup de pagini').add_argument('source',type=Path)
    extra=cmd.add_parser('external-usage',help='Total UTC consumat azi în afara pilotului în aceeași grupă')
    extra.add_argument('group',choices=('standard','advanced'))
    extra.add_argument('amount',type=int)
    test_api=cmd.add_parser('openai-test',help='Trimite exclusiv PDF-ul fictiv inclus')
    test_api.add_argument('--accept-possible-cost',action='store_true')
    test_api.add_argument('--prompt',action='store_true',help='Citește ID-ul proiectului și cheia fără afișare sau salvare')
    local=cmd.add_parser('review',help='Verifică local un JSON de transcriere împreună cu PDF-ul sursă')
    local.add_argument('pdf',type=Path)
    local.add_argument('extraction',type=Path)
    a=parser.parse_args()
    if a.operation in ('api-status', 'openai-test'):
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).with_name('.env'), override=False,
                    interpolate=False, encoding='utf-8-sig')
    if a.operation=='plan':
        print(route_file(a.source.read_bytes()).model_dump_json(indent=2))
    elif a.operation in ('budget','external-usage'):
        book=Ledger()
        if a.operation=='external-usage':
            book.external(a.group,a.amount)
        print(book.report().model_dump_json(indent=2))
    elif a.operation=='api-status':
        print(json.dumps(api_status(),indent=2))
    elif a.operation=='review':
        with a.pdf.open('rb') as f:
            n=preflight(f.read(SETTINGS.max_bytes+1))
        print(local_review(a.extraction.read_bytes(),n).model_dump_json(indent=2))
    elif a.operation=='toyota':
        sample=Extraction.model_validate_json((HERE/'examples'/'toyota-actions.json').read_bytes())
        job=new_job(job_id='demo-actions')
        job.status='processing';job.revision=2
        print(make_review(job,sample).model_dump_json(indent=2))
    elif a.operation=='inspect':
        with a.pdf.open('rb') as f:
            data=f.read(SETTINGS.max_bytes+1)
        print(json.dumps({'page_count':preflight(data),'bytes':len(data),'external_call':False}))
    else:
        test=a.operation=='openai-test'
        job=new_job('openai_test' if test else 'demo')
        job.status='processing';job.revision+=1
        x,usage=recognize_sample(a.accept_possible_cost,a.prompt) if test else (sample_result(),None)
        print(make_review(job,x,usage).model_dump_json(indent=2))

if __name__=='__main__':
    try:
        main()
    except ValidationError:
        sys.exit('INVALID_SCHEMA')
    except ValueError as exc:
        sys.exit(str(exc) if str(exc).replace('_','').isalnum() else 'INVALID_INPUT')
    except sqlite3.Error:
        sys.exit('LEDGER_UNAVAILABLE')
    except OSError:
        sys.exit('FILE_ERROR')
