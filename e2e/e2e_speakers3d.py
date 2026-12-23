"""3D room, Camera lift cart card: the Speakers block (the Devices page's speaker buttons). Setup mode moves the view, live mode (simulated) asks then moves."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
MCC = 'http://127.0.0.1:5097'
results = []
def check(c, t): results.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)

data = tempfile.mkdtemp()
env = {**os.environ, 'SURVEY_FILE': __import__('shutil').copyfile(os.path.join(MCC_DIR, 'mcc', 'rig_survey.json'), os.path.join(data, 'rig_survey.json')), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5097, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)

def get(path): return json.load(urllib.request.urlopen(MCC + path, timeout=5))
def post(path, body):
    req = urllib.request.Request(MCC + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=5))

CARD = '.card[data-cart="cameraLift"]'
def val(page, aid): return page.inner_text(f'.ctl[data-id="{aid}"] .val')
def dialog(page): return page.locator('.ov.on .bx')
def btn(page, n): return page.locator(f'{CARD} .spkgrid button[data-n="{n}"]')
def set_height(page, v):
    page.fill(f'{CARD} .spkh input', str(v))
    page.click(f'{CARD} .spkgo')


def move_once():
    """The two axes Home cannot tell (the camera elevator has no home switch, the Dixie camera may stop
    between its switches) become known by moving them once: one Apply sets both (simulated)."""
    post('/api/room/apply', {'name': 'move once', 'axes': {'dixie.camera': 'top', 'cameraLift.z': 60}})
    for _ in range(300):
        job = json.load(urllib.request.urlopen(MCC + '/api/room/live', timeout=5))['job']
        if job and job['state'] not in ('running', 'aborting'): return job['state']
        time.sleep(0.1)

def home_cart(cart):
    """Home one cart (simulated) and wait until its job is over: nothing moves before that."""
    post(f'/api/room/carts/{cart}/home', {})
    for _ in range(300):
        job = json.load(urllib.request.urlopen(MCC + '/api/room/live', timeout=5))['job']
        if job and job['state'] not in ('running', 'aborting'): return job['state']
        time.sleep(0.1)

try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/room/axes', timeout=3); break
        except Exception: time.sleep(0.5)
    api = get('/api/pi/pi-01/speakers')
    check(api['status'] == 'success', f"the Devices page's plans for pi-01: {api.get('error')}")
    # expected values from the rig as measured (mcc/rig_survey.json), as mcc/speakers.py computes them
    LIFT = api['lift']
    OFF = get('/api/room/survey')['survey']['carts']['cameraLift']['offsets']
    PITCHES = [OFF[k]['value'] for k in ('pitch_12_34', 'pitch_34_56', 'pitch_56_78')]
    SH = OFF['speaker_height']['value']
    EST = [OFF[k]['estimated'] for k in ('speaker_height', 'pitch_12_34', 'pitch_34_56', 'pitch_56_78')]
    def rows_for(h):
        centres = [h / 2]
        for g in reversed(PITCHES): centres.append(centres[-1] + g)
        return [round(c, 2) for c in reversed(centres)]
    def height(n, target, h=SH):
        above = rows_for(h)[(n - 1) // 2]
        return LIFT['offset'] + LIFT['slope'] * round((target - above - LIFT['offset']) / LIFT['slope'])
    def reach(n, h=SH):
        above = rows_for(h)[(n - 1) // 2]
        return [round(LIFT['offset'] + LIFT['slope'] * e + above, 1) for e in LIFT['esp']]
    cm = lambda v: f'{round(v, 1):g} cm'
    ROWS = rows_for(SH)
    print('  rows', ROWS, 'bottom to bottom', PITCHES, 'speaker height', SH)
    with sync_playwright() as p:
        b = p.chromium.launch(args=['--use-gl=swiftshader', '--enable-unsafe-swiftshader'])
        page = b.new_page(viewport={'width': 1600, 'height': 950})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(MCC + '/room?mode=setup')
        page.wait_for_selector(CARD, state='attached', timeout=15000)
        page.evaluate("localStorage.setItem('mccUnits', 'cm')")
        page.click(f'{CARD} > summary')
        page.wait_for_selector(f'{CARD} .spkgrid button', timeout=10000)

        heads = page.locator(f'{CARD} .blk > h3').all_inner_texts()
        check([h.lower() for h in heads] == ['position', 'speakers', 'mechanism', 'limits'], f'blocks: {heads}')
        check(page.input_value(f'{CARD} .spkh input') == '130', 'the height starts at the device default (130 cm)')
        nums = page.locator(f'{CARD} .spkgrid button b').all_inner_texts()
        check(nums == [str(n) for n in range(1, 9)], f'8 buttons, 1 = top left: {nums}')
        smalls = page.locator(f'{CARD} .spkgrid button small').all_inner_texts()
        check(smalls == [], f'a button in reach shows only its number: {smalls}')
        tips = [btn(page, n).get_attribute('title') for n in range(1, 9)]
        want = [cm(height(n, 130)) for n in range(1, 9)]
        check(all(f'Height (the bottom of speakers 7 and 8) goes to {w}' in t for t, w in zip(tips, want, strict=False)), f'the tooltip says where Height goes: {tips[:2]}')
        head = page.inner_text(f'{CARD} .spkt')
        check('Speaker centre above the floor' in head and 'Settings' in head, f'the input says what it is: {head!r}')
        note = page.inner_text(f'{CARD} .spk')
        lo, hi = api['common_reach_cm']
        check(f'All 8 reach {lo:g} – {hi:g} cm' in note, 'common reach as on the Devices page')
        check(f'Speaker height {SH:g} cm · bottom to bottom {PITCHES[0]:g} cm / {PITCHES[1]:g} cm / {PITCHES[2]:g} cm' in note
              and ('estimated' in note) == any(EST), f'the rows, estimated only when they are: {note!r}')

        # Setup mode: the view goes there
        btn(page, 3).click()
        page.wait_for_timeout(200)
        check(val(page, 'cameraLift.z') == cm(height(3, 130)), f"speaker 3 at 130: Height {cm(height(3, 130))} ({val(page, 'cameraLift.z')})")
        check(page.locator('.ctl[data-id="cameraLift.cameras"] button.on').text_content() == 'left', 'speaker 3: left column in the middle')
        check(dialog(page).count() == 0, 'setup mode asks nothing')
        btn(page, 8).click()
        page.wait_for_timeout(200)
        check(page.locator('.ctl[data-id="cameraLift.cameras"] button.on').text_content() == 'right', 'speaker 8: right column')
        check(page.inner_text(f'{CARD} [data-sum="cameraLift.z"]').startswith(f'{round(height(8, 130), 1):g}'), 'the closed summary follows')

        # Another height; out of reach -> disabled with its reach
        set_height(page, 140)
        page.wait_for_function(f"() => document.querySelector('{CARD} .spkgrid button[data-n=\"8\"]').disabled", timeout=5000)
        r8 = reach(8)
        check(btn(page, 8).is_disabled() and f'{r8[0]:g} – {r8[1]:g} cm' in btn(page, 8).inner_text(), f'140 cm: speaker 8 out of reach ({btn(page, 8).inner_text()!r})')
        check(not btn(page, 1).is_disabled(), 'speaker 1 reaches 140')
        btn(page, 1).click()
        page.wait_for_timeout(200)
        check(val(page, 'cameraLift.z') == cm(height(1, 140)), f'speaker 1 at 140: Height {cm(height(1, 140))} ({val(page, "cameraLift.z")})')
        set_height(page, '')
        page.wait_for_timeout(300)
        check(page.input_value(f'{CARD} .spkh input') == '130', 'empty: back to the default')
        set_height(page, 500)
        page.wait_for_function(f"() => document.querySelector('{CARD} .spk .note')?.textContent.includes('height_cm')", timeout=5000)
        check('between 0 and 400' in page.inner_text(f'{CARD} .spk'), 'a typo height is refused and says why')
        set_height(page, 130)
        page.wait_for_selector(f'{CARD} .spkgrid button', timeout=5000)

        # Units: m
        page.click('#vb-units [data-units="m"]')
        page.wait_for_timeout(300)
        check(page.input_value(f'{CARD} .spkh input') == '1.3' and page.inner_text(f'{CARD} .spkh').split()[-2] == 'm', 'units m: the input is in m')
        check(f'goes to {height(1, 130) / 100:.2f} m' in btn(page, 1).get_attribute('title'), f"units m: tooltips in m ({btn(page, 1).get_attribute('title')!r})")
        page.click('#vb-units [data-units="cm"]')
        page.wait_for_timeout(300)

        # Settings: the cart's Settings, opened at its Speakers section
        page.click(f'{CARD} .spkset')
        page.wait_for_selector('.ov.on .bx.wide svg.spkdia', timeout=5000)
        box = dialog(page)
        sec = box.locator('[data-sec="speakers"]')
        check(box.locator('h3').inner_text() == 'Camera lift cart · Settings', 'the Speakers Settings is the cart Settings')
        nums = sec.locator('svg .num').all_text_contents()
        check(nums == [str(n) for n in range(1, 9)], f'the drawing numbers the speakers as the buttons: {nums}')
        svg = sec.locator('svg').text_content()
        check(all(t in svg for t in ('Height', '26 cm – 125 cm', 'display 82 – 182', 'Speaker height', '1-2 → 3-4', '5-6 → 7-8', f'{PITCHES[0]:g} cm', f'{ROWS[0]:g} cm')), f'the drawing labels Height, the speaker height, the rows bottom to bottom: {svg!r}')
        ins = {i.get_attribute('data-k'): i.input_value() for i in sec.locator('input[data-k]').all()}
        check(ins == {'offsets.speaker_height': f'{SH:g}', 'offsets.pitch_12_34': f'{PITCHES[0]:g}', 'offsets.pitch_34_56': f'{PITCHES[1]:g}', 'offsets.pitch_56_78': f'{PITCHES[2]:g}'}, f'the numbers: {ins}')
        labels = [t.strip() for t in sec.locator('label.spkf > span').all_inner_texts()]
        check(labels[1:] == ['Bottom of 1-2 to bottom of 3-4', 'Bottom of 3-4 to bottom of 5-6', 'Bottom of 5-6 to bottom of 7-8'], f'asked as measured: {labels}')
        text = sec.inner_text()
        centres = lambda rows: ' · '.join(f'{k}: {v:g} cm' for k, v in zip(('1-2', '3-4', '5-6', '7-8'), rows, strict=False))
        check(centres(ROWS) in text, f'the rows centres: {centres(ROWS)}')
        check("from 26 cm (the lift's display shows 82) to 125 cm (display 182)" in text, f'what Height is, with the lift display: {text!r}')
        check(f'Speaker 1 to 130 cm: Height 130 cm − {ROWS[0]:g} cm = {130 - ROWS[0]:g} cm' in text, 'a worked example')
        check(sec.locator('.est').count() == sum(EST), f'estimated marks only on estimates ({sum(EST)})')
        page.screenshot(path=os.path.join(OUT, 'speaker_settings.png'))
        h = sec.locator('input[data-k="offsets.speaker_height"]')
        h.fill('0')
        check('bad' in h.get_attribute('class'), 'speaker height 0: marked')
        box.locator('[data-a="yes"]').click()
        check('Fix the numbers' in box.locator('.err').inner_text(), 'Save refuses while a number is wrong')
        h.fill('14')
        page.wait_for_timeout(100)
        check(centres(rows_for(14)) in sec.inner_text(), f'typing redraws the numbers: {centres(rows_for(14))}')
        p12 = sec.locator('input[data-k="offsets.pitch_12_34"]')
        p12.fill('13')                                    # closer than a 14 cm speaker: the rows overlap
        page.wait_for_timeout(100)
        check('overlap' in (p12.get_attribute('class') or ''), 'bottom to bottom less than the speaker height: marked red')
        box.locator('[data-a="yes"]').click()
        check('Fix the numbers' in box.locator('.err').inner_text(), 'Save refuses overlapping rows')
        h.fill('12')
        page.wait_for_timeout(100)
        check('overlap' not in (p12.get_attribute('class') or ''), 'a smaller speaker fits: no longer red')
        page.keyboard.press('Escape')
        page.wait_for_timeout(200)
        check(dialog(page).count() == 0 and get('/api/room/survey')['survey']['carts']['cameraLift']['offsets']['speaker_height']['value'] == SH, 'Escape: nothing saved')
        page.click(f'{CARD} .spkset')
        page.wait_for_selector('.ov.on .bx.wide', timeout=5000)
        dialog(page).locator('input[data-k="offsets.speaker_height"]').fill('14')
        with page.expect_navigation(timeout=10000):
            dialog(page).locator('[data-a="yes"]').click()
        off = get('/api/room/survey')['survey']['carts']['cameraLift']['offsets']
        check(off['speaker_height']['value'] == 14 and not off['speaker_height']['estimated'] and off['pitch_12_34']['estimated'] == EST[1] and off['pitch_12_34']['value'] == PITCHES[0], f'saved: 14 cm, a measurement; the rows unchanged: {off}')
        saved = json.load(open(os.path.join(data, 'rig_survey.json'), encoding='utf-8'))
        sh = saved['carts']['cameraLift']['offsets']['speaker_height']
        check(sh['value'] == 14 and sh['label'] == 'Speaker height' and 'estimated' not in sh, f'written to DATA_DIR/rig_survey.json, label kept: {sh}')
        page.wait_for_selector(CARD, state='attached', timeout=15000)
        if page.locator(CARD).get_attribute('open') is None:
            page.click(f'{CARD} > summary')
        h14 = cm(height(1, 130, 14))
        page.wait_for_function(f"() => document.querySelector('{CARD} .spkgrid button[data-n=\"1\"]')?.title.includes('{h14}')", timeout=10000)
        check(True, f'after the reload the buttons follow: speaker 1 to 130 cm -> Height {h14}')
        check('Speaker height 14 cm' in page.inner_text(f'{CARD} .spk'), 'the layout line follows')
        page.locator(f'{CARD} .blk:has(.spk)').scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(OUT, 'speakers3d_14.png'))

        # Live mode, simulated: asks first, then the simulated rig moves
        post('/api/room/simulation', {'on': True, 'mode': 'auto', 'speed': 100})
        page.click('#modesw [data-mode="live"]')
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_selector('#livestatus .lvbanner.sim', timeout=10000)
        for c in ('frontCeiling', 'rearCeiling', 'hat', 'frontTable', 'rearTable', 'dixie', 'cameraLift'):
            home_cart(c)                         # nothing moves until every cart is known
        check(move_once() == 'done', 'every axis known')
        page.wait_for_timeout(2500)
        page.wait_for_timeout(600)
        btn(page, 5).click()
        page.wait_for_selector('.ov.on .bx', timeout=5000)
        box = dialog(page).inner_text()
        check('Speaker 5 centre to 130 cm above the floor' in box, f'live: the dialog names the speaker: {box[:200]!r}')
        h5 = height(5, 130, 14)
        check('Camera lift cart — Height' in box and f'→ {cm(h5)}' in box, f'live: Height target listed ({cm(h5)}): {box!r}')
        check('Cameras in the middle' in box and '→ left' in box, f'live: column listed: {box!r}')
        dialog(page).locator('[data-a="no"]').click()
        page.wait_for_timeout(300)
        check(dialog(page).count() == 0 and get('/api/room/live')['axes']['cameraLift.z']['value'] != round(h5, 2), 'cancel: nothing moves')
        btn(page, 5).click()
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_function(f"() => document.querySelector('.ctl[data-id=\"cameraLift.z\"] .val').textContent === '{cm(h5)}'", timeout=20000)
        page.wait_for_function("() => document.querySelector('.ctl[data-id=\"cameraLift.cameras\"] button.on')?.textContent === 'left'", timeout=20000)
        live = get('/api/room/live')['axes']
        check(abs(live['cameraLift.z']['value'] - h5) < 0.005 and live['cameraLift.cameras']['value'] == 'left', f"the simulated rig is there: {live['cameraLift.z']['value']}, {live['cameraLift.cameras']['value']}")
        page.locator(f'{CARD} .blk:has(.spk)').scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(OUT, 'speakers3d.png'))
        check(not errors, f'no page errors: {errors}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(results)}/{len(results)}')
