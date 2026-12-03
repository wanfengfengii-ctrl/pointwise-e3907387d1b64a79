from copy import deepcopy

from demo import load_sample
from issue.packages import decode_desk_copy
from issue.server import initialize_staff
from press.receipts import make_press_ticket
from press.server import initialize_desk
from service import seal_envelope
from tests import ClassroomTest


class FinishTests(ClassroomTest):
    def setUp(self):
        super().setUp()
        self.edition = self.prepare()
        self.order = self.issue()

    def assert_originals(self, finished, tickets):
        self.assertEqual(finished['status'], 'finished')
        self.assertEqual(finished['order_id'], self.order['order_id'])
        self.assertEqual(finished['edition_id'], self.edition['edition_id'])
        self.assertEqual(finished['tickets'], tickets)
        self.assertEqual(finished['placements'], {desk: ticket['body'] for desk, ticket in tickets.items()})
        self.assertEqual({desk: placed['option']['mm'] for desk, placed in finished['placements'].items()},
                         {'A': 6, 'B': 5})

    def test_finish_after_out_of_order_tickets(self):
        tickets = self.offline_tickets(self.order)
        waiting = self.finish(self.order, [tickets['B']])
        self.assertEqual(waiting, {'status': 'pending', 'order_id': self.order['order_id'], 'missing': ['A'],
                                   'received': {'B': tickets['B']['body']['placement_id']}})
        self.assertEqual(self.count('staff', 'finished_frames'), 0)
        self.start('staff')
        self.assertEqual(self.finish(self.order, []), waiting)
        finished = self.finish(self.order, [tickets['A']])
        self.assert_originals(finished, tickets)
        self.start('staff')
        self.assertEqual(self.finish_read(finished['frame_id']), finished)
        self.assertEqual(self.count('staff', 'finished_frames'), 1)

    def test_duplicate_ticket_does_not_fill_another_desk(self):
        tickets = self.offline_tickets(self.order)
        first = self.finish(self.order, [tickets['B']])
        self.assertEqual(self.finish(self.order, [tickets['B'], tickets['B']]), first)
        self.assertEqual(first['missing'], ['A'])
        self.assertEqual(self.count('staff', 'received_tickets'), 1)
        self.assertEqual(self.count('staff', 'finished_frames'), 0)
        self.assert_originals(self.finish(self.order, [tickets['A']]), tickets)

    def test_wrong_origin_cannot_replace_or_fill_a_ticket(self):
        other = self.issue('another')
        tickets = self.offline_tickets(self.order)
        other_tickets = self.offline_tickets(other)
        self.finish(self.order, [tickets['A'], other_tickets['B']], status=409, error='ticket_origin_mismatch')
        self.assertEqual(self.count('staff', 'received_tickets'), 0)
        waiting = self.finish(self.order, [tickets['B']])
        self.finish(self.order, [other_tickets['A']], status=409, error='ticket_origin_mismatch')
        wrong_desk_body = deepcopy(tickets['A']['body'])
        wrong_desk_body['desk'] = 'B'
        wrong_desk_body['placement_id'] = tickets['B']['body']['placement_id']
        wrong_desk = seal_envelope('press-ticket', wrong_desk_body)
        self.finish(self.order, [wrong_desk], status=409, error='ticket_origin_mismatch')
        self.assertEqual(self.finish(self.order, []), waiting)
        self.assertEqual(self.count('staff', 'received_tickets'), 1)
        self.assert_originals(self.finish(self.order, [tickets['A']]), tickets)

    def test_both_at_once_in_reverse_order(self):
        tickets = self.offline_tickets(self.order)
        self.assert_originals(self.finish(self.order, [tickets['B'], tickets['A']]), tickets)
        self.assertEqual(self.count('staff', 'received_tickets'), 2)
        self.assertEqual(self.count('staff', 'finished_frames'), 1)

    def test_incompatible_actual_pair_is_received_but_not_finished(self):
        self.offline_intake(self.order)
        self.start('A')
        actual_a = self.press('A', self.order, 'right')
        self.stop('A')
        # Exercise inspection with an origin-matching report of a physically possible but incompatible press.
        copy_b = decode_desk_copy(self.order['copies']['B'])
        incompatible_b = make_press_ticket(copy_b, 'reported-b', copy_b.strip.find('left')).to_envelope()
        self.start('staff')
        self.assertEqual(self.finish(self.order, [incompatible_b])['missing'], ['A'])
        self.finish(self.order, [actual_a], status=409, error='incompatible_pair')
        self.assertEqual(self.count('staff', 'received_tickets'), 2)
        self.assertEqual(self.count('staff', 'finished_frames'), 0)
        self.start('staff')
        self.finish(self.order, [], status=409, error='incompatible_pair')

    def test_finished_frame_replay_keeps_originals(self):
        tickets = self.offline_tickets(self.order)
        original = self.finish(self.order, [tickets['B'], tickets['A']])
        self.assertEqual(self.finish(self.order, [tickets['A'], tickets['B']]), original)
        copy_a = decode_desk_copy(self.order['copies']['A'])
        conflict = make_press_ticket(copy_a, 'conflict', copy_a.strip.find('left')).to_envelope()
        self.finish(self.order, [conflict], status=409, error='ticket_conflict')
        self.assertEqual(self.finish_read(original['frame_id']), original)
        self.assertEqual(self.count('staff', 'finished_frames'), 1)

    def test_unknown_frame(self):
        self.finish_read('frame-unknown', status=404, error='frame_not_found')

    def test_repeat_initialization_preserves_classroom(self):
        added = load_sample()
        added['frame']['name'] = '教师新录入画框'
        added['strips']['A']['options'][0]['mm'] = 8
        edition_two = self.prepare(added, exercise='extra')
        self.issue('extra-request', exercise='extra')
        tickets = self.offline_tickets(self.order)
        finished = self.finish(self.order, [tickets['B'], tickets['A']])
        self.stop('staff')
        for _ in range(2):
            initialize_staff(self.paths['staff'])
            for desk in ('A', 'B'):
                initialize_desk(self.paths[desk], desk)
        self.start('staff')
        self.assertEqual(self.issue(), self.order)
        self.assertEqual(self.finish_read(finished['frame_id']), finished)
        self.assertEqual(self.call('staff', 'GET', f'/editions/{edition_two["edition_id"]}'), edition_two)
        self.assertEqual(self.call('staff', 'GET', '/exercises/extra')['edition_id'], edition_two['edition_id'])
        self.assertEqual(self.call('staff', 'GET', '/sessions/weekend')['desks'], {'A': '甲桌', 'B': '乙桌'})
        for table, expected in (('editions', 2), ('sessions', 1), ('desk_assignments', 1), ('exercises', 2),
                                ('issued_orders', 2), ('received_tickets', 2), ('finished_frames', 1)):
            self.assertEqual(self.count('staff', table), expected)
        self.stop('staff')
        for desk in ('A', 'B'):
            self.start(desk)
            self.assertEqual(self.press(desk, self.order), tickets[desk])
            self.assertEqual(self.options(desk, self.order)['placement'], tickets[desk]['body'])
            self.assertEqual(self.count(desk, 'desk_intakes'), 1)
            self.assertEqual(self.count(desk, 'placements'), 1)
            self.stop(desk)
