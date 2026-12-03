import json

from service import json_bytes, write_transaction


PENDING = 'pending'
FINISHED = 'finished'
CANCELLED = 'cancelled'


class SwapLedger:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS swaps (
                swap_id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL,
                peer_id TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'finished', 'cancelled')),
                local_member BLOB NOT NULL,
                peer_member BLOB,
                result_data BLOB
            )
        ''')
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS swap_order_refs (
                site_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                swap_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('pending', 'finished')),
                PRIMARY KEY (site_id, order_id)
            )
        ''')

    def transaction(self):
        return write_transaction(self.connection)

    def get(self, swap_id):
        row = self.connection.execute('SELECT * FROM swaps WHERE swap_id = ?', (swap_id,)).fetchone()
        return None if row is None else self._decode(row)

    def save_swap(self, swap_id, site_id, peer_id, status, local_member, peer_member=None, result=None):
        self.connection.execute(
            'INSERT INTO swaps VALUES (?, ?, ?, ?, ?, ?, ?)',
            (swap_id, site_id, peer_id, status, json_bytes(local_member),
             None if peer_member is None else json_bytes(peer_member),
             None if result is None else json_bytes(result)))

    def set_peer_member(self, swap_id, peer_member):
        self.connection.execute('UPDATE swaps SET peer_member = ? WHERE swap_id = ?',
                                (json_bytes(peer_member), swap_id))

    def update_result(self, swap_id, status, result):
        self.connection.execute('UPDATE swaps SET status = ?, result_data = ? WHERE swap_id = ?',
                                (status, json_bytes(result), swap_id))

    def mark_cancelled(self, swap_id):
        self.connection.execute('UPDATE swaps SET status = ? WHERE swap_id = ?', (CANCELLED, swap_id))

    def find_order(self, site_id, order_id):
        row = self.connection.execute(
            'SELECT swap_id, state FROM swap_order_refs WHERE site_id = ? AND order_id = ?',
            (site_id, order_id)).fetchone()
        return None if row is None else {'swap_id': row['swap_id'], 'state': row['state']}

    def hold_order(self, site_id, order_id, swap_id):
        self.connection.execute('INSERT INTO swap_order_refs VALUES (?, ?, ?, ?)',
                                (site_id, order_id, swap_id, PENDING))

    def finish_order(self, site_id, order_id):
        self.connection.execute('UPDATE swap_order_refs SET state = ? WHERE site_id = ? AND order_id = ?',
                                (FINISHED, site_id, order_id))

    def release_orders(self, swap_id):
        self.connection.execute('DELETE FROM swap_order_refs WHERE swap_id = ?', (swap_id,))

    @staticmethod
    def _decode(row):
        keys = row.keys()
        return {'swap_id': row['swap_id'], 'site_id': row['site_id'], 'peer_id': row['peer_id'],
                'status': row['status'], 'local_member': json.loads(row['local_member']),
                'peer_member': (None if 'peer_member' not in keys or row['peer_member'] is None
                                else json.loads(row['peer_member'])),
                'result': None if row['result_data'] is None else json.loads(row['result_data'])}
