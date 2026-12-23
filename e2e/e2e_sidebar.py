"""3D room side panel: tabs (Carts / Setups / Overlays), one folding card per cart from rig_survey.json, distances in cm / m, choices, setups, live (simulation)."""
import json, os, re, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
MCC = 'http://127.0.0.1:5098'
results = []
def check(c, t): results.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)

data = tempfile.mkdtemp()
# the real survey, with the Front table's Y marked estimated again: the page's "estimated" paths stay tested
_raw = json.load(open(os.path.join(MCC_DIR, 'mcc', 'rig_survey.json'), encoding='utf-8'))
_raw['carts']['frontTable']['axes']['y']['points'][0]['estimated'] = True
_raw['carts']['hat']['tracked_point']['distance'] = {'value': 15, 'basis': 'pinned for the test'}
json.dump(_raw, open(os.path.join(data, 'rig_survey.json'), 'w', encoding='utf-8'), ensure_ascii=False)
env = {**os.environ, 'SURVEY_FILE': os.path.join(data, 'rig_survey.json'), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5098, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)

def post(path, body):
    req = urllib.request.Request(MCC + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=5))

def home_cart(cart):
    """Home one cart (simulated) and wait until its job is over: nothing moves before that."""
    post(f'/api/room/carts/{cart}/home', {})
    for _ in range(300):
        job = json.load(urllib.request.urlopen(MCC + '/api/room/live', timeout=5))['job']
        if job and job['state'] not in ('running', 'aborting'): return job['state']
        time.sleep(0.1)

def move_once():
    """The two axes Home cannot tell (the camera elevator has no home switch, the Dixie camera may stop
    between its switches) become known by moving them once: one Apply sets both (simulated)."""
    post('/api/room/apply', {'name': 'move once', 'axes': {'dixie.camera': 'top', 'cameraLift.z': 60}})
    for _ in range(300):
        job = json.load(urllib.request.urlopen(MCC + '/api/room/live', timeout=5))['job']
        if job and job['state'] not in ('running', 'aborting'): return job['state']
        time.sleep(0.1)

def val(page, aid): return page.inner_text(f'.ctl[data-id="{aid}"] .val')
def limtext(page, aid): return page.locator(f'.lline[data-axis="{aid}"]').evaluate('e => e.textContent.replace(e.querySelector(".lname").textContent, "").trim()')
def summ(page, cart): return page.locator(f'.card[data-cart="{cart}"] .csum').evaluate('e => e.textContent.replace(/\\s+/g, " ").trim()')
def card_open(page, cart): return page.locator(f'.card[data-cart="{cart}"]').evaluate('e => e.open')
def open_card(page, cart):
    if not card_open(page, cart): page.click(f'.card[data-cart="{cart}"] > summary')
def tab(page, name): page.click(f'#panel [role=tab][data-tab="{name}"]')
def set_slider(page, aid, v, event='input'):
    page.evaluate("""([id, v, ev]) => { const el = document.querySelector(`.ctl[data-id="${id}"] input[type=range]`);
      el.value = v; el.dispatchEvent(new Event('input')); if (ev === 'change') el.dispatchEvent(new Event('change')); }""",
                  [aid, v, event])
def dialog(page): return page.locator('.ov.on .bx')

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
        page.wait_for_selector('.card', timeout=20000)

        # ── structure: mode on top, three tabs, View at the bottom ──
        tabs = page.locator('#panel [role=tab]').all_inner_texts()
        check(tabs == ['Carts', 'Setups', 'Overlays'], f'three tabs: {tabs}')
        check(page.locator('#panel [role=tab].on').inner_text() == 'Carts', 'Carts is the first tab')
        check(page.locator('#panel .phead #modesw').count() == 1 and page.locator('#panel .phead #livestatus').count() == 1,
              'mode switch and status in the head')
        check(page.locator('#panel .pfoot [data-view]').all_inner_texts() == ['Iso', 'Top', 'Front', 'Side'], 'View buttons at the bottom')
        check(not page.locator('#modebar').is_visible() and not page.locator('#overlays').is_visible(), 'other tabs hidden')

        # ── one card per cart, in rig_survey.json's order, closed ──
        titles = page.locator('.card .ctitle').all_inner_texts()
        check(titles == ['Front ceiling cart', 'Rear ceiling cart', 'HAT cart', 'Front table cart',
              'Rear table cart', 'Dixie cart', 'Camera lift cart'], f'7 cards in the survey order: {titles}')
        check(page.locator('.card[data-cart="hat"] .cdev').inner_text() == 'pi-05', 'device shown')
        check(page.locator('.card[open]').count() == 0, 'all closed at first')
        check(summ(page, 'hat') == 'X 311 cm Y 120 cm Z 120 cm Rotation 0.0°', f'closed HAT: one line of values: {summ(page, "hat")!r}')
        check(summ(page, 'dixie') == 'Camera top', f'closed Dixie: {summ(page, "dixie")!r}')
        check(page.locator('.card[data-cart="hat"] .cflag.stop').is_visible(), 'HAT at Home (30 cm from the right wall): "no rotation here" on the closed card')
        check(not page.locator('.card[data-cart="frontCeiling"] .cflag.stop').is_visible(), 'front ceiling at Home may turn')
        est = page.locator('.card .cflag.est').evaluate_all('es => es.map((e) => e.closest(".card").dataset.cart)')
        check(est == ['frontTable'], f'"estimated" on the carts with estimated axes: {est}')
        open_card(page, 'hat')
        blocks = page.locator('.card[data-cart="hat"] .blk > h3').all_inner_texts()
        check([b.title() for b in blocks] == ['Position', 'Tracked Point', 'Limits'], f'HAT open: Position, Tracked point, Limits (no two-position mechanism): {blocks}')
        check(not page.locator('.card[data-cart="hat"] .csum').is_visible(), 'open: the summary line is hidden')
        open_card(page, 'frontTable')
        blocks = page.locator('.card[data-cart="frontTable"] .blk > h3').all_inner_texts()
        check([b.title() for b in blocks] == ['Position', 'Mechanism', 'Limits'], f'table open: three blocks: {blocks}')
        check(page.locator('.card[data-cart="frontTable"] .blk:nth-of-type(2) .ctl').evaluate_all('es => es.map((e) => e.dataset.id)')
              == ['frontTable.table'], 'the fold choice is under Mechanism')
        open_card(page, 'dixie')
        dixie_pos = page.inner_text('.card[data-cart="dixie"] .blk:nth-of-type(1)')
        check('Fixed: x 170.5 cm from the left wall · y 45 cm from the Dixie wall' in dixie_pos, f'Dixie: fixed position: {dixie_pos!r}')
        page.reload()
        page.wait_for_selector('.card', timeout=20000)
        check(sorted(page.locator('.card[open]').evaluate_all('es => es.map((e) => e.dataset.cart)')) == ['dixie', 'frontTable', 'hat'],
              'open cards are remembered')
        for c in ('frontCeiling', 'rearCeiling', 'rearTable', 'cameraLift'): open_card(page, c)
        names = page.locator('.ctl[data-id^="hat."] .name').all_inner_texts()
        check(names == ['X from the left wall', 'Y from the Dixie wall', 'Z above the floor', 'Rotation'], f'HAT axes: {names}')
        check(page.locator('.ctl').count() == 21, f'21 controls: {page.locator(".ctl").count()}')
        panel = page.inner_text('#panel')
        check(not re.search(r'\b(SXMA|SYMA|SZMA|ESP|RM|TO),', panel) and 'SXH' not in panel, 'no firmware commands in the panel')

        # ── distances ──
        check(val(page, 'frontCeiling.x') == '32 cm' and val(page, 'frontCeiling.y') == '472 cm', 'front ceiling at Home: the yellow dot at 32 / 452 + 20 cm (0° faces the elevator wall)')
        check(limtext(page, 'frontCeiling.x') == '32 – 305 cm at 0.0° · Home 32 cm', f'x limits: {limtext(page, "frontCeiling.x")!r}')
        check(val(page, 'hat.rot') == '0.0°' and limtext(page, 'hat.rot').startswith('-180.0° … 180.0°'), f'rotation ±180°: {limtext(page, "hat.rot")!r}')
        check(page.inner_text('.card[data-cart="rearCeiling"] .lline:has-text("Rotation radius")').endswith('20 cm'),
              'rear ceiling rotation radius 20 cm, measured')
        check(limtext(page, 'cameraLift.cameras') == 'left / right · Home right · positions estimated: 3D only',
              f'camera slider limits: {limtext(page, "cameraLift.cameras")!r}')
        rot = page.locator('.ctl[data-id="hat.rot"] input[type=range]')
        check(rot.get_attribute('min') == '-180' and rot.get_attribute('max') == '180', 'rotation slider -180 … 180')
        dixie = page.locator('.ctl[data-id^="dixie."]').evaluate_all('es => es.map((e) => e.dataset.id)')
        check(dixie == ['dixie.camera'], f'Dixie cart: only its camera, it does not move: {dixie}')
        check('estimated: 3D and simulation only' in limtext(page, 'frontTable.y'), 'estimated axis says so')
        check(limtext(page, 'rearCeiling.z') == '71 – 153 cm · Home 71 cm', f'rear ceiling 71 … 153 cm, measured: {limtext(page, "rearCeiling.z")!r}')
        rules = lambda: page.locator('.card[data-cart="hat"] .crule').evaluate_all(
            'es => es.map((e) => [e.textContent, e.classList.contains("dim")])')
        r = rules()
        check(r[0] == ['⛔ No rotation near a wall · here now: 30 cm or less from the right wall', False],
              f'HAT at Home (x 311 cm): must not turn there: {r}')
        check(r[1] == ['⛔ No rotation near camera 1', True], f'camera 1 rule dim away from it: {r}')
        set_slider(page, 'hat.x', 170)
        check([d for _, d in rules()] == [True, True, False, False] and rules()[2][0] == '⛔ Y: Front table ≥ HAT ≥ Rear table'
              and rules()[3][0] == '⛔ Never backs into a table', f'in the middle: may turn (the order and facing rules always apply; none with the ceiling carts): {rules()}')
        check(not page.locator('.card[data-cart="hat"] .cflag.stop').is_visible(), 'the card flag goes off')
        check(page.inner_text('.card[data-cart="hat"] [data-sum="hat.x"]') == '170 cm', 'the summary follows the slider')
        set_slider(page, 'hat.y', 412)                    # the mouth at the end of Y: centre 397 (it faces the elevator wall)
        check(rules()[1] == ['⛔ No rotation near camera 1 · here now: 123 cm or less from the camera elevator wall', False],
              f'end of Y: camera 1 rule lit: {rules()}')
        set_slider(page, 'hat.x', 311)
        set_slider(page, 'hat.y', 120)

        # ── typing a value: click the readout, Enter; outside its travel or an order rule: refused ──
        def type_val(aid, text, key='Enter'):
            page.click(f'.ctl[data-id="{aid}"] .val')
            box = page.locator(f'.ctl[data-id="{aid}"] .vin input')
            box.fill(text)
            box.press(key)
            page.wait_for_timeout(150)
        rng = lambda aid: float(page.input_value(f'.ctl[data-id="{aid}"] input[type=range]'))
        type_val('hat.x', '200')
        check(val(page, 'hat.x') == '200 cm' and rng('hat.x') == 200, f'typed 200: set, the slider follows: {val(page, "hat.x")}')
        check(not page.locator('.ctl[data-id="hat.x"] .vin').is_visible() and page.locator('.ctl[data-id="hat.x"] .val').is_visible(),
              'after Enter the box goes, the readout is back')
        type_val('hat.x', '999')
        check(page.locator('.ctl[data-id="hat.x"] .vin input.bad').is_visible()
              and page.locator('.toast', has_text='HAT cart — X: 30 – 311 cm').count() >= 1, 'outside its travel: refused, the range shown')
        page.locator('.ctl[data-id="hat.x"] .vin input').press('Escape')
        check(val(page, 'hat.x') == '200 cm' and page.locator('.ctl[data-id="hat.x"] .val').is_visible(), 'Esc leaves it as it was')
        type_val('hat.x', 'abc')
        check(page.locator('.toast', has_text='Type a number').count() >= 1, 'not a number: refused')
        page.locator('.ctl[data-id="hat.x"] .vin input').press('Escape')
        type_val('rearCeiling.y', '480')                  # the front ceiling at Home: centre 452
        check(rng('rearCeiling.y') == 40 and page.locator('.toast', has_text='Rear ceiling cart — Y: 40 – 437 cm (Y: Front ceiling ≥ Rear ceiling + 35 cm)').count() >= 1,
              'past the order rule: refused, the rule named')
        page.locator('.ctl[data-id="rearCeiling.y"] .vin input').press('Escape')
        type_val('hat.rot', '45')
        check(val(page, 'hat.rot') == '45.0°', f'degrees: {val(page, "hat.rot")}')
        page.click('#vb-units [data-units="m"]')
        type_val('hat.x', '1.5')
        page.click('#vb-units [data-units="cm"]')
        check(val(page, 'hat.x') == '150 cm', f'in m: 1.5 m = 150 cm (the mouth, at 45°): {val(page, "hat.x")}')
        page.click('.ctl[data-id="hat.x"] .val')
        page.locator('.ctl[data-id="hat.x"] .vin input').fill('311')
        page.click('.ctl[data-id="hat.x"] .name')
        page.wait_for_timeout(150)
        check(val(page, 'hat.x') == '311 cm', f'clicking away sets it too: {val(page, "hat.x")}')
        type_val('hat.rot', '0')
        check(page.locator('.ctl .vin:visible').count() == 0, 'no box left open')
        page.click('.ctl[data-id="hat.y"] .val')
        page.locator('.ctl[data-id="hat.y"] .vin input').fill('999')
        page.locator('.ctl[data-id="hat.y"] .vin input').press('Enter')
        page.locator('.ctl[data-id="hat.y"]').screenshot(path=os.path.join(OUT, 'typed_value.png'))
        page.locator('.ctl[data-id="hat.y"] .vin input').press('Escape')
        page.click('#vb-units [data-units="m"]')
        check(val(page, 'frontCeiling.x') == '0.32 m' and limtext(page, 'frontCeiling.x').startswith('0.32 – 3.05 m'), 'units: m')
        check(summ(page, 'frontCeiling').startswith('X 0.32 m'), 'summary in m')
        check('Room 3.41 m × 5.20 m × 2.35 m' in page.inner_text('#roomsize'), 'room size in m')
        page.click('#vb-units [data-units="cm"]')

        # ── choices ──
        on = lambda aid: page.locator(f'.ctl[data-id="{aid}"] button.on').evaluate_all('es => es.map((e) => e.textContent)')
        check(on('frontTable.table') == ['folded'] and on('dixie.camera') == ['top'], 'choices start at their first option')
        check(on('cameraLift.cameras') == ['right'], 'the camera slider starts at Home: right cameras in the middle')
        page.click('#panel .pfoot [data-view="top"]')
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(OUT, 'slider_right.png'))
        page.click('.ctl[data-id="cameraLift.cameras"] [data-option="left"]')
        page.wait_for_timeout(600)
        page.screenshot(path=os.path.join(OUT, 'slider_mid.png'))
        page.wait_for_timeout(2000)
        page.screenshot(path=os.path.join(OUT, 'slider_left.png'))
        check(on('cameraLift.cameras') == ['left'], 'left cameras to the middle')
        page.click('.ctl[data-id="frontTable.table"] [data-option="folded"]')
        check(page.inner_text('.ctl[data-id="frontTable.table"] .note') == 'open: by setting Table height', 'how a table opens')
        set_slider(page, 'frontTable.top', 74)
        check(on('frontTable.table') == ['open'] and val(page, 'frontTable.top') == '74 cm', 'setting the height opens the table')
        page.click('.ctl[data-id="frontTable.table"] [data-option="folded"]')
        check(on('frontTable.table') == ['folded'], 'fold it again')

        # ── a library setup ──
        tab(page, 'setups')
        check(page.locator('#modebar').is_visible() and not page.locator('#carts').is_visible(), 'Setups tab')
        page.select_option('#mb-pick', 'teams-v5-07')
        page.click('#mb-load')
        # Moves: every axis's firmware position, in the order Apply moves them (the server's conversion)
        page.click('#mb-moves')
        page.wait_for_selector('.bx.mv-box')
        view = json.load(urllib.request.urlopen(MCC + '/api/room/axes', timeout=5))['axes']
        values = json.load(open(os.path.join(MCC_DIR, 'mcc', 'setup_library', 'teams-v5-07.json'), encoding='utf-8'))['axes']
        dropped = {o for a in view if a['unit'] == 'choice' and a['id'] in values and a['options'][values[a['id']]]
                   for o in a['by'].values()}
        want = []
        for a in view:
            v = values.get(a['id'])
            if v is None or a['id'] in dropped:
                continue
            if a['unit'] == 'choice':
                if a['options'][v]: want.append(a['options'][v])
            else:
                want.append(f"{a['move_key']},{round((v - a['origin']) * a['scale'])}")
        cmds = page.locator('.bx.mv-box tbody tr:not(.mvt-cart) code').all_text_contents()
        print('  moves:', cmds)
        check(cmds == want, f'Moves: the commands Apply sends, in its order: {cmds} vs {want}')
        heads = page.locator('.bx.mv-box .mvt-cart').all_text_contents()
        check(heads[0].startswith('Front ceiling cart · pi-') and len(heads) == len({a['cart'] for a in view if a['id'] in values}),
              f'one group per cart, with its device: {heads}')
        top = page.locator('.bx.mv-box tbody tr', has_text='Table height').first.inner_text()
        check('Table: open' in top, f'the height opens the table: {top!r}')
        fty = page.locator('.bx.mv-box tbody tr', has_text='estimated').all_inner_texts()
        check(len(fty) == 1 and 'Y' in fty[0], f'the estimated axis is marked: {fty}')
        check('measure them first: frontTable.y' in page.inner_text('.bx.mv-box'), 'its problems are listed')
        check('HAT cart may also turn first, to face a cart it gets closer to (Never backs into a table).' in page.inner_text('.bx.mv-box'),
              'it says the HAT may turn first')
        page.locator('.bx.mv-box').screenshot(path=os.path.join(OUT, 'moves_box.png'))
        page.click('.bx.mv-box [data-act="close"]')
        check(page.locator('.bx.mv-box').count() == 0, 'x closes it')
        # Reset: back to the setup as it was saved (here the example), after moving something
        page.click('#mb-reset')
        page.wait_for_timeout(300)
        check(page.locator('.ov.on').count() == 0 and page.locator('.toast', has_text='Nothing changed').count() >= 1, 'nothing moved: nothing to reset')
        hat_x = lambda: float(page.input_value('.ctl[data-id="hat.x"] input[type=range]'))
        start = hat_x()
        set_slider(page, 'hat.x', 200)
        page.wait_for_timeout(200)
        check(hat_x() == 200, 'moved in the view')
        page.click('#mb-reset')
        page.wait_for_selector('.ov.on .bx', timeout=3000)
        check('Back to "T5-07-AR-PERSONAL-SPK"?' in dialog(page).inner_text(), f'asks first: {dialog(page).inner_text()!r}')
        dialog(page).locator('[data-a="no"]').click()
        page.wait_for_timeout(200)
        check(hat_x() == 200, 'Cancel keeps it')
        page.click('#mb-reset')
        page.wait_for_selector('.ov.on .bx', timeout=3000)
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_timeout(300)
        check(hat_x() == start, f'Reset: back where the setup has it: {hat_x()} (was {start})')
        tab(page, 'carts')
        check(val(page, 'hat.z') == '141 cm' and val(page, 'rearTable.y') == '145 cm', f'setup loaded in cm (stored centre 68 + above 73: the mouth moved up 16 cm): {val(page, "hat.z")}')
        tab(page, 'setups')
        check(on('rearTable.table') == ['open'], 'its table is open')
        warns = page.locator('#modebar .warns summary')
        check(warns.count() == 2 and '2 values' in warns.nth(1).inner_text() and 'problems' in warns.nth(0).inner_text(),
              f'problems on the rig now, then the conversion warnings: {warns.all_inner_texts()}')
        page.wait_for_timeout(400)
        dist = page.locator('.ann.dist').all_inner_texts()
        check(any(t.startswith('HAT → Webcam') and ' cm' in t for t in dist), f'pinned distance in cm, short names in the 3D view: {dist}')
        page.screenshot(path=os.path.join(OUT, 'sidebar_setup.png'))
        tab(page, 'overlays')
        check('setup overlays' in page.inner_text('#overlays').lower() and page.locator('#overlays .ovrow').count() > 0, 'Overlays tab: the setup\'s overlays')
        centre = page.locator('#oc-at option').all_text_contents()
        check(centre[:6] == ['Front ceiling cart', 'Rear ceiling cart', 'HAT cart', 'Front table cart', 'Rear table cart', 'Camera lift cart']
              and not any('·' in t for t in centre), f'Centre: the carts by their names, then the setup points: {centre}')
        hangs = page.locator('#op-on option').all_text_contents()
        check(len(hangs) == 7 and all(t.endswith(' cart') for t in hangs), f'a point hangs from one of the seven carts: {hangs}')
        # the Show box: the setup's points are rows too, its circles and pinned distances under them
        page.click('#vb-show')
        page.wait_for_selector('.bx.vm')
        heads = page.locator('.bx.vm tbody tr[data-row] th').all_text_contents()
        check('This setup' == page.text_content('.bx.vm .vm-sep').strip() and any(h.startswith('Webcam') for h in heads), f'setup points listed: {heads}')
        check(page.locator('.bx.vm .vm-marks .vm-ck').count() >= 1, 'setup circles / pinned distances under them')
        webcam = page.locator('.bx.vm tr[data-row]', has_text='Webcam').first
        webcam.locator('[data-from]').check()
        page.wait_for_timeout(200)
        webcam = page.locator('.bx.vm tr[data-row]', has_text='Webcam').first
        check(webcam.locator('[data-to]').count() == 0 and page.locator('.bx.vm tr[data-row="hat"] [data-to]').count() == 1,
              'a setup point can be the reference (no To on its own row)')
        page.locator('.bx.vm tr[data-row="hat"] [data-to]').check()
        page.wait_for_timeout(300)
        meas = page.locator('.ann.measure').all_inner_texts()
        check(any(t.startswith('HAT ') and ' cm' in t for t in meas), f'distance to the HAT: {meas}')
        page.screenshot(path=os.path.join(OUT, 'show_box_setup.png'))
        page.locator('.bx.vm tr[data-row="hat"] [data-from]').check()
        page.keyboard.press('Escape')
        check(page.locator('.bx.vm').count() == 0, 'Esc closes the Show box')
        page.reload()
        page.wait_for_selector('.card', state='attached', timeout=20000)
        check(page.locator('#panel [role=tab].on').inner_text() == 'Overlays', 'the open tab is remembered')
        tab(page, 'carts')
        page.screenshot(path=os.path.join(OUT, 'sidebar_panel.png'), clip={'x': 1280, 'y': 0, 'width': 320, 'height': 950})
        page.evaluate("() => document.querySelectorAll('.card').forEach((c) => { c.open = false; })")
        page.screenshot(path=os.path.join(OUT, 'sidebar_closed.png'), clip={'x': 1280, 'y': 0, 'width': 320, 'height': 950})
        page.evaluate("() => document.querySelectorAll('.card').forEach((c) => { c.open = true; })")

        # ── live mode, simulated ──
        post('/api/room/simulation', {'on': True, 'mode': 'auto', 'speed': 100})
        page.click('#modesw [data-mode="live"]')
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_selector('#livestatus .lvbanner.sim', timeout=10000)
        for c in ('frontCeiling', 'rearCeiling', 'hat', 'frontTable', 'rearTable', 'dixie', 'cameraLift'):
            home_cart(c)                     # nothing moves until every cart is known
        check(move_once() == 'done', 'every axis known')
        page.wait_for_timeout(2500)
        page.wait_for_timeout(500)
        check(not page.locator('.ctl[data-id="rearCeiling.y"]').evaluate('e => e.classList.contains("locked")'),
              'simulation: estimated axes are not locked')
        page.click('.ctl[data-id="frontTable.table"] [data-option="open"]')
        box = dialog(page).inner_text()
        check('By setting Front table cart — Table height' in box and 'TO,' in box, f'open = set the height: {box!r}')
        dialog(page).locator('[data-a="yes"]').click()
        page.wait_for_function("() => document.querySelector('.ctl[data-id=\"frontTable.table\"] button.on')?.textContent === 'open'",
                               timeout=10000)
        check(True, 'the simulated table is open')
        set_slider(page, 'hat.rot', 90, 'change')
        box = dialog(page).inner_text()
        check('Distance 90.0°' in box and 'RM,90' in box, f'rotation move dialog: {box!r}')
        check('⛔ HAT cart — Rotation: No rotation near a wall (30 cm or less from the right wall)' in box,
              f'turning at the wall is warned: {box!r}')
        dialog(page).locator('[data-a="no"]').click()
        page.wait_for_timeout(300)
        check(page.locator('.ctl[data-id="hat.rot"] input[type=range]').input_value() == '0', 'cancel puts the slider back')
        page.click('.ctl[data-id="hat.rot"] .val')
        page.locator('.ctl[data-id="hat.rot"] .vin input').fill('90')
        page.locator('.ctl[data-id="hat.rot"] .vin input').press('Enter')
        page.wait_for_selector('.ov.on .bx', timeout=5000)
        box = dialog(page).inner_text()
        check('Move this axis?' in box and 'RM,90' in box, f'live: a typed value asks first: {box[:120]!r}')
        dialog(page).locator('[data-a="no"]').click()
        page.wait_for_timeout(300)
        check(page.locator('.ctl[data-id="hat.rot"] input[type=range]').input_value() == '0', 'cancel: nothing moved')
        set_slider(page, 'frontCeiling.x', 132, 'change')
        box = dialog(page).inner_text()
        check('Distance 100 cm' in box and 'SXMA,1006' in box, f'distance in cm: {box!r}')
        dialog(page).locator('[data-a="no"]').click()
        check(page.inner_text('.card[data-cart="frontTable"] [data-sum="frontTable.table"]') == 'open', 'live: the summary shows the rig')
        tab(page, 'setups')
        page.select_option('#mb-apply-pick', 'teams-v5-07')
        page.click('#mb-apply')
        page.wait_for_selector('.ov.on .bx', timeout=5000)
        box = dialog(page).inner_text()
        print('  apply teams-v5-07:', ' | '.join(box.splitlines())[:300])
        check('on the way' not in box and 'Front ceiling ≥ HAT' not in box,
              f'from Home the rear ceiling cart may pass the HAT: no order refusal: {box[:200]!r}')
        rows = dialog(page).locator('.mvlist > div > span:first-child').all_inner_texts()
        turns = [r for r in rows if r.startswith('HAT cart — Rotation')]
        rear = next(i for i, r in enumerate(rows) if r.startswith('Rear table cart — Y'))
        check(len(turns) == 2 and 'turns to face Rear table cart first' in rows[rear - 1]
              and "turns to the setup's angle at the end" in rows[-1],
              f'the HAT faces the Rear table before it comes up behind it, then turns back to 0°: {turns}')
        page.locator('.ov.on .bx').screenshot(path=os.path.join(OUT, 'apply_turns.png'))
        dialog(page).locator('.acts button').first.click()
        page.wait_for_timeout(300)
        page.select_option('#mb-apply-pick', 'teams-v5-12')
        page.click('#mb-apply')
        page.wait_for_selector('.ov.on .bx .mvlist', timeout=5000)
        box = dialog(page).inner_text()
        check('HAT cart — Z' in box and '→ 126 cm' in box, f'apply list in cm, the HAT mouth at 53 + 73: {box[:300]!r}')
        rows = dialog(page).locator('.mvlist > div > span:first-child').all_inner_texts()
        check(rows[0].startswith('Front ceiling cart') and rows[-2].startswith('Camera lift cart')
              and rows[-1].startswith('HAT cart — Rotation'), f'in axis-table order, the HAT turning back last: {rows}')
        dialog(page).locator('[data-a="no"]').click()
        page.screenshot(path=os.path.join(OUT, 'sidebar_live.png'))
        real = [e for e in errors if not e.startswith('Failed to load resource: the server responded with a status of 40')]
        check(not real, f'no page errors: {real}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(results)}/{len(results)}')
