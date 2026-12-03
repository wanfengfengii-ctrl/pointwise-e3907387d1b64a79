from finish.registry import FinishRegistry
from service import DESKS, BusinessError, identifier
from swaps.client import PeerClient, PeerError, PeerUnavailable
from swaps.config import require_config
from swaps.ledger import CANCELLED, FINISHED, PENDING, SwapLedger
from swaps.validation import (canonical_request, decode_member_tickets, edition_fingerprint,
                              parse_submission, same_proof, verify_local_member,
                              verify_swap_combinations)

PEER_BASE = '/swap-peers'


def pending_body(swap_id):
    return {'swap_id': swap_id, 'status': PENDING}


def cancelled_body(swap_id):
    return {'swap_id': swap_id, 'status': CANCELLED}


def member_signature(member):
    return canonical_request({'_': member})


def build_frames(swap_id, local_site, peer_site, local_tickets, peer_tickets):
    # Each frame is keyed by the site keeping its own B half frame; its A half frame is swapped in.
    return {'swap_id': swap_id, 'status': FINISHED,
            'frames': {
                local_site: {
                    'A': {'site_id': peer_site, 'ticket': peer_tickets['A'].to_envelope()},
                    'B': {'site_id': local_site, 'ticket': local_tickets['B'].to_envelope()},
                },
                peer_site: {
                    'A': {'site_id': local_site, 'ticket': local_tickets['A'].to_envelope()},
                    'B': {'site_id': peer_site, 'ticket': peer_tickets['B'].to_envelope()},
                },
            }}


def _members_include(config, members):
    keys = set(members)
    if len(keys) != 2 or config.site_id not in keys or config.peer_id not in keys:
        raise BusinessError(400, 'invalid_input',
                            'Members must name exactly this site and the configured peer site')


def _discard_local(ledger, swap_id):
    ledger.release_orders(swap_id)
    ledger.connection.execute('DELETE FROM swaps WHERE swap_id = ?', (swap_id,))


def _best_effort_peer_cancel(client, swap_id, requester_id):
    try:
        client.post(f'{PEER_BASE}/cancel', {'swap_id': swap_id, 'requester_id': requester_id})
    except (PeerError, PeerUnavailable):
        pass


def _run_protocol(connection, config, client, swap_id, members, ledger):
    local_site, peer_site = config.site_id, config.peer_id
    local_member = members[local_site]
    order, edition, local_tickets = verify_local_member(
        connection, local_site, local_member, exclude_swap=swap_id)
    try:
        prepared = client.post(f'{PEER_BASE}/prepare',
                               {'swap_id': swap_id, 'requester_id': local_site,
                                'member': members[peer_site]})
    except PeerUnavailable:
        return 202, pending_body(swap_id)
    except PeerError:
        with ledger.transaction():
            _discard_local(ledger, swap_id)
        raise
    if not isinstance(prepared, dict) or prepared.get('status') not in ('prepared', 'finished'):
        with ledger.transaction():
            _discard_local(ledger, swap_id)
        raise BusinessError(502, 'peer_protocol_error', 'Peer returned an unreadable prepare result')
    if prepared['status'] == FINISHED:
        result = prepared.get('result')
        if not isinstance(result, dict) or result.get('swap_id') != swap_id or 'frames' not in result:
            raise BusinessError(502, 'peer_protocol_error', 'Peer returned an unreadable finished result')
        with ledger.transaction():
            ledger.finish_order(local_site, order.order_id)
            ledger.update_result(swap_id, FINISHED, result)
        return 200, result
    peer_proof = prepared.get('proof')
    peer_tickets = decode_member_tickets(members[peer_site])
    if not isinstance(peer_proof, dict) or not same_proof(edition, peer_proof):
        _best_effort_peer_cancel(client, swap_id, local_site)
        with ledger.transaction():
            _discard_local(ledger, swap_id)
        raise BusinessError(409, 'proof_mismatch',
                            'The two frozen proofs do not share frame, measured strips and allowed pairs')
    try:
        verify_swap_combinations(edition, local_tickets, peer_tickets)
    except BusinessError:
        _best_effort_peer_cancel(client, swap_id, local_site)
        with ledger.transaction():
            _discard_local(ledger, swap_id)
        raise
    frames = build_frames(swap_id, local_site, peer_site, local_tickets, peer_tickets)
    try:
        committed = client.post(f'{PEER_BASE}/commit',
                                {'swap_id': swap_id, 'requester_id': local_site,
                                 'frames': frames['frames']})
    except PeerUnavailable:
        return 202, pending_body(swap_id)
    except PeerError as error:
        if error.code == 'swap_cancelled':
            with ledger.transaction():
                ledger.release_orders(swap_id)
                ledger.mark_cancelled(swap_id)
        else:
            _best_effort_peer_cancel(client, swap_id, local_site)
            with ledger.transaction():
                _discard_local(ledger, swap_id)
        raise
    if not isinstance(committed, dict) or committed.get('swap_id') != swap_id:
        raise BusinessError(502, 'peer_protocol_error', 'Peer returned an unreadable commit result')
    result = {'swap_id': swap_id, 'status': FINISHED, 'frames': committed['frames']}
    with ledger.transaction():
        ledger.finish_order(local_site, order.order_id)
        ledger.update_result(swap_id, FINISHED, result)
    return 200, result


def submit_swap(connection, config, body, client=None):
    config = require_config(config)
    swap_id, members = parse_submission(body)
    _members_include(config, members)
    ledger = SwapLedger(connection)
    local_site, peer_site = config.site_id, config.peer_id
    client = client or PeerClient(config.peer_url)
    stored = ledger.get(swap_id)
    if stored is not None:
        if stored['site_id'] != local_site or stored['peer_id'] != peer_site:
            raise BusinessError(409, 'swap_conflict', 'Swap id is bound to different sites')
        if (member_signature(stored['local_member']) != member_signature(members[local_site])
                or (stored['peer_member'] is not None
                    and member_signature(stored['peer_member']) != member_signature(members[peer_site]))):
            raise BusinessError(409, 'swap_conflict', 'Swap id is already bound to different parameters')
        if stored['status'] == FINISHED:
            return 200, stored['result']
        if stored['status'] == CANCELLED:
            return 200, cancelled_body(swap_id)
    else:
        with ledger.transaction():
            order, _edition, _tickets = verify_local_member(connection, local_site, members[local_site])
            if FinishRegistry(connection).get_by_order(order.order_id) is not None:
                raise BusinessError(409, 'order_already_finished',
                                    'An order with a normal finished frame cannot enter a swap')
            ledger.save_swap(swap_id, local_site, peer_site, PENDING, members[local_site])
            ledger.hold_order(local_site, order.order_id, swap_id)
    return _run_protocol(connection, config, client, swap_id, members, ledger)


def read_swap(connection, swap_id):
    identifier(swap_id, 'swap id')
    stored = SwapLedger(connection).get(swap_id)
    if stored is None:
        raise BusinessError(404, 'swap_not_found', 'Swap case is missing')
    if stored['status'] == PENDING:
        return 202, pending_body(swap_id)
    if stored['status'] == CANCELLED:
        return 200, cancelled_body(swap_id)
    return 200, stored['result']


def cancel_swap(connection, config, swap_id, client=None):
    config = require_config(config)
    identifier(swap_id, 'swap id')
    ledger = SwapLedger(connection)
    stored = ledger.get(swap_id)
    if stored is None:
        raise BusinessError(404, 'swap_not_found', 'Swap case is missing')
    if stored['status'] == CANCELLED:
        return 200, cancelled_body(swap_id)
    if stored['status'] == FINISHED:
        raise BusinessError(409, 'swap_terminal_conflict', 'An established swap cannot be cancelled')
    client = client or PeerClient(config.peer_url)
    with ledger.transaction():
        ledger.release_orders(swap_id)
        ledger.mark_cancelled(swap_id)
    try:
        client.post(f'{PEER_BASE}/cancel',
                    {'swap_id': swap_id, 'requester_id': config.site_id})
    except PeerError as error:
        if error.code == 'swap_terminal_conflict':
            return _resume_after_race(connection, config, client, swap_id, stored, ledger)
    except PeerUnavailable:
        pass
    return 200, cancelled_body(swap_id)


def _resume_after_race(connection, config, client, swap_id, stored, ledger):
    # Local cancellation lost the race; try to recover the peer's established terminal outcome.
    try:
        prepared = client.post(f'{PEER_BASE}/prepare',
                               {'swap_id': swap_id, 'requester_id': config.site_id,
                                'member': stored['local_member']})
    except (PeerError, PeerUnavailable):
        return 200, cancelled_body(swap_id)
    if isinstance(prepared, dict) and prepared.get('status') == FINISHED and isinstance(
            prepared.get('result'), dict):
        result = prepared['result']
        with ledger.transaction():
            if FinishRegistry(connection).get_by_order(stored['local_member']['order_id']) is not None:
                return 200, cancelled_body(swap_id)
            ledger.hold_order(config.site_id, stored['local_member']['order_id'], swap_id)
            ledger.finish_order(config.site_id, stored['local_member']['order_id'])
            ledger.update_result(swap_id, FINISHED, result)
        return 200, result
    return 200, cancelled_body(swap_id)


def ensure_finish_allowed(connection, site_id, order_id):
    ref = SwapLedger(connection).find_order(site_id, order_id)
    if ref is None:
        return
    if ref['state'] == FINISHED:
        raise BusinessError(409, 'swap_order_used',
                            'The order is already used by an established swap co-signing')
    raise BusinessError(202, 'swap_pending',
                        'The order participates in a swap whose outcome is still under review')


def _validate_requester(config, body):
    if not isinstance(body, dict) or body.get('requester_id') != config.peer_id:
        raise BusinessError(400, 'invalid_input', 'Internal swap call must name the configured peer')


def peer_prepare(connection, config, body):
    config = require_config(config)
    _validate_requester(config, body)
    if not isinstance(body, dict) or 'swap_id' not in body or 'member' not in body:
        raise BusinessError(400, 'invalid_input', 'Prepare needs a swap id and the peer member')
    swap_id = identifier(body['swap_id'], 'swap id')
    member_raw = body['member']
    if not isinstance(member_raw, dict) or set(member_raw) != {'order_id', 'tickets'}:
        raise BusinessError(400, 'invalid_input', 'Invalid peer member')
    ledger = SwapLedger(connection)
    local_site, peer_site = config.site_id, config.peer_id
    stored = ledger.get(swap_id)
    if stored is not None:
        if stored['status'] == FINISHED:
            return {'status': FINISHED, 'result': stored['result']}
        if stored['status'] == CANCELLED:
            raise BusinessError(409, 'swap_cancelled', 'The swap was cancelled at this site')
        if member_signature(stored['local_member']) != member_signature(member_raw):
            raise BusinessError(409, 'swap_conflict', 'Swap id is already bound to different parameters')
    with ledger.transaction():
        order, edition, tickets = verify_local_member(
            connection, local_site, {
                'order_id': identifier(member_raw['order_id'], 'order id'),
                'tickets': {desk: member_raw['tickets'][desk] for desk in DESKS}},
            exclude_swap=None if stored is None else swap_id)
        if FinishRegistry(connection).get_by_order(order.order_id) is not None:
            raise BusinessError(409, 'order_already_finished',
                                'An order with a normal finished frame cannot enter a swap')
        local_member = {'order_id': order.order_id,
                        'tickets': {desk: tickets[desk].to_envelope() for desk in DESKS}}
        if stored is None:
            ledger.save_swap(swap_id, local_site, peer_site, PENDING, local_member)
            ledger.hold_order(local_site, order.order_id, swap_id)
    return {'status': 'prepared', 'site_id': local_site, 'order_id': order.order_id,
            'edition_id': edition.edition_id, 'proof': edition_fingerprint(edition),
            'options': {desk: tickets[desk].option.id for desk in DESKS}}


def _validate_frames(config, stored, frames):
    local_site, peer_site = config.site_id, config.peer_id
    if not isinstance(frames, dict) or set(frames) != {local_site, peer_site}:
        raise BusinessError(400, 'invalid_input', 'Frames must be keyed by the two site ids')
    local_tickets = stored['local_member']['tickets']
    if stored['peer_member'] is None:
        raise BusinessError(409, 'swap_conflict', 'Peer member has not been recorded at this site')
    peer_tickets = stored['peer_member']['tickets']
    expected = {
        local_site: {'A': (peer_site, peer_tickets['A']),
                     'B': (local_site, local_tickets['B'])},
        peer_site: {'A': (local_site, local_tickets['A']),
                    'B': (peer_site, peer_tickets['B'])},
    }
    for site, by_desk in expected.items():
        for desk, (origin_site, envelope) in by_desk.items():
            entry = frames[site].get(desk) if isinstance(frames[site], dict) else None
            if not isinstance(entry, dict) or set(entry) != {'site_id', 'ticket'}:
                raise BusinessError(400, 'invalid_input', 'Each half frame needs site_id and ticket')
            if entry['site_id'] != origin_site or entry['ticket'] != envelope:
                raise BusinessError(409, 'swap_conflict', 'Committed frame disagrees with the verified tickets')


def peer_commit(connection, config, body):
    config = require_config(config)
    _validate_requester(config, body)
    if not isinstance(body, dict) or 'swap_id' not in body or 'frames' not in body:
        raise BusinessError(400, 'invalid_input', 'Commit needs a swap id and frames')
    swap_id = identifier(body['swap_id'], 'swap id')
    ledger = SwapLedger(connection)
    stored = ledger.get(swap_id)
    if stored is None:
        raise BusinessError(404, 'swap_not_found', 'Swap case is missing')
    if stored['status'] == CANCELLED:
        raise BusinessError(409, 'swap_cancelled', 'The swap was cancelled at this site')
    if stored['status'] == FINISHED:
        return stored['result']
    # Record the requester's own member so the frame provenance can be checked ticket by ticket.
    current = ledger.get(swap_id)
    peer_member = current['peer_member']
    if peer_member is None:
        frames_data = body['frames']
        local_site, peer_site = config.site_id, config.peer_id
        peer_member = {
            'order_id': None,
            'tickets': {
                'A': frames_data[local_site]['A']['ticket'],
                'B': frames_data[peer_site]['B']['ticket'],
            }}
    stored = {'local_member': current['local_member'], 'peer_member': peer_member}
    _validate_frames(config, stored, body['frames'])
    with ledger.transaction():
        if ledger.get(swap_id)['peer_member'] is None:
            ledger.set_peer_member(swap_id, peer_member)
        result = {'swap_id': swap_id, 'status': FINISHED, 'frames': body['frames']}
        ledger.finish_order(config.site_id, current['local_member']['order_id'])
        ledger.update_result(swap_id, FINISHED, result)
    return result


def peer_cancel(connection, config, body):
    config = require_config(config)
    _validate_requester(config, body)
    if not isinstance(body, dict) or 'swap_id' not in body:
        raise BusinessError(400, 'invalid_input', 'Cancel needs a swap id')
    swap_id = identifier(body['swap_id'], 'swap id')
    ledger = SwapLedger(connection)
    stored = ledger.get(swap_id)
    if stored is None:
        raise BusinessError(404, 'swap_not_found', 'Swap case is missing')
    if stored['status'] == CANCELLED:
        return cancelled_body(swap_id)
    if stored['status'] == FINISHED:
        raise BusinessError(409, 'swap_terminal_conflict', 'An established swap cannot be cancelled')
    with ledger.transaction():
        ledger.release_orders(swap_id)
        ledger.mark_cancelled(swap_id)
    return cancelled_body(swap_id)
