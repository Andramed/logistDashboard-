"""Cazuri de regresie pentru regulile turei. Nicio cerere externă."""
import io
from tempfile import TemporaryDirectory
from datetime import datetime,timezone
from budget import Ledger
from pathlib import Path
import json
import os
import unittest
from unittest.mock import patch
from classify import classify
from domain import draft_of, issues_for, CodeDraft, Update, Job
from export import header_test, toyota_demo
from mock_server import Demo, BASE
from pilot import local_review, make_review, new_job, api_status, recognize_sample, HERE
from toyota_rules import operations, sync_trailer

class PriorityTests(unittest.TestCase):
    def setUp(self):
        self.x=header_test()
        self.d=draft_of(self.x)
        self.o=self.d.orders[0]
        self.o.decision='include'
        self.a=self.o.actions[0]
        self.o.actions.append(self.a.model_copy(update=dict(origin='body',note='Zagruzka',kind='zagruzka',
                                                time='06:00',date='2026-12-17',time_role='appointment')))
    def view(self):
        return operations(self.d)[0]
    def issues(self):
        return [i.code for i in issues_for(self.x,self.d,1)]

    def test_corner_priority(self):
        self.a.time='23:00'
        result=self.view()
        self.assertEqual([(s.task,s.time,s.date) for s in result.stages],[('dostavka','23:00',None)])
        self.assertEqual(result.suppressed_action_indices,[1])
        self.assertTrue(result.stop_times_suppressed)
        self.assertEqual(self.o.actions[1].time,'06:00')
        self.assertEqual(self.o.stops[0].time_from,'23:40')

    def test_check_without_time(self):
        op=operations(draft_of(toyota_demo()))[2]
        self.assertEqual(op.suppressed_action_indices,[1])
        self.assertTrue(op.stages[0].needs_stage_check)
        self.assertIsNone(op.stages[0].time)

    def test_time_or_info_only(self):
        for note,kind,tm in [('Pauză','other',None),('05:00','unknown','05:00'),(None,'unknown',None)]:
            self.a.kind,self.a.note,self.a.time=kind,note,tm
            op=self.view()
            self.assertEqual(op.priority_source,'corner')
            self.assertEqual([(s.time,s.load_state) for s in op.stages],[(tm,'unknown')])
            self.assertEqual(op.suppressed_action_indices,[1])

    def test_both_corners(self):
        self.a.kind='trailer_swap'
        self.a.time='03:00'
        self.a.time_to='04:00'
        self.o.actions.append(self.a.model_copy(update=dict(kind='unknown',time='12:30',time_to=None,time_role='deadline')))
        op=self.view()
        self.assertEqual([s.action_index for s in op.stages],[0,2])
        self.assertEqual(op.stages[0].time_to,'04:00')
        self.assertEqual(op.stages[1].time_role,'deadline')
        self.assertEqual(op.stages[1].task,'unknown')
        self.a.time_to='24:01'
        self.assertIn('TIME',self.issues())

    def test_action_date_guidance_keeps_the_draft_and_the_source_separate(self):
        for value in ('29.12.2026', '2026-02-29', '2026-1-02'):
            with self.subTest(value=value):
                self.a.date=value
                issue,=[i for i in issues_for(self.x,self.d,1) if i.code=='DATE']
                self.assertEqual((issue.path,issue.level),('/orders/0/actions/0/date','block'))
                self.assertIn('AAAA-LL-ZZ',issue.message)
                self.assertIn('2026-12-29',issue.message)
                self.assertEqual(self.a.date,value)
                self.assertEqual(self.x.orders[0].actions[0].date.quality,'missing')
        for value in (None,'2026-12-29','2028-02-29'):
            self.a.date=value
            self.assertNotIn('DATE',self.issues())

    def test_stop_and_interval_guidance_keeps_existing_validation(self):
        self.a.origin='body'
        self.a.time,self.a.time_to='4:30','25:00'
        stop=self.o.stops[0]
        stop.date,stop.time_from='29.12.2026','04.30'
        problems={i.path:i for i in issues_for(self.x,self.d,1) if i.code in ('DATE','TIME')}
        self.assertEqual(set(problems),{'/orders/0/'+p for p in
                         ('actions/0/time','actions/0/time_to','stops/0/date','stops/0/time_from')})
        for issue in problems.values():
            self.assertEqual(issue.level,'block')
            self.assertIn('2026-12-29' if issue.code=='DATE' else '04:30',issue.message)
        stop.date=None
        stop.time_from=self.a.time='04:30'
        self.a.time_to='05:15'
        self.assertNotIn('TIME',self.issues())
        issue,=[i for i in issues_for(self.x,self.d,1) if i.code=='DATE']
        self.assertEqual(issue.level,'review')

    def test_body_validation_restored_only_without_corner(self):
        self.o.actions[1].time='30:99'
        self.o.stops[0].date='2026-02-31'
        self.assertFalse({'TIME','DATE'} & set(self.issues()))
        self.a.origin='unknown'
        self.assertEqual(self.view().stages,[])
        self.assertEqual(self.view().priority_source,'review')
        self.assertFalse(self.view().stop_times_suppressed)
        self.assertTrue({'TIME','DATE','NO_CORNER'}<=set(self.issues()))

    def test_order_isolation(self):
        d=draft_of(toyota_demo())
        d.orders[0].actions[0].origin='body'
        v=operations(d)
        self.assertEqual(v[0].stages,[])
        self.assertEqual(v[1].stages[0].task,'zagruzka')

    def test_uncertain_time_and_body(self):
        self.x.orders[0].actions[0].time.quality='uncertain'
        self.assertIsNone(operations(draft_of(self.x))[0].stages[0].time)
        self.x.orders[0].actions[0].origin='body'
        self.assertEqual(operations(draft_of(self.x))[0].stages,[])

    def test_swap_headers_reversed(self):
        self.o.header_codes=[CodeDraft(label='GEF 2',reading='012'),CodeDraft(label='gef 1:',reading='003')]
        sync_trailer(self.o)
        self.assertEqual((self.view().current_trailer,self.view().next_trailer,self.o.trailer),('003','012','003'))
        self.assertNotIn('TRAILER_CONFLICT',self.issues())

    def test_only_next(self):
        self.o.header_codes=[CodeDraft(label='GEF2',reading='002')]
        sync_trailer(self.o)
        self.assertEqual((self.view().current_trailer,self.view().next_trailer,self.o.trailer),(None,'002',None))
        self.assertIn('UNASSIGNED',self.issues())

    def test_unnumbered_and_gefco(self):
        self.o.header_codes=[CodeDraft(label='GEF',reading='001'),CodeDraft(label='GEFCO',reading='7')]
        sync_trailer(self.o)
        v=self.view()
        self.assertEqual((v.current_trailer,v.next_trailer,v.tour_trailer,self.o.trailer),(None,None,'001','001'))

    def test_conflicting_current(self):
        self.o.header_codes.append(CodeDraft(label='GEF 1',reading='0072'))
        sync_trailer(self.o)
        self.assertIsNone(self.view().current_trailer)
        self.assertIn('TRAILER_CONFLICT',self.issues())

    def test_http_draft(self):
        m=Demo()
        m.job=make_review(new_job(),self.x)
        self.o.header_codes[1].reading='0009'
        self.o.header_codes[2].reading='0010'
        payload=Update(draft=self.d,revision=m.job.revision)
        status,j=m.dispatch('PUT',BASE+'/imports/'+m.job.id+'/draft',payload.model_dump_json())
        self.assertEqual(status,200)
        self.assertEqual(j.draft.orders[0].trailer,'0009')
        self.assertEqual(j.operations[0].next_trailer,'0010')
        self.assertEqual(j.extraction.orders[0].header_codes[1].reading.raw,'0007')
        self.assertEqual(j.operations[0].suppressed_action_indices,[1])

    def test_new_forms(self):
        samples={'DASI CEVA Lesquin Aerometallic':'DAS1_LESQUIN','CAP 10 TRADISA ONCD':'CAP10_TRADISA',
                 'DDP 30 Yusen / ONCD':'DDP30_ONCD','CAP 10':'UNKNOWN',
                 'DDP 30 Yusen ONCD CAP 10 TRADISA':'UNKNOWN'}
        for text,kind in samples.items():
            self.assertEqual(classify([dict(text=text)]),kind)
        pages=json.loads((HERE/'examples/index-second.json').read_bytes())
        self.assertEqual([p['template'] for p in pages],['DAS1_LESQUIN']+['CAP10_TRADISA']*4+['DDP30_ONCD']*3)
        self.assertEqual(sum(p['lines'] for p in pages),198)
        Job.model_validate_json((HERE/'examples/toyota-review.json').read_bytes())

    def test_confirmed_companies(self):
        for prefix,fleet in [('ZTM','001'),('TCL','041'),('RTS','012')]:
            self.o.truck=prefix+' '+fleet
            self.assertEqual((self.view().company,self.view().fleet_number),(prefix,fleet))
        self.o.truck='RTS 03 → RTS 87'
        self.assertIsNone(self.view().company)

    def test_cev_and_das(self):
        self.o.header_codes=[CodeDraft(label='CEV',reading='007'),CodeDraft(label='CEVA',reading='012')]
        self.o.route='DAS 01'
        sync_trailer(self.o)
        self.assertEqual((self.view().tour_trailer,self.o.trailer,self.view().line_number),('007','007','DAS01'))
        self.assertEqual(self.view().trailers[0].label,'CEV')
        self.assertIsNone(self.view().next_trailer)
        self.o.route='DDP 30 9'
        self.assertEqual(self.view().line_number,'DDP309')

    def test_do_is_deadline(self):
        action=self.x.orders[0].actions[0]
        action.note.value=action.note.raw='16/12 до 09:00'
        action.time.raw=action.time.value='09:00'
        action.kind='start'
        action.time_role='start'
        d=draft_of(self.x)
        stage=operations(d)[0].stages[0]
        self.assertEqual((stage.time_role,stage.task,stage.time),('deadline','unknown','09:00'))
        d.orders[0].decision='include'
        d.orders[0].actions[0].time_role='start'
        self.assertIn('DEADLINE',[i.code for i in issues_for(self.x,d,1)])

    def test_local_recompute(self):
        job=local_review(self.x.model_dump_json(),1)
        job.draft.orders[0].truck='RTS 009'
        job.operations[0].fleet_number='wrong'
        out=local_review(job.model_dump_json(),1)
        self.assertEqual(out.operations[0].fleet_number,'009')
        self.assertEqual(out.extraction,self.x)
        self.assertEqual((out.status,out.saved_ids,out.usage),('review',[],None))
        with self.assertRaisesRegex(ValueError,'INVALID_REVIEW'):
            local_review(job.model_dump_json(),3)

    def test_api_status_safe(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':'secret-value','OPENAI_PROJECT_ID':'private-id'}),patch('pilot.build_opener') as op:
            status=api_status()
            self.assertTrue(status['has_key'] and status['has_project'])
            self.assertNotIn('secret-value',str(status))
            self.assertNotIn('private-id',str(status))
            op.assert_not_called()

    def test_api_interactive_protection(self):
        with patch('pilot.sys.stdin',io.StringIO('')),patch('pilot.build_opener') as op:
            with self.assertRaisesRegex(ValueError,'COST_NOT_ACCEPTED'):recognize_sample(False,True)
            with self.assertRaisesRegex(ValueError,'INTERACTIVE_TERMINAL_REQUIRED'):recognize_sample(True,True)
            op.assert_not_called()

    def test_api_mock(self):
        x=toyota_demo()
        obj={'status':'completed','usage':{'input_tokens':7,'output_tokens':11},
             'output':[{'type':'message','content':[{'type':'output_text','text':x.model_dump_json()}]}]}
        with patch('pilot.read_hidden',side_effect=['project','example-key']),patch('pilot.build_opener') as op:
            op.return_value.open.return_value.__enter__.side_effect=[
                io.StringIO(json.dumps({'object':'response.input_tokens','input_tokens':7})),
                io.StringIO(json.dumps(obj))]
            with TemporaryDirectory() as tmp:
                book=Ledger(Path(tmp)/'test.sqlite',clock=lambda:datetime(2026,1,1,tzinfo=timezone.utc))
                self.assertEqual(recognize_sample(True,True,book)[0],x)
            request=op.return_value.open.call_args.args[0]
            self.assertNotIn(b'example-key',request.data)
            self.assertEqual(json.loads(request.data)['text']['format']['name'],'toyota_orders_v3')
            self.assertEqual(op.return_value.open.call_count,2)

if __name__=='__main__':unittest.main()
