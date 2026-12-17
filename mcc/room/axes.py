"""
The firmware's axes and commands, and Axis: one movable axis of the room as the control center
moves it (built from the rig survey, mcc/rig_survey.json: see survey.py).

The firmware axes (CHANNELS) follow the carts' real command list:

  SX SY SZ  rails                    home <ch>H, move to <ch>MA,<mm>, move by <ch>MR,<mm>, where <ch>P
  R         rotation (HAT, ceiling)  home RH, move to RM,<degrees>   (-180 … 180), where RP
  E         camera elevator          move to ESP,<cm>                (82 … 182 cm, no homing), where EGP
  T         table height (open)      home TH, open to TO,<mm>        (725 … 775 mm), TF folds it, where TP

Two-position mechanisms have no position in between: the camera slider (SXML / SXMR), the Dixie
camera (RT / RB) and folding a table (TF). They are "choice" axes: the target is one of the
options, and the option's command is sent as it is.
"""

import math
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Channel:
    """One kind of firmware axis: its commands and units."""
    title: str
    move: str                       # absolute move, sent as "<move>,<value>"; also what ACQUA sends
    home: str | None = None         # drives to the home switch; None = absolute by itself
    calibrate: str | None = None
    move_by: str | None = None      # relative move, "<move_by>,<delta>"
    query: str | None = None        # "where are you?": a number once it knows (see mcc/positions.py)
    query_reads: bool = True        # that number is the position, in the move's units
    forget: tuple = ()              # commands after which the position is unknown (TF folds the table)
    limits: tuple | None = None     # what the firmware itself accepts, in firmware units
    firmware_unit: str = 'mm'
    cm: float | None = 0.1          # cm per firmware unit (None: an angle, in degrees)


def _rail(name):
    return Channel(f'{name} rail', f'S{name}MA', home=f'S{name}H', calibrate=f'S{name}C',
                   move_by=f'S{name}MR', query=f'S{name}P')


CHANNELS = {
    'SX': _rail('X'),
    'SY': _rail('Y'),
    'SZ': _rail('Z'),
    'R': Channel('Rotation', 'RM', home='RH', calibrate='RC', query='RP', limits=(-180, 180),
                 firmware_unit='°', cm=None),
    'E': Channel('Camera elevator', 'ESP', query='EGP', limits=(82, 182), firmware_unit='cm', cm=1.0),
    # TP prints the height in mm divided by the steps per mm (0 or 1): homed or not, never the height
    'T': Channel('Table height', 'TO', home='TH', calibrate='TC', query='TP', query_reads=False, forget=('TF',),
                 limits=(725, 775)),
}

MOVE_KEYS = {c.move: ch for ch, c in CHANNELS.items()}      # "SZMA" -> "SZ" (what ACQUA sends)
QUERY_KEYS = {c.query: ch for ch, c in CHANNELS.items()}    # "SZP" -> "SZ"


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
# Commands a choice option may send, by channel: the fixed positions, and folding a table.
CHOICE_COMMANDS = {**FIXED_POSITIONS, 'TF': 'T'}


def command_name(command):
    """ "SXMA,500" -> "SXMA" """
    return str(command).strip().split(',')[0].strip()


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


@dataclass(frozen=True)
class Axis:
    """
    One axis of the room. Positions are room coordinates: cm from the wall the axis is measured
    from (or degrees), never firmware units; the firmware value is (value - origin) * scale.
    A choice axis has options instead (option -> command; None when another axis of the cart does
    it, e.g. a table is opened by setting its height).
    """
    id: str                 # "<cart>.<axis>", e.g. "frontCeiling.y"
    cart: str
    device: str
    ch: str
    label: str              # "Front ceiling cart — X"
    unit: str               # cm | deg | choice
    min: float = 0.0
    max: float = 0.0
    scale: float = 1.0      # firmware units per room unit (negative: the firmware counts the other way)
    origin: float = 0.0     # room value at firmware 0
    home_fw: float | None = None    # firmware value Home leaves it at (None: no homing)
    speed: float = 1.0      # room units per second (time estimates, simulation); choice: seconds per move
    default: float | str = 0.0
    # May move on the real rig: every number it needs was measured (none is estimated).
    verified: bool = False
    note: str = ''
    options: dict = field(default_factory=dict)     # choice only: option -> command or None
    by: dict = field(default_factory=dict)          # choice only: option -> the axis id that does it
    short: str = ''                                 # the label within its cart: "X"
    home_option: str | None = None                  # choice only: the option its channel's Home leaves it in

    @property
    def channel(self):
        return CHANNELS[self.ch]

    @property
    def is_choice(self):
        return self.unit == 'choice'

    @property
    def needs_home(self):
        if self.is_choice:
            return any(home_needed(c) for c in self.options.values() if c)
        return bool(self.channel.home)

    @property
    def home_command(self):
        return self.channel.home

    @property
    def move_key(self):
        """The firmware's absolute-move command, e.g. "SZMA" (what ACQUA sends); None for a choice."""
        return None if self.is_choice else self.channel.move

    @property
    def firmware_unit(self):
        return self.channel.firmware_unit

    def to_device(self, value):
        """Room units -> firmware value."""
        return int(round((value - self.origin) * self.scale))

    def to_room(self, device_value):
        return self.origin + device_value / self.scale

    @property
    def home_position(self):
        """Where homing leaves the axis, in room units."""
        return self.to_room(self.home_fw) if self.home_fw is not None else self.default

    def firmware_limits_problem(self, device_value):
        """Why the firmware would refuse this value, or None."""
        limits = self.channel.limits
        if limits and not limits[0] <= device_value <= limits[1]:
            return (f'{self.move_key} accepts {limits[0]} … {limits[1]} {self.firmware_unit}, '
                    f'not {device_value}')
        return None

    def device_travel(self):
        """(low, high): the whole firmware values that land inside min … max and that the
        firmware accepts. low > high when the two do not overlap at all."""
        ends = sorted(round((v - self.origin) * self.scale, 6) for v in (self.min, self.max))
        low, high = math.ceil(ends[0]), math.floor(ends[1])
        if self.channel.limits:
            low, high = max(low, self.channel.limits[0]), min(high, self.channel.limits[1])
        return low, high

    def move_command(self, value):
        """The command that takes the axis to value (a choice: the option's own command, or None)."""
        if self.is_choice:
            return self.options.get(value)
        return f'{self.move_key},{self.to_device(value)}'

    def option_after(self, command_name):
        """The option a choice is at after this command: its own command, a move of the axis that
        does it (a table is open after TO), or its channel's Home when the survey says where Home
        leaves it (the camera slider: right after SXH). None: none of its options."""
        for option, command in self.options.items():
            if command_name == (command or self.channel.move):
                return option
        if self.home_option and command_name == self.channel.home:
            return self.home_option
        return None

    def option_at(self, answer):
        """The option a position query's answer means: the command of a fixed position it is on
        (Dixie: RT / RB), or a number: 0 is where Home leaves it, anything else its other option
        (the camera slider answers 0 or its far end, nothing in between). None: not known."""
        if isinstance(answer, str):
            return next((o for o, c in self.options.items() if c == answer), None)
        if self.home_option is None:
            return None
        if answer == 0:
            return self.home_option
        others = [o for o in self.options if o != self.home_option]
        return others[0] if len(others) == 1 else None

    def seconds(self, a, b):
        """Nominal time to move from a to b on the real rig."""
        if self.is_choice:
            return 0.0 if a == b else self.speed
        return abs(b - a) / self.speed

    def view(self):
        return {'id': self.id, 'cart': self.cart, 'device': self.device, 'ch': self.ch, 'label': self.label,
                'short': self.short or self.label,
                'unit': self.unit, 'min': self.min, 'max': self.max, 'speed': self.speed,
                'default': self.default, 'verified': self.verified, 'note': self.note,
                'options': self.options, 'by': self.by, 'home_option': self.home_option,
                'home_position': None if self.home_fw is None else round(self.home_position, 2),
                # what the 3D room needs to show the exact command before sending it:
                # firmware value = round((target - origin) * scale), sent as "<move_key>,<value>"
                'move_key': self.move_key,
                'home_command': self.home_command if self.needs_home else None,
                'scale': self.scale, 'origin': self.origin, 'firmware_unit': self.firmware_unit}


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
                    'check the target, or the axis\'s measurements in rig_survey.json')
        return f'{command}: beyond the calibrated travel (calibrate this axis first, or check the target)'
    reason = next((text for text in reversed(lines) if text not in RESULT_LINES), None)
    return f'{command}: {reason or "the firmware answered ERROR"}'


RESULT_LINES = ('OK', 'ERROR')          # the firmware's last line (see the Pi project)


_MAX_TRAVEL_RE = re.compile(r'Max Travel\s*=\s*(-?\d+)', re.IGNORECASE)
