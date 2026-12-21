"""
Tests for the PC control center. No Pi or Beszel hub needed: pi_client is replaced
by fakes and the background threads are not started.

Run:  pip install -r requirements.txt pytest && python -m pytest
"""
import json
import time

import pytest
import requests

import app as entry
from mcc import pi_client, services
from mcc.alerts import DEFAULT_RULES, AlertEngine, over_limits
from mcc.beszel import BeszelClient, BeszelSync
from mcc.devices import DeviceStore
from helpers import FixedInventory
from mcc.monitor import StatusMonitor

DEVICE = {'host': 'pi-01.test', 'port': 5000, 'name': 'pi-01'}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(services, 'store', DeviceStore(str(tmp_path / 'device_settings.json'), FixedInventory('pi-01')))
    monitor = StatusMonitor(services.store)
    monkeypatch.setattr(monitor, 'start', lambda: None)
    monkeypatch.setattr(monitor, 'check_soon', lambda device_id: None)
    monkeypatch.setattr(services, 'monitor', monitor)
    monkeypatch.setattr(services.settings, 'api_token', '')
    entry.app.config['TESTING'] = True
    return entry.app.test_client()


@pytest.fixture
def sent(monkeypatch):
    """Records commands sent to Pis and answers OK."""
    calls = []

    def fake_send(device, command, timeout):
        calls.append({'command': command, 'timeout': timeout})
        return {'arduino_result': 'OK', 'arduino_response': ['OK']}

    monkeypatch.setattr(pi_client, 'send_command', fake_send)
    return calls


# ----- device list -----

def test_web_settings_are_kept_apart_from_the_inventory(tmp_path):
    inventory = FixedInventory('pi-01')
    store = DeviceStore(str(tmp_path / 'c.json'), inventory)
    store.update('pi-01', alternative_name='Left rail', beszel_system_id='abc')
    inventory.set('pi-01', host='10.0.0.9')                    # inventory.yml edited
    device = store.get('pi-01')
    assert (device['host'], device['alternative_name'], device['beszel_system_id']) == ('10.0.0.9', 'Left rail', 'abc')
    saved = json.loads((tmp_path / 'c.json').read_text(encoding='utf-8'))['devices']['pi-01']
    assert 'host' not in saved and 'name' not in saved           # nothing from the inventory is copied
    with pytest.raises(ValueError):
        store.update('pi-01', host='10.0.0.1')                   # only inventory.yml changes addresses


def test_there_is_no_api_to_add_or_remove_pis(client):
    """The list is inventory.yml: no POST / PUT / DELETE that would keep a second copy."""
    assert client.post('/api/pi', json={'pi_id': 'x', **DEVICE}).status_code in (404, 405)
    assert client.put('/api/pi/pi-01', json=DEVICE).status_code == 405
    assert client.delete('/api/pi/pi-01').status_code == 405
    assert client.patch('/api/pi/nope', json={'alternative_name': 'x'}).status_code == 404


def test_lists_what_the_inventory_has(client):
    assert list(client.get('/api/pis').get_json()['pis']) == ['pi-01']


# ----- timeouts -----

def test_command_without_timeout_uses_the_pis_default(client, sent):
    services.monitor._apply('pi-01', pi_client.Probe('online', {'command_timeout': 130, 'max_command_timeout': 300}), 0)
    assert client.post('/api/pi/pi-01/command', json={'command': 'SXC'}).status_code == 200
    assert sent == [{'command': 'SXC', 'timeout': 130}]


def test_command_without_timeout_before_first_check_uses_pc_default(client, sent):
    client.post('/api/pi/pi-01/command', json={'command': 'SXC'})
    assert sent[0]['timeout'] == services.settings.default_command_timeout


def test_timeout_limit_follows_the_pi(client, sent):
    services.monitor._apply('pi-01', pi_client.Probe('online', {'command_timeout': 130, 'max_command_timeout': 200}), 0)
    assert client.post('/api/pi/pi-01/command', json={'command': 'SXC', 'timeout': 200}).status_code == 200
    resp = client.post('/api/pi/pi-01/command', json={'command': 'SXC', 'timeout': 250})
    assert resp.status_code == 400 and '200' in resp.get_json()['error']


def test_http_wait_is_longer_than_the_pi_timeout(monkeypatch):
    seen = {}

    def fake_request(method, url, timeout, **kwargs):
        seen.update(timeout=timeout, body=kwargs['json'])
        raise requests.exceptions.ConnectionError()

    monkeypatch.setattr(requests, 'request', fake_request)
    with pytest.raises(pi_client.PiError):
        pi_client.send_command(DEVICE, 'SXC', 130)
    assert seen['body'] == {'command': 'SXC', 'timeout': 130}
    assert seen['timeout'] > 130


@pytest.mark.parametrize('error, status, message', [
    (requests.exceptions.Timeout(), 504, 'Pi did not answer in time'),
    (requests.exceptions.ConnectionError(), 502, 'Cannot reach Pi: ConnectionError'),
])
def test_an_unreachable_pi_is_offline_with_its_http_status(monkeypatch, error, status, message):
    def fail(*args, **kwargs):
        raise error
    monkeypatch.setattr(requests, 'request', fail)
    with pytest.raises(pi_client.PiError) as e:
        pi_client.send_command(DEVICE, 'SXC', 10)
    assert (str(e.value), e.value.pi_status, e.value.http_status) == (message, pi_client.OFFLINE, status)


def test_a_pi_without_an_address_is_not_asked(monkeypatch):
    monkeypatch.setattr(requests, 'request', lambda *a, **k: pytest.fail('asked a Pi with no address'))
    with pytest.raises(pi_client.PiError) as e:
        pi_client.send_command({**DEVICE, 'host': ''}, 'SXC', 10)
    assert (e.value.pi_status, e.value.http_status) == (pi_client.NO_IP, 503)


# ----- busy -----

class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code, self._body, self.text = status_code, body, json.dumps(body)

    def json(self):
        return self._body


def test_pi_409_is_reported_as_busy(monkeypatch):
    monkeypatch.setattr(requests, 'request', lambda *a, **k: FakeResponse(
        409, {'status': 'error', 'error': 'BUSY', 'running': {'command': 'SXC', 'seconds': 3}}))
    with pytest.raises(pi_client.PiError) as e:
        pi_client.send_command(DEVICE, 'SYC', 130)
    assert (e.value.pi_status, e.value.http_status) == (pi_client.BUSY, 409)
    assert 'SXC' in str(e.value)


def test_probe_reads_busy_and_info(monkeypatch):
    monkeypatch.setattr(requests, 'request', lambda *a, **k: FakeResponse(200, {
        'status': 'success', 'arduino_status': 'busy', 'running': {'command': 'SXC', 'seconds': 3},
        'command_timeout': 130, 'max_command_timeout': 300, 'app_version': 'main@abc1234'}))
    probe = pi_client.probe(DEVICE)
    assert probe.status == pi_client.BUSY
    assert probe.info['app_version'] == 'main@abc1234'


def test_remote_command_shows_as_running(client):
    services.monitor._apply('pi-01', pi_client.Probe('busy', {'running': {'command': 'SXC', 'seconds': 3}}), 0)
    pi = client.get('/api/pis').get_json()['pis']['pi-01']
    assert (pi['status'], pi['running']) == ('busy', 'SXC')

    services.monitor.set('pi-01', pi_client.ONLINE)       # finished
    assert client.get('/api/pis').get_json()['pis']['pi-01']['running'] is None


# ----- catalog -----

def test_command_catalog_is_proxied(client, monkeypatch):
    monkeypatch.setattr(pi_client, 'commands', lambda device: {
        'status': 'success', 'cart': 'camera-lift', 'cart_label': 'Camera lift cart', 'groups': [],
        'home_sequence': ['SXH'], 'default_timeout': 130})
    body = client.get('/api/pi/pi-01/commands').get_json()
    assert body['home_sequence'] == ['SXH'] and body['default_timeout'] == 130
    assert body['cart'] == 'camera-lift' and body['cart_label'] == 'Camera lift cart'


# ----- health history -----

STATS_RECORD = {'created': '2026-01-02 03:04:05.678Z',
                'stats': {'cpu': 12.5, 'mp': 40.1, 'dp': 7.7, 't': {'cpu_thermal': 51.2, 'rp1': 49.0},
                          'la': [0.42, 0.3, 0.2]}}


@pytest.fixture
def beszel(monkeypatch):
    """A configured Beszel client that knows one system, 'sys1', and records requests."""
    calls = []
    hub = BeszelClient('http://hub.test', 'a@b.c', 'pw')

    def fake_request(method, path, **kwargs):
        calls.append(kwargs.get('params'))
        return {'items': [STATS_RECORD, {'created': '2026-01-02 03:05:05.678Z', 'stats': {'cpu': 3}}]}

    monkeypatch.setattr(hub, '_request', fake_request)
    sync = BeszelSync(hub, services.store)
    monkeypatch.setattr(sync, 'start', lambda: None)
    monkeypatch.setattr(sync, '_systems', {'sys1': {'id': 'sys1'}})
    monkeypatch.setattr(services, 'health', sync)
    return calls


def test_health_history_is_converted_for_the_charts(client, beszel):
    services.store.update('pi-01', beszel_system_id='sys1')

    body = client.get('/api/pi/pi-01/health/history?range=24h').get_json()
    assert body['range'] == '24h' and body['interval'] == 1200 and body['to'] - body['from'] == 86400
    assert '1h' in body['ranges'] and '30d' in body['ranges']
    first, second = body['points']
    assert first == {'t': 1767323045, 'cpu': 12.5, 'mem': 40.1, 'disk': 7.7, 'temp': 51.2, 'load': 0.42}
    assert second['cpu'] == 3 and second['temp'] is None and second['load'] is None
    assert "system='sys1' && type='20m'" in beszel[0]['filter']


def test_health_history_errors(client, beszel):
    assert client.get('/api/pi/nope/health/history').status_code == 404
    assert client.get('/api/pi/pi-01/health/history?range=5y').status_code == 400
    assert client.get('/api/pi/pi-01/health/history').get_json()['error'] == 'Not linked to a monitoring agent'


# ----- API token -----

def test_token_protects_writes_only(client, monkeypatch):
    monkeypatch.setattr(services.settings, 'api_token', 's3cret')
    assert client.get('/api/pis').status_code == 200
    rename = {'alternative_name': 'Left rail'}
    assert client.patch('/api/pi/pi-01', json=rename).status_code == 401
    assert client.patch('/api/pi/pi-01', json=rename, headers={'Authorization': 'Bearer nope'}).status_code == 401
    ok = client.patch('/api/pi/pi-01', json=rename, headers={'Authorization': 'Bearer s3cret'})
    assert ok.status_code == 200
    assert client.get('/api/beszel/agent-env').status_code == 401
    assert client.get('/api/health').get_json()['auth_required'] is True


# ----- parking position -----

def test_park_is_saved_validated_and_kept_on_upsert(client):
    body = client.patch('/api/pi/pi-01', json={'park': {'SXMA': 200, 'RM': -90.5, 'SZMA': None}}).get_json()
    assert body['pi']['park'] == {'SXMA': 200, 'RM': -90.5}       # None = leave that axis at home

    bad = client.patch('/api/pi/pi-01', json={'park': {'SXMA': 'far'}})
    assert bad.status_code == 400 and 'SXMA' in bad.get_json()['error']
    assert client.patch('/api/pi/pi-01', json={'park': [1, 2]}).status_code == 400
    assert client.patch('/api/pi/pi-01', json={}).status_code == 400

    # A deploy tool re-applying its inventory must not wipe what the UI set.
    assert services.store.get('pi-01')['park'] == {'SXMA': 200, 'RM': -90.5}

    assert client.patch('/api/pi/pi-01', json={'park': {}}).get_json()['pi']['park'] == {}


# ----- alerts -----

def test_alert_fires_after_two_samples_then_resolves(tmp_path, monkeypatch):
    posted = []
    monkeypatch.setattr('mcc.alerts.requests.post', lambda url, json, timeout: posted.append(json['text'])
                        or type('R', (), {'raise_for_status': lambda self: None})())
    engine = AlertEngine(str(tmp_path / 'alerts.json'))
    engine.update({'webhook_url': 'https://hooks.test/x'})
    devices = {'pi-01': {'name': 'pi-01', 'alternative_name': 'Left rail'}}
    hot = {'pi-01': {'status': 'up', 'cpu': 97, 'mem': 10, 'disk': 10, 'temp': None}}
    calm = {'pi-01': {'status': 'up', 'cpu': 5, 'mem': 10, 'disk': 10, 'temp': None}}

    engine.evaluate(devices, hot)
    assert engine.active() == []                      # one spike is not enough
    engine.evaluate(devices, hot)
    [alert] = engine.active()
    assert alert['rule'] == 'cpu' and 'Left rail: CPU 97%' in alert['text']

    engine.evaluate(devices, calm)
    assert engine.active() == []
    kinds = [e['kind'] for e in engine.state()['events']]
    assert kinds == ['resolved', 'fired']             # newest first

    for _ in range(50):                               # webhook posts run on threads
        if len(posted) == 2:
            break
        time.sleep(0.02)
    assert posted[0].startswith('🔴') and posted[1].startswith('✅')


def test_agent_down_alert_and_disabled_rules(tmp_path):
    engine = AlertEngine(str(tmp_path / 'alerts.json'))
    engine.update({'rules': {'cpu': {'enabled': False, 'threshold': 50}}})
    devices = {'pi-01': {'name': 'pi-01'}}
    down = {'pi-01': {'status': 'down', 'cpu': 99}}
    hot = {'pi-01': {'status': 'up', 'cpu': 99}}
    for _ in range(2):
        engine.evaluate(devices, down)
    assert [a['rule'] for a in engine.active()] == ['agent_down']   # stale CPU ignored while down
    for _ in range(2):
        engine.evaluate(devices, hot)
    assert engine.active() == []                                    # cpu rule switched off


def test_over_limits_fires_at_the_threshold_and_skips_what_it_cannot_judge():
    devices = {'pi-01': {'name': 'pi-01'}, 'pi-02': {'name': 'pi-02'}, 'pi-03': {'name': 'pi-03'}}
    health = {
        'pi-01': {'status': 'up', 'cpu': 90, 'mem': 89.9, 'disk': None, 'temp': 80},   # at the limit fires
        'pi-02': {'status': 'down', 'cpu': 99},                                          # only agent_down
        'pi-03': {'status': 'pending', 'cpu': 99},                                       # not judged
        'pi-04': {'status': 'up', 'cpu': 99},                                            # not a device (removed)
        'pi-05': None,
    }
    firing = over_limits(DEFAULT_RULES, devices, health)
    assert sorted(firing) == [('pi-01', 'cpu'), ('pi-01', 'temp'), ('pi-02', 'agent_down')]
    assert firing[('pi-01', 'cpu')] == ('pi-01: CPU 90% (limit 90%)', 90)
    assert firing[('pi-02', 'agent_down')] == ('pi-02: monitoring agent is down', None)


def test_over_limits_with_agent_down_switched_off_ignores_a_down_agent():
    rules = {**DEFAULT_RULES, 'agent_down': {'enabled': False}}
    assert over_limits(rules, {'pi-01': {'name': 'pi-01'}}, {'pi-01': {'status': 'down', 'cpu': 99}}) == {}


def test_alert_api_validates_and_saves(client, tmp_path, monkeypatch):
    monkeypatch.setattr(services, 'alerts', AlertEngine(str(tmp_path / 'alerts.json')))
    assert client.put('/api/alerts', json={'rules': {'cpu': {'threshold': 0}}}).status_code == 400
    assert client.put('/api/alerts', json={'webhook_url': 'ftp://x'}).status_code == 400
    ok = client.put('/api/alerts', json={'rules': {'temp': {'enabled': True, 'threshold': 75}}})
    assert ok.status_code == 200
    saved = json.loads((tmp_path / 'alerts.json').read_text(encoding='utf-8'))
    assert saved['rules']['temp']['threshold'] == 75
    assert client.post('/api/alerts/test').status_code == 400          # no webhook URL yet
    assert client.get('/api/pis').get_json()['alerts'] == []


def test_containers_are_proxied(client, beszel, monkeypatch):
    services.store.update('pi-01', beszel_system_id='sys1')
    monkeypatch.setattr(services.health.client, '_request', lambda method, path, **kw: {'items': [
        {'name': 'beszel-agent', 'image': 'henrygd/beszel-agent', 'status': 'Up 2 hours', 'health': 0,
         'cpu': 0.4, 'memory': 12.5, 'updated': 1767323045000},
        {'name': 'pi-arduino-controller', 'image': 'ghcr.io/x/pi', 'status': 'Up 2 hours', 'health': 2,
         'cpu': 3.1, 'memory': 48.0, 'updated': 1767323045000}]})
    body = client.get('/api/pi/pi-01/containers').get_json()
    assert [c['name'] for c in body['containers']] == ['pi-arduino-controller', 'beszel-agent']   # busiest first
    assert body['containers'][0]['health'] == 'healthy' and body['containers'][1]['health'] is None


# ----- the Pi's command log (the Devices page's command list) -----

def test_command_log_is_passed_through(client, monkeypatch):
    entry = {'id': 3, 'command': 'RB', 'at': 1.0, 'lines': ['turning'], 'result': None, 'error': None,
             'seconds': 4.2, 'running': True}
    monkeypatch.setattr(pi_client, 'command_log', lambda device: {'log': [entry], 'running': {'command': 'RB'},
                                                                   'now': 5.0})
    body = client.get('/api/pi/pi-01/log').get_json()
    assert (body['log'], body['running'], body['now']) == ([entry], {'command': 'RB'}, 5.0)


@pytest.mark.parametrize('error, status, outdated', [
    (pi_client.PiError('Pi returned HTTP 404', None, 502, pi_http=404), 404, True),
    (pi_client.PiError('Cannot reach Pi: ConnectionError', pi_client.OFFLINE, 502), 502, None),
])
def test_command_log_errors(client, monkeypatch, error, status, outdated):
    def failing(device):
        raise error
    monkeypatch.setattr(pi_client, 'command_log', failing)
    resp = client.get('/api/pi/pi-01/log')
    assert resp.status_code == status and resp.get_json().get('outdated') is outdated
    assert client.get('/api/pi/nope/log').status_code == 404
