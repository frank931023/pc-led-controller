"""Small helpers shared by the test files (the fixtures are in conftest.py)."""

import copy
import os
import time

# The rig survey the tests use: a frozen copy of mcc/rig_survey.json, so what they expect does not
# change when the real rig is re-measured (the real file has its own checks: test_bundled_survey.py).
SAMPLE_SURVEY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rig_survey_sample.json')

FINISHED = ('done', 'error', 'aborted')


def wait_until(condition, timeout=5, what='condition'):
    """Poll condition() until it returns something truthy; return that value."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.005)
    raise AssertionError(f'{what} did not happen within {timeout} s')


class FixedInventory:
    """Stands in for mcc.inventory.Inventory (inventory.yml) in tests: set() / remove() Pis."""

    def __init__(self, *ids, **hosts):
        self._pis = {}
        for device_id in ids:
            self.set(device_id, host=f'{device_id}.test')

    def set(self, device_id, host='', port=5000, name=None, cart=''):
        self._pis[device_id] = {'name': name or device_id, 'cart': cart, 'host': host, 'port': port}

    def remove(self, device_id):
        del self._pis[device_id]

    def pis(self):
        return copy.deepcopy(self._pis)

    def state(self):
        return {'path': 'inventory.yml (test)', 'error': None, 'problems': []}


def _ended(job):
    return job if job['state'] in FINISHED else None


# ----- the room's own API (/api/room/...) -----

def apply(rig, axes, name='test', **extra):
    return rig.client.post('/api/room/apply', json={'name': name, 'axes': axes, **extra})


def room_job(rig, job_id):
    return rig.client.get(f'/api/room/jobs/{job_id}').get_json()['job']


def finished(rig, job_id, timeout=5):
    """The room job once it has ended."""
    return wait_until(lambda: _ended(room_job(rig, job_id)), timeout, f'job {job_id} ending')


# ----- ACQUA's API (/api/motion/...) -----

def motion(rig, targets, label='location2', **extra):
    return rig.client.post('/api/motion/jobs', json={'label': label, 'targets': targets, **extra})


def motion_job(rig, job_id):
    return rig.client.get(f'/api/motion/jobs/{job_id}').get_json()['job']


def motion_finished(rig, job_id, timeout=5):
    return wait_until(lambda: _ended(motion_job(rig, job_id)), timeout, f'motion job {job_id} ending')


# ----- simulation -----

def simulate(rig, homed=True, **settings):
    """Switch simulation on with the given mode / speed (POST /api/room/simulation). homed: every
    axis homed (simulated), as someone homing each by hand would; nothing moves before that."""
    resp = rig.client.post('/api/room/simulation', json={'on': True, **settings})
    assert resp.status_code == 200, resp.get_json()
    if homed:
        from mcc import services
        services.room.home_all_simulated()
    return resp.get_json()
