"""
The deploy inventory (deploy/ansible/inventory.yml) is the truth:
  - PUT /api/pi/<id> (Ansible) takes the address: other entries at that host:port are removed
    (added by hand) or lose their address (fleet Pis), so one Pi is never listed twice
  - Beszel: when a Pi's agent registers again (re-flashed Pi: new agent, new system named after
    the Pi's host name = the inventory name), the device moves its link to it and the old record
    is deleted, but only when it is down and nobody else uses it
"""

import pytest

from mcc import services
from mcc.beszel import UNLINKED, BeszelSync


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
    h = Hub()
    h.rig = rig
    return h


def put(rig, pi_id, host, name=None):
    return rig.client.put(f'/api/pi/{pi_id}', json={'host': host, 'port': 5000, 'name': name or pi_id})


# ═════════════════════════ Beszel: the Pi's agent registered again ═════════════════════════

def test_a_reflashed_pi_moves_to_its_new_agent_and_the_dead_record_goes(hub):
    services.store.update('pi-02', name='Front ceiling cart')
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


# ═════════════════════════ PUT: the inventory takes the address ═════════════════════════

def test_an_entry_added_by_hand_for_the_same_pi_is_replaced(hub):
    hub.set(system('agent', 'Front-ceiling-cart'), system('dead', 'pi-02 before', 'down'))
    services.store.add('Front-ceiling-cart', {'host': '192.168.1.33', 'port': 5000, 'park': {'SXMA': 120}})
    hub.link('Front-ceiling-cart', 'agent', 'Front-ceiling-cart')
    hub.link('pi-02', 'dead', 'pi-02 before')

    resp = put(hub.rig, 'pi-02', '192.168.1.33', 'Front ceiling cart')
    body = resp.get_json()
    assert resp.status_code == 200 and body['removed'] == ['Front-ceiling-cart'] and body['cleared'] == []
    assert body['same_address_as'] == []
    assert services.store.get('Front-ceiling-cart') is None
    pi = services.store.get('pi-02')
    assert pi['host'] == '192.168.1.33'
    assert pi['beszel_system_id'] == 'agent' and pi['park'] == {'SXMA': 120.0}   # handed over
    assert hub.fake.deleted == ['dead']                                        # its dead record went


def test_a_working_link_is_not_handed_over(hub):
    hub.set(system('mine', 'pi-02'), system('extra', 'Extra'))
    services.store.update('pi-02', park={'SXMA': 5})
    services.store.add('extra', {'host': '192.168.1.33', 'port': 5000, 'park': {'SXMA': 9}})
    hub.link('extra', 'extra', 'Extra')
    assert put(hub.rig, 'pi-02', '192.168.1.33').get_json()['removed'] == ['extra']
    pi = services.store.get('pi-02')
    assert pi['beszel_system_id'] == 'mine' and pi['park'] == {'SXMA': 5.0}
    assert hub.fake.deleted == []      # the extra entry's system is just unlinked now


def test_the_fleet_pi_that_had_the_ip_before_loses_it(rig):
    """DHCP gave pi-01's old address to pi-02: pi-01 shows "No IP yet" until it is deployed again."""
    services.store.upsert('pi-01', {'host': '192.168.1.217', 'port': 5000})
    resp = put(rig, 'pi-02', '192.168.1.217')
    assert resp.get_json()['cleared'] == ['pi-01'] and resp.get_json()['removed'] == []
    assert services.store.get('pi-01')['host'] == '' and services.store.get('pi-01') is not None
    assert rig.client.get('/api/pis').get_json()['pis']['pi-01']['status'] == 'no-ip'
    # and pi-01's own deploy puts it back at its new address
    assert put(rig, 'pi-01', '192.168.1.58').get_json()['cleared'] == []
    assert services.store.get('pi-01')['host'] == '192.168.1.58'


def test_an_ip_change_follows_the_inventory(rig):
    put(rig, 'pi-02', '192.168.1.33')
    resp = put(rig, 'pi-02', '192.168.1.40')
    assert resp.status_code == 200 and services.store.get('pi-02')['host'] == '192.168.1.40'
    assert resp.get_json()['removed'] == resp.get_json()['cleared'] == []


def test_an_entry_running_a_command_is_left_alone_and_flagged(rig, monkeypatch):
    services.store.add('extra', {'host': '192.168.1.33', 'port': 5000})
    monkeypatch.setattr(services.monitor, 'running', lambda device_id: device_id == 'extra')
    body = put(rig, 'pi-02', '192.168.1.33').get_json()
    assert body['removed'] == [] and body['same_address_as'] == ['extra']
    assert services.store.get('extra') is not None


def test_without_a_readable_fleet_nothing_is_removed(rig, monkeypatch, tmp_path):
    monkeypatch.setattr(services, 'FLEET', str(tmp_path / 'missing.json'))
    services.store.add('extra', {'host': '192.168.1.33', 'port': 5000})
    body = put(rig, 'pi-02', '192.168.1.33').get_json()
    assert body['cleared'] == ['extra'] and services.store.get('extra')['host'] == ''


def test_another_port_is_another_service(rig):
    services.store.add('other', {'host': '192.168.1.33', 'port': 5001})
    assert put(rig, 'pi-02', '192.168.1.33').get_json()['removed'] == []
    assert services.store.get('other')['host'] == '192.168.1.33'

