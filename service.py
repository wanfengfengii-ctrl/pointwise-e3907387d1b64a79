import hashlib
import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit


DESKS = ('A', 'B')


class BusinessError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def fields(value, *names):
    if not isinstance(value, dict) or set(value) != set(names):
        raise BusinessError(400, 'invalid_input', f'Expected fields: {", ".join(names)}')
    return value


def text(value, label):
    if (not isinstance(value, str) or not value or value.strip() != value
            or any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF
                   for ch in value)):
        raise BusinessError(400, 'invalid_input', f'{label} must be nonempty text')
    return value


def identifier(value, label):
    value = text(value, label)
    if '/' in value or value in ('.', '..'):
        raise BusinessError(400, 'invalid_input', f'{label} must identify one path segment')
    return value


def desk_code(value):
    if value not in DESKS:
        raise BusinessError(400, 'wrong_desk', 'Expected desk A or B')
    return value


def json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def seal_envelope(kind, body):
    payload = {'version': 1, 'kind': kind, 'body': body}
    return {**payload, 'seal': hashlib.sha256(json_bytes(payload)).hexdigest()}


def open_envelope(value, kind):
    packet = fields(value, 'version', 'kind', 'body', 'seal')
    if (type(packet['version']) is not int or packet['version'] != 1
            or packet['kind'] != kind or not isinstance(packet['body'], dict)):
        raise BusinessError(400, 'invalid_input', f'Expected a version 1 {kind} envelope')
    expected = seal_envelope(kind, packet['body'])['seal']
    if packet['seal'] != expected:
        raise BusinessError(400, 'invalid_input', f'{kind} seal is inconsistent')
    return packet['body']


@contextmanager
def connect(path):
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('PRAGMA foreign_keys = ON')
        yield connection
    finally:
        connection.close()


@contextmanager
def write_transaction(connection):
    connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def bind_database(connection, role):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS database_role (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            role TEXT NOT NULL
        )
    ''')
    connection.execute('INSERT OR IGNORE INTO database_role VALUES (1, ?)', (role,))
    current = connection.execute('SELECT role FROM database_role WHERE singleton = 1').fetchone()
    if current['role'] != role:
        raise BusinessError(409, 'db_role_conflict', 'This database belongs to another service')


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f'Invalid JSON constant {value}')


class ClassroomHTTPServer(ThreadingHTTPServer):
    def __init__(self, db_path, port, handler, desk=None):
        self.db_path = db_path
        self.desk = desk
        super().__init__(('127.0.0.1', port), handler)


class JsonHandler(BaseHTTPRequestHandler):
    def log_request(self, code='-', size='-'):
        pass

    def handle_json(self, route, *, has_body=False):
        try:
            path = urlsplit(self.path)
            if path.query or not path.path.startswith('/'):
                raise BusinessError(404, 'route_not_found', 'Unknown endpoint')
            parts = tuple(unquote(part, errors='strict') for part in path.path[1:].split('/'))
            body = self.read_json() if has_body else None
            with connect(self.server.db_path) as connection:
                result = route(connection, parts, body)
        except BusinessError as error:
            self.send_json(error.status, {'error': error.code, 'message': str(error)})
        except (UnicodeError, ValueError, RecursionError):
            self.send_json(400, {'error': 'invalid_input', 'message': 'Invalid JSON or path encoding'})
        except sqlite3.Error as error:
            self.log_error('Database operation failed: %s', error)
            self.send_json(503, {'error': 'database_unavailable', 'message': 'Database operation failed'})
        else:
            if isinstance(result, tuple):
                self.send_json(result[0], result[1])
            else:
                self.send_json(200, result)

    def read_json(self):
        if self.headers.get_content_type() != 'application/json':
            raise BusinessError(415, 'invalid_content_type', 'Expected application/json')
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 8 * 1024 * 1024:
            raise BusinessError(400, 'invalid_input', 'Expected a JSON body of at most 8 MiB')
        return json.loads(self.rfile.read(length).decode('utf-8'),
                          object_pairs_hook=_json_object, parse_constant=_reject_constant)

    def send_json(self, status, value):
        body = json_bytes(value)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
