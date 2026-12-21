"""The rig survey (here the frozen sample, tests/rig_survey_sample.json): tape measurements -> absolute room coordinates (cm)."""
import copy
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from helpers import SAMPLE_SURVEY
from mcc import services
from mcc.room import RoomConfig
from mcc.room.survey import SurveyError, load_survey, parse_survey
from mcc.room.axes import CHANNELS
from mcc.speakers import stack_of

RAW = json.load(open(SAMPLE_SURVEY, encoding='utf-8'))


@pytest.fixture(scope='module')
def survey():
    return load_survey(SAMPLE_SURVEY)


def test_the_room_is_the_measured_inside_size(survey):
    assert survey.room == {'x': 341, 'y': 520, 'z': 235}


@pytest.mark.parametrize('axis_id, fw, at', [
    ('frontCeiling.x', 0, 32), ('frontCeiling.x', 2746, 341 - 36),
    ('frontCeiling.y', 0, 55), ('frontCeiling.y', 3975, 520 - 68),
    ('frontCeiling.z', 0, 71), ('frontCeiling.z', 920, 153),
    ('hat.x', 0, 30), ('hat.x', 2808, 341 - 30),
    ('hat.y', 0, 105), ('hat.y', 2943, 520 - 123),
    ('hat.z', 0, 47), ('hat.z', 879, 135),
    ('rearCeiling.x', 0, 30), ('rearCeiling.x', 2765, 341 - 34),
    ('rearCeiling.y', 0, 20), ('rearCeiling.z', 0, 71), ('rearCeiling.z', 821, 153),
    ('rearTable.y', 0, 67), ('frontTable.y', 2856, 520 - 84),
    ('rearTable.top', 725, 72), ('rearTable.top', 775, 77), ('frontTable.top', 755, 75),
    ('cameraLift.z', 82, 26), ('cameraLift.z', 182, 125),
])
def test_every_measurement_lands_where_it_was_measured(survey, axis_id, fw, at):
    assert survey.axis(axis_id).to_room(fw) == pytest.approx(at)


def test_in_between_goes_in_a_straight_line_and_back(survey):
    a = survey.axis('hat.y')
    assert a.to_room(2943 / 2) == pytest.approx((105 + 397) / 2)
    assert a.to_fw(a.to_room(1234)) == pytest.approx(1234)


def test_the_front_ceiling_z_goes_82_cm_for_920_firmware_mm(survey):
    """Not a measuring error (confirmed): the line follows the measurement, and the gap is reported."""
    a = survey.axis('frontCeiling.z')
    assert a.scale == pytest.approx(82 / 92, abs=1e-4)
    assert survey.axis('hat.z').scale == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize('axis_id, home_fw, home_at', [
    ('frontCeiling.y', 3975, 452), ('hat.x', 2808, 311), ('frontTable.y', 2856, 436),   # home at the max
    ('frontCeiling.x', 0, 32), ('hat.y', 0, 105), ('rearTable.y', 0, 67),
])
def test_home_is_the_end_the_firmware_drives_to(survey, axis_id, home_fw, home_at):
    """Front ceiling Y, HAT X and Front table Y home at their maximum (the firmware's limit_end)."""
    v = survey.axis(axis_id).view()
    assert (v['home_fw'], v['home_at']) == (home_fw, home_at)


def test_axes_without_homing_have_no_home(survey):
    assert survey.axis('cameraLift.z').home_fw is None and survey.axis('rearTable.top').home_fw is None


def test_one_measurement_goes_away_from_its_wall_at_the_firmware_unit():
    one = parse_survey(_broken(lambda r: r['carts']['hat']['axes']['y'].update(
        {'points': [{'fw': 0, 'from': 'dixie', 'cm': 105}]})))
    a = one.axis('hat.y')
    assert a.slope == pytest.approx(0.1) and a.view()['fw_max'] is None


def test_the_dixie_cart_does_not_move_along_the_room(survey):
    assert survey.carts['dixie'].axes == {} and survey.carts['dixie'].fixed['y'][:2] == (45, False)


def test_the_dixie_camera_turns_the_display_half_a_turn(survey):
    assert survey.carts['dixie'].choices['camera'].turn == {'top': 0, 'bottom': 180}


def test_estimates_are_flagged_and_measurements_are_not(survey):
    estimated = {a.id for c in survey.carts.values() for a in c.axes.values() if a.estimated}
    assert estimated == {'rearCeiling.y', 'frontTable.y', 'rearTable.y'}
    assert survey.carts['rearCeiling'].rotation_estimated and not survey.carts['hat'].rotation_estimated
    lift = survey.carts['cameraLift'].fixed['y']
    assert lift[:2] == (503, True) and (lift.cm, lift.wall) == (17, 'elevator')     # the back plate, from the elevator wall


def test_carts_without_an_x_rail_stand_on_the_centre_line(survey):
    for cart in ('frontTable', 'rearTable', 'dixie'):
        assert survey.carts[cart].fixed['x'][:2] == (341 / 2, False)


def test_the_camera_slider_puts_the_camera_lift_left_or_right_and_homes_right(survey):
    """SXH ends where SXMR goes (slider position 0): Home leaves the right cameras in the middle."""
    c = survey.carts['cameraLift'].choices['cameras']
    assert c.options == {'left': 'SXML', 'right': 'SXMR'} and c.home == 'right' and c.default == 'right'
    assert {o: p['x'][0] for o, p in c.at.items()} == {'left': 193.5, 'right': 147.5}
    assert all(p['x'][1] for p in c.at.values())                     # estimated
    assert 'x' not in survey.carts['cameraLift'].fixed
    assert next(a for a in survey.axes() if a.id == 'cameraLift.cameras').default == 'right'


def test_no_rotation_zones_cover_every_wall_and_camera_1(survey):
    """The HAT turns within 30 cm of a wall (its rotation radius): at both X ends (30 cm) it
    must not turn, nor at the end of its Y travel (123 cm from the elevator wall, near camera 1)."""
    zones = {(z['wall'], z['cm']) for z in survey.no_rotation('hat')}
    assert zones == {('left', 30), ('right', 30), ('dixie', 30), ('elevator', 30), ('elevator', 123)}
    assert {(z['wall'], z['cm']) for z in survey.no_rotation('frontCeiling')} == {
        ('left', 20), ('right', 20), ('dixie', 20), ('elevator', 20)}
    assert survey.no_rotation('frontTable') == []
    assert survey.view()['carts']['hat']['no_rotation'] == survey.no_rotation('hat')


def test_every_cart_is_one_pi_and_every_channel_is_a_firmware_axis(survey):
    devices = [c.device for c in survey.carts.values()]
    assert sorted(devices) == [f'pi-0{i}' for i in range(1, 8)]
    assert all(a.ch in CHANNELS for c in survey.carts.values() for a in c.axes.values())


def test_the_table_fold_rule_names_the_table_carts(survey):
    rule = next(r for r in survey.rules if r['id'] == 'fold-table-before-home')
    assert (rule['carts'], rule['command'], rule['needs']) == (['frontTable', 'rearTable'], 'SYH', 'TF')


def _broken(change):
    raw = copy.deepcopy(RAW)
    change(raw)
    return raw


@pytest.mark.parametrize('change, message', [
    (lambda r: r['carts']['hat']['axes']['x']['points'][0].update({'from': 'ceiling'}), 'must be one of'),
    (lambda r: r['carts']['hat']['axes']['x']['points'][1].update({'from': 'floor'}), 'same room axis'),
    (lambda r: r['carts']['hat']['axes']['x'].update({'ch': 'SQ'}), 'unknown firmware axis'),
    (lambda r: r['carts']['hat']['axes']['x'].update({'home': 'end'}), 'min or max'),
    (lambda r: r['carts']['hat']['axes']['x'].update({'points': []}), 'at least one'),
    (lambda r: r['carts']['hat']['axes']['x']['points'][1].update({'fw': 0}), 'different firmware'),
    (lambda r: r['carts']['hat']['axes']['x']['points'][0].update({'cm': '30'}), 'expected a number'),
    (lambda r: r['rules'][0].update({'carts': ['nope']}), "no cart 'nope'"),
    (lambda r: r['rules'][1].pop('label'), r'rules\[1\]: needs a "label"'),
    (lambda r: r['rules'][0].pop('kind'), '"kind" must be one of'),
    (lambda r: r['rules'][1].update({'from': 'ceiling'}), '"from" must be walls or one of'),
    (lambda r: r['rules'][2].pop('cm'), r'\.cm: expected a number'),
    (lambda r: r['rules'][1].update({'carts': ['frontTable']}), 'frontTable has no rotation'),
    (lambda r: r['carts']['hat'].update({'x': {'value': 10}}), 'both moves and is fixed'),
    (lambda r: r['carts']['cameraLift'].update({'x': {'value': 10}}), 'is set by a choice and fixed'),
    (lambda r: r['carts']['cameraLift']['choices']['cameras']['options']['left'].update({'at': {'w': 1}}), 'not a room axis'),
    (lambda r: r['carts']['cameraLift']['y'].update({'from': 'left'}), 'carts.cameraLift.y.from: along y a position is measured from the dixie or elevator wall'),
    (lambda r: r['carts']['cameraLift']['offsets']['speaker_front'].update({'toward': 'up'}), 'carts.cameraLift.offsets.speaker_front.toward: one of'),
    (lambda r: r['carts']['cameraLift']['choices']['cameras']['options']['left'].pop('at'), 'every option the same room axes'),
    (lambda r: r['carts']['cameraLift']['choices']['cameras'].update({'home': 'up'}), 'must be one of its options'),
    (lambda r: r['carts']['dixie']['choices']['camera']['options']['bottom'].pop('turn'), '"turn" must be given for every option'),
    (lambda r: r['carts']['dixie']['choices']['camera']['options']['top'].update({'turn': 'up'}), r'top\.turn: expected a number'),
    (lambda r: r['carts']['hat']['axes']['rot'].update({'points': [{'fw': 0, 'from': 'floor', 'cm': 1}]}), 'needs no points'),
    (lambda r: r['carts']['dixie']['choices']['camera']['options']['top'].update({'command': 'RM'}), 'needs "command"'),
    (lambda r: r['carts']['frontTable']['choices']['table']['options']['open'].update({'by': 'z'}), 'names no axis'),
    (lambda r: r['carts']['dixie']['choices']['camera']['options'].pop('bottom'), 'at least two options'),
    (lambda r: r['carts']['dixie']['choices']['camera']['options']['bottom'].update({'command': 'TF'}), 'one firmware axis'),
    (lambda r: r['carts']['rearTable']['axes']['top']['points'][0].update({'fw': 100}) or
     r['carts']['rearTable']['axes']['top']['points'][1].update({'fw': 200}), 'outside what TO accepts'),
])
def test_a_broken_survey_says_where(change, message):
    with pytest.raises(SurveyError, match=message):
        parse_survey(_broken(change))


def test_the_api_serves_the_survey_in_cm(rig, monkeypatch):
    monkeypatch.setattr(services.room, 'config', RoomConfig(SAMPLE_SURVEY))     # the sample rig, not the small fixture
    body = rig.client.get("/api/room/survey").get_json()
    assert body['status'] == 'success'
    s = body['survey']
    assert s['units'] == {'length': 'cm', 'angle': 'deg'}
    assert s['carts']['frontCeiling']['axes']['y']['home_at'] == 452
    assert s['carts']['hat']['rotation_radius'] == 30
    assert s['carts']['hat']['axes']['rot']['room_axis'] is None and s['carts']['hat']['axes']['rot']['home_at'] == 0


def test_every_cart_names_a_model_the_3d_room_draws(survey):
    carts_js = Path(ROOM_JS, 'carts.js').read_text(encoding='utf-8')
    for cart in survey.carts.values():
        assert re.search(rf'^  {cart.model}: {{$', carts_js, re.M), f'{cart.id}: no model "{cart.model}" in carts.js'


# ── the 3D room's side: static/room/roomcoords.js and units.js, run in node ──

ROOM_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static', 'room')


def _node(script, data):
    """Run an ES module script in node with `data` on stdin; its last console.log line is JSON."""
    out = subprocess.run(['node', '--input-type=module', '-e', script], input=json.dumps(data),
                         capture_output=True, text=True, encoding='utf-8', check=True, cwd=ROOM_JS)
    return json.loads(out.stdout.strip().splitlines()[-1])


def _module(name):
    return Path(ROOM_JS, name).as_uri()


@pytest.fixture(scope='module')
def survey_view(survey):
    return json.loads(json.dumps(survey.view()))     # as the page gets it


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_the_page_puts_room_coordinates_where_the_scene_expects_them(survey_view):
    got = _node(f'''
import {{ roomToScene, sceneToRoom, homePose, reach, estimates }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
const room = s.room;
console.log(JSON.stringify({{
  origin: roomToScene({{ x: 0, y: 0, z: 0 }}, room),
  far: roomToScene({{ x: room.x, y: room.y, z: 100 }}, room),
  back: sceneToRoom(roomToScene({{ x: 12.5, y: 300, z: 71 }}, room), room),
  homes: Object.fromEntries(Object.entries(s.carts).map(([k, c]) => [k, homePose(c, room)])),
  reach: Object.fromEntries(Object.entries(s.carts).map(([k, c]) => [k, reach(c, room)])),
  estimates: estimates(s),
}}));''', survey_view)
    # origin: left wall, Dixie end, floor; the scene has the Dixie end at +Z
    assert got['origin'] == pytest.approx({'x': -3.41 / 2, 'y': 0, 'z': 5.2 / 2})
    assert got['far'] == pytest.approx({'x': 3.41 / 2, 'y': 1.0, 'z': -5.2 / 2})
    assert got['back'] == pytest.approx({'x': 12.5, 'y': 300, 'z': 71})
    homes = got['homes']
    assert homes['frontCeiling'] == pytest.approx({'x': 32, 'y': 452, 'z': 71})     # Y homes at its far end
    assert homes['hat'] == pytest.approx({'x': 311, 'y': 105, 'z': 47})            # X homes at its far end
    assert homes['frontTable'] == pytest.approx({'x': 170.5, 'y': 436, 'z': 72})   # top at its lowest open height
    assert homes['cameraLift'] == pytest.approx({'x': 147.5, 'y': 503, 'z': 26})   # slider: Home = right; no homing: lowest
    r = got['reach']
    # a ceiling cart never gets closer to a wall than its measured ends: that strip is out of reach
    assert (r['frontCeiling']['x'], r['frontCeiling']['y'], r['frontCeiling']['z']) == ([32, 305], [55, 452], [71, 153])
    assert r['frontCeiling']['gap'] == pytest.approx(
        {'left': 32, 'right': 36, 'dixie': 55, 'elevator': 68, 'floor': 71, 'ceiling': 235 - 153})
    assert not r['frontCeiling']['estimated'] and r['frontCeiling']['open'] == []
    assert (r['hat']['x'], r['hat']['y'], r['hat']['z']) == ([30, 311], [105, 397], [47, 135])
    assert r['rearCeiling']['estimated']                                   # its far Y and its Z are estimated
    assert r['frontTable']['y'] == pytest.approx([150.4, 436]) and r['frontTable']['z'] == [72, 75]
    assert r['cameraLift']['x'] == [147.5, 193.5] and r['cameraLift']['z'] == [26, 125]
    assert r['cameraLift']['estimated']                                    # the slider's places are estimated
    assert r['dixie']['y'] == [45, 45] and r['dixie']['moves'] == [] and r['dixie']['open'] == []
    assert sorted(r['cameraLift']['moves']) == ['x', 'z'] and sorted(r['hat']['moves']) == ['x', 'y', 'z']
    est = got['estimates']
    assert any(e.startswith('Camera lift cart Cameras in the middle left x') for e in est)
    assert sum('Rear ceiling' in e for e in est) == 2                       # its far Y end and its rotation radius
    assert not any('far end not measured' in e for e in est)


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_each_speaker_is_a_key_point_of_the_camera_lift(survey_view):
    """The 3D room's Key points: speaker n's front centre. Columns as far apart as the slider moves
    the array (193.5 - 147.5 = 46 cm), rows as the Speakers section stacks them (13 cm speakers,
    11 cm gaps: 78.5 / 54.5 / 30.5 / 6.5 cm above the bottom of speakers 7 and 8), 21 cm in front
    of the back plate."""
    got = _node(f'''
import {{ homePose, speakerColumns, speakerFront }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
const cart = s.carts.cameraLift;
const p = homePose(cart, s.room);
console.log(JSON.stringify({{ columns: speakerColumns(cart), p,
  speakers: [1, 2, 3, 4, 5, 6, 7, 8].map((n) => speakerFront(cart, p, n, cart.offsets.speaker_front.value)) }}));''', survey_view)
    assert got['columns'] == 46 and got['p'] == {'x': 147.5, 'y': 503, 'z': 26}      # slider at Home: right
    left, right = 124.5, 170.5                     # right: its column in the middle of the room (341 / 2)
    assert got['speakers'] == [{'x': x, 'y': 482, 'z': 26 + z}
                               for z in (78.5, 54.5, 30.5, 6.5) for x in (left, right)]


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_lengths_show_in_cm_or_m():
    got = _node(f'''
import {{ length, lengthRange, triple, setUnits, getUnits }} from '{_module('units.js')}';
const out = [getUnits(), length(452), lengthRange(32, 305), triple({{ x: 32, y: 452, z: 71.25 }})];
setUnits('m');
out.push(getUnits(), length(452), lengthRange(32, 305), triple({{ x: 32, y: 452, z: 71.25 }}));
setUnits('feet');
out.push(getUnits());
console.log(JSON.stringify(out));''', None)
    assert got == ['cm', '452 cm', '32 – 305 cm', '(32, 452, 71.3) cm',
                   'm', '4.52 m', '0.32 – 3.05 m', '(0.32, 4.52, 0.71) m', 'cm']


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_the_page_knows_where_a_cart_must_not_turn(survey_view):
    """rotationStops: at the X ends (30 cm from a wall = the rotation radius) and at the end of Y
    near camera 1 the HAT must not turn; in the middle it may."""
    got = _node(f'''
import {{ rotationStops }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
const hat = s.carts.hat;
const at = (x, y) => rotationStops(hat, {{ x, y, z: 47 }}, s.room).map((z) => `${{z.rule}}:${{z.wall}}`);
console.log(JSON.stringify({{ middle: at(170, 250), left: at(30, 250), right: at(311, 250), nearRight: at(310.97, 250),
  camera: at(170, 397), corner: at(30, 397), justOut: at(31, 396) }}));''', survey_view)
    assert got['middle'] == [] and got['justOut'] == []
    assert got['left'] == ['no-rotation-near-walls:left'] and got['right'] == ['no-rotation-near-walls:right']
    assert got['nearRight'] == ['no-rotation-near-walls:right']                    # rounding: on the line
    assert got['camera'] == ['hat-no-rotation-near-camera:elevator']
    assert sorted(got['corner']) == ['hat-no-rotation-near-camera:elevator', 'no-rotation-near-walls:left']


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
@pytest.mark.parametrize('degrees', [0, 30, 90, 135, -90, 180])
def test_the_page_turns_the_tracked_point_as_the_server_does(survey, survey_view, degrees):
    """heading and trackedOffset (the sliders, the 3D model) and Cart.heading and TrackedPoint.at
    (setups, the docs) agree, whichever wall a cart faces at 0°."""
    got = _node(f'''
import {{ trackedOffset, heading }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
console.log(JSON.stringify(Object.fromEntries(Object.entries(s.carts).map(([k, c]) => [k, trackedOffset(c.tracked_point, heading(c, {degrees}))]))));''',
                survey_view)
    origin = {'x': 0, 'y': 0, 'z': 0}
    assert survey.carts['hat'].heading(0) == 180 and survey.carts['frontCeiling'].heading(0) == 0
    for cart_id, cart in survey.carts.items():
        want = cart.tracked_point.at(origin, cart.heading(degrees)) if cart.tracked_point else origin
        assert got[cart_id] == pytest.approx(want, abs=1e-9), cart_id


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_the_page_stacks_the_speaker_rows_as_the_server_does(survey, survey_view):
    """speakerStack (the 3D array, the Settings drawing) and stack_of (the buttons' ESP) agree,
    also with numbers typed in Settings."""
    typed = {'speaker_height': 10, 'pitch_12_34': 24, 'pitch_34_56': 29, 'pitch_56_78': 32}
    got = _node(f'''
import {{ speakerStack }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
console.log(JSON.stringify([speakerStack(s.carts.cameraLift), speakerStack(s.carts.cameraLift, {json.dumps(typed)})]));''',
                survey_view)
    stack = stack_of(survey.carts['cameraLift'])
    assert got[0]['rows'] == list(stack.rows_above) and got[0]['top'] == stack.top and got[0]['estimated']
    assert got[0]['height'] == 13 and got[0]['pitches'] == [24, 24, 24]
    assert got[1]['rows'] == [90, 66, 37, 5] and got[1]['top'] == 95


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_the_page_stops_a_slider_where_an_order_rule_would_break(survey, survey_view):
    """orderBounds: an axis of an order rule may go between its neighbours (both rules for the HAT)."""
    got = _node(f'''
import {{ orderAxes, orderBounds }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
const v = {{ 'frontCeiling.y': 300, 'hat.y': 200, 'rearCeiling.y': 20, 'frontTable.y': 250, 'rearTable.y': 67 }};
console.log(JSON.stringify({{
  chains: s.rules.filter((r) => r.kind === 'order').map((r) => orderAxes(s, r)),
  front: orderBounds(s, 'frontCeiling.y', v), hat: orderBounds(s, 'hat.y', v), rear: orderBounds(s, 'rearTable.y', v),
  free: orderBounds(s, 'hat.x', v),
}}));''', survey_view)
    assert got['chains'] == [survey.order_axes(r) for r in survey.rules if r['kind'] == 'order']
    assert got['front'] == [200, None] and got['rear'] == [None, 200]
    assert got['hat'] == [67, 250]                     # above both rear carts, below both front carts
    assert got['free'] == [None, None]


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_a_slider_stops_the_rule_gap_away_from_its_neighbour(survey_view):
    """orderBounds with a gap (Front ceiling Y >= Rear ceiling Y + 35): the gap short of each neighbour."""
    view = {**survey_view, 'rules': [{'id': 'g', 'kind': 'order', 'axis': 'y', 'carts': ['frontCeiling', 'rearCeiling'],
                                      'gap': 35, 'label': 'g', 'reason': 'g'}]}
    got = _node(f'''
import {{ orderBounds }} from '{_module('roomcoords.js')}';
const s = JSON.parse(await new Promise((r) => {{ let t = ''; process.stdin.on('data', (c) => t += c).on('end', () => r(t)); }}));
const v = {{ 'frontCeiling.y': 300, 'rearCeiling.y': 200 }};
console.log(JSON.stringify({{ front: orderBounds(s, 'frontCeiling.y', v), rear: orderBounds(s, 'rearCeiling.y', v) }}));''', view)
    assert got == {'front': [235, None], 'rear': [None, 265]}
