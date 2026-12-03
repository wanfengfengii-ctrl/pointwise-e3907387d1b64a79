from finish.intake import validate_ticket_origin
from issue.orders import get_issued_order
from press.receipts import decode_press_ticket
from proof.editions import read_edition
from proof.snapshots import EditionSnapshot
from service import DESKS, BusinessError, fields, identifier
from swaps.ledger import SwapLedger


def parse_submission(body):
    data = fields(body, 'swap_id', 'members')
    swap_id = identifier(data['swap_id'], 'swap id')
    members_raw = data['members']
    if not isinstance(members_raw, dict) or not members_raw:
        raise BusinessError(400, 'invalid_input', 'Members must map site ids to their orders and tickets')
    members = {}
    for site_id, member in members_raw.items():
        site = identifier(site_id, 'member site id')
        member_data = fields(member, 'order_id', 'tickets')
        order_id = identifier(member_data['order_id'], 'order id')
        tickets_raw = member_data['tickets']
        if not isinstance(tickets_raw, dict):
            raise BusinessError(400, 'invalid_input', 'Member tickets must be keyed by desk')
        tickets = {}
        for desk, envelope in tickets_raw.items():
            if desk not in DESKS:
                raise BusinessError(409, 'wrong_desk_ticket', 'A ticket must belong to desk A or B')
            ticket = decode_press_ticket(envelope)
            if ticket.desk != desk:
                raise BusinessError(409, 'wrong_desk_ticket', 'Ticket desk does not match its members key')
            tickets[desk] = ticket
        if set(tickets) != set(DESKS):
            raise BusinessError(400, 'invalid_input', 'Each member needs one original ticket per desk')
        members[site] = {'order_id': order_id,
                         'tickets': {desk: tickets[desk].to_envelope() for desk in DESKS}}
    seen = set()
    for member in members.values():
        for envelope in member['tickets'].values():
            if envelope['seal'] in seen:
                raise BusinessError(409, 'ticket_reused', 'Each original ticket may be used only once')
            seen.add(envelope['seal'])
    return swap_id, members


def canonical_request(members):
    return {'members': {site: {'order_id': member['order_id'],
                               'tickets': {desk: member['tickets'][desk] for desk in DESKS}}
                        for site, member in sorted(members.items())}}


def decode_member_tickets(member):
    return {desk: decode_press_ticket(member['tickets'][desk]) for desk in DESKS}


def verify_local_member(connection, site_id, member, *, exclude_swap=None):
    """Verify this site's own order, tickets and eligibility. Returns order, edition and tickets."""
    order = get_issued_order(connection, member['order_id'])
    edition = read_edition(connection, order.edition_id)
    tickets = decode_member_tickets(member)
    for desk in DESKS:
        ticket = tickets[desk]
        if ticket.order_id != order.order_id:
            raise BusinessError(409, 'ticket_origin_mismatch', 'Ticket does not belong to the cited order')
        validate_ticket_origin(order, edition, ticket)
    ledger = SwapLedger(connection)
    other = ledger.find_order(site_id, order.order_id)
    if other is not None and other['swap_id'] != exclude_swap:
        if other['state'] == 'finished':
            raise BusinessError(409, 'swap_order_used', 'The order is already used by an established swap')
        raise BusinessError(409, 'swap_order_pending', 'The order is held by another unresolved swap')
    return order, edition, tickets


def edition_fingerprint(edition: EditionSnapshot):
    return {
        'frame': edition.frame.to_data(),
        'strips': {desk: edition.strips[desk].to_data() for desk in DESKS},
        'trials': edition.trials.to_data(),
    }


def same_proof(local_edition, peer_proof):
    return edition_fingerprint(local_edition) == peer_proof


def verify_swap_combinations(edition, local_tickets, peer_tickets):
    trials = edition.trials
    checks = (
        (peer_tickets['A'].option.id, local_tickets['B'].option.id),
        (local_tickets['A'].option.id, peer_tickets['B'].option.id),
    )
    if not all(trials.allows(left, right) for left, right in checks):
        raise BusinessError(409, 'incompatible_pair',
                            'A swapped combination is not allowed by the common frozen proof')
    return checks
