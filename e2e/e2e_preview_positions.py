"""Check all positions on /preview (nothing reaches a Pi): panel opens, fills, stays non-blocking, Home changes it."""
import os, re, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
MCC = 'http://127.0.0.1:5096'
data = tempfile.mkdtemp()
env = {**os.environ, 'SURVEY_FILE': __import__('shutil').copyfile(os.path.join(MCC_DIR, 'mcc', 'rig_survey.json'), os.path.join(data, 'rig_survey.json')), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5096, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)
ok = []
def check(c, t): ok.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)
try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/health'); break
        except Exception: time.sleep(0.5)
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_page(viewport={'width': 1500, 'height': 950})
        api_calls, errors = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('request', lambda r: api_calls.append(r.url) if '/api/' in r.url else None)
        page.goto(MCC + '/preview')
        page.wait_for_selector('.dv[data-id="pi-01"]', timeout=15000)
        btn = page.locator('#btn-check-positions')
        check(btn.inner_text() == 'Check all positions', f'button: {btn.inner_text()!r}')
        check(page.locator('[data-action="home-all"]').count() == 0, 'no Home all button')
        btn.click()
        page.wait_for_selector('#pos-panel:not([hidden])', timeout=3000)
        first = page.inner_text('#pos-panel .p-sum')
        check('Asking' in first, f'opens at once: {first!r}')
        # non-blocking: a device can be selected while it asks
        page.click('.dv[data-id="pi-04"]')
        check('Dixie' in page.inner_text('#detail'), 'the page stays usable while it asks')
        page.wait_for_function("!document.querySelector('#pos-panel').innerText.includes('Asking')", timeout=8000)
        summary = page.inner_text('#pos-panel .p-sum')
        print('  summary:', summary)
        check(re.fullmatch(r'\d+% not done', summary) is not None, f'summary: only how much is not done: {summary!r}')
        check(page.locator('#pos-panel .p-parts, #pos-panel .p-note').count() == 0, 'no counts line, no explanation')
        text = page.inner_text('#pos-panel')
        check('Slider_X needs homing' in text and "Can't tell" not in text, "answers shown, no Can't tell")
        check('homed (TP does not say where)' in text or 'Table needs homing' in text, 'table answer shown')
        check('120 cm' in text and 'absolute: needs no Home' in text, 'elevator: absolute')
        check('Rotation: U' in text, 'Dixie rotation answer shown')
        page.screenshot(path=os.path.join(OUT, 'positions_panel.png'))
        # Home the HAT X rail (preview: nothing sent), check again: one more known
        before = page.locator('#pos-panel .p-chip.known').count()
        page.click('.dv[data-id="pi-05"]')
        page.wait_for_selector('#detail .cmd[data-cmd="SXH"]', timeout=5000)
        page.click('#detail .cmd[data-cmd="SXH"]')
        page.wait_for_selector('#confirm-ov.on', timeout=3000)
        page.click('#confirm-yes')
        page.wait_for_timeout(1800)
        page.click('#pos-panel [data-pos="again"]')
        page.wait_for_function("!document.querySelector('#pos-panel').innerText.includes('Asking')", timeout=8000)
        after = page.locator('#pos-panel .p-chip.known').count()
        check(after == before + 1, f'after a Home, check again: known {before} -> {after}')
        # device name opens that device
        page.click('#pos-panel a.p-nm[href="#device=pi-06"]')
        page.wait_for_timeout(300)
        check('Front table cart' in page.inner_text('#d-title-box'), 'clicking a device name opens it')
        check('/preview' in page.url, f'still on the preview: {page.url}')
        page.click('#pos-panel [data-pos="close"]')
        check(page.locator('#pos-panel').is_hidden(), 'closes')
        bad = [u for u in api_calls if '/api/' in u]
        check(not bad, f'preview sends nothing: {bad[:3]}')
        check(not errors, f'no page errors {errors[:3]}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(ok)}/{len(ok)} passed')
