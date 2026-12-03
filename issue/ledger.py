import json
from dataclasses import dataclass

from issue.packages import DeskCopy, decode_desk_copy
from issue.receipts import IssueReceipt
from service import DESKS, json_bytes


@dataclass(frozen=True)
class IssuedOrder:
    order_id: str
    session_id: str
    edition_id: str
    receipt: IssueReceipt
    copies: dict[str, DeskCopy]

    def to_data(self):
        return {'order_id': self.order_id, 'session_id': self.session_id, 'edition_id': self.edition_id,
                'receipt': self.receipt.to_data(), 'copies': {desk: self.copies[desk].to_envelope() for desk in DESKS}}

    @classmethod
    def from_storage(cls, value):
        return cls(value['order_id'], value['session_id'], value['edition_id'],
                   IssueReceipt(**value['receipt']),
                   {desk: decode_desk_copy(value['copies'][desk]) for desk in DESKS})


class OrderLedger:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS issued_orders (
                order_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                exercise_id TEXT NOT NULL REFERENCES exercises(exercise_id),
                order_data BLOB NOT NULL
            )
        ''')

    def find_request(self, request_id):
        row = self.connection.execute('SELECT order_data FROM issued_orders WHERE request_id = ?',
                                      (request_id,)).fetchone()
        return self._decode(row)

    def save_issued(self, order):
        self.connection.execute('INSERT INTO issued_orders VALUES (?, ?, ?, ?)',
                                (order.order_id, order.receipt.request_id, order.receipt.exercise_id,
                                 json_bytes(order.to_data())))

    def read_order(self, order_id):
        row = self.connection.execute('SELECT order_data FROM issued_orders WHERE order_id = ?',
                                      (order_id,)).fetchone()
        return self._decode(row)

    @staticmethod
    def _decode(row):
        return None if row is None else IssuedOrder.from_storage(json.loads(row['order_data']))
