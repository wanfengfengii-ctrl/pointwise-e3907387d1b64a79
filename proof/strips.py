from dataclasses import dataclass

from proof.frames import Frame, millimeters
from service import BusinessError, DESKS, fields, identifier, text


@dataclass(frozen=True)
class Overlap:
    id: str
    category: str
    mm: int

    def to_data(self):
        return {'id': self.id, 'category': self.category, 'mm': self.mm}


@dataclass(frozen=True)
class Strip:
    name: str
    width_mm: int
    options: tuple[Overlap, ...]

    def to_data(self):
        return {'name': self.name, 'width_mm': self.width_mm,
                'options': [option.to_data() for option in self.options]}

    def find(self, option_id):
        return next((option for option in self.options if option.id == option_id), None)


def validate_overlap(value):
    data = fields(value, 'id', 'category', 'mm')
    return Overlap(identifier(data['id'], 'option id'), text(data['category'], 'category'),
                   millimeters(data['mm'], 'overlap'))


def fits_paper(frame: Frame, strip: Strip, overlap: Overlap):
    return 0 < overlap.mm <= min(frame.edge_mm, strip.width_mm)


def validate_strip(value, frame):
    data = fields(value, 'name', 'width_mm', 'options')
    if not isinstance(data['options'], list) or not data['options']:
        raise BusinessError(400, 'invalid_input', 'Each strip needs measured overlap options')
    options = tuple(sorted(map(validate_overlap, data['options']), key=lambda option: option.id))
    if len({option.id for option in options}) != len(options):
        raise BusinessError(400, 'invalid_input', 'Duplicate option id on a strip')
    strip = Strip(text(data['name'], 'strip name'), millimeters(data['width_mm'], 'strip width'), options)
    if any(not fits_paper(frame, strip, option) for option in strip.options):
        raise BusinessError(400, 'invalid_dimensions', 'An overlap exceeds the frame edge or strip width')
    return strip


def validate_strips(value, frame):
    strips = fields(value, *DESKS)
    return {desk: validate_strip(strips[desk], frame) for desk in DESKS}
