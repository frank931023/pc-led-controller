"""
What the 3D room's side panel and Live mode rely on beyond moving one axis:

  - a cart that turns names its tracked point (the yellow dot on a mic ring, the HATS mouth):
    distance from the reference point, turning with the rotation, and height above it
  - the side panel changes those numbers (and the rotation radius): written to
    data/rig_survey.json, never to the bundled file; a typed number is a measurement
  - order rules: along an axis the carts stay in order (Front ceiling Y >= HAT Y >= Rear ceiling Y),
    checked after every step of a job
  - Home of one cart: its device's Home sequence with the before-home rules applied, on the rig
    and in simulation; simulation moves nothing before it is homed, as the rig
  - a choice whose Home leaves it at a known option (the camera slider: right after SXH)
"""
import copy
import json
import math

import pytest

from helpers import apply, finished, simulate
from mcc import pi_client, services
from mcc.room import RoomConfig, SurveyError, load_survey, parse_survey
from mcc.room.jobs import home_plan
from mcc.room.survey import SURVEY_FILE

from conftest import SURVEY


def write_survey(rig, survey):
    path = rig.tmp / 'rig_survey.json'
    path.write_text(json.dumps(survey), encoding='utf-8')
    services.room.config._signature = None          # the test is faster than the file clock


def with_rules(*rules):
    survey = copy.deepcopy(SURVEY)
    survey['rules'] = list(rules)
    return survey


ORDER = {'id': 'z-order', 'kind': 'order', 'axis': 'z', 'carts': ['b', 'a'],
         'label': 'Z: B ≥ A', 'reason': 'B stays above A'}
CATALOG = {'home_sequence': ['SXH', 'SYH'], 'default_timeout': 30,
           'groups': [{'actions': [{'cmd': 'SXH', 'timeout': 90}]}]}


# ═════════════════════════ tracked point ═════════════════════════

def test_the_hat_tracks_its_mouth_and_the_ceiling_carts_their_yellow_dot():
    survey = load_survey()
    mouth = survey.carts['hat'].tracked_point
    assert mouth.label == 'Mouth (HATS MRP)' and mouth.distance[:2] == (15, False)      # the user's number
    assert mouth.above[:2] == (57, True)
    dot = survey.carts['frontCeiling'].tracked_point
    assert dot.distance[:2] == (20, False) and dot.above[0] == 0
    assert survey.carts['rearCeiling'].tracked_point.distance[1] is True                 # as the front: estimated
    assert survey.carts['hat'].offsets == {}                                             # no second copy of the mouth


@pytest.mark.parametrize('degrees, x, y', [(0, 100, 185), (90, 115, 200), (180, 100, 215), (-90, 85, 200)])
def test_the_point_turns_with_the_rotation(degrees, x, y):
    """0° points at the Dixie wall (y goes down), +90° at the right wall (x goes up)."""
    at = load_survey().carts['hat'].tracked_point.at({'x': 100, 'y': 200, 'z': 47}, degrees)
    assert at['x'] == pytest.approx(x) and at['y'] == pytest.approx(y) and at['z'] == pytest.approx(104)


def test_survey_view_has_the_tracked_point():
    view = load_survey().view()['carts']['hat']['tracked_point']
    assert view['distance'] == {'value': 15, 'estimated': False,
                                'basis': "from the user: the mouth is not at the turntable's edge"}
    assert view['above']['estimated'] is True
    assert load_survey().view()['carts']['frontTable']['tracked_point'] is None


@pytest.mark.parametrize('point, message', [
    ({'distance': -1}, 'must be 0 or more'),
    ({'distance': 'far'}, 'expected a number'),
    ('mouth', 'must be an object'),
])
def test_a_bad_tracked_point_says_where(point, message):
    raw = json.load(open(SURVEY_FILE, encoding='utf-8'))
    raw['carts']['hat']['tracked_point'] = point
    with pytest.raises(SurveyError, match=message):
        parse_survey(raw)


def test_only_a_cart_that_turns_has_a_tracked_point():
    raw = json.load(open(SURVEY_FILE, encoding='utf-8'))
    raw['carts']['frontTable']['tracked_point'] = {'distance': 5}
    with pytest.raises(SurveyError, match='only a cart with a rotation axis'):
        parse_survey(raw)


# ═════════════════════════ editing from the side panel ═════════════════════════

@pytest.fixture
def config(tmp_path):
    """data/rig_survey.json does not exist yet; the bundled file is a copy (never written)."""
    bundled = tmp_path / 'bundled.json'
    bundled.write_text(open(SURVEY_FILE, encoding='utf-8').read(), encoding='utf-8')
    return RoomConfig([str(tmp_path / 'data' / 'rig_survey.json'), str(bundled)]), tmp_path


def test_an_edit_goes_to_the_data_copy_and_is_a_measurement(config):
    cfg, tmp = config
    before = (tmp / 'bundled.json').read_text(encoding='utf-8')
    survey = cfg.edit_cart('hat', {'tracked_point': {'above': 60}})
    assert survey.carts['hat'].tracked_point.above[:2] == (60, False)                 # no longer estimated
    assert 'set in the 3D room on' in survey.carts['hat'].tracked_point.above[2]
    assert survey.carts['hat'].tracked_point.distance[2] == "from the user: the mouth is not at the turntable's edge"
    assert (tmp / 'bundled.json').read_text(encoding='utf-8') == before
    assert cfg.info()['path'] == str(tmp / 'data' / 'rig_survey.json')
    assert cfg.survey().carts['hat'].tracked_point.above[0] == 60


def test_an_unchanged_number_keeps_its_flag(config):
    cfg, _ = config
    survey = cfg.edit_cart('rearCeiling', {'tracked_point': {'distance': 20}, 'rotation_radius': 25})
    assert survey.carts['rearCeiling'].tracked_point.distance[1] is True              # 20 as before: still estimated
    assert survey.carts['rearCeiling'].rotation_radius == 25 and not survey.carts['rearCeiling'].rotation_estimated


@pytest.mark.parametrize('changes, message', [
    ({}, 'Nothing to change'),
    ({'axes': {}}, 'Cannot change axes here'),
    ({'tracked_point': {'label': 'x'}}, 'send "distance" and / or "above"'),
    ({'tracked_point': {'distance': -2}}, 'tracked_point.distance must be a number 0 … 500 cm'),
    ({'tracked_point': {'above': True}}, 'tracked_point.above must be a number -500 … 500 cm'),
    ({'rotation_radius': 501}, 'rotation_radius must be a number 0 … 500 cm'),
    ({'rotation_radius': math.nan}, 'rotation_radius must be a number'),
])
def test_bad_edits_are_refused_and_nothing_is_written(config, changes, message):
    cfg, tmp = config
    with pytest.raises(SurveyError, match=message):
        cfg.edit_cart('hat', changes)
    assert not (tmp / 'data' / 'rig_survey.json').exists()


def test_a_cart_without_rotation_cannot_get_a_tracked_point(config):
    cfg, tmp = config
    with pytest.raises(SurveyError, match='Not saved: .*only a cart with a rotation axis'):
        cfg.edit_cart('frontTable', {'tracked_point': {'distance': 5}})
    assert not (tmp / 'data' / 'rig_survey.json').exists()


def test_edit_api(rig, monkeypatch, tmp_path):
    bundled = tmp_path / 'bundled.json'
    bundled.write_text(open(SURVEY_FILE, encoding='utf-8').read(), encoding='utf-8')
    monkeypatch.setattr(services.room, 'config', RoomConfig([str(tmp_path / 'data.json'), str(bundled)]))
    resp = rig.client.patch('/api/room/survey/carts/hat', json={'tracked_point': {'distance': 12}})
    assert resp.status_code == 200
    assert resp.get_json()['survey']['carts']['hat']['tracked_point']['distance']['value'] == 12
    assert rig.client.patch('/api/room/survey/carts/nope', json={'rotation_radius': 5}).status_code == 404
    assert rig.client.patch('/api/room/survey/carts/hat', json={'rotation_radius': 'x'}).status_code == 400
    assert rig.client.patch('/api/room/survey/carts/hat', data='x').status_code == 400


# ═════════════════════════ order rules ═════════════════════════

def test_an_order_rule_needs_an_axis_along_it():
    raw = with_rules({**ORDER, 'axis': 'y'})
    with pytest.raises(SurveyError, match='a has no axis along y'):
        parse_survey(raw)
    with pytest.raises(SurveyError, match='at least two "carts"'):
        parse_survey(with_rules({**ORDER, 'carts': ['a']}))


def test_the_real_rig_keeps_ceiling_and_table_carts_in_order_along_y():
    survey = load_survey()
    chains = [survey.order_axes(r) for r in survey.rules if r['kind'] == 'order']
    assert chains == [['frontCeiling.y', 'hat.y', 'rearCeiling.y'], ['frontTable.y', 'hat.y', 'rearTable.y']]


def test_a_setup_that_breaks_the_order_is_refused(rig):
    write_survey(rig, with_rules(ORDER))
    rig.home('pi-01', 'SYH')
    rig.home('pi-02', 'SZH')                        # a.lift 0.5, b.z 0: B is below A already
    resp = apply(rig, {'a.lift': 1.0, 'b.z': 0.5})
    assert resp.status_code == 400 and rig.sent == []
    assert resp.get_json()['problems'] == [
        'Z: B ≥ A: moving Cart A — lift to 1 cm leaves Cart B — Z at 0 cm, behind Cart A — lift at 1 cm']


def test_every_step_is_checked_not_only_the_end(rig):
    """b.z comes after a.lift in the axis table: lifting A first would pass B on the way."""
    write_survey(rig, with_rules(ORDER))
    rig.home('pi-01', 'SYH')
    rig.home('pi-02', 'SZH')
    resp = apply(rig, {'b.z': 1.5, 'a.lift': 1.2})
    assert resp.status_code == 400
    assert resp.get_json()['problems'][0].endswith('on the way (the axes move one at a time, in axis-table order)')
    job = finished(rig, apply(rig, {'b.z': 1.5}).get_json()['job']['id'])
    assert job['state'] == 'done'
    assert finished(rig, apply(rig, {'a.lift': 1.2}).get_json()['job']['id'])['state'] == 'done'


def test_a_cart_whose_place_is_unknown_cannot_be_passed(rig):
    write_survey(rig, with_rules(ORDER))
    rig.home('pi-01', 'SYH')                        # B not homed: where it is is not known
    resp = apply(rig, {'a.lift': 0.6})
    assert resp.status_code == 409 and 'where Cart B — Z is, is not known' in resp.get_json()['problems'][0]


def test_axes_outside_the_rule_are_not_checked(rig):
    write_survey(rig, with_rules(ORDER))
    rig.home('pi-01', 'SXH')
    assert finished(rig, apply(rig, {'a.x': 0.5}).get_json()['job']['id'])['state'] == 'done'


# ═════════════════════════ check before asking ═════════════════════════

def test_a_check_plans_the_job_and_moves_nothing(rig):
    """The 3D room asks "check": true before its confirmation dialog: the same plan, nothing sent."""
    rig.home('pi-01', 'SYH')
    resp = rig.client.post('/api/room/move', json={'axis': 'a.lift', 'target': 1.0, 'check': True})
    assert resp.status_code == 200 and resp.get_json()['check'] is True
    job = resp.get_json()['job']
    assert [(s['axis'], s['to'], s['command']) for s in job['steps']] == [('a.lift', 1.0, 'SYMA,500')]
    assert rig.sent == [] and rig.client.get('/api/room/live').get_json()['job'] is None


def test_a_check_refuses_what_the_move_would(rig):
    write_survey(rig, with_rules(ORDER))
    rig.home('pi-01', 'SYH')
    unknown = apply(rig, {'a.lift': 0.6}, check=True)                 # B not homed
    assert unknown.status_code == 409 and 'where Cart B — Z is, is not known' in unknown.get_json()['problems'][0]
    rig.home('pi-02', 'SZH')
    broken = apply(rig, {'a.lift': 1.0}, check=True)
    assert broken.status_code == 400 and broken.get_json()['problems'][0].startswith('Z: B ≥ A')
    started = rig.client.post('/api/room/move', json={'axis': 'b.z', 'target': 1.0, 'check': 1})
    assert started.status_code == 202                                  # only true checks: 1 is not a check
    assert finished(rig, started.get_json()['job']['id'])['state'] == 'done' and rig.sent


def test_a_check_leaves_an_injected_fault_for_the_job(rig):
    simulate(rig, mode='auto', speed=100)
    services.room.sim.inject_fault(0, 'Jammed')
    assert apply(rig, {'a.lift': 1.0}, check=True).status_code == 200
    job = finished(rig, apply(rig, {'a.lift': 1.0}).get_json()['job']['id'])
    assert job['state'] == 'error' and 'Jammed' in job['error']


# ═════════════════════════ Home of one cart ═════════════════════════

def test_before_home_rules_go_right_before_the_command_that_needs_them():
    rules = [{'kind': 'before-home', 'carts': ['t'], 'command': 'SYH', 'needs': 'TF'}]
    assert home_plan(['TH', 'SYH'], rules, 't') == ['TH', 'TF', 'SYH']
    assert home_plan(['TF', 'TH', 'SYH'], rules, 't') == ['TF', 'TH', 'SYH']      # already earlier
    assert home_plan(['TH', 'SYH'], rules, 'other') == ['TH', 'SYH']
    assert home_plan(['RH'], rules, 't') == ['RH']


def test_the_real_tables_fold_before_their_y_homes():
    catalogs = json.load(open('static/catalogs.json', encoding='utf-8'))
    survey = load_survey()
    assert home_plan(catalogs['table']['home_sequence'], survey.rules, 'frontTable') == ['TH', 'TF', 'SYH']
    assert home_plan(catalogs['hat']['home_sequence'], survey.rules, 'hat') == ['SXH', 'SYH', 'SZH', 'RH']


@pytest.fixture
def pi_catalog(rig, monkeypatch):
    asked = []

    def commands(device):
        asked.append(device['name'])
        return CATALOG
    monkeypatch.setattr(pi_client, 'commands', commands)
    return asked


def test_home_on_the_rig_sends_the_pis_own_sequence(rig, pi_catalog):
    plan = rig.client.get('/api/room/carts/a/home').get_json()
    assert [s['command'] for s in plan['steps']] == ['SXH', 'SYH'] and plan['device'] == 'pi-01'
    assert plan['steps'][0]['label'] == 'Cart A — Home X rail' and plan['steps'][0]['axis'] == 'a.x'
    resp = rig.client.post('/api/room/carts/a/home', json={'source': '3d'})
    assert resp.status_code == 202
    job = finished(rig, resp.get_json()['job']['id'])
    assert job['state'] == 'done' and job['name'] == 'Home Cart A' and job['source'] == '3d'
    assert rig.commands() == ['SXH', 'SYH'] and [s['kind'] for s in job['steps']] == ['home', 'home']
    assert job['steps'][0]['timeout'] == 90 and job['steps'][1]['timeout'] == 30      # from the catalog
    live = rig.client.get('/api/room/live').get_json()['axes']
    assert live['a.x']['known'] and live['a.x']['value'] == -1.0 and live['a.lift']['value'] == 0.5
    assert pi_catalog == ['pi-01', 'pi-01']


def test_home_needs_the_device_online_and_no_other_job(rig, pi_catalog):
    services.monitor.set('pi-01', pi_client.OFFLINE)
    assert rig.client.post('/api/room/carts/a/home').status_code == 503
    assert rig.client.post('/api/room/carts/nope/home').status_code == 404
    assert rig.sent == []


def test_a_home_that_fails_stops_the_job(rig, pi_catalog):
    rig.failing['SXH'] = ['limit switch timeout on pin 3']
    job = finished(rig, rig.client.post('/api/room/carts/a/home').get_json()['job']['id'])
    assert job['state'] == 'error' and 'limit switch timeout' in job['error']
    assert [s['state'] for s in job['steps']] == ['failed', 'skipped'] and rig.commands() == ['SXH']


def test_home_in_simulation_uses_the_catalog_copy_and_sends_nothing(rig):
    services.store.inventory.set('pi-01', host='pi-01.test', cart='camera-lift')     # its Home: SXH
    simulate(rig, homed=False, mode='auto', speed=100)
    assert apply(rig, {'a.x': 0.5}).status_code == 409                               # not homed yet
    job = finished(rig, rig.client.post('/api/room/carts/a/home').get_json()['job']['id'])
    assert job['state'] == 'done' and [s['command'] for s in job['steps']] == ['SXH'] and rig.sent == []
    live = rig.client.get('/api/room/live').get_json()['axes']
    assert live['a.x']['homed'] and live['a.x']['known'] and not live['a.lift']['homed']
    assert finished(rig, apply(rig, {'a.x': 0.5}).get_json()['job']['id'])['state'] == 'done'


def test_manual_simulated_home_counts_once_marked_done(rig):
    services.store.inventory.set('pi-01', host='pi-01.test', cart='camera-lift')
    simulate(rig, homed=False, mode='manual')
    job = rig.client.post('/api/room/carts/a/home').get_json()['job']
    assert job['state'] == 'running'
    rig.client.post(f'/api/room/jobs/{job["id"]}/finish', json={'result': 'done'})
    assert rig.client.get('/api/room/live').get_json()['axes']['a.x']['homed']


def test_home_leaves_the_camera_slider_at_its_home_option(today_survey):
    rig, by_id = today_survey
    cameras = by_id['cameraLift.cameras']
    assert cameras.home_option == 'right' and cameras.option_after('SXH') == 'right'
    assert by_id['dixie.camera'].option_after('RH') is None                          # not known: no "home" in the survey
    rig.home('pi-01', 'SXH')
    assert rig.client.get('/api/room/live').get_json()['axes']['cameraLift.cameras'] == {
        'value': 'right', 'estimated': False, 'known': True, 'homed': True, 'ready': True}


@pytest.fixture
def today_survey(rig, monkeypatch, tmp_path):
    from mcc.room import Room, RoomState, Simulation
    from conftest import short_sleep
    monkeypatch.setattr(services, 'room', Room(RoomConfig([SURVEY_FILE]), RoomState(str(tmp_path / 's.json')),
                                               Simulation(None), sleep=short_sleep))
    return rig, {a.id: a for a in services.room.axes()}
