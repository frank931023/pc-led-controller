"""
What the 3D room's Live mode relies on, end to end, without hardware:

  - the sample rig survey (tests/rig_survey_sample.json, a frozen copy of the real one) with pi-01 (camera lift, E) and pi-02 (front
    ceiling cart, SX / SY / SZ / R) online, moved through POST /api/room/move exactly as the
    Live controls do; an axis with estimated numbers never moves for real
  - rails whose home switch is at the far end (Home leaves them at their maximum)
  - choices: a table folds with TF and opens by setting its height (TO)
  - the firmware answers that must stop a job, and what they tell the user
  - the command the confirmation dialog shows is the command that is sent (live.js is run in node)
  - the 3D page loads three.js from the image, not from the internet
"""
import json
import os
import re
import subprocess

import pytest

from helpers import ROOT, SAMPLE_SURVEY, finished, motion, motion_finished, needs_node, read_text
from mcc import pi_client, services
from mcc.room import Room, RoomConfig, RoomState, Simulation, firmware_failure, load_survey
from mcc.room.jobs import check_targets

from conftest import short_sleep

ESTIMATED = {'rearCeiling.y', 'frontTable.y', 'rearTable.y'}


@pytest.fixture
def today(rig, tmp_path, monkeypatch):
    """The rig fixture, but with the sample rig survey (a copy: tests may edit it)."""
    path = tmp_path / 'today_survey.json'
    path.write_text(read_text(SAMPLE_SURVEY), encoding='utf-8')
    monkeypatch.setattr(services, 'room', Room(RoomConfig(str(path)), RoomState(str(tmp_path / 'today_state.json')),
                                               Simulation(str(tmp_path / 'today_sim.json')), sleep=short_sleep))
    rig.path = path
    return rig


def move(rig, axis, target, check=False):
    """What a Live control sends after OK in the confirmation (check: what it asks first)."""
    return rig.client.post('/api/room/move', json={'axis': axis, 'target': target, 'source': '3d', 'check': check})


def live(rig):
    return rig.client.get('/api/room/live').get_json()


# ═════════════════════════ the sample rig ═════════════════════════

def test_only_measured_axes_are_ready(today):
    snap = live(today)
    assert {aid for aid, a in snap['axes'].items() if not a['ready']} == ESTIMATED
    assert set(snap['devices']) == {f'pi-0{i}' for i in range(1, 8)}
    assert snap['devices']['pi-01']['status'] == 'online'


def test_camera_elevator_moves_straight_there_without_homing(today):
    today.ready()
    resp = move(today, 'cameraLift.z', 63.6)
    assert resp.status_code == 202, resp.get_json()
    job = finished(today, resp.get_json()['job']['id'])
    assert job['state'] == 'done'
    assert today.commands() == ['ESP,120']
    a = live(today)['axes']['cameraLift.z']
    assert a['known'] and a['value'] == pytest.approx(63.6, abs=0.1) and not a['estimated']


@pytest.mark.parametrize('target, command', [(26, 'ESP,82'), (125, 'ESP,182'), (80, 'ESP,137')])
def test_camera_elevator_ends_of_its_travel(today, target, command):
    """26 cm and 125 cm are where the bottom of the lowest speakers was measured at ESP 82 / 182."""
    today.ready('pi-01 E')
    services.room.read_position('pi-01', 'E', 120)                    # Check all positions: away from both ends
    job = finished(today, move(today, 'cameraLift.z', target).get_json()['job']['id'])
    assert job['state'] == 'done' and today.commands() == [command]


def test_below_the_elevator_travel_is_refused_before_anything_moves(today):
    resp = move(today, 'cameraLift.z', 25.9)
    assert resp.status_code == 400 and 'outside 26' in json.dumps(resp.get_json())
    assert today.sent == []


def test_ceiling_rail_not_homed_is_refused_and_nothing_is_sent(today):
    resp = move(today, 'frontCeiling.x', 32)
    assert resp.status_code == 409
    assert resp.get_json()['problems'] == ['Not homed: frontCeiling.x (pi-02 SXH)']
    assert today.sent == []                                           # no SXH behind anyone's back
    snap = live(today)['axes']['frontCeiling.x']
    assert snap['ready'] and not snap['homed']                        # the Live control is locked


def test_ceiling_rail_moves_once_homed_by_hand(today):
    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')                                        # Home on the Devices page
    assert live(today)['axes']['frontCeiling.x']['homed']
    job = finished(today, move(today, 'frontCeiling.x', 42).get_json()['job']['id'])
    assert job['state'] == 'done'
    assert today.commands('pi-02') == ['SXMA,101']                    # 10 cm from the home end (32 cm)
    today.sent.clear()
    finished(today, move(today, 'frontCeiling.x', 32).get_json()['job']['id'])
    assert today.commands('pi-02') == ['SXMA,0']


def test_each_ceiling_axis_needs_its_own_home(today):
    today.ready('pi-02 SX', 'pi-02 SZ')
    today.home('pi-02', 'SXH')
    resp = move(today, 'frontCeiling.z', 100)
    assert resp.status_code == 409                                    # Z is not homed by X's Home
    assert resp.get_json()['problems'] == ['Not homed: frontCeiling.z (pi-02 SZH)']
    resp = move(today, 'frontCeiling.x', 32)
    assert resp.status_code == 409                                    # nor does X move while Z is not known
    assert resp.get_json()['problems'] == ['Front ceiling cart: Z not known']
    today.home('pi-02', 'SZH')
    finished(today, move(today, 'frontCeiling.z', 100).get_json()['job']['id'])
    assert today.commands('pi-02') == ['SZMA,325']


def test_calibrate_counts_as_homed(today):
    today.ready('pi-02 SX')
    today.home('pi-02', 'SXC')                                        # Calibrate finds the home switch too
    resp = move(today, 'frontCeiling.z', 100)                         # ... but ends at the far end: not known,
    assert resp.status_code == 409 and resp.get_json()['problems'] == ['Front ceiling cart: X not known']
    assert move(today, 'frontCeiling.x', 32, check=True).status_code == 200      # except by a move of X itself
    services.room.read_position('pi-02', 'SX', 2150)                  # Check all positions
    assert move(today, 'frontCeiling.z', 100).status_code == 202


def test_estimated_axis_is_refused_with_the_reason(today):
    resp = move(today, 'rearCeiling.y', 100)                          # its far end is only estimated
    assert resp.status_code == 503
    assert resp.get_json()['problems'] == ['Estimated in rig_survey.json, measure them first: rearCeiling.y']
    assert today.sent == []


def test_pi_without_an_ip_yet_is_refused(today):
    services.store.inventory.set('pi-03')                             # in the inventory, no IP yet
    resp = move(today, 'rearCeiling.x', 30)
    assert resp.status_code == 503
    assert any('no IP address' in p for p in resp.get_json()['problems'])


def test_offline_pi_is_refused(today):
    services.monitor.set('pi-02', pi_client.OFFLINE)
    resp = move(today, 'frontCeiling.x', 32)
    assert resp.status_code == 503 and any('offline' in p for p in resp.get_json()['problems'])
    assert today.sent == []


def test_no_arduino_is_refused(today):
    services.monitor.set('pi-01', pi_client.NO_ARDUINO)
    resp = move(today, 'cameraLift.z', 63.6)
    assert resp.status_code == 503 and any('no-arduino' in p for p in resp.get_json()['problems'])


def test_a_button_command_running_on_the_pi_is_busy(today):
    services.monitor.try_begin('pi-02', 'SYH')                        # e.g. Home pressed on the Devices page
    try:
        resp = move(today, 'frontCeiling.x', 32)
        assert resp.status_code == 409 and 'SYH' in json.dumps(resp.get_json())
    finally:
        services.monitor.end('pi-02')


def test_second_move_while_one_runs_is_refused(today, monkeypatch):
    import threading
    gate = threading.Event()
    real = pi_client.send_command

    def slow(device, command, timeout):
        gate.wait(2)
        return real(device, command, timeout)

    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', slow)
    first = move(today, 'frontCeiling.x', 42)                        # Home left it at 32 cm
    assert first.status_code == 202
    second = move(today, 'cameraLift.z', 63.6)
    assert second.status_code == 409 and 'still moving' in second.get_json()['error']
    gate.set()
    assert finished(today, first.get_json()['job']['id'])['state'] == 'done'


def test_snapshot_shows_the_axis_moving_while_it_moves(today, monkeypatch):
    import threading
    gate = threading.Event()
    real = pi_client.send_command

    def slow(device, command, timeout):
        if command.startswith('SXMA'):
            gate.wait(2)
        return real(device, command, timeout)

    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', slow)
    job_id = move(today, 'frontCeiling.x', 57).get_json()['job']['id']
    from helpers import wait_until
    snap = wait_until(lambda: (lambda s: s if s['job']['steps'][0]['state'] == 'moving' else None)(live(today)),
                      what='step moving')
    assert snap['job']['state'] == 'running'
    assert snap['axes']['frontCeiling.x']['estimated'] is True
    gate.set()
    assert finished(today, job_id)['state'] == 'done'
    a = live(today)['axes']['frontCeiling.x']
    assert a['value'] == pytest.approx(57, abs=0.1) and not a['estimated'] and a['known']


def test_arduino_restart_makes_positions_unknown_until_homed_again(today):
    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    finished(today, move(today, 'frontCeiling.x', 32).get_json()['job']['id'])
    today.session['pi-02'] = 's2'                                    # e.g. USB re-plugged
    a = live(today)['axes']['frontCeiling.x']
    assert not a['known'] and not a['homed']
    today.sent.clear()
    assert move(today, 'frontCeiling.x', 42).status_code == 409 and today.sent == []
    today.ready()                                                     # every rail of pi-02 homed again
    finished(today, move(today, 'frontCeiling.x', 42).get_json()['job']['id'])
    assert today.commands('pi-02') == ['SXMA,101']


def test_not_calibrated_axis_fails_with_a_clear_message(today):
    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    today.failing['SXMA,101'] = ['Max Travel = -1', 'Exceeded Max travel.']
    job = finished(today, move(today, 'frontCeiling.x', 42).get_json()['job']['id'])
    assert job['state'] == 'error'
    assert 'not calibrated' in job['error'] and 'send SXC once from Custom command' in job['error']
    assert not live(today)['axes']['frontCeiling.x']['known']        # it may have stopped anywhere


def test_target_beyond_the_real_travel_reports_the_travel(today):
    today.ready('pi-02 SY')
    today.home('pi-02', 'SYH')
    today.failing['SYMA,3454'] = ['Max Travel = 2150', 'Exceeded Max travel.']
    job = finished(today, move(today, 'frontCeiling.y', 400).get_json()['job']['id'])
    assert job['state'] == 'error' and 'Max Travel = 2150 mm' in job['error']


def test_limit_switch_error_fails_the_job(today):
    today.ready('pi-02 SZ')
    today.home('pi-02', 'SZH')
    today.failing['SZMA,325'] = ['limit switch timeout on pin 7']
    job = finished(today, move(today, 'frontCeiling.z', 100).get_json()['job']['id'])
    assert job['state'] == 'error' and 'limit switch timeout' in job['error']
    assert not live(today)['axes']['frontCeiling.z']['known']        # it may have stopped anywhere


def test_a_failed_home_does_not_count(today):
    today.failing['SZH'] = ['limit switch timeout on pin 7']
    today.client.post('/api/pi/pi-02/command', json={'command': 'SZH'})
    assert not live(today)['axes']['frontCeiling.z']['homed']
    assert move(today, 'frontCeiling.z', 100).status_code == 409


def test_pi_timeout_fails_the_job_and_keeps_the_device(today, monkeypatch):
    def timeout(device, command, t):
        raise pi_client.PiError('TIMEOUT_NO_TERMINAL', pi_client.NO_ARDUINO, 502)

    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', timeout)
    job = finished(today, move(today, 'frontCeiling.x', 42).get_json()['job']['id'])
    assert job['state'] == 'error' and 'TIMEOUT_NO_TERMINAL' in job['error']
    assert services.monitor.running('pi-02') is None                  # lock released


def test_stop_lets_the_moving_axis_finish_and_skips_the_rest(today, monkeypatch):
    import threading
    gate = threading.Event()
    real = pi_client.send_command

    def slow(device, command, timeout):
        if command == 'ESP,120':
            gate.wait(2)
        return real(device, command, timeout)

    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', slow)
    job_id = today.client.post('/api/room/apply', json={
        'name': 'two', 'axes': {'cameraLift.z': 63.6, 'frontCeiling.x': 42}}).get_json()['job']['id']
    assert today.client.post('/api/room/stop').status_code == 200
    gate.set()
    job = finished(today, job_id)
    assert job['state'] == 'aborted'
    # axis-table order: the front ceiling cart comes first in rig_survey.json
    assert [s['axis'] for s in job['steps']] == ['frontCeiling.x', 'cameraLift.z']
    assert [s['state'] for s in job['steps']] == ['done', 'skipped']
    assert 'ESP,120' not in today.commands('pi-01')


def test_live_positions_survive_a_control_center_restart(today, tmp_path):
    today.ready('pi-02 SX')
    today.home('pi-02', 'SXH')
    finished(today, move(today, 'frontCeiling.x', 57).get_json()['job']['id'])
    reborn = Room(RoomConfig(str(today.path)), RoomState(str(tmp_path / 'today_state.json')),
                  Simulation(None), sleep=short_sleep)
    by_id = {a.id: a for a in reborn.axes()}
    assert reborn.position(by_id['frontCeiling.x']) == 251


def test_simulation_on_never_sends_anything(today):
    today.client.post('/api/room/simulation', json={'on': True, 'mode': 'auto', 'speed': 100})
    services.room.home_all_simulated()
    job = finished(today, move(today, 'frontCeiling.x', 42).get_json()['job']['id'])
    assert job['state'] == 'done' and job['simulated'] and today.sent == []


# ═════════════════════════ rails that home at their far end ═════════════════════════

def test_home_at_the_far_end_leaves_the_rail_at_its_maximum(today):
    """Front ceiling Y homes at its maximum: after SYH it is at firmware 3975 = 452 cm, not 0."""
    today.ready('pi-02 SY')
    today.home('pi-02', 'SYH')
    a = live(today)['axes']['frontCeiling.y']
    assert a['known'] and a['value'] == pytest.approx(452)
    job = apply_and_finish(today, {'frontCeiling.y': 452})
    assert job['steps'] == [] and today.commands() == []              # already there
    finished(today, move(today, 'frontCeiling.y', 105).get_json()['job']['id'])     # level with the HAT (at Home)
    assert today.commands('pi-02') == ['SYMA,501']


def apply_and_finish(rig, axes):
    return finished(rig, rig.client.post('/api/room/apply', json={'name': 'x', 'axes': axes}).get_json()['job']['id'])


def test_far_end_home_from_acqua_motion_api(today):
    """A setup ACQUA names runs as Apply does, wherever Home is."""
    today.ready('pi-02 SY')
    today.home('pi-02', 'SYH')
    resp = motion(today, {'frontCeiling.y': 55 + 1000 * 397 / 3975})
    assert resp.status_code == 202, resp.get_json()
    job = motion_finished(today, resp.get_json()['job_id'])
    assert job['state'] == 'done' and today.commands('pi-02')[-1] == 'SYMA,1000'
    assert live(today)['axes']['frontCeiling.y']['value'] == pytest.approx(55 + 1000 * 397 / 3975, abs=0.01)


def test_acqua_cannot_put_the_front_ceiling_cart_behind_the_hat(today):
    """Y order (rig_survey.json): Front ceiling >= HAT >= Rear ceiling; the HAT is at 105 cm (Home)."""
    today.ready('pi-02 SY')
    today.home('pi-02', 'SYH')
    resp = motion(today, {'frontCeiling.y': 55 + 250 * 397 / 3975})
    assert resp.status_code == 400 and today.commands() == []
    assert 'behind HAT cart — Y at 105 cm' in resp.get_json()['problems'][0]


# ═════════════════════════ firmware answers ═════════════════════════

@pytest.mark.parametrize('lines, result, expect', [
    (['OK'], 'OK', None),
    (['Calling move x', 'OK'], 'OK', None),
    (['Max Travel = -1', 'Exceeded Max travel.', 'ERROR'], 'ERROR', 'not calibrated'),
    (['Max Travel = 2150', 'Exceeded Max travel.', 'ERROR'], 'ERROR', 'Max Travel = 2150 mm'),
    (['Exceeded Max travel.', 'ERROR'], 'ERROR', 'calibrate this axis first'),
    (['limit switch timeout on pin 5', 'ERROR'], 'ERROR', 'SXMA,5: limit switch timeout on pin 5'),
    (['Range must be between 82cm to 182cm'], 'ERROR', 'SXMA,5: Range must be between 82cm to 182cm'),
    (['ERROR'], 'ERROR', 'the firmware answered ERROR'),
])
def test_firmware_answers(lines, result, expect):
    failure = firmware_failure('SXMA,5', {'arduino_result': result, 'arduino_response': lines})
    assert (failure is None) if expect is None else (expect in failure)


# ═════════════════════════ the confirmation shows the real command ═════════════════════════

def _live_js_functions():
    src = read_text('static', 'room', 'live.js')
    funcs = [re.search(r'export function %s\(.*?\n}\n' % name, src, re.S).group(0).replace('export ', '')
             for name in ('roundHalfEven', 'firmwareValue', 'moveCommand', 'choicesSetBy', 'setupTargets', 'setupSteps')]
    return '\n'.join(funcs)


@needs_node
def test_confirmation_command_matches_what_is_sent():
    """Run live.js's moveCommand in node for many targets on every bundled axis, choices included,
    and compare with the command the server would send."""
    cases = []
    for ax in load_survey(SAMPLE_SURVEY).axes():
        if ax.is_choice:
            targets = list(ax.options)
        else:
            steps = 200
            targets = [ax.min + (ax.max - ax.min) * i / steps for i in range(steps + 1)]
            # values that land exactly on .5 of a firmware unit (where JS and Python round differently)
            targets += [ax.to_room(n + 0.5) for n in range(-3, 4)]
            targets = [t for t in targets if ax.min <= t <= ax.max]
        cases.append({'ax': ax.view(), 'targets': targets, 'expect': [ax.move_command(t) for t in targets]})
    script = _live_js_functions() + '''
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const bad = [];
for (const c of cases) c.targets.forEach((t, i) => {
  const got = moveCommand(c.ax, t);
  if (got !== c.expect[i]) bad.push([c.ax.id, t, got, c.expect[i]]);
});
console.log(JSON.stringify(bad));
'''
    out = subprocess.run(['node', '-e', script], input=json.dumps(cases), capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == []


@needs_node
def test_the_moves_a_setup_lists_are_what_apply_sends_in_its_order():
    """live.js setupSteps (the Moves box): the axes Apply moves, in its order (axis-table order; a
    table open is its height's move, a table folded leaves its height out), with the same commands."""
    by_id = {a.id: a for a in load_survey(SAMPLE_SURVEY).axes()}
    axes = {aid: a.view() for aid, a in by_id.items()}
    setups = [
        {'frontCeiling.y': 300, 'hat.x': 200, 'hat.rot': 30, 'frontTable.table': 'open', 'frontTable.top': 74},
        {'rearTable.table': 'folded', 'rearTable.top': 74, 'cameraLift.cameras': 'left', 'cameraLift.z': 60},
        {'cameraLift.z': 60, 'frontCeiling.x': 100},       # given out of order: moved in axis-table order
    ]
    cases = []
    for values in setups:
        wanted = check_targets(by_id, values)
        expect = [[ax.id, ax.move_command(wanted[ax.id])] for ax in by_id.values()
                  if ax.id in wanted and not (ax.is_choice and ax.options[wanted[ax.id]] is None)]
        cases.append({'values': values, 'expect': expect})
    script = _live_js_functions() + '''
const { axes, cases } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map((c) => setupSteps(axes, c.values).map(([id, v]) => [id, moveCommand(axes[id], v)]))));
'''
    out = subprocess.run(['node', '-e', script], input=json.dumps({'axes': axes, 'cases': cases}),
                         capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [c['expect'] for c in cases]


@needs_node
def test_setting_a_table_height_opens_the_table_in_the_page_too():
    """live.js choicesSetBy: what the 3D room sets with an axis is what the rig does (TO opens)."""
    axes = {a.id: a.view() for a in load_survey(SAMPLE_SURVEY).axes()}
    script = _live_js_functions() + '''
const axes = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(['frontTable.top', 'rearTable.top', 'hat.z'].map((id) =>
  choicesSetBy(axes, id).map(([c, option]) => [c.id, option]))));'''
    out = subprocess.run(['node', '-e', script], input=json.dumps(axes), capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [[['frontTable.table', 'open']], [['rearTable.table', 'open']], []]


@needs_node
def test_round_half_even_matches_python():
    values = [x / 2 for x in range(-21, 22)] + [130.49999999999997, 130.50000000000003, -0.5, 0.5]
    script = _live_js_functions() + '''
const v = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(v.map(roundHalfEven)));'''
    out = subprocess.run(['node', '-e', script], input=json.dumps(values), capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [round(x) for x in values]


def test_axis_view_tells_the_page_how_to_build_the_command(today):
    views = {v['id']: v for v in today.client.get('/api/room/axes').get_json()['axes']}
    lift = views['cameraLift.z']
    assert (lift['move_key'], lift['home_command'], lift['unit']) == ('ESP', None, 'cm')
    assert lift['scale'] == pytest.approx(100 / 99) and lift['origin'] == pytest.approx(26 - 82 * 99 / 100)
    x = views['frontCeiling.x']
    assert (x['move_key'], x['home_command'], x['origin']) == ('SXMA', 'SXH', 32)
    assert x['scale'] == pytest.approx(2746 / 273)
    table = views['frontTable.table']
    assert (table['unit'], table['move_key'], table['options'], table['by']) == (
        'choice', None, {'folded': 'TF', 'open': None}, {'open': 'frontTable.top'})
    assert views['frontCeiling.rot']['unit'] == 'deg' and views['frontCeiling.rot']['short'] == 'Rotation'
    # the page shows the options in the file's order (JSON keys are not sorted)
    raw = today.client.get('/api/room/axes').get_data(as_text=True)
    assert raw.index('"top":"RT"') < raw.index('"bottom":"RB"')


def test_live_js_has_no_leftover_old_command_names():
    src = read_text('static', 'room', 'live.js')
    assert "}M," not in src and 'ax.ch}H' not in src and "'no-ip'" in src


# ═════════════════════════ the page itself ═════════════════════════

def test_room_page_loads_three_js_from_the_image(today):
    html = today.client.get('/room').get_data(as_text=True)
    assert 'unpkg.com' not in html
    paths = re.findall(r'"(/static/vendor/[^"]+)"', html)
    assert len(paths) == 2
    for p in paths:
        local = os.path.join(ROOT, p.lstrip('/').split('?')[0])
        assert os.path.exists(local), local
    for addon in ('controls/OrbitControls.js', 'renderers/CSS2DRenderer.js'):
        resp = today.client.get('/static/vendor/three-0.169.0/examples/jsm/' + addon)
        assert resp.status_code == 200
        resp.close()
    resp = today.client.get('/static/vendor/three-0.169.0/build/three.module.js')
    assert resp.status_code == 200 and b"REVISION = '169'" in resp.get_data()
    resp.close()


def test_every_three_import_is_vendored():
    imports = set()
    for name in os.listdir(os.path.join(ROOT, 'static', 'room')):
        if name.endswith('.js'):
            src = read_text('static', 'room', name)
            imports |= set(re.findall(r"from 'three/addons/([^']+)'", src))
    for addon in imports:
        assert os.path.exists(os.path.join(ROOT, 'static', 'vendor', 'three-0.169.0', 'examples', 'jsm', addon)), addon


def test_vendored_three_is_not_excluded_from_the_image():
    ignored = read_text('.dockerignore').split()
    assert not any(i.strip('/') in ('static', 'static/vendor') for i in ignored)


# ═════════════════════════ Devices page: what a command result is called ═════════════════════════

@needs_node
@pytest.mark.parametrize('response, text', [
    ({'arduino_result': 'OK', 'arduino_response': ['Calling move x', 'OK']}, 'Done'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['Max Travel = -1', 'Exceeded Max travel.', 'ERROR']}, 'Not calibrated'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['Max Travel = 2150', 'Exceeded Max travel.', 'ERROR']}, 'Out of range'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['Range must be between 82cm to 182cm']}, 'Out of range'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['limit switch timeout on pin 5', 'ERROR']}, 'Error'),
])
def test_devices_page_names_the_result(response, text):
    src = read_text('static', 'js', 'devices.js')
    funcs = ''.join(re.search(rf'function {name}\(.*?\n}}\n', src, re.S).group(0)
                    for name in ('resultLabel', 'interpretResult'))
    script = funcs + "\nconsole.log(interpretResult(JSON.parse(require('fs').readFileSync(0, 'utf8'))).text);"
    out = subprocess.run(['node', '-e', script], input=json.dumps(response), capture_output=True, text=True, check=True)
    assert out.stdout.strip() == text
