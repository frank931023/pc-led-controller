"""
The motion API ACQUA Automation uses (its docs/MCC_MOTION_API.md): it names a setup, the control
center does the rest. On the real-rig path with fake Pis: the token of ⚙ Settings, finding the
setup, check, jobs, polling, refusals, failures, and the report to ACQUA's PC.
"""
import json
import threading

import pytest
import requests

from helpers import ACQUA, ACQUA_TOKEN, motion, motion_finished, motion_job, save_setup, wait_until
from mcc import pi_client, services
from mcc.acqua import AcquaLink

# a.lift = pi-01 SY: 0.5 … 1.5 m = 0 … 1000 mm      a.x = pi-01 SX: -1 … 1 m = 0 … 2000 mm
# a.cam  = pi-01 E:  ESP in cm                        b.z = pi-02 SZ: 0 … 2 m = 0 … 2000 mm
REPORT_URL = 'http://10.0.0.9:5000/acqua/api/mcc/report'


@pytest.fixture(autouse=True)
def ready(request):
    """Someone homed every cart and pressed Check all positions first (nothing moves before every
    axis is known): the tests below are about what happens after that."""
    if 'rig' in request.fixturenames:
        request.getfixturevalue('rig').ready()


def post(rig, path, body, headers=ACQUA):
    return rig.client.post(path, json=body, headers=headers)


def check(rig, setup_id):
    return post(rig, '/api/motion/check', {'setup_id': setup_id})


# ═════════════════════════ the normal path ═════════════════════════

def test_a_setup_runs_in_axis_table_order(rig):
    resp = motion(rig, {'b.z': 1.5, 'a.x': 0.25, 'a.lift': 0.95}, request_id='18f3a2b4c5d')
    assert resp.status_code == 202 and resp.get_json()['status'] == 'success'
    job = motion_finished(rig, resp.get_json()['job_id'])
    assert job['state'] == 'done' and job['error'] is None
    assert (job['setup_id'], job['request_id'], job['label']) == ('location2', '18f3a2b4c5d', 'location2')
    assert rig.commands() == ['SYMA,450', 'SXMA,1250', 'SZMA,1500']
    assert job['positions'] == {'pi-01': {'SYMA': 450, 'SXMA': 1250}, 'pi-02': {'SZMA': 1500}}
    assert job['progress'] == {'done': 3, 'total': 3, 'unchanged': 0} and job['simulated'] is False
    assert services.room.job(job['job_id'])['source'] == 'acqua'


@pytest.mark.parametrize('sent', ['RR_2m3', 'rr_2M3', 'abc-1', 'ABC-1'])
def test_a_setup_is_found_by_id_or_name_case_not_counted(rig, sent):
    save_setup('abc-1', {'a.lift': 0.95}, name='RR_2m3')
    resp = post(rig, '/api/motion/jobs', {'setup_id': sent})
    assert resp.status_code == 202, resp.get_json()
    assert motion_finished(rig, resp.get_json()['job_id'])['setup_id'] == sent


def test_an_example_setup_is_found_too(rig):
    job = motion_finished(rig, post(rig, '/api/motion/jobs', {'setup_id': 'EX-01'}).get_json()['job_id'])
    assert job['state'] == 'done' and job['label'] == 'Example' and rig.commands() == ['SYMA,300']


def test_two_setups_going_by_the_same_name_are_refused(rig):
    save_setup('one', {'a.lift': 0.9}, name='Same')
    save_setup('two', {'a.lift': 1.0}, name='same')
    resp = post(rig, '/api/motion/jobs', {'setup_id': 'SAME'})
    assert resp.status_code == 409 and '2 setups are called "SAME"' in resp.get_json()['error']
    assert rig.sent == []


def test_unknown_fields_are_ignored(rig):
    resp = motion(rig, {'a.lift': 0.95}, plan='P1', label='ignored', targets={'pi-01': {'SYMA': 1}})
    job = motion_finished(rig, resp.get_json()['job_id'])
    assert job['label'] == 'location2' and rig.commands() == ['SYMA,450']


def test_the_same_setup_again_moves_nothing_and_is_done_at_once(rig):
    motion_finished(rig, motion(rig, {'a.lift': 0.95}).get_json()['job_id'])
    sent = len(rig.sent)
    resp = motion(rig, {'a.lift': 0.95})
    assert resp.get_json()['job']['state'] == 'done'
    again = motion_finished(rig, resp.get_json()['job_id'])
    assert again['progress'] == {'done': 0, 'total': 0, 'unchanged': 1} and len(rig.sent) == sent


def test_positions_are_only_reported_once_the_job_ended(rig, monkeypatch):
    release = threading.Event()

    def held_back(device, command, timeout):
        release.wait(5)
        return rig.send(device, command, timeout)

    monkeypatch.setattr(pi_client, 'send_command', held_back)
    job_id = motion(rig, {'a.lift': 0.95}).get_json()['job_id']
    running = motion_job(rig, job_id)
    assert running['state'] == 'running' and 'positions' not in running
    release.set()
    assert 'positions' in motion_finished(rig, job_id)


def test_camera_elevator_is_sent_in_cm(rig):
    job = motion_finished(rig, motion(rig, {'a.cam': 1.2}).get_json()['job_id'])
    assert job['state'] == 'done' and rig.commands() == ['ESP,120'] and job['positions'] == {'pi-01': {'ESP': 120}}


# ═════════════════════════ check: nothing moves ═════════════════════════

def test_check_says_it_can_run_and_moves_nothing(rig):
    save_setup('RR_2m3', {'a.lift': 0.95, 'b.z': 1.5})
    resp = check(rig, 'rr_2m3')
    assert resp.status_code == 200
    assert resp.get_json() == {'status': 'success', 'setup_id': 'rr_2m3', 'steps': 2, 'eta_seconds': 0.1}
    assert rig.sent == [] and services.room.current() is None


def test_check_refuses_what_the_job_would(rig):
    assert check(rig, 'nope').status_code == 404
    save_setup('RR_2m3', {'a.lift': 0.95, 'b.z': 1.5})
    rig.session['pi-02'] = 's2'                 # pi-02's Arduino restarted: SZ forgot its home
    resp = check(rig, 'RR_2m3')
    assert resp.status_code == 409 and 'b.z (pi-02 SZH)' in resp.get_json()['error']
    assert post(rig, '/api/motion/jobs', {'setup_id': 'RR_2m3'}).get_json()['error'] == resp.get_json()['error']
    assert rig.sent == []


def test_check_while_a_job_runs_is_409(rig, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(pi_client, 'send_command', lambda d, c, t: (release.wait(5), rig.send(d, c, t))[1])
    job_id = motion(rig, {'a.lift': 0.95}).get_json()['job_id']
    resp = check(rig, 'location2')
    assert resp.status_code == 409 and 'still moving' in resp.get_json()['error']
    release.set()
    motion_finished(rig, job_id)


# ═════════════════════════ refusals: nothing moves, one readable "error" ═════════════════════════

@pytest.mark.parametrize('body, message', [
    ({}, 'setup_id is required'),
    ({'setup_id': ''}, 'setup_id is required'),
    ({'setup_id': 12}, 'setup_id is required'),
    ({'setup_id': None}, 'setup_id is required'),
    ({'setup_id': ['RR']}, 'setup_id is required'),
    ({'setup_id': 'RR 2m3'}, 'setup_id: 1 to 32'),               # ACQUA's names have no spaces
    ({'setup_id': ' RR'}, 'setup_id: 1 to 32'),
    ({'setup_id': '-RR'}, 'setup_id: 1 to 32'),                  # starts with a letter or digit
    ({'setup_id': 'a/b'}, 'setup_id: 1 to 32'),
    ({'setup_id': 'x' * 33}, 'setup_id: 1 to 32'),
    ({'setup_id': '擺位'}, 'setup_id: 1 to 32'),
])
def test_bad_setup_ids_are_400(rig, body, message):
    for path in ('/api/motion/jobs', '/api/motion/check'):
        resp = post(rig, path, body)
        assert resp.status_code == 400 and message in resp.get_json()['error']
    assert rig.sent == [] and services.room.current() is None


def test_a_setup_that_does_not_exist_is_404(rig):
    resp = post(rig, '/api/motion/jobs', {'setup_id': 'RR_9m9'})
    assert resp.status_code == 404 and resp.get_json()['error'] == 'No setup "RR_9m9" on the control center'


@pytest.mark.parametrize('raw', ['not json', '[1, 2]', '"text"', '', '{"setup_id": NaN'])
def test_broken_bodies_are_refused(rig, raw):
    for path in ('/api/motion/jobs', '/api/motion/check'):
        resp = rig.client.post(path, data=raw, content_type='application/json', headers=ACQUA)
        assert resp.status_code == 400 and resp.get_json()['status'] == 'error'
    assert rig.sent == []


def test_unknown_job_is_404(rig):
    resp = rig.client.get('/api/motion/jobs/nope', headers=ACQUA)
    assert resp.status_code == 404 and 'No such job' in resp.get_json()['error']


def test_axes_not_homed_are_refused(rig):
    rig.session['pi-02'] = 's2'                 # pi-02's Arduino restarted: SZ forgot its home
    resp = motion(rig, {'a.lift': 0.95, 'b.z': 1.5})
    assert resp.status_code == 409               # ACQUA records "not applied" with this text
    assert 'Not homed' in resp.get_json()['error'] and 'b.z (pi-02 SZH)' in resp.get_json()['error']
    assert rig.sent == []


def test_nothing_moves_while_a_cart_is_not_known(rig):
    services.room.observe('pi-02', 'SZC', {'arduino_session': 's1', 'arduino_result': 'OK',
                                           'arduino_response': ['OK']})      # calibrated: homed, not known
    resp = motion(rig, {'a.lift': 0.95})
    assert resp.status_code == 409 and 'Cart B: Z not known' in resp.get_json()['error'] and rig.sent == []


def test_offline_device_is_503_busy_device_is_409(rig):
    services.monitor.set('pi-02', pi_client.OFFLINE)
    resp = motion(rig, {'b.z': 0.1})
    assert resp.status_code == 503 and 'pi-02 is offline' in resp.get_json()['error']
    services.monitor.set('pi-02', pi_client.ONLINE)
    assert services.monitor.try_begin('pi-02', 'SZC')
    resp = motion(rig, {'b.z': 0.1})
    assert resp.status_code == 409 and 'pi-02 is running SZC' in resp.get_json()['error']
    services.monitor.end('pi-02')


def test_unverified_axis_is_503_on_the_real_rig(rig):
    resp = motion(rig, {'b.lift': 0.1})                          # b.lift: planned, not verified
    assert resp.status_code == 503 and 'b.lift' in resp.get_json()['error']


# ═════════════════════════ the token of ⚙ Settings ═════════════════════════

@pytest.mark.parametrize('headers', [{}, {'Authorization': 'Bearer wrong-token'}, {'Authorization': ACQUA_TOKEN + 'x'},
                                     {'Authorization': 'Basic ' + ACQUA_TOKEN}])
def test_without_the_token_nothing_is_answered(rig, headers):
    save_setup('location2', {'a.lift': 0.95})
    job_id = motion(rig, {'a.lift': 0.95}).get_json()['job_id']
    for resp in (post(rig, '/api/motion/jobs', {'setup_id': 'location2'}, headers),
                 post(rig, '/api/motion/check', {'setup_id': 'location2'}, headers),
                 rig.client.get(f'/api/motion/jobs/{job_id}', headers=headers)):
        assert resp.status_code == 401 and 'token' in resp.get_json()['error']
    motion_finished(rig, job_id)
    assert rig.commands() == ['SYMA,450']


def test_without_acqua_set_up_the_motion_api_is_closed(rig, tmp_path, monkeypatch):
    monkeypatch.setattr(services, 'acqua', AcquaLink(str(tmp_path / 'none.json')))
    resp = motion(rig, {'a.lift': 0.95})
    assert resp.status_code == 503 and '⚙ Settings' in resp.get_json()['error'] and rig.sent == []
    assert rig.client.get('/api/health').status_code == 200          # Test connection needs no token


def test_the_api_token_is_not_the_acqua_token(rig, monkeypatch):
    """With API_TOKEN set, the rest of the API wants it; the motion API wants ACQUA's token only."""
    monkeypatch.setattr(services.settings, 'api_token', 'secret')
    save_setup('location2', {'a.lift': 0.95})
    assert post(rig, '/api/motion/jobs', {'setup_id': 'location2'}, {'Authorization': 'Bearer secret'}).status_code == 401
    assert post(rig, '/api/motion/jobs', {'setup_id': 'location2'}).status_code == 202


# ═════════════════════════ the report to ACQUA's PC ═════════════════════════

def reports(rig, count=1):
    return wait_until(lambda: rig.reports if len(rig.reports) >= count else None, 5, 'the report')


def test_a_finished_job_is_reported_to_the_bound_pc_only(rig):
    job_id = motion(rig, {'a.lift': 0.95}, request_id='18f3', report_url=REPORT_URL).get_json()['job_id']
    motion_finished(rig, job_id)
    [(url, body, headers)] = reports(rig)
    assert url == 'http://acqua.test:5000/acqua/api/mcc/report'      # its port and path, the bound host
    assert body == {'request_id': '18f3', 'job_id': job_id, 'setup_id': 'location2', 'state': 'done', 'error': None}
    assert headers == ACQUA
    wait_until(lambda: services.acqua.view()['reports'] or None, 5, 'the report entry')
    shown = rig.client.get('/api/settings/acqua').get_json()['acqua']['reports']
    assert shown[0]['answer'] == 'HTTP 200' and shown[0]['setup_id'] == 'location2'


def test_a_job_done_at_once_and_a_failed_job_are_reported_too(rig):
    motion_finished(rig, motion(rig, {'a.lift': 0.5}, report_url=REPORT_URL).get_json()['job_id'])     # at Home
    rig.failing['SYMA,450'] = []
    motion_finished(rig, motion(rig, {'a.lift': 0.95}, report_url=REPORT_URL).get_json()['job_id'])
    first, second = (body for _, body, _ in reports(rig, 2))
    assert first['state'] == 'done' and second['state'] == 'error'
    assert 'SYMA,450: the firmware answered ERROR' in second['error']


def test_without_report_url_nothing_is_reported(rig):
    motion_finished(rig, motion(rig, {'a.lift': 0.95}).get_json()['job_id'])
    motion_finished(rig, post(rig, '/api/room/apply', {'axes': {'a.lift': 1.0}}, {}).get_json()['job']['id'])
    assert rig.reports == []


@pytest.mark.parametrize('url', ['ftp://10.0.0.9/x', 'not a url', 'http://', 'http://10.0.0.9:99999/x', 'https://10.0.0.9/x'])
def test_a_bad_report_url_is_refused(rig, url):
    resp = motion(rig, {'a.lift': 0.95}, report_url=url)
    assert resp.status_code == 400 and 'report_url' in resp.get_json()['error'] and rig.sent == []


def test_a_report_without_a_port_goes_to_acquas_port(rig):
    motion_finished(rig, motion(rig, {'a.lift': 0.95}, report_url='http://10.0.0.9/r').get_json()['job_id'])
    assert reports(rig)[0][0] == 'http://acqua.test:5000/r'


@pytest.mark.parametrize('answer, shown', [(401, 'HTTP 401'), (requests.ConnectionError('refused'),
                                                               'not delivered: ConnectionError')])
def test_a_report_that_does_not_arrive_changes_nothing_but_is_shown(rig, answer, shown):
    rig.report_answer = answer
    job = motion_finished(rig, motion(rig, {'a.lift': 0.95}, report_url=REPORT_URL).get_json()['job_id'])
    assert job['state'] == 'done'                                     # the poll stays what counts
    wait_until(lambda: services.acqua.view()['reports'] or None, 5, 'the report entry')
    assert services.acqua.view()['reports'][0]['answer'] == shown


# ═════════════════════════ Ask before running (⚙ Settings) ═════════════════════════

@pytest.fixture
def asking(rig):
    """"Ask before running" on, as it is unless switched off."""
    assert rig.client.put('/api/settings/acqua', json={'ask': True}).status_code == 200
    return rig


def run(rig, job_id):
    return rig.client.post(f'/api/room/jobs/{job_id}/run')


def test_a_job_from_acqua_waits_until_someone_presses_run(asking):
    resp = motion(asking, {'a.lift': 0.95}, report_url=REPORT_URL)
    assert resp.status_code == 202
    job_id = resp.get_json()['job_id']
    job = motion_job(asking, job_id)
    assert job['state'] == 'queued' and job['error'] is None and asking.sent == []
    page = asking.client.get('/api/room/current').get_json()['job']                 # what the modal shows
    assert page['state'] == 'queued' and page['asked_until'] > page['created']
    assert [s['command'] for s in page['steps']] == ['SYMA,450']                      # the plan it would run
    assert run(asking, job_id).status_code == 202
    assert motion_finished(asking, job_id)['state'] == 'done' and asking.commands() == ['SYMA,450']
    assert [body['state'] for _, body, _ in reports(asking)] == ['done']              # one report, at the end


def test_cancel_ends_it_aborted_and_acqua_is_told(asking):
    job_id = motion(asking, {'a.lift': 0.95}, report_url=REPORT_URL).get_json()['job_id']
    assert asking.client.post(f'/api/room/jobs/{job_id}/cancel').status_code == 200
    job = motion_job(asking, job_id)
    assert job['state'] == 'aborted' and job['error'] == 'Cancelled on the control center' and asking.sent == []
    assert reports(asking)[0][1]['error'] == 'Cancelled on the control center'
    assert run(asking, job_id).status_code == 409                                     # too late
    assert asking.client.post(f'/api/room/jobs/{job_id}/cancel').status_code == 409


def test_nobody_answering_cancels_it(asking):
    services.room.approval_seconds = 0.05
    job_id = motion(asking, {'a.lift': 0.95}).get_json()['job_id']
    job = motion_finished(asking, job_id)
    assert job['state'] == 'aborted' and 'No one pressed Run' in job['error'] and asking.sent == []


def test_the_default_is_five_minutes():
    from mcc.room.jobs import APPROVAL_SECONDS
    assert APPROVAL_SECONDS == 300


def test_while_one_waits_nothing_else_starts(asking):
    job_id = motion(asking, {'a.lift': 0.95}).get_json()['job_id']
    other = post(asking, '/api/room/apply', {'axes': {'a.x': 0.5}}, {})
    assert other.status_code == 409 and 'waiting for someone to press Run' in other.get_json()['error']
    assert check(asking, 'location2').status_code == 409
    assert asking.client.post('/api/pi/pi-01/command', json={'command': 'SXH'}).status_code == 200   # not held:
    assert asking.commands() == ['SXH']                                               # fixing is allowed
    asking.client.post('/api/room/stop')                                              # Stop cancels it as well
    assert motion_job(asking, job_id)['error'] == 'Cancelled on the control center'


def test_run_checks_again_and_a_refusal_keeps_it_waiting(asking):
    job_id = motion(asking, {'a.lift': 0.95, 'b.z': 1.5}).get_json()['job_id']
    asking.session['pi-02'] = 's2'                     # pi-02's Arduino restarted while it waited
    resp = run(asking, job_id)
    assert resp.status_code == 409 and 'b.z (pi-02 SZH)' in resp.get_json()['error'] and asking.sent == []
    assert motion_job(asking, job_id)['state'] == 'queued'
    asking.home('pi-02', 'SZH', 'SYH')                # Home that Pi's axes from the Devices page
    assert run(asking, job_id).status_code == 202
    assert motion_finished(asking, job_id)['state'] == 'done'
    assert asking.commands() == ['SYMA,450', 'SZMA,1500']


def test_nothing_to_move_is_done_at_once_without_asking(asking):
    resp = motion(asking, {'a.lift': 0.5})                                            # at Home already
    assert resp.get_json()['job']['state'] == 'done'


def test_check_never_waits(asking):
    save_setup('location2', {'a.lift': 0.95})
    assert check(asking, 'location2').status_code == 200 and services.room.current() is None


def test_only_jobs_from_acqua_wait(asking):
    job = asking.client.post('/api/room/apply', json={'axes': {'a.lift': 0.95}}).get_json()['job']
    assert job['state'] == 'running'


def test_run_and_cancel_of_unknown_or_running_jobs_are_refused(rig):
    assert run(rig, 'nope').status_code == 404
    assert rig.client.post('/api/room/jobs/nope/cancel').status_code == 404
    job_id = motion(rig, {'a.lift': 0.95}).get_json()['job_id']                       # asking off: runs at once
    motion_finished(rig, job_id)
    assert run(rig, job_id).status_code == 409


def test_ask_must_be_true_or_false(rig):
    resp = rig.client.put('/api/settings/acqua', json={'ask': 'yes'})
    assert resp.status_code == 400 and 'ask' in resp.get_json()['error']
    assert rig.client.put('/api/settings/acqua', json={'ask': True}).get_json()['acqua']['ask'] is True
    assert AcquaLink(services.acqua.path).asks() is True                             # saved


def test_a_settings_file_from_before_asks(tmp_path):
    path = tmp_path / 'acqua.json'
    path.write_text(json.dumps({'host': 'x', 'token': ACQUA_TOKEN}), encoding='utf-8')
    assert AcquaLink(str(path)).asks() is True


# ═════════════════════════ ⚙ Settings ═════════════════════════

def test_settings_never_show_the_token(rig):
    view = rig.client.get('/api/settings/acqua').get_json()['acqua']
    assert view == {'host': 'acqua.test', 'token_set': True, 'ask': False, 'ready': True, 'reports': []}
    assert ACQUA_TOKEN not in json.dumps(view)


def test_an_empty_token_keeps_the_saved_one_and_an_empty_pc_unbinds(rig):
    resp = rig.client.put('/api/settings/acqua', json={'host': '192.168.1.20', 'token': ''})
    assert resp.status_code == 200 and resp.get_json()['acqua']['host'] == '192.168.1.20'
    assert motion(rig, {'a.lift': 0.95}).status_code == 202                 # still the same token
    motion_finished(rig, rig.client.get('/api/room/current').get_json()['job']['id'])
    rig.client.put('/api/settings/acqua', json={'host': ''})
    assert motion(rig, {'a.lift': 1.0}).status_code == 503


def test_a_new_token_replaces_the_old_one_and_is_saved(rig):
    assert rig.client.put('/api/settings/acqua', json={'token': 'brand-new-token'}).status_code == 200
    assert motion(rig, {'a.lift': 0.95}).status_code == 401
    assert AcquaLink(services.acqua.path).token() == 'brand-new-token'      # in data/acqua.json


@pytest.mark.parametrize('body, message', [
    ({'host': 'http://192.168.1.20'}, 'ACQUA PC'), ({'host': '192.168.1.20:5000'}, 'ACQUA PC'),
    ({'host': 'a b'}, 'ACQUA PC'), ({'token': 'short'}, 'Token'), ({'token': 'has a space'}, 'Token'),
    ({'token': 'x' * 129}, 'Token'),
])
def test_bad_settings_are_refused_and_nothing_changes(rig, body, message):
    resp = rig.client.put('/api/settings/acqua', json=body)
    assert resp.status_code == 400 and resp.get_json()['error'].startswith(message)
    assert services.acqua.view()['host'] == 'acqua.test' and services.acqua.token() == ACQUA_TOKEN


def test_settings_need_the_api_token_when_set(rig, monkeypatch):
    monkeypatch.setattr(services.settings, 'api_token', 'secret')
    assert rig.client.put('/api/settings/acqua', json={'host': 'x'}).status_code == 401
    assert rig.client.put('/api/settings/acqua', json={'host': 'x'},
                          headers={'Authorization': 'Bearer secret'}).status_code == 200


def test_a_broken_settings_file_keeps_the_motion_api_closed(tmp_path):
    path = tmp_path / 'acqua.json'
    path.write_text('{broken', encoding='utf-8')
    link = AcquaLink(str(path))
    assert link.view()['ready'] is False and link.refuse(f'Bearer {ACQUA_TOKEN}')[1] == 503


# ═════════════════════════ failures while moving ═════════════════════════

def test_exceeded_travel_is_an_error_not_done(rig):
    rig.failing['SYMA,450'] = ['Exceeded Max travel.']
    job = motion_finished(rig, motion(rig, {'a.lift': 0.95}).get_json()['job_id'])
    assert job['state'] == 'error' and job['error'].startswith('pi-01 ')
    assert 'SYMA,450' in job['error'] and 'calibrated travel' in job['error']
    assert job['positions'].get('pi-01', {}).get('SYMA') != 450


def test_error_from_the_firmware_is_an_error(rig):
    rig.failing['SYMA,450'] = []                          # the firmware answers just ERROR
    job = motion_finished(rig, motion(rig, {'a.lift': 0.95}).get_json()['job_id'])
    assert job['state'] == 'error' and 'SYMA,450: the firmware answered ERROR' in job['error']


def test_pi_going_offline_mid_job_is_an_error(rig, monkeypatch):
    def offline(device, command, timeout):
        raise pi_client.PiError('Cannot reach pi-01', pi_client.OFFLINE)

    monkeypatch.setattr(pi_client, 'send_command', offline)
    job = motion_finished(rig, motion(rig, {'a.lift': 0.95}).get_json()['job_id'])
    assert job['state'] == 'error' and 'Cannot reach pi-01' in job['error']
