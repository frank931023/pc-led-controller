"""
The test scripts on the Scripts page. Each one plays ACQUA Automation against the real
motion API (in simulation, so no Pi is needed) and checks what ACQUA would rely on. ACQUA only
names a setup, so the scripts send the example setups (e.g. the 14 MS Teams V5 ones) by their id,
with the token of the ⚙ Settings page.

Scripts never use fixed axis or setup names, so they keep working when the rig survey
(mcc/rig_survey.json) or the examples change. Add one by writing a function with @script.
"""

from .runner import Script

SCRIPTS = []


def script(script_id, name, description, mode='auto', max_speed=None, interactive=False):
    def register(fn):
        SCRIPTS.append(Script(script_id, name, description, fn, mode, max_speed, interactive))
        return fn
    return register


# ════════════════════════════════════════════════════════════════════════════
#  Helpers
# ════════════════════════════════════════════════════════════════════════════

def pick(ctx, min_steps=1):
    """The first example setup the control center would start now and that moves at least
    min_steps axes from where they are."""
    for setup in ctx.library_setups():
        answer = ctx.acqua.check(setup['id'])
        if answer.status == 200 and answer.body['steps'] >= min_steps:
            return setup
    ctx.require(False, f'an example setup that can start now and moves {min_steps}+ axes')
    return None


def send(ctx, setup_id):
    """POST a setup the way ACQUA does. Returns (job_id, job)."""
    ctx.step(f'POST /api/motion/jobs "{setup_id}"')
    answer = ctx.acqua.post(setup_id)
    ctx.require(answer.status == 202 and answer.body.get('job_id'),
                'accepted (HTTP 202 with a job_id)', f'HTTP {answer.status}: {answer.error}')
    return answer.body['job_id'], answer.body['job']


def finish(ctx, job_id, job, timeout=None):
    """Poll until the job ends; the run fails if it does not end in time."""
    final = ctx.acqua.wait(job_id, timeout or job['eta_seconds'] * 2 + 30)
    ctx.require(final is not None, 'the job ended in time')
    return final


def check_done(ctx, final, setup_id):
    ctx.check(final['state'] == 'done', 'ACQUA sees state "done"', f'{final["state"]}: {final["error"]}')
    ctx.check(final['setup_id'] == setup_id, 'the job names the setup ACQUA sent', repr(final['setup_id']))
    again = ctx.acqua.check(setup_id)
    ctx.check(again.status == 200 and again.body['steps'] == 0, 'every axis is where the setup says',
              f'HTTP {again.status}: {again.error or again.body.get("steps")} axes still to move')


# ════════════════════════════════════════════════════════════════════════════
#  Scripts
# ════════════════════════════════════════════════════════════════════════════

@script('one-setup', 'ACQUA sends one setup',
        'One setup change, end to end: check it, POST its setup_id, poll every second like ACQUA, '
        'and check it ends "done" with every axis where the setup says.')
def one_setup(ctx):
    setup = pick(ctx)
    job_id, job = send(ctx, setup['id'])
    check_done(ctx, finish(ctx, job_id, job), setup['id'])


@script('library-sequence', 'Every example setup, one after another',
        'A batch run: each example setup (e.g. the 14 MS Teams V5 ones) is checked, then sent only after '
        'the previous one is done, as ACQUA does between test items. A setup refused from where the '
        'rig is then fails the run with the reason.')
def library_sequence(ctx):
    setups = ctx.library_setups()
    ctx.require(setups, 'there are example setups to send')
    for number, setup in enumerate(setups, 1):
        ctx.log(f'Setup {number} of {len(setups)}')
        answer = ctx.acqua.check(setup['id'])
        if not ctx.check(answer.status == 200, f'"{setup["id"]}" can start', f'HTTP {answer.status}: {answer.error}'):
            continue
        job_id, job = send(ctx, setup['id'])
        check_done(ctx, finish(ctx, job_id, job), setup['id'])


@script('same-twice', 'The same setup twice',
        'The second time (sent in other letter case: names are not case sensitive), every axis is '
        'already in place: the job must be "done" at once without moving anything.')
def same_twice(ctx):
    setup = pick(ctx)
    job_id, job = send(ctx, setup['id'])
    check_done(ctx, finish(ctx, job_id, job), setup['id'])

    job_id, job = send(ctx, setup['id'].upper())
    ctx.check(job['state'] == 'done', 'done straight away', job['state'])
    ctx.check(job['progress']['total'] == 0, 'no axis moved', f'{job["progress"]["total"]} moves')
    check_done(ctx, finish(ctx, job_id, job), setup['id'].upper())


@script('move-fails', 'A move fails halfway',
        'The firmware answers "Exceeded Max travel." on the second axis. ACQUA must get state '
        '"error" with a readable reason, the axes after it must not move, and the failed '
        'axis must not be where the setup says.')
def move_fails(ctx):
    setup = pick(ctx, min_steps=2)
    ctx.room.sim.inject_fault(1, 'Exceeded Max travel.')
    ctx.log('Fault injected: the 2nd axis fails with "Exceeded Max travel."')
    job_id, job = send(ctx, setup['id'])
    final = finish(ctx, job_id, job)

    ctx.check(final['state'] == 'error', 'ACQUA sees state "error"', final['state'])
    error = final['error'] or ''
    ctx.check('Exceeded Max travel' in error, 'the error says what the firmware said', error)
    steps = ctx.room.job(job_id)['steps']
    failed = steps[1]
    ctx.check(failed['device'] in error and failed['command'] in error,
              'the error names the Pi and the command', error)
    ctx.check(steps[0]['state'] == 'done' and failed['state'] == 'failed',
              'axis 1 arrived, axis 2 failed', f'{steps[0]["state"]}, {failed["state"]}')
    ctx.check(all(s['state'] == 'skipped' for s in steps[2:]), 'every axis after it was skipped')
    ax = next(a for a in ctx.room.axes() if a.id == failed['axis'])
    ctx.check(ctx.room.room_value(ax, ctx.room.position(ax, simulated=True)) != failed['to'],
              'the failed axis is not where the setup says')


@script('stop-midway', 'Stop a setup halfway',
        'Stop is pressed while the second axis moves. The axis moving then finishes (the '
        'firmware has no stop), every axis after it is skipped, ACQUA sees "aborted".',
        max_speed=5)
def stop_midway(ctx):
    job_id, job = send(ctx, pick(ctx, min_steps=3)['id'])
    ctx.step('Waiting for the first axis to arrive')
    halfway = ctx.acqua.wait(job_id, job['eta_seconds'] * 2 + 30, until=lambda j: j['progress']['done'] >= 1)
    ctx.require(halfway and halfway['state'] == 'running', 'caught the job while it was moving',
                halfway and halfway['state'])

    ctx.step('POST /api/room/stop')
    ctx.check(ctx.acqua.stop().status == 200, 'stop accepted')
    final = finish(ctx, job_id, job)
    ctx.check(final['state'] == 'aborted', 'ACQUA sees state "aborted"', final['state'])
    ctx.check(bool(final['error']), 'with a reason ACQUA can record', repr(final['error']))
    states = [s['state'] for s in ctx.room.job(job_id)['steps']]
    ctx.check('pending' not in states and 'moving' not in states, 'nothing left half-done', ', '.join(states))
    ctx.check('skipped' in states, 'the axes not started were skipped', ', '.join(states))


@script('busy-409', 'A second setup while one is still moving',
        'Only one job at a time: a check or a second POST while the first runs must be refused with '
        '409 (ACQUA records it as "setup not applied"), and the first job is not disturbed.',
        mode='manual')
def busy_409(ctx):
    setup = pick(ctx)
    job_id, _ = send(ctx, setup['id'])
    ctx.check(ctx.acqua.get(job_id).body['job']['state'] == 'running', 'the first job is running')

    ctx.step('Check and POST a setup at once')
    for name, answer in (('check', ctx.acqua.check(setup['id'])), ('second job', ctx.acqua.post(setup['id']))):
        ctx.check(answer.status == 409, f'{name}: refused with HTTP 409', f'HTTP {answer.status}')
        ctx.check('still moving' in answer.error, f'{name}: the reason says a setup is still moving', answer.error)
    ctx.check(ctx.acqua.get(job_id).body['job']['state'] == 'running', 'the first job is still running')

    ctx.step('Stop the first job')
    ctx.acqua.stop()
    ctx.check(ctx.acqua.get(job_id).body['job']['state'] == 'aborted', 'the first job ended as "aborted"')


@script('bad-requests', 'Bad requests are refused',
        'Broken or impossible requests, and requests without the token: each must be refused with a '
        'clear reason, and no job may start (nothing moves).')
def bad_requests(ctx):
    setup_id = pick(ctx)['id']
    check = '/api/motion/check'
    cases = [
        ('no setup_id', {'request_id': '1'}, None, None, None, 400, 'setup_id is required'),
        ('setup_id with a space', {'setup_id': 'Teams V5'}, None, None, None, 400, 'setup_id:'),
        ('setup_id that is not text', {'setup_id': 12}, None, None, None, 400, 'setup_id is required'),
        ('a setup that does not exist', {'setup_id': 'no-such-setup'}, None, None, None, 404, 'No setup'),
        ('check: a setup that does not exist', {'setup_id': 'no-such-setup'}, None, check, None, 404, 'No setup'),
        ('a report_url that is not http', {'setup_id': setup_id, 'report_url': 'ftp://x/'}, None, None, None,
         400, 'report_url'),
        ('not JSON', None, 'this is not json', None, None, 400, 'JSON object'),
        ('no token', {'setup_id': setup_id}, None, None, {}, 401, 'token'),
        ('a wrong token', {'setup_id': setup_id}, None, None, {'Authorization': 'Bearer wrong-token'}, 401, 'token'),
        ('check: no token', {'setup_id': setup_id}, None, check, {}, 401, 'token'),
    ]
    before = ctx.room.current()
    for name, body, raw, path, headers, status, reason in cases:
        answer = ctx.acqua.send(body, raw, path=path or '/api/motion/jobs', headers=headers)
        ctx.check(answer.status == status and reason in answer.error,
                  f'{name}: HTTP {status} "{reason}…"', f'HTTP {answer.status}: {answer.error}')
    after = ctx.room.current()
    ctx.check((before or {}).get('id') == (after or {}).get('id'), 'no job was started')


@script('wait-for-person', 'Wait for you: Mark as done',
        'A manual simulated job: the job window pops up and waits. Click "Mark as done" (or '
        '"Mark as failed") there; ACQUA gets exactly that answer.',
        mode='manual', interactive=True)
def wait_for_person(ctx):
    setup = pick(ctx)
    job_id, job = send(ctx, setup['id'])
    ctx.log('The job window has popped up: click ✓ Mark as done (up to 5 minutes)')
    check_done(ctx, finish(ctx, job_id, job, timeout=300), setup['id'])
