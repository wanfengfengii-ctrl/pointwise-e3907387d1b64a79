from issue.packages import decode_desk_copy
from press.journal import DeskJournal
from service import BusinessError, desk_code, identifier


def intake(connection, running_desk, target_desk, envelope):
    desk_code(running_desk)
    desk_code(target_desk)
    copy = decode_desk_copy(envelope)
    if running_desk != target_desk or copy.desk != running_desk:
        raise BusinessError(400, 'wrong_desk', 'Copy, target and running desk must agree')
    return DeskJournal(connection).store_intake(copy)


def read_intake(connection, order_id):
    identifier(order_id, 'order id')
    copy = DeskJournal(connection).read_copy(order_id)
    if copy is None:
        raise BusinessError(404, 'copy_not_received', 'This desk has not received the order copy')
    return copy
