from dataclasses import dataclass

from issue.eligibility import SafeChoices
from lesson.desks import DeskPair
from proof.frames import Frame, validate_frame
from proof.snapshots import EditionSnapshot
from proof.strips import Strip, validate_strip
from service import BusinessError, DESKS, desk_code, fields, identifier, open_envelope, seal_envelope, text


@dataclass(frozen=True)
class DeskCopy:
    order_id: str
    exercise_id: str
    session_id: str
    edition_id: str
    desk: str
    desk_name: str
    frame: Frame
    strip: Strip
    allowed: tuple[str, ...]

    def to_envelope(self):
        body = {'order_id': self.order_id, 'exercise_id': self.exercise_id,
                'session_id': self.session_id, 'edition_id': self.edition_id,
                'desk': self.desk, 'desk_name': self.desk_name, 'frame': self.frame.to_data(),
                'strip': self.strip.to_data(), 'allowed': list(self.allowed)}
        return seal_envelope('desk-copy', body)

    @property
    def copy_id(self):
        return self.to_envelope()['seal']


def seal_desk_copies(order_id, exercise_id, desks: DeskPair, edition: EditionSnapshot, choices: SafeChoices):
    return {desk: DeskCopy(order_id, exercise_id, desks.session_id, edition.edition_id,
                          desk, desks.labels[desk], edition.frame, edition.strips[desk], choices.by_desk[desk])
            for desk in DESKS}


def decode_desk_copy(value):
    try:
        data = open_envelope(value, 'desk-copy')
        fields(data, 'order_id', 'exercise_id', 'session_id', 'edition_id', 'desk', 'desk_name',
               'frame', 'strip', 'allowed')
        desk = desk_code(data['desk'])
        frame = validate_frame(data['frame'])
        strip = validate_strip(data['strip'], frame)
        raw_allowed = data['allowed']
        if not isinstance(raw_allowed, list) or not raw_allowed:
            raise BusinessError(400, 'invalid_copy', 'A desk copy needs at least one authorized option')
        allowed = tuple(identifier(choice, 'authorized option id') for choice in raw_allowed)
        if len(set(allowed)) != len(allowed) or any(strip.find(choice) is None for choice in allowed):
            raise BusinessError(400, 'invalid_copy', 'Authorized options are inconsistent with the strip')
        copy = DeskCopy(identifier(data['order_id'], 'order id'), identifier(data['exercise_id'], 'exercise id'),
                        identifier(data['session_id'], 'session id'), identifier(data['edition_id'], 'edition id'),
                        desk, text(data['desk_name'], 'desk name'), frame, strip, allowed)
        if copy.to_envelope() != value:
            raise BusinessError(400, 'invalid_copy', 'The sealed strip must use its canonical order')
    except BusinessError as error:
        raise BusinessError(400, 'invalid_copy', str(error)) from error
    return copy
