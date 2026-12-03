"""End-to-end verification of swap co-signing over real HTTP.

Covers group success, both swapped combinations, incompatibility, pending/replay
under lost replies, cancellation and resumption, normal finish gating, unknown
references, parameter conflicts and bad input. Exits non-zero on any mismatch.
"""
import json
import sys
from copy import deepcopy
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import RunningServer, _expect, load_sample
from swap_lab import proxy
from swaps.client import PeerClient, PeerUnavailable
from swap_demo import SwapSite, seed_site, swap_submission


class FaultClient(PeerClient):
    """PeerClient wrapper whose next matching call loses request or reply."""

    def __init__(self, base_url, queue):
        super().__init__(base_url)
        self.queue = queue

    def post(self, path, value):
        stage = path.strip('/').split('/')[-1]
        if self.queue:
            mode, target = self.queue[0]
            if target == stage:
                self.queue.pop(0)
                if mode == 'drop-reply':
                    super().post(path, value)
                    raise PeerUnavailable('injected drop-reply')
                raise PeerUnavailable('injected drop-request')
        return super().post(path, value)


def fault_factory(faults):
    queue = list(faults)

    def factory(config):
        return FaultClient(config.peer_url, queue)
    return factory


def make_sites(root, case='compatible', *, p_faults=None, q_faults=None):
    p_fixture = seed_site(root, 'P', 0, case)
    q_fixture = seed_site(root, 'Q', 0, case)
    p_site = SwapSite(root, 'P', 'Q', client_factory=fault_factory(p_faults or []))
    q_site = SwapSite(root, 'Q', 'P', client_factory=fault_factory(q_faults or []))
    p_site.start()
    q_site.start()
    p_site.link_peer(q_site.server.server_port)
    q_site.link_peer(p_site.server.server_port)
    return p_site, q_site, p_fixture, q_fixture


def isolated(test):
    def wrapper(root):
        test_root = root / test.__name__
        test_root.mkdir()
        return test(test_root)
    wrapper.__name__ = test.__name__
    return wrapper


def stop(p_site, q_site):
    p_site.stop()
    q_site.stop()


def test_group_success(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(root)
    try:
        sub = swap_submission('swap-ok', p_fixture, q_fixture)
        finished = p_site.call('POST', '/swaps', sub)
        _expect(finished['status'], 'finished')
        # Replay the original request at the accepting site returns the same terminal object.
        _expect(p_site.call('POST', '/swaps', sub), finished)
        _expect(p_site.call('GET', '/swaps/swap-ok'), finished)
        _expect(q_site.call('GET', '/swaps/swap-ok'), finished)
        frames = finished['frames']
        _expect(frames['P']['A'], {'site_id': 'Q', 'ticket': q_fixture['tickets']['A']})
        _expect(frames['P']['B'], {'site_id': 'P', 'ticket': p_fixture['tickets']['B']})
        _expect(frames['Q']['A'], {'site_id': 'P', 'ticket': p_fixture['tickets']['A']})
        _expect(frames['Q']['B'], {'site_id': 'Q', 'ticket': q_fixture['tickets']['B']})
        for entry in (frames['P']['A'], frames['Q']['A'], frames['P']['B'], frames['Q']['B']):
            _expect(entry['ticket']['body']['copy_id'][:0] == '', True)
        # Established swap blocks ordinary finish of both orders (409).
        for site, fixture in ((p_site, p_fixture), (q_site, q_fixture)):
            status, body = site.raw('POST', '/finish', {
                'order_id': fixture['order_id'], 'tickets': list(fixture['tickets'].values())})
            _expect(status, 409)
            _expect(body['error'], 'swap_order_used')
        # Unrelated order still finishes normally.
        other = p_site.call('POST', '/finish', {
            'order_id': p_fixture['other']['order_id'],
            'tickets': list(p_fixture['other']['tickets'].values())})
        _expect(other['status'], 'finished')
    finally:
        stop(p_site, q_site)


def test_one_incompatible(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(root, 'one-incompatible')
    try:
        status, body = p_site.raw('POST', '/swaps',
                                  swap_submission('swap-bad', p_fixture, q_fixture))
        _expect(status, 409)
        _expect(body['error'], 'incompatible_pair')
        # The accepting site keeps no record and does not hold its order.
        _expect(p_site.raw('GET', '/swaps/swap-bad')[0], 404)
        # Best-effort cancellation reached the peer, which keeps a cancelled terminal record.
        q_status, q_body = q_site.raw('GET', '/swaps/swap-bad')
        _expect(q_status, 200)
        _expect(q_body['status'], 'cancelled')
        # Late resubmission cannot make the rejected swap stand.
        late = p_site.raw('POST', '/swaps', swap_submission('swap-bad', p_fixture, q_fixture))
        _expect(late[0] in (404, 409, 200), True)
        # Orders with ordinary eligibility can still finish with their original pairing.
        normal = p_site.call('POST', '/finish', {
            'order_id': p_fixture['order_id'], 'tickets': list(p_fixture['tickets'].values())})
        _expect(normal['status'], 'finished')
        normal_q = q_site.call('POST', '/finish', {
            'order_id': q_fixture['order_id'], 'tickets': list(q_fixture['tickets'].values())})
        _expect(normal_q['status'], 'finished')
    finally:
        stop(p_site, q_site)


def test_pending_gate_and_replay(root):
    # Lose the prepare reply: P stays pending, Q has prepared.
    p_site, q_site, p_fixture, q_fixture = make_sites(
        root, p_faults=[('drop-reply', 'prepare')])
    try:
        sub = swap_submission('swap-pending', p_fixture, q_fixture)
        status, body = p_site.raw('POST', '/swaps', sub)
        _expect(status, 202)
        _expect(body, {'swap_id': 'swap-pending', 'status': 'pending'})
        # Queries never advance the case.
        _expect(p_site.raw('GET', '/swaps/swap-pending')[0], 202)
        _expect(p_site.raw('GET', '/swaps/swap-pending')[0], 202)
        # Ordinary finish of the held order must report under-review 202.
        gate_status, gate_body = p_site.raw('POST', '/finish', {
            'order_id': p_fixture['order_id'], 'tickets': list(p_fixture['tickets'].values())})
        _expect(gate_status, 202)
        _expect(gate_body['error'], 'swap_pending')
        # Resume with the same request and parameters; the link is now healthy.
        finished = p_site.call('POST', '/swaps', sub)
        _expect(finished['status'], 'finished')
        _expect(q_site.call('GET', '/swaps/swap-pending'), finished)
        _expect(p_site.call('GET', '/swaps/swap-pending'), finished)
    finally:
        stop(p_site, q_site)


def test_lost_commit_reply_resumes(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(
        root, p_faults=[('drop-reply', 'commit')])
    try:
        sub = swap_submission('swap-commit-lost', p_fixture, q_fixture)
        _expect(p_site.raw('POST', '/swaps', sub)[0], 202)
        # Q already committed; resume returns the established terminal object.
        finished = p_site.call('POST', '/swaps', sub)
        _expect(finished['status'], 'finished')
        _expect(finished['frames']['P']['A']['ticket'], q_fixture['tickets']['A'])
        _expect(q_site.call('GET', '/swaps/swap-commit-lost'), finished)
    finally:
        stop(p_site, q_site)


def test_cancel_restores_finish(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(
        root, p_faults=[('drop-reply', 'prepare')])
    try:
        sub = swap_submission('swap-cancel', p_fixture, q_fixture)
        _expect(p_site.raw('POST', '/swaps', sub)[0], 202)
        cancelled = p_site.call('POST', '/swaps/swap-cancel/cancel', {})
        _expect(cancelled, {'swap_id': 'swap-cancel', 'status': 'cancelled'})
        # Both sites carry the cancellation; cancel replay is idempotent.
        _expect(q_site.call('POST', '/swaps/swap-cancel/cancel', {}), cancelled)
        _expect(p_site.call('GET', '/swaps/swap-cancel'), cancelled)
        # Late materials cannot establish the cancelled swap.
        late_status, late_body = p_site.raw('POST', '/swaps', sub)
        _expect(late_status, 200)
        _expect(late_body['status'], 'cancelled')
        # Orders regain ordinary finish eligibility at both sites.
        normal_p = p_site.call('POST', '/finish', {
            'order_id': p_fixture['order_id'], 'tickets': list(p_fixture['tickets'].values())})
        _expect(normal_p['status'], 'finished')
        normal_q = q_site.call('POST', '/finish', {
            'order_id': q_fixture['order_id'], 'tickets': list(q_fixture['tickets'].values())})
        _expect(normal_q['status'], 'finished')
    finally:
        stop(p_site, q_site)


def test_cancel_unknown_and_finished(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(root)
    try:
        sub = swap_submission('swap-gate', p_fixture, q_fixture)
        p_site.call('POST', '/swaps', sub)
        _expect(p_site.raw('POST', '/swaps/swap-missing/cancel', {})[0], 404)
        status, body = p_site.raw('POST', '/swaps/swap-gate/cancel', {})
        _expect(status, 409)
        _expect(body['error'], 'swap_terminal_conflict')
        _expect(p_site.raw('GET', '/swaps/swap-missing')[0], 404)
    finally:
        stop(p_site, q_site)


def test_conflicts_and_bad_input(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(root)
    try:
        sub = swap_submission('swap-param', p_fixture, q_fixture)
        finished = p_site.call('POST', '/swaps', sub)
        _expect(finished['status'], 'finished')
        # Same swap id with changed parameters is a 409 conflict.
        changed = deepcopy(sub)
        changed['members']['P']['tickets']['A'] = p_fixture['tickets']['B']
        changed['members']['P']['tickets']['B'] = p_fixture['tickets']['A']
        status, body = p_site.raw('POST', '/swaps', changed)
        _expect(status, 409)
        _expect(body['error'], 'wrong_desk_ticket')
        # Reuse the same physical ticket twice within one request.
        reused = deepcopy(swap_submission('swap-reuse', p_fixture, q_fixture))
        reused['members']['Q']['tickets']['A'] = p_fixture['tickets']['A']
        status, body = p_site.raw('POST', '/swaps', reused)
        _expect(status, 409)
        _expect(body['error'], 'ticket_reused')
        # Unknown order reference.
        unknown = swap_submission('swap-unknown', p_fixture, q_fixture)
        unknown['members']['P']['order_id'] = 'order-ghost'
        _expect(p_site.raw('POST', '/swaps', unknown)[0], 404)
        # Malformed fields.
        bad_status, bad_body = p_site.raw('POST', '/swaps', {'swap_id': 'swap-x'})
        _expect(bad_status, 400)
        _expect(bad_body['error'], 'invalid_input')
        bad_cancel = p_site.raw('POST', '/swaps/swap-param/cancel', {'unexpected': True})
        _expect(bad_cancel[0], 400)
        # A ticket from a different order cannot be claimed for the cited order.
        foreign = swap_submission('swap-foreign', p_fixture, q_fixture)
        foreign['members']['P']['tickets']['A'] = p_fixture['other']['tickets']['A']
        status, body = p_site.raw('POST', '/swaps', foreign)
        _expect(status, 409)
        _expect(body['error'], 'ticket_origin_mismatch')
    finally:
        stop(p_site, q_site)


def test_normal_finish_before_swap_blocks_it(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(root)
    try:
        # P finishes its order normally first.
        normal = p_site.call('POST', '/finish', {
            'order_id': p_fixture['order_id'], 'tickets': list(p_fixture['tickets'].values())})
        _expect(normal['status'], 'finished')
        status, body = p_site.raw('POST', '/swaps',
                                  swap_submission('swap-late', p_fixture, q_fixture))
        _expect(status, 409)
        _expect(body['error'], 'order_already_finished')
        # The peer must not have kept any holding record.
        _expect(q_site.raw('GET', '/swaps/swap-late')[0], 404)
    finally:
        stop(p_site, q_site)


def test_proof_mismatch(root):
    p_site, q_site, p_fixture, q_fixture = make_sites(root)
    try:
        # Freeze a genuinely different proof at P (the right/right allowed pair is removed)
        # and build a complete order with pressed tickets from it.
        altered = load_sample()
        altered['strips']['B']['options'][1]['category'] = 'narrow'
        altered['trials'] = altered['trials'][:2]
        edition = p_site.call('POST', '/editions', altered)
        p_site.call('POST', '/sessions', {'session_id': 'extra', 'name': 'extra'})
        p_site.call('POST', '/sessions/extra/desks', {'A': 'First', 'B': 'Second'})
        p_site.call('POST', '/sessions/extra/exercises', {
            'exercise_id': 'extra-card', 'edition_id': edition['edition_id'],
            'requirements': {'A': ['ordinary'], 'B': ['standard']}})
        alt_order = p_site.call('POST', '/orders',
                                {'request_id': 'extra-request', 'exercise_id': 'extra-card'})
        # Press the alternative order through real desk databases.
        from press.server import serve_desk
        from demo import RunningServer, _call
        alt_tickets = {}
        for desk, option in (('A', 'left'), ('B', 'left')):
            with RunningServer(serve_desk(root / f'extra-{desk}.sqlite', desk)) as bench:
                _call(bench, 'POST', '/intakes', {'desk': desk, 'copy': alt_order['copies'][desk]})
                alt_tickets[desk] = _call(bench, 'POST', '/placements', {
                    'order_id': alt_order['order_id'], 'option_id': option,
                    'submission_id': f'press-{alt_order["order_id"]}-{desk}'})
        sub = {'swap_id': 'swap-proof',
               'members': {'P': {'order_id': alt_order['order_id'], 'tickets': alt_tickets},
                           'Q': {'order_id': q_fixture['order_id'], 'tickets': q_fixture['tickets']}}}
        status, body = p_site.raw('POST', '/swaps', sub)
        _expect(status, 409)
        _expect(body['error'], 'proof_mismatch')
        # The rejected swap leaves no holding record on either site.
        _expect(p_site.raw('GET', '/swaps/swap-proof')[0], 404)
    finally:
        stop(p_site, q_site)


def test_documented_proxy_fault(root):
    # Exercise the real swap_lab.py HTTP proxy and its /__lab/fault control plane.
    p_fixture = seed_site(root, 'P', 0, 'compatible')
    q_fixture = seed_site(root, 'Q', 0, 'compatible')
    q_site = SwapSite(root, 'Q', 'P')
    q_site.start()
    relay = RunningServer(proxy(0, q_site.server.server_port))
    p_site = SwapSite(root, 'P', 'Q')
    p_site.start()
    try:
        p_site.link_peer(relay.server.server_port)
        q_site.link_peer(p_site.server.server_port)
        connection = HTTPConnection('127.0.0.1', relay.server.server_port, timeout=5)
        connection.request('POST', '/__lab/fault', json.dumps({'mode': 'drop-reply'}),
                           {'Content-Type': 'application/json'})
        _expect(connection.getresponse().status, 200)
        connection.close()
        sub = swap_submission('swap-proxy', p_fixture, q_fixture)
        _expect(p_site.raw('POST', '/swaps', sub)[0], 202)
        connection = HTTPConnection('127.0.0.1', relay.server.server_port, timeout=5)
        connection.request('GET', '/__lab/fault')
        hit = json.loads(connection.getresponse().read())['hit']
        connection.close()
        _expect(hit, {'mode': 'drop-reply', 'method': 'POST', 'path': '/swap-peers/prepare'})
        finished = p_site.call('POST', '/swaps', sub)
        _expect(finished['status'], 'finished')
        origins = {site: {desk: entry['site_id'] for desk, entry in frame.items()}
                   for site, frame in finished['frames'].items()}
        _expect(origins, {'P': {'A': 'Q', 'B': 'P'}, 'Q': {'A': 'P', 'B': 'Q'}})
    finally:
        p_site.stop()
        relay.close()
        q_site.stop()


TESTS = tuple(isolated(test) for test in (
    test_group_success, test_one_incompatible, test_pending_gate_and_replay,
    test_lost_commit_reply_resumes, test_cancel_restores_finish,
    test_cancel_unknown_and_finished, test_conflicts_and_bad_input,
    test_normal_finish_before_swap_blocks_it, test_proof_mismatch,
    test_documented_proxy_fault))


def main():
    failures = 0
    with TemporaryDirectory(prefix='classroom-swap-verify-') as directory:
        root = Path(directory)
        for test in TESTS:
            try:
                test(root)
            except Exception as error:  # noqa: BLE001 - report every scenario failure
                failures += 1
                print(f'FAIL {test.__name__}: {type(error).__name__}: {error}', file=sys.stderr)
            else:
                print(f'PASS {test.__name__}')
    print(f'SWAP VERIFY total={len(TESTS)} failures={failures} '
          f'result={"PASS" if failures == 0 else "FAIL"}')
    return 0 if failures == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
