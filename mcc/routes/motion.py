"""
The motion API for ACQUA Automation (its docs/MCC_MOTION_API.md). ACQUA only names a setup; which
axes move, in what order, and every check before anything moves are decided here, by the same setup
job the 3D room's Apply uses.

  POST /api/motion/check         {"setup_id"}                              -> 200: it can run now
  POST /api/motion/jobs          {"setup_id", "request_id", "report_url"}  -> 202 {"job_id"}
  GET  /api/motion/jobs/<id>     -> {"job": {job_id, setup_id, request_id, state, error, ...}}

Every request needs "Authorization: Bearer <token>", the token of the ⚙ Settings page (mcc/acqua.py).
setup_id is a setup's id or name, case not counted (ACQUA's names: letters, digits, _ and -, 1–32,
starting with a letter or digit). Unknown fields are ignored. With "Ask before running" on (⚙
Settings), a job is "queued" until someone presses Run (it is checked again then) or Cancel in the
modal on a page; nobody within 5 minutes cancels it. When a job ends it is reported to ACQUA's PC
(mcc/acqua.py). A refusal is {"status": "error", "error": "<reason>"}: ACQUA shows that
text as the reason the setup was not applied.
"""

import re

from flask import Blueprint, request

from .. import services
from ..acqua import LinkError
from ..room import RoomError
from ..setups import SetupError
from ..web import BAD_JSON, fail, json_object, ok

bp = Blueprint('motion', __name__)

SETUP_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')       # ACQUA's NAME_RE (acqua/mccsettings.py)
STATES = {'queued': 'queued', 'running': 'running', 'aborting': 'running'}     # not ended yet
MAX_REQUEST_ID = 64


@bp.before_request
def acqua_only():
    refused = services.acqua.refuse(request.headers.get('Authorization'))
    if refused:
        return fail(*refused)
    return None


class Refused(Exception):
    def __init__(self, message, http_status, problems=()):
        super().__init__(message)
        self.http_status = http_status
        self.problems = list(problems)


def _setup(data):
    """The setup a request names. Raises Refused."""
    if data is None:
        raise Refused(*BAD_JSON)
    setup_id = data.get('setup_id')
    if not isinstance(setup_id, str) or not setup_id:
        raise Refused('setup_id is required', 400)
    if not SETUP_ID_RE.match(setup_id):
        raise Refused('setup_id: 1 to 32 letters, digits, _ or -, starting with a letter or digit', 400)
    try:
        setup = services.setups.find(setup_id)
    except SetupError as e:
        raise Refused(str(e), 409) from None
    if setup is None:
        raise Refused(f'No setup "{setup_id}" on the control center', 404)
    return setup


def _submit(setup, check, meta=None):
    try:
        return services.room.submit(setup.get('axes') or {}, name=setup.get('name') or setup['id'],
                                    source='acqua', check=check, meta=meta, ask=services.acqua.asks())
    except RoomError as e:
        message = f'{e}: {"; ".join(e.problems)}' if e.problems else str(e)
        raise Refused(message, e.http_status, e.problems) from None


def motion_view(job):
    """A setup job in the shape ACQUA polls for (it reads job_id, state and error)."""
    meta = job.get('meta') or {}
    steps = job['steps']
    view = {
        'job_id': job['id'],
        'setup_id': meta.get('setup_id'),
        'request_id': meta.get('request_id'),
        'label': job['name'],
        'state': STATES.get(job['state'], job['state']),
        'error': job['error'] if job['state'] in ('error', 'aborted') else None,
        'progress': {'done': sum(s['state'] == 'done' for s in steps), 'total': len(steps),
                     'unchanged': len(job['unchanged'])},
        'eta_seconds': job['eta'],
        'simulated': job['simulated'],
    }
    if job['state'] == 'aborted' and not view['error']:
        view['error'] = 'Stopped from the control center'
    if job['state'] not in STATES:
        # where every axis of the setup ended up (as far as the control center knows), per Pi
        view['positions'] = services.room.device_positions(set(job['targets']), job['simulated'])
    return view


@bp.post('/api/motion/check')
def check_setup():
    """Could this setup start now? Nothing moves; the same refusals as a job."""
    try:
        job = _submit(_setup(json_object()), check=True)
    except Refused as e:
        return fail(str(e), e.http_status, problems=e.problems)
    return ok(setup_id=json_object()['setup_id'], steps=len(job['steps']), eta_seconds=job['eta'])


@bp.post('/api/motion/jobs')
def create_job():
    data = json_object()
    try:
        setup = _setup(data)
        try:
            report_url = services.acqua.report_url(data.get('report_url'))
        except LinkError as e:
            raise Refused(str(e), 400) from None
        meta = {'setup_id': data['setup_id'], 'request_id': str(data.get('request_id') or '')[:MAX_REQUEST_ID] or None,
                'report_url': report_url}
        job = _submit(setup, check=False, meta=meta)
    except Refused as e:
        return fail(str(e), e.http_status, problems=e.problems)
    return ok(job_id=job['id'], job=motion_view(job)), 202


@bp.get('/api/motion/jobs/<job_id>')
def get_job(job_id):
    job = services.room.job(job_id)
    if job is None:
        return fail('No such job (jobs are kept in memory: the control center may have restarted)', 404)
    return ok(job=motion_view(job))
