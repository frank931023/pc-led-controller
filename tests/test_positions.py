"""
"Check all positions" (mcc/positions.py, POST /api/pi/<id>/positions, static/positions.js on the
Devices page and in the 3D room): every axis is asked where it is, a position means homed and is
recorded as the control center's own, and nothing moves.
"""
import json
import os
import shutil
import subprocess

import pytest

from helpers import SAMPLE_SURVEY
from mcc import pi_client, services
from mcc.positions import queries, read_answer
from mcc.room import Room, RoomConfig, RoomState, Simulation
from mcc.room.axes import CHANNELS, QUERY_KEYS, home_needed, parse_command

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOGS_FILE = os.path.join(ROOT, 'static', 'catalogs.json')
with open(CATALOGS_FILE, encoding='utf-8') as f:
    CATALOGS = json.load(f)


def answer(*lines, result='OK'):
    return {'arduino_result': result, 'arduino_response': [*lines, result], 'arduino_session': 's1'}


# ═════════════════════════ reading one answer ═════════════════════════

@pytest.mark.parametrize('body, expected', [
    (answer('1234'), ('known', '1234', 1234.0)),
    (answer('-90'), ('known', '-90', -90.0)),
    (answer('120'), ('known', '120', 120.0)),                        # the elevator (EGP)
    (answer('0'), ('known', '0', 0.0)),                              # the camera slider: 0 or its far end
    (answer('Slider_X needs homing'), ('needs_home', 'Slider_X needs homing', None)),
    (answer('Table needs homing'), ('needs_home', 'Table needs homing', None)),
    (answer('Rotation: T'), ('known', 'Rotation: T', 'RT')),         # Dixie on its top switch: where RT goes
    (answer('Rotation: B'), ('known', 'Rotation: B', 'RB')),
    (answer('Rotation: U'), ('needs_home', 'Rotation: U', None)),    # on neither switch
    (answer(), ('needs_home', '', None)),
    (answer('Unknown command', result='ERROR'), ('no_answer', 'Unknown command', None)),
])
def test_a_position_means_homed_anything_else_needs_a_home(body, expected):
    assert read_answer(body) == expected


# ═════════════════════════ which queries ═════════════════════════

def test_every_channel_has_a_position_query_and_none_of_them_moves():
    assert QUERY_KEYS == {'SXP': 'SX', 'SYP': 'SY', 'SZP': 'SZ', 'RP': 'R', 'EGP': 'E', 'TP': 'T'}
    assert all(parse_command(q) is None and home_needed(q) is None for q in QUERY_KEYS)


@pytest.mark.parametrize('cart, expected', [
    ('camera-lift', [('Elevator', 'EGP'), ('Camera Slider', 'SXP')]),
    ('ceiling', [('X Axis', 'SXP'), ('Y Axis', 'SYP'), ('Z Axis', 'SZP'), ('Rotation', 'RP')]),
    ('dixie', [('Rotation', 'RP'), ('Y Axis', 'SYP')]),
    ('hat', [('X Axis', 'SXP'), ('Y Axis', 'SYP'), ('Z Axis', 'SZP'), ('Rotation', 'RP')]),
    ('table', [('Table', 'TP'), ('Y Axis', 'SYP')]),
])
def test_each_cart_is_asked_every_axis_from_its_catalog(cart, expected):
    assert [(title, cmd) for title, cmd, _ in queries(CATALOGS[cart])] == expected


def test_other_queries_are_left_out():
    """ERC (front or rear cart?) says nothing about homing."""
    asked = {a['cmd'] for c in CATALOGS.values() for g in c['groups'] for a in g['actions'] if a.get('query')}
    assert asked - set(QUERY_KEYS) == {'ERC'}


# ═════════════════════════ POST /api/pi/<id>/positions ═════════════════════════

@pytest.fixture
def ceiling(rig, monkeypatch):
    """pi-01 is a ceiling cart whose X and Z are homed; answers come from rig.answers."""
    services.store.inventory.set('pi-01', host='pi-01.test', cart='ceiling')
    monkeypatch.setattr(pi_client, 'commands', lambda device: CATALOGS['ceiling'])
    rig.answers = {'SXP': answer('500'), 'SYP': answer('Slider_Y needs homing'), 'SZP': answer('1500'),
                   'RP': answer('Rotation needs homing')}

    def send(device, command, timeout):
        rig.sent.append((device['name'], command))
        return rig.answers[command]
    monkeypatch.setattr(pi_client, 'send_command', send)
    return rig


def positions(rig, device='pi-01'):
    resp = rig.client.post(f'/api/pi/{device}/positions')
    return resp.status_code, resp.get_json()


def test_every_axis_is_asked_and_nothing_else_is_sent(ceiling):
    status, body = positions(ceiling)
    assert status == 200 and body['cart'] == 'ceiling'
    assert [(a['axis'], a['command'], a['state'], a['answer']) for a in body['axes']] == [
        ('X Axis', 'SXP', 'known', '500'),
        ('Y Axis', 'SYP', 'needs_home', 'Slider_Y needs homing'),
        ('Z Axis', 'SZP', 'known', '1500'),
        ('Rotation', 'RP', 'needs_home', 'Rotation needs homing'),
    ]
    assert [a['unit'] for a in body['axes']] == ['mm', 'mm', 'mm', '°']
    assert ceiling.commands() == ['SXP', 'SYP', 'SZP', 'RP']


def test_what_answers_a_position_counts_as_homed_there(ceiling):
    """A Home pressed on the Pi's own page counts once checked: Live, ACQUA and the Devices page's
    warning all go by the control center's record."""
    assert ceiling.client.get('/api/pi/pi-01/home-check?command=SXMA,500').get_json()['unhomed']
    positions(ceiling)
    state = services.room.state
    assert state.homed('pi-01', 'SX') and state.position('pi-01', 'SX') == 500
    assert state.homed('pi-01', 'SZ') and state.position('pi-01', 'SZ') == 1500
    assert not state.homed('pi-01', 'SY') and not state.homed('pi-01', 'R')
    assert ceiling.client.get('/api/pi/pi-01/home-check?command=SXMA,500').get_json()['unhomed'] == []
    x = next(a for a in services.room.axes() if a.id == 'a.x')
    assert services.room.room_value(x, services.room.position(x)) == pytest.approx(-0.5)   # fw 500 in the room


def test_after_the_first_failure_the_rest_is_not_asked(ceiling, monkeypatch):
    def unreachable(device, command, timeout):
        ceiling.sent.append((device['name'], command))
        raise pi_client.PiError('Cannot reach the Pi', pi_client.OFFLINE)
    monkeypatch.setattr(pi_client, 'send_command', unreachable)
    status, body = positions(ceiling)
    assert status == 200 and ceiling.commands() == ['SXP']
    assert {(a['state'], a['answer']) for a in body['axes']} == {('no_answer', 'Cannot reach the Pi')}


def test_a_pi_that_cannot_be_reached_lists_its_cart_axes_without_asking(ceiling, monkeypatch):
    def down(device):
        raise pi_client.PiError('Cannot reach the Pi', pi_client.OFFLINE)
    monkeypatch.setattr(pi_client, 'commands', down)
    status, body = positions(ceiling)
    assert status == 200 and ceiling.commands() == []
    assert [a['command'] for a in body['axes']] == ['SXP', 'SYP', 'SZP', 'RP']
    assert all(a['state'] == 'no_answer' and 'Cannot reach the Pi' in a['answer'] for a in body['axes'])


def test_the_elevator_is_absolute_and_the_camera_slider_is_at_an_end(rig, monkeypatch):
    services.store.inventory.set('pi-02', host='pi-02.test', cart='camera-lift')
    monkeypatch.setattr(pi_client, 'commands', lambda device: CATALOGS['camera-lift'])
    monkeypatch.setattr(pi_client, 'send_command', lambda device, command, timeout: answer('0' if command == 'SXP' else '120'))
    _, body = positions(rig, 'pi-02')
    assert [(a['command'], a['state'], a['absolute']) for a in body['axes']] == [
        ('EGP', 'known', True), ('SXP', 'known', False)]


def test_the_table_height_query_only_says_homed(rig, monkeypatch):
    """TP prints the height divided by the steps per mm (0 or 1): the panel shows it is not a height."""
    services.store.inventory.set('pi-02', host='pi-02.test', cart='table')
    monkeypatch.setattr(pi_client, 'commands', lambda device: CATALOGS['table'])
    monkeypatch.setattr(pi_client, 'send_command', lambda device, command, timeout: answer('1'))
    _, body = positions(rig, 'pi-02')
    assert [(a['command'], a['state'], a['reads']) for a in body['axes']] == [('TP', 'known', False), ('SYP', 'known', True)]


# ═════════════════════════ what is recorded, on the sample rig ═════════════════════════

@pytest.fixture
def real(tmp_path):
    """The room of the sample rig survey; every Pi has reported its Arduino session."""
    path = tmp_path / 'survey.json'
    path.write_text(open(SAMPLE_SURVEY, encoding='utf-8').read(), encoding='utf-8')
    room = Room(RoomConfig([str(path)]), RoomState(str(tmp_path / 'state.json')), Simulation(str(tmp_path / 'sim.json')))
    for device in {a.device for a in room.config.axes()}:
        room.state.note_session(device, 's1')
    return room


def where(room, axis_id):
    """Where the control center has the axis now (room units, a choice's option), None: not known."""
    ax = next(a for a in room.config.axes() if a.id == axis_id)
    return room.room_value(ax, room.position(ax))


def test_the_camera_slider_is_right_at_0_and_left_at_its_far_end(real):
    """SXMR and Home take it to 0, SXML to its far end; the slider stops nowhere in between."""
    assert where(real, 'cameraLift.cameras') is None
    real.read_position('pi-01', 'SX', 0.0)
    assert where(real, 'cameraLift.cameras') == 'right'
    real.read_position('pi-01', 'SX', 2150.0)
    assert where(real, 'cameraLift.cameras') == 'left'


def test_the_dixie_camera_is_where_its_switch_says(real):
    real.read_position('pi-04', 'R', 'RT')
    assert where(real, 'dixie.camera') == 'top'
    real.read_position('pi-04', 'R', 'RB')
    assert where(real, 'dixie.camera') == 'bottom'


def test_a_rail_rotation_and_the_elevator_are_where_they_answer(real):
    ax = {a.id: a for a in real.config.axes()}
    real.read_position('pi-05', 'R', 90.0)
    real.read_position('pi-02', 'SX', 1000.0)
    real.read_position('pi-01', 'E', 120.0)
    assert where(real, 'hat.rot') == pytest.approx(ax['hat.rot'].to_room(90))
    assert where(real, 'frontCeiling.x') == pytest.approx(ax['frontCeiling.x'].to_room(1000))
    assert where(real, 'cameraLift.z') == pytest.approx(ax['cameraLift.z'].to_room(120))
    assert real.homed(ax['hat.rot']) and real.homed(ax['frontCeiling.x'])


def test_the_table_is_homed_but_its_height_and_fold_stay_unknown(real):
    real.read_position('pi-06', 'T', 1.0)
    ax = {a.id: a for a in real.config.axes()}
    assert real.homed(ax['frontTable.top'])
    assert where(real, 'frontTable.top') is None and where(real, 'frontTable.table') is None


def test_unknown_device(rig):
    assert positions(rig, 'nope')[0] == 404


# ═════════════════════════ the panel (the real front end in node) ═════════════════════════

NODE_PANEL = r'''
const fs = require('fs');
const vm = require('vm');
const el = (extra = {}) => ({ hidden: false, innerHTML: '', textContent: '', disabled: false, dataset: {}, style: {},
  listeners: {}, addEventListener(t, f) { (this.listeners[t] ||= []).push(f); }, appendChild() {}, ...extra });
const button = el({ textContent: 'Check all positions' });
const made = [], docListeners = {}, calls = [], seen = [];
const document = {
  currentScript: { dataset: { theme: 'light' } },
  createElement: () => { const e = el(); made.push(e); return e; },
  body: el(), head: el(),
  querySelectorAll: (s) => (s === '[data-check-positions]' ? [button] : []),
  addEventListener: (t, f) => { (docListeners[t] ||= []).push(f); },
};
const panel = () => made.find((e) => e.id === 'pos-panel');
const ax = (axis, command, state, answer) => ({ axis, command, state, answer, unit: 'mm', absolute: false, reads: true,
                                                 value: state === 'known' ? Number(answer) : null });
const ANSWERS = {
  a: { ok: true, data: { axes: [ax('X Axis', 'SXP', 'known', '500'), ax('Y Axis', 'SYP', 'needs_home', 'Slider_Y needs homing')] } },
  b: { ok: true, data: { axes: [ax('Table', 'TP', 'known', '1'), ax('Y Axis', 'SYP', 'known', '20')] } },
  c: { ok: false, error: 'c is not in inventory.yml' },
};
ANSWERS.b.data.axes[0].reads = false;
const PIS = { a: { host: '10.0.0.1', name: 'Cart a' }, b: { host: '10.0.0.2', name: 'Cart b', alternative_name: 'Front table' },
              c: { host: '10.0.0.3', name: 'Cart c' }, n: { host: '', name: 'Not deployed' } };
const ctx = { console, setTimeout, clearTimeout, encodeURIComponent, document };
ctx.window = ctx;
ctx.api = async (method, url) => {
  calls.push(method + ' ' + url);
  seen.push(panel().innerHTML);
  return url === '/api/pis' ? { ok: true, data: { pis: PIS } } : ANSWERS[url.split('/')[3]];
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
(async () => {
  const before = panel().hidden;
  docListeners.click[0]({ target: { closest: (s) => (s === '[data-check-positions]' ? button : null) } });
  const during = button.textContent;
  await new Promise((r) => setTimeout(r, 50));
  const out = { calls: [...calls], before, during, first: seen[1], panel: panel().innerHTML, hidden: panel().hidden, button: button.textContent };
  // Check again with every axis answering a position
  ANSWERS.a.data.axes[1] = ax('Y Axis', 'SYP', 'known', '40');
  ANSWERS.c = { ok: true, data: { axes: [ax('Z Axis', 'SZP', 'known', '7')] } };
  panel().listeners.click[0]({ target: { closest: () => ({ dataset: { pos: 'again' } }) } });
  await new Promise((r) => setTimeout(r, 50));
  out.allKnown = panel().innerHTML;
  panel().listeners.click[0]({ target: { closest: () => ({ dataset: { pos: 'close' } }) } });
  out.closed = panel().hidden;
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
'''


@pytest.fixture(scope='module')
def panel():
    if shutil.which('node') is None:
        pytest.skip('node not installed')
    out = subprocess.run(['node', '-e', NODE_PANEL, os.path.join(ROOT, 'static', 'positions.js')],
                         capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_panel_asks_every_deployed_device_and_nothing_moves(panel):
    assert panel['calls'][0] == 'GET /api/pis'
    assert sorted(panel['calls'][1:]) == ['POST /api/pi/a/positions', 'POST /api/pi/b/positions', 'POST /api/pi/c/positions']


def test_the_panel_opens_at_once_and_fills_in(panel):
    assert panel['before'] and panel['during'] == 'Checking…'
    assert 'Asking 3 of 3 devices' in panel['first']
    assert not panel['hidden'] and panel['closed']
    assert panel['button'] == 'Check all positions'


def test_the_panel_says_only_how_much_is_not_done(panel):
    """One line to take in at a glance; what each axis answered is in its device's list."""
    html = panel['panel']
    assert '<div class="p-sum">25% not done</div>' in html
    for gone in ('know their position</div>', 'needs a Home', 'not checked', 'Nothing moves here'):
        assert gone not in html
    assert 'Slider_Y needs homing' in html and '500 mm' in html and 'c is not in inventory.yml' in html
    assert '1 <small>homed (TP does not say where)</small>' in html              # not "1 mm"
    assert 'href="#device=a"' in html and 'Front table' in html


def test_with_every_axis_known_it_is_0_percent_in_green(panel):
    assert '<div class="p-sum ok">0% not done</div>' in panel['allKnown']


@pytest.mark.parametrize('page', ['/', '/room', '/preview'])
def test_every_page_with_the_button_has_the_panel(rig, page):
    html = rig.client.get(page).get_data(as_text=True)
    assert 'static/positions.js' in html


def test_both_buttons_start_the_same_check():
    index = open(os.path.join(ROOT, 'templates', 'index.html'), encoding='utf-8').read()
    room = open(os.path.join(ROOT, 'static', 'room', 'main.js'), encoding='utf-8').read()
    assert 'data-check-positions' in index and 'data-check-positions' in room
