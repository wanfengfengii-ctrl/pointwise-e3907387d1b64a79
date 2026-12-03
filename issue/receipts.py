from dataclasses import dataclass

from issue.packages import DeskCopy
from service import DESKS


@dataclass(frozen=True)
class IssueReceipt:
    receipt_id: str
    order_id: str
    request_id: str
    exercise_id: str
    copy_ids: dict[str, str]

    def to_data(self):
        return {'receipt_id': self.receipt_id, 'order_id': self.order_id,
                'request_id': self.request_id, 'exercise_id': self.exercise_id,
                'copy_ids': dict(self.copy_ids)}


def make_issue_receipt(order_id, request_id, exercise_id, copies: dict[str, DeskCopy]):
    return IssueReceipt(f'receipt-{order_id}', order_id, request_id, exercise_id,
                        {desk: copies[desk].copy_id for desk in DESKS})


def matches_issue_request(receipt, request_id, exercise_id):
    return (receipt.request_id, receipt.exercise_id) == (request_id, exercise_id)
