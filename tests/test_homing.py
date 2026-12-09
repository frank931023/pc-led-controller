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
from mcc.room.axes import home_needed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PI_PROJECT = os.path.join(os.path.dirname(ROOT), 'pi-arduino-connection-test-0717')
CATALOGS = os.path.join(ROOT, 'static', 'preview', 'catalogs.json')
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
    rig.extra['SYH'] = ['ERROR: limit switch timeout on pin 5']
    rig.client.post('/api/pi/pi-01/command', json={'command': 'SYH'})
    assert check(rig, 'pi-01', 'SYMA,5') != []


def test_home_check_unknown_device(rig):
    assert rig.client.get('/api/pi/nope/home-check?command=SXMA,1').status_code == 404


def test_the_command_api_itself_never_blocks_an_unhomed_move(rig):
    """The check is a warning on the page; scripts and other API callers are not changed."""
    resp = rig.client.post('/api/pi/pi-01/command', json={'command': 'SXMA,500'})
    assert resp.status_code == 200 and rig.commands() == ['SXMA,500']


def test_devices_page_asks_before_absolute_moves_and_speaker_buttons():
    devices = open(os.path.join(ROOT, 'static', 'js', 'devices.js'), encoding='utf-8').read()
    spk = open(os.path.join(ROOT, 'static', 'js', 'speakers.js'), encoding='utf-8').read()
    run_on_selected = devices[devices.index('async function runOnSelected'):]
    assert 'confirmHomed(id, [cmd])' in run_on_selected[:300]
    assert 'confirmHomed(id, plan.commands)' in spk
    assert '/home-check?' in devices


# ═════════════════════════ /preview ═════════════════════════

def test_preview_page_loads_the_fake_api_before_anything_else(rig):
    html = rig.client.get('/preview').get_data(as_text=True)
    scripts = re.findall(r'/static/js/(\w+)\.js', html)
    assert scripts[:3] == ['core', 'preview', 'devices'] and scripts[-1] == 'main'
    assert 'Buttons do nothing' in html and 'preview/catalogs.json' in html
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
        'static/preview/catalogs.json is out of date: regenerate it from the Pi project (see static/js/preview.js)'


NODE_PREVIEW = r'''
const fs = require('fs');
const vm = require('vm');
const fetched = [];
const ctx = {
  console, URL, setTimeout, Set, JSON, Math, Number, String, Object, Array, Promise,
  location: { origin: 'http://preview.test' },
  document: { body: { dataset: { catalogs: '/static/preview/catalogs.json?v=1' } } },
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
    out = subprocess.run(['node', '-e', NODE_PREVIEW, preview_js, CATALOGS],
                         capture_output=True, text=True, encoding='utf-8', check=True, timeout=60)
    r = json.loads(out.stdout)
    assert 'crash' not in r, r
    # the only request preview.js ever makes: the static catalog file, once
    assert r['fetched'] == ['/static/preview/catalogs.json?v=1']

    pis = r['pis']['data']['pis']
    assert set(pis) == {'test-cart', 'pi-01', 'pi-02', 'pi-04', 'pi-05', 'pi-06'}
    assert {pis[i]['cart'] for i in pis} == {'camera-lift', 'ceiling', 'dixie', 'hat', 'table'}

    # the Test cart has every group of every cart (identical ones once)
    copy = json.load(open(CATALOGS, encoding='utf-8'))
    every = {json.dumps(g, sort_keys=True) for c in copy.values() for g in c['groups']}
    got = r['testCart']['data']['groups']
    assert len(got) == len(every)
    cmds = {a['cmd'] for g in got for a in g['actions']} | {g[k]['prefix'] for g in got for k in ('move', 'move_by') if k in g}
    assert {'SXML', 'SXMR', 'RT', 'RB', 'TF', 'ESP', 'RM', 'TO', 'SXMA', 'SZMR', 'ERC', 'RC'} <= cmds
    assert len({g['title'] for g in got}) == len(got)           # e.g. "Rotation (Dixie cart)"

    # the home check behaves like the server's
    assert [u['command'] for u in r['beforeHome']['data']['unhomed']] == ['SXMA,500']
    assert r['home']['ok'] and 'not sent' in r['home']['data']['pi_response']['arduino_response'][0]
    assert r['afterHome']['data']['unhomed'] == []
    assert r['otherPi']['data']['unhomed'][0]['home_command'] == 'SXH'

    # speaker plans are the server's plans
    plans, common = speakers.plans(140, speakers.settings({}))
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
