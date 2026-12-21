"""3D room: every cart card's ⚙ Settings (cartsettings.js): the measured numbers drawn to scale, edited, saved to DATA_DIR/rig_survey.json, page reloads."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
MCC = 'http://127.0.0.1:5096'
results = []
def check(c, t): results.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)

data = tempfile.mkdtemp()
env = {**os.environ, 'SURVEY_FILE': __import__('shutil').copyfile(os.path.join(MCC_DIR, 'mcc', 'rig_survey.json'), os.path.join(data, 'rig_survey.json')), 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5096, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)
def get(path): return json.load(urllib.request.urlopen(MCC + path, timeout=5))
def card(cid): return f'.card[data-cart="{cid}"]'
def box(page): return page.locator('.ov.on .bx.wide')

def open_settings(page, cid):
    page.click(f'{card(cid)} .cset')
    page.wait_for_selector('.ov.on .bx.wide', timeout=5000)
    return box(page)

def load(page):
    page.goto(MCC + '/room?mode=setup')
    page.wait_for_selector(card('hat'), state='attached', timeout=15000)

try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/room/axes', timeout=3); break
        except Exception: time.sleep(0.5)
    with sync_playwright() as p:
        b = p.chromium.launch(args=['--use-gl=swiftshader', '--enable-unsafe-swiftshader'])
        page = b.new_page(viewport={'width': 1600, 'height': 1000})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.add_init_script("localStorage.setItem('mccUnits', 'cm')")
        load(page)

        heads = page.locator('.card .cset').count()
        check(heads == 7, f'every cart card has ⚙ Settings: {heads}')

        # HAT: X, Y, Z, Rotation
        bx = open_settings(page, 'hat')
        secs = bx.locator('.cssec h4').all_inner_texts()
        check([s.split()[0] for s in secs] == ['X', 'Y', 'Z', 'Rotation'], f'HAT sections: {secs}')
        x = bx.locator('[data-sec="axis-x"]')
        check(x.locator('svg circle.pt').count() == 2 and x.locator('svg rect.zone').count() == 2, 'X strip: two points, a no-rotation zone at each wall')
        labels = x.locator('svg text').all_text_contents()
        check('fw 2808 · Home' in labels and 'fw 0' in labels and labels.count('30 cm') == 2, f'X strip labels: {labels}')
        check('Left wall' in labels and 'Right wall' in labels and 'room 341 cm' in labels, 'X strip walls')
        rows = [r.input_value() for r in x.locator('input').all()]
        check(rows == ['0', '30', '2808', '30'], f'X numbers as in the notes: {rows}')
        check(x.locator('select').nth(1).input_value() == 'right', 'the second X point is measured from the right wall')
        check('⌂ Home' in x.inner_text(), 'Home marked on the row')
        note = x.locator('.csnote').inner_text()
        check('Travel 30 cm – 311 cm' in note and 'Home drives to the highest' in note, f'X note: {note!r}')
        zone_w = float(x.locator('svg rect.zone').first.get_attribute('width'))
        bx.locator('input[data-k="rotation_radius"]').fill('40')
        zone_w2 = float(x.locator('svg rect.zone').first.get_attribute('width'))
        check(zone_w2 > zone_w * 1.25, f'typing the rotation radius widens the zones ({zone_w:.1f} -> {zone_w2:.1f} px)')
        bx.locator('input[data-k="rotation_radius"]').fill('30')
        y = bx.locator('[data-sec="axis-y"]')
        check(y.locator('svg rect.zone').count() == 3, 'Y strip: walls + the camera-1 zone')
        page.screenshot(path=os.path.join(OUT, 'cartsettings_hat.png'))

        # a bad number blocks Save; Escape saves nothing
        x.locator('input[data-k="points.x.1.fw"]').fill('0')
        check('two points need two firmware positions' in x.locator('.csnote').inner_text(), 'same firmware twice: said so')
        bx.locator('[data-a="yes"]').click()
        check('Fix the numbers' in bx.locator('.err').inner_text(), 'Save refuses')
        page.keyboard.press('Escape')
        page.wait_for_timeout(200)
        check(page.locator('.ov.on').count() == 0, 'Escape closes')

        # a real edit: the HAT's X far end 31 cm from the right wall
        bx = open_settings(page, 'hat')
        bx.locator('input[data-k="points.x.1.cm"]').fill('31')
        lbl = bx.locator('[data-sec="axis-x"] svg text').all_text_contents()
        check('31 cm' in lbl and 'Travel 30 cm – 310 cm' in bx.locator('[data-sec="axis-x"] .csnote').inner_text(), 'typing redraws the strip and the travel')
        with page.expect_navigation(timeout=10000):
            bx.locator('[data-a="yes"]').click()
        page.wait_for_selector(card('hat'), state='attached', timeout=15000)
        pts = get('/api/room/survey')['survey']['carts']['hat']['axes']['x']['points']
        check(pts[1]['cm'] == 31 and pts[1]['basis'].startswith('set in the 3D room') and pts[0]['cm'] == 30, f'saved: {pts}')
        hx = next(a for a in get('/api/room/axes')['axes'] if a['id'] == 'hat.x')
        check(abs(hx['max'] - 310) < 0.01, f"the axis table follows: hat.x max {hx['max']}")
        saved = json.load(open(os.path.join(data, 'rig_survey.json'), encoding='utf-8'))
        check(saved['carts']['hat']['axes']['x']['points'][1]['cm'] == 31, 'written to DATA_DIR/rig_survey.json')
        bx = open_settings(page, 'hat')
        check(bx.locator('input[data-k="points.x.1.cm"]').input_value() == '31', 'reopened: 31')
        page.keyboard.press('Escape')

        # Dixie: fixed X (the middle) and Y 45
        bx = open_settings(page, 'dixie')
        secs = bx.locator('.cssec h4').all_inner_texts()
        check(any(s.startswith('X') and 'fixed' in s for s in secs) and any(s.startswith('Y') and 'fixed' in s for s in secs), f'Dixie: fixed X and Y: {secs}')
        yv = bx.locator('input[data-k="fixed.y.cm"]').input_value()
        yw = bx.locator('select[data-k="fixed.y.from"]').input_value()
        check(yv == '45' and yw == 'dixie' and '45 cm from the Dixie wall · 475 cm from the elevator wall' in bx.inner_text(), f'Dixie Y 45 from the Dixie wall: {yv} {yw}')
        dy = bx.locator('[data-sec="fixed-y"]').inner_text()
        check('Display face' in dy and 'from the reference point, toward the elevator wall' in dy and 'Display face: 51 cm from the Dixie wall' in dy,
              f'Dixie: the display face on the Y strip, 6 cm toward the elevator wall: {dy!r}')
        check('Display face' in bx.locator('[data-sec="fixed-y"] svg').text_content(), 'drawn on the Y strip')
        other = bx.locator('[data-sec="offsets"]')
        vals = {k: other.locator(f'input[data-k="offsets.{k}"]').input_value() for k in ('display_bottom', 'display_width', 'display_height')}
        check('Other numbers' in other.inner_text() and 'Display bottom above the floor' in other.inner_text()
              and vals == {'display_bottom': '64', 'display_width': '150', 'display_height': '100'}, f'Dixie other numbers: the display as measured: {vals}')
        page.keyboard.press('Escape')

        # Camera lift: Height, fixed Y, the slider's places, the speaker rows; Speakers' button opens the same dialog
        page.click(f'{card("cameraLift")} > summary')
        page.wait_for_selector(f'{card("cameraLift")} .spkset', timeout=10000)
        page.click(f'{card("cameraLift")} .spkset')
        page.wait_for_selector('.ov.on .bx.wide [data-sec="speakers"] svg.spkdia', timeout=5000)
        bx = box(page)
        secs = bx.locator('.cssec h4').all_inner_texts()
        check([s.split()[0] for s in secs] == ['Height', 'Y', 'X', 'Speakers'], f'camera lift sections (the speaker front is on Y): {secs}')
        h = bx.locator('[data-sec="axis-z"]')
        check([i.input_value() for i in h.locator('input').all()] == ['82', '26', '182', '125'], 'Height: 82 -> 26 cm, 182 -> 125 cm')
        check('No Home' in h.locator('.csnote').inner_text(), 'Height has no Home')
        check(bx.locator('[data-sec="speakers"] svg .num').count() == 8, 'the speaker drawing is there')
        check('Back of the back plate' in bx.locator('.csref').inner_text(), 'the reference point is the back plate')
        y = bx.locator('[data-sec="fixed-y"]')
        check(y.locator('input[data-k="fixed.y.cm"]').input_value() == '12' and y.locator('select').input_value() == 'elevator'
              and '508 cm from the Dixie wall · 12 cm from the elevator wall' in y.inner_text(), f'Y: 12 cm from the elevator wall: {y.inner_text()!r}')
        check(y.locator('input[data-k="offsets.speaker_front"]').input_value() == '18'
              and 'from the reference point, toward the Dixie wall' in y.inner_text()
              and 'Speaker front: 490 cm from the Dixie wall · 30 cm from the elevator wall' in y.inner_text(), f'the speaker front on the Y section, 18 cm toward the Dixie wall: {y.inner_text()!r}')
        strip = y.locator('svg').text_content()
        check('here' in strip and 'Speaker front' in strip and '18 cm' in strip and '12 cm' in strip, f'both on the Y strip: {strip!r}')
        check(bx.locator('[data-sec="offsets"]').count() == 0, 'no Other points left for the camera lift')
        pl = [(bx.locator(f'input[data-k="places.cameras.{o}.x.cm"]').input_value(), bx.locator(f'select[data-k="places.cameras.{o}.x.from"]').input_value()) for o in ('left', 'right')]
        check(pl == [('193.5', 'left'), ('147.5', 'left')], f'slider places from the left wall: {pl}')
        y.scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(OUT, 'cartsettings_lift_y.png'))
        y.locator('input[data-k="fixed.y.cm"]').fill('25')
        page.wait_for_timeout(100)
        check('495 cm from the Dixie wall · 25 cm from the elevator wall' in y.inner_text(), 'typing Y redraws it')
        y.locator('select[data-k="fixed.y.from"]').select_option('dixie')
        page.wait_for_timeout(100)
        check('25 cm from the Dixie wall · 495 cm from the elevator wall' in y.inner_text(), 'another wall: the same 25 cm from the Dixie wall')
        # as typed on 2026-12-18: 12 cm from the Dixie wall (meant: the elevator wall), speaker front 30
        sf = y.locator('input[data-k="offsets.speaker_front"]')
        y.locator('input[data-k="fixed.y.cm"]').fill('12')
        sf.fill('30')
        page.wait_for_timeout(100)
        check('beyond' in (sf.get_attribute('class') or '') and 'Speaker front: 18 cm beyond the Dixie wall' in y.inner_text(),
              f'the speaker front through the Dixie wall is red: {y.inner_text()!r}')
        y.scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(OUT, 'cartsettings_lift_beyond.png'))
        bx.locator('[data-a="yes"]').click()
        page.wait_for_timeout(100)
        check(bx.locator('.err').inner_text() == 'Fix the numbers marked red first', 'not saved while red')
        y.locator('input[data-k="fixed.y.cm"]').fill('25')
        y.locator('select[data-k="fixed.y.from"]').select_option('elevator')
        page.wait_for_timeout(100)
        check('beyond' not in (sf.get_attribute('class') or '') and 'beyond' not in y.inner_text(), 'from the elevator wall it is inside the room')
        bx.locator('input[data-k="offsets.speaker_front"]').fill('24')
        page.wait_for_timeout(100)
        check('Speaker front: 471 cm from the Dixie wall · 49 cm from the elevator wall' in y.inner_text(), 'typing the depth moves the speaker front')
        bx.locator('input[data-k="offsets.speaker_height"]').fill('14')
        pitches = [get('/api/room/survey')['survey']['carts']['cameraLift']['offsets'][k]['value'] for k in ('pitch_12_34', 'pitch_34_56', 'pitch_56_78')]
        rows14 = [7.0]                                    # speaker height 14: each row's centre above the bottom of 7, 8
        for g in reversed(pitches): rows14.append(rows14[-1] + g)
        rows14 = rows14[::-1]
        check(f'1-2: {rows14[0]:g} cm' in bx.locator('.spkcalc').inner_text(), f'typing the speaker height redraws the rows ({rows14})')
        page.screenshot(path=os.path.join(OUT, 'cartsettings_lift.png'))
        bx.locator('[data-sec="speakers"]').scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(OUT, 'cartsettings_lift_speakers.png'))
        with page.expect_navigation(timeout=10000):
            bx.locator('[data-a="yes"]').click()
        page.wait_for_selector(card('cameraLift'), state='attached', timeout=15000)
        lift = get('/api/room/survey')['survey']['carts']['cameraLift']
        off = lift['offsets']
        check(off['speaker_height']['value'] == 14 and not off['speaker_height']['estimated'], 'speaker height saved, a measurement')
        fy = lift['fixed']['y']
        check((fy['at'], fy['cm'], fy['from'], fy['estimated']) == (495, 25, 'elevator', False) and off['speaker_front']['value'] == 24,
              f"Y 25 cm from the elevator wall, back plate to the front 24: {fy}")
        kept = json.load(open(os.path.join(data, 'rig_survey.json'), encoding='utf-8'))['carts']['cameraLift']
        check(kept['y']['value'] == 25 and kept['y']['from'] == 'elevator' and kept['offsets']['speaker_height']['value'] == 14
              and [kept['offsets'][k]['value'] for k in ('pitch_12_34', 'pitch_34_56', 'pitch_56_78')] == pitches,
              f'written into the survey file itself, the rest as it was: {kept["y"]}')
        plans = get('/api/pi/pi-01/speakers')
        check(plans.get('lift', {}).get('rows_above_cm') == rows14, f"the speaker buttons follow: {plans.get('lift', {}).get('rows_above_cm')}")

        # tables: Y + Table height, fixed X
        bx = open_settings(page, 'rearTable')
        secs = bx.locator('.cssec h4').all_inner_texts()
        check([s.split()[0] for s in secs][:3] == ['Y', 'Table', 'X'], f'rear table sections: {secs}')
        check([i.input_value() for i in bx.locator('[data-sec="axis-top"] input').all()] == ['725', '72', '775', '77'], 'table height 725 -> 72 cm, 775 -> 77 cm')
        page.keyboard.press('Escape')
        check(not errors, f'no page errors: {errors}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(results)}/{len(results)}')
