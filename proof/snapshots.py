import json
from dataclasses import dataclass

from proof.frames import Frame, validate_frame
from proof.strips import Strip, validate_strips
from proof.trials import TrialRelation, validate_trials
from service import BusinessError, DESKS, identifier, json_bytes


@dataclass(frozen=True)
class EditionSnapshot:
    edition_id: str
    frame: Frame
    strips: dict[str, Strip]
    trials: TrialRelation

    def to_data(self):
        return {'edition_id': self.edition_id, 'frame': self.frame.to_data(),
                'strips': {desk: self.strips[desk].to_data() for desk in DESKS},
                'trials': self.trials.to_data()}


class EditionStore:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS editions (
                sequence INTEGER PRIMARY KEY,
                snapshot BLOB NOT NULL
            )
        ''')

    def append(self, frame, strips, trials):
        body = {'frame': frame.to_data(), 'strips': {desk: strips[desk].to_data() for desk in DESKS},
                'trials': trials.to_data()}
        sequence = self.connection.execute('INSERT INTO editions(snapshot) VALUES (?)',
                                           (json_bytes(body),)).lastrowid
        return EditionSnapshot(f'edition-{sequence}', frame, strips, trials)

    def get(self, edition_id):
        identifier(edition_id, 'edition id')
        if edition_id.startswith('edition-'):
            suffix = edition_id.removeprefix('edition-')
            row = self.connection.execute('SELECT sequence, snapshot FROM editions WHERE sequence = ?',
                                          (suffix,)).fetchone()
            if row is not None and edition_id == f'edition-{row["sequence"]}':
                body = json.loads(row['snapshot'])
                frame = validate_frame(body['frame'])
                strips = validate_strips(body['strips'], frame)
                return EditionSnapshot(edition_id, frame, strips, validate_trials(body['trials'], strips))
        raise BusinessError(404, 'edition_not_found', 'Frozen edition is missing')
