from finish.registry import FinishRegistry
from service import BusinessError, DESKS, identifier


def render_finished_frame(frame):
    return {**frame.to_data(), 'status': 'finished',
            'placements': {desk: frame.tickets[desk].to_data() for desk in DESKS}}


def read(connection, frame_id):
    identifier(frame_id, 'finished frame id')
    frame = FinishRegistry(connection).get_frame(frame_id)
    if frame is None:
        raise BusinessError(404, 'frame_not_found', 'Finished frame is missing')
    return render_finished_frame(frame)
