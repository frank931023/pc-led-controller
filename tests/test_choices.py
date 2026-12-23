"""
Choices (mechanisms with two positions and nothing in between) and the Home end, through the API:
a table folds with TF and opens by setting its height (TO), the simulation behaves the same, and
Home leaves a rail at the end the survey says. Plus converting setups from the old 3D scene.
"""
import json

import pytest

from helpers import SAMPLE_SURVEY, apply, finished, simulate
from mcc import services
from mcc.room import Room, RoomConfig, RoomState, Simulation, load_survey
from mcc.setups import SetupStore, is_old, migrate
from mcc.speakers import stack_of

from conftest import SURVEY, short_sleep

TABLE = {**SURVEY, 'carts': {**SURVEY['carts'], 'b': {'device': 'pi-02', 'label': 'Table cart', 'axes': {
    'y': {'ch': 'SY', 'home': 'max', 'points': [{'fw': 0, 'from': 'dixie', 'cm': 1.0}, {'fw': 1000, 'from': 'dixie', 'cm': 2.0}]},
    'top': {'ch': 'T', 'points': [{'fw': 725, 'from': 'floor', 'cm': 72}, {'fw': 775, 'from': 'floor', 'cm': 77}]},
}, 'choices': {'table': {'options': {'folded': {'command': 'TF'}, 'open': {'by': 'top'}}}}}}}


@pytest.fixture
def table(rig, monkeypatch):
    path = rig.tmp / 'table_survey.json'
    path.write_text(json.dumps(TABLE), encoding='utf-8')
    monkeypatch.setattr(services, 'room', Room(RoomConfig(str(path)), RoomState(str(rig.tmp / 'table_state.json')),
                                               Simulation(str(rig.tmp / 'table_sim.json')), sleep=short_sleep))
    return rig


def live(rig):
    return rig.client.get('/api/room/live').get_json()['axes']


def ready_open(rig):
    """Homed and known, the table open at 75 cm (TO,755 sent from the Devices page)."""
    rig.ready()
    rig.home('pi-02', 'TO,755')


def test_folding_sends_its_own_command_and_needs_no_home(table):
    ready_open(table)
    job = finished(table, apply(table, {'b.table': 'folded'}).get_json()['job']['id'])
    assert job['state'] == 'done' and table.commands() == ['TF']
    assert live(table)['b.table'] == {'value': 'folded', 'estimated': False, 'known': True, 'homed': True,
                                      'ready': True}
    assert live(table)['b.top']['known'] is False                     # folded: no height


def test_opening_needs_the_height_it_opens_to(table):
    resp = apply(table, {'b.table': 'open'})
    assert resp.status_code == 400
    assert resp.get_json()['problems'] == ['b.table (Table cart — Table) open: needs a target for b.top as well']


def test_opening_is_setting_the_height(table):
    table.ready()                                                     # folded after TH
    job = finished(table, apply(table, {'b.table': 'open', 'b.top': 75}).get_json()['job']['id'])
    assert job['state'] == 'done' and table.commands() == ['TO,755']      # 72 cm at 725
    assert [s['axis'] for s in job['steps']] == ['b.top']             # "open" itself sends nothing
    assert live(table)['b.table']['value'] == 'open' and live(table)['b.top']['value'] == 75


def test_a_folded_setup_drops_the_height(table):
    ready_open(table)
    job = finished(table, apply(table, {'b.table': 'folded', 'b.top': 75}).get_json()['job']['id'])
    assert table.commands() == ['TF'] and [s['axis'] for s in job['steps']] == ['b.table']


def test_the_simulation_opens_the_table_with_its_height(table):
    simulate(table, mode='auto', speed=100)
    finished(table, apply(table, {'b.table': 'folded'}).get_json()['job']['id'])
    finished(table, apply(table, {'b.top': 74}).get_json()['job']['id'])
    assert live(table)['b.table']['value'] == 'open'                  # as TO does on the rig
    assert table.sent == []


def test_opening_at_the_height_it_already_has_still_moves(table):
    """Folded, with the height still known (the simulation keeps it): "open" at that same height
    must send TO anyway, or the table would stay folded."""
    simulate(table, mode='auto', speed=100)
    finished(table, apply(table, {'b.table': 'open', 'b.top': 74}).get_json()['job']['id'])
    finished(table, apply(table, {'b.table': 'folded'}).get_json()['job']['id'])
    job = finished(table, apply(table, {'b.table': 'open', 'b.top': 74}).get_json()['job']['id'])
    assert [s['axis'] for s in job['steps']] == ['b.top'] and live(table)['b.table']['value'] == 'open'
    again = apply(table, {'b.table': 'open', 'b.top': 74}).get_json()['job']
    assert again['steps'] == []                                       # open and there: nothing to do


def test_home_leaves_the_rail_at_the_end_the_survey_says(table):
    table.ready()
    table.home('pi-02', 'SYH')                                        # b.y homes at its maximum
    assert live(table)['b.y'] == {'value': 2.0, 'estimated': False, 'known': True, 'homed': True, 'ready': True}
    job = finished(table, apply(table, {'b.y': 1.5}).get_json()['job']['id'])
    assert table.commands() == ['SYMA,500'] and job['state'] == 'done'


# ── setups from the old 3D scene ─────────

OLD = {'id': 'old-1', 'name': 'Old near field', 'description': 'From the old room',
       'axes': {'speakers.lift': 1.3, 'speakers.x': 0.2, 'screen.lift': 1.2, 'screen.z': 2.15,
                'hats.x': 0.0, 'hats.z': -0.3, 'hats.mrp': 1.2, 'hats.rot': 90, 'hats.head': 17,
                'tableFront.z': 1.35, 'tableFront.lift': 0.9,
                'micRig1.x': -0.35, 'micRig1.z': 0.55, 'micRig1.h': 0.95, 'micRig2.h': 2.0},
       'overlays': {'points': [{'id': 'dut', 'on': 'tableFront', 'offset': [0.1, 0.2, -0.3], 'style': 'dut'}],
                    'circles': [{'id': 'c', 'at': 'hats', 'radii': [1, 1.5]}],
                    'distances': [{'from': 'hats', 'to': 'dut'}]}}


@pytest.fixture(scope='module')
def real():
    survey = load_survey(SAMPLE_SURVEY)
    return survey, survey.axes()


def test_an_old_setup_lands_in_room_coordinates(real):
    survey, axes = real
    assert is_old(OLD)
    new = migrate(OLD, *real)
    a = new['axes']
    centre = stack_of(survey.carts['cameraLift']).top / 2
    mouth = survey.carts['hat'].tracked_point.above[0]
    assert a['cameraLift.z'] == pytest.approx(130 - centre)          # same array centre height
    assert a['hat.x'] == pytest.approx(341 / 2) and a['hat.y'] == pytest.approx(260 + 30)
    assert a['hat.z'] == pytest.approx(120 - mouth) and a['hat.rot'] == 90
    assert a['rearTable.y'] == pytest.approx(260 - 135) and a['rearTable.table'] == 'open'   # the old front table
    assert a['rearCeiling.x'] == pytest.approx(341 / 2 - 35) and a['rearCeiling.y'] == pytest.approx(205)
    assert not any(k.startswith(('speakers.', 'screen.', 'dixie.', 'hats.head')) for k in a)   # nothing moves them
    assert 'HATS head tilt 17°' in new['description']                # set by hand: kept as a note
    assert not is_old(new)


def test_unreachable_values_are_clamped_and_say_so(real):
    new = migrate(OLD, *real)
    by_id = {a.id: a for a in real[1]}
    assert new['axes']['rearTable.top'] == by_id['rearTable.top'].max           # 95 cm asked, 72 … 77 cm
    assert new['axes']['frontCeiling.z'] == by_id['frontCeiling.z'].max         # 200 cm asked, 153 at most
    warned = '\n'.join(new['warnings'])
    assert 'Rear table cart — Table height: out of reach' in warned and 'Front ceiling cart — Z' in warned


def test_old_overlays_follow_the_carts_in_cm(real):
    o = migrate(OLD, *real)['overlays']
    assert o['points'][0]['on'] == 'rearTable' and o['points'][0]['offset'] == [10, 30, 20]
    assert o['circles'][0]['at'] == 'hat' and o['circles'][0]['radii'] == [100, 150]
    assert o['distances'] == [{'from': 'hat', 'to': 'dut'}]


def test_saved_old_setups_are_converted_once_with_a_backup(tmp_path, real):
    store = SetupStore(str(tmp_path))
    (tmp_path / 'old-1.json').write_text(json.dumps(OLD), encoding='utf-8')
    assert store.migrate_saved(*real) == ['old-1']
    assert json.loads((tmp_path / '_old' / 'old-1.json').read_text(encoding='utf-8')) == OLD
    assert 'hat.z' in store.get('old-1')['axes']
    assert store.migrate_saved(*real) == []                           # already converted
