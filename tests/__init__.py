import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from demo import REQUIREMENTS, RunningServer, load_sample
from issue.server import serve_staff
from press.server import serve_desk


def trial(left, right):
    return [{'desk': 'A', 'option_id': left}, {'desk': 'B', 'option_id': right}]


def crossed(*, same_category=False):
    data = load_sample()
    data['trials'] = [trial('left', 'right'), trial('right', 'left')]
    if same_category:
        data['strips']['A']['options'][1]['category'] = 'ordinary'
    return data


class ClassroomTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='classroom-test-')
        self.addCleanup(temp.cleanup)
        self.paths = {node: Path(temp.name) / f'{node}.sqlite' for node in ('staff', 'A', 'B')}
        self.live = {}
        self.addCleanup(self.shutdown)
        self.start('staff')
        self.register('weekend')

    def start(self, node):
        self.stop(node)
        if node == 'staff':
            server = serve_staff(self.paths[node], 0)
        else:
            server = serve_desk(self.paths[node], node, 0)
        self.live[node] = RunningServer(server)

    def stop(self, node):
        if node in self.live:
            self.live.pop(node).close()

    def shutdown(self):
        for node in tuple(self.live):
            self.stop(node)

    def call(self, node, method, path, data=None, *, status=200, error=None):
        actual, response = self.live[node].request(method, path, data)
        self.assertEqual(actual, status, (node, method, path, response))
        if error is not None:
            self.assertEqual(response['error'], error)
        return response

    def count(self, node, table):
        with closing(sqlite3.connect(self.paths[node])) as connection:
            return connection.execute(f'SELECT count(*) FROM {table}').fetchone()[0]

    def register(self, session):
        self.call('staff', 'POST', '/sessions', {'session_id': session, 'name': '课堂 ' + session})
        self.call('staff', 'POST', f'/sessions/{session}/desks', {'A': '甲桌', 'B': '乙桌'})

    def freeze(self, proof=None, **kwargs):
        return self.call('staff', 'POST', '/editions', load_sample() if proof is None else proof, **kwargs)

    def assign(self, edition_id, requirements=None, *, exercise='corner', session='weekend', **kwargs):
        return self.call('staff', 'POST', f'/sessions/{session}/exercises',
                         {'edition_id': edition_id, 'exercise_id': exercise,
                          'requirements': REQUIREMENTS if requirements is None else requirements}, **kwargs)

    def prepare(self, proof=None, requirements=None, *, exercise='corner', session='weekend'):
        edition = self.freeze(proof)
        self.assign(edition['edition_id'], requirements, exercise=exercise, session=session)
        return edition

    def issue(self, request_id='teacher-1', exercise='corner', **kwargs):
        return self.call('staff', 'POST', '/orders', {'request_id': request_id, 'exercise_id': exercise}, **kwargs)

    def intake(self, node, order, *, from_desk=None, target=None, **kwargs):
        return self.call(node, 'POST', '/intakes', {'desk': target or node,
                         'copy': order['copies'][from_desk or node]}, **kwargs)

    def options(self, node, order, **kwargs):
        return self.call(node, 'GET', f'/options/{order["order_id"]}', **kwargs)

    def press(self, node, order, option='right', submission=None, **kwargs):
        return self.call(node, 'POST', '/placements',
                         {'order_id': order['order_id'], 'option_id': option,
                          'submission_id': submission or f'{node}-{order["order_id"]}'}, **kwargs)

    def finish(self, order, tickets, **kwargs):
        return self.call('staff', 'POST', '/finish', {'order_id': order['order_id'], 'tickets': tickets}, **kwargs)

    def finish_read(self, frame_id, **kwargs):
        return self.call('staff', 'GET', f'/finished/{frame_id}', **kwargs)

    def offline_intake(self, order):
        self.stop('staff')
        for desk in ('A', 'B'):
            self.stop('B' if desk == 'A' else 'A')
            self.start(desk)
            self.intake(desk, order)
            self.stop(desk)

    def offline_tickets(self, order, *, a='right', b='right'):
        self.offline_intake(order)
        tickets = {}
        for desk, option in (('A', a), ('B', b)):
            self.start(desk)
            tickets[desk] = self.press(desk, order, option)
            self.stop(desk)
        self.start('staff')
        return tickets
