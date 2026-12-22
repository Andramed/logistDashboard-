"""Reguli DKV pe date inventate. Nu încarcă documente de tură sau chei."""
import unittest

from domain import Reading, draft_of, issues_for
from export import header_test, r
from toyota_rules import operations


def ink(text, value=None):
    return Reading.model_validate(dict(r(text, 'handwritten'), value=value or text))


def loading_example():
    result = header_test()
    order = result.orders[0]
    order.route = ink('DKV1 03', 'DKV103')
    order.route.source = 'mixed'
    top = order.actions[0]
    top.origin = 'upper_left'
    top.kind = 'loading'
    top.note = ink('Загрузка')
    top.time = ink(None)
    top.time_role = 'unknown'
    first = order.stops[0]
    first.site = ink('Depozit Nord')
    first.time_from = ink('23³⁰', '23:30')
    first.time_to = ink(None)
    second = first.model_copy(deep=True)
    second.site = ink('Depozit Sud')
    second.time_from = ink('01:00')
    second.date = ink('2026-12-18')
    change = first.model_copy(deep=True)
    change.kind = 'driver_change'
    change.site = ink('Parcare A')
    change.time_from = ink('21:00')
    order.stops = [change, first, second, order.stops[1]]
    order.notes = [ink('Проверить пломбу')]
    return result


class DkvTests(unittest.TestCase):
    def setUp(self):
        self.x = loading_example()
        self.order = self.x.orders[0]
        self.first = self.order.stops[1]
        self.top = self.order.actions[0]

    def view(self):
        return operations(draft_of(self.x))[0]

    def codes(self, draft=None):
        d = draft or draft_of(self.x)
        d.orders[0].decision = 'include'
        return {v.code for v in issues_for(self.x, d, 1)}

    def test_first_loading_and_not_first_stop_or_earliest_clock(self):
        for line in ['DKV1 03', 'dkv 5 09', 'DKV-509']:
            with self.subTest(line=line):
                self.order.route.value = line
                before = self.x.model_dump_json()
                op = self.view()
                self.assertTrue(op.dkv_dispatch)
                self.assertFalse(op.stop_times_suppressed)
                self.assertEqual(len(op.stages), 1)
                stage = op.stages[0]
                self.assertEqual((stage.task, stage.load_state), ('zagruzka', 'empty'))
                self.assertEqual((stage.source_stop_index, stage.destination, stage.destination_type),
                                 (1, 'Depozit Nord', 'loading_point'))
                self.assertEqual((stage.date, stage.time, stage.time_role), ('2026-12-17', '23:30', 'arrival'))
                self.assertNotIn('DKV_LOADING_TIME', self.codes())
                self.assertNotIn('ACTION_REVIEW', self.codes())
                self.assertEqual(self.x.model_dump_json(), before)

    def test_never_fall_back_to_printed_later_or_upper_time_for_loading(self):
        self.top.time = ink('07:00')
        for source, quality, raw in [('printed', 'clear', '08:00'), ('unknown', 'clear', '08:00'),
                                     ('handwritten', 'uncertain', '08:?0'), ('mixed', 'illegible', None),
                                     ('handwritten', 'missing', None), ('handwritten', 'clear', '08:?0')]:
            with self.subTest(raw=raw, source=source, quality=quality):
                self.first.time_from = Reading(raw=raw, value='08:00' if raw else None, page=1 if raw else None,
                                               source=source, quality=quality)
                self.assertIsNone(self.view().stages[0].time)
                self.assertIn('DKV_LOADING_TIME', self.codes())
        self.order.stops = [self.order.stops[0], self.order.stops[-1]]
        stage = self.view().stages[0]
        self.assertIsNone(stage.time)
        self.assertIsNone(stage.destination)
        self.assertIsNone(stage.source_stop_index)
        self.assertIn('DKV_FIRST_LOADING', self.codes())

    def test_deadline_range_and_invalid_correction(self):
        self.first.time_from = ink('до 23³⁰', '23:30')
        self.first.time_to = Reading.model_validate(r('23:50'))
        stage = self.view().stages[0]
        self.assertEqual((stage.time_role, stage.time, stage.time_to), ('deadline', '23:30', None))
        self.first.time_from = ink('23:30')
        self.first.time_to = ink('00:30')
        self.assertIn('INTERVAL', self.codes())
        self.assertEqual(self.view().stages[0].time_to, '00:30')
        draft = draft_of(self.x)
        stop = draft.orders[0].stops[1]
        stop.time_from = '24:06'
        self.assertIn('TIME', self.codes(draft))
        self.assertIsNone(operations(draft)[0].stages[0].time)
        stop.time_from = '23:05'
        self.assertEqual(operations(draft)[0].stages[0].time, '23:05')
        self.assertEqual(self.first.time_from.value, '23:30')
        draft.orders[0].actions[0].kind = 'check'
        op = operations(draft)[0]
        self.assertTrue(op.stop_times_suppressed)
        self.assertIsNone(op.stages[0].destination)
        self.assertIsNone(op.stages[0].time)

    def test_delivery_arrival_only_from_handwritten_upper_instruction(self):
        self.top.note = ink('Доставка 04³⁰')
        self.top.time = ink('04³⁰', '04:30')
        for line in ('DKV103', 'DKV509'):
            self.order.route.value = line
            op = self.view()
            stage = op.stages[0]
            self.assertEqual((stage.task, stage.load_state, stage.destination, stage.destination_type),
                             ('dostavka', 'loaded', 'TMMF', 'delivery_point'))
            self.assertEqual((stage.date, stage.time, stage.time_role), (None, '04:30', 'arrival'))
            self.assertIsNone(stage.source_stop_index)
            self.assertTrue(op.stop_times_suppressed)
        self.top.note = ink('Dostavka до 04:30')
        self.assertEqual(self.view().stages[0].time_role, 'deadline')
        self.top.note = ink('Dostavca')
        for time in [ink(None), Reading.model_validate(r('14:00')), ink('04:3?', '04:30')]:
            self.top.time = time
            self.assertIsNone(self.view().stages[0].time)
            self.assertIn('DKV_DELIVERY_TIME', self.codes())
        self.top.time = ink('03:00')
        self.top.time_role = 'start'
        self.assertIsNone(self.view().stages[0].time)

    def test_raised_minutes_match_the_corresponding_time_only(self):
        self.top.time = ink('4³⁰', '04:30')
        self.top.time_role = 'arrival'
        for text, expected in [('Доставка до 4³⁰', 'deadline'), ('Dostavka până la 04.30', 'deadline'),
                               ('Dostavka ETA 04³⁰', 'eta'), ('Dostavka 4³⁰ до 06:30', 'arrival'),
                               ('Доставка 4³⁰ до парковки', 'arrival')]:
            with self.subTest(note=text):
                self.top.note = ink(text)
                stage = self.view().stages[0]
                self.assertEqual((stage.time_role, stage.time), (expected, '04:30'))

    def test_crossed_out_ink_and_bad_associations(self):
        for text in ('23:30 tăiat', '23:30 зачёркнуто', '2̶3̶:̶3̶0̶'):
            self.first.time_from = ink(text, '23:30')
            self.assertIsNone(self.view().stages[0].time)
        self.top.stop_index = 99
        self.assertIn('LINK', self.codes())
        self.top.note = ink('Доставка 04:30')
        self.top.time = ink('04:30')
        draft = draft_of(self.x)
        for role in ('start', 'check', 'unknown'):
            draft.orders[0].actions[0].time_role = role
            self.assertIsNone(operations(draft)[0].stages[0].time)
            self.assertIn('DKV_TIME_ROLE', self.codes(draft))

    def test_check_does_not_modify_lower_arrivals(self):
        self.top.note = ink('Check')
        self.first.time_to = Reading.model_validate(r('23:50'))
        draft = draft_of(self.x)
        self.assertIsNone(draft.orders[0].stops[1].arrival_role)
        self.assertEqual(draft.orders[0].stops[1].time_to, '23:50')
        self.assertIsNone(operations(draft)[0].stages[0].time)

    def test_remarks_are_separate_from_stages(self):
        extra = self.top.model_copy(deep=True)
        extra.note = ink('Смена водителя 20:00')
        extra.kind = 'other'
        extra.time = ink('20:00')
        self.order.actions.insert(0, extra)
        op = self.view()
        self.assertEqual([s.action_index for s in op.stages], [1])
        self.assertEqual(op.suppressed_action_indices, [0])
        notes = draft_of(self.x).orders[0].notes
        self.assertIn(extra.note.value, notes)
        self.assertIn('Проверить пломбу', notes)
        self.assertTrue(any(t.startswith('Schimb șofer') for t in notes))

    def test_other_lines_ambiguous_status_and_body_are_not_promoted(self):
        for route in ('DKV5', 'DKV1', 'DKV203', 'CAP123', 'DKV5?9', 'DDV104'):
            self.order.route.value = route
            self.assertFalse(self.view().dkv_dispatch)
            self.assertIsNone(self.view().stages[0].time)
            self.assertTrue(self.view().stop_times_suppressed)
        self.order.route.value = 'DKV509'
        self.order.route.quality = 'uncertain'
        self.assertFalse(self.view().dkv_dispatch)
        self.order.route.quality = 'clear'
        self.top.note.quality = 'uncertain'
        self.assertFalse(self.view().dkv_dispatch)
        self.top.note.quality = 'clear'
        for source in ('printed', 'unknown'):
            self.top.note.source = source
            self.assertFalse(self.view().dkv_dispatch)
        self.top.note = ink('Доставка')
        self.top.origin = 'body'
        self.assertEqual(self.view().stages, [])

    def test_two_orders_same_page_and_combined_status(self):
        self.order.actions[0].note = ink('Загрузка + Доставка')
        self.x.orders.append(header_test().orders[0])
        first, second = operations(draft_of(self.x))
        self.assertEqual([(s.task, s.time) for s in first.stages],
                         [('zagruzka', '23:30'), ('dostavka', None)])
        self.assertEqual([(s.time_role, s.time) for s in second.stages], [('eta', '00:30')])
        self.assertTrue(second.stop_times_suppressed)
