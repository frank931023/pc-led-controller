"""
"Check all positions" (the Devices page and the 3D room): ask one device where each of its axes
is. Nothing moves; only the position queries go out (SXP, SYP, SZP, RP, EGP, TP: CHANNELS[...].query).

Homing is done by hand. The firmware answers a number only once the axis knows where it is,
after its Home or by itself for an absolute axis (the elevator, the HAT's rotation sensor).
Before that it answers "<axis> needs homing". The Dixie rotation answers "Rotation: T" or
"Rotation: B" on a switch, and "Rotation: U" when it is not on either one. The camera slider
answers 0 or its far end and nothing in between: both are places it knows. So a position means
the axis is ready, and anything else means it still needs a Home.

What an axis answered is also what the control center records (Room.read_position): homed, and
where it is. So a Home pressed on the Pi's own page counts once it has been checked.

Each axis ends up in one of these states:
  known       it answered a position
  needs_home  it answered, but not with a position
  no_answer   it could not be asked: the Pi is unreachable, busy, or the firmware answered ERROR
"""

import re

from . import services
from .dispatch import CommandError, run
from .room.axes import CHANNELS, QUERY_KEYS, RESULT_LINES
from .room.jobs import RoomError, command_timeout, device_catalog

BUSY_WAIT = 5.0         # seconds to wait for a command of ours still running on the device

_NUMBER_RE = re.compile(r'^-?\d+(?:\.\d+)?$')
_SWITCH_RE = re.compile(r'^Rotation:\s*([TB])$')
SWITCHES = {'T': 'RT', 'B': 'RB'}       # Dixie on its top / bottom switch: where RT / RB take it


def queries(catalog):
    """[(axis title, query command, channel)]: every position query among the catalog's buttons,
    in its order. Other queries (ERC: front or rear cart?) say nothing about homing."""
    return [(group.get('title') or action['cmd'], action['cmd'], QUERY_KEYS[action['cmd']])
            for group in catalog.get('groups') or []
            for action in group.get('actions') or []
            if action.get('query') and action.get('cmd') in QUERY_KEYS]


def read_answer(body):
    """(state, answer, value) for the Pi's answer to one position query. value: the number, or the
    command of the fixed position it is on (RT / RB)."""
    lines = [str(line).strip() for line in body.get('arduino_response') or []]
    answer = next((line for line in reversed(lines) if line and line not in RESULT_LINES), '')
    if body.get('arduino_result') != 'OK':
        return 'no_answer', answer or 'the firmware answered ERROR', None
    if _NUMBER_RE.match(answer):
        return 'known', answer, float(answer)
    switch = _SWITCH_RE.match(answer)
    if switch:
        return 'known', answer, SWITCHES[switch.group(1)]
    return 'needs_home', answer, None


def check(device_id):
    """
    Every position query of one device, one after another; each position read is recorded
    (Room.read_position). When the Pi cannot be reached, its axes come from the copy of the
    catalog for its cart type, all as no_answer, so the list is complete. Raises RoomError when
    not even that is known.
    """
    device = services.store.get(device_id)
    if device is None:
        raise RoomError(f'{device_id} is not in inventory.yml', 404)
    try:
        catalog, problem = device_catalog(device_id, simulated=False), None
    except RoomError as e:
        catalog, problem = device_catalog(device_id, simulated=True), str(e)

    axes = []
    for title, command, ch in queries(catalog):
        channel = CHANNELS[ch]
        axis = {'axis': title, 'command': command, 'channel': ch, 'unit': channel.firmware_unit,
                'absolute': channel.home is None, 'reads': channel.query_reads,
                'state': 'no_answer', 'answer': problem, 'value': None}
        if problem is None:
            try:
                body = run(device_id, command, command_timeout(catalog, command), wait_busy=BUSY_WAIT)
                axis['state'], axis['answer'], axis['value'] = read_answer(body)
            except CommandError as e:
                problem = axis['answer'] = str(e)       # the rest would fail the same way: not asked
            if axis['state'] == 'known':
                services.room.read_position(device_id, ch, axis['value'])
        axes.append(axis)
    return {'pi_id': device_id, 'cart': catalog.get('cart') or device.get('cart'), 'axes': axes}
