import unittest
from domain import Update, check_evidence, draft_of, issues_for
from export import toyota_demo, header_test
from mock_server import Demo, BASE
from pilot import make_review, new_job, HERE
from toyota_rules import operations, parts, line_code

class ToyotaTests(unittest.TestCase):
    def setUp(self):
        self.x=toyota_demo()
        self.j=make_review(new_job(),self.x)
        self.view=self.j.operations

    def test_company_and_fleet_number(self):
        self.assertEqual(parts('ltm 112'),('LTM','112'))
        self.assertEqual(parts('LTM-0112'),('LTM','0112'))
        self.assertEqual(parts('LTM Express'),(None,None))
        self.assertEqual(parts('LTM 1?2'),(None,None))
        self.assertEqual(self.view[2].fleet_number,'014')
        self.assertEqual(self.view[0].company,'LTM')

    def test_line_and_header(self):
        for v in ('DKV509','DDV104','CAP007'):
            self.assertEqual(line_code(v),v)
        self.assertEqual([o.line_number for o in self.view],['DKV509','DDV104','CAP007','DKV103'])
        d=draft_of(header_test())
        self.assertEqual(d.orders[0].truck,'LTM9000')
        self.assertEqual(d.orders[0].trailer,'0007')
        self.assertIsNone(d.orders[0].order_ref)

    def test_dostavka(self):
        s=self.view[0].stages[0]
        self.assertEqual((s.task,s.load_state,s.destination,s.destination_type),
                         ('dostavka','loaded','TMMF','delivery_point'))
        self.assertEqual(self.j.draft.orders[0].stops,[])
        x=header_test()
        self.assertEqual(operations(draft_of(x))[0].stages[0].load_state,'loaded')
        self.assertEqual(x.orders[0].actions[0].time_role,'eta')

    def test_zagruzka(self):
        s=self.view[1].stages[0]
        self.assertEqual((s.task,s.load_state,s.destination),('zagruzka','empty',None))
        a=self.x.orders[1].actions[0]
        a.note.raw=a.note.value='Zagruzka'
        a.kind='loading'
        self.assertEqual(operations(draft_of(self.x))[1].stages[0].load_state,'empty')

    def test_check(self):
        s=self.view[2].stages[0]
        self.assertTrue(s.needs_stage_check)
        self.assertEqual(s.load_state,'unknown')
        self.assertIsNone(s.destination)
        self.assertIsNone(self.j.draft.orders[2].actions[0].time)

    def test_multiple_gefs(self):
        self.assertEqual([v.number for v in self.view[1].trailers],['T02',None])
        self.assertEqual([v.number for v in self.view[3].trailers],['T04','T05'])
        self.assertEqual(self.j.draft.orders[3].trailer,'T04')
        self.assertEqual((self.view[3].current_trailer,self.view[3].next_trailer),('T04','T05'))
        self.j.draft.orders[3].decision='include'
        self.assertNotIn('TRAILER_CONFLICT',[i.code for i in issues_for(self.x,self.j.draft,1)])

    def test_combined(self):
        self.assertEqual(len(self.j.draft.orders),4)
        self.assertEqual([s.load_state for s in self.view[3].stages],['empty','loaded'])
        self.assertEqual(len(self.j.extraction.orders[3].actions),1)
        self.assertTrue(all(a.time is None for a in self.j.draft.orders[3].actions))

    def test_uncertain(self):
        a=self.x.orders[0].actions[0]
        a.note.quality='uncertain'
        self.assertEqual(operations(draft_of(self.x))[0].stages[0].load_state,'unknown')
        a.note.quality='clear';a.note.raw=a.note.value='Livrare la client';a.kind='delivery'
        self.assertIsNone(operations(draft_of(self.x))[0].stages[0].destination)

    def test_refresh_and_original(self):
        m=Demo();m.job=self.j
        draft=self.j.draft.model_copy(deep=True)
        draft.orders[0].truck='LTM987'
        draft.orders[0].actions[0].kind='check'
        payload=Update(draft=draft,revision=self.j.revision)
        status,j=m.dispatch('PUT',BASE+'/imports/'+self.j.id+'/draft',payload.model_dump_json())
        self.assertEqual(status,200)
        self.assertEqual(j.operations[0].fleet_number,'987')
        self.assertTrue(j.operations[0].stages[0].needs_stage_check)
        self.assertEqual(j.extraction.orders[0].truck.raw,'LTM 112')
        self.assertIsNone(j.operations[0].stages[0].destination)

if __name__=='__main__':unittest.main()
