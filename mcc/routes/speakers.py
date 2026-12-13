"""The camera lift cart's speaker array: plans for the 1 – 8 buttons (see mcc/speakers.py)."""

from flask import Blueprint, request

from .. import services, speakers
from ..web import fail, ok

bp = Blueprint('speakers', __name__)

CART = 'camera-lift'


def cart_of(pi_id, device):
    """The Pi's own report once it is online, else the inventory's."""
    return services.monitor.snapshot(pi_id).get('cart') or device.get('cart') or ''


@bp.get('/api/pi/<pi_id>/speakers')
def speaker_plans(pi_id):
    """
    What each speaker button sends. ?height_cm=140 plans for that height instead of the
    saved target. Nothing is sent: the page runs the commands one by one.
    """
    device = services.store.get(pi_id)
    if device is None:
        return fail('Pi not found', 404)
    if cart_of(pi_id, device) != CART:
        return fail('Only the camera lift cart carries the speaker array', 400)
    try:
        lift = speakers.lift_of(services.room.config.survey())
    except speakers.SpeakerError as e:
        return fail(f'The speaker elevator is not known: {e}', 503)
    cfg = speakers.settings(device.get('speakers'))
    height = cfg['target_cm']
    if request.args.get('height_cm') not in (None, ''):
        try:
            height = speakers.validate({'target_cm': request.args['height_cm']})['target_cm']
        except speakers.SpeakerError as e:
            return fail(f'height_cm: {e}', 400)
    plans, common = speakers.plans(height, cfg, lift)
    return ok(pi_id=pi_id, height_cm=height, settings=cfg, saved=speakers.clean(device.get('speakers')),
              plans=plans, common_reach_cm=common, lift=lift.view(),
              layout=[[r * speakers.COLUMNS + c + 1 for c in range(speakers.COLUMNS)] for r in range(speakers.ROWS)])
