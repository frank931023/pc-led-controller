"""Ask before running (⚙ Settings): a setup ACQUA sends pops up Run / Cancel on the Devices page and in the 3D
room at once, either one counts, Cancel tells ACQUA "aborted", and with asking off it runs at once
(simulated: nothing reaches a Pi; a throw-away DATA_DIR and the sample survey)."""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__))
MCC_DIR = os.path.dirname(HERE)
OUT = os.path.join(HERE, 'out'); os.makedirs(OUT, exist_ok=True)
MCC = 'http://127.0.0.1:5095'
TOKEN = 'e2e-acqua-token-42'
ACQUA = {'Authorization': f'Bearer {TOKEN}'}
data = tempfile.mkdtemp()
survey = shutil.copyfile(os.path.join(MCC_DIR, 'tests', 'rig_survey_sample.json'), os.path.join(data, 'rig_survey.json'))
env = {**os.environ, 'SURVEY_FILE': survey, 'DATA_DIR': data, 'BESZEL_URL': ''}
proc = subprocess.Popen([sys.executable, '-c', 'import app; app.app.run(port=5095, threaded=True)'], cwd=MCC_DIR, env=env,
                        stdout=open(os.path.join(data, 'mcc.log'), 'w'), stderr=subprocess.STDOUT)
ok = []
def check(c, t): ok.append(bool(c)); print(('PASS ' if c else 'FAIL ') + t, flush=True)


def call(method, path, body=None, headers=None):
    req = urllib.request.Request(MCC + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json', **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def job_over():
    for _ in range(300):
        job = call('GET', '/api/room/current')[1]['job']
        if job and job['state'] not in ('queued', 'running', 'aborting'): return job
        time.sleep(0.1)


def acqua_job(setup_id='RR_2m3'):
    """What ACQUA sends at a switch point. Returns the job id."""
    status, body = call('POST', '/api/motion/jobs', {'setup_id': setup_id, 'request_id': 'e2e'}, ACQUA)
    assert status == 202, body
    return body['job_id']


def acqua_state(job_id):
    return call('GET', f'/api/motion/jobs/{job_id}', headers=ACQUA)[1]['job']


def modal(page): return page.locator('.mjw .box:has(button[data-a="run"])')


try:
    for _ in range(60):
        try: urllib.request.urlopen(MCC + '/api/health'); break
        except Exception: time.sleep(0.5)
    # the rig as before a run: ACQUA linked (asking is on unless switched off), simulated, every axis known
    call('PUT', '/api/settings/acqua', {'host': '127.0.0.1', 'token': TOKEN})
    check(call('GET', '/api/settings/acqua')[1]['acqua']['ask'] is True, 'Ask before running is on by default')
    call('POST', '/api/room/simulation', {'on': True, 'mode': 'auto', 'speed': 100})
    for cart in ('frontCeiling', 'rearCeiling', 'hat', 'frontTable', 'rearTable', 'dixie', 'cameraLift'):
        call('POST', f'/api/room/carts/{cart}/home', {}); job_over()
    call('POST', '/api/room/apply', {'name': 'move once', 'axes': {'dixie.camera': 'top', 'cameraLift.z': 60}}); job_over()
    status, body = call('POST', '/api/room/setups', {'name': 'RR_2m3', 'axes': {'cameraLift.z': 80}})
    check(status in (200, 201), f'a setup named as ACQUA names it: {status}')

    with sync_playwright() as p:
        b = p.chromium.launch()
        errors = []
        devices = b.new_page(viewport={'width': 1300, 'height': 850})
        room = b.new_page(viewport={'width': 1500, 'height': 900})
        for pg in (devices, room):
            pg.on('pageerror', lambda e: errors.append(str(e)))
        devices.goto(MCC + '/')
        room.goto(MCC + '/room')
        devices.wait_for_selector('.mjw .chip', timeout=15000)
        room.wait_for_selector('.mjw .chip', timeout=15000)

        # ── it asks on both pages ──
        job_id = acqua_job()
        for name, pg in (('Devices', devices), ('3D room', room)):
            modal(pg).wait_for(timeout=5000)
            text = modal(pg).inner_text()
            check('RR_2m3' in text and 'ACQUA' in text and 'Run it now?' in text and 'ESP' in text,
                  f'{name}: the modal names the setup, who asked, the plan: {text[:160]!r}')
            check(modal(pg).locator('button.x').count() == 0, f'{name}: no × or minimize: only Run or Cancel')
        devices.screenshot(path=os.path.join(OUT, 'ask_devices.png'))
        room.screenshot(path=os.path.join(OUT, 'ask_room.png'))
        check(acqua_state(job_id)['state'] == 'queued', 'ACQUA sees "queued" while nobody answered')
        devices.keyboard.press('Escape')
        devices.mouse.click(5, 5)
        check(modal(devices).count() == 1, 'Escape or a click outside does not close it')
        # Run in the 3D room: the Devices page follows
        modal(room).locator('button[data-a="run"]').click()
        job = job_over()
        check(job['state'] == 'done', f'Run: the job runs to the end: {job["state"]}')
        devices.wait_for_timeout(1500)
        check(modal(devices).count() == 0, 'answered in one tab: the other one no longer asks')
        check(acqua_state(job_id)['state'] == 'done', 'ACQUA sees "done"')

        # ── Cancel ──
        call('POST', '/api/room/setups', {'name': 'RR_2m4', 'axes': {'cameraLift.z': 100}})
        before = call('GET', '/api/room/live')[1]['axes']['cameraLift.z']['value']
        job_id = acqua_job('RR_2m4')
        modal(devices).wait_for(timeout=5000)
        modal(devices).locator('button[data-a="cancel"]').click()
        job = job_over()
        check(job['state'] == 'aborted' and job['error'] == 'Cancelled on the control center', f'Cancel: {job["state"]} {job["error"]!r}')
        check(acqua_state(job_id)['error'] == 'Cancelled on the control center', 'ACQUA gets the reason')
        room.wait_for_timeout(1500)
        check(modal(room).count() == 0, 'cancelled in one tab: the other one no longer asks')
        after = call('GET', '/api/room/live')[1]['axes']['cameraLift.z']['value']
        check(after == before, f'cancelled: nothing moved ({before} -> {after})')

        # ── asking off in ⚙ Settings: runs at once ──
        devices.click('#nav-settings')
        devices.wait_for_function("document.querySelector('#acqua-state').innerText === 'Linked'", timeout=5000)
        check(devices.is_checked('#acqua-ask'), 'the switch shows it is on')
        devices.uncheck('#acqua-ask')
        devices.click('#acqua-form button[type=submit]')
        devices.wait_for_timeout(500)
        check(call('GET', '/api/settings/acqua')[1]['acqua']['ask'] is False, 'switched off and saved')
        job_id = acqua_job('RR_2m4')
        job = job_over()
        check(job['state'] == 'done' and modal(devices).count() == 0 and modal(room).count() == 0,
              f'asking off: runs to the end, nobody asked: {job["state"]}')
        check(not errors, f'no page errors: {errors[:3]}')
        b.close()
finally:
    proc.terminate()
print(f'\n{sum(ok)}/{len(ok)} passed')
sys.exit(0 if all(ok) else 1)
