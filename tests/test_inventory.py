"""
deploy/ansible/inventory.yml is the one list of Pis: Ansible deploys from it and the control
center reads the same file (mcc/inventory.py). Nothing is registered or copied, so an address or
a name only ever changes there. And Beszel follows it: when a Pi's agent registers again
(re-flashed Pi: new agent, new system named after the Pi's host name = the inventory name), the
device moves its link to it; the old record is deleted only when it is down and nobody uses it.
"""

import json
import os
import time

import pytest
import yaml

from helpers import FixedInventory
from mcc import pi_client, services
from mcc.beszel import UNLINKED, BeszelSync
from mcc.devices import DeviceStore
from mcc.inventory import CARTS, Inventory, parse_inventory
from mcc.room import RoomError
from mcc.room.jobs import check_devices

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANSIBLE = os.path.join(ROOT, 'deploy', 'ansible')

INVENTORY = """
all:
  vars:
    ansible_user: "{{ inventory_hostname }}"
  children:
    pis:
      hosts:
        pi-01:
          alias: Camera lift cart
          cart: camera-lift
          ansible_host: 192.168.1.58
        pi-02:
          alias: Front ceiling cart
          cart: ceiling
          ansible_host: 192.168.1.33
          pi_port: 5002
        pi-03:
          alias: Rear ceiling cart
          cart: ceiling
          ansible_host: ""
"""


def write(path, text):
    path.write_text(text, encoding='utf-8')
    os.utime(path, (time.time() + 5, time.time() + 5))     # a new mtime even within one tick


# ═════════════════════════ reading inventory.yml ═════════════════════════

def test_the_inventory_is_the_device_list(tmp_path):
    write(tmp_path / 'inventory.yml', INVENTORY)
    pis = Inventory(str(tmp_path / 'inventory.yml')).pis()
    assert list(pis) == ['pi-01', 'pi-02', 'pi-03']
    assert pis['pi-01'] == {'name': 'Camera lift cart', 'cart': 'camera-lift', 'host': '192.168.1.58', 'port': 5000}
    assert pis['pi-02']['port'] == 5002
    assert pis['pi-03']['host'] == ''                                  # No IP yet


def test_an_edit_shows_up_without_a_restart(tmp_path):
    path = tmp_path / 'inventory.yml'
    write(path, INVENTORY)
    inventory = Inventory(str(path))
    assert inventory.pis()['pi-01']['host'] == '192.168.1.58'
    write(path, INVENTORY.replace('192.168.1.58', '192.168.1.60'))
    assert inventory.pis()['pi-01']['host'] == '192.168.1.60'


def test_the_port_comes_from_group_vars_when_not_set(tmp_path):
    (tmp_path / 'group_vars').mkdir()
    write(tmp_path / 'group_vars' / 'all.yml', 'pi_port: 5050\n')
    write(tmp_path / 'inventory.yml', INVENTORY)
    pis = Inventory(str(tmp_path / 'inventory.yml')).pis()
    assert (pis['pi-01']['port'], pis['pi-02']['port']) == (5050, 5002)


def test_register_host_wins_and_jinja_is_ignored():
    doc = yaml.safe_load(INVENTORY)
    hosts = doc['all']['children']['pis']['hosts']
    hosts['pi-01']['register_host'] = '10.0.0.7'
    hosts['pi-03']['register_host'] = '{{ ansible_host }}'
    pis, problems = parse_inventory(doc)
    assert (pis['pi-01']['host'], pis['pi-03']['host'], problems) == ('10.0.0.7', '', [])


@pytest.mark.parametrize('change, problem', [
    (lambda h: h['pi-01'].update(cart='spaceship'), 'pi-01: cart must be one of'),
    (lambda h: h['pi-01'].update(ansible_host='http://192.168.1.58'), 'not a host name'),
    (lambda h: h['pi-01'].update(pi_port='x'), 'not a port number'),
    (lambda h: h['pi-03'].update(ansible_host='192.168.1.58'), 'pi-01 and pi-03 have the same address'),
])
def test_mistakes_are_reported_but_the_pi_stays_listed(change, problem):
    doc = yaml.safe_load(INVENTORY)
    change(doc['all']['children']['pis']['hosts'])
    pis, problems = parse_inventory(doc)
    assert len(pis) == 3 and any(problem in p for p in problems), problems


def test_a_missing_or_broken_file_says_so(tmp_path):
    path = tmp_path / 'inventory.yml'
    inventory = Inventory(str(path))
    assert inventory.pis() == {} and 'not found' in inventory.state()['error']
    write(path, INVENTORY)
    assert len(inventory.pis()) == 3
    write(path, 'all: [unclosed')                     # half-saved edit: keep the last good list
    assert len(inventory.pis()) == 3 and 'Cannot read' in inventory.state()['error']


@pytest.mark.parametrize('name', ['inventory.example.yml', 'inventory.yml'])
def test_the_real_inventories_read_cleanly(name):
    path = os.path.join(ANSIBLE, name)
    if not os.path.exists(path):
        pytest.skip(f'no {name} (inventory.yml is not committed)')
    inventory = Inventory(path)
    pis = inventory.pis()
    assert pis and inventory.state() == {'path': path, 'error': None, 'problems': []}
    assert {p['cart'] for p in pis.values()} <= set(CARTS)


def test_the_page_shows_what_is_wrong_with_the_inventory(rig):
    body = rig.client.get('/api/pis').get_json()
    assert body['inventory'] == {'path': 'inventory.yml (test)', 'error': None, 'problems': []}


# ═════════════════════════ web-page settings, kept apart ═════════════════════════

def test_settings_follow_the_pi_in_and_out_of_the_inventory(tmp_path):
    inventory = FixedInventory('pi-01', 'pi-02')
    store = DeviceStore(str(tmp_path / 's.json'), inventory)
    store.update('pi-02', park={'SXMA': 120})
    inventory.remove('pi-02')
    assert store.get('pi-02') is None and list(store.all()) == ['pi-01']
    assert store.update('pi-02', alternative_name='x') is None
    inventory.set('pi-02', host='192.168.1.40')                   # back, at a new address
    assert store.get('pi-02')['park'] == {'SXMA': 120} and store.get('pi-02')['host'] == '192.168.1.40'


def test_the_old_device_list_hands_over_its_settings_once(tmp_path):
    old = tmp_path / 'pi_config.json'
    old.write_text(json.dumps({'pis': {
        'pi-02': {'host': '172.18.177.104', 'port': 5000, 'name': 'x', 'alternative_name': 'Front',
                  'beszel_system_id': 'abc', 'park': {'SXMA': 5}},
        'Front-ceiling-cart': {'host': '192.168.1.33', 'port': 5000}}}), encoding='utf-8')
    store = DeviceStore(str(tmp_path / 'device_settings.json'), FixedInventory('pi-02'), legacy=str(old))
    pi = store.get('pi-02')
    assert pi['host'] == 'pi-02.test'                             # the address is the inventory's
    assert (pi['alternative_name'], pi['beszel_system_id'], pi['park']) == ('Front', 'abc', {'SXMA': 5})
    saved = json.loads((tmp_path / 'device_settings.json').read_text(encoding='utf-8'))['devices']
    assert list(saved) == ['pi-02']                               # nothing to keep for the other one


# ═════════════════════════ No IP yet: never called, shown as such ═════════════════════════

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
    services.store.inventory.set('pi-05', name='HAT cart', cart='hat')
    return rig


def test_device_list_shows_no_ip(undeployed):
    pis = undeployed.client.get('/api/pis').get_json()['pis']
    assert pis['pi-05']['status'] == pi_client.NO_IP
    assert (pis['pi-05']['host'], pis['pi-05']['name'], pis['pi-05']['cart']) == ('', 'HAT cart', 'hat')
    assert pis['pi-01']['status'] == pi_client.ONLINE


@pytest.mark.parametrize('reported, problem', [
    (None, None),                                  # not online yet: the inventory's cart is all we know
    ('camera-lift', None),
    ('hat', 'inventory.yml says cart: camera-lift, but the Pi runs as hat: deploy it again'),
])
def test_a_pi_running_as_another_cart_is_flagged(rig, monkeypatch, reported, problem):
    """The page locks the controls until the inventory and the Pi agree on the kind of cart."""
    services.store.inventory.set('pi-01', host='10.0.0.1', cart='camera-lift')
    monkeypatch.setitem(services.monitor._info, 'pi-01', {'cart': reported})
    pi = rig.client.get('/api/pis').get_json()['pis']['pi-01']
    assert pi['cart'] == (reported or 'camera-lift')
    assert (pi['cart_problem'] or '').startswith(problem or '') and bool(pi['cart_problem']) == bool(problem)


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


def test_two_pis_at_one_address_are_flagged(rig):
    services.store.inventory.set('pi-03', host='pi-02.test')
    pis = rig.client.get('/api/pis').get_json()['pis']
    assert pis['pi-02']['same_address_as'] == ['pi-03'] and pis['pi-03']['same_address_as'] == ['pi-02']
    assert 'same_address_as' not in pis['pi-01']


# ═════════════════════════ Beszel follows the inventory ═════════════════════════

class FakeHub:
    """Stands in for BeszelClient: a dict of system records; records renames and deletes."""
    configured = True

    def __init__(self, *systems):
        self.records = {s['id']: dict(s) for s in systems}
        self.deleted = []

    def systems(self):
        return [dict(s) for s in self.records.values()]

    def rename_system(self, system_id, name):
        self.records[system_id]['name'] = name

    def delete_system(self, system_id):
        self.deleted.append(system_id)
        del self.records[system_id]


def system(sid, name, status='up', host=''):
    return {'id': sid, 'name': name, 'status': status, 'host': host}


@pytest.fixture
def hub(rig, monkeypatch):
    """rig + a Beszel sync on a fake hub; call hub.set(*systems) first, hub.sync() to run."""
    class Hub:
        fake = None

        def set(self, *systems):
            self.fake = FakeHub(*systems)
            self.sync = BeszelSync(self.fake, services.store)
            monkeypatch.setattr(services, 'health', self.sync)
            self.sync.sync_once()

        def link(self, device_id, sid, name=None):
            services.store.update(device_id, beszel_system_id=sid, beszel_name=name or '')
    return Hub()


# ═════════════════════════ Beszel: the Pi's agent registered again ═════════════════════════

def test_a_reflashed_pi_moves_to_its_new_agent_and_the_dead_record_goes(hub):
    services.store.inventory.set('pi-02', host='pi-02.test', name='Front ceiling cart')
    hub.set(system('old', 'Front ceiling cart', 'down'))
    hub.link('pi-02', 'old', 'Front ceiling cart')

    hub.fake.records['new'] = system('new', 'pi-02')           # the new agent registers
    hub.sync.sync_once()

    assert services.store.get('pi-02')['beszel_system_id'] == 'new'
    assert hub.fake.records['new']['name'] == 'Front ceiling cart'   # renamed like any first link
    assert hub.fake.deleted == ['old']
    assert hub.sync.unlinked(services.store.all()) == []

    hub.sync.sync_once()                                      # stable from then on
    assert services.store.get('pi-02')['beszel_system_id'] == 'new' and hub.fake.deleted == ['old']


def test_an_agent_that_works_is_never_replaced(hub):
    hub.set(system('cur', 'pi-02'), system('dup', 'pi-02-again'))
    assert services.store.get('pi-02')['beszel_system_id'] == 'cur'
    hub.fake.records['dup']['name'] = 'pi-02'                 # a second record with the Pi's name
    hub.sync.sync_once()
    assert services.store.get('pi-02')['beszel_system_id'] == 'cur'
    assert hub.fake.deleted == []


def test_a_new_record_that_is_down_is_not_taken(hub):
    hub.set(system('old', 'pi-02', 'down'))
    hub.link('pi-02', 'old')
    hub.sync.sync_once()                                      # renames 'old' to the device name
    hub.fake.records['stale'] = system('stale', 'pi-02', 'down')
    hub.sync.sync_once()
    assert services.store.get('pi-02')['beszel_system_id'] == 'old' and hub.fake.deleted == []


@pytest.mark.parametrize('old_status', ['paused', 'pending', ''])
def test_the_old_record_is_kept_unless_it_is_down(hub, old_status):
    hub.set(system('old', 'Old name', old_status))
    hub.link('pi-02', 'old', 'Old name')
    hub.fake.records['new'] = system('new', 'pi-02')
    hub.sync.sync_once()
    assert services.store.get('pi-02')['beszel_system_id'] == 'new'
    assert hub.fake.deleted == [] and 'old' in hub.fake.records


def test_a_device_unlinked_on_purpose_stays_unlinked(hub):
    hub.set()
    hub.link('pi-02', UNLINKED)
    hub.fake.records['new'] = system('new', 'pi-02')
    hub.sync.sync_once()
    assert services.store.get('pi-02')['beszel_system_id'] == UNLINKED


def test_a_failed_delete_only_keeps_the_old_record(hub, monkeypatch):
    from mcc.beszel import BeszelError
    hub.set(system('old', 'Old name', 'down'))
    hub.link('pi-02', 'old', 'Old name')
    hub.fake.records['new'] = system('new', 'pi-02')
    monkeypatch.setattr(hub.fake, 'delete_system', lambda sid: (_ for _ in ()).throw(BeszelError('hub said no')))
    hub.sync.sync_once()
    assert services.store.get('pi-02')['beszel_system_id'] == 'new' and 'old' in hub.fake.records
