"""
Tests for the room: axis table, setup jobs on the sample rig, homing after an Arduino
restart, saved setups and overlays. No Pi needed: pi_client.send_command is replaced by
a scripted fake (conftest.py). The motion API, simulation and scripts have their own files.
"""
import json
import os
import time

import pytest

from helpers import SAMPLE_SURVEY, apply, finished, motion, simulate
from mcc import pi_client, services
from mcc.room import Axis, RoomConfig, RoomState, SurveyError, firmware_failure, load_survey, parse_survey
from mcc.room.jobs import check_targets
from conftest import SURVEY
from mcc.setups import SetupStore, clean_overlays
from mcc.speakers import stack_of


# ----- axis table (built from the survey) -----

def test_axis_conversion():
    lift = Axis('a', 'a', 'pi-01', 'SY', 'Lift', 'cm', 75, 150, scale=10, origin=75, home_fw=0)
    assert lift.move_command(120) == 'SYMA,450'          # mm from the home end
    assert lift.to_room(450) == pytest.approx(120)
    rot = Axis('r', 'r', 'pi-01', 'R', 'Rot', 'deg', -180, 180, home_fw=0)
    assert rot.move_command(-90) == 'RM,-90' and rot.home_command == 'RH'


def test_one_firmware_axis_twice_on_a_cart_is_rejected():
    raw = {**SURVEY, 'carts': {'a': {'device': 'pi-01', 'axes': {
        'x': {'ch': 'SX', 'points': [{'fw': 0, 'from': 'left', 'cm': 10}]},
        'y': {'ch': 'SX', 'points': [{'fw': 0, 'from': 'dixie', 'cm': 10}]}}}}}
    with pytest.raises(SurveyError, match='SX is used by x and y'):
        parse_survey(raw)


def test_one_pi_for_two_carts_is_rejected():
    raw = {**SURVEY, 'carts': {**SURVEY['carts'], 'c': {**SURVEY['carts']['b'], 'device': 'pi-01'}}}
    with pytest.raises(SurveyError, match='pi-01'):
        parse_survey(raw)


@pytest.fixture(scope='module')
def bundled():
    return {a.id: a for a in load_survey(SAMPLE_SURVEY).axes()}


def test_bundled_axis_table(bundled):
    assert len(bundled) == 21
    assert {a.device for a in bundled.values()} == {f'pi-0{i}' for i in range(1, 8)}
    # only what is measured moves for real; every choice can (its commands need no measurement)
    assert {aid for aid, a in bundled.items() if not a.verified} == {
        'rearCeiling.y', 'frontTable.y', 'rearTable.y'}


# Which firmware axes and fixed-position commands each cart has (the Pi project's commands.py).
CART_CHANNELS = {'pi-01': {'E'}, 'pi-02': {'SX', 'SY', 'SZ', 'R'}, 'pi-03': {'SX', 'SY', 'SZ', 'R'},
                 'pi-04': set(), 'pi-05': {'SX', 'SY', 'SZ', 'R'}, 'pi-06': {'SY', 'T'}, 'pi-07': {'SY', 'T'}}
CART_POSITIONS = {'pi-01': {'SXML', 'SXMR'}, 'pi-04': {'RT', 'RB'}, 'pi-06': {'TF'}, 'pi-07': {'TF'}}


def test_bundled_axis_table_only_uses_what_the_carts_have(bundled):
    for ax in bundled.values():
        if ax.is_choice:
            commands = {c for c in ax.options.values() if c}
            assert commands <= CART_POSITIONS.get(ax.device, set()), f'{ax.id}: {ax.device} has no {commands}'
        else:
            assert ax.ch in CART_CHANNELS[ax.device], f'{ax.id}: {ax.device} has no {ax.ch}'


def test_camera_lift_elevator_moves_the_speaker_array(bundled):
    ax = bundled['cameraLift.z']
    assert (ax.device, ax.ch) == ('pi-01', 'E')
    assert ax.move_command(26) == 'ESP,82' and ax.move_command(125) == 'ESP,182'     # as measured


def test_bundled_travel_stays_inside_firmware_limits(bundled):
    # Otherwise a slider can reach values the firmware refuses, and the whole job is rejected.
    for ax in bundled.values():
        if not ax.is_choice:
            for end in (ax.min, ax.max):
                assert ax.firmware_limits_problem(ax.to_device(end)) is None, (ax.id, end)


def test_broken_edit_keeps_the_last_good_table(tmp_path):
    path = tmp_path / 'rig_survey.json'
    path.write_text(json.dumps(SURVEY), encoding='utf-8')
    config = RoomConfig(str(path))
    assert len(config.axes()) == 5
    path.write_text('{ broken', encoding='utf-8')
    os.utime(path, (time.time() + 5, time.time() + 5))
    assert len(config.axes()) == 5 and config.info()['error']


# ----- running a setup -----



def test_setup_moves_in_table_order_once_homed(rig):
    rig.ready()
    resp = apply(rig, {'b.z': 1.0, 'a.x': 0.0, 'a.lift': 1.0, 'a.cam': 1.5})
    assert resp.status_code == 202
    job = finished(rig, resp.get_json()['job']['id'])
    assert job['state'] == 'done'
    # table order: a.lift, a.x, a.cam, b.z; nothing is homed by the job
    assert rig.commands() == ['SYMA,500', 'SXMA,1000', 'ESP,150', 'SZMA,1000']
    assert [s['kind'] for s in job['steps']] == ['move'] * 4


def test_axes_not_homed_refuse_the_setup_and_nothing_moves(rig):
    rig.home('pi-01', 'SYH')                        # a.x and b.z still not homed
    resp = apply(rig, {'a.lift': 1.0, 'a.x': 0.0, 'b.z': 1.0, 'a.cam': 1.5})
    assert resp.status_code == 409
    body = resp.get_json()
    assert 'not homed' in body['error'] and 'Devices page' in body['error']
    assert body['problems'] == ['Not homed: a.x (pi-01 SXH), b.z (pi-02 SZH)']
    assert rig.sent == []                            # no Home sent behind anyone's back either


def test_camera_elevator_needs_no_home(rig):
    rig.ready()
    job = finished(rig, apply(rig, {'a.cam': 1.2}).get_json()['job']['id'])
    assert job['state'] == 'done' and rig.commands() == ['ESP,120']
    assert [s['kind'] for s in job['steps']] == ['move']


def test_nothing_moves_until_every_axis_of_every_cart_is_known(rig):
    rig.home('pi-01', 'SYH', 'SXH')                 # cart A homed; its elevator and cart B not known
    resp = apply(rig, {'a.lift': 1.0})
    assert resp.status_code == 409
    body = resp.get_json()
    assert 'Check all positions' in body['error']
    assert body['problems'] == ['Cart A: cam not known', 'Cart B: Z, lift not known']
    assert rig.sent == []
    assert apply(rig, {'a.lift': 1.0}, check=True).status_code == 409      # the check says the same
    rig.ready()
    assert finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])['state'] == 'done'


def test_an_axis_not_known_can_be_set_by_the_job_itself(rig):
    """The camera elevator (no home switch) or the Dixie camera between its switches is known only
    after it moved once: a job that sets it may start; one that leaves it unknown may not."""
    rig.ready('pi-01 E')
    assert apply(rig, {'a.lift': 1.0}).get_json()['problems'] == ['Cart A: cam not known']
    job = finished(rig, apply(rig, {'a.cam': 1.2}).get_json()['job']['id'])
    assert job['state'] == 'done' and rig.commands() == ['ESP,120']
    assert finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])['state'] == 'done'


def test_homed_axes_are_not_homed_again_and_unchanged_axes_are_skipped(rig):
    rig.ready()
    finished(rig, apply(rig, {'a.lift': 1.0, 'a.x': 0.0}).get_json()['job']['id'])
    rig.sent.clear()
    job = finished(rig, apply(rig, {'a.lift': 1.0, 'a.x': 0.5}).get_json()['job']['id'])
    assert rig.commands() == ['SXMA,1500']
    assert job['unchanged'] == ['a.lift']


def test_every_axis_already_there_finishes_at_once(rig):
    rig.ready()
    finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])
    job = apply(rig, {'a.lift': 1.0}).get_json()['job']
    assert job['state'] == 'done' and job['steps'] == []


def test_arduino_restart_means_homing_again_by_hand(rig):
    rig.ready()
    finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])
    rig.session['pi-01'] = 's2'               # e.g. the Pi rebooted: the status poll shows a new session
    rig.sent.clear()
    resp = apply(rig, {'a.lift': 1.2})
    assert resp.status_code == 409 and resp.get_json()['problems'] == ['Not homed: a.lift (pi-01 SYH)']
    assert rig.sent == []
    rig.ready()          # every rail of that Arduino homed again, and its elevator read again
    finished(rig, apply(rig, {'a.lift': 1.2}).get_json()['job']['id'])
    assert rig.commands() == ['SYMA,700']


def test_restart_during_a_move_fails_and_forgets_the_position(rig):
    rig.ready()
    finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])
    rig.sent.clear()
    rig.restart_on = 'SYMA,700'
    job = finished(rig, apply(rig, {'a.lift': 1.2}).get_json()['job']['id'])
    assert job['state'] == 'error'
    assert 'restarted its Arduino while moving a.lift' in job['error'] and 'SYH' in job['error']
    assert rig.commands() == ['SYMA,700']                     # no Home behind anyone's back
    live = rig.client.get('/api/room/live').get_json()
    assert live['axes']['a.lift']['known'] is False and live['axes']['a.lift']['homed'] is False


def test_restart_between_two_axes_fails_the_later_one(rig, monkeypatch):
    rig.ready()
    send = rig.send

    def restart_after(device, command, timeout):
        body = send(device, command, timeout)
        if command == 'SYMA,500':               # a.lift got there, then pi-01's Arduino restarted
            rig.session['pi-01'] = 's2'
        return body

    monkeypatch.setattr(pi_client, 'send_command', restart_after)
    job = finished(rig, apply(rig, {'a.lift': 1.0, 'a.x': 0.0}).get_json()['job']['id'])
    assert job['state'] == 'error'
    assert [s['state'] for s in job['steps']] == ['done', 'failed']
    assert 'a.x is not homed' in job['error'] and 'SXH' in job['error']
    assert rig.commands() == ['SYMA,500']                     # a.x never moved, nothing homed by itself


def test_manual_home_counts(rig):
    rig.ready()
    rig.session['pi-01'] = 's2'                # pi-01's Arduino restarted: its homes and positions are gone
    assert apply(rig, {'a.lift': 1.0}).status_code == 409
    for command in ('SYH', 'SXH'):             # Home by hand on the Devices page
        assert rig.client.post('/api/pi/pi-01/command', json={'command': command}).status_code == 200
    services.room.read_position('pi-01', 'E', 120)      # and Check all positions reads the elevator
    rig.sent.clear()
    finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])
    assert rig.commands() == ['SYMA,500']


def test_exceeded_travel_fails_the_job_and_skips_the_rest(rig):
    rig.ready()
    rig.failing['SYMA,500'] = ['Max Travel = -1', 'Exceeded Max travel.']
    job = finished(rig, apply(rig, {'a.lift': 1.0, 'b.z': 1.0}).get_json()['job']['id'])
    assert job['state'] == 'error'
    assert 'calibrated travel' in job['error']
    assert [s['state'] for s in job['steps']] == ['failed', 'skipped']
    assert ('pi-02', 'SZMA,1000') not in rig.sent


def test_firmware_failure_detection():
    assert firmware_failure('SXMA,5', {'arduino_result': 'ERROR', 'arduino_response': ['ERROR']})
    assert 'limit switch' in firmware_failure('SXH', {'arduino_result': 'ERROR',
                                                     'arduino_response': ['limit switch timeout on pin 5', 'ERROR']})
    assert firmware_failure('SXMA,5', {'arduino_result': 'OK', 'arduino_response': ['OK']}) is None
    assert firmware_failure('SXMA,5', {})               # no result line at all is not a success


# ----- refusing before anything moves -----

@pytest.mark.parametrize('axes, status, problem', [
    ({'nope': 1}, 400, 'Unknown axis'),
    ({'a.lift': 9}, 400, 'outside'),
    ({'a.lift': 'high'}, 400, 'must be a number'),
    ({}, 400, None),
])
def test_invalid_setups_are_refused(rig, axes, status, problem):
    resp = apply(rig, axes)
    assert resp.status_code == status
    if problem:
        assert any(problem in p for p in resp.get_json()['problems'])
    assert rig.sent == []


def test_offline_or_missing_devices_refuse_the_whole_setup(rig):
    services.monitor.set('pi-02', pi_client.OFFLINE)
    resp = apply(rig, {'a.lift': 1.0, 'b.z': 1.0})
    assert resp.status_code == 503                  # not worth retrying (busy would be 409)
    assert resp.get_json()['problems'] == ['pi-02 is offline']
    services.store.inventory.remove('pi-02')
    assert 'pi-02 is not in inventory.yml' in apply(rig, {'b.z': 1.0}).get_json()['problems']
    assert rig.sent == []


def test_one_setup_at_a_time_and_manual_commands_wait(rig, monkeypatch):
    import threading
    release = threading.Event()
    send = rig.send

    def slow(device, command, timeout):
        release.wait(5)
        return send(device, command, timeout)

    rig.ready()
    monkeypatch.setattr(pi_client, 'send_command', slow)
    job = apply(rig, {'a.lift': 1.0}).get_json()['job']
    assert apply(rig, {'b.z': 1.0}).status_code == 409
    manual = rig.client.post('/api/pi/pi-01/command', json={'command': 'SXH'})
    assert manual.status_code == 409 and 'setup is moving' in manual.get_json()['error']
    assert services.room.job_holding('pi-02') is None       # devices outside the setup stay free
    release.set()
    assert finished(rig, job['id'])['state'] == 'done'


def test_stop_skips_the_axes_not_started(rig, monkeypatch):
    import threading
    release = threading.Event()
    send = rig.send

    def slow(device, command, timeout):
        release.wait(5)
        return send(device, command, timeout)

    rig.ready()
    monkeypatch.setattr(pi_client, 'send_command', slow)
    job = apply(rig, {'a.lift': 1.0, 'b.z': 1.0}).get_json()['job']
    assert rig.client.post('/api/room/stop').status_code == 200
    release.set()
    job = finished(rig, job['id'])
    assert job['state'] == 'aborted'
    assert [s['state'] for s in job['steps']] == ['done', 'skipped']


# ----- live view and saved setups -----

def test_live_view_reports_positions_and_devices(rig):
    live = rig.client.get('/api/room/live').get_json()
    assert live['axes']['a.x']['known'] is False and live['axes']['a.x']['estimated'] is True
    assert live['axes']['a.x']['homed'] is False and live['axes']['a.cam']['homed'] is True   # no home switch
    rig.ready()
    finished(rig, apply(rig, {'a.lift': 1.2}).get_json()['job']['id'])
    live = rig.client.get('/api/room/live').get_json()
    assert live['axes']['a.lift'] == {'value': 1.2, 'estimated': False, 'known': True, 'homed': True, 'ready': True}
    assert sorted(live['devices']['pi-01']['homed']) == ['SX', 'SY']
    assert live['job']['state'] == 'done'


def test_state_survives_a_restart_of_the_control_center(rig):
    rig.ready()
    finished(rig, apply(rig, {'a.lift': 1.2}).get_json()['job']['id'])
    state = RoomState(str(rig.tmp / 'room_state.json'))
    assert state.homed('pi-01', 'SY') and state.position('pi-01', 'SY') == 700


def test_saved_setup_round_trip_and_apply_by_id(rig):
    resp = rig.client.post('/api/room/setups', json={'name': 'Near field', 'axes': {'a.lift': 1.0, 'zzz': 3}})
    assert resp.status_code == 201
    setup = resp.get_json()['setup']
    assert setup['axes'] == {'a.lift': 1.0} and resp.get_json()['dropped'] == ['zzz']
    rig.ready()
    job = rig.client.post('/api/room/apply', json={'setup_id': setup['id']}).get_json()['job']
    assert job['name'] == 'Near field'
    assert finished(rig, job['id'])['state'] == 'done'
    assert rig.client.delete(f'/api/room/setups/{setup["id"]}').status_code == 200
    assert rig.client.get(f'/api/room/setups/{setup["id"]}').status_code == 404


# ----- examples and overlays -----

def test_examples_are_listed_applicable_and_read_only(rig):
    listed = rig.client.get('/api/room/setups').get_json()['setups']
    example = next(s for s in listed if s['id'] == 'ex-01')
    assert example['readonly'] and example['source'] == 'library'
    rig.ready()
    job = rig.client.post('/api/room/apply', json={'setup_id': 'ex-01'}).get_json()['job']
    assert finished(rig, job['id'])['state'] == 'done'
    assert rig.client.post('/api/room/setups/ex-01', json={'name': 'x', 'axes': {'a.lift': 1}}).status_code == 403
    assert rig.client.delete('/api/room/setups/ex-01').status_code == 403


def test_overlays_are_saved_cleaned():
    raw = {'points': [{'id': 'dut', 'on': 'rearTable', 'offset': [0, 4, 1500], 'style': 'dut', 'label': 'DUT'},
                      {'id': 'bad id!', 'on': 'x'}],
           'circles': [{'id': 'c', 'at': 'dut', 'radii': [100, 150, -2, 'x', 1], 'span': 'half', 'level': 'mouth'},
                       {'id': 'empty', 'at': 'dut', 'radii': []}],
           'distances': [{'from': 'hat', 'to': 'dut'}, {'from': 'hat', 'to': 'hat'}]}
    out = clean_overlays(raw)
    assert out['points'] == [{'id': 'dut', 'label': 'DUT', 'on': 'rearTable', 'offset': [0, 4, 1000], 'style': 'dut'}]
    assert out['circles'][0]['radii'] == [100, 150, 5] and out['circles'][0]['span'] == 'half'   # cm, at least 5
    assert len(out['circles']) == 1
    assert out['distances'] == [{'from': 'hat', 'to': 'dut'}]
    assert clean_overlays('nonsense') == {'points': [], 'circles': [], 'distances': []}


def test_saved_setup_keeps_its_overlays(rig):
    overlays = {'circles': [{'id': 'c', 'at': 'hat', 'radii': [60]}]}
    setup = rig.client.post('/api/room/setups', json={'name': 'With circle', 'axes': {'a.lift': 1.0},
                                                      'overlays': overlays}).get_json()['setup']
    again = rig.client.get(f'/api/room/setups/{setup["id"]}').get_json()['setup']
    assert again['overlays']['circles'][0]['radii'] == [60]


def test_bundled_teams_examples_are_valid(bundled):
    store = SetupStore('/nonexistent', services.SETUP_LIBRARY)
    examples = [s for s in store.list() if s.get('group') == 'MS Teams V5']
    assert len(examples) == 14
    survey = load_survey(SAMPLE_SURVEY)
    centre = stack_of(survey.carts['cameraLift']).top / 2
    mouth = survey.carts['hat'].tracked_point.above[0]
    objects = set(survey.carts)
    for s in examples:
        positions = {aid for aid, a in bundled.items() if a.unit == 'cm' or a.by}
        assert positions <= set(s['axes']) <= set(bundled), s['id']        # every position and table written
        check_targets(bundled, s['axes'])       # inside the travel and the firmware's limits (ESP 82 … 182 cm)
        assert clean_overlays(s['overlays']) == s['overlays'], s['id']        # stored already clean
        refs = objects | {p['id'] for p in s['overlays']['points']}
        assert all(p['on'] in objects for p in s['overlays']['points']), s['id']
        assert all(d['from'] in refs and d['to'] in refs for d in s['overlays']['distances']), s['id']
        assert s['axes']['cameraLift.z'] + centre == pytest.approx(130), s['id']   # speaker array centre at 1.3 m
        assert 'hats.head' not in s['axes'] and not any(k.startswith(('hats.', 'speakers.')) for k in s['axes'])
        assert s['axes']['hat.z'] + mouth in (110, 120, 125), s['id']       # mouth heights of the spec


# ----- numbers not measured yet -----

def test_estimated_axes_never_move_for_real(rig):
    resp = apply(rig, {'a.lift': 1.0, 'b.lift': 0.5})
    assert resp.status_code == 503
    problems = resp.get_json()['problems']
    assert problems == ['Estimated in rig_survey.json, measure them first: b.lift']
    assert rig.sent == []
    live = rig.client.get('/api/room/live').get_json()
    assert live['axes']['a.lift']['ready'] and not live['axes']['b.lift']['ready']
    axes = {a['id']: a for a in rig.client.get('/api/room/axes').get_json()['axes']}
    assert axes['b.lift']['verified'] is False and axes['a.lift']['verified'] is True


def test_estimated_axes_work_in_simulation(rig):
    simulate(rig, mode='manual')
    job = apply(rig, {'b.lift': 0.5}).get_json()['job']
    assert [s['command'] for s in job['steps']] == ['SYMA,500']
    assert job['devices'] == ['pi-02']
    assert motion(rig, {'b.lift': 0.1}).status_code == 409        # a job is waiting
    rig.client.post(f'/api/room/jobs/{job["id"]}/finish', json={'result': 'done'})
    assert motion(rig, {'b.lift': 0.1}).status_code == 202
