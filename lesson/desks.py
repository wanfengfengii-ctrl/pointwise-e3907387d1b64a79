from dataclasses import dataclass

from lesson.sessions import read_session
from service import BusinessError, DESKS, fields, text, write_transaction


@dataclass(frozen=True)
class DeskPair:
    session_id: str
    labels: dict[str, str]

    def to_data(self):
        return {'session_id': self.session_id, 'desks': dict(self.labels)}


def initialize_desks(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS desk_assignments (
            session_id TEXT PRIMARY KEY REFERENCES sessions(session_id),
            a_label TEXT NOT NULL,
            b_label TEXT NOT NULL
        )
    ''')


def register_desks(connection, session_id, value):
    data = fields(value, *DESKS)
    labels = {desk: text(data[desk], f'desk {desk} label') for desk in DESKS}
    with write_transaction(connection):
        read_session(connection, session_id)
        connection.execute('INSERT OR IGNORE INTO desk_assignments VALUES (?, ?, ?)',
                           (session_id, labels['A'], labels['B']))
        pair = read_desk_pair(connection, session_id)
        if pair.labels != labels:
            raise BusinessError(409, 'desk_assignment_conflict', 'This session already has its desk pair')
    return pair


def read_desk_pair(connection, session_id):
    read_session(connection, session_id)
    row = connection.execute('SELECT a_label, b_label FROM desk_assignments WHERE session_id = ?',
                             (session_id,)).fetchone()
    if row is None:
        raise BusinessError(404, 'desks_not_registered', 'Register both desks before assigning exercises')
    return DeskPair(session_id, {'A': row['a_label'], 'B': row['b_label']})
