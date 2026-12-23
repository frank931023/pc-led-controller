"""⚙ Settings: the ACQUA PC and token are saved from the page, the token is never shown, and the motion API
answers only with that token (nothing moves: a throw-away DATA_DIR, the sample survey, no Pi)."""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)
MCC = 'http://127.0.0.1:5095'
TOKEN = 'e2e-acqua-token-42'
data = tempfile.mkdtemp()
survey = shutil.copyfile(os.path.join(MCC_DIR, 'tests', 'rig_survey_sample.json'), os.path.join(data, 'rig_survey.json'))
env = {**os.environ, 'SURVEY_FILE': survey, 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5095, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)
ok = []
def check(c, t): ok.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)


def motion_check(token):
    """POST /api/motion/check as ACQUA does: (HTTP status, error)."""
    req = urllib.request.Request(MCC + '/api/motion/check', data=json.dumps({'setup_id': 'teams-v5-01'}).encode(),
                                 headers={'Content-Type': 'application/json',
                                          **({'Authorization': f'Bearer {token}'} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, ''
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()).get('error', '')


try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/health'); break
        except Exception: time.sleep(0.5)
    status, error = motion_check(TOKEN)
    check(status == 503 and '⚙ Settings' in error, f'not set up: the motion API is closed ({status} {error!r})')
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_page(viewport={'width': 1300, 'height': 850})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and '400' not in m.text else None)
        page.goto(MCC + '/')
        page.click('#nav-settings')
        page.wait_for_selector('#set-view:not([hidden])', timeout=5000)
        page.wait_for_function("document.querySelector('#acqua-state').innerText !== ''", timeout=5000)
        check(page.inner_text('#acqua-state') == 'Not linked', f'state: {page.inner_text("#acqua-state")!r}')
        check('None yet' in page.inner_text('#acqua-reports'), 'no reports yet')
        check(page.locator('#nav-settings.on').count() == 1, 'the ⚙ button is lit')
        # a bad PC address is refused where it was typed
        page.fill('#acqua-host', 'http://192.168.1.20')
        page.click('#acqua-form button[type=submit]')
        page.wait_for_function("document.querySelector('#acqua-err').innerText !== ''", timeout=5000)
        check('ACQUA PC' in page.inner_text('#acqua-err'), f'bad address: {page.inner_text("#acqua-err")!r}')
        # save PC + token
        page.fill('#acqua-host', '192.168.1.20')
        page.fill('#acqua-token', TOKEN)
        page.click('#acqua-form button[type=submit]')
        page.wait_for_function("document.querySelector('#acqua-state').innerText === 'Linked'", timeout=5000)
        check(page.input_value('#acqua-token') == '' and page.get_attribute('#acqua-token', 'placeholder') == 'Saved',
              'the token field is emptied, "Saved" shown')
        check(page.inner_text('#acqua-err') == '', 'the error is gone')
        shown = json.loads(urllib.request.urlopen(MCC + '/api/settings/acqua').read())
        check(TOKEN not in json.dumps(shown) and shown['acqua']['token_set'], 'the API never sends the token back')
        with open(os.path.join(data, 'acqua.json'), encoding='utf-8') as f:
            check(json.load(f) == {'host': '192.168.1.20', 'token': TOKEN, 'ask': True}, 'saved in DATA_DIR/acqua.json')
        page.screenshot(path=os.path.join(OUT, 'settings.png'))
        # the motion API answers only with that token (check: nothing moves)
        check(motion_check('')[0] == 401, 'no token: 401')
        check(motion_check('wrong-token-123')[0] == 401, 'wrong token: 401')
        status, error = motion_check(TOKEN)
        check(status != 401 and '⚙ Settings' not in error, f'the token: past the door ({status} {error!r})')
        # saving the PC again with the token field empty keeps the token
        page.fill('#acqua-host', '192.168.1.21')
        page.click('#acqua-form button[type=submit]')
        page.wait_for_timeout(500)
        status, error = motion_check(TOKEN)
        check(status != 401 and '⚙ Settings' not in error, 'an empty token field keeps the saved token')
        # reload straight into Settings; the agent setup is still on the Monitoring page
        page.goto(MCC + '/#settings')
        page.wait_for_function("document.querySelector('#acqua-host').value === '192.168.1.21'", timeout=5000)
        check(not page.locator('#set-view').is_hidden(), '#settings opens Settings')
        page.click('#nav-monitoring')
        page.click('#mon-view [data-action="open-monitoring"]')
        page.wait_for_selector('#mon-ov.on', timeout=3000)
        check(True, 'Set up agents still opens from Monitoring')
        check(not errors, f'no page errors: {errors[:3]}')
        b.close()
finally:
    proc.terminate()
print(f'\n{sum(ok)}/{len(ok)} passed')
sys.exit(0 if all(ok) else 1)
