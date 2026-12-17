"""Talking to one Pi: connection test, its command catalog and log, sending a command, asking
where its axes are."""

import time

from flask import Blueprint, request

from .. import pi_client, positions, services
from ..dispatch import CommandError, resolve_timeout, run
from ..room import RoomError
from ..room.axes import CHANNELS, home_needed
from ..web import BAD_JSON, fail, json_object, ok

bp = Blueprint('commands', __name__)

MAX_COMMAND = 64
MAX_CHECKED = 10        # commands one home-check looks at (a speaker button sends two)


@bp.route('/api/pi/<pi_id>/test', methods=['GET', 'POST'])
def test_pi(pi_id):
    """Ask the Arduino to answer once. Response always carries pi_status."""
    monitor = services.monitor
    device = services.store.get(pi_id)
    if device is None:
        return fail('Pi not found', 404)
    if monitor.running(pi_id):
        # The serial port is taken; a ping would just wait and time out.
        return fail(f'Busy running {monitor.running(pi_id)}', 409, pi_status=monitor.status(pi_id))

    try:
        body = pi_client.ping(device)
    except pi_client.PiError as e:
        monitor.set(pi_id, e.pi_status)
        return fail(str(e), e.http_status, pi_status=monitor.status(pi_id))

    monitor.set(pi_id, pi_client.ONLINE)
    return ok(pi_id=pi_id, pi_status=pi_client.ONLINE, message='Connection successful', pi_response=body)


@bp.get('/api/pi/<pi_id>/commands')
def command_catalog(pi_id):
    """The Pi's firmware command catalog (buttons, timeouts, home sequence)."""
    device = services.store.get(pi_id)
    if device is None:
        return fail('Pi not found', 404)
    try:
        catalog = pi_client.commands(device)
    except pi_client.PiError as e:
        return fail(str(e), e.http_status)
    return ok(pi_id=pi_id, **{k: catalog.get(k) for k in ('cart', 'cart_label', 'groups', 'home_sequence', 'default_timeout')})


@bp.get('/api/pi/<pi_id>/log')
def command_log(pi_id):
    """
    The Pi's own log of its last commands with the Arduino's answers (the Devices page's command
    list): every command it ran, sent from here, a Live / ACQUA job, the Pi's page or anywhere else,
    including the one running now with the lines so far.
    """
    device = services.store.get(pi_id)
    if device is None:
        return fail('Pi not found', 404)
    try:
        body = pi_client.command_log(device)
    except pi_client.PiError as e:
        if e.pi_http == 404:
            return fail('This Pi runs an older version without a command log: '
                        'redeploy it (ansible-playbook site.yml)', 404, outdated=True)
        return fail(str(e), e.http_status)
    return ok(pi_id=pi_id, log=body.get('log') or [], running=body.get('running'),
              now=body.get('now') or time.time())


@bp.get('/api/pi/<pi_id>/home-check')
def home_check(pi_id):
    """
    Which of ?command=SXMA,500&command=ESP,120 would move an axis that is not homed since the
    Arduino last restarted (absolute moves and fixed positions; see axes.home_needed). The
    Devices page asks before sending those. Nothing is sent.

    "Homed" is what the control center saw: a Home sent from the Pi's own page is not seen,
    so this is a warning, never a block.
    """
    if services.store.get(pi_id) is None:
        return fail('Pi not found', 404)
    room = services.room
    room.sync_sessions([pi_id])
    unhomed = []
    for cmd in request.args.getlist('command')[:MAX_CHECKED]:
        ch = home_needed(cmd)
        if ch and not room.state.homed(pi_id, ch):
            unhomed.append({'command': cmd, 'channel': ch, 'axis': CHANNELS[ch].title,
                            'home_command': CHANNELS[ch].home})
    return ok(pi_id=pi_id, unhomed=unhomed)


@bp.post('/api/pi/<pi_id>/positions')
def check_positions(pi_id):
    """
    Ask every axis of this device where it is (SXP, RP, EGP, TP...): a position means it is
    homed, and the room records it (homed + that position). Nothing moves. Each axis is known,
    needs_home or no_answer: see mcc/positions.py.
    """
    try:
        return ok(**positions.check(pi_id))
    except RoomError as e:
        return fail(str(e), e.http_status)


@bp.post('/api/pi/<pi_id>/command')
def send_command(pi_id):
    """
    Send one firmware command, e.g. {"command": "SXMA,500", "timeout": 40}.
    timeout (seconds) is optional; without it the Pi's own COMMAND_TIMEOUT is used.
    """
    if services.store.get(pi_id) is None:
        return fail('Pi not found', 404)

    data = json_object()
    if data is None:
        return fail(*BAD_JSON)

    cmd = str(data.get('command', '')).strip()
    if not cmd:
        return fail('Missing command', 400)
    if len(cmd) > MAX_COMMAND or any(c in cmd for c in '\r\n'):
        # ⚠ The Pi appends "\n" and writes the string as-is: an embedded newline would
        # send two commands while the Pi waits for only one OK, desyncing the link.
        return fail(f'Command must be one line, at most {MAX_COMMAND} characters', 400)

    timeout, error = resolve_timeout(pi_id, data.get('timeout'))
    if error:
        return fail(error, 400)

    # A setup job owns its devices until it ends: a manual move in between would put an
    # axis somewhere the job does not expect.
    job = services.room.job_holding(pi_id)
    if job:
        return fail(f'A setup is moving this device ("{job}"); wait for it or stop it in the 3D room',
                    409, busy=True)

    try:
        body = run(pi_id, cmd, timeout)
    except CommandError as e:
        return fail(str(e), e.http_status, pi_status=services.monitor.status(pi_id), busy=e.busy)
    return ok(pi_id=pi_id, command=cmd, pi_response=body)
