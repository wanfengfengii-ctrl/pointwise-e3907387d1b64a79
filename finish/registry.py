import json
from dataclasses import dataclass

from press.receipts import PressTicket, decode_press_ticket
from service import BusinessError, DESKS, json_bytes, write_transaction


@dataclass(frozen=True)
class FinishedFrame:
    frame_id: str
    order_id: str
    edition_id: str
    tickets: dict[str, PressTicket]

    def to_data(self):
        return {'frame_id': self.frame_id, 'order_id': self.order_id, 'edition_id': self.edition_id,
                'tickets': {desk: self.tickets[desk].to_envelope() for desk in DESKS}}


class FinishRegistry:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS received_tickets (
                order_id TEXT NOT NULL REFERENCES issued_orders(order_id),
                desk TEXT NOT NULL CHECK (desk IN ('A', 'B')),
                ticket_data BLOB NOT NULL,
                PRIMARY KEY (order_id, desk)
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS finished_frames (
                frame_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL UNIQUE REFERENCES issued_orders(order_id),
                frame_data BLOB NOT NULL
            )
        ''')

    def transaction(self):
        return write_transaction(self.connection)

    def read_tickets(self, order_id):
        rows = self.connection.execute('SELECT desk, ticket_data FROM received_tickets WHERE order_id = ?',
                                       (order_id,))
        return {row['desk']: decode_press_ticket(json.loads(row['ticket_data'])) for row in rows}

    def store_ticket(self, ticket):
        data = json_bytes(ticket.to_envelope())
        row = self.connection.execute('SELECT ticket_data FROM received_tickets WHERE order_id = ? AND desk = ?',
                                      (ticket.order_id, ticket.desk)).fetchone()
        if row is None:
            self.connection.execute('INSERT INTO received_tickets VALUES (?, ?, ?)',
                                    (ticket.order_id, ticket.desk, data))
        elif row['ticket_data'] != data:
            raise BusinessError(409, 'ticket_conflict', 'A different original ticket is already on file for this desk')

    def save_finished(self, frame):
        self.connection.execute('INSERT INTO finished_frames VALUES (?, ?, ?)',
                                (frame.frame_id, frame.order_id, json_bytes(frame.to_data())))

    def get_frame(self, frame_id):
        row = self.connection.execute('SELECT frame_data FROM finished_frames WHERE frame_id = ?',
                                      (frame_id,)).fetchone()
        return self._decode_frame(row)

    def get_by_order(self, order_id):
        row = self.connection.execute('SELECT frame_data FROM finished_frames WHERE order_id = ?',
                                      (order_id,)).fetchone()
        return self._decode_frame(row)

    @staticmethod
    def _decode_frame(row):
        if row is None:
            return None
        data = json.loads(row['frame_data'])
        tickets = {desk: decode_press_ticket(data['tickets'][desk]) for desk in DESKS}
        return FinishedFrame(data['frame_id'], data['order_id'], data['edition_id'], tickets)
