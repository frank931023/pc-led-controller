"""
Data safety of the files in data/: a failed write never leaves half a file or loses the old one, a
hand-broken settings file never empties the settings, a save that fails changes nothing in memory.
"""
import json
import os

import pytest

from helpers import FixedInventory
from mcc import devices as devices_module
from mcc.devices import DeviceStore, StoreError
from mcc.storage import write_json_atomic


def test_a_failed_write_keeps_the_old_file_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / 'settings.json'
    write_json_atomic(str(path), {'ok': 1})
    with pytest.raises(TypeError):
        write_json_atomic(str(path), {'bad': object()})          # not JSON: fails halfway through
    assert json.loads(path.read_text(encoding='utf-8')) == {'ok': 1}
    assert os.listdir(tmp_path) == ['settings.json']


def test_a_write_creates_its_folder(tmp_path):
    path = tmp_path / 'new' / 'deeper' / 'settings.json'
    write_json_atomic(str(path), {'a': 'é'})
    assert json.loads(path.read_text(encoding='utf-8')) == {'a': 'é'}


def test_a_hand_broken_settings_file_keeps_the_settings_and_a_copy(tmp_path):
    path = tmp_path / 'device_settings.json'
    store = DeviceStore(str(path), FixedInventory('pi-01'))
    store.update('pi-01', alternative_name='Left rail')
    path.write_text('{ broken', encoding='utf-8')
    later = os.stat(path).st_mtime_ns + 1_000_000_000
    os.utime(path, ns=(later, later))                            # seen as changed by hand

    assert store.get('pi-01')['alternative_name'] == 'Left rail'
    copies = [n for n in os.listdir(tmp_path) if n.startswith('device_settings.json.broken-')]
    assert len(copies) == 1 and (tmp_path / copies[0]).read_text(encoding='utf-8') == '{ broken'

    store.update('pi-01', alternative_name='Right rail')         # the next save writes a good file
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['devices']['pi-01']['alternative_name'] == 'Right rail'


def test_a_save_that_fails_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / 'device_settings.json'
    store = DeviceStore(str(path), FixedInventory('pi-01'))
    store.update('pi-01', alternative_name='Left rail')

    def disk_full(*args):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(devices_module, 'write_json_atomic', disk_full)
    with pytest.raises(StoreError):
        store.update('pi-01', alternative_name='Right rail')
    assert store.get('pi-01')['alternative_name'] == 'Left rail'
    assert json.loads(path.read_text(encoding='utf-8'))['devices']['pi-01']['alternative_name'] == 'Left rail'
