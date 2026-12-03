import json

from demo import load_sample
from tests import ClassroomTest, crossed, trial


class ProofTests(ClassroomTest):
    def get_edition(self, edition_id):
        return self.call('staff', 'GET', f'/editions/{edition_id}')

    def test_freeze_named_trials(self):
        proof = crossed()
        proof['trials'][0].reverse()
        proof['trials'].reverse()
        frozen = self.freeze(proof)
        actual = self.get_edition(frozen['edition_id'])
        expected = [trial('left', 'right'), trial('right', 'left')]
        self.assertEqual(frozen, actual)
        self.assertEqual(actual['trials'], expected)
        self.assertEqual(actual['frame'], {'name': '周末角框', 'edge_mm': 12})
        self.assertEqual([item['mm'] for item in actual['strips']['A']['options']], [5, 6])
        self.assertEqual([item['mm'] for item in actual['strips']['B']['options']], [6, 5])
        evidence = {'case_id': 'v1', 'input': proof, 'expected': expected, 'actual': frozen['trials'],
                    'downstream_expected': expected, 'downstream_actual': actual['trials'],
                    'code_paths': ['proof/trials.py', 'proof/snapshots.py', 'proof/editions.py'],
                    'oracle': 'Each input trial has exactly one A and one B endpoint; writing A first gives the two listed pairs.'}
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True))

    def test_same_category_retains_named_options(self):
        frozen = self.freeze(crossed(same_category=True))
        options = self.get_edition(frozen['edition_id'])['strips']['A']['options']
        self.assertEqual([(item['id'], item['category'], item['mm']) for item in options],
                         [('left', 'ordinary', 5), ('right', 'ordinary', 6)])
        self.assertEqual(frozen['trials'], [trial('left', 'right'), trial('right', 'left')])

    def test_empty_relation_can_freeze(self):
        proof = load_sample()
        proof['trials'] = []
        frozen = self.freeze(proof)
        self.assertEqual(self.get_edition(frozen['edition_id'])['trials'], [])
        self.assertEqual(self.count('staff', 'editions'), 1)

    def test_new_version_does_not_replace_old_measurements(self):
        old = self.freeze()
        changed = load_sample()
        changed['strips']['A']['options'][0]['mm'] = 7
        changed['trials'].pop(0)
        new = self.freeze(changed)
        self.assertNotEqual(new['edition_id'], old['edition_id'])
        self.assertEqual(self.get_edition(new['edition_id'])['strips']['A']['options'][0]['mm'], 7)
        self.assertEqual(self.get_edition(old['edition_id']), old)
        self.assertEqual(self.count('staff', 'editions'), 2)

    def test_invalid_pair_reference(self):
        old = self.freeze()
        invalid = load_sample()
        invalid['trials'].append(trial('right', 'absent'))
        self.freeze(invalid, status=400, error='invalid_trials')
        self.assertEqual(self.get_edition(old['edition_id']), old)
        self.assertEqual(self.count('staff', 'editions'), 1)

    def test_wrong_desk_in_trial(self):
        invalid = load_sample()
        invalid['trials'][0][1]['desk'] = 'A'
        self.freeze(invalid, status=400, error='invalid_trials')
        self.assertEqual(self.count('staff', 'editions'), 0)

    def test_invalid_dimensions(self):
        for value in (None, True, 0, -1, 5.0, '5'):
            with self.subTest(value=value):
                proof = load_sample()
                proof['frame']['edge_mm'] = value
                self.freeze(proof, status=400, error='invalid_dimensions')
        proof = load_sample()
        proof['strips']['A']['width_mm'] = False
        self.freeze(proof, status=400, error='invalid_dimensions')
        proof = load_sample()
        proof['strips']['A']['options'][0]['mm'] = 10
        self.freeze(proof, status=400, error='invalid_dimensions')
        proof['strips']['A']['options'][0].pop('mm')
        self.freeze(proof, status=400, error='invalid_input')
        self.assertEqual(self.count('staff', 'editions'), 0)
