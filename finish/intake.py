from issue.ledger import IssuedOrder
from press.receipts import PressTicket, decode_press_ticket
from proof.snapshots import EditionSnapshot
from proof.strips import fits_paper
from service import BusinessError


def validate_ticket_origin(order: IssuedOrder, edition: EditionSnapshot, ticket: PressTicket):
    copy = order.copies[ticket.desk]
    if ((ticket.order_id, ticket.edition_id, ticket.session_id, ticket.desk_name, ticket.copy_id)
            != (order.order_id, order.edition_id, order.session_id, copy.desk_name, copy.copy_id)):
        raise BusinessError(409, 'ticket_origin_mismatch', 'Ticket does not belong to this order and desk copy')
    strip = edition.strips[ticket.desk]
    if (copy.frame != edition.frame or copy.strip != strip
            or strip.find(ticket.option.id) != ticket.option
            or not fits_paper(edition.frame, strip, ticket.option)):
        raise BusinessError(409, 'ticket_origin_mismatch', 'Measured materials disagree with the ticket or its copy')


def receive_tickets(registry, order, edition, envelopes):
    if not isinstance(envelopes, list):
        raise BusinessError(400, 'invalid_input', 'Tickets must be an array')
    for envelope in envelopes:
        ticket = decode_press_ticket(envelope)
        validate_ticket_origin(order, edition, ticket)
        registry.store_ticket(ticket)
    return registry.read_tickets(order.order_id)
