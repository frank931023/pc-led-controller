"""3D room: tracked points (sliders set the yellow dot / mouth), the Tracked point editor, order rules,
and live mode's red glow + Home this cart (real MCC in simulation, no Pis)."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
PORT = 5099
MCC = f'http://127.0.0.1:{PORT}'
results = []
def check(c, t): results.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)

data = tempfile.mkdtemp()
# the real survey with the HAT mouth pinned at 15 cm: the checks below do not follow the rig's numbers
_raw = json.load(open(os.path.join(MCC_DIR, 'mcc', 'rig_survey.json'), encoding='utf-8'))
_raw['carts']['hat']['tracked_point']['distance'] = {'value': 15, 'basis': "from the user: the mouth is not at the turntable's edge"}
json.dump(_raw, open(os.path.join(data, 'rig_survey.json'), 'w', encoding='utf-8'), ensure_ascii=False)
env = {**os.environ, 'SURVEY_FILE': os.path.join(data, 'rig_survey.json'), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', f'import app; app.app.run(port={PORT}, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)

def post(path, body):
    req = urllib.request.Request(MCC + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=5))

def val(page, aid): return page.inner_text(f'.ctl[data-id="{aid}"] .val')
def limtext(page, aid): return page.locator(f'.lline[data-axis="{aid}"]').evaluate('e => e.textContent.replace(e.querySelector(".lname").textContent, "").trim()')
def card_open(page, cart): return page.locator(f'.card[data-cart="{cart}"]').evaluate('e => e.open')
def open_card(page, cart):
    if not card_open(page, cart): page.click(f'.card[data-cart="{cart}"] > summary')
def tab(page, name): page.click(f'#panel [role=tab][data-tab="{name}"]')
def set_slider(page, aid, v, event='input'):
    page.evaluate("""([id, v, ev]) => { const el = document.querySelector(`.ctl[data-id="${id}"] input[type=range]`);
      el.value = v; el.dispatchEvent(new Event('input')); if (ev === 'change') el.dispatchEvent(new Event('change')); }""",
                  [aid, v, event])
def slider(page, aid): return page.locator(f'.ctl[data-id="{aid}"] input[type=range]').evaluate('e => [+e.min, +e.max, +e.value]')
def dialog(page): return page.locator('.ov.on .bx')
def typed(page, cart, key, v):
    page.fill(f'.card[data-cart="{cart}"] .tpe input[data-k="{key}"]', str(v))
def now(page, cart): return page.inner_text(f'.card[data-cart="{cart}"] .tpnow')
def alerts(page): return page.locator('.cart-alert').evaluate_all('es => es.filter((e) => e.style.display !== "none").length')

try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/room/axes', timeout=3); break
        except Exception: time.sleep(0.5)
    with sync_playwright() as p:
        b = p.chromium.launch(args=['--use-gl=swiftshader', '--enable-unsafe-swiftshader'])
        page = b.new_page(viewport={'width': 1600, 'height': 950})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: m.type == 'error' and errors.append(m.text))
        page.goto(MCC + '/room?mode=setup')
        page.wait_for_selector('.card[data-cart="hat"]', timeout=20000)
        tab(page, 'carts')
        for c in ('frontCeiling', 'hat'):
            open_card(page, c)

        # ── the sliders set the yellow dot: Home y 452, the dot 20 cm towards the elevator wall at 0° ──
        pos = page.inner_text('.card[data-cart="frontCeiling"] .blk .cref')
        check('Sliders set: Yellow dot on the mic ring' in pos, f'position says what the sliders set: {pos!r}')
        check(val(page, 'frontCeiling.y') == '472 cm' and val(page, 'frontCeiling.x') == '32 cm',
              f'0° faces the elevator wall: dot y = 452 + 20, x = 32: {val(page, "frontCeiling.y")} / {val(page, "frontCeiling.x")}')
        check(slider(page, 'frontCeiling.y')[:2] == [75, 472], f'y range moved with the dot: {slider(page, "frontCeiling.y")}')
        check(limtext(page, 'frontCeiling.y').startswith('75 – 472 cm at 0.0°') and 'Home 472 cm' in limtext(page, 'frontCeiling.y'),
              f'limits at the angle: {limtext(page, "frontCeiling.y")!r}')
        set_slider(page, 'frontCeiling.rot', 90)
        check(val(page, 'frontCeiling.y') == '452 cm' and val(page, 'frontCeiling.x') == '52 cm',
              f'90°: dot towards the right wall: y {val(page, "frontCeiling.y")}, x {val(page, "frontCeiling.x")}')
        check(slider(page, 'frontCeiling.x')[:2] == [52, 325], f'x range at 90°: {slider(page, "frontCeiling.x")}')
        check(limtext(page, 'frontCeiling.x').startswith('52 – 325 cm at 90.0°'), f'limits follow: {limtext(page, "frontCeiling.x")!r}')
        check('(52, 452, 71) cm' in now(page, 'frontCeiling'), f'editor: where the dot is: {now(page, "frontCeiling")!r}')
        set_slider(page, 'frontCeiling.x', 100)                  # the dot to 100: the centre to 80
        check(val(page, 'frontCeiling.x') == '100 cm', 'the slider sets the dot')
        set_slider(page, 'frontCeiling.rot', 0)
        check(val(page, 'frontCeiling.x') == '80 cm', f'turning back moves the dot, not the cart: {val(page, "frontCeiling.x")}')
        snap = page.evaluate("() => fetch('/api/room/setups').then((r) => r.json())")
        # HAT: mouth 15 cm in front, 73 cm above the platform; at 0° it faces the elevator wall
        check(val(page, 'hat.y') == '120 cm' and val(page, 'hat.z') == '120 cm',
              f'HAT mouth: y 105 + 15, z 47 + 73: {val(page, "hat.y")} / {val(page, "hat.z")}')

        # ── Tracked point editor: live in the view, saved after a confirmation ──
        editor = page.inner_text('.card[data-cart="hat"] .tpe')
        check('x = centre + d·sin(h)' in editor and 'h = 180° − angle' in editor and 'From the centre' in editor and 'Above the centre' in editor
              and 'Rotation radius' not in editor, f'formula and fields (the rotation radius is in Settings): {editor[:200]!r}')
        check(page.locator('.card[data-cart="hat"] .tpe [data-a=save]').is_disabled(), 'nothing to save yet')
        typed(page, 'hat', 'tracked_point.distance', 25)
        check(val(page, 'hat.y') == '130 cm', f'distance 25: the mouth y follows at once: {val(page, "hat.y")}')
        check('(311, 130, 120) cm' in now(page, 'hat'), f'now line: {now(page, "hat")!r}')
        page.click('.card[data-cart="hat"] .tpe [data-a=undo]')
        check(val(page, 'hat.y') == '120 cm' and page.input_value('.card[data-cart="hat"] .tpe input[data-k="tracked_point.distance"]') == '15',
              'undo goes back to what is saved')
        typed(page, 'hat', 'tracked_point.distance', 600)
        check(page.locator('.card[data-cart="hat"] .tpe input.bad').count() == 1 and val(page, 'hat.y') == '120 cm',
              'out of range: marked, not drawn')
        typed(page, 'hat', 'tracked_point.distance', 12)
        typed(page, 'hat', 'tracked_point.above', 60)
        page.click('.card[data-cart="hat"] .tpe [data-a=save]')
        box = dialog(page).inner_text()
        check('From the centre' in box and '15 cm → 12 cm' in box and '73 cm → 60 cm' in box and 'mcc/rig_survey.json' in box,
              f'save dialog lists the changes: {box!r}')
        page.screenshot(path=os.path.join(OUT, 'tracked_save.png'))
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_function("() => document.querySelector('.card[data-cart=\"hat\"] .tpe [data-a=save]').disabled", timeout=5000)
        saved = json.load(open(os.path.join(data, 'rig_survey.json'), encoding='utf-8'))
        tp = saved['carts']['hat']['tracked_point']
        check(tp['distance']['value'] == 12 and tp['above']['value'] == 60 and 'estimated' not in tp['above'],
              f'written to the survey file, no longer estimated: {tp}')
        check('estimated' not in page.inner_text('.card[data-cart="hat"] .tpe'), 'the editor drops the estimated mark')
        page.reload()
        page.wait_for_selector('.card[data-cart="hat"] .tpe', timeout=20000)
        check(page.input_value('.card[data-cart="hat"] .tpe input[data-k="tracked_point.distance"]') == '12'
              and val(page, 'hat.y') == '117 cm' and val(page, 'hat.z') == '107 cm', 'kept after a reload')
        # put the user's numbers back
        typed(page, 'hat', 'tracked_point.distance', 15)
        typed(page, 'hat', 'tracked_point.above', 73)
        page.click('.card[data-cart="hat"] .tpe [data-a=save]')
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_timeout(400)

        # ── order: Front ceiling Y >= Rear ceiling Y + 35 (the reference points); nothing between a ceiling cart and the HAT ──
        set_slider(page, 'frontCeiling.y', 180)                  # dot 180: centre 160 (0° faces the elevator wall)
        set_slider(page, 'rearCeiling.y', 300)                   # dot 300: centre 280 > 160 - 35
        rc_y = page.evaluate("() => document.querySelector('.ctl[data-id=\"rearCeiling.y\"] input[type=range]').value")
        check(float(rc_y) == 145, f'rear ceiling stops 35 cm short of the front ceiling cart (centre 160 - 35, dot + 20): {rc_y}')
        check(page.locator('.toast', has_text='stops here').count() >= 1, 'a toast says why')
        set_slider(page, 'frontCeiling.y', 80)                   # centre 60 < rear ceiling 125 + 35
        check(val(page, 'frontCeiling.y') == '180 cm', f'front ceiling stops 35 cm past the rear ceiling: {val(page, "frontCeiling.y")}')
        set_slider(page, 'hat.y', 300)                           # mouth 300: centre 285, past both ceiling carts
        check(val(page, 'hat.y') == '300 cm', f'the HAT passes a ceiling cart: {val(page, "hat.y")}')
        set_slider(page, 'rearCeiling.y', 20)
        set_slider(page, 'hat.y', 90)
        page.screenshot(path=os.path.join(OUT, 'tracked_setup.png'))

        # ── live, simulated, nothing homed: every cart glows red ──
        post('/api/room/simulation', {'on': True, 'mode': 'auto', 'speed': 100})
        page.click('#modesw [data-mode="live"]')
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_selector('#livestatus .lvbanner.sim', timeout=10000)
        page.wait_for_selector('#livecarts .lvcarts.bad', timeout=10000)
        check(alerts(page) == 7, f'7 red tags: {alerts(page)}')
        check('7 carts: position unknown' in page.inner_text('#livecarts'), page.inner_text('#livecarts'))
        check(page.locator('.card.unknown').count() == 7 and page.locator('.card .chome.urgent:visible').count() == 7,
              'every card flagged, Home stands out')
        check(page.locator('.ctl[data-id="hat.y"]').evaluate('e => e.classList.contains("locked")')
              and page.locator('.ctl[data-id="hat.y"] input[type=range]').is_disabled(), 'simulation: not homed = locked')
        page.screenshot(path=os.path.join(OUT, 'live_unknown.png'))
        page.click('#livecarts [data-cart="frontCeiling"]')
        page.click('.card[data-cart="frontCeiling"] .chome')
        box = dialog(page).inner_text()
        check('Home Front ceiling cart?' in box and 'SXH' in box and 'SYH' in box and 'Simulation: nothing is sent' in box,
              f'home dialog lists the commands: {box!r}')
        check(card_open(page, 'frontCeiling'), 'the Home button does not fold the card')
        page.screenshot(path=os.path.join(OUT, 'live_home_dialog.png'))
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_function("() => !document.querySelector('.card[data-cart=\"frontCeiling\"]').classList.contains('unknown')", timeout=15000)
        check(alerts(page) == 6 and '6 carts' in page.inner_text('#livecarts'), f'homed: glow gone: {alerts(page)}')
        check(not page.locator('.ctl[data-id="frontCeiling.y"] input[type=range]').is_disabled(), 'homed: unlocked')
        # moving the front ceiling cart along y: the rear ceiling's place is not known -> refused before asking
        set_slider(page, 'frontCeiling.y', 300, 'change')
        page.wait_for_selector('.ov.on .bx h3.bad', timeout=5000)
        box = dialog(page).inner_text()
        check('not possible now' in box and 'Rear ceiling cart: X, Y, Z, Rotation not known' in box, f'refusal says why: {box!r}')
        page.screenshot(path=os.path.join(OUT, 'live_refused.png'))
        dialog(page).locator('[data-a="ok"]').click()
        page.wait_for_timeout(300)
        check(val(page, 'frontCeiling.y') == '472 cm', f'the slider goes back: {val(page, "frontCeiling.y")}')
        # home the rest, then a move asks with the dot's coordinates
        for c in ('hat', 'rearCeiling', 'frontTable', 'rearTable', 'cameraLift', 'dixie'):
            page.click(f'.card[data-cart="{c}"] .chome')
            dialog(page).locator('[data-a="yes"]').click()
            page.wait_for_function("() => !document.querySelector('.card .chome:disabled') && !document.querySelector('.ov.on')", timeout=20000)
            page.wait_for_timeout(2500)
        left = page.locator('.card.unknown').evaluate_all('es => es.map((e) => e.dataset.cart)')
        check(left == ['dixie', 'cameraLift'], f'after Home: unknown left {left} (Dixie camera: top / bottom; camera elevator: no home switch)')
        flags = page.locator('.card.unknown .cflag.unknown').all_inner_texts()
        check(flags == ['⚠ Position unknown: move it once'] * 2 and page.locator('.card .chome.urgent').count() == 0,
              f'nothing to home: the flag says move it once, Home is not urgent: {flags}')
        tip = page.locator('.card[data-cart="cameraLift"] .cflag.unknown').get_attribute('title')
        check('known after its first move' in tip, f'tooltip: {tip!r}')
        open_card(page, 'dixie')
        page.click('.ctl[data-id="dixie.camera"] [data-option="top"]')     # alone: the elevator is still not known
        page.wait_for_selector('.ov.on .bx h3.bad', timeout=5000)
        box = dialog(page).inner_text()
        check('Camera lift cart: Height not known' in box, f'one of the two alone is refused: {box!r}')
        dialog(page).locator('[data-a="ok"]').click()
        post('/api/room/apply', {'name': 'move once', 'axes': {'dixie.camera': 'top', 'cameraLift.z': 60}})
        page.wait_for_function("() => !document.querySelector('.card.unknown')", timeout=20000)
        check(alerts(page) == 0, f'both set by one Apply: nothing glows: {alerts(page)}')
        set_slider(page, 'frontCeiling.y', 300, 'change')
        box = dialog(page).inner_text()
        check('Yellow dot on the mic ring: 300 cm from the Dixie wall' in box and 'centre of the microphone ring at 280 cm' in box,
              f'move dialog names the dot and the centre: {box!r}')
        check('SYMA' in box, 'firmware command shown')
        dialog(page).locator('[data-a="no"]').click()
        page.wait_for_timeout(300)
        set_slider(page, 'frontCeiling.y', 70, 'change')         # the centre to 90: behind the HAT (105), still ahead of the rear ceiling
        page.wait_for_selector('.ov.on .bx', timeout=5000)
        box = dialog(page).inner_text()
        check(page.locator('.ov.on .bx h3.bad').count() == 0 and 'Move this axis?' in box and 'Front ceiling ≥' not in box,
              f'no order rule between a ceiling cart and the HAT: it only asks: {box[:120]!r}')
        dialog(page).locator('[data-a="no"]').click()
        status = page.inner_text('#livestatus')
        check('Live · Simulation' in status, f'banner: {status[:80]!r}')
        page.screenshot(path=os.path.join(OUT, 'live_known.png'))
        tab(page, 'setups')
        page.select_option('#mb-apply-pick', 'teams-v5-10')
        page.click('#mb-apply')
        page.wait_for_selector('.ov.on .bx', timeout=5000)
        box = dialog(page).inner_text()
        check('cannot be applied now' in box and 'HAT' in box, f'setup that breaks the order: refused before asking: {box[:300]!r}')
        dialog(page).locator('.acts button').first.click()
        real = [e for e in errors if not e.startswith('Failed to load resource: the server responded with a status of 40')]
        check(not real, f'no page errors (the refused checks answer 400 / 409 on purpose): {real}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(results)}/{len(results)}')
