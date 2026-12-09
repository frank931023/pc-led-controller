"""
The seven Pis of the room (mcc/fleet.json): always listed, even before they have an IP
address, and shown as "No IP yet" instead of being called.
"""
import json
import os

import pytest

from mcc import pi_client, services
from mcc.devices import DeviceStore
from mcc.fleet import CARTS, FleetError, load_fleet, parse_fleet
from mcc.room import RoomError
from mcc.room.jobs import check_devices

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FLEET = [{'id': 'pi-01', 'name': 'Camera lift cart', 'cart': 'camera-lift'},
         {'id': 'pi-03', 'name': 'Rear ceiling cart', 'cart': 'ceiling'}]


# ════════════════════════════════════════════════════════════════════════════
#  fleet.json
# ════════════════════════════════════════════════════════════════════════════

def test_bundled_fleet_is_the_seven_carts():
    fleet = load_fleet(services.FLEET)
    assert [p['id'] for p in fleet] == [f'pi-0{i}' for i in range(1, 8)]
    assert [p['name'] for p in fleet] == [
        'Camera lift cart', 'Front ceiling cart', 'Rear ceiling cart', 'Dixie cart',
        'HAT cart', 'Front table cart', 'Rear table cart']
    assert {p['cart'] for p in fleet} == set(CARTS)


@pytest.mark.parametrize('name', ['inventory.example.yml', 'inventory.yml'])
def test_bundled_fleet_matches_the_deploy_inventory(name):
    """fleet.json and Ansible's inventory must name the same Pis the same way."""
    yaml = pytest.importorskip('yaml')
    path = os.path.join(ROOT, 'deploy', 'ansible', name)
    if not os.path.exists(path):
        pytest.skip(f'no {name} (inventory.yml is not committed)')
    with open(path, encoding='utf-8') as f:
        hosts = yaml.safe_load(f)['all']['children']['pis']['hosts']
    inventory = {h: (v['alias'], v['cart']) for h, v in hosts.items()}
    fleet = {p['id']: (p['name'], p['cart']) for p in load_fleet(services.FLEET)}
    if name == 'inventory.yml':
        assert inventory == fleet
    else:                                               # the template shows a few of them
        assert inventory and all(fleet.get(h) == v for h, v in inventory.items())


def test_parse_fleet_accepts_a_valid_list():
    assert parse_fleet({'pis': [{'id': 'pi-01', 'name': ' Camera lift cart ', 'cart': 'camera-lift'}]}) == \
        [{'id': 'pi-01', 'name': 'Camera lift cart', 'cart': 'camera-lift'}]


@pytest.mark.parametrize('data, message', [
    ({}, 'needs a "pis" list'),
    ([], 'needs a "pis" list'),
    ({'pis': ['pi-01']}, 'not an object'),
    ({'pis': [{'id': 'bad id!', 'name': 'x', 'cart': 'hat'}]}, 'id missing, invalid or repeated'),
    ({'pis': [{'id': 'pi-01', 'name': 'a', 'cart': 'hat'}, {'id': 'pi-01', 'name': 'b', 'cart': 'hat'}]},
     'repeated'),
    ({'pis': [{'id': 'pi-01', 'name': '  ', 'cart': 'hat'}]}, 'name must be'),
    ({'pis': [{'id': 'pi-01', 'name': 'x' * 200, 'cart': 'hat'}]}, 'name must be'),
    ({'pis': [{'id': 'pi-01', 'name': 'x', 'cart': 'mega'}]}, 'cart must be one of'),
])
def test_parse_fleet_rejects(data, message):
    with pytest.raises(FleetError, match=message):
        parse_fleet(data)


# ════════════════════════════════════════════════════════════════════════════
#  DeviceStore.ensure
# ════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def store(tmp_path):
    return DeviceStore(str(tmp_path / 'pi_config.json'), {})


def test_missing_pis_are_added_without_an_address(store):
    assert store.ensure(FLEET) == ['pi-01', 'pi-03']
    pi = store.get('pi-03')
    assert (pi['host'], pi['name'], pi['cart']) == ('', 'Rear ceiling cart', 'ceiling')


def test_what_was_set_by_hand_is_kept(store):
    store.upsert('pi-01', {'host': '10.0.0.5', 'port': 5001, 'name': 'My camera', 'alternative_name': 'cam'})
    store.ensure(FLEET)
    pi = store.get('pi-01')
    assert (pi['host'], pi['port'], pi['name'], pi['alternative_name']) == ('10.0.0.5', 5001, 'My camera', 'cam')
    assert pi['cart'] == 'camera-lift'                      # was empty: filled in


def test_bare_id_names_get_the_fleet_name(store):
    store.upsert('pi-01', {'host': '10.0.0.5', 'name': 'pi-01', 'alternative_name': 'pi-01'})
    store.ensure(FLEET)
    pi = store.get('pi-01')
    assert (pi['name'], pi['alternative_name']) == ('Camera lift cart', '')


def test_nothing_is_written_when_nothing_changes(store, tmp_path):
    store.ensure(FLEET)
    path = tmp_path / 'pi_config.json'
    before = path.stat().st_mtime_ns
    assert store.ensure(FLEET) == []
    assert path.stat().st_mtime_ns == before


def test_ensure_survives_a_restart(store, tmp_path):
    store.ensure(FLEET)
    again = DeviceStore(str(tmp_path / 'pi_config.json'), {})
    assert sorted(again.all()) == ['pi-01', 'pi-03'] and again.get('pi-01')['host'] == ''
    assert json.loads((tmp_path / 'pi_config.json').read_text(encoding='utf-8'))


# ════════════════════════════════════════════════════════════════════════════
#  No IP yet: never called, shown as such
# ════════════════════════════════════════════════════════════════════════════

def test_pi_client_refuses_without_calling(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError('no request may be sent')
    monkeypatch.setattr(pi_client.requests, 'request', no_network)
    with pytest.raises(pi_client.PiError) as e:
        pi_client.send_command({'host': '', 'port': 5000}, 'SXH', 10)
    assert (e.value.pi_status, e.value.http_status) == (pi_client.NO_IP, 503)
    assert pi_client.probe({'host': '', 'port': 5000}).status == pi_client.NO_IP


@pytest.fixture
def undeployed(rig):
    services.store.ensure([{'id': 'pi-05', 'name': 'HAT cart', 'cart': 'hat'}])
    return rig


def test_device_list_shows_no_ip(undeployed):
    pis = undeployed.client.get('/api/pis').get_json()['pis']
    assert pis['pi-05']['status'] == pi_client.NO_IP
    assert (pis['pi-05']['host'], pis['pi-05']['name'], pis['pi-05']['cart']) == ('', 'HAT cart', 'hat')
    assert pis['pi-01']['status'] == pi_client.ONLINE


def test_device_status_stays_no_ip_whatever_the_monitor_says(undeployed):
    services.monitor.set('pi-05', pi_client.ONLINE)
    assert undeployed.client.get('/api/pis').get_json()['pis']['pi-05']['status'] == pi_client.NO_IP


@pytest.mark.parametrize('method, path', [('POST', '/api/pi/pi-05/test'), ('GET', '/api/pi/pi-05/commands')])
def test_calls_to_a_pi_without_ip_are_refused(undeployed, method, path):
    resp = undeployed.client.open(path, method=method)
    assert resp.status_code == 503 and 'No IP address yet' in resp.get_json()['error']


def test_jobs_name_the_pi_without_ip(undeployed):
    with pytest.raises(RoomError) as e:
        check_devices(['pi-01', 'pi-05'])
    assert e.value.problems == ['pi-05 has no IP address yet (not deployed)']


# ═════════════════════════ one Pi, one device ═════════════════════════

def test_adding_a_second_device_for_the_same_pi_is_refused(rig):
    resp = rig.client.post('/api/pi', json={'pi_id': 'Front-ceiling-cart', 'host': 'PI-02.test', 'port': 5000})
    assert resp.status_code == 400 and 'already pi-02' in resp.get_json()['error']
    assert services.store.get('Front-ceiling-cart') is None
    # same host, another port: a different service, allowed
    assert rig.client.post('/api/pi', json={'pi_id': 'other', 'host': 'pi-02.test', 'port': 5001}).status_code == 200


def test_a_duplicate_is_flagged_until_ansible_registers_the_pi(rig):
    """A device added by hand for the same Pi (e.g. from an older version, which allowed it): both
    are listed, each says which one it duplicates, and the next deploy of that Pi (PUT) removes
    the extra one (tests/test_inventory.py has the rules)."""
    services.store.add('Front-ceiling-cart', {'host': 'pi-02.test', 'port': 5000})
    pis = rig.client.get('/api/pis').get_json()['pis']
    assert pis['pi-02']['same_address_as'] == ['Front-ceiling-cart']
    assert pis['Front-ceiling-cart']['same_address_as'] == ['pi-02']
    assert 'same_address_as' not in pis['pi-01']
    resp = rig.client.put('/api/pi/pi-02', json={'host': 'pi-02.test', 'port': 5000, 'name': 'Front ceiling cart'})
    assert resp.status_code == 200 and resp.get_json()['removed'] == ['Front-ceiling-cart']
    pis = rig.client.get('/api/pis').get_json()['pis']
    assert 'Front-ceiling-cart' not in pis and 'same_address_as' not in pis['pi-02']


def test_devices_without_an_ip_are_never_duplicates(rig):
    services.store.upsert('pi-03', {'host': '', 'port': 5000})
    services.store.upsert('pi-04', {'host': '', 'port': 5000})
    pis = rig.client.get('/api/pis').get_json()['pis']
    assert 'same_address_as' not in pis['pi-03'] and 'same_address_as' not in pis['pi-04']
