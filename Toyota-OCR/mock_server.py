"""Mock HTTP local pentru FE. Exclusiv documentul fictiv, fără AI, fără persistență."""
import json, time, secrets, sqlite3
from budget import Ledger
from budget_panel import panel
from routing import plan
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit
from pydantic import ValidationError
from toyota_rules import operations, sync_trailer
from domain import Start, Update, Confirm, Problem, issues_for
from pilot import SAMPLE, SETTINGS, new_job, sample_result, make_review, require_sample

BASE='/api/v1/toyota'
class Demo:
    def __init__(self,ledger=None):
        self.ledger=ledger
        self.job=None
        self.ready_at=0
        self.confirm_key=None
    def dispatch(self,method,path,body,media='application/json'):
        def error(status,code,message,issues=None):
            return status,Problem(code=code,message=message,issues=issues or [])
        if method=='GET' and path==BASE+'/budget':
            try:
                return 200,(self.ledger or Ledger()).report()
            except (ValueError,OSError,sqlite3.Error):
                return error(503,'LEDGER_UNAVAILABLE','Bugetul nu poate fi verificat. Procesarea AI este oprită.')
        if method=='GET' and path==BASE+'/settings':
            return 200,SETTINGS
        if method=='POST' and path==BASE+'/imports':
            if media!='application/pdf':
                return error(415,'NOT_PDF','Trimite un PDF.')
            try:
                require_sample(body)
            except ValueError:
                return error(422,'DEMO_ONLY','În simulare se acceptă doar PDF-ul fictiv inclus.')
            if self.job:
                return 200,self.job
            self.job=new_job(job_id='demo-'+secrets.token_hex(4))
            return 201,self.job
        j=self.job
        if not j:
            return error(404,'NOT_FOUND','Import inexistent.')
        url=BASE+'/imports/'+j.id
        if (method,path)==('GET',url+'/plan'):
            return 200,plan(j.extraction or sample_result())
        if (method,path)==('GET',url+'/source'):
            return 200,SAMPLE.read_bytes()
        if (method,path)==('GET',url):
            if j.status=='processing' and time.monotonic()>=self.ready_at:
                make_review(j,sample_result())
            return 200,j
        schema={('POST',url+'/recognize'):Start,('PUT',url+'/draft'):Update,
                ('POST',url+'/confirm'):Confirm}.get((method,path))
        if not schema:
            return error(404,'NOT_FOUND','Rută inexistentă.')
        if media!='application/json':
            return error(415,'JSON_REQUIRED','Trimite JSON.')
        try:
            obj=schema.model_validate_json(body)
        except ValidationError:
            return error(422,'INVALID_BODY','Cererea nu respectă schema.')
        if schema is Confirm and self.confirm_key==obj:
            return 200,j
        if obj.revision!=j.revision:
            return error(409,'STALE_REVISION','Reîncarcă versiunea curentă.')
        if schema is Start and (obj.approve_external or obj.pages is not None or obj.model is not None):
            return error(422,'LOCAL_ONLY','Demo nu transmite documente.')
        if schema is Start and j.status=='uploaded':
            j.status='processing';j.revision+=1
            self.ready_at=time.monotonic()+0.4
            return 202,j
        if j.status!='review':
            return error(409,'WRONG_STATE','Acțiune indisponibilă în această stare.')
        if schema is Update:
            j.draft=obj.draft
            for order in j.draft.orders:
                sync_trailer(order)
            j.operations=operations(j.draft)
            j.issues=issues_for(j.extraction,j.draft,j.page_count)
            j.revision+=1
            return 200,j
        if schema is Confirm:
            if any(i.level=='block' for i in j.issues):
                return error(422,'BLOCKED','Corectează erorile.',j.issues)
            if sorted(obj.checked_orders)!=list(range(len(j.draft.orders))) or (j.issues and not obj.accept_warnings):
                return error(422,'NOT_REVIEWED','Verifică toate orderele și avertismentele.',j.issues)
            j.status='confirmed';j.revision+=1
            j.saved_ids=[f'{j.id}-order-{i+1}' for i,o in enumerate(j.draft.orders) if o.decision=='include']
            self.confirm_key=obj
            return 200,j
        return error(409,'WRONG_STATE','Acțiune indisponibilă în această stare.')

class Handler(BaseHTTPRequestHandler):
    api=Demo()
    def log_message(self,*args):
        pass
    def handle_api(self):
        if self.headers.get('Host') not in ('127.0.0.1:8765','localhost:8765'):
            self.send_error(403);return
        if self.headers.get('Origin') not in (None,'http://127.0.0.1:8765','http://localhost:8765','http://localhost:5173','http://127.0.0.1:5173'):
            self.send_error(403);return
        size=self.headers.get('Content-Length','0')
        if not size.isdecimal() or len(size)>9 or int(size)>SETTINGS.max_bytes:
            self.send_response(413);self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(b'{"code":"FILE_TOO_LARGE","message":"Max. 10 MiB","issues":[]}');return
        data=self.rfile.read(int(size))
        path=urlsplit(self.path).path
        if self.command=='GET' and path=='/':
            status,result=self.api.dispatch('GET',BASE+'/budget',b'')
            content=panel(result if status==200 else None)
            mime='text/html; charset=utf-8'
        else:
            status,result=self.api.dispatch(self.command,path,data,self.headers.get_content_type())
            pdf=isinstance(result,bytes)
            content=result if pdf else result.model_dump_json().encode('utf-8')
            mime='application/pdf' if pdf else 'application/json; charset=utf-8'
        self.send_response(status)
        self.send_header('Content-Type',mime)
        if path=='/':
            self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(len(content)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers();self.wfile.write(content)
    do_GET=do_POST=do_PUT=handle_api

if __name__=='__main__':
    print('DEMO local 127.0.0.1:8765 · exclusiv exemplul inclus · Ctrl+C pentru oprire')
    with HTTPServer(('127.0.0.1',8765),Handler) as server:
        server.serve_forever()
