import json
import os
import tempfile
import time
import types

import pytest

# app.py creates the app (and its DeviceStore) at import time: point it at throw-away files first,
# and keep Beszel off so nothing tries to reach a hub.
_scratch = tempfile.mkdtemp()
os.environ['DATA_DIR'] = _scratch
os.environ['INVENTORY_FILE'] = os.path.join(_scratch, 'inventory.yml')
os.environ['BESZEL_URL'] = ''

import app as entry                                                     # noqa: E402
from mcc import pi_client, services                                     # noqa: E402
from mcc.devices import DeviceStore                                     # noqa: E402
from helpers import ACQUA_TOKEN, FixedInventory                         # noqa: E402
from mcc.acqua import AcquaLink                                         # noqa: E402
from mcc.monitor import StatusMonitor                                   # noqa: E402
from mcc.room import Room, RoomConfig, RoomState, Simulation            # noqa: E402
from mcc.scripts import SCRIPTS, ScriptRunner                           # noqa: E402
from mcc.setups import SetupStore                                       # noqa: E402

# A small room in the survey format (mcc/rig_survey.json): two carts on two Pis, every kind of
# axis, plus one axis whose far end is only estimated (it never moves for real). The points are
# chosen so a room value is the firmware value / 1000 (SX starts at -1, the elevator E is / 100):
# a.lift 0.8 -> SYMA,300. Speeds are high so every move takes milliseconds.
def line(fw0, at0, fw1, at1, wall='floor', estimated=False):
    return [{'fw': fw0, 'from': wall, 'cm': at0}, {'fw': fw1, 'from': wall, 'cm': at1, 'estimated': estimated}]


SURVEY = {
    'room': {'x': 5, 'y': 5, 'z': 5},
    'motion': {'speed': {ch: 10 for ch in ('SX', 'SY', 'SZ', 'E', 'T', 'R')}, 'choice_seconds': 0.05},
    'carts': {
        'a': {'device': 'pi-01', 'label': 'Cart A', 'axes': {
            'lift': {'ch': 'SY', 'home': 'min', 'points': line(0, 0.5, 1000, 1.5)},
            'x': {'ch': 'SX', 'home': 'min', 'points': line(0, -1.0, 2000, 1.0, wall='left')},
            # camera elevator: absolute cm, nothing to home; wider than the firmware's 82 … 182 cm on purpose
            'cam': {'ch': 'E', 'points': line(80, 0.8, 190, 1.9)},
        }},
        'b': {'device': 'pi-02', 'label': 'Cart B', 'axes': {
            'z': {'ch': 'SZ', 'home': 'min', 'points': line(0, 0.0, 2000, 2.0)},
            'lift': {'ch': 'SY', 'home': 'min', 'points': line(0, 0.0, 1000, 1.0, wall='dixie', estimated=True)},
        }},
    },
    'rules': [],
}

LIBRARY = [
    {'id': 'ex-01', 'name': 'Example', 'group': 'Demo', 'axes': {'a.lift': 0.8}},
    {'id': 'ex-02', 'name': 'Example 2', 'group': 'Demo', 'axes': {'a.x': 0.5, 'b.z': 1.2}},
    {'id': 'ex-03', 'name': 'Example 3', 'group': 'Demo', 'axes': {'a.lift': 1.2, 'a.x': -0.5, 'b.z': 0.4}},
]


def short_sleep(seconds):
    """Simulated moves take real time, but never more than 20 ms: tests stay fast and a
    job is still "running" long enough to be caught halfway."""
    time.sleep(min(seconds, 0.02))


class FakePis:
    """Answers like the Pi: OK, plus the Arduino session of each device."""

    def __init__(self):
        self.sent = []                       # (device, command)
        self.session = {'pi-01': 's1', 'pi-02': 's1'}
        self.failing = {}                    # command -> what the firmware prints before its ERROR
        self.restart_on = None               # command that makes the Arduino restart
        self.reports = []                    # what was POSTed to ACQUA's PC: (url, body, headers)
        self.report_answer = 200             # ACQUA's answer; an exception is raised instead

    def send(self, device, command, timeout):
        device_id = device['name']
        self.sent.append((device_id, command))
        if command == self.restart_on:
            self.session[device_id] += 'r'
            self.restart_on = None
        result = 'ERROR' if command in self.failing else 'OK'
        return {'arduino_result': result, 'arduino_response': self.failing.get(command, []) + [result],
                'arduino_session': self.session[device_id]}

    def report(self, url, json, timeout, headers):
        """ACQUA's PC receiving a job report (requests.post)."""
        self.reports.append((url, json, headers))
        if isinstance(self.report_answer, Exception):
            raise self.report_answer
        return types.SimpleNamespace(status_code=self.report_answer)

    def commands(self, device_id=None):
        return [c for d, c in self.sent if device_id in (None, d)]

    def home(self, device_id, *commands):
        """Press Home by hand (the command API, as the Devices page does): nothing homes by
        itself any more. Leaves these commands out of `sent`, so a test sees only its job's."""
        before = len(self.sent)
        for command in commands:
            resp = self.client.post(f'/api/pi/{device_id}/command', json={'command': command})
            assert resp.status_code == 200, resp.get_json()
        del self.sent[before:]

    def ready(self, *skip):
        """What someone does on the rig before a setup: Home every cart by hand, then Check all
        positions, which records every axis Home leaves unknown (here: at its default; the elevator,
        the Dixie camera's top / bottom).
        Nothing moves until every axis is known. Recorded as the answers of the Pis would be (also
        for carts whose Pi is not in this fixture's inventory); nothing is added to `sent`.
        skip: firmware channels left not homed and not known, e.g. 'pi-02 SX' (a test homes it)."""
        room = services.room
        axes = [ax for ax in room.axes() if f'{ax.device} {ax.ch}' not in skip]
        for ax in axes:
            if ax.needs_home:
                room.observe(ax.device, ax.home_command, {'arduino_session': self.session.get(ax.device, 's1'),
                                                          'arduino_result': 'OK', 'arduino_response': ['OK']})
        for ax in axes:
            if room.position(ax) is None:
                room.read_position(ax.device, ax.ch, ax.options.get(ax.default) or ax.default if ax.is_choice
                                   else ax.to_device(ax.default))


@pytest.fixture
def rig(monkeypatch, tmp_path):
    """The control center with two fake Pis online, a small rig survey, two example
    setups and a test client (rig.client). rig.sent lists every command sent."""
    (tmp_path / 'rig_survey.json').write_text(json.dumps(SURVEY), encoding='utf-8')
    store = DeviceStore(str(tmp_path / 'device_settings.json'), FixedInventory('pi-01', 'pi-02'))
    monitor = StatusMonitor(store)
    monkeypatch.setattr(monitor, 'start', lambda: None)
    monkeypatch.setattr(monitor, 'check_soon', lambda device_id: None)
    for device_id in ('pi-01', 'pi-02'):
        monitor.set(device_id, pi_client.ONLINE)
    fake = FakePis()
    monkeypatch.setattr(monitor, 'info', lambda d: {'arduino_session': fake.session.get(d), 'command_timeout': 30})
    monkeypatch.setattr(pi_client, 'send_command', fake.send)
    monkeypatch.setattr(services, 'store', store)
    monkeypatch.setattr(services, 'monitor', monitor)
    monkeypatch.setattr(services, 'room', Room(RoomConfig(str(tmp_path / 'rig_survey.json')),
                                               RoomState(str(tmp_path / 'room_state.json')),
                                               Simulation(str(tmp_path / 'simulation.json')),
                                               sleep=short_sleep))
    library = tmp_path / 'library'
    library.mkdir()
    for setup in LIBRARY:
        (library / f'{setup["id"]}.json').write_text(json.dumps(setup), encoding='utf-8')
    monkeypatch.setattr(services, 'setups', SetupStore(str(tmp_path / 'setups'), str(library)))
    monkeypatch.setattr(services, 'scripts', ScriptRunner(SCRIPTS, sleep=lambda s: time.sleep(min(s, 0.002)),
                                                          poll_interval=0.005))
    monkeypatch.setattr(services.settings, 'api_token', '')
    link = AcquaLink(str(tmp_path / 'acqua.json'), post=fake.report)
    link.update(host='acqua.test', token=ACQUA_TOKEN, ask=False)     # test_motion_api.py turns asking on
    monkeypatch.setattr(services, 'acqua', link)
    services.room.on_finish = link.job_ended
    entry.app.config['TESTING'] = True
    fake.client = entry.app.test_client()
    fake.tmp = tmp_path
    return fake
