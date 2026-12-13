"""
How one step (one axis) of a job is carried out. The job loop in jobs.py is the same for
every kind of job; only the runner differs:

  RigRunner        the real rig: the step's command through the Pi (dispatch.run), with the
                   firmware's answer checked. A move never homes by itself: an axis that is not
                   homed fails the step (the job checks this before it starts, too)
  SimulatedRunner  no hardware: the step plays out in time at `speed` times the nominal
                   speed; at the end the pretend positions change as the rig's would

A step is a move (an axis to its target) or, in a Home job, one command of the cart's Home
sequence (kind "home").

A runner raises StepFailed with a readable reason when the axis did not get there.
"""

from ..dispatch import CommandError, resolve_timeout, run
from .axes import firmware_failure

BUSY_WAIT = 30          # seconds a job waits for a manual command that is still running


class StepFailed(Exception):
    pass


class RigRunner:
    """Moves the real rig. See the package docstring for why homing is tracked."""

    def __init__(self, room):
        self.room = room

    def run_step(self, job, step):
        if step['kind'] == 'home':
            timeout = step['timeout'] or resolve_timeout(step['device'], None)[0]
            self._send(step, step['device'], step['command'], timeout, 'homing', step['to'])
            return
        ax = step['_axis']
        state = self.room.state
        timeout, _ = resolve_timeout(ax.device, None)
        self.room.sync_sessions([ax.device])
        if ax.needs_home and not state.homed(ax.device, ax.ch):
            # Checked when the setup was accepted; the Arduino restarted since then. Nothing is
            # homed automatically: someone homes it by hand.
            raise StepFailed(f'{ax.id} is not homed: {ax.device} restarted its Arduino since the setup '
                             f'was accepted. Home it ({ax.home_command} on the Devices page), then try again')
        session = state.session(ax.device)
        self._send(step, ax.device, step['command'], timeout, 'moving', step['to'])
        if ax.needs_home and state.session(ax.device) != session:
            # Its zero is gone, so the move went nowhere meaningful (the position is forgotten).
            raise StepFailed(f'{ax.device} restarted its Arduino while moving {ax.id}: where it is now is not '
                             f'known. Home it ({ax.home_command} on the Devices page), then try again')

    def _send(self, step, device, command, timeout, phase, goal):
        self.room.begin_phase(step, phase, goal)
        try:
            body = run(device, command, timeout, wait_busy=BUSY_WAIT)
        except CommandError as e:
            raise StepFailed(f'{command}: {e}') from e
        self.room.end_phase(step, command, body.get('arduino_response') or [])
        failure = firmware_failure(command, body)
        if failure:
            raise StepFailed(failure)


class SimulatedRunner:
    """Plays a step out in time. Behaves like the rig where it matters: Home makes the axis
    known (and allowed to move), a failed move leaves it unknown."""

    def __init__(self, room, sleep):
        self.room = room
        self._sleep = sleep

    def run_step(self, job, step):
        if step['kind'] == 'home':
            self._play(step, 'homing', step['to'], job['speed'])
            self.room.simulate_command(step['device'], step['command'])
            return
        ax = step['_axis']
        sim = self.room.sim
        fault = job['_fault']
        if fault and fault['step'] == job['index']:
            # stops halfway, as a real failure would: where it is now is unknown
            halfway = step['to'] if ax.is_choice else (self.room.estimate(step) + step['to']) / 2
            self._play(step, 'moving', halfway, job['speed'])
            sim.forget(ax.id)
            raise StepFailed(f'{step["command"]}: {fault["error"]}')
        self._play(step, 'moving', step['to'], job['speed'])
        sim.arrive(self.room.with_choices({ax.id: step['to']}))

    def _play(self, step, phase, goal, speed):
        seconds = self.room.begin_phase(step, phase, goal, speed)
        self._sleep(seconds)
        self.room.end_phase(step, f'{phase} (simulated)', [])
