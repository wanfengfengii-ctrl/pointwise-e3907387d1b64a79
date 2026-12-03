import argparse

from press.intake import intake, read_intake
from press.journal import DeskJournal
from press.options import options
from press.placement import place
from service import (DESKS, BusinessError, ClassroomHTTPServer, JsonHandler, bind_database, connect,
                     desk_code, fields, write_transaction)


def initialize_desk(path, desk):
    desk_code(desk)
    with connect(path) as connection, write_transaction(connection):
        bind_database(connection, f'desk-{desk}')
        DeskJournal(connection).initialize()


def _render_intake(copy):
    return {'status': 'received', 'order_id': copy.order_id, 'desk': copy.desk, 'copy': copy.to_envelope()}


class DeskHandler(JsonHandler):
    def do_POST(self):
        self.handle_json(self.post, has_body=True)

    def do_GET(self):
        self.handle_json(self.get)

    def post(self, connection, parts, body):
        match parts:
            case ('intakes',):
                data = fields(body, 'desk', 'copy')
                return _render_intake(intake(connection, self.server.desk, data['desk'], data['copy']))
            case ('placements',):
                data = fields(body, 'order_id', 'option_id', 'submission_id')
                return place(connection, data['order_id'], data['option_id'], data['submission_id']).to_envelope()
        raise BusinessError(404, 'route_not_found', 'Unknown desk endpoint')

    def get(self, connection, parts, _body):
        match parts:
            case ('intakes', order_id):
                return _render_intake(read_intake(connection, order_id))
            case ('options', order_id):
                return options(connection, order_id).to_data()
        raise BusinessError(404, 'route_not_found', 'Unknown desk endpoint')


def serve_desk(path, desk, port=0):
    initialize_desk(path, desk)
    return ClassroomHTTPServer(path, port, DeskHandler, desk)


def main():
    parser = argparse.ArgumentParser(description='Offline classroom desk service')
    commands = parser.add_subparsers(dest='command', required=True)
    initialize = commands.add_parser('init')
    serve = commands.add_parser('serve')
    for command in (initialize, serve):
        command.add_argument('--db', required=True)
        command.add_argument('--desk', choices=DESKS, required=True)
    serve.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    if args.command == 'init':
        initialize_desk(args.db, args.desk)
        return
    with serve_desk(args.db, args.desk, args.port) as server:
        print(f'Desk {args.desk} listening on 127.0.0.1:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
