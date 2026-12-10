"""
The axis table: every movable axis of the room, which Pi and firmware axis drives it,
its travel, and how to read the firmware's answers.

The firmware axes (CHANNELS) follow the carts' real command list:

  SX SY SZ  rails                    home <ch>H, move to <ch>MA,<mm>, move by <ch>MR,<mm>
  R         rotation (HAT, ceiling)  home RH, move to RM,<degrees>   (-180 … 180)
  E         camera elevator          move to ESP,<cm>                (82 … 182 cm, no homing)
  T         table height (open)      home TH, open to TO,<mm>        (725 … 775 mm), TF folds it

Two-position mechanisms (the camera slider SXML / SXMR, the Dixie rotation RT / RB) are not
axes: there is no position in between, so they are buttons on the Devices page only.
"""

import json
import logging
import math
import os
import re
import threading
from dataclasses import dataclass

from ..web import ID_RE

log = logging.getLogger('mcc.room')

UNITS = ('m', 'deg')


@dataclass(frozen=True)
class Channel:
    """One kind of firmware axis: its commands, and how firmware values map to room units."""
    title: str
    unit: str                       # room unit of an axis on this channel: m or deg
    move: str                       # absolute move, sent as "<move>,<value>"; also what ACQUA sends
    home: str | None = None         # drives to the home switch; None = absolute by itself
    calibrate: str | None = None
    move_by: str | None = None      # relative move, "<move_by>,<delta>"
    forget: tuple = ()              # commands after which the position is unknown (TF folds the table)
    scale: float = 1000.0           # firmware units per room unit (1000: mm per metre)
    from_min: bool = True           # firmware 0 = the axis's min (a rail's home switch)
    limits: tuple | None = None     # what the firmware itself accepts, in firmware units
    firmware_unit: str = 'mm'


def _rail(name):
    return Channel(f'{name} rail', 'm', f'S{name}MA', home=f'S{name}H', calibrate=f'S{name}C',
                   move_by=f'S{name}MR')


CHANNELS = {
    'SX': _rail('X'),
    'SY': _rail('Y'),
    'SZ': _rail('Z'),
    'R': Channel('Rotation', 'deg', 'RM', home='RH', calibrate='RC', scale=1, from_min=False,
                 limits=(-180, 180), firmware_unit='°'),
    'E': Channel('Camera elevator', 'm', 'ESP', scale=100, from_min=False, limits=(82, 182),
                 firmware_unit='cm'),
    'T': Channel('Table height', 'm', 'TO', home='TH', calibrate='TC', forget=('TF',),
                 from_min=False, limits=(725, 775)),
}

MOVE_KEYS = {c.move: ch for ch, c in CHANNELS.items()}      # "SZMA" -> "SZ" (what ACQUA sends)


def _command_table():
    """command name -> (kind, channel), for parse_command."""
    table = {}
    for ch, c in CHANNELS.items():
        table[c.move] = ('move', ch)
        for kind, name in (('home', c.home), ('calibrate', c.calibrate), ('move_by', c.move_by)):
            if name:
                table[name] = (kind, ch)
        for name in c.forget:
            table[name] = ('forget', ch)
    return table


_COMMANDS = _command_table()
_COMMAND_RE = re.compile(r'^([A-Z]+)(?:,\s*(-?\d+))?$')
_TAKES_VALUE = ('move', 'move_by')


def parse_command(command):
    """
    (kind, channel, value) for a command that changes what we know about an axis, else None.
    kind: move | move_by | home | calibrate | forget.   "SXMA,500" -> ('move', 'SX', 500)

    A name used with the wrong arguments is not recognised: the camera cart's bare "SXMR"
    (right cameras to the centre) is not a relative move.
    """
    m = _COMMAND_RE.match(str(command).strip())
    if not m or m.group(1) not in _COMMANDS:
        return None
    kind, ch = _COMMANDS[m.group(1)]
    value = m.group(2)
    if (kind in _TAKES_VALUE) != (value is not None):
        return None
    return kind, ch, None if value is None else int(value)


# Fixed positions the firmware drives to from its home zero (no value): the camera slider's
# left / right cameras to the centre, the Dixie camera to the top / bottom.
FIXED_POSITIONS = {'SXML': 'SX', 'SXMR': 'SX', 'RT': 'R', 'RB': 'R'}


def home_needed(command):
    """
    The channel that must be homed for this command to end up where it says, else None:
    absolute moves (SXMA,500 / RM,90 / TO,750) and the fixed positions (SXML / SXMR / RT / RB).
    Relative moves (SXMR,-20), Home, Calibrate, queries and the camera elevator (ESP: no home
    switch) need nothing. Before a Home the firmware counts from wherever the axis was at
    power-on, so an absolute move lands somewhere unknown.
    """
    parsed = parse_command(command)
    if parsed:
        kind, ch, _ = parsed
        return ch if kind == 'move' and CHANNELS[ch].home else None
    return FIXED_POSITIONS.get(str(command).strip())


class RoomConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Axis:
    id: str
    device: str | None      # None: not wired to a Pi yet (3D room / simulation only)
    ch: str | None
    min: float
    max: float
    unit: str
    label: str
    speed: float
    default: float
    # True once someone checked on the real rig that device + ch drive this axis and that
    # min / max match the calibrated travel. Until then the axis never moves for real.
    verified: bool = False
    note: str = ''
    # Rails only: the home switch (firmware 0) is at max instead of min, so firmware values
    # grow towards min (e.g. a Z rail that homes at the top). Lets room.json match a rail
    # whose switch is on the other end without swapping min and max.
    reverse: bool = False

    @property
    def channel(self):
        return CHANNELS.get(self.ch)

    @property
    def wired(self):
        return self.device is not None

    @property
    def ready(self):
        """May move on the real rig: wired to a Pi and verified there (room.json)."""
        return self.wired and self.verified

    @property
    def needs_home(self):
        return bool(self.channel and self.channel.home)

    @property
    def home_command(self):
        return self.channel.home

    @property
    def move_key(self):
        """The firmware's absolute-move command, e.g. "SZMA" (what ACQUA sends)."""
        return self.channel.move

    @property
    def firmware_unit(self):
        if self.channel:
            return self.channel.firmware_unit
        return 'mm' if self.unit == 'm' else '°'

    def _scale_and_origin(self):
        """firmware value = (room value - origin) * scale."""
        c = self.channel
        if c and c.from_min and self.reverse:
            return -c.scale, self.max
        if c:
            return c.scale, (self.min if c.from_min else 0.0)
        return (1000.0, self.min) if self.unit == 'm' else (1.0, 0.0)     # not wired: as a rail

    def to_device(self, value):
        """Room units -> firmware value (mm from the home end, cm, mm or degrees)."""
        scale, origin = self._scale_and_origin()
        return int(round((value - origin) * scale))

    def to_room(self, device_value):
        scale, origin = self._scale_and_origin()
        return origin + device_value / scale

    @property
    def home_position(self):
        """Where homing leaves the axis, in room units (firmware 0, kept inside the travel)."""
        return min(self.max, max(self.min, self.to_room(0)))

    def firmware_limits_problem(self, device_value):
        """Why the firmware would refuse this value, or None."""
        limits = self.channel and self.channel.limits
        if limits and not limits[0] <= device_value <= limits[1]:
            return (f'{self.move_key} accepts {limits[0]} … {limits[1]} {self.firmware_unit}, '
                    f'not {device_value}')
        return None

    def device_travel(self):
        """(low, high): the whole firmware values that land inside min … max and that the
        firmware accepts. low > high when the two do not overlap at all."""
        scale, origin = self._scale_and_origin()
        ends = sorted(round((v - origin) * scale, 6) for v in (self.min, self.max))   # reverse: scale < 0
        low, high = math.ceil(ends[0]), math.floor(ends[1])
        limits = self.channel and self.channel.limits
        if limits:
            low, high = max(low, limits[0]), min(high, limits[1])
        return low, high

    def move_command(self, value):
        if not self.wired:
            return f'(not wired: {self.to_device(value)})'
        return f'{self.move_key},{self.to_device(value)}'

    def seconds(self, a, b):
        """Nominal time to move from a to b (room units) on the real rig."""
        return abs(b - a) / self.speed

    def view(self):
        scale, origin = self._scale_and_origin()
        return {'id': self.id, 'device': self.device, 'ch': self.ch, 'label': self.label,
                'unit': self.unit, 'min': self.min, 'max': self.max,
                'speed': self.speed, 'default': self.default,
                'wired': self.wired, 'verified': self.verified, 'note': self.note,
                'reverse': self.reverse,
                # what the 3D room needs to show the exact command before sending it:
                # firmware value = round((target - origin) * scale), sent as "<move_key>,<value>"
                'move_key': self.move_key if self.wired else None,
                'home_command': self.home_command if self.needs_home else None,
                'scale': scale, 'origin': origin, 'firmware_unit': self.firmware_unit}


def _row_problems(row, aid, ids, wiring, low, high, speed):
    """Everything wrong with one row of the table (empty list = fine)."""
    problems = []
    device, ch, unit = row.get('device'), row.get('ch'), row.get('unit')
    if not aid or aid in ids:
        problems.append('id missing or repeated')
    if device is None:
        if ch is not None:
            problems.append('ch is set but device is null')
        if row.get('verified'):
            problems.append('verified needs a device and ch')
    else:
        if not ID_RE.match(str(device)):
            problems.append('bad device id')
        if ch not in CHANNELS:
            problems.append(f'ch must be one of {", ".join(CHANNELS)}')
        elif unit in UNITS and unit != CHANNELS[ch].unit:
            problems.append(f'ch {ch} ({CHANNELS[ch].title}) needs unit {CHANNELS[ch].unit}')
        if (device, ch) in wiring:
            problems.append(f'{device} {ch} is already used by {wiring[(device, ch)]}')
    if not isinstance(row.get('verified', False), bool):
        problems.append('verified must be true or false')
    reverse = row.get('reverse', False)
    if not isinstance(reverse, bool):
        problems.append('reverse must be true or false')
    elif reverse and not (ch in CHANNELS and CHANNELS[ch].from_min):
        problems.append('reverse is only for rails (ch SX, SY or SZ)')
    if unit not in UNITS:
        problems.append('unit must be m or deg')
    if not low < high:
        problems.append('min must be below max')
    if speed <= 0:
        problems.append('speed must be above 0')
    return problems


def _travel_problem(ax):
    """An axis whose whole min … max lies outside what its firmware accepts can never move."""
    if not ax.wired:
        return None
    low, high = ax.device_travel()
    if low > high:
        limits = ax.channel.limits
        return (f'min … max ({ax.to_device(ax.min)} … {ax.to_device(ax.max)} {ax.firmware_unit}) is '
                f'outside what {ax.move_key} accepts ({limits[0]} … {limits[1]} {ax.firmware_unit})')
    return None


def parse_axes(data):
    """The axes of a room.json document, validated. Raises RoomConfigError."""
    rows = data.get('axes') if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RoomConfigError('needs a non-empty "axes" list')
    axes, errors, ids, wiring = [], [], set(), {}
    for i, row in enumerate(rows):
        where = f'axes[{i}]'
        if not isinstance(row, dict):
            errors.append(f'{where}: not an object')
            continue
        aid = str(row.get('id') or '')
        where = f'{where} ({aid or "no id"})'
        try:
            low, high = float(row['min']), float(row['max'])
            speed = float(row.get('speed', 0.07))
            default = float(row.get('default', low))
        except (KeyError, TypeError, ValueError):
            errors.append(f'{where}: min / max / speed / default must be numbers')
            continue
        problems = _row_problems(row, aid, ids, wiring, low, high, speed)
        if problems:
            errors.append(f'{where}: {"; ".join(problems)}')
            continue
        ax = Axis(aid, row.get('device'), row.get('ch'), low, high, row['unit'],
                  str(row.get('label') or aid), speed, min(high, max(low, default)),
                  verified=bool(row.get('verified', False)), note=str(row.get('note') or ''),
                  reverse=bool(row.get('reverse', False)))
        problem = _travel_problem(ax)
        if problem:
            errors.append(f'{where}: {problem}')
            continue
        ids.add(aid)
        if ax.wired:
            wiring[(ax.device, ax.ch)] = aid
        axes.append(ax)
    if errors:
        raise RoomConfigError('; '.join(errors))
    return axes


class RoomConfig:
    """
    The axis table, reloaded when its file changes. The first existing path wins
    (data/room.json overrides the bundled mcc/room.json). A broken edit keeps the last
    good table and reports the error instead of taking the room down.
    """

    def __init__(self, paths):
        self._paths = list(paths)
        self._lock = threading.Lock()
        self._axes = []
        self._error = None
        self._signature = None
        self._path = None

    def _reload(self):
        path = next((p for p in self._paths if os.path.isfile(p)), None)
        if path is None:
            self._error, self._signature = f'No axis table at {" or ".join(self._paths)}', None
            return
        try:
            signature = (path, os.path.getmtime(path))
        except OSError:
            return
        if signature == self._signature:
            return
        self._signature, self._path = signature, path
        try:
            with open(path, encoding='utf-8') as f:
                self._axes = parse_axes(json.load(f))
            self._error = None
        except (OSError, ValueError) as e:
            self._error = f'{path}: {e}'
            log.error('Axis table not loaded (%s); keeping the previous one', self._error)

    def axes(self):
        with self._lock:
            self._reload()
            return list(self._axes)

    def info(self):
        with self._lock:
            self._reload()
            return {'path': self._path, 'error': self._error}


def _calibrate_hint(command):
    """How to calibrate the axis a command moves (calibrate has no button: custom command only)."""
    parsed = parse_command(command)
    name = parsed and CHANNELS[parsed[1]].calibrate
    where = 'from Custom command on the Devices page'
    return f'send {name} once {where}' if name else f'calibrate it once {where}'


def firmware_failure(command, body):
    """
    Why a command that came back from the Pi still did not do its job, or None.

    The firmware's last line is the result: OK, or ERROR when it did not do it. The lines
    before say why, e.g. "Exceeded Max travel." or the elevator's "Range must be between
    82cm to 182cm" (which the Pi counts as ERROR by itself).
    """
    if body.get('arduino_result') == 'OK':
        return None
    lines = [str(line) for line in body.get('arduino_response') or []]
    if any('Exceeded Max travel' in text for text in lines):
        # The firmware prints its calibrated travel just before: "Max Travel = 2150"
        travel = next((m.group(1) for m in map(_MAX_TRAVEL_RE.search, lines) if m), None)
        if travel is not None and int(travel) < 0:
            return (f'{command}: beyond the calibrated travel — this axis is not calibrated '
                    f'(Max Travel = {travel}): {_calibrate_hint(command)}')
        if travel is not None:
            return (f'{command}: beyond the calibrated travel (Max Travel = {travel} mm): '
                    'check the target, or the axis\'s min / max in room.json')
        return f'{command}: beyond the calibrated travel (calibrate this axis first, or check the target)'
    reason = next((text for text in reversed(lines) if text not in RESULT_LINES), None)
    return f'{command}: {reason or "the firmware answered ERROR"}'


RESULT_LINES = ('OK', 'ERROR')          # the firmware's last line (see the Pi project)


_MAX_TRAVEL_RE = re.compile(r'Max Travel\s*=\s*(-?\d+)', re.IGNORECASE)
