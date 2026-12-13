"""
Nothing homes by itself: which commands need a homed axis, the Devices page's home check, and the
/preview page (pretend devices whose buttons send nothing).

Live / ACQUA refusing an axis that is not homed: test_room.py, test_live.py, test_motion_api.py.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from mcc import speakers
from mcc.room import load_survey
from mcc.room.axes import home_needed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PI_PROJECT = os.path.join(os.path.dirname(ROOT), 'pi-arduino-connection-test-0717')
CATALOGS = os.path.join(ROOT, 'static', 'catalogs.json')
NEEDS = [
    ('SXMA,500', 'SX'), ('SYMA,0', 'SY'), ('SZMA,1500', 'SZ'), ('RM,-90', 'R'), ('TO,750', 'T'),
    ('SXML', 'SX'), ('SXMR', 'SX'), ('RT', 'R'), ('RB', 'R'),            # fixed positions
]
FREE = ['SXMR,-20', 'SYMR,5', 'SXH', 'RH', 'SXC', 'ESP,120', 'EGP', 'SXP', 'TF', 'ERC', '?', 'SXMA', 'nonsense', '']


# ═════════════════════════ which commands need a home ═════════════════════════

@pytest.mark.parametrize('command, channel', NEEDS)
def test_absolute_moves_and_fixed_positions_need_a_home(command, channel):
    assert home_needed(command) == channel


@pytest.mark.parametrize('command', FREE)
def test_relative_moves_home_queries_and_the_elevator_need_nothing(command):
    assert home_needed(command) is None


# ═════════════════════════ GET /api/pi/<id>/home-check ═════════════════════════

def check(rig, device, *commands):
    query = '&'.join(f'command={c}' for c in commands)
    resp = rig.client.get(f'/api/pi/{device}/home-check?{query}')
    assert resp.status_code == 200
    return resp.get_json()['unhomed']


def test_home_check_lists_what_is_not_homed_and_sends_nothing(rig):
    unhomed = check(rig, 'pi-01', 'SXMA,500', 'SXMR,-20', 'ESP,120', 'SXML')
    assert unhomed == [
        {'command': 'SXMA,500', 'channel': 'SX', 'axis': 'X rail', 'home_command': 'SXH'},
        {'command': 'SXML', 'channel': 'SX', 'axis': 'X rail', 'home_command': 'SXH'},
    ]
    assert rig.sent == []


def test_home_check_is_clear_after_a_home_and_again_after_a_restart(rig):
    rig.home('pi-01', 'SXH')
    assert check(rig, 'pi-01', 'SXMA,500', 'SXML') == []
    assert [u['command'] for u in check(rig, 'pi-01', 'SYMA,5')] == ['SYMA,5']     # each axis on its own
    assert check(rig, 'pi-02', 'SXMA,500') != []                                   # each device on its own
    rig.session['pi-01'] = 's2'                    # the Arduino restarted: every home is forgotten
    assert [u['command'] for u in check(rig, 'pi-01', 'SXMA,500')] == ['SXMA,500']


def test_home_check_counts_calibrate_but_not_a_failed_home(rig):
    rig.home('pi-01', 'SXC')
    assert check(rig, 'pi-01', 'SXMA,500') == []
    rig.failing['SYH'] = ['limit switch timeout on pin 5']
    rig.client.post('/api/pi/pi-01/command', json={'command': 'SYH'})
    assert check(rig, 'pi-01', 'SYMA,5') != []


def test_home_check_unknown_device(rig):
    assert rig.client.get('/api/pi/nope/home-check?command=SXMA,1').status_code == 404


def test_the_command_api_itself_never_blocks_an_unhomed_move(rig):
    """The check is a warning on the page; scripts and other API callers are not changed."""
    resp = rig.client.post('/api/pi/pi-01/command', json={'command': 'SXMA,500'})
    assert resp.status_code == 200 and rig.commands() == ['SXMA,500']


NODE_CONFIRM = r'''
const fs = require('fs');
const vm = require('vm');
const [dir, catalogsFile] = process.argv.slice(1);
const button = { disabled: false, textContent: '' };
const ctx = { console, setTimeout, encodeURIComponent, CATALOGS: JSON.parse(fs.readFileSync(catalogsFile, 'utf8')),
              document: { querySelector: () => button, querySelectorAll: () => [] } };
vm.createContext(ctx);
for (const f of ['core', 'devices', 'park', 'speakers']) vm.runInContext(fs.readFileSync(`${dir}/${f}.js`, 'utf8'), ctx);
vm.runInContext(`
  var sent, asked, answer, unhomed = [];
  api = async (method, url) => ({ ok: true, data: url.includes('/home-check') ? { unhomed } : {} });
  confirmDialog = async (title, text, okLabel) => { asked.push({ title, text, okLabel }); return answer; };
  runCommand = async (id, cmd) => { sent.push(cmd); return true; };
  loadSpeakers = async () => ({ height_cm: 130, plans: [{ speaker: 3, commands: ['SXML', 'ESP,118'] }] });
  toast = renderList = updateHeader = () => {};
  for (const cart of Object.keys(CATALOGS)) {
    state.devices[cart] = { host: '10.0.0.1', port: 5000, name: cart + ' cart', park: {}, status: 'online', cart };
    state.catalogs[cart] = CATALOGS[cart];
  }
  state.devices['camera-lift'].park = { ESP: 120 };
  state.devices.ceiling.park = { SXMA: 200 };
  const step = async (ok, fn) => { sent = []; asked = []; answer = ok; await fn(); return { sent, asked }; };
  const press = (id, cmd) => { state.selected = id; return runOnSelected(cmd, 10); };
  var RESULT = { buttons: [] };
  var RUN = (async () => {
    // every button of every kind of cart, cancelled
    for (const [cart, catalog] of Object.entries(CATALOGS)) {
      for (const g of catalog.groups) {
        for (const a of g.actions) {
          RESULT.buttons.push({ cart, cmd: a.cmd, query: !!a.query, ...(await step(false, () => press(cart, a.cmd))) });
        }
        for (const m of [g.move, g.move_by].filter(Boolean)) {
          const cmd = m.prefix + ',' + ('min' in m ? m.min : 100);
          RESULT.buttons.push({ cart, cmd, query: false, ...(await step(false, () => press(cart, cmd))) });
        }
      }
    }
    RESULT['rig name'] = await step(false, () => press('hat', '?'));
    RESULT['typed command'] = await step(false, () => press('hat', 'SXC'));
    RESULT['speaker'] = await step(true, () => moveSpeaker('camera-lift', 3));
    RESULT['speaker, cancelled'] = await step(false, () => moveSpeaker('camera-lift', 3));
    RESULT['home & park, cancelled'] = await step(false, () => parkDevice('camera-lift'));
    RESULT['home all, cancelled'] = await step(false, () => homeAll());
    RESULT['home all'] = await step(true, () => homeAll());
    // SXMA,200 parks an unhomed axis, but its Home (SXH) is sent just before: no warning
    unhomed = [{ axis: 'X rail', command: 'SXMA,200', home_command: 'SXH' }];
    RESULT['home & park, unhomed'] = await step(false, () => parkDevice('ceiling'));
    unhomed = [{ axis: 'Camera slider', command: 'SXML', home_command: 'SXH' }];
    RESULT['not homed'] = await step(true, () => press('camera-lift', 'SXML'));
    unhomed = [];
    // a typed value (Move to / Move by / Custom command) is emptied once sent, kept when cancelled
    state.selected = 'hat';
    for (const [name, ok] of [['typed, sent', true], ['typed, cancelled', false]]) {
      const input = { value: '50' };
      RESULT[name] = { ...(await step(ok, () => sendTyped(input, 'SXMR,50', 10))), left: input.value };
    }
  })();
`, ctx);
ctx.RUN.then(() => console.log(JSON.stringify(vm.runInContext('RESULT', ctx))),
             (e) => { console.error(e); process.exit(1); });
'''


@pytest.fixture(scope='module')
def confirmations():
    """What the Devices page asks and sends for each kind of button (the real front end in node)."""
    if shutil.which('node') is None:
        pytest.skip('node not installed')
    out = subprocess.run(['node', '-e', NODE_CONFIRM, os.path.join(ROOT, 'static', 'js'), CATALOGS],
                         capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_typed_value_is_emptied_once_sent_and_kept_when_cancelled(confirmations):
    sent, cancelled = confirmations['typed, sent'], confirmations['typed, cancelled']
    assert sent['sent'] == ['SXMR,50'] and sent['left'] == ''
    assert cancelled['sent'] == [] and cancelled['left'] == '50'


def _button_ids():
    """cart:command for every button of every catalog (the same list the node run presses)."""
    ids = []
    for cart, catalog in json.load(open(CATALOGS, encoding='utf-8')).items():
        for g in catalog['groups']:
            ids += [f"{cart}:{a['cmd']}" for a in g['actions']]
            ids += [f"{cart}:{m['prefix']}" for m in (g.get('move'), g.get('move_by')) if m]
    return ids


@pytest.mark.parametrize('index', range(len(_button_ids())), ids=_button_ids())
def test_every_button_of_every_cart_follows_the_same_rule(confirmations, index):
    """Moves: one question in the same form for every cart, and Cancel sends nothing. Queries: sent."""
    b = confirmations['buttons'][index]
    if b['query']:
        assert b['asked'] == [] and b['sent'] == [b['cmd']]
        return
    assert b['sent'] == [] and len(b['asked']) == 1
    q = b['asked'][0]
    assert q['title'] == f"Move {b['cart']} cart?" and q['okLabel'] == 'Move'
    lines = q['text'].split('\n')
    assert lines[0] == f"{b['cart']} cart:"
    assert re.fullmatch(rf"1\. .+ · .+ \({re.escape(b['cmd'])}\)", lines[1]), lines[1]
    assert 'moves for real' in q['text']


def test_buttons_are_described_in_their_own_words(confirmations):
    text = {b['cmd']: b['asked'][0]['text'].split('\n')[1] for b in confirmations['buttons']
            if b['cart'] in ('camera-lift', 'table') and b['asked']}
    assert text['ESP,82'] == '1. Elevator · Move to 82 cm (ESP,82)'
    assert text['SXML'] == '1. Camera Slider · Left cameras to center (SXML)'
    assert text['TO,725'] == '1. Table · Open to 725 mm (TO,725)'
    assert text['TF'] == '1. Table · Fold (TF)'


def test_the_rig_name_query_is_sent_without_asking(confirmations):
    assert confirmations['rig name'] == {'sent': ['?'], 'asked': []}


def test_a_typed_command_that_is_not_a_query_asks_like_a_button(confirmations):
    step = confirmations['typed command']
    assert step['sent'] == [] and '1. Custom command (SXC)' in step['asked'][0]['text']


@pytest.mark.parametrize('name', ['speaker, cancelled', 'home & park, cancelled', 'home all, cancelled'])
def test_multi_step_actions_ask_once_and_cancel_sends_nothing(confirmations, name):
    step = confirmations[name]
    assert len(step['asked']) == 1 and step['sent'] == [] and step['asked'][0]['okLabel'] == 'Move'


def test_multi_step_actions_list_every_step_in_the_same_form(confirmations):
    speaker = confirmations['speaker']
    assert speaker['sent'] == ['SXML', 'ESP,118']
    assert speaker['asked'][0]['text'].split('\n')[:5] == [
        'Speaker 3 to the middle at 130 cm.', '', 'camera-lift cart:',
        '1. Camera Slider · Left cameras to center (SXML)', '2. Elevator · Move to 118 cm (ESP,118)']
    park = confirmations['home & park, cancelled']['asked'][0]
    assert park['title'] == 'Home & park camera-lift cart?'
    assert '1. Camera Slider · Home (SXH)\n2. Elevator · Move to 120 cm (ESP,120)' in park['text']


def test_home_all_lists_every_device_then_homes_and_parks_them(confirmations):
    step = confirmations['home all']
    text = step['asked'][0]['text']
    assert all(f'{cart} cart:' in text for cart in ('camera-lift', 'ceiling', 'dixie', 'hat', 'table'))
    assert 'same time' in text and len(step['asked']) == 1
    assert 'SXMA,200' in step['sent'] and 'ESP,120' in step['sent']


def test_a_home_sent_first_in_the_same_action_counts(confirmations):
    q = confirmations['home & park, unhomed']['asked'][0]
    assert q['title'] == 'Home & park ceiling cart?' and '⚠' not in q['text']


def test_an_unhomed_axis_is_warned_about_in_the_same_question(confirmations):
    step = confirmations['not homed']
    assert len(step['asked']) == 1 and step['sent'] == ['SXML']
    assert step['asked'][0]['title'] == 'Axis not homed' and step['asked'][0]['okLabel'] == 'Send anyway'
    assert 'Press Home (SXH) first' in step['asked'][0]['text']


NODE_LOCK = r'''
const fs = require('fs');
const vm = require('vm');
const [dir, catalogsFile] = process.argv.slice(1);
const el = () => ({ disabled: false, hidden: false, textContent: '', dataset: {}, classList: { toggle() {} } });
const page = { buttons: [el(), el()], inputs: [el(), el()], note: el(), test: { ...el(), textContent: 'Test' } };
const ctx = { console, setTimeout, encodeURIComponent, CATALOGS: JSON.parse(fs.readFileSync(catalogsFile, 'utf8')), page,
  document: {
    querySelector: (s) => ({ '#lock': page.note, '#d-test': page.test }[s] || el()),
    querySelectorAll: (s) => ({ '#detail .cmd': page.buttons, '#groups input, #custom': page.inputs }[s] || []),
  } };
vm.createContext(ctx);
for (const f of ['core', 'devices', 'park']) vm.runInContext(fs.readFileSync(`${dir}/${f}.js`, 'utf8'), ctx);
vm.runInContext(`
  var sent = [], asked = [];
  api = async (method, url) => ({ ok: true, data: url.includes('/home-check') ? { unhomed: [] } : {} });
  confirmDialog = async (title, text) => { asked.push(text); return true; };
  runCommand = async (id, cmd) => { sent.push(id + ' ' + cmd); return true; };
  toast = renderList = updateHeader = () => {};
  state.cartCatalogs = CATALOGS;
  const ready = () => ({ host: '10.0.0.1', port: 5000, name: 'HAT cart', cart: 'hat', status: 'online', park: {} });
  const CASES = {
    'all fine': () => {},
    'busy (not a lock: only its own wait)': (d) => { d.status = 'busy'; },
    'control server down': () => { state.serverUp = false; },
    'same address': (d) => { d.same_address_as = ['pi-02']; },
    'no IP': (d) => { d.status = 'no-ip'; d.host = ''; },
    'checking': (d) => { d.status = 'checking'; },
    'offline': (d) => { d.status = 'offline'; },
    'no Arduino': (d) => { d.status = 'no-arduino'; },
    'cart mismatch': (d) => { d.cart_problem = 'inventory.yml says cart: table, but the Pi runs as hat'; },
    'buttons not loaded yet': () => { delete state.catalogs.p; },
    'buttons failed to load': () => { delete state.catalogs.p; state.catalogErrors.p = 'Cannot reach Pi'; },
  };
  var RESULT = { cases: {} };
  for (const [name, change] of Object.entries(CASES)) {
    state.serverUp = true; state.devices = { p: ready() }; state.catalogs = { p: CATALOGS.hat }; state.catalogErrors = {};
    state.selected = 'p';
    change(state.devices.p);
    renderLock();
    RESULT.cases[name] = { lock: controlsLock('p'), shown: !!shownCatalog('p'),
      buttons: page.buttons.map((b) => b.disabled), inputs: page.inputs.map((i) => i.disabled),
      note: page.note.hidden ? null : page.note.textContent, test: page.test.disabled };
  }
  var RUN = (async () => {
    // a click that raced the lock sends nothing
    state.serverUp = true; state.devices = { p: ready() }; state.devices.p.status = 'offline';
    state.catalogs = { p: CATALOGS.hat }; state.selected = 'p';
    await runOnSelected('SXH', 10);
    RESULT.raced = { sent, asked }; sent = []; asked = [];
    // Home all: a device that is not ready is left out, by the same rule, and said so
    state.devices = { a: ready(), b: { ...ready(), name: 'Dixie cart', cart: 'dixie', status: 'no-arduino' } };
    state.catalogs = { a: CATALOGS.hat, b: CATALOGS.dixie };
    await homeAll();
    RESULT.homeAll = { sent, asked };
  })();
`, ctx);
ctx.RUN.then(() => console.log(JSON.stringify(vm.runInContext('RESULT', ctx))),
             (e) => { console.error(e); process.exit(1); });
'''


@pytest.fixture(scope='module')
def locks():
    """The lock rules of the Devices page, run in node with the real front end."""
    if shutil.which('node') is None:
        pytest.skip('node not installed')
    out = subprocess.run(['node', '-e', NODE_LOCK, os.path.join(ROOT, 'static', 'js'), CATALOGS],
                         capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


LOCKED = {
    'control server down': 'No connection to the control server',
    'same address': 'same address as pi-02',
    'no IP': 'No IP address yet',
    'checking': 'Checking the connection',
    'offline': 'Cannot reach the Pi at 10.0.0.1:5000',
    'no Arduino': 'its Arduino does not',
    'cart mismatch': 'inventory.yml says cart: table',
    'buttons not loaded yet': 'Loading the buttons from the Pi',
    'buttons failed to load': 'Cannot load the buttons from the Pi: Cannot reach Pi',
}


@pytest.mark.parametrize('case', list(LOCKED))
def test_every_button_is_shown_but_locked_until_nothing_is_wrong(locks, case):
    c = locks['cases'][case]
    assert LOCKED[case] in c['lock'] and c['note'] == f"Controls locked: {c['lock']}"
    assert c['shown'], 'the buttons are still on screen (from the copy of the catalog)'
    assert all(c['buttons']) and all(c['inputs'])


@pytest.mark.parametrize('case', ['all fine', 'busy (not a lock: only its own wait)'])
def test_nothing_wrong_nothing_locked(locks, case):
    c = locks['cases'][case]
    assert c['lock'] is None and c['note'] is None and not any(c['inputs'])
    assert all(c['buttons']) == (case != 'all fine')          # while a command runs, the buttons wait


@pytest.mark.parametrize('case, usable', [('offline', True), ('no Arduino', True), ('no IP', False),
                                          ('control server down', False)])
def test_test_stays_usable_to_check_again(locks, case, usable):
    assert locks['cases'][case]['test'] is not usable


def test_a_locked_device_sends_nothing_even_if_clicked(locks):
    assert locks['raced'] == {'sent': [], 'asked': []}


def test_home_all_leaves_out_a_device_that_is_not_ready_and_says_why(locks):
    step = locks['homeAll']
    assert len(step['asked']) == 1
    assert 'Left out (not ready):\n• Dixie cart: The Pi answers, but its Arduino does not' in step['asked'][0]
    assert step['sent'] and all(s.startswith('a ') for s in step['sent'])


NODE_PI_PAGE = r'''
const fs = require('fs');
const vm = require('vm');
const dir = process.argv[1];
const els = {};
const el = (s) => (els[s] = els[s] || { disabled: false, title: '', textContent: '', className: '' });
const ctx = { console, setTimeout, encodeURIComponent, opened: [],
              document: { querySelector: el, querySelectorAll: () => [] } };
ctx.window = { open: (...args) => ctx.opened.push(args) };
vm.createContext(ctx);
for (const f of ['core', 'devices']) vm.runInContext(fs.readFileSync(`${dir}/${f}.js`, 'utf8'), ctx);
vm.runInContext(`
  var sent = [];
  api = async (method, url) => { sent.push(method + ' ' + url); return { ok: true, data: {} }; };
  runCommand = async (id, cmd) => { sent.push(cmd); };
  var RESULT = {};
  for (const [status, host] of [['online', '10.0.0.7'], ['offline', '10.0.0.7'], ['no-arduino', '10.0.0.7'],
                                ['busy', '10.0.0.7'], ['no-ip', '']]) {
    state.devices = { p: { host, port: 5000, name: 'HAT cart', status, park: {} } };
    state.selected = 'p';
    opened.length = 0;
    updateHeader();
    openPiPage();
    RESULT[status] = { disabled: document.querySelector('#d-page').disabled, opened: opened.slice() };
  }
  RESULT.sent = sent;
`, ctx);
console.log(JSON.stringify(vm.runInContext('RESULT', ctx)));
'''


@pytest.fixture(scope='module')
def pi_page():
    """The Devices page's "Pi page ↗" button, run in node with the real front end."""
    if shutil.which('node') is None:
        pytest.skip('node not installed')
    out = subprocess.run(['node', '-e', NODE_PI_PAGE, os.path.join(ROOT, 'static', 'js')],
                         capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize('status', ['online', 'offline', 'no-arduino', 'busy'])
def test_pi_page_opens_the_pis_own_page_in_a_new_tab_whatever_its_state(pi_page, status):
    """Looking moves nothing, so it is not locked like the controls: offline is when you need it."""
    assert pi_page[status] == {'disabled': False, 'opened': [['http://10.0.0.7:5000/', '_blank', 'noopener']]}


def test_pi_page_needs_an_address_and_sends_nothing(pi_page):
    assert pi_page['no-ip'] == {'disabled': True, 'opened': []}
    assert pi_page['sent'] == []

# ═════════════════════════ /preview ═════════════════════════

def test_preview_page_loads_the_fake_api_before_anything_else(rig):
    html = rig.client.get('/preview').get_data(as_text=True)
    scripts = re.findall(r'/static/js/(\w+)\.js', html)
    assert scripts[:3] == ['core', 'preview', 'devices'] and scripts[-1] == 'main'
    assert 'Buttons do nothing' in html and 'static/catalogs.json' in html
    assert 'motion.js' not in html                  # the job window acts on real jobs
    real = rig.client.get('/').get_data(as_text=True)
    assert 'preview' not in re.findall(r'/static/js/(\w+)\.js', real) and 'Buttons do nothing' not in real


def test_preview_catalogs_match_the_pi_project():
    if not os.path.isdir(PI_PROJECT):
        pytest.skip('the Pi project is not next to this one')
    sys.path.insert(0, PI_PROJECT)
    try:
        import commands as pi_commands
    finally:
        sys.path.remove(PI_PROJECT)
    copy = json.load(open(CATALOGS, encoding='utf-8'))
    assert copy == {c: pi_commands.catalog(c, 130) for c in pi_commands.CARTS}, \
        'static/catalogs.json is out of date: regenerate it from the Pi project (see README)'


NODE_PREVIEW = r'''
const fs = require('fs');
const vm = require('vm');
const fetched = [];
const ctx = {
  console, URL, setTimeout, Set, JSON, Math, Number, String, Object, Array, Promise,
  location: { origin: 'http://preview.test' },
  document: { body: { dataset: { catalogs: '/static/catalogs.json?v=1', speakerLift: process.argv[3] } } },
  fetch: async (url) => { fetched.push(String(url));
    return { json: async () => JSON.parse(fs.readFileSync(process.argv[2], 'utf8')) }; },
};
ctx.api = async () => { throw new Error('the real api() was called'); };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
(async () => {
  const api = ctx.api;
  const out = {};
  out.pis = await api('GET', '/api/pis');
  out.testCart = await api('GET', '/api/pi/test-cart/commands');
  out.beforeHome = await api('GET', '/api/pi/pi-02/home-check?command=SXMA%2C500&command=SXMR%2C-20&command=ESP%2C120');
  out.home = await api('POST', '/api/pi/pi-02/command', { command: 'SXH', timeout: 30 });
  out.afterHome = await api('GET', '/api/pi/pi-02/home-check?command=SXMA%2C500');
  out.otherPi = await api('GET', '/api/pi/pi-01/home-check?command=SXML');
  out.speakers = await api('GET', '/api/pi/pi-01/speakers?height_cm=140');
  out.badHeight = await api('GET', '/api/pi/pi-01/speakers?height_cm=900');
  out.patch = await api('PATCH', '/api/pi/pi-01', { park: { SXMA: 200 } });
  out.remove = await api('DELETE', '/api/pi/pi-01');
  out.add = await api('POST', '/api/pi', { pi_id: 'x' });
  out.alerts = await api('GET', '/api/alerts');
  out.fetched = fetched;
  console.log(JSON.stringify(out));
})().catch((e) => { console.log(JSON.stringify({ crash: String(e) })); });
'''


@pytest.mark.skipif(shutil.which('node') is None, reason='node not installed')
def test_preview_answers_everything_in_the_browser_and_sends_nothing():
    preview_js = os.path.join(ROOT, 'static', 'js', 'preview.js')
    lift = speakers.lift_of(load_survey())
    out = subprocess.run(['node', '-e', NODE_PREVIEW, preview_js, CATALOGS, json.dumps(lift.view())],
                         capture_output=True, text=True, encoding='utf-8', check=True, timeout=60)
    r = json.loads(out.stdout)
    assert 'crash' not in r, r
    # the only request preview.js ever makes: the static catalog file, once
    assert r['fetched'] == ['/static/catalogs.json?v=1']

    pis = r['pis']['data']['pis']
    assert set(pis) == {'test-cart', 'pi-01', 'pi-02', 'pi-04', 'pi-05', 'pi-06'}
    assert {pis[i]['cart'] for i in pis} == {'camera-lift', 'ceiling', 'dixie', 'hat', 'table'}

    # the Test cart has every group of every cart (identical ones once)
    copy = json.load(open(CATALOGS, encoding='utf-8'))
    every = {json.dumps(g, sort_keys=True) for c in copy.values() for g in c['groups']}
    got = r['testCart']['data']['groups']
    assert len(got) == len(every)
    cmds = {a['cmd'] for g in got for a in g['actions']} | {g[k]['prefix'] for g in got for k in ('move', 'move_by') if k in g}
    assert {'SXML', 'SXMR', 'RT', 'RB', 'TF', 'ESP', 'RM', 'TO', 'SXMA', 'SZMR', 'ERC', 'RH'} <= cmds
    assert not cmds & {'SXC', 'SYC', 'SZC', 'RC', 'TC'}           # calibrate: custom command only
    assert len({g['title'] for g in got}) == len(got)           # e.g. "Rotation (Dixie cart)"

    # the home check behaves like the server's
    assert [u['command'] for u in r['beforeHome']['data']['unhomed']] == ['SXMA,500']
    assert r['home']['ok'] and 'not sent' in r['home']['data']['pi_response']['arduino_response'][0]
    assert r['afterHome']['data']['unhomed'] == []
    assert r['otherPi']['data']['unhomed'][0]['home_command'] == 'SXH'

    # speaker plans are the server's plans (the same rig_survey.json numbers, sent with the page)
    plans, common = speakers.plans(140, speakers.settings({}), lift)
    assert r['speakers']['data']['plans'] == plans and r['speakers']['data']['common_reach_cm'] == common
    assert not r['badHeight']['ok']

    assert r['patch']['ok'] and r['patch']['data']['pi']['park'] == {'SXMA': 200}
    assert not r['remove']['ok'] and not r['add']['ok'] and not r['alerts']['ok']


@pytest.mark.parametrize('command, channel', NEEDS + [(c, None) for c in FREE])
def test_preview_home_rules_match_the_server(command, channel):
    """preview.js copies home_needed's rules: keep them the same (checked as text, no node needed)."""
    src = open(os.path.join(ROOT, 'static', 'js', 'preview.js'), encoding='utf-8').read()
    fixed = dict(re.findall(r"(\w+): '(\w+)'", re.search(r'PREVIEW_FIXED = \{([^}]*)\}', src).group(1)))
    m = re.match(r'^(S[XYZ])MA,-?\d+$', command)
    js = m.group(1) if m else 'R' if re.match(r'^RM,-?\d+$', command) else 'T' if re.match(r'^TO,-?\d+$', command) \
        else fixed.get(command)
    assert js == channel
    assert "/^(S[XYZ])MA,-?\\d+$/" in src and "/^RM,-?\\d+$/" in src and "/^TO,-?\\d+$/" in src
