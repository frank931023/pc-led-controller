"""
The camera lift cart's 8 speaker buttons (mcc/speakers.py, GET /api/pi/<id>/speakers):
which column command and which ESP height bring each speaker to the chosen height.
"""
import pytest

from mcc import services, speakers
from mcc.speakers import SpeakerError

CFG = speakers.settings({})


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
    (1, ['SXML', 'ESP,94']),        # top row sits 36 cm above the ESP height
    (2, ['SXMR', 'ESP,94']),
    (3, ['SXML', 'ESP,118']),
    (4, ['SXMR', 'ESP,118']),
    (5, ['SXML', 'ESP,142']),
    (6, ['SXMR', 'ESP,142']),
    (7, ['SXML', 'ESP,166']),       # bottom row 36 cm below: the elevator goes up
    (8, ['SXMR', 'ESP,166']),
])
def test_each_speaker_to_130_cm(n, commands):
    p = speakers.plan(n, 130, CFG)
    assert p['commands'] == commands and p['problem'] is None
    assert p['column'] == ('left' if n % 2 else 'right') and p['row'] == (n + 1) // 2


def test_esp_is_rounded_to_whole_centimetres():
    assert speakers.plan(3, 130.4, CFG)['commands'][-1] == 'ESP,118'
    assert speakers.plan(3, 130.6, CFG)['commands'][-1] == 'ESP,119'


@pytest.mark.parametrize('n, height, ok', [
    (1, 118, True), (1, 117, False),        # top row: ESP 82 … 182 → 118 … 218 cm
    (1, 218, True), (1, 219, False),
    (8, 46, True), (8, 45, False),          # bottom row: 46 … 146 cm
    (8, 146, True), (8, 147, False),
])
def test_heights_at_and_just_past_what_the_elevator_reaches(n, height, ok):
    p = speakers.plan(n, height, CFG)
    assert (p['problem'] is None) == ok
    if not ok:
        assert p['problem'] == f'Speaker {n} reaches {p["reach_cm"][0]} … {p["reach_cm"][1]} cm, not {height} cm'


def test_heights_all_eight_reach():
    plans, common = speakers.plans(130, CFG)
    assert len(plans) == 8 and common == [118, 146]
    assert speakers.plans(130, {**CFG, 'row_offsets_cm': [120, 0, 0, -120]})[1] is None


def test_measured_offsets_and_columns_are_used():
    cfg = speakers.settings({'row_offsets_cm': [40, 15, -10, -35], 'column_commands': ['SXMR', '']})
    assert speakers.plan(1, 140, cfg)['commands'] == ['SXMR', 'ESP,100']   # columns swapped
    assert speakers.plan(8, 140, cfg)['commands'] == ['ESP,175']           # "" = no sideways move


# ════════════════════════════════════════════════════════════════════════════
#  Settings
# ════════════════════════════════════════════════════════════════════════════

def test_validate_keeps_only_what_was_sent():
    assert speakers.validate({}) == {}
    assert speakers.validate({'target_cm': '135.5'}) == {'target_cm': 135.5}
    assert speakers.validate({'row_offsets_cm': [36.0, 12, -12, -36]}) == {'row_offsets_cm': [36, 12, -12, -36]}


@pytest.mark.parametrize('data, message', [
    ([], 'must be an object'),
    ({'height': 1}, 'Unknown speaker setting: height'),
    ({'target_cm': 'abc'}, 'target_cm must be a number'),
    ({'target_cm': True}, 'target_cm must be a number'),
    ({'target_cm': 401}, 'between 0 and 400'),
    ({'target_cm': float('nan')}, 'between 0 and 400'),
    ({'row_offsets_cm': [1, 2, 3]}, 'needs 4 numbers'),
    ({'row_offsets_cm': [1, 2, 3, 'x']}, 'row 4 offset must be a number'),
    ({'row_offsets_cm': [1, 2, 3, 201]}, 'between -200 and 200'),
    ({'column_commands': ['SXML']}, 'needs 2 entries'),
    ({'column_commands': ['SXML', 'SXMA']}, 'needs 2 entries'),
])
def test_validate_rejects(data, message):
    with pytest.raises(SpeakerError, match=message):
        speakers.validate(data)


def test_hand_edited_file_falls_back_to_defaults():
    assert speakers.clean({'target_cm': 'x', 'row_offsets_cm': [1, 2, 3, 4], 'junk': 1}) == \
        {'row_offsets_cm': [1, 2, 3, 4]}
    assert speakers.clean(None) == {} and speakers.settings('bad') == CFG


# ════════════════════════════════════════════════════════════════════════════
#  API
# ════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def lift(rig):
    services.store.inventory.set('pi-01', host='pi-01.test', cart='camera-lift')
    services.store.inventory.set('pi-02', host='pi-02.test', cart='ceiling')
    return rig


def test_plans_for_the_saved_target(lift):
    body = lift.client.get('/api/pi/pi-01/speakers').get_json()
    assert body['height_cm'] == 130 and body['common_reach_cm'] == [118, 146]
    assert body['layout'] == [[1, 2], [3, 4], [5, 6], [7, 8]] and body['esp_limits'] == [82, 182]
    assert [p['commands'] for p in body['plans']][:2] == [['SXML', 'ESP,94'], ['SXMR', 'ESP,94']]
    assert body['saved'] == {}


def test_plans_for_another_height(lift):
    body = lift.client.get('/api/pi/pi-01/speakers?height_cm=100').get_json()
    assert body['height_cm'] == 100
    assert body['plans'][0]['problem'] and body['plans'][7]['commands'] == ['SXMR', 'ESP,136']


def test_bad_height_is_refused(lift):
    resp = lift.client.get('/api/pi/pi-01/speakers?height_cm=abc')
    assert resp.status_code == 400 and 'height_cm' in resp.get_json()['error']


def test_saved_settings_change_the_plans(lift):
    resp = lift.client.patch('/api/pi/pi-01', json={'speakers': {'target_cm': 140, 'row_offsets_cm': [40, 15, -10, -35]}})
    assert resp.status_code == 200
    assert resp.get_json()['pi']['speakers'] == {'target_cm': 140, 'row_offsets_cm': [40, 15, -10, -35]}
    body = lift.client.get('/api/pi/pi-01/speakers').get_json()
    assert body['height_cm'] == 140 and body['plans'][0]['commands'] == ['SXML', 'ESP,100']
    lift.client.patch('/api/pi/pi-01', json={'speakers': {}})
    assert lift.client.get('/api/pi/pi-01/speakers').get_json()['height_cm'] == 130


def test_invalid_settings_are_not_saved(lift):
    resp = lift.client.patch('/api/pi/pi-01', json={'speakers': {'row_offsets_cm': [1, 2]}})
    assert resp.status_code == 400 and 'needs 4 numbers' in resp.get_json()['error']
    assert services.store.get('pi-01')['speakers'] == {}


def test_other_carts_have_no_speaker_buttons(lift):
    resp = lift.client.get('/api/pi/pi-02/speakers')
    assert resp.status_code == 400 and 'camera lift cart' in resp.get_json()['error']
    assert lift.client.get('/api/pi/nope/speakers').status_code == 404
