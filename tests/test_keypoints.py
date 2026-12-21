"""
Key points (mcc/room/keypoints.py) and the setup check (mcc/room/review.py), on the sample rig:

  - each cart's key points from axis values: the tracked point turning with the cart, the speakers'
    front centres following the elevator and the camera slider, the table top, none for the Dixie cart
  - the same points the 3D room computes (roomcoords.js, run in node)
  - a saved setup records where its key points are; the list checks every setup each time: what
    Apply would refuse, and a key point a later survey change moved
"""
import json
import shutil
import subprocess
import os

import pytest

from helpers import SAMPLE_SURVEY
from mcc import services
from mcc.room import Room, RoomConfig, RoomState, Simulation, load_survey
from mcc.room.keypoints import key_points, speaker_columns
from mcc.room.review import MOVED_CM, moved, refused, review
from mcc.setups import SetupStore

from conftest import short_sleep

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOUTH = 'Mouth (HATS MRP)'
DOT = 'Yellow dot on the mic ring'


@pytest.fixture(scope='module')
def survey():
    return load_survey(SAMPLE_SURVEY)


# ═════════════════════════ key points ═════════════════════════

def test_at_home_every_cart_with_a_key_point_has_it(survey):
    """An axis left out is where the axis table starts it (Home): what the 3D room shows on load."""
    got = key_points(survey, {})
    assert set(got) == {'frontCeiling', 'rearCeiling', 'hat', 'frontTable', 'rearTable', 'cameraLift'}
    assert got['hat'] == {MOUTH: [311, 120, 104]}               # turntable (311, 105, 47): at 0° 15 cm towards the elevator, 57 cm up
    assert got['frontCeiling'] == {DOT: [32, 432, 71]}          # ring centre (32, 452, 71), 20 cm towards Dixie
    assert got['rearTable'] == {'table top': [170.5, 67, 72]}
    assert list(got['cameraLift']) == [f'Speaker {n}' for n in range(1, 9)]


def test_the_dixie_cart_has_none(survey):
    assert 'dixie' not in key_points(survey, {'dixie.camera': 'bottom'})


@pytest.mark.parametrize('degrees, x, y', [(0, 311, 120), (90, 326, 105), (180, 311, 90), (-90, 296, 105)])
def test_a_tracked_point_turns_with_the_cart(survey, degrees, x, y):
    """The HAT faces the elevator wall at 0° (its rotation's zero), the right wall at +90° (plus_90)."""
    assert key_points(survey, {'hat.rot': degrees})['hat'][MOUTH] == [x, y, 104]


def test_the_axes_move_the_point(survey):
    got = key_points(survey, {'hat.x': 200, 'hat.y': 250, 'hat.z': 60, 'rearTable.y': 150, 'rearTable.top': 75})
    assert got['hat'][MOUTH] == [200, 265, 117]
    assert got['rearTable']['table top'] == [170.5, 150, 75]


def test_speakers_follow_the_elevator_and_the_slider(survey):
    """Columns as far apart as the slider moves the array; 1-2 the top row, odd numbers the left column."""
    assert speaker_columns(survey.carts['cameraLift']) == 46
    right = key_points(survey, {'cameraLift.z': 50})['cameraLift']           # Home: cameras right
    assert right['Speaker 1'] == [124.5, 482, 50 + 78.5] and right['Speaker 8'] == [170.5, 482, 50 + 6.5]
    left = key_points(survey, {'cameraLift.z': 50, 'cameraLift.cameras': 'left'})['cameraLift']
    assert [p[0] - q[0] for p, q in zip(left.values(), right.values())] == [46] * 8


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_the_3d_room_computes_the_same_speakers(survey):
    """roomcoords.js speakerFront, for the reference point the server computes, gives the server's points."""
    ref = {'x': 193.5, 'y': 503, 'z': 40}                          # cameras left, elevator at 40 cm
    script = f'''
import {{ speakerFront }} from '{'file:///' + os.path.join(ROOT, 'static', 'room', 'roomcoords.js').replace(os.sep, '/')}';
const s = JSON.parse(process.argv[1]);
const cart = s.carts.cameraLift;
console.log(JSON.stringify([1, 2, 3, 4, 5, 6, 7, 8].map((n) => speakerFront(cart, {json.dumps(ref)}, n, cart.offsets.speaker_front.value))));'''
    out = subprocess.run(['node', '--input-type=module', '-e', script, json.dumps(survey.view())],
                         capture_output=True, text=True, timeout=30, check=True)
    js = [[round(p[k], 1) for k in 'xyz'] for p in json.loads(out.stdout)]
    server = key_points(survey, {'cameraLift.z': 40, 'cameraLift.cameras': 'left'})['cameraLift']
    assert js == list(server.values())


# ═════════════════════════ the setup check ═════════════════════════

def test_a_setup_apply_takes_has_no_problem(survey):
    values = {'hat.x': 200, 'hat.rot': 30, 'cameraLift.z': 60}
    assert review(survey, {'axes': values, 'key_points': key_points(survey, values)}) == []


def test_what_apply_would_refuse_is_listed_in_its_words(survey):
    assert refused(survey, {'hat.x': 999, 'gone.x': 1, 'rearCeiling.y': 100}) == [
        'hat.x (HAT cart — X): 999 is outside 30 … 311 cm', 'Unknown axis "gone.x"']
    assert refused(survey, {'rearCeiling.y': 100}) == [
        'Estimated in rig_survey.json, measure them first: rearCeiling.y']


def test_a_setup_that_ends_out_of_order_is_listed_with_every_other_problem(survey):
    """Apply refuses it wherever the carts start, so it is listed along with the estimated axis."""
    assert refused(survey, {'frontCeiling.y': 300, 'hat.y': 150, 'rearCeiling.y': 200}) == [
        'Estimated in rig_survey.json, measure them first: rearCeiling.y',
        'Y: Front ceiling ≥ HAT ≥ Rear ceiling: HAT cart — Y at 150 cm ends behind Rear ceiling cart — Y at 200 cm']


def test_out_of_order_counts_only_carts_the_setup_moves(survey):
    """Two carts of a rule set by the setup are compared; a cart it leaves where it is depends on
    where that is when it is applied, which Apply checks then (the order on the way too)."""
    assert refused(survey, {'frontCeiling.y': 300, 'hat.y': 350}) == [
        'Y: Front ceiling ≥ HAT ≥ Rear ceiling: Front ceiling cart — Y at 300 cm ends behind HAT cart — Y at 350 cm']
    assert refused(survey, {'frontCeiling.y': 300, 'hat.y': 250}) == []
    assert refused(survey, {'hat.y': 397}) == []                    # nothing to compare it with


def test_a_key_point_moved_by_the_survey_is_listed(survey):
    values = {'hat.z': 60}
    saved = key_points(survey, values)
    saved['hat'][MOUTH][2] -= 16                                    # saved when the mouth was 16 cm lower
    assert moved(survey, values, saved) == [
        'HAT cart · Mouth (HATS MRP): 16.0 cm from where it was when saved (the rig survey changed), now (311, 120, 117) cm']


def test_less_than_half_a_centimetre_is_not_a_move(survey):
    saved = key_points(survey, {})
    saved['hat'][MOUTH][0] += MOVED_CM
    assert moved(survey, {}, saved) == []


def test_a_setup_saved_before_key_points_has_nothing_to_compare(survey):
    assert review(survey, {'axes': {'hat.x': 200}}) == []


# ═════════════════════════ through the API ═════════════════════════

@pytest.fixture
def room(rig, tmp_path, monkeypatch):
    """The control center on a copy of the sample rig (its 3D room edits go there), no examples."""
    survey_file = tmp_path / 'rig_survey.json'
    shutil.copyfile(SAMPLE_SURVEY, survey_file)
    monkeypatch.setattr(services, 'room', Room(RoomConfig(str(survey_file)),
                                               RoomState(str(tmp_path / 'state.json')),
                                               Simulation(str(tmp_path / 'sim.json')), sleep=short_sleep))
    monkeypatch.setattr(services, 'setups', SetupStore(str(tmp_path / 'setups')))
    return rig


def save(room, axes):
    resp = room.client.post('/api/room/setups', json={'name': 'Near field', 'axes': axes})
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()


def test_a_saved_setup_records_its_key_points(room):
    body = save(room, {'hat.x': 200, 'hat.z': 60})
    assert body['setup']['key_points']['hat'] == {MOUTH: [200, 120, 117]}
    stored = json.loads((room.tmp / 'setups' / f'{body["setup"]["id"]}.json').read_text(encoding='utf-8'))
    assert stored['key_points'] == body['setup']['key_points']


def test_the_list_checks_every_setup_against_the_survey_as_it_is_now(room):
    setup_id = save(room, {'hat.z': 60})['setup']['id']
    listed = lambda: next(s for s in room.client.get('/api/room/setups').get_json()['setups'] if s['id'] == setup_id)
    assert listed()['problems'] == []
    # the mouth measured 16 cm higher above its turntable, in the cart's Settings
    resp = room.client.patch('/api/room/survey/carts/hat', json={'tracked_point': {'above': 73}})
    assert resp.status_code == 200, resp.get_json()
    assert listed()['problems'] == [
        'HAT cart · Mouth (HATS MRP): 16.0 cm from where it was when saved (the rig survey changed), now (311, 120, 133) cm']
