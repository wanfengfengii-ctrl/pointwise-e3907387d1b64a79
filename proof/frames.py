from dataclasses import dataclass

from service import BusinessError, fields, text


def millimeters(value, label):
    if type(value) is not int or value <= 0:
        raise BusinessError(400, 'invalid_dimensions', f'{label} must be a positive integer in mm')
    return value


@dataclass(frozen=True)
class Frame:
    name: str
    edge_mm: int

    def to_data(self):
        return {'name': self.name, 'edge_mm': self.edge_mm}


def validate_frame(value):
    data = fields(value, 'name', 'edge_mm')
    return Frame(text(data['name'], 'frame name'), millimeters(data['edge_mm'], 'frame edge'))
