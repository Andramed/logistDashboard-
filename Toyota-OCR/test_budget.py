"""Verificări de rutare și plafonare. Folosim un registru temporar și un transport simulat."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest,os,io,json,sqlite3
from budget import Ledger, Policy
from domain import check_evidence
from routing import MODELS,plan
from mock_server import Demo,BASE,Handler,HTTPServer
import http.client,threading
from budget_panel import panel
from export import fake,header_test
from pilot import recognize_sample,request_body,SAMPLE

class Routing(unittest.TestCase):
    def setUp(self):
        self.x=header_test()
        self.o=self.x.orders[0]

    def choice(self):
        return plan(self.x).items[0]

    def test_local(self):
        self.o.actions=[]
        self.o.header_codes=[]
        self.o.truck=self.o.route.model_copy(update=dict(raw='LTM 012',value='LTM012',source='printed'))
        self.o.route.source='printed'
        d=self.choice()
        self.assertEqual((d.tier,d.model,d.max_output_tokens),('local',None,0))

    def test_simple_complex_illegible(self):
        self.assertEqual(self.choice().tier,'mini')
        self.o.actions[0].time.quality='uncertain'
        self.assertEqual(self.choice().tier,'full')
        self.o.actions[0].time.quality='illegible'
        self.assertEqual(self.choice().tier,'review')

    def test_suppressed_body_never_upgrades(self):
        a=self.o.actions[0].model_copy(deep=True)
        a.origin='body'
        a.time.quality='illegible'
        self.o.actions.append(a)
        self.assertEqual(self.choice().tier,'mini')

    def test_clear_schedule(self):
        a=self.o.actions[0]
        a.kind='start'
        b=a.model_copy(deep=True)
        b.kind='other'
        self.o.actions.append(b)
        self.assertEqual(self.choice().tier,'mini')
        b.kind='trailer_swap'
        self.assertEqual(self.choice().tier,'full')

    def test_two_gef_roles_vs_conflict(self):
        a=self.o.header_codes[1].model_copy(deep=True)
        a.reading.raw=a.reading.value='A000'
        a.label='GEF 2'
        self.o.header_codes[2]=a
        self.assertEqual(self.choice().tier,'mini')
        a.label='GEF 1'
        self.assertEqual(self.choice().tier,'full')

    def test_shared_and_unassigned(self):
        x=fake()
        check_evidence(x,2)
        r=plan(x)
        self.assertEqual([d.tier for d in r.items],['full','review'])
        self.assertEqual(r.items[0].order_indices,[0,1])
        self.assertFalse(r.external_call)

    def test_overlapping_pages(self):
        x=fake()
        x.orders[0].pages=[1,2]
        x.orders[1].pages=[3,4]
        x.orders.append(x.orders[0].model_copy(update=dict(pages=[2,3])))
        self.assertEqual([i.pages for i in plan(x).items],[[1,2,3,4]])

    def test_allowlist(self):
        self.assertEqual({m.name for m in MODELS.values()},
            {'gpt-5.4-mini-2026-03-17','gpt-5.4-2026-03-05'})
        for tier,m in MODELS.items():
            body=request_body(SAMPLE.read_bytes(),tier)
            self.assertEqual((body['model'],body['max_output_tokens']),(m.name,m.max_output))
            with self.assertRaisesRegex(ValueError,'DEMO_ONLY'):
                request_body(b'%PDF-other',tier)

class Limits(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now=datetime(2026,12,15,12,tzinfo=timezone.utc)
        self.path=Path(tmp.name)/'tests.sqlite3'
        self.b=Ledger(self.path,clock=lambda:self.now)

    def pools(self):
        return self.b.report().pools

    def test_initial(self):
        self.assertEqual([(p.daily_quota,p.local_cap) for p in self.pools()],[(2500000,2000000),(250000,200000)])
        self.assertEqual(self.b.report().reset_at,'2026-12-16T00:00:00Z')
        self.assertFalse(self.b.report().provider_verified)

    def test_margin_reconciliation_persistence(self):
        rid=self.b.reserve('mini',1001)
        self.assertEqual(self.pools()[0].reserved,5052)
        self.b.settle(rid,{'usage':{'input_tokens':1001,'output_tokens':200,'total_tokens':1201,
                                    'output_tokens_details':{'reasoning_tokens':100}}})
        other=Ledger(self.path,clock=lambda:self.now)
        p,q=other.report().pools
        self.assertEqual((p.reserved,p.input_tokens,p.output_tokens,p.available,q.available),
                         (0,1001,200,1998799,200000))
        with self.assertRaisesRegex(ValueError,'ALREADY_SETTLED'):
            self.b.settle(rid,{'usage':{'input_tokens':1001,'output_tokens':200}})

    def test_external_usage(self):
        for amount in (160000,160000,130000):
            self.b.external('advanced',amount)
        p=self.pools()[1]
        self.assertEqual((p.other_usage,p.state,p.available),(160000,'warning',40000))
        self.b.external('advanced',220000)
        with self.assertRaisesRegex(ValueError,'DAILY_LIMIT'):
            self.b.precheck('full')
        self.b.precheck('mini')

    def test_utc(self):
        self.b.reserve('mini',40)
        self.b.external('advanced',555)
        self.now=self.now.replace(hour=23,minute=59)
        with self.assertRaisesRegex(ValueError,'UTC_RESET_NEAR'):
            self.b.precheck('mini')
        self.now+=timedelta(minutes=1)
        self.assertEqual([p.available for p in self.pools()],[2000000,200000])

    def test_slow_call(self):
        rid=self.b.reserve('mini',400)
        self.now+=timedelta(days=1)
        self.b.settle(rid,{'usage':{'input_tokens':400,'output_tokens':10}})
        self.assertEqual(self.pools()[0].reserved,410)

    def test_atomic(self):
        self.b.external('advanced',200000-9050)
        def reserve(_):
            try:
                self.b.reserve('full',1000)
                return 'OK'
            except ValueError as e:
                return str(e)
        with ThreadPoolExecutor(max_workers=4) as threads:
            results=list(threads.map(reserve,range(4)))
        self.assertEqual(results.count('OK'),1)
        self.assertEqual(results.count('DAILY_LIMIT'),3)
        self.assertEqual(self.pools()[1].available,0)

    def test_per_request(self):
        with self.assertRaisesRegex(ValueError,'REQUEST_LIMIT'):
            self.b.reserve('full',20000)
        for count in (True,0,'10',-1,None):
            with self.assertRaisesRegex(ValueError,'INVALID_INPUT_COUNT'):
                self.b.reserve('mini',count)
        self.assertEqual(self.pools()[1].reserved,0)

    def test_unknown_stays_reserved(self):
        rid=self.b.reserve('full',1000)
        for obj in ({},None,{'usage':{'input_tokens':3,'output_tokens':-1}},
                    {'usage':{'input_tokens':3,'output_tokens':0,'total_tokens':90}}):
            with self.assertRaisesRegex(ValueError,'USAGE_UNKNOWN'):
                self.b.settle(rid,obj)
        self.assertEqual(self.pools()[1].reserved,9050)

    def test_local_http(self):
        m=Demo(self.b)
        self.assertEqual(m.dispatch('GET',BASE+'/budget',bytes())[1].pools[0].local_cap,2000000)
        code,job=m.dispatch('POST',BASE+'/imports',SAMPLE.read_bytes(),'application/pdf')
        self.assertEqual(code,201)
        code,p=m.dispatch('GET',BASE+'/imports/'+job.id+'/plan',bytes())
        self.assertEqual((code,p.items[0].tier,p.external_call),(200,'full',False))
        self.assertEqual(job.status,'uploaded')

    def test_dashboard(self):
        self.b.external('advanced',165000)
        with patch.object(Handler,'api',Demo(self.b)), HTTPServer(('127.0.0.1',0),Handler) as server:
            server.timeout=4
            thread=threading.Thread(target=server.handle_request,daemon=True)
            thread.start()
            c=http.client.HTTPConnection(*server.server_address,timeout=4)
            try:
                c.request('GET','/',headers={'Host':'127.0.0.1:8765'})
                r=c.getresponse()
                self.assertEqual(r.status,200)
                self.assertTrue(r.getheader('Content-Type').startswith('text/html'))
                html=r.read().decode()
                for text in ('GPT-5.4 mini','GPT-5.4','35.000','Buget redus','2.000.000','Estimare locală'):
                    self.assertIn(text,html)
                self.assertNotIn('<script',html)
                self.assertNotIn('https://',html)
            finally:
                c.close()
                thread.join(5)
        self.assertIn('Buget indisponibil',panel(None).decode())

    def invoke(self,replies,x=None):
        def send(req,timeout):
            self.requests.append(req)
            ans=replies.pop(0)
            if isinstance(ans,Exception):raise ans
            return io.StringIO(json.dumps(ans))
        self.requests=[]
        with patch.dict(os.environ,{'OPENAI_API_KEY':'fake','OPENAI_PROJECT_ID':'mock'}),\
             patch('pilot.sample_result',return_value=x or fake()),patch('pilot.build_opener') as op:
            op.return_value.open.side_effect=send
            return recognize_sample(True,ledger=self.b)

    def count(self,n):
        return {'object':'response.input_tokens','input_tokens':n}

    def test_stop_before_generating(self):
        self.b.external('advanced',191000)
        with self.assertRaisesRegex(ValueError,'DAILY_LIMIT'):
            self.invoke([self.count(1000)])
        self.assertEqual(len(self.requests),1)
        self.assertTrue(self.requests[0].full_url.endswith('/input_tokens'))
        self.assertEqual(self.pools()[1].reserved,0)

    def test_count_fail_closed(self):
        with self.assertRaisesRegex(ValueError,'INVALID_INPUT_COUNT'):
            self.invoke([{}])
        self.assertEqual(len(self.requests),1)
        self.assertEqual(self.pools()[1].reserved,0)

    def test_disabled_no_request(self):
        self.b.policy=Policy(profile='off',toyota_percent=80,max_request_tokens=24000)
        with self.assertRaisesRegex(ValueError,'DAILY_LIMIT'):
            self.invoke([])
        self.assertFalse(self.requests)

    def test_ledger_failure_no_network(self):
        self.b.path=self.path.parent
        with self.assertRaises(sqlite3.Error):
            self.invoke([])
        self.assertFalse(self.requests)

    def test_timeout_no_retry(self):
        with self.assertRaisesRegex(ValueError,'CHECK_USAGE_BEFORE_RETRY'):
            self.invoke([self.count(2000),TimeoutError()])
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.pools()[1].reserved,10100)

    def test_invalid_result_still_counted(self):
        with self.assertRaisesRegex(ValueError,'INCOMPLETE'):
            self.invoke([self.count(2000),{'status':'incomplete','usage':{'input_tokens':2000,'output_tokens':30}}])
        self.assertEqual(self.pools()[1].available,197970)

    def test_mini_count_and_generation(self):
        x=header_test()
        response={'status':'completed','usage':{'input_tokens':2222,'output_tokens':133},
                'output':[{'type':'message','content':[{'type':'output_text','text':x.model_dump_json()}]}]}
        _,usage=self.invoke([self.count(2222),response],x)
        count,run=[json.loads(r.data) for r in self.requests]
        self.assertNotIn('max_output_tokens',count)
        self.assertEqual({k:v for k,v in run.items() if k not in ('max_output_tokens','store')},count)
        self.assertEqual((run['model'],run['max_output_tokens']),(MODELS['mini'].name,4000))
        self.assertEqual((usage.group,usage.total_tokens),('standard',2355))
        self.assertEqual([p.available for p in self.pools()],[1997645,200000])

if __name__=='__main__':unittest.main()
