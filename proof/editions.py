from dataclasses import dataclass

from proof.frames import Frame, validate_frame
from proof.snapshots import EditionStore
from proof.strips import Strip, validate_strips
from proof.trials import validate_trials
from service import fields


@dataclass(frozen=True)
class ProofDraft:
    frame: Frame
    strips: dict[str, Strip]
    trial_input: object


def prepare_draft(value):
    data = fields(value, 'frame', 'strips', 'trials')
    frame = validate_frame(data['frame'])
    return ProofDraft(frame, validate_strips(data['strips'], frame), data['trials'])


def freeze(connection, value):
    draft = prepare_draft(value)
    trials = validate_trials(draft.trial_input, draft.strips)
    return EditionStore(connection).append(draft.frame, draft.strips, trials)


def read_edition(connection, edition_id):
    return EditionStore(connection).get(edition_id)
