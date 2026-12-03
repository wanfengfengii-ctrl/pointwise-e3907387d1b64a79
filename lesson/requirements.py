from dataclasses import dataclass

from lesson.desks import DeskPair
from proof.snapshots import EditionSnapshot
from service import BusinessError, DESKS, fields, text


@dataclass(frozen=True)
class DeskRequirements:
    categories: dict[str, tuple[str, ...]]

    def to_data(self):
        return {desk: list(self.categories[desk]) for desk in DESKS}


def validate_requirements(value, edition: EditionSnapshot, desks: DeskPair):
    data = fields(value, *DESKS)
    required = {}
    for desk in desks.labels:
        requested = data[desk]
        if not isinstance(requested, list) or not requested:
            raise BusinessError(400, 'invalid_requirements', f'Desk {desk} must require at least one category')
        categories = {text(category, 'required category') for category in requested}
        available = {option.category for option in edition.strips[desk].options}
        if categories - available:
            raise BusinessError(400, 'invalid_requirements', f'Desk {desk} has unknown required categories')
        required[desk] = tuple(sorted(categories))
    return DeskRequirements(required)
