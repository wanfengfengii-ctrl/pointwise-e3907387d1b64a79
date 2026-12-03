import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from issue.server import serve_staff
from press.server import serve_desk


REQUIREMENTS = {'A': ['ordinary', 'reinforced'], 'B': ['standard']}


def load_sample():
    sample = Path(__file__).resolve().parent / 'sample' / 'proof.json'
    return json.loads(sample.read_text(encoding='utf-8'))


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def request(self, method, path, value=None):
        connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            if value is None:
                connection.request(method, path)
            else:
                connection.request(method, path, json.dumps(value), {'Content-Type': 'application/json'})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.close()


def _call(running, method, path, value=None, status=200):
    actual, result = running.request(method, path, value)
    if actual != status:
        raise RuntimeError(f'{method} {path} returned {actual}, expected {status}: {result}')
    return result


def _expect(actual, expected):
    if actual != expected:
        raise RuntimeError(f'Expected {expected!r}, got {actual!r}')


def run_demo(root):
    paths = {name: root / f'{name}.sqlite' for name in ('staff', 'A', 'B')}
    proof_input = load_sample()
    with RunningServer(serve_staff(paths['staff'], 0)) as staff:
        edition = _call(staff, 'POST', '/editions', proof_input)
        _call(staff, 'POST', '/sessions', {'session_id': 'weekend', 'name': '周末课堂'})
        _call(staff, 'POST', '/sessions/weekend/desks', {'A': '甲桌', 'B': '乙桌'})
        _call(staff, 'POST', '/sessions/weekend/exercises',
              {'exercise_id': 'corner', 'edition_id': edition['edition_id'], 'requirements': REQUIREMENTS})
        order = _call(staff, 'POST', '/orders', {'request_id': 'teacher-1', 'exercise_id': 'corner'})

    order_id = order['order_id']
    for desk in ('A', 'B'):
        with RunningServer(serve_desk(paths[desk], desk)) as workbench:
            _call(workbench, 'POST', '/intakes', {'desk': desk, 'copy': order['copies'][desk]})

    choices = {}
    tickets = {}
    for desk in ('A', 'B'):
        with RunningServer(serve_desk(paths[desk], desk)) as workbench:
            view = _call(workbench, 'GET', f'/options/{order_id}')
            choices[desk] = [option['id'] for option in view['options']]
            if desk == 'B':
                denied = _call(workbench, 'POST', '/placements',
                               {'order_id': order_id, 'option_id': 'left', 'submission_id': 'try-left'}, 403)
                _expect(denied['error'], 'choice_not_authorized')
                _expect(_call(workbench, 'GET', f'/options/{order_id}')['placement'], None)
            tickets[desk] = _call(workbench, 'POST', '/placements',
                                  {'order_id': order_id, 'option_id': 'right', 'submission_id': f'press-{desk}'})

    with RunningServer(serve_staff(paths['staff'], 0)) as staff:
        pending = _call(staff, 'POST', '/finish', {'order_id': order_id, 'tickets': [tickets['B']]})
        complete = _call(staff, 'POST', '/finish', {'order_id': order_id, 'tickets': [tickets['A']]})
        original = _call(staff, 'GET', f'/finished/{complete["frame_id"]}')

    expected_choices = {'A': ['left', 'right'], 'B': ['right']}
    expected = {'missing_first': ['A'], 'status': 'finished', 'actual_mm': {'A': 6, 'B': 5}}
    downstream = {'missing_first': pending['missing'], 'status': original['status'],
                  'actual_mm': {desk: item['option']['mm'] for desk, item in original['placements'].items()}}
    _expect(choices, expected_choices)
    _expect(downstream, expected)
    _expect(original, complete)
    _expect(original['tickets'], tickets)
    _expect(original['edition_id'], edition['edition_id'])
    _expect(original['order_id'], order_id)
    _expect({desk: body['option']['id'] for desk, body in original['placements'].items()},
            {'A': 'right', 'B': 'right'})
    print(json.dumps({'order_id': order_id, 'choices': choices, 'pending': pending,
                      'finished': original}, ensure_ascii=False, sort_keys=True))
    evidence = {'case_id': 'v8', 'input': {'trials': proof_input['trials'], 'requirements': REQUIREMENTS,
                                          'submissions': {'A': 'right', 'B': 'right'}, 'arrival': ['B', 'A']},
                'expected': expected_choices, 'actual': choices,
                'downstream_expected': expected, 'downstream_actual': downstream,
                'code_paths': ['issue/eligibility.py', 'press/placement.py', 'finish/acceptance.py', 'finish/history.py'],
                'oracle': '甲两类各有一项，乙右是唯一共同伙伴。按样例实测，甲右 6 mm，乙右 5 mm。乙先交则只欠甲。'}
    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True))


def main():
    with TemporaryDirectory(prefix='classroom-demo-') as directory:
        run_demo(Path(directory))


if __name__ == '__main__':
    main()
