"""
The ⚙ Settings page: the link to ACQUA Automation (mcc/acqua.py).

  GET /api/settings/acqua   {"host", "token_set", "ask", "ready", "reports": the last job reports sent}
  PUT /api/settings/acqua   {"host": "<ACQUA's PC>", "token": "<token>", "ask": true}: any may be left
                            out; an empty token keeps the stored one, an empty host unbinds ACQUA;
                            ask: a job from ACQUA waits for Run / Cancel on a page (false: runs at once)
The token is never sent back.
"""

from flask import Blueprint

from .. import services
from ..acqua import LinkError
from ..web import BAD_JSON, fail, json_object, ok

bp = Blueprint('settings', __name__)


@bp.get('/api/settings/acqua')
def acqua_settings():
    return ok(acqua=services.acqua.view())


@bp.put('/api/settings/acqua')
def save_acqua_settings():
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    try:
        view = services.acqua.update(host=data.get('host'), token=data.get('token'), ask=data.get('ask'))
    except LinkError as e:
        return fail(str(e), 400)
    except OSError as e:
        return fail(f'Could not save: {e}', 500)
    return ok(acqua=view)
