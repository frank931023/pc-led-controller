"""
What the 3D room's side panel and Live mode rely on beyond moving one axis:

  - a cart that turns names its tracked point (the yellow dot on a mic ring, the HATS mouth):
    distance from the reference point, turning with the rotation, and height above it
  - the side panel changes those numbers (and the rotation radius, and the speaker rows from the
    Speakers Settings): written to the survey file itself (mcc/rig_survey.json), in place, laid out
    as it is, with its own line endings; a typed number is a measurement
  - order rules: along an axis the carts stay in order, each at least the rule's gap ahead of the
    next (Front ceiling Y >= Rear ceiling Y + 35 cm), checked after every step of a job
  - which wall a rotation faces at 0° (the HAT: the elevator wall), and facing rules: the HAT never
    gets closer to a table with its back to it, checked on every step at the angle it is at then
  - Home of one cart: its device's Home sequence with the before-home rules applied, on the rig
    and in simulation; simulation moves nothing before it is homed, as the rig
  - a choice whose Home leaves it at a known option (the camera slider: right after SXH)
"""
import copy
import json
import math
import os

import pytest

from helpers import SAMPLE_SURVEY, apply, finished, simulate
from mcc import pi_client, services, speakers
from mcc.room import RoomConfig, SurveyError, load_survey, parse_survey
from mcc.room.jobs import RoomError, ends_out_of_order, home_plan, job_moves
from mcc.room.review import refused
from mcc.room.survey import format_survey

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
    survey = load_survey(SAMPLE_SURVEY)
    mouth = survey.carts['hat'].tracked_point
    assert mouth.label == 'Mouth (HATS MRP)' and mouth.distance[:2] == (15, False)      # the user's number
    assert mouth.above[:2] == (57, True)
    dot = survey.carts['frontCeiling'].tracked_point
    assert dot.distance[:2] == (20, False) and dot.above[0] == 0
    assert survey.carts['rearCeiling'].tracked_point.distance[1] is True                 # as the front: estimated
    assert survey.carts['hat'].offsets == {}                                             # no second copy of the mouth


@pytest.mark.parametrize('degrees, x, y', [(0, 100, 185), (90, 115, 200), (180, 100, 215), (-90, 85, 200)])
def test_the_point_is_where_the_cart_faces(degrees, x, y):
    """Heading 0 points at the Dixie wall (y goes down), 90 at the right wall (x goes up)."""
    at = load_survey(SAMPLE_SURVEY).carts['hat'].tracked_point.at({'x': 100, 'y': 200, 'z': 47}, degrees)
    assert at['x'] == pytest.approx(x) and at['y'] == pytest.approx(y) and at['z'] == pytest.approx(104)


def test_a_rotation_not_stated_turns_as_the_3d_model():
    survey = load_survey(SAMPLE_SURVEY)
    assert [survey.carts['frontCeiling'].heading(d) for d in (0, 90, -90)] == [0, 90, -90]   # Dixie, right, left


def test_where_a_rotation_faces_at_0_is_in_the_view():
    view = load_survey(SAMPLE_SURVEY).view()['carts']
    assert view['hat']['axes']['rot']['zero'] == {
        'wall': 'elevator', 'estimated': False,
        'basis': 'from the user on 2026-12-21: at 0° the HATS faces the elevator wall'}
    assert view['hat']['axes']['rot']['plus_90']['wall'] == 'right' and view['hat']['axes']['rot']['plus_90']['estimated']
    assert view['frontCeiling']['axes']['rot']['zero']['estimated'] is True    # not stated
    assert 'zero' not in view['hat']['axes']['y']


def test_a_rotation_faces_a_side_wall_at_0():
    raw = json.loads(open(SAMPLE_SURVEY, encoding='utf-8').read())
    raw['carts']['hat']['axes']['rot']['zero'] = 'floor'
    with pytest.raises(SurveyError, match='zero: the wall it faces at 0°'):
        parse_survey(raw)


def test_survey_view_has_the_tracked_point():
    view = load_survey(SAMPLE_SURVEY).view()['carts']['hat']['tracked_point']
    assert view['distance'] == {'value': 15, 'estimated': False,
                                'basis': "from the user: the mouth is not at the turntable's edge"}
    assert view['above']['estimated'] is True
    assert load_survey(SAMPLE_SURVEY).view()['carts']['frontTable']['tracked_point'] is None


@pytest.mark.parametrize('point, message', [
    ({'distance': -1}, 'must be 0 or more'),
    ({'distance': 'far'}, 'expected a number'),
    ('mouth', 'must be an object'),
])
def test_a_bad_tracked_point_says_where(point, message):
    raw = json.load(open(SAMPLE_SURVEY, encoding='utf-8'))
    raw['carts']['hat']['tracked_point'] = point
    with pytest.raises(SurveyError, match=message):
        parse_survey(raw)


def test_only_a_cart_that_turns_has_a_tracked_point():
    raw = json.load(open(SAMPLE_SURVEY, encoding='utf-8'))
    raw['carts']['frontTable']['tracked_point'] = {'distance': 5}
    with pytest.raises(SurveyError, match='only a cart with a rotation axis'):
        parse_survey(raw)


# ═════════════════════════ editing from the side panel ═════════════════════════

class SurveyCopy:
    """A copy of the sample survey as mcc/rig_survey.json, and what it said before the test."""

    def __init__(self, tmp_path):
        self.path = tmp_path / 'rig_survey.json'
        self.path.write_text(open(SAMPLE_SURVEY, encoding='utf-8').read(), encoding='utf-8')
        self.before = self.path.read_bytes()

    def unchanged(self):
        return self.path.read_bytes() == self.before

    def raw(self):
        return json.loads(self.path.read_text(encoding='utf-8'))


@pytest.fixture
def config(tmp_path):
    copy_ = SurveyCopy(tmp_path)
    return RoomConfig(str(copy_.path)), copy_


def test_an_edit_is_written_to_the_survey_file_as_a_measurement(config):
    cfg, file = config
    survey = cfg.edit_cart('hat', {'tracked_point': {'above': 60}})
    assert survey.carts['hat'].tracked_point.above[:2] == (60, False)                 # no longer estimated
    assert cfg.survey().carts['hat'].tracked_point.above[:2] == (60, False)           # also read back
    assert 'set in the 3D room on' in survey.carts['hat'].tracked_point.above[2]
    assert survey.carts['hat'].tracked_point.distance[2] == "from the user: the mouth is not at the turntable's edge"
    above = file.raw()['carts']['hat']['tracked_point']['above']
    assert above['value'] == 60 and 'estimated' not in above and above['basis'].startswith('set in the 3D room on')
    assert cfg.info() == {'path': str(file.path), 'error': None}


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_a_save_changes_only_its_lines_in_place(tmp_path, newline):
    """git diff shows the numbers that changed: the file keeps its layout (format_survey) and its
    line endings (CRLF in a Windows checkout), and stays the same file (Docker mounts it)."""
    path = tmp_path / 'rig_survey.json'
    raw = json.load(open(SAMPLE_SURVEY, encoding='utf-8'))
    path.write_bytes(format_survey(raw).replace('\n', newline).encode('utf-8'))
    inode = os.stat(path).st_ino
    RoomConfig(str(path)).edit_cart('hat', {'tracked_point': {'above': 60}})
    text = path.read_bytes().decode('utf-8')
    above = json.loads(text)['carts']['hat']['tracked_point']['above']
    assert above['value'] == 60
    raw['carts']['hat']['tracked_point']['above'] = above                 # all the rest as it was, laid out the same
    assert text == format_survey(raw).replace('\n', newline)
    assert os.stat(path).st_ino == inode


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
    ({'offsets': {}}, 'offsets: send'),
    ({'offsets': {'speaker_height': -1}}, 'offsets.speaker_height must be a number 0 … 500 cm'),
    ({'offsets': {'display_face': 3}}, 'hat has no offset display_face'),
])
def test_bad_edits_are_refused_and_nothing_is_written(config, changes, message):
    cfg, file = config
    with pytest.raises(SurveyError, match=message):
        cfg.edit_cart('hat', changes)
    assert file.unchanged()


def test_the_speaker_rows_are_edited_like_the_tracked_point(config):
    """The Speakers Settings: a speaker's height and the rows bottom to bottom (offsets of the cart)."""
    cfg, _ = config
    survey = cfg.edit_cart('cameraLift', {'offsets': {'speaker_height': 14, 'pitch_56_78': 25}})
    for off in (survey.carts['cameraLift'].offsets, cfg.survey().carts['cameraLift'].offsets):   # also read back
        assert off['speaker_height'][:2] == (14, False)                  # typed: a measurement
        assert off['pitch_56_78'][:2] == (25, False)
        assert off['pitch_34_56'][:2] == (24, True)                      # unchanged: still estimated
    assert speakers.lift_of(survey).rows_above == (80, 56, 32, 7)        # 14 / 2, + 25, + 24, + 24
    assert speakers.lift_of(cfg.survey()).rows_above == (80, 56, 32, 7)
    assert cfg.survey().carts['cameraLift'].offset_labels['speaker_height'] == 'Speaker height'   # the label stays


def test_a_measured_point_is_edited_like_a_tape_measurement(config):
    """The cart's Settings: "at firmware fw the reference point is cm from wall W", per point."""
    cfg, _ = config
    survey = cfg.edit_cart('rearCeiling', {'points': {'y': [{'fw': 0, 'cm': 21, 'from': 'dixie'},
                                                           {'fw': 3975, 'cm': 102.5, 'from': 'elevator'}]}})
    a = survey.axis('rearCeiling.y')
    assert a.to_room(0) == 21 and a.points[0].basis.startswith('set in the 3D room on') and not a.points[0].estimated
    assert a.points[1].estimated                                          # the far end did not change: still estimated
    assert cfg.survey().axis('rearCeiling.y').to_room(0) == 21              # read back
    survey = cfg.edit_cart('rearCeiling', {'points': {'y': [{'fw': 0, 'cm': 21, 'from': 'dixie'},
                                                           {'fw': 3975, 'cm': 100, 'from': 'elevator'}]}})
    assert survey.axis('rearCeiling.y').measured                           # both ends measured: it moves for real now


def test_fixed_positions_and_choice_places_are_edited(config):
    """A position is cm from a wall of its axis, as a point is."""
    cfg, file = config
    survey = cfg.edit_cart('dixie', {'fixed': {'y': {'cm': 46, 'from': 'dixie'}, 'x': {'cm': 170.5, 'from': 'left'}}})
    assert survey.carts['dixie'].fixed['y'][:2] == (46, False)
    assert file.raw()['carts']['dixie']['x'] == {'value': 'centre'}       # the middle as before: as it was
    survey = cfg.edit_cart('cameraLift', {'fixed': {'y': {'cm': 20, 'from': 'elevator'}}})
    y = survey.carts['cameraLift'].fixed['y']
    assert (y.at, y.cm, y.wall, y.estimated) == (500, 20, 'elevator', False)
    assert cfg.survey().carts['cameraLift'].fixed['y'].at == 500           # read back
    survey = cfg.edit_cart('cameraLift', {'places': {'cameras': {'left': {'x': {'cm': 151, 'from': 'right'}}}}})
    at = survey.carts['cameraLift'].choices['cameras'].at
    assert at['left']['x'][:2] == (190, False) and at['left']['x'].wall == 'right' and at['right']['x'].estimated


@pytest.mark.parametrize('cart, changes, message', [
    ('hat', {'points': {'x': [{'fw': 0, 'cm': 30, 'from': 'left'}]}}, 'send all 2 of its points'),
    ('hat', {'points': {'x': [{'fw': 0, 'cm': 342, 'from': 'left'}, {'fw': 2808, 'cm': 30, 'from': 'right'}]}},
     '342 cm from the left wall is outside the room'),
    ('cameraLift', {'points': {'z': [{'fw': 80, 'cm': 26, 'from': 'floor'}, {'fw': 182, 'cm': 125, 'from': 'floor'}]}},
     r'points.z\[0\].fw: ESP takes 82 … 182'),
    ('hat', {'points': {'x': [{'fw': 0, 'cm': 30, 'from': 'floor'}, {'fw': 2808, 'cm': 30, 'from': 'right'}]}},
     'Not saved: .*same room axis'),
    ('hat', {'points': {'x': [{'fw': 'a', 'cm': 30, 'from': 'left'}]}}, r'points.x\[0\].fw must be a number'),
    ('hat', {'points': {'rot': [{'fw': 0, 'cm': 0, 'from': 'left'}]}}, "hat has no measured axis 'rot'"),
    ('hat', {'fixed': {'x': {'cm': 100, 'from': 'left'}}}, 'hat is not fixed along x'),
    ('dixie', {'fixed': {'y': {'cm': 600, 'from': 'dixie'}}}, 'fixed.y: 600 cm from the dixie wall is outside the room'),
    ('dixie', {'fixed': {'y': 46}}, r'fixed.y: send \{"cm", "from"\}'),
    ('dixie', {'fixed': {'y': {'cm': 46, 'from': 'left'}}}, 'fixed.y.from: along y it is measured from the dixie or elevator wall'),
    ('cameraLift', {'places': {'cameras': {'left': {'y': {'cm': 100, 'from': 'dixie'}}}}}, 'cameras left has no place along y'),
    ('hat', {'room': {}}, 'Cannot change room here'),
    # measured from the wrong wall: the camera lift drawn at the Dixie end, its speaker front through that wall
    ('cameraLift', {'fixed': {'y': {'cm': 12, 'from': 'dixie'}}, 'offsets': {'speaker_front': 30}},
     'Not saved: Speaker front: the reference point can be 12 cm from the dixie wall, '
     'so 30 cm toward it ends 18 cm beyond the wall'),
    ('dixie', {'offsets': {'display_face': 480}},
     'Not saved: Display face: the reference point can be 475 cm from the elevator wall, '
     'so 480 cm toward it ends 5 cm beyond the wall'),
    # two rows bottom to bottom closer than a speaker is tall: the rows would overlap
    ('cameraLift', {'offsets': {'pitch_12_34': 12}}, r'Not saved: .*bottom to bottom must be at least the speaker height \(13 cm\)'),
    ('cameraLift', {'offsets': {'speaker_height': 25}}, r'at least the speaker height \(25 cm\)'),
])
def test_bad_number_edits_are_refused(config, cart, changes, message):
    cfg, file = config
    with pytest.raises(SurveyError, match=message):
        cfg.edit_cart(cart, changes)
    assert file.unchanged()


def test_the_camera_lift_as_measured_from_the_elevator_wall(config):
    """Elevator wall to the back of the back plate 12 cm, back plate to the speaker front 18 cm."""
    cfg, _ = config
    survey = cfg.edit_cart('cameraLift', {'fixed': {'y': {'cm': 12, 'from': 'elevator'}}, 'offsets': {'speaker_front': 18}})
    lift = survey.carts['cameraLift']
    assert lift.fixed['y'].at == 508 and lift.offsets['speaker_front'][:2] == (18, False)
    assert lift.offsets_beyond_walls(survey.room) == []


def test_an_offset_is_checked_from_every_place_the_cart_reaches():
    """Along an axis it moves: from the end of its travel nearest the wall it points to."""
    raw = json.load(open(SAMPLE_SURVEY, encoding='utf-8'))
    raw['carts']['hat']['offsets'] = {'arm': {'label': 'Arm', 'toward': 'elevator', 'value': 150}}
    survey = parse_survey(raw)                                      # HAT y 105 … 397 of 520
    assert survey.carts['hat'].offsets_beyond_walls(survey.room) == [
        'Arm: the reference point can be 123 cm from the elevator wall, so 150 cm toward it ends 27 cm beyond the wall']
    raw['carts']['hat']['offsets']['arm'].update(toward='dixie', value=105)
    survey = parse_survey(raw)
    assert survey.carts['hat'].offsets_beyond_walls(survey.room) == []      # exactly at the Dixie wall


def test_no_edit_while_a_job_runs(rig, monkeypatch, tmp_path):
    file = SurveyCopy(tmp_path)
    monkeypatch.setattr(services.room, 'config', RoomConfig(str(file.path)))
    monkeypatch.setattr(services.room, 'current', lambda: {'state': 'running'})
    resp = rig.client.patch('/api/room/survey/carts/dixie', json={'fixed': {'y': 46}})
    assert resp.status_code == 409 and 'job is running' in resp.get_json()['error']
    assert file.unchanged()


def test_a_cart_without_rotation_cannot_get_a_tracked_point(config):
    cfg, file = config
    with pytest.raises(SurveyError, match='Not saved: .*only a cart with a rotation axis'):
        cfg.edit_cart('frontTable', {'tracked_point': {'distance': 5}})
    assert file.unchanged()


def test_edit_api(rig, monkeypatch, tmp_path):
    monkeypatch.setattr(services.room, 'config', RoomConfig(str(SurveyCopy(tmp_path).path)))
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


def test_an_order_rule_gap_is_0_or_more():
    with pytest.raises(SurveyError, match='gap: must be 0 or more'):
        parse_survey(with_rules({**ORDER, 'gap': -1}))
    with pytest.raises(SurveyError, match='gap: expected a number'):
        parse_survey(with_rules({**ORDER, 'gap': 'x'}))


def test_with_a_gap_each_cart_stays_that_far_ahead():
    """Front ceiling Y >= Rear ceiling Y + 35: level is not enough, the carts have a size."""
    survey = parse_survey(with_rules({**ORDER, 'gap': 0.3}))
    by_id = {a.id: a for a in survey.axes()}
    assert ends_out_of_order(survey, by_id, {'a.lift': 1.0, 'b.z': 1.3}) == []
    assert ends_out_of_order(survey, by_id, {'a.lift': 1.0, 'b.z': 1.2}) == [
        'Z: B ≥ A: Cart B — Z at 1.2 cm ends less than 0.3 cm ahead of Cart A — lift at 1 cm']


def test_a_step_closer_than_the_gap_is_refused(rig):
    write_survey(rig, with_rules({**ORDER, 'gap': 0.3}))
    rig.home('pi-01', 'SYH')
    rig.home('pi-02', 'SZH')                        # a.lift 0.5, b.z 0
    resp = apply(rig, {'b.z': 0.7})
    assert resp.status_code == 400 and rig.sent == []
    assert resp.get_json()['problems'] == [
        'Z: B ≥ A: moving Cart B — Z to 0.7 cm leaves Cart B — Z at 0.7 cm, less than 0.3 cm ahead of '
        'Cart A — lift at 0.5 cm']
    assert finished(rig, apply(rig, {'b.z': 0.8}).get_json()['job']['id'])['state'] == 'done'


def test_the_real_rig_keeps_ceiling_and_table_carts_in_order_along_y():
    survey = load_survey(SAMPLE_SURVEY)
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


def test_a_setup_listed_as_ending_out_of_order_is_refused_wherever_the_carts_start(rig):
    """The setups list (review.py) names it before anyone tries; Apply refuses it from anywhere."""
    write_survey(rig, with_rules(ORDER))
    survey = services.room.config.survey()
    setup = {'a.lift': 1.0, 'b.z': 0.5}
    assert ends_out_of_order(survey, {a.id: a for a in survey.axes()}, setup) == refused(survey, setup) == [
        'Z: B ≥ A: Cart B — Z at 0.5 cm ends behind Cart A — lift at 1 cm']
    rig.home('pi-01', 'SYH')
    rig.home('pi-02', 'SZH')
    for b_start in (0.5, 1.5):                      # B level with A at Home (0.5), then above where A goes
        assert finished(rig, apply(rig, {'b.z': b_start}).get_json()['job']['id'])['state'] == 'done'
        rig.sent.clear()
        resp = apply(rig, setup)
        assert resp.status_code == 400 and rig.sent == [], resp.get_json()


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


# ═════════════════════════ facing rules ═════════════════════════
# The sample rig: the HAT faces the elevator wall at 0° and the right wall at +90°; the Front table
# is on its elevator side (higher y), the Rear table on its Dixie side.

FACING = 'Never backs into a table'
TO_FRONT = ('hat.rot', 0.0, f'turns to face Front table cart first ({FACING})')
TO_REAR = ('hat.rot', 180.0, f'turns to face Rear table cart first ({FACING})')


@pytest.fixture
def sample():
    survey = load_survey(SAMPLE_SURVEY)
    return survey, {a.id: a for a in survey.axes()}


def moves(sample, wanted, **now):
    """job_moves from the HAT at (200, 200) cm, 0°, between the tables; or (status, problems)."""
    survey, by_id = sample
    at = {'hat.x': 200, 'hat.y': 200, 'hat.z': 60, 'hat.rot': 0, 'frontTable.y': 350, 'rearTable.y': 100}
    at.update({k.replace('_', '.'): v for k, v in now.items()})
    try:
        return job_moves(survey, by_id, wanted, at)
    except RoomError as e:
        return e.http_status, e.problems


@pytest.mark.parametrize('degrees, heading', [(0, 180), (90, 90), (180, 0), (-90, 270)])
def test_the_rotation_turns_as_measured(sample, degrees, heading):
    """0° the elevator wall, +90° the right wall (the Front ceiling cart, from the user; the HAT the same)."""
    survey, _ = sample
    assert survey.carts['hat'].heading(degrees) == heading
    assert survey.carts['hat'].rotation.sense == -1


@pytest.mark.parametrize('degrees', [0, 45, 90, -90, -30])
def test_facing_the_front_table_the_hat_just_moves(sample, degrees):
    assert moves(sample, {'hat.y': 300}, hat_rot=degrees) == [('hat.y', 300, '')]


@pytest.mark.parametrize('degrees', [180, -180, 91, -135])
def test_with_its_back_to_the_front_table_it_turns_to_0_first(sample, degrees):
    assert moves(sample, {'hat.y': 300}, hat_rot=degrees) == [TO_FRONT, ('hat.y', 300, '')]


def test_the_rear_table_the_same_way_round_the_nearer_way(sample):
    """Best at ±180° (facing the Dixie side): from 30° it turns to 180°, from -30° to -180°."""
    for degrees in (180, -180, 90, -120):
        assert moves(sample, {'hat.y': 150}, hat_rot=degrees) == [('hat.y', 150, '')]
    assert moves(sample, {'hat.y': 150}, hat_rot=30) == [TO_REAR, ('hat.y', 150, '')]
    assert moves(sample, {'hat.y': 150}, hat_rot=-30)[0] == ('hat.rot', -180.0, TO_REAR[2])


def test_a_table_moving_closer_counts_as_well(sample):
    assert moves(sample, {'rearTable.y': 150}) == [TO_REAR, ('rearTable.y', 150, '')]
    assert moves(sample, {'frontTable.y': 300}) == [('frontTable.y', 300, '')]


def test_moving_away_needs_no_turn(sample):
    assert moves(sample, {'frontTable.y': 400}, hat_rot=180) == [('frontTable.y', 400, '')]
    assert moves(sample, {'rearTable.y': 67}) == [('rearTable.y', 67, '')]


def test_it_turns_to_the_setups_angle_when_that_faces_the_table(sample):
    """Then its own turn (after Y, in axis-table order) is done already and left out."""
    assert moves(sample, {'hat.y': 300, 'hat.rot': 45}, hat_rot=180) == [
        ('hat.rot', 45, f'turns to face Front table cart first ({FACING})'), ('hat.y', 300, '')]


def test_it_turns_to_the_setups_angle_at_the_end(sample):
    """T5-07 from Home: the Rear table comes up behind the HAT at 0°, so it faces it on the way."""
    assert moves(sample, {'hat.y': 260, 'hat.rot': 0, 'frontTable.y': 355, 'rearTable.y': 145}, hat_y=105, rearTable_y=67,
                 frontTable_y=436) == [
        ('hat.y', 260, ''), ('hat.rot', 0, ''), ('frontTable.y', 355, ''),
        TO_REAR, ('rearTable.y', 145, ''), ('hat.rot', 0, "turns to the setup's angle at the end")]


def test_it_never_turns_where_it_must_not(sample):
    status, problems = moves(sample, {'hat.y': 300}, hat_rot=180, hat_x=311)
    assert status == 400 and problems == [
        f'{FACING}: before moving HAT cart — Y to 300 cm, HAT cart has to turn to 0° to face Front table cart, '
        'but it must not turn where it is (No rotation near a wall): move it away from there first']


def test_where_the_hat_is_and_faces_must_be_known(sample):
    status, problems = moves(sample, {'hat.y': 300}, hat_rot=None)
    assert status == 409 and problems == [f'{FACING}: where HAT cart — Rotation is, is not known']
    assert moves(sample, {'hat.y': 300}, hat_x=None)[0] == 409             # where it would turn
    assert moves(sample, {'hat.x': 170}, hat_rot=None) == [('hat.x', 170, '')]   # X: not along the rule


@pytest.fixture
def sample_room(rig, tmp_path, monkeypatch):
    """The control center on the sample rig, simulated, every axis homed."""
    from mcc.room import Room, RoomState, Simulation
    from conftest import short_sleep
    monkeypatch.setattr(services, 'room', Room(RoomConfig(SAMPLE_SURVEY), RoomState(str(tmp_path / 'state.json')),
                                               Simulation(str(tmp_path / 'sim.json')), sleep=short_sleep))
    simulate(rig, mode='auto', speed=100)
    return rig


def test_the_plan_apply_shows_has_the_turns_and_why(sample_room):
    resp = apply(sample_room, {'hat.x': 170.5, 'hat.y': 260, 'hat.rot': 0, 'rearTable.y': 145}, check=True)
    assert resp.status_code == 200, resp.get_json()
    steps = [(x['axis'], x['from'], x['to'], x['why']) for x in resp.get_json()['job']['steps']]
    assert steps == [('hat.x', 311, 170.5, ''), ('hat.y', 105, 260, ''),
                     ('hat.rot', 0, 180.0, TO_REAR[2]), ('rearTable.y', 67, 145, ''),
                     ('hat.rot', 180.0, 0, "turns to the setup's angle at the end")]
    job = finished(sample_room, apply(sample_room, {'hat.x': 170.5, 'hat.y': 260, 'hat.rot': 0, 'rearTable.y': 145})
                   .get_json()['job']['id'])
    assert job['state'] == 'done' and [s['command'] for s in job['steps']][2:] == ['RM,180', 'SYMA,780', 'RM,0']


def test_a_facing_rule_needs_a_cart_that_turns_and_carts_along_its_axis():
    raw = json.loads(open(SAMPLE_SURVEY, encoding='utf-8').read())
    rule = next(r for r in raw['rules'] if r['kind'] == 'facing')
    for change, error in (({'cart': 'frontTable'}, 'frontTable has no rotation axis'),
                          ({'toward': []}, 'a facing rule needs "axis"'),
                          ({'toward': ['dixie']}, 'dixie has no axis along y'),
                          ({'axis': 'z'}, 'a facing rule needs "axis" \\(x or y\\)')):
        raw['rules'] = [{**rule, **change}]
        with pytest.raises(SurveyError, match=error):
            parse_survey(raw)


def test_plus_90_is_a_wall_next_to_zero():
    raw = json.loads(open(SAMPLE_SURVEY, encoding='utf-8').read())
    raw['carts']['hat']['axes']['rot']['plus_90'] = 'dixie'             # opposite the elevator wall
    with pytest.raises(SurveyError, match='plus_90: the wall it faces at \\+90°, next to the one at 0°'):
        parse_survey(raw)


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
    survey = load_survey(SAMPLE_SURVEY)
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
    monkeypatch.setattr(services, 'room', Room(RoomConfig(SAMPLE_SURVEY), RoomState(str(tmp_path / 's.json')),
                                               Simulation(None), sleep=short_sleep))
    return rig, {a.id: a for a in services.room.axes()}
