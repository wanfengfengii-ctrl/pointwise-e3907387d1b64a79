from dataclasses import dataclass

from press.intake import read_intake
from press.journal import DeskJournal
from press.receipts import PressTicket
from proof.strips import Overlap


@dataclass(frozen=True)
class OptionView:
    order_id: str
    desk: str
    options: tuple[Overlap, ...]
    placement: PressTicket | None

    def to_data(self):
        return {'order_id': self.order_id, 'desk': self.desk,
                'options': [option.to_data() for option in self.options],
                'placement': None if self.placement is None else self.placement.to_data()}


def options(connection, order_id):
    copy = read_intake(connection, order_id)
    permitted = set(copy.allowed)
    measured = tuple(option for option in copy.strip.options if option.id in permitted)
    return OptionView(order_id, copy.desk, measured, DeskJournal(connection).read_placement(order_id))
