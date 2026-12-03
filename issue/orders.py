from issue.eligibility import select_safe_choices
from issue.ledger import IssuedOrder, OrderLedger
from issue.packages import seal_desk_copies
from issue.receipts import make_issue_receipt, matches_issue_request
from lesson.desks import read_desk_pair
from lesson.exercises import read_exercise
from proof.editions import read_edition
from service import BusinessError, identifier, write_transaction


def issue(connection, request_id, exercise_id):
    identifier(request_id, 'request id')
    identifier(exercise_id, 'exercise id')
    ledger = OrderLedger(connection)
    with write_transaction(connection):
        previous = ledger.find_request(request_id)
        if previous is not None:
            if not matches_issue_request(previous.receipt, request_id, exercise_id):
                raise BusinessError(409, 'request_conflict', 'Request id is bound to another exercise')
            return previous
        exercise = read_exercise(connection, exercise_id)
        edition = read_edition(connection, exercise.edition_id)
        desks = read_desk_pair(connection, exercise.session_id)
        choices = select_safe_choices(edition, exercise.requirements)
        if choices is None:
            raise BusinessError(409, 'no_safe_choices', 'No compatible grant covers both desks requirements')
        order_id = f'order-{request_id}'
        copies = seal_desk_copies(order_id, exercise_id, desks, edition, choices)
        receipt = make_issue_receipt(order_id, request_id, exercise_id, copies)
        order = IssuedOrder(order_id, exercise.session_id, edition.edition_id, receipt, copies)
        ledger.save_issued(order)
    return order


def get_issued_order(connection, order_id):
    identifier(order_id, 'order id')
    order = OrderLedger(connection).read_order(order_id)
    if order is None:
        raise BusinessError(404, 'order_not_found', 'Issued order is missing')
    return order
