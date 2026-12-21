"""Devices page preview (/preview): pretend devices, the Test cart with every button, the not-homed warning,
Home then move, the speaker plan; nothing reaches /api/."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
data = tempfile.mkdtemp()
env = {**os.environ, 'SURVEY_FILE': __import__('shutil').copyfile(os.path.join(MCC_DIR, 'tests', 'rig_survey_sample.json'), os.path.join(data, 'rig_survey.json')), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5096, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)
ok = []
def check(c, t): ok.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)
try:
    for _ in range(60):
        try: urllib.request.urlopen('http://127.0.0.1:5096/api/health'); break
        except Exception: time.sleep(0.5)
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_page(viewport={'width': 1500, 'height': 1700})
        api_calls, errors = [], []
        page.on('request', lambda r: api_calls.append(r.method + ' ' + r.url) if '/api/' in r.url else None)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.goto('http://127.0.0.1:5096/preview')
        page.wait_for_selector('#groups .grp, #groups button', timeout=15000)
        page.wait_for_timeout(800)
        check('Buttons do nothing' in page.inner_text('.pvbar'), 'banner shown')
        names = page.inner_text('#list')
        check(all(n in names for n in ['Test cart (every button)', 'Camera lift cart', 'Front ceiling cart', 'Dixie cart', 'HAT cart', 'Front table cart']), 'six pretend devices listed')
        page.screenshot(path=os.path.join(OUT, 'preview_test_cart.png'), full_page=False)
        n_buttons = page.locator('#groups button').count()
        print('buttons on the test cart:', n_buttons)
        # every group of every cart once (previewAllGroups): one button per action, Move to, Move by
        with open(os.path.join(MCC_DIR, 'static', 'catalogs.json'), encoding='utf-8') as f:
            groups = {json.dumps(g): g for cat in json.load(f).values() for g in cat['groups']}.values()
        want = sum(len(g.get('actions', [])) + bool(g.get('move')) + bool(g.get('move_by')) for g in groups)
        check(n_buttons == want, f'test cart has every button: {n_buttons} of {want}')
        # absolute move before home -> warning
        page.fill('#mv-SXMA', '500'); page.click('#move-SXMA')
        page.wait_for_selector('#confirm-ov.on', timeout=5000)
        txt = page.inner_text('#confirm-ov')
        check('not homed' in txt and 'SXH' in txt, 'warning before SXMA,500 when not homed')
        page.screenshot(path=os.path.join(OUT, 'preview_warning.png'))
        page.click('#confirm-no'); page.wait_for_timeout(300)
        # home then move -> no warning, Done in log
        page.click('#groups button[data-cmd="SXH"]')
        page.wait_for_selector('#confirm-ov.on', timeout=5000)        # Home moves the rig: asked first
        check('Home (SXH)' in page.inner_text('#confirm-ov'), 'Home asks before it moves')
        page.click('#confirm-yes'); page.wait_for_timeout(1600)
        page.fill('#mv-SXMA', '500'); page.click('#move-SXMA')
        page.wait_for_selector('#confirm-ov.on', timeout=5000)        # every move is asked first
        txt = page.inner_text('#confirm-ov')
        check('SXMA,500' in txt and 'not homed' not in txt, f'after Home: asked, no not-homed warning: {txt!r}')
        page.click('#confirm-yes'); page.wait_for_timeout(1500)
        hist = page.inner_text('#hist')
        check('SXMA,500' in hist and 'not sent' in hist, 'command log shows the pretend answer')
        # speaker button on camera lift cart
        page.click('.dv[data-id="pi-01"]'); page.wait_for_selector('#spk-body .spk, #spk-body button', timeout=8000)
        page.wait_for_timeout(500)
        page.screenshot(path=os.path.join(OUT, 'preview_camera_lift.png'))
        cells = page.locator('#spk-body .spk small').all_inner_texts()
        check(cells == ['SXML · ESP 108', 'SXMR · ESP 108', 'SXML · ESP 132', 'SXMR · ESP 132',
                        'SXML · ESP 156', 'SXMR · ESP 156', 'SXML · ESP 180', 'SXMR · ESP 180'], f'130 cm: measured elevator: {cells}')
        note = page.inner_text('#spk-body .snote')
        check('All 8 reach 104.5 … 131.5 cm' in note and '26 … 125 cm' in note and '78.5 / 54.5 / 30.5 / 6.5 cm' in note, f'note: {note!r}')
        page.locator('#spk-body button').first.click()
        page.wait_for_selector('#confirm-ov.on', timeout=5000)
        check('SXML' in page.inner_text('#confirm-ov'), 'speaker 1 warns: SXML needs the slider homed')
        page.click('#confirm-no')
        page.click('.dv[data-id="pi-02"]'); page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(OUT, 'preview_ceiling.png'))
        check(not api_calls, f'no request reached /api/ ({api_calls[:3]})')
        check(not errors, f'no page errors {errors[:3]}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(ok)}/{len(ok)} passed')
