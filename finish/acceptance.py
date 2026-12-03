from finish.history import render_finished_frame
from finish.intake import receive_tickets
from finish.readiness import check_readiness
from finish.registry import FinishRegistry, FinishedFrame
from issue.orders import get_issued_order
from proof.editions import read_edition
from service import BusinessError, DESKS


def make_finished_frame(order, tickets):
    return FinishedFrame(f'frame-{order.order_id}', order.order_id, order.edition_id,
                         {desk: tickets[desk] for desk in DESKS})


def finish(connection, order_id, envelopes):
    registry = FinishRegistry(connection)
    with registry.transaction():
        order = get_issued_order(connection, order_id)
        edition = read_edition(connection, order.edition_id)
        tickets = receive_tickets(registry, order, edition, envelopes)
        original = registry.get_by_order(order_id)
        if original is not None:
            return render_finished_frame(original)
        readiness = check_readiness(tickets, edition.trials)
        if readiness.missing:
            return {'status': 'pending', 'order_id': order_id, 'missing': list(readiness.missing),
                    'received': {desk: tickets[desk].placement_id for desk in DESKS if desk in tickets}}
        if readiness.compatible:
            frame = make_finished_frame(order, tickets)
            registry.save_finished(frame)
            return render_finished_frame(frame)
    # Persist origin-checked receipts even when their actual combination fails inspection.
    raise BusinessError(409, 'incompatible_pair', 'The actual placed overlaps are incompatible in this edition')
