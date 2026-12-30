import io, json, os, unittest, threading, http.client
from unittest.mock import patch
from pypdf import PdfWriter
from pydantic import ValidationError
from domain import Extraction, Update, Job, check_evidence, issues_for, draft_of
from pilot import SAMPLE, HERE, require_sample, preflight, decode, request_body, recognize_sample, sample_result
from mock_server import Demo, BASE, Handler, HTTPServer
from export import spec, header_test
from classify import classify

def file(name):
    return (HERE/'examples'/name).read_bytes()

class Tests(unittest.TestCase):
    def setUp(self):
        self.x=sample_result()
        self.d=Update.model_validate_json(file('update.json')).draft
    def issues(self):
        return [v.code for v in issues_for(self.x,self.d,1)]
    def test_contract(self):
        api=spec()
        self.assertEqual(api,json.loads((HERE/'contract/openapi.json').read_bytes()))
        self.assertEqual(Extraction.model_json_schema(),json.loads((HERE/'contract/recognition.schema.json').read_bytes()))
        def walk(v):
            if isinstance(v,dict):
                if '$ref' in v:
                    self.assertIn(v['$ref'].split('/')[-1],api['components']['schemas'])
                for a in v.values():walk(a)
            if isinstance(v,list):
                for a in v:walk(a)
        walk(api)
        Job.model_validate_json(file('review.json'))
        self.assertEqual(len(api['paths']),14)
        self.assertEqual(set(api['paths']['/api/v1/toyota/imports/{id}/compact-review']),{'get','put'})
        self.assertEqual(set(api['paths']['/api/v1/toyota/imports/{id}/dkv-points']),{'get','put'})
        self.assertIn('/api/v1/toyota/imports/{id}/catalog/{order_index}',api['paths'])
        self.assertIn('/api/v1/toyota/openai/check',api['paths'])
    def test_schema(self):
        body=request_body(SAMPLE.read_bytes())
        self.assertIs(body['store'],False)
        self.assertTrue(body['text']['format']['strict'])
        schema=body['text']['format']['schema']
        for obj in [schema]+list(schema['$defs'].values()):
            self.assertFalse(obj['additionalProperties'])
            self.assertEqual(set(obj['properties']),set(obj['required']))
        with self.assertRaises(ValidationError):
            Extraction.model_validate(dict(self.x.model_dump(),new_field='invalid'))
    def test_pdf_limits(self):
        self.assertEqual(preflight(file('Toyota-DEMO.pdf')),1)
        for data in [b'hello',b'%PDF-invalid',b'A'*(10485761)]:
            with self.assertRaises(ValueError):preflight(data)
        for n in (26,101):
            w=PdfWriter()
            for _ in range(n):w.add_blank_page(100,100)
            b=io.BytesIO();w.write(b)
            if n==26:self.assertEqual(preflight(b.getvalue()),26)
            else:
                with self.assertRaisesRegex(ValueError,'PAGE_LIMIT'):preflight(b.getvalue())
        w=PdfWriter();w.add_blank_page(100,100);w.encrypt('demo')
        b=io.BytesIO();w.write(b)
        with self.assertRaisesRegex(ValueError,'LOCKED_PDF'):preflight(b.getvalue())
    def test_no_external_by_default(self):
        with patch('pilot.build_opener') as op,patch.dict(os.environ,{},clear=True):
            with self.assertRaisesRegex(ValueError,'COST_NOT_ACCEPTED'):recognize_sample(False)
            with self.assertRaisesRegex(ValueError,'MISSING_KEY_OR_PROJECT'):recognize_sample(True)
            with self.assertRaisesRegex(ValueError,'DEMO_ONLY'):request_body(b'%PDF-other')
            op.assert_not_called()
    def test_decode(self):
        obj={'status':'completed','usage':{'input_tokens':7,'output_tokens':11},'output':[{'type':'message','content':[{'type':'output_text','text':self.x.model_dump_json()}]}]}
        self.assertEqual(decode(obj)[0],self.x)
        obj['output'][0]['content'][0]['text']='{}'
        with self.assertRaisesRegex(ValueError,'INVALID_OUTPUT'):decode(obj)
        obj['output'][0]['content'][0]['type']='refusal'
        with self.assertRaisesRegex(ValueError,'REFUSED'):decode(obj)
        obj['status']='incomplete'
        with self.assertRaisesRegex(ValueError,'INCOMPLETE'):decode(obj)
    def test_mixed(self):
        x=header_test()
        check_evidence(x,1)
        d=draft_of(x)
        self.assertIsNone(d.orders[0].header_codes[2].reading)
        self.assertEqual(d.orders[0].header_codes[1].reading,'0007')
        self.assertEqual(d.orders[0].actions[0].time_role,'eta')
        self.assertIsNone(d.orders[0].actions[0].date)
        d.orders[0].decision='include'
        self.assertFalse(any(i.level=='block' for i in issues_for(x,d,1)))
        self.assertIn('CHECK_SOURCE',self.issues())
        self.assertIsNone(draft_of(self.x).orders[1].notes[0])
    def test_pages(self):
        check_evidence(self.x,2)
        self.assertEqual(self.x.unassigned_pages,[2])
        self.assertEqual(len(self.x.orders),2)
        self.x.orders[0].truck.page=4
        with self.assertRaises(ValueError):check_evidence(self.x,2)
    def test_validation(self):
        self.assertNotIn('SEQUENCE',self.issues())
        self.d.orders[0].stops[1].date='2026-12-17'
        self.assertIn('SEQUENCE',self.issues())
        self.d.orders[1].order_ref=self.d.orders[0].order_ref
        self.d.orders[0].stops[1].time_from='24:25'
        self.d.orders[0].stops[0].date='2026-02-31'
        self.assertTrue({'DUPLICATE','DATE','TIME'}<=set(self.issues()))
    def test_mock(self):
        m=Demo()
        def send(method,path,body=b'',media='application/json'):
            return m.dispatch(method,BASE+'/imports'+path,body,media)
        self.assertEqual(send('POST','',b'other','application/pdf')[0],422)
        status,j=send('POST','',SAMPLE.read_bytes(),'application/pdf')
        self.assertEqual(status,201)
        url='/'+j.id
        self.assertEqual(send('POST','',SAMPLE.read_bytes(),'application/pdf')[0],200)
        self.assertEqual(send('POST',url+'/recognize',file('start.json'))[0],202)
        m.ready_at=0
        self.assertEqual(send('GET',url)[1].status,'review')
        self.assertEqual(send('POST',url+'/confirm',file('confirm.json'))[0],409)
        self.assertEqual(send('POST',url+'/confirm',b'{"revision":3,"checked_orders":[0,1],"accept_warnings":true}')[0],422)
        self.assertEqual(send('PUT',url+'/draft',file('update.json'))[0],200)
        self.assertEqual(send('PUT',url+'/draft',file('update.json'))[0],409)
        self.assertEqual(send('POST',url+'/confirm',b'{"revision":4,"checked_orders":[0,1],"accept_warnings":false}')[0],422)
        for _ in range(2):
            status,job=send('POST',url+'/confirm',file('confirm.json'))
            self.assertEqual((status,len(job.saved_ids),job.revision),(200,2,5))
    def test_exclude(self):
        m=Demo()
        j=Job.model_validate_json(file('review.json'));m.job=j
        self.d.orders[1].decision='exclude'
        path=BASE+'/imports/'+j.id
        m.dispatch('PUT',path+'/draft',Update(revision=3,draft=self.d).model_dump_json())
        status,j=m.dispatch('POST',path+'/confirm',file('confirm.json'))
        self.assertEqual((status,len(j.saved_ids)),(200,1))
    def test_classification(self):
        for text,expected in [('DKV5 KOITO','DKV_KOITO'),('DDV DE52249','DDV'),('DKV5 KOITO DKV1 DENSO','UNKNOWN'),('','UNKNOWN')]:
            self.assertEqual(classify([{'text':text}]),expected)
    def test_loopback(self):
        Handler.api=Demo()
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            s=threading.Thread(target=server.serve_forever,daemon=True);s.start()
            try:
                c=http.client.HTTPConnection(*server.server_address,timeout=4)
                def call(verb,path,data=None,mime='application/json'):
                    c.request(verb,BASE+path,data,{'Host':'127.0.0.1:8765','Content-Type':mime})
                    res=c.getresponse();buf=res.read()
                    return res.status,(buf if res.getheader('Content-Type')=='application/pdf' else json.loads(buf))
                self.assertFalse(call('GET','/settings')[1]['external_processing'])
                _,j=call('POST','/imports',SAMPLE.read_bytes(),'application/pdf')
                p='/imports/'+j['id']
                self.assertEqual(call('GET',p+'/source')[1],SAMPLE.read_bytes())
                self.assertEqual(call('POST',p+'/recognize',file('start.json'))[0],202)
                Handler.api.ready_at=0
                self.assertEqual(call('GET',p)[1]['status'],'review')
                self.assertEqual(call('PUT',p+'/draft',file('update.json'))[0],200)
                self.assertEqual(call('POST',p+'/confirm',file('confirm.json'))[1]['status'],'confirmed')
                c.close()
            finally:
                server.shutdown();s.join()
if __name__=='__main__':unittest.main()
