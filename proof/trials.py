from dataclasses import dataclass

from service import BusinessError, DESKS, fields, identifier


@dataclass(frozen=True)
class TrialRelation:
    pairs: frozenset[tuple[str, str]]

    def allows(self, left, right):
        return (left, right) in self.pairs

    def to_data(self):
        return [[{'desk': 'A', 'option_id': left}, {'desk': 'B', 'option_id': right}]
                for left, right in sorted(self.pairs)]


def validate_trials(value, strips):
    if not isinstance(value, list):
        raise BusinessError(400, 'invalid_trials', 'Trials must be an array of pairs')
    pairs = set()
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2:
            raise BusinessError(400, 'invalid_trials', 'Each trial must have two endpoints')
        by_desk = {}
        for endpoint in pair:
            item = fields(endpoint, 'desk', 'option_id')
            desk = item['desk']
            if desk not in DESKS or desk in by_desk:
                raise BusinessError(400, 'invalid_trials', 'Each trial needs one endpoint per desk')
            option_id = identifier(item['option_id'], 'trial option id')
            if strips[desk].find(option_id) is None:
                raise BusinessError(400, 'invalid_trials', 'Trial endpoint is absent from its desk')
            by_desk[desk] = option_id
        pairs.add((by_desk['A'], by_desk['B']))
    return TrialRelation(frozenset(pairs))
