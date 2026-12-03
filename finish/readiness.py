from dataclasses import dataclass

from press.receipts import PressTicket
from proof.trials import TrialRelation
from service import DESKS


@dataclass(frozen=True)
class Readiness:
    missing: tuple[str, ...]
    compatible: bool | None


def check_readiness(tickets: dict[str, PressTicket], trials: TrialRelation):
    missing = tuple(desk for desk in DESKS if desk not in tickets)
    if missing:
        return Readiness(missing, None)
    return Readiness((), trials.allows(tickets['A'].option.id, tickets['B'].option.id))
