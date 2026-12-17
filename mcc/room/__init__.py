"""
The room: every movable axis, where each one is, and setup jobs that move them.

A setup is "every object in the room at a given position": {axis id: target} in room
coordinates (cm / degrees, or a choice's option), e.g. {"hat.z": 80, "hat.rot": 90,
"frontTable.table": "folded"}. ACQUA Automation and the 3D room both send setups here; this
package decides how to get there:

  survey.py   RoomConfig: the rig as measured (mcc/rig_survey.json, or data/rig_survey.json when
              it exists) and the axis table built from it: which Pi and firmware axis each axis id
              is, its travel in the room, where Home leaves it, the move order; the numbers this
              control center changed (overrides) and the merged survey as a file to commit (export)
  keypoints.py  where each cart's key points are in the room for a set of axis values (the same
              points the 3D room shows: tracked points, speakers 1-8, table tops)
  review.py   checks a setup against the rig as measured now: what Apply would refuse, and which
              key points moved since it was saved
  axes.py     the firmware's axes and commands; Axis: one axis, room value <-> firmware value
  state.py    RoomState: per device, the Arduino's boot session, homed axes, last position
              sent (data/room_state.json). Simulation: the switch and pretend positions
  jobs.py     Room: checks a setup, then runs it as a background job, one axis at a time
  runners.py  how one axis is moved: on the real rig, or simulated

Why homing is tracked
---------------------
The firmware counts steps from wherever it was at power-on, so an absolute move is only
right after that axis has been homed (driven to its home switch) since the Arduino last
restarted. Opening the serial port resets a Mega, so a Pi reboot, a redeploy or a USB
reconnect all make the Arduino forget every position, silently. The Pi reports an
`arduino_session` that changes on every restart; when it changes, every axis on that
device counts as not homed. Nothing is homed automatically: a setup that needs an axis that
is not homed is refused (409) until someone homes it by hand (Home on the Devices page,
Home & park), and the Devices page asks before an absolute move on it.

Positions are what we last *sent*, not measured: the steppers are open loop, and asking
the firmware (SXP...) just echoes its own step count back. The answer still tells that the axis
is homed and where the firmware thinks it is: "Check all positions" (Devices page and 3D room,
mcc/positions.py) asks every axis and records each answer (Room.read_position), so an axis homed
on the Pi page counts as homed here after a check. TP is the exception: it only says homed.

Simulation (no Pis yet)
-----------------------
With simulation on, a job sends nothing to the Pis. In "auto" mode it plays out by itself
(axis by axis, faster than real if asked); in "manual" mode it waits until someone on the
web page marks it done or failed. ACQUA polls the same job either way and cannot tell the
difference, so the whole ACQUA -> MCC path can be tried without hardware.
"""

from .axes import Axis, firmware_failure
from .jobs import ACTIVE, Room, RoomError
from .runners import StepFailed
from .state import RoomState, Simulation, SimulationError
from .survey import RoomConfig, SurveyError, load_survey, parse_survey

__all__ = ['ACTIVE', 'Axis', 'Room', 'RoomConfig', 'RoomError', 'RoomState', 'Simulation',
           'SimulationError', 'StepFailed', 'SurveyError', 'firmware_failure', 'load_survey', 'parse_survey']
