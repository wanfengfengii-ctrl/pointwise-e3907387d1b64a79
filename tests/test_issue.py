import json
from itertools import product

from demo import REQUIREMENTS, load_sample
from tests import ClassroomTest, crossed, trial


class IssueTests(ClassroomTest):
    def test_issue_preserves_two_required_categories(self):
        edition = self.prepare()
        order = self.issue()
        grants = {desk: copy['body']['allowed'] for desk, copy in order['copies'].items()}
        expected = {'A': ['left', 'right'], 'B': ['right']}
        self.assertEqual(grants, expected)
        self.assertEqual(order['edition_id'], edition['edition_id'])
        for desk, copy in order['copies'].items():
            self.assertEqual(copy['body']['strip'], edition['strips'][desk])
            self.assertEqual(copy['seal'], order['receipt']['copy_ids'][desk])
        replay = self.issue()
        self.assertEqual(replay, order)
        self.assertEqual(self.count('staff', 'issued_orders'), 1)
        evidence = {'case_id': 'v3', 'input': {'trials': edition['trials'], 'requirements': REQUIREMENTS},
                    'expected': expected, 'actual': grants, 'downstream_expected': True,
                    'downstream_actual': replay == order,
                    'code_paths': ['issue/eligibility.py', 'issue/packages.py', 'issue/ledger.py'],
                    'oracle': 'A needs both categories and each has one item. Only B right partners both. A retry must return the same order.'}
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, sort_keys=True))

    def test_incompatible_required_categories(self):
        self.prepare(crossed())
        failed = self.issue(status=409, error='no_safe_choices')
        self.assertNotIn('receipt', failed)
        self.assertNotIn('copies', failed)
        self.call('staff', 'GET', '/orders/order-teacher-1', status=404, error='order_not_found')
        self.assertEqual(self.count('staff', 'issued_orders'), 0)
        compatible = self.prepare(exercise='other')
        self.assertEqual(self.issue(exercise='other')['edition_id'], compatible['edition_id'])

    def test_same_category_crossed_can_issue_safe_pair(self):
        self.prepare(crossed(same_category=True), {'A': ['ordinary'], 'B': ['standard']})
        order = self.issue()
        left = order['copies']['A']['body']['allowed']
        right = order['copies']['B']['body']['allowed']
        combinations = set(product(left, right))
        self.assertTrue(combinations)
        self.assertLessEqual(combinations, {('left', 'right'), ('right', 'left')})
        self.assertEqual(self.count('staff', 'issued_orders'), 1)

    def test_empty_trial_relation_cannot_issue(self):
        proof = load_sample()
        proof['trials'] = []
        self.prepare(proof)
        self.issue(status=409, error='no_safe_choices')
        self.assertEqual(self.count('staff', 'issued_orders'), 0)

    def test_admission_can_skip_first_candidate_of_a_required_category(self):
        proof = load_sample()
        proof['strips']['A']['options'].append({'id': 'middle', 'category': 'ordinary', 'mm': 7})
        proof['trials'] = [trial('left', 'left'), trial('middle', 'right'), trial('right', 'right')]
        self.prepare(proof)
        order = self.issue()
        self.assertEqual(order['copies']['A']['body']['allowed'], ['middle', 'right'])
        self.assertEqual(order['copies']['B']['body']['allowed'], ['right'])

    def test_invalid_requirements(self):
        edition_id = self.freeze()['edition_id']
        self.assign('edition-99', status=404, error='edition_not_found')
        self.assign(edition_id, {'A': [], 'B': ['standard']}, status=400, error='invalid_requirements')
        self.assign(edition_id, {'A': ['ordinary'], 'B': ['ordinary']}, status=400,
                    error='invalid_requirements')
        self.call('staff', 'POST', '/sessions', {'session_id': 'unset', 'name': '未分工场次'})
        self.assign(edition_id, session='unset', status=404, error='desks_not_registered')
        self.assertEqual(self.count('staff', 'exercises'), 0)

    def test_request_identity_survives_new_order_and_restart(self):
        edition = self.prepare()
        self.assign(edition['edition_id'], exercise='second-card')
        first = self.issue()
        second = self.issue('teacher-2')
        self.assertNotEqual(first['order_id'], second['order_id'])
        self.assertNotEqual(first['receipt']['receipt_id'], second['receipt']['receipt_id'])
        self.assertNotEqual(first['copies']['A']['seal'], second['copies']['A']['seal'])
        self.start('staff')
        self.assertEqual(self.issue(), first)
        self.assertEqual(self.issue('teacher-2'), second)
        self.issue(exercise='second-card', status=409, error='request_conflict')
        self.assertEqual(self.call('staff', 'GET', f'/orders/{first["order_id"]}'), first)
        self.assertEqual(self.count('staff', 'issued_orders'), 2)
