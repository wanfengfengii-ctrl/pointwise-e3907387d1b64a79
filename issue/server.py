import argparse

from finish.acceptance import finish
from finish.history import read
from finish.registry import FinishRegistry
from issue.ledger import OrderLedger
from issue.orders import get_issued_order, issue
from lesson.desks import initialize_desks, read_desk_pair, register_desks
from lesson.exercises import assign, initialize_exercises, read_exercise
from lesson.sessions import initialize_sessions, read_session, register_session
from proof.editions import freeze, read_edition
from proof.snapshots import EditionStore
from service import (BusinessError, ClassroomHTTPServer, JsonHandler, bind_database, connect, fields,
                     write_transaction)


def initialize_staff(path):
    with connect(path) as connection, write_transaction(connection):
        bind_database(connection, 'staff')
        EditionStore(connection).initialize()
        initialize_sessions(connection)
        initialize_desks(connection)
        initialize_exercises(connection)
        OrderLedger(connection).initialize()
        FinishRegistry(connection).initialize()


class StaffHandler(JsonHandler):
    def do_POST(self):
        self.handle_json(self.post, has_body=True)

    def do_GET(self):
        self.handle_json(self.get)

    def post(self, connection, parts, body):
        match parts:
            case ('editions',):
                return freeze(connection, body).to_data()
            case ('sessions',):
                return register_session(connection, body).to_data()
            case ('sessions', session_id, 'desks'):
                return register_desks(connection, session_id, body).to_data()
            case ('sessions', session_id, 'exercises'):
                return assign(connection, session_id, body).to_data()
            case ('orders',):
                data = fields(body, 'request_id', 'exercise_id')
                return issue(connection, data['request_id'], data['exercise_id']).to_data()
            case ('finish',):
                data = fields(body, 'order_id', 'tickets')
                return finish(connection, data['order_id'], data['tickets'])
        raise BusinessError(404, 'route_not_found', 'Unknown staff endpoint')

    def get(self, connection, parts, _body):
        match parts:
            case ('editions', edition_id):
                return read_edition(connection, edition_id).to_data()
            case ('sessions', session_id):
                session = read_session(connection, session_id).to_data()
                try:
                    session['desks'] = read_desk_pair(connection, session_id).labels
                except BusinessError as error:
                    if error.code != 'desks_not_registered':
                        raise
                    session['desks'] = None
                return session
            case ('exercises', exercise_id):
                return read_exercise(connection, exercise_id).to_data()
            case ('orders', order_id):
                return get_issued_order(connection, order_id).to_data()
            case ('finished', frame_id):
                return read(connection, frame_id)
        raise BusinessError(404, 'route_not_found', 'Unknown staff endpoint')


def serve_staff(path, port=8100):
    initialize_staff(path)
    return ClassroomHTTPServer(path, port, StaffHandler)


def main():
    parser = argparse.ArgumentParser(description='Classroom staff service')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init').add_argument('--db', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--db', required=True)
    serve.add_argument('--port', type=int, default=8100)
    args = parser.parse_args()
    if args.command == 'init':
        initialize_staff(args.db)
        return
    with serve_staff(args.db, args.port) as server:
        print(f'Staff listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
