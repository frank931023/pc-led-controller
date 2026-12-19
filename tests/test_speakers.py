"""
The camera lift cart's 8 speaker buttons (mcc/speakers.py, GET /api/pi/<id>/speakers):
which column command and which ESP bring each speaker's centre to the chosen height.

The elevator comes from rig_survey.json: ESP 82 puts the bottom of speakers 7 and 8 26 cm above
the floor, ESP 182 125 cm (0.99 cm per ESP); the rows' centres are 78.5 / 54.5 / 30.5 / 6.5 cm
above that point (speakers 13 cm tall, rows 24 cm bottom to bottom: the offsets speaker_height and
pitch_*).
"""
from dataclasses import replace

import pytest

from helpers import SAMPLE_SURVEY
from mcc import services, speakers
from mcc.room import RoomConfig
from mcc.room.survey import load_survey
from mcc.speakers import SpeakerError

CFG = speakers.settings({})
LIFT = speakers.lift_of(load_survey(SAMPLE_SURVEY))


def test_the_lift_is_the_measured_elevator_line():
    assert LIFT.esp == (82, 182) and LIFT.to_cm(82) == pytest.approx(26) and LIFT.to_cm(182) == pytest.approx(125)
    assert LIFT.rows_above == (78.5, 54.5, 30.5, 6.5) and LIFT.estimated


def with_stack(**cm):
    cart = load_survey(SAMPLE_SURVEY).carts['cameraLift']
    return replace(cart, offsets={**cart.offsets, **{k: (v, False, '') for k, v in cm.items()}})


def test_the_rows_stack_up_from_a_speaker_height_and_the_rows_bottom_to_bottom():
    """Bottom row: half a speaker up; each row above: its pitch (bottom to bottom) higher, as the
    user measures it: 10 cm speakers, 24 / 29 / 32 cm bottom to bottom -> 90 / 66 / 37 / 5."""
    stack = speakers.stack_of(with_stack(speaker_height=10, pitch_12_34=24, pitch_34_56=29, pitch_56_78=32))
    assert stack.rows_above == (90, 66, 37, 5) and stack.top == 95 and not stack.estimated
    assert speakers.stack_of(load_survey(SAMPLE_SURVEY).carts['cameraLift']).top == 85        # 3 x 24 + 13
    assert speakers.stack_of(with_stack(speaker_height=10, pitch_12_34=10)).rows_above[:2] == (63, 53)   # rows touching


@pytest.mark.parametrize('cm, message', [
    ({'speaker_height': 0}, 'a speaker height above 0'),
    ({'pitch_34_56': 12.9}, r'at least the speaker height \(13 cm\), or the rows overlap'),
])
def test_a_stack_that_cannot_be(cm, message):
    with pytest.raises(SpeakerError, match=message):
        speakers.stack_of(with_stack(**cm))
    cart = load_survey(SAMPLE_SURVEY).carts['cameraLift']
    with pytest.raises(SpeakerError, match="needs the offset 'pitch_12_34'"):
        speakers.stack_of(replace(cart, offsets={k: v for k, v in cart.offsets.items() if k != 'pitch_12_34'}))


# ════════════════════════════════════════════════════════════════════════════
#  Layout and plans
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize('n, row, column', [
    (1, 0, 0), (2, 0, 1), (3, 1, 0), (4, 1, 1), (5, 2, 0), (6, 2, 1), (7, 3, 0), (8, 3, 1)])
def test_numbering_reads_left_to_right_top_to_bottom(n, row, column):
    assert speakers.position(n) == (row, column)


@pytest.mark.parametrize('n', [0, 9, -1, '1', 1.0, True])
def test_only_speakers_1_to_8_exist(n):
    with pytest.raises(SpeakerError, match='Speaker must be 1 – 8'):
        speakers.position(n)


@pytest.mark.parametrize('n, commands', [
    (1, ['SXML', 'ESP,108']),       # top row: 78.5 cm above the reference -> reference at 51.5 cm
    (2, ['SXMR', 'ESP,108']),
    (3, ['SXML', 'ESP,132']),       # 75.5 cm: (75.5 + 55.18) / 0.99 = 132
    (4, ['SXMR', 'ESP,132']),
    (5, ['SXML', 'ESP,156']),
    (6, ['SXMR', 'ESP,156']),
    (7, ['SXML', 'ESP,180']),       # bottom row: 6.5 cm above it -> the elevator goes up
    (8, ['SXMR', 'ESP,180']),
])
def test_each_speaker_to_130_cm(n, commands):
    p = speakers.plan(n, 130, CFG, LIFT)
    assert p['commands'] == commands and p['problem'] is None
    assert p['column'] == ('left' if n % 2 else 'right') and p['row'] == (n + 1) // 2


def test_a_plan_says_where_the_reference_point_goes_and_which_column_command():
    p = speakers.plan(3, 130, CFG, LIFT)               # ESP 132: -55.18 + 0.99 * 132
    assert p['reference_cm'] == 75.5 and p['column_command'] == 'SXML'
    assert speakers.plan(1, 130, CFG, LIFT)['reference_cm'] == 51.74    # ESP 108, not the exact 51.5
    assert speakers.plan(8, 120, speakers.settings({'column_commands': ['SXML', '']}), LIFT)['column_command'] == ''


def test_esp_is_rounded_to_whole_centimetres():
    assert speakers.plan(3, 130.4, CFG, LIFT)['commands'][-1] == 'ESP,132'
    assert speakers.plan(3, 130.6, CFG, LIFT)['commands'][-1] == 'ESP,133'


@pytest.mark.parametrize('n, height, ok', [
    (1, 104.5, True), (1, 103.5, False),    # top row: ESP 82 … 182 → 104.5 … 203.5 cm
    (1, 203.5, True), (1, 204.5, False),
    (8, 32.5, True), (8, 31.5, False),      # bottom row: 32.5 … 131.5 cm
    (8, 131.5, True), (8, 132.5, False),
])
def test_heights_at_and_just_past_what_the_elevator_reaches(n, height, ok):
    p = speakers.plan(n, height, CFG, LIFT)
    assert (p['problem'] is None) == ok
    if not ok:
        assert p['problem'] == f'Speaker {n} reaches {p["reach_cm"][0]} … {p["reach_cm"][1]} cm, not {height} cm'


def test_heights_all_eight_reach():
    plans, common = speakers.plans(130, CFG, LIFT)
    assert len(plans) == 8 and common == [104.5, 131.5]
    far_apart = speakers.Lift(esp=(82, 182), slope=0.99, offset=-55.18, rows_above=(200, 0, 0, 0), estimated=False)
    assert speakers.plans(130, CFG, far_apart)[1] is None


def test_columns_can_be_swapped_or_left_alone():
    cfg = speakers.settings({'column_commands': ['SXMR', '']})
    assert speakers.plan(1, 140, cfg, LIFT)['commands'] == ['SXMR', 'ESP,118']    # columns swapped
    assert speakers.plan(8, 120, cfg, LIFT)['commands'] == ['ESP,170']            # "" = no sideways move


def test_no_measured_elevator_no_plans():
    with pytest.raises(SpeakerError, match='could not be read'):
        speakers.lift_of(None)


# ════════════════════════════════════════════════════════════════════════════
#  Settings
# ════════════════════════════════════════════════════════════════════════════

def test_validate_keeps_only_what_was_sent():
    assert speakers.validate({}) == {}
    assert speakers.validate({'target_cm': '135.5'}) == {'target_cm': 135.5}
    assert speakers.validate({'column_commands': ['SXMR', 'SXML']}) == {'column_commands': ['SXMR', 'SXML']}


@pytest.mark.parametrize('data, message', [
    ([], 'must be an object'),
    ({'height': 1}, 'Unknown speaker setting: height'),
    ({'target_cm': 'abc'}, 'target_cm must be a number'),
    ({'target_cm': True}, 'target_cm must be a number'),
    ({'target_cm': 401}, 'between 0 and 400'),
    ({'target_cm': float('nan')}, 'between 0 and 400'),
    ({'row_offsets_cm': [36, 12, -12, -36]}, 'Unknown speaker setting: row_offsets_cm'),   # in rig_survey.json now
    ({'column_commands': ['SXML']}, 'needs 2 entries'),
    ({'column_commands': ['SXML', 'SXMA']}, 'needs 2 entries'),
])
def test_validate_rejects(data, message):
    with pytest.raises(SpeakerError, match=message):
        speakers.validate(data)


def test_hand_edited_file_falls_back_to_defaults():
    assert speakers.clean({'target_cm': 'x', 'row_offsets_cm': [1, 2, 3, 4], 'column_commands': ['SXMR', 'SXML'],
                           'junk': 1}) == {'column_commands': ['SXMR', 'SXML']}       # an old saved row_offsets_cm is dropped
    assert speakers.clean(None) == {} and speakers.settings('bad') == CFG


# ════════════════════════════════════════════════════════════════════════════
#  API
# ════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def lift(rig, monkeypatch):
    monkeypatch.setattr(services.room, 'config', RoomConfig(SAMPLE_SURVEY))     # the sample rig, not the small fixture
    services.store.inventory.set('pi-01', host='pi-01.test', cart='camera-lift')
    services.store.inventory.set('pi-02', host='pi-02.test', cart='ceiling')
    return rig


def test_plans_for_the_saved_target(lift):
    body = lift.client.get('/api/pi/pi-01/speakers').get_json()
    assert body['height_cm'] == 130 and body['common_reach_cm'] == [104.5, 131.5]
    assert body['layout'] == [[1, 2], [3, 4], [5, 6], [7, 8]]
    assert body['lift']['esp'] == [82, 182] and body['lift']['reference_cm'] == [26, 125]
    assert body['lift']['rows_above_cm'] == [78.5, 54.5, 30.5, 6.5] and body['lift']['estimated']
    assert [p['commands'] for p in body['plans']][:2] == [['SXML', 'ESP,108'], ['SXMR', 'ESP,108']]
    assert body['saved'] == {}


def test_plans_for_another_height(lift):
    body = lift.client.get('/api/pi/pi-01/speakers?height_cm=100').get_json()
    assert body['height_cm'] == 100
    assert body['plans'][0]['problem'] and body['plans'][7]['commands'] == ['SXMR', 'ESP,150']


def test_bad_height_is_refused(lift):
    resp = lift.client.get('/api/pi/pi-01/speakers?height_cm=abc')
    assert resp.status_code == 400 and 'height_cm' in resp.get_json()['error']


def test_saved_settings_change_the_plans(lift):
    resp = lift.client.patch('/api/pi/pi-01', json={'speakers': {'target_cm': 120, 'column_commands': ['SXMR', 'SXML']}})
    assert resp.status_code == 200
    assert resp.get_json()['pi']['speakers'] == {'target_cm': 120, 'column_commands': ['SXMR', 'SXML']}
    body = lift.client.get('/api/pi/pi-01/speakers').get_json()
    assert body['height_cm'] == 120 and body['plans'][0]['commands'] == ['SXMR', 'ESP,98']
    lift.client.patch('/api/pi/pi-01', json={'speakers': {}})
    assert lift.client.get('/api/pi/pi-01/speakers').get_json()['height_cm'] == 130


def test_invalid_settings_are_not_saved(lift):
    resp = lift.client.patch('/api/pi/pi-01', json={'speakers': {'column_commands': ['SXML']}})
    assert resp.status_code == 400 and 'needs 2 entries' in resp.get_json()['error']
    assert services.store.get('pi-01')['speakers'] == {}


def test_other_carts_have_no_speaker_buttons(lift):
    resp = lift.client.get('/api/pi/pi-02/speakers')
    assert resp.status_code == 400 and 'camera lift cart' in resp.get_json()['error']
    assert lift.client.get('/api/pi/nope/speakers').status_code == 404
