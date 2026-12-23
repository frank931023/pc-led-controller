"""
The 3D room and setups.

  GET  /room                       the 3D room page
  GET  /api/room/axes              the axis table (order = move order)
  GET  /api/room/survey            the rig as measured (mcc/rig_survey.json), in room cm: the axis table's source
  PATCH /api/room/survey/carts/<id>  change a cart's numbers: measured points, fixed position, choice places,
                                   rotation radius, offsets, tracked point (writes mcc/rig_survey.json)
  GET  /api/room/live              every axis's position, the current job, the devices
  POST /api/room/apply             move to a setup: {"name", "axes": {id: target}} or {"setup_id"}
  POST /api/room/move              move one axis: {"axis", "target"}
  GET  /api/room/carts/<id>/home   what Home of one cart sends (the confirmation shows it)
  POST /api/room/carts/<id>/home   Home one cart: its device's Home sequence, as a job
  GET  /api/room/jobs[/<id>]       setup jobs (poll one until state is done / error / aborted)
  POST /api/room/stop              stop the running job after the axis moving now (a queued one: cancel it)
  POST /api/room/jobs/<id>/run     run a queued job (one from ACQUA, "Ask before running" on): checked again
  POST /api/room/jobs/<id>/cancel  cancel a queued job (ACQUA gets "aborted")
  GET  /api/room/current           the newest job (running or finished) + simulation settings
  GET  /api/room/simulation        simulation settings, and the manual job waiting to be marked done
  POST /api/room/simulation        any of {"on": bool, "mode": "auto" | "manual", "speed": 1 … 100}
  POST /api/room/jobs/<id>/finish  simulation only: {"result": "done"} or {"result": "error", "error"}
  /api/room/setups[/<id>]          saved setups: list / create, read / update / delete; each listed with its
                                   problems on the rig as measured now (room/review.py), each saved with
                                   where its key points are (room/keypoints.py)

apply, move and home answer 202 right away with the job; the job runs in the background.
"""

from flask import Blueprint, render_template, request

from .. import services
from ..room import RoomError, SurveyError
from ..room.jobs import ACTIVE
from ..room.keypoints import key_points
from ..room.review import review
from ..setups import SetupError
from ..web import BAD_JSON, fail, json_object, ok

bp = Blueprint('room', __name__)


def _start(targets, name, source, check=False):
    """Start a job; check: only check and plan it (200, nothing moves)."""
    try:
        job = services.room.submit(targets, name=name, source=source, check=check)
    except RoomError as e:
        return fail(str(e), e.http_status, problems=e.problems)
    return (ok(job=job, check=True), 200) if check else (ok(job=job), 202)


@bp.get('/room')
def room_page():
    return render_template('room.html')


@bp.get('/api/room/axes')
def room_axes():
    return ok(axes=[a.view() for a in services.room.axes()], config=services.room.config.info())


@bp.get('/api/room/survey')
def room_survey():
    """The same survey the axis table is built from (an edited file shows up on the next request;
    a broken edit keeps the last good one and says why in config.error)."""
    survey = services.room.config.survey()
    if survey is None:
        return fail(f'rig_survey.json: {services.room.config.info()["error"]}', 500)
    return ok(survey=survey.view(), config=services.room.config.info())


@bp.patch('/api/room/survey/carts/<cart_id>')
def room_survey_cart(cart_id):
    """
    Any of {"points": {"x": [{"fw": 0, "cm": 32, "from": "left"}, ...]}, "fixed": {"y": 45},
    "places": {"cameras": {"left": {"x": 193.5}}}, "rotation_radius": 30, "offsets": {"speaker_height": 13},
    "tracked_point": {"distance": 15, "above": 57}}: the cart's Settings and the Tracked point block.
    Written to mcc/rig_survey.json (see RoomConfig.edit_cart); answers the new survey. Refused (409)
    while a job runs: the axis table it moves with would change under it.
    """
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    job = services.room.current()
    if job and job['state'] in ACTIVE:
        return fail('A job is running: save the numbers when it is over', 409)
    try:
        survey = services.room.config.edit_cart(cart_id, data)
    except SurveyError as e:
        return fail(str(e), 404 if str(e).startswith('No cart') else 400)
    except OSError as e:
        return fail(f'Could not write the survey: {e}', 500)
    return ok(survey=survey.view(), config=services.room.config.info())


@bp.get('/api/room/live')
def room_live():
    return ok(**services.room.snapshot())


@bp.post('/api/room/apply')
def room_apply():
    """
    Move the rig to a setup, one axis at a time in axis-table order.
    Either {"name": "...", "axes": {...}} (e.g. from ACQUA) or {"setup_id": "..."} (saved here).
    Optional "source" labels who asked (shown in the job); "check": true only checks and plans it
    (the same refusals, nothing moves).
    """
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    source = str(data.get('source') or 'api')[:32]
    check = data.get('check') is True
    if data.get('setup_id'):
        setup = services.setups.get(str(data['setup_id']))
        if setup is None:
            return fail('Setup not found', 404)
        return _start(setup.get('axes') or {}, setup.get('name'), source, check)
    return _start(data.get('axes'), str(data.get('name') or '')[:120], source, check)


@bp.post('/api/room/move')
def room_move():
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    axis = str(data.get('axis') or '')
    return _start({axis: data.get('target')}, f'Move {axis}', str(data.get('source') or 'ui')[:32],
                  data.get('check') is True)


@bp.get('/api/room/carts/<cart_id>/home')
def room_home_plan(cart_id):
    """What Home of this cart sends, in order (on the rig the Pi is asked for its Home sequence)."""
    simulated = services.room.sim.on
    try:
        cart, steps = services.room.home_steps(cart_id, simulated)
    except RoomError as e:
        return fail(str(e), e.http_status, problems=e.problems)
    return ok(cart=cart_id, device=cart.device, simulated=simulated,
              steps=[{'command': s['command'], 'label': s['label'], 'axis': s['axis'], 'seconds': s['seconds']}
                     for s in steps])


@bp.post('/api/room/carts/<cart_id>/home')
def room_home(cart_id):
    data = json_object() or {}
    try:
        job = services.room.home(cart_id, source=str(data.get('source') or 'ui')[:32])
    except RoomError as e:
        return fail(str(e), e.http_status, problems=e.problems)
    return ok(job=job), 202


@bp.get('/api/room/jobs')
def room_jobs():
    return ok(jobs=services.room.jobs())


@bp.get('/api/room/jobs/<job_id>')
def room_job(job_id):
    job = services.room.job(job_id)
    if job is None:
        return fail('Job not found (finished jobs are kept in memory only, the last 20)', 404)
    return ok(job=job)


@bp.post('/api/room/stop')
@bp.post('/api/room/jobs/<job_id>/stop')
def room_stop(job_id=None):
    """The axis moving now finishes (the firmware has no stop); the rest are skipped."""
    job = services.room.abort(job_id)
    if job is None:
        return fail('No setup is running', 409)
    return ok(job=job)


@bp.post('/api/room/jobs/<job_id>/run')
def room_run(job_id):
    """Run in the modal: the queued job is checked again, then starts (202). Refused, it stays queued."""
    try:
        job = services.room.approve(job_id)
    except RoomError as e:
        message = f'{e}: {"; ".join(e.problems)}' if e.problems else str(e)
        return fail(message, e.http_status, problems=e.problems)
    return ok(job=job), 202


@bp.post('/api/room/jobs/<job_id>/cancel')
def room_cancel(job_id):
    try:
        return ok(job=services.room.cancel(job_id))
    except RoomError as e:
        return fail(str(e), e.http_status)


# ----- simulation (no Pis yet) -----

@bp.route('/api/room/simulation', methods=['GET', 'POST'])
def room_simulation():
    """With simulation on, jobs send nothing to the Pis (see mcc/room/__init__.py)."""
    if request.method == 'POST':
        data = json_object()
        if data is None:
            return fail(*BAD_JSON)
        try:
            services.room.set_simulation(data.get('on'), data.get('mode'), data.get('speed'))
        except RoomError as e:
            return fail(str(e), e.http_status)
    return ok(**services.room.sim.settings(), job=services.room.waiting_job())


@bp.get('/api/room/current')
def room_current():
    """What the job window on every page polls: small, and no Pi is asked anything."""
    return ok(job=services.room.current(), simulation=services.room.sim.settings())


@bp.post('/api/room/jobs/<job_id>/finish')
def room_finish(job_id):
    """Answer a simulated job as if the rig had moved (done) or failed (error)."""
    data = json_object()
    if data is None or data.get('result') not in ('done', 'error'):
        return fail('Send {"result": "done"} or {"result": "error", "error": "why"}', 400)
    try:
        job = services.room.finish_simulated(job_id, data['result'] == 'done',
                                             str(data.get('error') or '')[:300])
    except RoomError as e:
        return fail(str(e), e.http_status)
    return ok(job=job)


# ----- saved setups -----

def _listed():
    """Every setup with its problems on the rig as measured now (checked on each list: the survey may
    have changed since it was saved)."""
    survey = services.room.config.survey()
    return [{**s, 'problems': review(survey, s) if survey else []} for s in services.setups.list()]


def _save(data, setup_id=None):
    """Save with where its key points are on the rig as measured now."""
    survey = services.room.config.survey()
    return services.setups.save(data, services.room.axes(), setup_id=setup_id,
                                key_points=(lambda values: key_points(survey, values)) if survey else None)


@bp.route('/api/room/setups', methods=['GET', 'POST'])
def room_setups():
    if request.method == 'GET':
        return ok(setups=_listed())
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    try:
        setup, dropped = _save(data)
    except SetupError as e:
        return fail(str(e), 400)
    return ok(setup=setup, dropped=dropped, setups=_listed()), 201


@bp.route('/api/room/setups/<setup_id>', methods=['GET', 'POST', 'DELETE'])
def room_setup(setup_id):
    store = services.setups
    method = request.method
    if method == 'DELETE':
        try:
            deleted = store.delete(setup_id)
        except SetupError as e:
            return fail(str(e), 403)
        if not deleted:
            return fail('Setup not found', 404)
        return ok(setups=_listed())
    if method == 'GET':
        setup = store.get(setup_id)
        return ok(setup=setup) if setup else fail('Setup not found', 404)
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    try:
        setup, dropped = _save(data, setup_id)
    except SetupError as e:
        status = 404 if 'not found' in str(e) else 403 if 'read only' in str(e) else 400
        return fail(str(e), status)
    return ok(setup=setup, dropped=dropped, setups=_listed())
