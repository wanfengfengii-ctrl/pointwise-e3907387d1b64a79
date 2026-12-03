import json
from dataclasses import dataclass

from lesson.desks import read_desk_pair
from lesson.requirements import DeskRequirements, validate_requirements
from proof.editions import read_edition
from service import BusinessError, fields, identifier, json_bytes, write_transaction


@dataclass(frozen=True)
class Exercise:
    exercise_id: str
    session_id: str
    edition_id: str
    requirements: DeskRequirements

    def to_data(self):
        return {'exercise_id': self.exercise_id, 'session_id': self.session_id,
                'edition_id': self.edition_id, 'requirements': self.requirements.to_data()}


def initialize_exercises(connection):
    connection.execute('''
        CREATE TABLE IF NOT EXISTS exercises (
            exercise_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES desk_assignments(session_id),
            edition_id TEXT NOT NULL,
            requirements BLOB NOT NULL
        )
    ''')


def assign(connection, session_id, value):
    data = fields(value, 'exercise_id', 'edition_id', 'requirements')
    exercise_id = identifier(data['exercise_id'], 'exercise id')
    with write_transaction(connection):
        pair = read_desk_pair(connection, session_id)
        edition = read_edition(connection, data['edition_id'])
        requirements = validate_requirements(data['requirements'], edition, pair)
        exercise = Exercise(exercise_id, session_id, edition.edition_id, requirements)
        connection.execute('INSERT OR IGNORE INTO exercises VALUES (?, ?, ?, ?)',
                           (exercise_id, session_id, edition.edition_id, json_bytes(requirements.to_data())))
        if read_exercise(connection, exercise_id) != exercise:
            raise BusinessError(409, 'exercise_conflict', 'Exercise id already has a different assignment')
    return exercise


def read_exercise(connection, exercise_id):
    identifier(exercise_id, 'exercise id')
    row = connection.execute('SELECT * FROM exercises WHERE exercise_id = ?', (exercise_id,)).fetchone()
    if row is None:
        raise BusinessError(404, 'exercise_not_found', 'Exercise is missing')
    categories = {desk: tuple(values) for desk, values in json.loads(row['requirements']).items()}
    return Exercise(exercise_id, row['session_id'], row['edition_id'], DeskRequirements(categories))
