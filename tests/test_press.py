import json
from copy import deepcopy

from service import seal_envelope
from tests import ClassroomTest, crossed


class PressTests(ClassroomTest):
    def test_wrong_desk_copy(self):
        self.prepare()
        order = self.issue()
        self.start('A')
        self.intake('A', order, from_desk='B', status=400, error='wrong_desk')
        self.intake('A', order, target='B', status=400, error='wrong_desk')
        self.options('A', order, status=404, error='copy_not_received')
        self.press('A', order, status=404, error='copy_not_received')
        self.assertEqual(self.count('A', 'desk_intakes'), 0)
        self.assertEqual(self.count('A', 'placements'), 0)

    def test_copy_replay_and_conflict(self):
        self.prepare()
        order = self.issue()
        self.start('A')
        tampered = deepcopy(order['copies']['A'])
        tampered['body']['strip']['width_mm'] += 1
        self.call('A', 'POST', '/intakes', {'desk': 'A', 'copy': tampered},
                  status=400, error='invalid_copy')
        broken = deepcopy(order['copies']['A']['body'])
        broken['allowed'] = ['unknown']
        self.call('A', 'POST', '/intakes', {'desk': 'A', 'copy': seal_envelope('desk-copy', broken)},
                  status=400, error='invalid_copy')
        self.assertEqual(self.count('A', 'desk_intakes'), 0)
        original = self.intake('A', order)
        original_ticket = self.press('A', order)
        self.assertEqual(self.intake('A', order), original)
        conflict = deepcopy(order['copies']['A']['body'])
        conflict['allowed'] = ['left']
        self.call('A', 'POST', '/intakes', {'desk': 'A', 'copy': seal_envelope('desk-copy', conflict)},
                  status=409, error='copy_conflict')
        self.assertEqual(self.call('A', 'GET', f'/intakes/{order["order_id"]}'), original)
        self.assertEqual(self.options('A', order)['placement'], original_ticket['body'])
        self.assertEqual(self.count('A', 'desk_intakes'), 1)

    def test_offline_choice_and_direct_rejection(self):
        proof = crossed(same_category=True)
        self.prepare(proof, {'A': ['ordinary'], 'B': ['standard']})
        order = self.issue()
        self.offline_intake(order)
        self.start('A')
        self.assertEqual(set(self.live), {'A'})
        view = self.options('A', order)
        self.assertEqual(len(view['options']), 1)
        selected = view['options'][0]['id']
        excluded = ({'left', 'right'} - {selected}).pop()
        self.assertEqual({item['id'] for item in order['copies']['A']['body']['strip']['options']},
                         {'left', 'right'})
        self.press('A', order, excluded, 'attempt-a', status=403, error='choice_not_authorized')
        self.assertIsNone(self.options('A', order)['placement'])
        self.assertEqual(self.count('A', 'placements'), 0)
        a_ticket = self.press('A', order, selected, 'attempt-a')
        self.stop('A')
        self.start('B')
        self.assertEqual(set(self.live), {'B'})
        expected_b = {'left': 'right', 'right': 'left'}[selected]
        self.assertEqual([item['id'] for item in self.options('B', order)['options']], [expected_b])
        b_ticket = self.press('B', order, expected_b)
        self.stop('B')
        self.start('staff')
        final = self.finish(order, [a_ticket, b_ticket])
        self.assertEqual(final['tickets'], {'A': a_ticket, 'B': b_ticket})
        self.assertEqual(final['placements']['A']['option']['id'], selected)
        self.assertEqual(final['placements']['B']['option']['id'], expected_b)

    def test_same_category_direct_with_two_required_categories(self):
        edition = self.prepare()
        order = self.issue()
        self.offline_intake(order)
        self.start('B')
        self.assertEqual(set(self.live), {'B'})
        view = self.options('B', order)
        actual = [item['id'] for item in view['options']]
        self.assertEqual(actual, ['right'])
        refused = self.press('B', order, 'left', 'B1', status=403, error='choice_not_authorized')
        count_after_refusal = self.count('B', 'placements')
        self.assertEqual(count_after_refusal, 0)
        self.assertIsNone(self.options('B', order)['placement'])
        b_ticket = self.press('B', order, 'right', 'B2')
        self.stop('B')
        self.start('A')
        self.assertEqual(set(self.live), {'A'})
        a_ticket = self.press('A', order, 'right', 'A1')
        self.stop('A')
        self.start('staff')
        self.assertEqual(self.finish(order, [b_ticket])['missing'], ['A'])
        final = self.finish(order, [a_ticket])
        self.assertEqual(final['tickets'], {'A': a_ticket, 'B': b_ticket})
        placed = {desk: ticket['option']['id'] for desk, ticket in final['placements'].items()}
        downstream = {'direct_rejection': refused['error'], 'placements_after_rejection': count_after_refusal,
                      'accepted': placed}
        expected = {'direct_rejection': 'choice_not_authorized', 'placements_after_rejection': 0,
                    'accepted': {'A': 'right', 'B': 'right'}}
        self.assertEqual(downstream, expected)
        evidence = {'case_id': 'v6.same_category_direct', 'input': {'trials': edition['trials'],
                    'order_id': order['order_id'], 'B_first_attempt': 'left', 'B_next_attempt': 'right'},
                    'expected': ['right'], 'actual': actual, 'downstream_expected': expected,
                    'downstream_actual': downstream,
                    'code_paths': ['issue/eligibility.py', 'press/options.py', 'press/placement.py', 'finish/acceptance.py'],
                    'oracle': 'Both A categories are compulsory. B left pairs with A left only, so B left is barred before any work is recorded.'}
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, sort_keys=True))

    def test_actual_nonfirst_option_survives_to_acceptance(self):
        edition = self.freeze()
        self.register('weekday')
        for session, choice in (('weekend', 'left'), ('weekday', 'right')):
            with self.subTest(session=session):
                self.assign(edition['edition_id'], exercise=session, session=session)
                order = self.issue(session, exercise=session)
                self.offline_intake(order)
                self.start('A')
                view = self.options('A', order)
                self.assertEqual([item['id'] for item in view['options']], ['left', 'right'])
                a_ticket = self.press('A', order, choice)
                self.assertEqual(self.options('A', order)['placement'], a_ticket['body'])
                self.start('A')
                self.assertEqual(self.press('A', order, choice), a_ticket)
                self.assertEqual(a_ticket['body']['option']['id'], choice)
                self.stop('A')
                self.start('B')
                b_ticket = self.press('B', order)
                self.stop('B')
                self.start('staff')
                final = self.finish(order, [b_ticket, a_ticket])
                self.assertEqual(final['placements']['A']['option']['id'], choice)

    def test_restart_receipt_replay(self):
        self.prepare()
        order = self.issue()
        next_order = self.issue('teacher-2')
        self.offline_intake(order)
        self.start('A')
        original = self.press('A', order, 'right', 'original')
        self.start('A')
        self.intake('A', next_order)
        self.assertEqual(self.press('A', order, 'right', 'original'), original)
        self.press('A', order, 'left', 'original', status=409, error='submission_conflict')
        self.press('A', next_order, 'right', 'original', status=409, error='submission_conflict')
        self.assertIsNone(self.options('A', next_order)['placement'])
        self.assertEqual(self.options('A', order)['placement'], original['body'])
        self.assertEqual(self.count('A', 'placements'), 1)

    def test_second_submission_keeps_original_ticket(self):
        self.prepare()
        order = self.issue()
        self.offline_intake(order)
        self.start('A')
        original = self.press('A', order, submission='first')
        self.press('A', order, 'left', 'second', status=409, error='already_placed')
        self.assertEqual(self.press('A', order, submission='first'), original)
        self.assertEqual(self.count('A', 'placements'), 1)
