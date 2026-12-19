"""
The 8-speaker array on the camera lift cart: one button per speaker that brings it to
the middle of the room at a chosen height.

Numbering, seen from the front (standing where the speakers point at):

      left  right
       1     2      row 1 (top)
       3     4      row 2
       5     6      row 3
       7     8      row 4 (bottom)

Bringing speaker n's centre to height H (cm above the floor) takes two firmware commands:
  1. its column to the middle: SXML for the left column, SXMR for the right one
     (column_commands; "" = do not move sideways)
  2. the elevator: the ESP that puts the bottom of speakers 7 and 8 (the cart's reference point)
     at H - (how far that row's centre is above it)

Every number of the elevator comes from mcc/rig_survey.json (Lift, from the speaker cart): the
measured line ESP 82 -> 26 cm, ESP 182 -> 125 cm, and how the rows are stacked above the
reference point (Stack: the offsets speaker_height and how far apart two rows are, bottom to
bottom, pitch_12_34, pitch_34_56, pitch_56_78, as the user measures them; the 3D room's cart
Settings, Speakers section, change them). Only the target height and the column commands are
settings of the device.

Pure logic: no Flask, no I/O.
"""

import math
from dataclasses import dataclass

ROWS, COLUMNS = 4, 2
COUNT = ROWS * COLUMNS
COLUMN_NAMES = ('left', 'right')
COLUMN_COMMANDS = ('SXML', 'SXMR', '')

DEFAULTS = {
    'target_cm': 130,                       # "the middle": the height a button brings a speaker to
    'column_commands': ['SXML', 'SXMR'],
}

HEIGHT_LIMITS = (0, 400)            # a target height outside this is a typo
# the speaker cart's offsets that stack the rows: a speaker's height, then how far apart two rows
# are, bottom to bottom, top first (rows 1-2 / 3-4, 3-4 / 5-6, 5-6 / 7-8)
ROW_PITCHES = ('pitch_12_34', 'pitch_34_56', 'pitch_56_78')
STACK = ('speaker_height', *ROW_PITCHES)


@dataclass(frozen=True)
class Stack:
    """The rows as stacked on the cart, cm above its reference point (the bottom of speakers 7, 8)."""
    rows_above: tuple       # each row's centre, top row first
    top: float              # the top of speakers 1 and 2 (the array's centre is half of it)
    estimated: bool         # a number of it is not measured yet


def stack_of(cart):
    """The Stack from the cart's offsets: the bottom row's centre is half a speaker up, and each row
    above is its pitch (bottom to bottom) higher."""
    try:
        (height, height_est, _), *pitches = (cart.offsets[k] for k in STACK)
    except KeyError as e:
        raise SpeakerError(f'rig_survey.json: {cart.id} needs the offset {e}') from None
    if height <= 0:
        raise SpeakerError(f'rig_survey.json: {cart.id} needs a speaker height above 0')
    if any(p[0] < height for p in pitches):
        raise SpeakerError(f'rig_survey.json: {cart.id}: two rows bottom to bottom must be at least '
                           f'the speaker height ({height:g} cm), or the rows overlap')
    centres = [height / 2]
    for pitch, _, _ in reversed(pitches):
        centres.append(centres[-1] + pitch)
    return Stack(rows_above=tuple(round(c, 2) for c in reversed(centres)),
                 top=round(centres[-1] + height / 2, 2),
                 estimated=height_est or any(p[1] for p in pitches))


@dataclass(frozen=True)
class Lift:
    """The elevator as measured: ESP -> height of the reference point (bottom of speakers 7, 8)."""
    esp: tuple              # (lowest, highest) ESP
    slope: float            # cm per ESP
    offset: float           # reference height at ESP 0, cm
    rows_above: tuple       # each row's centre above the reference point, cm, top row first
    estimated: bool         # the rows' heights are not measured yet

    def to_esp(self, reference_cm):
        return (reference_cm - self.offset) / self.slope

    def to_cm(self, esp):
        return self.offset + self.slope * esp

    def view(self):
        return {'esp': list(self.esp), 'slope': self.slope, 'offset': self.offset,
                'reference_cm': [round(self.to_cm(e), 1) for e in self.esp],
                'rows_above_cm': list(self.rows_above), 'estimated': self.estimated}


def lift_of(survey):
    """The Lift of the survey's speaker cart (model "speakers"): its vertical axis and offsets."""
    if survey is None:
        raise SpeakerError('rig_survey.json could not be read')
    cart = next((c for c in survey.carts.values() if c.model == 'speakers'), None)
    axis = next((a for a in cart.axes.values() if a.room_axis == 'z'), None) if cart else None
    if axis is None or axis.fw_range[1] is None:
        raise SpeakerError('rig_survey.json has no measured speaker elevator (a "speakers" cart with a z axis)')
    stack = stack_of(cart)
    return Lift(esp=tuple(_fmt(e) for e in axis.fw_range), slope=axis.slope, offset=axis.offset,
                rows_above=stack.rows_above, estimated=stack.estimated)


class SpeakerError(ValueError):
    pass


def _number(value, name, low, high):
    if isinstance(value, bool):
        raise SpeakerError(f'{name} must be a number')
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SpeakerError(f'{name} must be a number') from None
    if not math.isfinite(number) or not low <= number <= high:
        raise SpeakerError(f'{name} must be between {low} and {high}')
    return int(number) if number.is_integer() else number


def validate(data):
    """
    Settings sent by the page, e.g. {"target_cm": 140}. Fields left out
    keep their default; {} goes back to all defaults. Returns the cleaned dict, raises SpeakerError.
    """
    if not isinstance(data, dict):
        raise SpeakerError('speakers must be an object')
    unknown = set(data) - set(DEFAULTS)
    if unknown:
        raise SpeakerError(f'Unknown speaker setting: {", ".join(sorted(map(str, unknown)))}')
    cleaned = {}
    if 'target_cm' in data:
        cleaned['target_cm'] = _number(data['target_cm'], 'target_cm', *HEIGHT_LIMITS)
    if 'column_commands' in data:
        cols = data['column_commands']
        if not isinstance(cols, list) or len(cols) != COLUMNS or any(c not in COLUMN_COMMANDS for c in cols):
            raise SpeakerError('column_commands needs 2 entries (left, right), each SXML, SXMR or ""')
        cleaned['column_commands'] = list(cols)
    return cleaned


def clean(stored):
    """Lenient version for the device file: anything invalid or unknown is dropped (defaults apply;
    the old per-device row_offsets_cm is gone: the rows' heights are in rig_survey.json)."""
    if not isinstance(stored, dict):
        return {}
    result = {}
    for key in DEFAULTS:
        if key in stored:
            try:
                result.update(validate({key: stored[key]}))
            except SpeakerError:
                pass
    return result


def settings(stored):
    """Saved settings over the defaults."""
    return {**DEFAULTS, **clean(stored)}


def position(n):
    """(row, column) of speaker n, both counted from 0."""
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= COUNT:
        raise SpeakerError(f'Speaker must be 1 – {COUNT}')
    return (n - 1) // COLUMNS, (n - 1) % COLUMNS


def reach(n, lift):
    """Lowest and highest height (cm) speaker n's centre can be brought to."""
    above = lift.rows_above[position(n)[0]]
    return tuple(_fmt(round(lift.to_cm(e) + above, 1)) for e in lift.esp)


def plan(n, height_cm, cfg, lift):
    """
    What to send to bring speaker n's centre to height_cm. 'problem' is set when it cannot get there.
    'reference_cm' is where the ESP puts the cart's reference point (the bottom of speakers 7 and 8)
    and 'column_command' the sideways command ("" = none): the 3D room sets its axes with them.
    """
    row, col = position(n)
    esp = round(lift.to_esp(height_cm - lift.rows_above[row]))
    low, high = reach(n, lift)
    column_command = cfg['column_commands'][col]
    problem = None
    if not lift.esp[0] <= esp <= lift.esp[1]:
        problem = f'Speaker {n} reaches {low} … {high} cm, not {_fmt(height_cm)} cm'
    return {
        'speaker': n,
        'name': f'Speaker {n}',
        'row': row + 1,
        'column': COLUMN_NAMES[col],
        'esp': esp,
        'reference_cm': _fmt(round(lift.to_cm(esp), 2)),
        'column_command': column_command,
        'reach_cm': [low, high],
        'commands': [c for c in (column_command, f'ESP,{esp}') if c],
        'problem': problem,
    }


def plans(height_cm, cfg, lift):
    """All 8 plans, plus the heights every speaker can reach (None if there are none)."""
    every = [plan(n, height_cm, cfg, lift) for n in range(1, COUNT + 1)]
    low = max(p['reach_cm'][0] for p in every)
    high = min(p['reach_cm'][1] for p in every)
    return every, ([low, high] if low <= high else None)


def _fmt(value):
    return int(value) if float(value).is_integer() else value
