"""3D room: Check all positions against three pretend Pis (no hardware), what gets recorded, and the
Key points list (the camera lift's speaker picked, Dixie left out)."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)                     # the project
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)   # screenshots
MCC = 'http://127.0.0.1:5097'
data = tempfile.mkdtemp()
inventory = os.path.join(data, 'inventory.yml')
open(inventory, 'w', encoding='utf-8').write("""all:
  children:
    pis:
      hosts:
        pi-01: {alias: Camera lift cart, cart: camera-lift, ansible_host: 127.0.0.1, pi_port: 5181}
        pi-02: {alias: Front ceiling cart, cart: ceiling, ansible_host: 127.0.0.1, pi_port: 5182}
        pi-04: {alias: Dixie cart, cart: dixie, ansible_host: 127.0.0.1, pi_port: 5183}
        pi-05: {alias: HAT cart, cart: hat, ansible_host: ""}
""")
PIS = {5181: ('camera-lift', {'EGP': '120', 'SXP': '2150'}),
       5182: ('ceiling', {'SXP': '500', 'SYP': 'Slider_Y needs homing', 'SZP': '700', 'RP': 'Rotation needs homing'}),
       5183: ('dixie', {'RP': 'Rotation: T', 'SYP': '0'})}
env = {**os.environ, 'SURVEY_FILE': __import__('shutil').copyfile(os.path.join(MCC_DIR, 'mcc', 'rig_survey.json'), os.path.join(data, 'rig_survey.json')), 'DATA_DIR': data, 'BESZEL_URL': '', 'INVENTORY_FILE': inventory}
procs = [subprocess.Popen([sys.executable, os.path.join(HERE, 'fake_pi_positions.py'), str(port), cart, json.dumps(ans)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for port, (cart, ans) in PIS.items()]
procs.append(subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5097, threaded=True)'], cwd=MCC_DIR, env=env,
                              stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT))
ok = []
def check(c, t): ok.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)
get = lambda url: json.load(urllib.request.urlopen(url))
try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/health'); get('http://127.0.0.1:5181/api/status'); break
        except Exception: time.sleep(0.5)
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_page(viewport={'width': 1600, 'height': 950})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'favicon' not in m.text else None)
        page.goto(MCC + '/room')
        page.wait_for_selector('#panel [data-check-positions]', timeout=20000)
        page.click('#panel [data-check-positions]')
        page.wait_for_selector('#pos-panel:not([hidden])', timeout=3000)
        page.wait_for_function("document.querySelector('#pos-panel .p-sum') && !document.querySelector('#pos-panel').innerText.includes('Asking')", timeout=20000)
        summary = page.inner_text('#pos-panel .p-sum')
        check(summary == '25% not done', f'summary: only how much is not done: {summary!r}')
        check(page.locator('#pos-panel .p-parts, #pos-panel .p-note').count() == 0, 'no counts line, no explanation')
        text = page.inner_text('#pos-panel')
        check('2150 mm' in text and 'Rotation: T' in text and '120 cm' in text, 'answers shown')
        check('HAT cart' not in text, 'a Pi without an IP is left out')
        check(page.get_attribute('#pos-panel a.p-nm', 'href') == '/#device=pi-01', 'device name links to the Devices page')
        box = page.locator('#pos-panel').bounding_box(); side = page.locator('#panel').bounding_box()
        check(box['x'] + box['width'] <= side['x'] + 1, f'panel sits left of the side panel ({box["x"] + box["width"]:.0f} <= {side["x"]:.0f})')
        page.screenshot(path=os.path.join(OUT, 'room_positions.png'))
        sent = {port: get(f'http://127.0.0.1:{port}/sent') for port in PIS}
        check(all(set(s) <= {'EGP', 'SXP', 'SYP', 'SZP', 'RP', 'TP'} for s in sent.values()), f'only queries sent: {sent}')
        live = get(MCC + '/api/room/live')
        axes = live['axes']
        check(axes['cameraLift.cameras']['known'] and axes['cameraLift.cameras']['value'] == 'left', f"camera slider recorded left: {axes['cameraLift.cameras']}")
        check(axes['dixie.camera']['value'] == 'top' and axes['dixie.camera']['known'], f"dixie camera recorded top: {axes['dixie.camera']}")
        check(axes['frontCeiling.x']['homed'] and axes['frontCeiling.x']['known'], f"front ceiling x homed: {axes['frontCeiling.x']}")
        check(not axes['frontCeiling.y']['homed'], 'front ceiling y still not homed')
        page.click('#pos-panel [data-pos="close"]')
        check(page.locator('#pos-panel').is_hidden(), 'closes')

        # Key points: drawn in the 3D view, ticked on / off in the Show box (one row per cart)
        CARTS = ['Front ceiling cart', 'Rear ceiling cart', 'HAT cart', 'Front table cart', 'Rear table cart', 'Camera lift cart']
        check(page.locator('.bx.vm').count() == 0, 'the Show box starts closed')
        page.click('#vb-show')
        page.wait_for_selector('.bx.vm tr[data-row]')
        names = page.locator('.bx.vm tr[data-row] th').evaluate_all('ths => ths.map((th) => th.firstChild.nextSibling.textContent)')
        print('  rows:', names)
        check(names == CARTS, f'one row per cart, named as the cart: {names}')
        check('cm' not in ' '.join(names), 'no coordinates in the box')
        check(page.get_attribute('.bx.vm tr[data-row="frontCeiling"] th', 'title') == 'Yellow dot on the mic ring', 'the point it is, on hover')
        labels = lambda: page.locator('.ann.kp').all_inner_texts()
        page.wait_for_function("document.querySelectorAll('.ann.kp').length >= 6")
        print('  3D labels:', labels())
        check(len([t for t in labels() if t.strip()]) == len(names), f'one label per ticked cart: {len(labels())} for {len(names)} rows')
        check(sorted(t.split(' (')[0] for t in labels()) == sorted(n[:-len(' cart')] for n in CARTS), f'3D labels: short names: {labels()}')
        check(all(') cm' in t and '·' not in t for t in labels()), 'each with its coordinates only')
        lift = lambda: next(t for t in labels() if t.startswith('Camera lift ('))
        before = lift()
        page.select_option('.bx.vm [data-pick="cameraLift"]', '2')
        page.wait_for_timeout(300)
        after = lift()
        print('  speaker 1 -> 3:', before, '->', after)
        check(before != after, 'picking speaker 3 moves the point')
        check(page.locator('.ann.kp', has_text='Speaker').count() == 0, 'the 3D label stays the cart name')
        hat = lambda: page.locator('.bx.vm tr[data-row="hat"] [data-hide]')
        hat().uncheck(); page.wait_for_timeout(200)
        check(page.locator('.ann.kp:visible', has_text='HAT (').count() == 0, 'unticking hides the HAT key point')
        check(page.locator('.bx.vm tr[data-row="hat"] [data-from]').is_checked() and page.locator('.bx.vm tr[data-row="hat"] [data-to]').count() == 0,
              'the HAT is the reference: From, no To on its row')
        page.locator('.bx.vm tr[data-row="frontTable"] [data-to]').check(); page.wait_for_timeout(300)
        check(any(t.startswith('Front table ') for t in page.locator('.ann.measure').all_inner_texts()), 'To: a distance line, short name')
        page.locator('.bx.vm tr[data-row="frontTable"] [data-to]').uncheck()
        page.locator('.bx.vm tr[data-row="rearTable"] [data-q]').check(); page.wait_for_timeout(200)
        check(any(t.startswith('Rear table · ') for t in page.locator('.ann.circ').all_inner_texts()), 'Circle: a quick circle, short name')
        page.locator('.bx.vm tr[data-row="rearTable"] [data-q]').uncheck()
        page.locator('.bx.vm').screenshot(path=os.path.join(OUT, 'show_box.png'))
        page.mouse.click(5, 940)
        check(page.locator('.bx.vm').count() == 0, 'a click outside closes the box')
        page.reload(); page.wait_for_selector('#vb-show', timeout=20000)
        page.click('#vb-show'); page.wait_for_selector('.bx.vm [data-pick="cameraLift"]')
        check(page.input_value('.bx.vm [data-pick="cameraLift"]') == '2', 'the pick is remembered')
        check(not hat().is_checked(), 'the untick is remembered')
        hat().check()
        page.click('.bx.vm [data-act="close"]')
        check(page.locator('.bx.vm').count() == 0, 'x closes the box')
        page.wait_for_timeout(500)
        home_labels = page.locator('.ann.rig.cart').all_inner_texts()
        check(all(' home (' in t and ' cart ' not in t for t in home_labels) and home_labels, f'measured-rig labels: short name, home: {home_labels[:2]}')
        # Setups: every setup checked against the survey as it is now
        page.click('button[role="tab"][data-tab="setups"]')
        page.wait_for_selector('#mb-pick')
        opts = page.locator('#mb-pick option').all_inner_texts()
        t507 = next(o for o in opts if o.startswith('T5-10'))           # ends with the HAT behind the Rear table
        check('⚠' in t507, f'a setup with problems is marked in the list: {t507!r}')
        page.select_option('#mb-pick', label=t507)
        notes = page.inner_text('#mb-notes')
        print('  notes:', ' | '.join(notes.splitlines())[:300])
        check('problems on the rig as measured now' in notes and 'ends behind Rear table cart' in notes, 'its problems show under the picker')
        check('values changed when this setup was converted' in notes, 'its conversion notes show, open')
        # no Export and no "numbers set on this control center": Settings write mcc/rig_survey.json itself
        page.locator('#modebar').screenshot(path=os.path.join(OUT, 'setups_notes.png'))
        page.screenshot(path=os.path.join(OUT, 'room_keypoints.png'))
        page.click('#vb-rig'); page.wait_for_selector('.bx.rm .rp-legend')
        rp = page.inner_text('.bx.rm')
        check(page.locator('.bx.rm [data-export]').count() == 0 and 'set on this control center' not in rp and 'hide a newer one' not in rp,
              'the rig box has no Export / override list')
        page.locator('.bx.rm').screenshot(path=os.path.join(OUT, 'rig_box.png'))
        page.keyboard.press('Escape')
        check(not errors, f'no page errors {errors[:3]}')
        b.close()
finally:
    for pr in procs: pr.terminate()
print(f'{sum(ok)}/{len(ok)} passed')
