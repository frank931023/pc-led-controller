"""Devices page speaker panel, on /preview (nothing sent) and with the real API (no Pi needed for the plans)."""
import os, subprocess, sys, tempfile, time, urllib.request, json
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
MCC = 'http://127.0.0.1:5095'
data = tempfile.mkdtemp()
env = {**os.environ, 'SURVEY_FILE': __import__('shutil').copyfile(os.path.join(MCC_DIR, 'tests', 'rig_survey_sample.json'), os.path.join(data, 'rig_survey.json')), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5095, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)
ok = []
def check(c, t): ok.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)
WANT = ['SXML · ESP 108', 'SXMR · ESP 108', 'SXML · ESP 132', 'SXMR · ESP 132',
        'SXML · ESP 156', 'SXMR · ESP 156', 'SXML · ESP 180', 'SXMR · ESP 180']
try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/health'); break
        except Exception: time.sleep(0.5)
    api = json.load(urllib.request.urlopen(MCC + '/api/pi/pi-01/speakers'))
    check([p['commands'] for p in api['plans']][2] == ['SXML', 'ESP,132'] and api['lift']['reference_cm'] == [26, 125],
          f"API: speaker 3 at 130 cm -> ESP,132; ESP 82 / 182 = 26 / 125 cm: {api['lift']}")
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_page(viewport={'width': 1500, 'height': 1100})
        api_calls, errors = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        for where in ('/preview', '/'):
            if where == '/preview':
                page.on('request', lambda r: api_calls.append(r.url) if '/api/' in r.url else None)
            page.goto(MCC + where)
            page.wait_for_selector('.dv[data-id="pi-01"]', timeout=15000)
            page.click('.dv[data-id="pi-01"]')
            page.wait_for_selector('#spk-body .spk', timeout=8000)
            cells = page.locator('#spk-body .spk small').all_inner_texts()
            check(cells == WANT, f'{where}: 130 cm from the measured elevator: {cells}')
            note = page.inner_text('#spk-body .snote')
            check('All 8 reach 104.5 … 131.5 cm' in note and '26 … 125 cm' in note and '78.5 / 54.5 / 30.5 / 6.5 cm' in note
                  and 'estimated' in note, f'{where}: note: {note!r}')
            page.fill('#spk-h', '100'); page.click('#spk-plan'); page.wait_for_timeout(500)
            out = page.locator('#spk-body .spk[data-out="1"]').count()
            check(out == 2, f'{where}: at 100 cm speakers 1 and 2 cannot reach: {out} greyed')
            page.screenshot(path=os.path.join(OUT, f'speakers{where.replace("/", "_") or "_"}.png'))
            if where == '/preview':
                check(not api_calls, f'preview sends nothing: {api_calls[:3]}')
                page.remove_listener('request', page.listeners('request')[0]) if hasattr(page, 'listeners') else None
        check(not errors, f'no page errors {errors[:3]}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(ok)}/{len(ok)} passed')
