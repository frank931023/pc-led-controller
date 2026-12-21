"""3D room: the measured-rig layer and the cm/m switch (real MCC, no Pis)."""
import os, subprocess, sys, tempfile, time, urllib.request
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
try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/room/survey', timeout=3); break
        except Exception: time.sleep(0.5)
    with sync_playwright() as p:
        b = p.chromium.launch(args=['--use-gl=swiftshader', '--enable-unsafe-swiftshader'])
        page = b.new_page(viewport={'width': 1600, 'height': 950})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: m.type == 'error' and errors.append(m.text))
        page.goto(MCC + '/room')
        page.wait_for_selector('#vb-rig', timeout=20000)
        page.wait_for_function("() => document.querySelectorAll('.ann.rig.cart').length >= 7", timeout=10000)
        check(page.locator('.ann.rig.cart').count() == 7, f'7 cart labels: {page.locator(".ann.rig.cart").count()}')
        check(page.locator('.ann.rig.wall').count() == 4, 'four walls named')
        stops = page.locator('.ann.rig.stop').all_inner_texts()
        check(sorted(stops) == sorted(['⛔ Fold before Home (TF)'] * 2 + ['⛔ No rotation near a wall'] * 2 + ['⛔ No rotation near camera 1']),
              f'rules shown (2 fold, HAT walls + camera 1, rear ceiling at the Dixie end): {stops}')
        txt = page.inner_text('.ann.rig.origin')
        check(txt == '(0, 0, 0) cm', f'origin label: {txt!r}')
        check('Front ceiling home (32, 452, 71) cm' in page.locator('.ann.rig.cart').all_inner_texts(), 'front ceiling home in cm')
        check(page.locator('.ann.rig.stop', has_text='Fold before Home (TF)').count() == 2, 'both tables: Fold before Home')
        page.screenshot(path=os.path.join(OUT, 'rig_cm.png'))
        check(page.locator('.bx.rm').count() == 0, 'the rig box starts closed')
        page.click('#vb-units [data-units="m"]')
        check(page.inner_text('.ann.rig.origin') == '(0.00, 0.00, 0.00) m', 'switched to m')
        check('Front ceiling home (0.32, 4.52, 0.71) m' in page.locator('.ann.rig.cart').all_inner_texts(), 'front ceiling home in m')
        page.reload()
        page.wait_for_selector('#vb-rig', timeout=20000)
        page.wait_for_function("() => document.querySelectorAll('.ann.rig.cart').length >= 7", timeout=10000)
        check(page.inner_text('.ann.rig.origin').endswith(' m'), 'm remembered after reload')
        page.click('#vb-units [data-units="cm"]')
        page.click('#vb-rig')
        page.wait_for_selector('.bx.rm .rp-legend')
        # one layer off: only that layer hides
        page.uncheck('.bx.rm [data-layer="travel"]')
        check(page.locator('.ann.rig.end').first.is_hidden() and page.locator('.ann.rig.cart').first.is_visible(),
              'Travel off: end labels hidden, cart labels still shown')
        page.check('.bx.rm [data-layer="travel"]')
        check(page.locator('.ann.rig.end').first.is_visible(), 'Travel on again')
        # one cart off: only that cart hides
        hat = page.locator('.ann.rig.cart', has_text='HAT home')
        page.uncheck('.bx.rm [data-cart="hat"]')
        check(hat.is_hidden() and page.locator('.ann.rig.cart', has_text='Front ceiling home').is_visible(), 'HAT off, others still shown')
        check(page.locator('.ann.rig.stop:visible', has_text='No rotation').count() == 1, "HAT off hides the HAT's rules (the rear ceiling's stays)")
        check(page.locator('.ann.rig.wall').first.is_visible(), 'walls do not belong to a cart')
        page.reload()
        page.wait_for_selector('#vb-rig', timeout=20000)
        page.click('#vb-rig')
        page.wait_for_selector('.bx.rm .rp-legend')
        check(not page.is_checked('.bx.rm [data-cart="hat"]') and page.locator('.ann.rig.cart', has_text='HAT home').is_hidden(),
              'HAT off remembered after reload')
        page.click('.bx.rm [data-carts="none"]')
        check(page.locator('.ann.rig.cart:visible').count() == 0, 'None: every cart hidden')
        page.click('.bx.rm [data-carts="all"]')
        check(page.locator('.ann.rig.cart:visible').count() == 7, 'All: every cart shown')
        page.click('.bx.rm .rp-carts summary')
        carts = page.inner_text('.bx.rm .rp-carts')
        check('Reach x 32 – 305 cm · y 55 – 452 cm · z 71 – 153 cm' in carts, 'front ceiling reach listed')
        check('Never closer to the wall than: left 32 cm · right 36 cm · dixie 55 cm · elevator 68 cm' in carts, 'front ceiling wall gaps listed')
        check('Reach x 170.5 cm · y 45 cm · z 0 cm' in carts, 'dixie: does not move')
        items = page.locator('.bx.rm .rp-carts li').all_inner_texts()
        lift = next(t for t in items if t.startswith('Camera lift cart'))
        table = next(t for t in items if t.startswith('Front table cart'))
        dixie = next(t for t in items if t.startswith('Dixie cart'))
        check('Reach x 147.5 – 193.5 cm' in lift and 'Never closer to the wall than: left 147.5 cm · right 147.5 cm' in lift,
              f'camera lift: the slider moves it left / right: {lift!r}')
        check('Never closer to the wall than: dixie 182 cm · elevator 84 cm' in table, f'front table: y gaps only: {table!r}')
        check('Never closer' not in dixie, f'dixie: does not move, no wall gaps: {dixie!r}')
        page.screenshot(path=os.path.join(OUT, 'rig_reach.png'))
        page.click('.bx.rm .rp-carts summary')
        page.uncheck('.bx.rm [data-rig="show"]')
        check(page.locator('.ann.rig.cart').first.is_hidden(), 'unticked: labels hidden')
        page.check('.bx.rm [data-rig="show"]')
        page.click('.bx.rm .rp-carts summary')
        page.click('.bx.rm .rp-rules summary')
        page.screenshot(path=os.path.join(OUT, 'rig_box_open.png'))
        page.keyboard.press('Escape')
        check(page.locator('.bx.rm').count() == 0, 'Esc closes the rig box')
        page.click('#vb-units [data-units="m"]')
        page.click('#vb-rig')
        page.wait_for_selector('.bx.rm .rp-legend')
        check(page.locator('.bx.rm .rp-carts').get_attribute('open') is not None, 'an open list stays open (closed, units switched, opened again)')
        check('Reach x 0.32 – 3.05 m' in page.inner_text('.bx.rm .rp-carts'), 'its lengths in m')
        page.click('.bx.rm [data-act="close"]')
        page.click('#vb-units [data-units="cm"]')
        check(not errors, f'no page errors: {errors}')
        b.close()
finally:
    proc.terminate()
print(f'{sum(results)}/{len(results)}')
