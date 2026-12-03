"""Two-site swap co-signing demonstration over real HTTP endpoints."""
import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import RunningServer, _call, _expect, load_sample
from issue.server import serve_staff
from press.server import serve_desk
from swaps.config import SwapConfig


HOST = '127.0.0.1'


def http_json(port, method, path, value=None):
    connection = HTTPConnection(HOST, port, timeout=5)
    try:
        if value is None:
            connection.request(method, path)
        else:
            connection.request(method, path, json.dumps(value),
                               {'Content-Type': 'application/json'})
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


class SwapSite:
    def __init__(self, root, site, peer, *, client_factory=None):
        self.site = site
        self.peer = peer
        self.path = root / f'{site}.sqlite'
        self.config = SwapConfig(site, peer, None)
        self.client_factory = client_factory
        self.server = None
        self.running = None

    def start(self, peer_port=None):
        server = serve_staff(self.path, 0, swap_config=self.config)
        if self.client_factory is not None:
            server.swap_client_factory = self.client_factory
        self.server = server
        self.running = RunningServer(server)
        peer_url = None if peer_port is None else f'http://{HOST}:{peer_port}'
        self.config = SwapConfig(self.site, self.peer, peer_url)
        server.swap_config = self.config
        return self

    def link_peer(self, peer_port):
        self.config = SwapConfig(self.site, self.peer, f'http://{HOST}:{peer_port}')
        self.server.swap_config = self.config

    def stop(self):
        if self.running is not None:
            self.running.close()
            self.running = None

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.stop()

    def call(self, method, path, value=None, status=200):
        actual, result = http_json(self.server.server_port, method, path, value)
        _expect(actual, status)
        return result

    def raw(self, method, path, value=None):
        return http_json(self.server.server_port, method, path, value)


def seed_site(root, site, port, case):
    """Freeze a proof, issue an order and press both desks through V1 HTTP entries."""
    proof = load_sample()
    proof['strips']['B']['options'][1]['category'] = 'narrow'
    staff = serve_staff(root / f'{site}.sqlite', 0)
    with RunningServer(staff) as staff_http:
        staff_call = lambda path, value: _call(staff_http, 'POST', path, value)
        edition = staff_call('/editions', proof)
        staff_call('/sessions', {'session_id': site, 'name': 'Class ' + site})
        staff_call(f'/sessions/{site}/desks', {'A': 'First', 'B': 'Second'})
        a = 'left' if site == 'P' else 'right'
        b = 'left' if site == 'P' and case == 'one-incompatible' else 'right'
        staff_call(f'/sessions/{site}/exercises', {
            'exercise_id': 'corner', 'edition_id': edition['edition_id'],
            'requirements': {'A': ['ordinary' if a == 'left' else 'reinforced'],
                             'B': ['standard' if b == 'left' else 'narrow']}})
        order = staff_call('/orders', {'request_id': 'exchange', 'exercise_id': 'corner'})
        order_id = order['order_id']
        tickets = {}
        for desk, option in zip(('A', 'B'), (a, b)):
            with RunningServer(serve_desk(root / f'{site}-{desk}.sqlite', desk)) as bench:
                _call(bench, 'POST', '/intakes', {'desk': desk, 'copy': order['copies'][desk]})
                tickets[desk] = _call(bench, 'POST', '/placements', {
                    'order_id': order_id, 'option_id': option,
                    'submission_id': f'press-{order_id}-{desk}'})
        control = staff_call('/orders', {'request_id': 'control', 'exercise_id': 'corner'})
        other = {'order_id': control['order_id'], 'tickets': {}}
        for desk in ('A', 'B'):
            with RunningServer(serve_desk(root / f'{site}-control-{desk}.sqlite', desk)) as bench:
                _call(bench, 'POST', '/intakes', {'desk': desk, 'copy': control['copies'][desk]})
                option = _call(bench, 'GET', f'/options/{control["order_id"]}')['options'][0]['id']
                other['tickets'][desk] = _call(bench, 'POST', '/placements', {
                    'order_id': control['order_id'], 'option_id': option,
                    'submission_id': f'press-{control["order_id"]}-{desk}'})
    return {'order_id': order_id, 'tickets': tickets, 'edition_id': edition['edition_id'],
            'other': other}


def swap_submission(swap_id, p_fixture, q_fixture):
    return {'swap_id': swap_id,
            'members': {'P': {'order_id': p_fixture['order_id'], 'tickets': p_fixture['tickets']},
                        'Q': {'order_id': q_fixture['order_id'], 'tickets': q_fixture['tickets']}}}


def run_demo(root):
    p_site = SwapSite(root, 'P', 'Q')
    q_site = SwapSite(root, 'Q', 'P')
    p_fixture = seed_site(root, 'P', 0, 'compatible')
    q_fixture = seed_site(root, 'Q', 0, 'compatible')
    p_site.start()
    q_site.start()
    try:
        p_site.link_peer(q_site.server.server_port)
        q_site.link_peer(p_site.server.server_port)
        submission = swap_submission('swap-1', p_fixture, q_fixture)
        finished = p_site.call('POST', '/swaps', submission)
        replay = p_site.call('POST', '/swaps', submission)
        queried = q_site.call('GET', '/swaps/swap-1')
        p_gate = p_site.raw('POST', '/finish',
                            {'order_id': p_fixture['order_id'], 'tickets': list(p_fixture['tickets'].values())})
        other_finish = p_site.call('POST', '/finish', {
            'order_id': p_fixture['other']['order_id'],
            'tickets': list(p_fixture['other']['tickets'].values())})
    finally:
        p_site.stop()
        q_site.stop()

    _expect(finished['status'], 'finished')
    _expect(replay, finished)
    _expect(queried, finished)
    _expect(p_gate[0], 409)
    _expect(p_gate[1]['error'], 'swap_order_used')
    _expect(other_finish['status'], 'finished')

    frames = finished['frames']
    _expect(set(frames), {'P', 'Q'})
    # P keeps its own B half frame and receives Q's A half frame.
    _expect(frames['P']['A']['site_id'], 'Q')
    _expect(frames['P']['A']['ticket'], q_fixture['tickets']['A'])
    _expect(frames['P']['B']['site_id'], 'P')
    _expect(frames['P']['B']['ticket'], p_fixture['tickets']['B'])
    _expect(frames['Q']['A']['site_id'], 'P')
    _expect(frames['Q']['A']['ticket'], p_fixture['tickets']['A'])
    _expect(frames['Q']['B']['site_id'], 'Q')
    _expect(frames['Q']['B']['ticket'], q_fixture['tickets']['B'])
    for site, fixture in (('P', p_fixture), ('Q', q_fixture)):
        for desk in ('A', 'B'):
            entry = frames[site][desk]
            _expect(entry['ticket']['body']['order_id'], fixture['order_id'] if entry['site_id'] == site
                    else (q_fixture if site == 'P' else p_fixture)['order_id'])

    print(json.dumps({'submission_sites': ['P', 'Q'], 'finished': finished,
                      'normal_finish_gate': p_gate[1], 'unrelated_order_finished': other_finish['frame_id']},
                     ensure_ascii=False, sort_keys=True))
    return finished


def main():
    with TemporaryDirectory(prefix='classroom-swap-demo-') as directory:
        run_demo(Path(directory))


if __name__ == '__main__':
    main()
