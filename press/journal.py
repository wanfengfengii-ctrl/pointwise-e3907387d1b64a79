import json

from issue.packages import decode_desk_copy
from press.receipts import decode_press_ticket
from service import BusinessError, json_bytes, write_transaction


class DeskJournal:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS desk_intakes (
                order_id TEXT PRIMARY KEY,
                copy_data BLOB NOT NULL
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS placements (
                order_id TEXT PRIMARY KEY REFERENCES desk_intakes(order_id),
                submission_id TEXT NOT NULL UNIQUE,
                ticket_data BLOB NOT NULL
            )
        ''')

    def store_intake(self, copy):
        with write_transaction(self.connection):
            original = self.read_copy(copy.order_id)
            if original is not None:
                if original != copy:
                    raise BusinessError(409, 'copy_conflict', 'A different copy is already on file for this order')
                return original
            self.connection.execute('INSERT INTO desk_intakes VALUES (?, ?)',
                                    (copy.order_id, json_bytes(copy.to_envelope())))
        return copy

    def read_copy(self, order_id):
        row = self.connection.execute('SELECT copy_data FROM desk_intakes WHERE order_id = ?',
                                      (order_id,)).fetchone()
        return None if row is None else decode_desk_copy(json.loads(row['copy_data']))

    def read_submission(self, submission_id):
        row = self.connection.execute('SELECT ticket_data FROM placements WHERE submission_id = ?',
                                      (submission_id,)).fetchone()
        return self._decode_ticket(row)

    def read_placement(self, order_id):
        row = self.connection.execute('SELECT ticket_data FROM placements WHERE order_id = ?',
                                      (order_id,)).fetchone()
        return self._decode_ticket(row)

    def record_placement(self, ticket):
        self.connection.execute('INSERT INTO placements VALUES (?, ?, ?)',
                                (ticket.order_id, ticket.submission_id, json_bytes(ticket.to_envelope())))

    @staticmethod
    def _decode_ticket(row):
        return None if row is None else decode_press_ticket(json.loads(row['ticket_data']))
