"""
What the 3D room's Live mode relies on, end to end, without hardware:

  - today's real wiring: the bundled room.json with pi-01 (camera elevator, E) and pi-02
    (front ceiling cart, SX / SY / SZ) marked verified, moved through POST /api/room/move
    exactly as the Live sliders do
  - `reverse` rails (home switch at the max end)
  - the firmware answers that must stop a job, and what they tell the user
  - the command the confirmation dialog shows is the command that is sent (live.js is run in node)
  - the 3D page loads three.js from the image, not from the internet
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from helpers import finished
from mcc import pi_client, services
from mcc.room import Axis, Room, RoomConfig, RoomConfigError, RoomState, Simulation, firmware_failure, parse_axes

from conftest import short_sleep

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = ('speakers.lift', 'micRig1.x', 'micRig1.z', 'micRig1.h')      # pi-01 E, pi-02 SX / SY / SZ


def bundled_rows():
    return json.load(open(services.BUNDLED_ROOM, encoding='utf-8'))


@pytest.fixture
def today(rig, tmp_path, monkeypatch):
    """The rig fixture, but with the bundled axis table where only today's axes are verified
    (what data/room.json will look like after checking pi-01 and pi-02 on the rig)."""
    data = bundled_rows()
    for row in data['axes']:
        row['verified'] = row['id'] in TODAY
    path = tmp_path / 'today_room.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(services, 'room', Room(RoomConfig([str(path)]), RoomState(str(tmp_path / 'today_state.json')),
                                               Simulation(str(tmp_path / 'today_sim.json')), sleep=short_sleep))
    rig.path = path
    return rig


def move(rig, axis, target):
    """What a Live slider sends after OK in the confirmation."""
    return rig.client.post('/api/room/move', json={'axis': axis, 'target': target, 'source': '3d'})


def live(rig):
    return rig.client.get('/api/room/live').get_json()


# ═════════════════════════ today's wiring ═════════════════════════

def test_today_only_the_checked_axes_are_ready(today):
    snap = live(today)
    ready = sorted(aid for aid, a in snap['axes'].items() if a['ready'])
    assert ready == sorted(TODAY)
    assert set(snap['devices']) >= {'pi-01', 'pi-02'}
    assert snap['devices']['pi-01']['status'] == 'online'


def test_camera_elevator_moves_straight_there_without_homing(today):
    resp = move(today, 'speakers.lift', 1.2)
    assert resp.status_code == 202, resp.get_json()
    job = finished(today, resp.get_json()['job']['id'])
    assert job['state'] == 'done'
    assert today.commands() == ['ESP,120']
    assert job['steps'][0]['homed_first'] is False
    a = live(today)['axes']['speakers.lift']
    assert a['known'] and a['value'] == pytest.approx(1.2) and not a['estimated']


@pytest.mark.parametrize('target, command', [(0.82, 'ESP,82'), (1.8, 'ESP,180'), (1.305, 'ESP,130')])
def test_camera_elevator_ends_of_its_travel(today, target, command):
    job = finished(today, move(today, 'speakers.lift', target).get_json()['job']['id'])
    assert job['state'] == 'done' and today.commands() == [command]


def test_below_the_elevator_travel_is_refused_before_anything_moves(today):
    resp = move(today, 'speakers.lift', 0.81)
    assert resp.status_code == 400 and 'outside 0.82' in json.dumps(resp.get_json())
    assert today.sent == []


def test_ceiling_rail_not_homed_is_refused_and_nothing_is_sent(today):
    resp = move(today, 'micRig1.x', 0.0)
    assert resp.status_code == 409
    assert resp.get_json()['problems'] == ['Not homed: micRig1.x (pi-02 SXH)']
    assert today.sent == []                                           # no SXH behind anyone's back
    snap = live(today)['axes']['micRig1.x']
    assert snap['ready'] and not snap['homed']                        # the Live slider is locked


def test_ceiling_rail_moves_once_homed_by_hand(today):
    today.home('pi-02', 'SXH')                                        # Home on the Devices page
    assert live(today)['axes']['micRig1.x']['homed']
    job = finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
    assert job['state'] == 'done'
    assert today.commands('pi-02') == ['SXMA,1100']                   # min -1.1 m = home switch
    today.sent.clear()
    finished(today, move(today, 'micRig1.x', -1.0).get_json()['job']['id'])
    assert today.commands('pi-02') == ['SXMA,100']


def test_each_ceiling_axis_needs_its_own_home(today):
    today.home('pi-02', 'SXH')
    finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
    assert move(today, 'micRig1.h', 1.0).status_code == 409           # Z is not homed by X's Home
    today.home('pi-02', 'SZH')
    today.sent.clear()
    finished(today, move(today, 'micRig1.h', 1.0).get_json()['job']['id'])
    assert today.commands('pi-02') == ['SZMA,300']


def test_calibrate_counts_as_homed(today):
    today.home('pi-02', 'SXC')                                        # Calibrate finds the home switch too
    assert move(today, 'micRig1.x', 0.0).status_code == 202


def test_unverified_axis_is_refused_with_the_reason(today):
    resp = move(today, 'hats.z', 0.0)                                 # pi-05: no SD card yet
    assert resp.status_code == 503
    assert any('hats.z' in p and 'verified' in p for p in resp.get_json()['problems'])
    assert today.sent == []


def test_pi_without_an_ip_yet_is_refused(today):
    data = json.loads(today.path.read_text(encoding='utf-8'))
    for row in data['axes']:
        if row['id'] == 'micRig2.x':
            row['verified'] = True                                    # pretend: but pi-03 has no IP
    today.path.write_text(json.dumps(data), encoding='utf-8')
    os.utime(today.path, None)
    services.store.inventory.set('pi-03')
    resp = move(today, 'micRig2.x', 0.0)
    assert resp.status_code == 503
    assert any('no IP address' in p for p in resp.get_json()['problems'])


def test_offline_pi_is_refused(today):
    services.monitor.set('pi-02', pi_client.OFFLINE)
    resp = move(today, 'micRig1.x', 0.0)
    assert resp.status_code == 503 and any('offline' in p for p in resp.get_json()['problems'])
    assert today.sent == []


def test_no_arduino_is_refused(today):
    services.monitor.set('pi-01', pi_client.NO_ARDUINO)
    resp = move(today, 'speakers.lift', 1.2)
    assert resp.status_code == 503 and any('no-arduino' in p for p in resp.get_json()['problems'])


def test_a_button_command_running_on_the_pi_is_busy(today):
    services.monitor.try_begin('pi-02', 'SYH')                        # e.g. Home pressed on the Devices page
    try:
        resp = move(today, 'micRig1.x', 0.0)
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

    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', slow)
    first = move(today, 'micRig1.x', 0.0)
    assert first.status_code == 202
    second = move(today, 'speakers.lift', 1.2)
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

    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', slow)
    job_id = move(today, 'micRig1.x', 0.5).get_json()['job']['id']
    from helpers import wait_until
    snap = wait_until(lambda: (lambda s: s if s['job']['steps'][0]['state'] == 'moving' else None)(live(today)),
                      what='step moving')
    assert snap['job']['state'] == 'running'
    assert snap['axes']['micRig1.x']['estimated'] is True
    gate.set()
    assert finished(today, job_id)['state'] == 'done'
    a = live(today)['axes']['micRig1.x']
    assert a['value'] == pytest.approx(0.5) and not a['estimated'] and a['known']


def test_arduino_restart_makes_positions_unknown_until_homed_again(today):
    today.home('pi-02', 'SXH')
    finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
    today.session['pi-02'] = 's2'                                    # e.g. USB re-plugged
    a = live(today)['axes']['micRig1.x']
    assert not a['known'] and not a['homed']
    today.sent.clear()
    assert move(today, 'micRig1.x', 0.0).status_code == 409 and today.sent == []
    today.home('pi-02', 'SXH')
    finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
    assert today.commands('pi-02') == ['SXMA,1100']


def test_not_calibrated_axis_fails_with_a_clear_message(today):
    today.home('pi-02', 'SXH')
    today.failing['SXMA,1100'] = ['Max Travel = -1', 'Exceeded Max travel.']
    job = finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
    assert job['state'] == 'error'
    assert 'not calibrated' in job['error'] and 'send SXC once from Custom command' in job['error']
    assert not live(today)['axes']['micRig1.x']['known']             # it may have stopped anywhere


def test_target_beyond_the_real_travel_reports_the_travel(today):
    today.home('pi-02', 'SYH')
    today.failing['SYMA,2500'] = ['Max Travel = 2150', 'Exceeded Max travel.']
    job = finished(today, move(today, 'micRig1.z', 1.2).get_json()['job']['id'])
    assert job['state'] == 'error' and 'Max Travel = 2150 mm' in job['error']


def test_limit_switch_error_fails_the_job(today):
    today.home('pi-02', 'SZH')
    today.failing['SZMA,300'] = ['limit switch timeout on pin 7']
    job = finished(today, move(today, 'micRig1.h', 1.0).get_json()['job']['id'])
    assert job['state'] == 'error' and 'limit switch timeout' in job['error']
    assert not live(today)['axes']['micRig1.h']['known']             # it may have stopped anywhere


def test_a_failed_home_does_not_count(today):
    today.failing['SZH'] = ['limit switch timeout on pin 7']
    today.client.post('/api/pi/pi-02/command', json={'command': 'SZH'})
    assert not live(today)['axes']['micRig1.h']['homed']
    assert move(today, 'micRig1.h', 1.0).status_code == 409


def test_pi_timeout_fails_the_job_and_keeps_the_device(today, monkeypatch):
    def timeout(device, command, t):
        raise pi_client.PiError('TIMEOUT_NO_TERMINAL', pi_client.NO_ARDUINO, 502)

    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', timeout)
    job = finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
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

    today.home('pi-02', 'SXH')
    monkeypatch.setattr(pi_client, 'send_command', slow)
    job_id = today.client.post('/api/room/apply', json={
        'name': 'two', 'axes': {'speakers.lift': 1.2, 'micRig1.x': 0.0}}).get_json()['job']['id']
    assert today.client.post('/api/room/stop').status_code == 200
    gate.set()
    job = finished(today, job_id)
    assert job['state'] == 'aborted'
    assert [s['state'] for s in job['steps']] == ['done', 'skipped']
    assert today.commands('pi-02') == []


def test_live_positions_survive_a_control_center_restart(today, tmp_path):
    today.home('pi-02', 'SXH')
    finished(today, move(today, 'micRig1.x', 0.25).get_json()['job']['id'])
    reborn = Room(RoomConfig([str(today.path)]), RoomState(str(tmp_path / 'today_state.json')),
                  Simulation(None), sleep=short_sleep)
    by_id = {a.id: a for a in reborn.axes()}
    assert reborn.position(by_id['micRig1.x']) == 1350


def test_simulation_on_never_sends_anything(today):
    today.client.post('/api/room/simulation', json={'on': True, 'mode': 'auto', 'speed': 100})
    job = finished(today, move(today, 'micRig1.x', 0.0).get_json()['job']['id'])
    assert job['state'] == 'done' and job['simulated'] and today.sent == []


# ═════════════════════════ reverse rails ═════════════════════════

def rev(**kw):
    return Axis('h', 'pi-02', 'SZ', 0.7, 1.5, 'm', 'Height', 0.07, 1.0, reverse=True, **kw)


def test_reverse_rail_counts_from_max():
    ax = rev()
    assert ax.move_command(1.5) == 'SZMA,0'                          # max = the home switch
    assert ax.move_command(0.7) == 'SZMA,800'
    assert ax.move_command(1.2) == 'SZMA,300'
    assert ax.to_room(300) == pytest.approx(1.2)
    assert ax.home_position == pytest.approx(1.5)
    assert ax.device_travel() == (0, 800)


def test_reverse_round_trip_over_the_whole_travel():
    ax = rev()
    for mm in range(0, 801, 7):
        assert ax.to_device(ax.to_room(mm)) == mm


@pytest.mark.parametrize('row, message', [
    ({'ch': 'R', 'unit': 'deg', 'min': -180, 'max': 180}, 'only for rails'),
    ({'ch': 'E', 'min': 0.82, 'max': 1.8}, 'only for rails'),
    ({'ch': 'T', 'min': 0.725, 'max': 0.775}, 'only for rails'),
    ({'ch': 'SZ', 'reverse': 'yes'}, 'reverse must be true or false'),
])
def test_bad_reverse_is_rejected(row, message):
    base = {'id': 'x', 'device': 'pi-02', 'ch': 'SZ', 'min': 0.7, 'max': 1.5, 'unit': 'm', 'reverse': True}
    with pytest.raises(RoomConfigError, match=message):
        parse_axes({'axes': [{**base, **row}]})


def test_reverse_in_a_real_job(today):
    data = json.loads(today.path.read_text(encoding='utf-8'))
    for row in data['axes']:
        if row['id'] == 'micRig1.h':
            row['reverse'] = True
    today.path.write_text(json.dumps(data), encoding='utf-8')
    os.utime(today.path, None)
    today.home('pi-02', 'SZH')
    job = finished(today, move(today, 'micRig1.h', 1.0).get_json()['job']['id'])
    assert job['state'] == 'done'
    assert today.commands('pi-02') == ['SZMA,500']                    # 1.5 - 1.0 m
    a = live(today)['axes']['micRig1.h']
    assert a['value'] == pytest.approx(1.0)
    view = {v['id']: v for v in today.client.get('/api/room/axes').get_json()['axes']}['micRig1.h']
    assert view['reverse'] is True and view['scale'] == -1000 and view['origin'] == 1.5


def test_reverse_from_acqua_motion_api(today):
    """ACQUA sends firmware values: they reach the firmware unchanged, reverse or not."""
    data = json.loads(today.path.read_text(encoding='utf-8'))
    for row in data['axes']:
        if row['id'] == 'micRig1.h':
            row['reverse'] = True
    today.path.write_text(json.dumps(data), encoding='utf-8')
    os.utime(today.path, None)
    today.home('pi-02', 'SZH')
    resp = today.client.post('/api/motion/jobs', json={'label': 'x', 'targets': {'pi-02': {'SZMA': 250}}})
    assert resp.status_code == 202, resp.get_json()
    from helpers import motion_finished
    job = motion_finished(today, resp.get_json()['job_id'])
    assert job['state'] == 'done' and today.commands('pi-02')[-1] == 'SZMA,250'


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
    src = open(os.path.join(ROOT, 'static', 'room', 'live.js'), encoding='utf-8').read()
    funcs = [re.search(r'export function %s\(.*?\n}\n' % name, src, re.S).group(0).replace('export ', '')
             for name in ('roundHalfEven', 'moveCommand')]
    return '\n'.join(funcs)


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_confirmation_command_matches_what_is_sent():
    """Run live.js's moveCommand in node for many targets on every bundled wired axis (plus a
    reverse one) and compare with the command the server would send."""
    axes = [a for a in parse_axes(bundled_rows()) if a.wired] + [rev()]
    cases = []
    for ax in axes:
        view = ax.view() if hasattr(ax, 'view') else None
        steps = 200
        targets = [ax.min + (ax.max - ax.min) * i / steps for i in range(steps + 1)]
        # values that land exactly on .5 of a firmware unit (where JS and Python round differently)
        targets += [ax.to_room(n + 0.5) for n in range(-3, 4)]
        targets = [t for t in targets if ax.min <= t <= ax.max]
        cases.append({'ax': view, 'targets': targets, 'expect': [ax.move_command(t) for t in targets]})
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


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_round_half_even_matches_python():
    values = [x / 2 for x in range(-21, 22)] + [130.49999999999997, 130.50000000000003, -0.5, 0.5]
    script = _live_js_functions() + '''
const v = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(v.map(roundHalfEven)));'''
    out = subprocess.run(['node', '-e', script], input=json.dumps(values), capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [round(x) for x in values]


def test_axis_view_tells_the_page_how_to_build_the_command(today):
    views = {v['id']: v for v in today.client.get('/api/room/axes').get_json()['axes']}
    lift = views['speakers.lift']
    assert (lift['move_key'], lift['home_command'], lift['scale'], lift['origin']) == ('ESP', None, 100, 0.0)
    x = views['micRig1.x']
    assert (x['move_key'], x['home_command'], x['scale'], x['origin']) == ('SXMA', 'SXH', 1000, -1.1)
    assert views['speakers.x']['move_key'] is None                   # not wired


def test_live_js_has_no_leftover_old_command_names():
    src = open(os.path.join(ROOT, 'static', 'room', 'live.js'), encoding='utf-8').read()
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
            src = open(os.path.join(ROOT, 'static', 'room', name), encoding='utf-8').read()
            imports |= set(re.findall(r"from 'three/addons/([^']+)'", src))
    for addon in imports:
        assert os.path.exists(os.path.join(ROOT, 'static', 'vendor', 'three-0.169.0', 'examples', 'jsm', addon)), addon


def test_vendored_three_is_not_excluded_from_the_image():
    ignored = open(os.path.join(ROOT, '.dockerignore'), encoding='utf-8').read().split()
    assert not any(i.strip('/') in ('static', 'static/vendor') for i in ignored)


# ═════════════════════════ Devices page: what a command result is called ═════════════════════════

@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
@pytest.mark.parametrize('response, text', [
    ({'arduino_result': 'OK', 'arduino_response': ['Calling move x', 'OK']}, 'Done'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['Max Travel = -1', 'Exceeded Max travel.', 'ERROR']}, 'Not calibrated'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['Max Travel = 2150', 'Exceeded Max travel.', 'ERROR']}, 'Out of range'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['Range must be between 82cm to 182cm']}, 'Out of range'),
    ({'arduino_result': 'ERROR', 'arduino_response': ['limit switch timeout on pin 5', 'ERROR']}, 'Error'),
])
def test_devices_page_names_the_result(response, text):
    src = open(os.path.join(ROOT, 'static', 'js', 'devices.js'), encoding='utf-8').read()
    funcs = ''.join(re.search(rf'function {name}\(.*?\n}}\n', src, re.S).group(0)
                    for name in ('resultLabel', 'interpretResult'))
    script = funcs + "\nconsole.log(interpretResult(JSON.parse(require('fs').readFileSync(0, 'utf8'))).text);"
    out = subprocess.run(['node', '-e', script], input=json.dumps(response), capture_output=True, text=True, check=True)
    assert out.stdout.strip() == text
