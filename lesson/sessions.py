from dataclasses import dataclass

from service import BusinessError, fields, identifier, text, write_transaction


@dataclass(frozen=True)
class Session:
    session_id: str
    name: str

    def to_data(self):
        return {'session_id': self.session_id, 'name': self.name}


def initialize_sessions(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            name TEXT NOT NULL
        )
    ''')


def register_session(connection, value):
    data = fields(value, 'session_id', 'name')
    session = Session(identifier(data['session_id'], 'session id'), text(data['name'], 'session name'))
    with write_transaction(connection):
        connection.execute('INSERT OR IGNORE INTO sessions VALUES (?, ?)',
                           (session.session_id, session.name))
        if read_session(connection, session.session_id) != session:
            raise BusinessError(409, 'session_conflict', 'Session id already names another session')
    return session


def read_session(connection, session_id):
    identifier(session_id, 'session id')
    row = connection.execute('SELECT name FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        raise BusinessError(404, 'session_not_found', 'Session is missing')
    return Session(session_id, row['name'])
