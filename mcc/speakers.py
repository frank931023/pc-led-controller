"""
The 8-speaker array on the camera lift cart: one button per speaker that brings it to
the middle of the room at a chosen height.

Numbering, seen from the front (standing where the speakers point at):

      left  right
       1     2      row 1 (top)
       3     4      row 2
       5     6      row 3
       7     8      row 4 (bottom)

Bringing speaker n to height H (cm above the floor) takes two firmware commands:
  1. its column to the middle: SXML for the left column, SXMR for the right one
     (column_commands; "" = do not move sideways)
  2. the elevator: ESP,<H - row offset>

row_offsets_cm is how far each row's centre sits above the height ESP reports (negative =
below). The default assumes ESP reports the array's centre and the 3D model's 24 cm row
spacing: +36, +12, -12, -36. Measure them on the rig and save them per device.

Pure logic: no Flask, no I/O.
"""

import math

ESP_MIN, ESP_MAX = 82, 182          # the elevator's firmware limits (cm)
ROWS, COLUMNS = 4, 2
COUNT = ROWS * COLUMNS
COLUMN_NAMES = ('left', 'right')
COLUMN_COMMANDS = ('SXML', 'SXMR', '')

DEFAULTS = {
    'target_cm': 130,                       # "the middle": the 3D model's default array height
    'row_offsets_cm': [36, 12, -12, -36],
    'column_commands': ['SXML', 'SXMR'],
}

HEIGHT_LIMITS = (0, 400)            # a target height outside this is a typo
OFFSET_LIMIT = 200                  # |row offset| above this is a typo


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
    Settings sent by the page, e.g. {"row_offsets_cm": [40, 15, -10, -35]}. Fields left out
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
    if 'row_offsets_cm' in data:
        rows = data['row_offsets_cm']
        if not isinstance(rows, list) or len(rows) != ROWS:
            raise SpeakerError(f'row_offsets_cm needs {ROWS} numbers, top row first')
        cleaned['row_offsets_cm'] = [_number(v, f'row {i + 1} offset', -OFFSET_LIMIT, OFFSET_LIMIT)
                                     for i, v in enumerate(rows)]
    if 'column_commands' in data:
        cols = data['column_commands']
        if not isinstance(cols, list) or len(cols) != COLUMNS or any(c not in COLUMN_COMMANDS for c in cols):
            raise SpeakerError('column_commands needs 2 entries (left, right), each SXML, SXMR or ""')
        cleaned['column_commands'] = list(cols)
    return cleaned


def clean(stored):
    """Lenient version for the device file: anything invalid is dropped (defaults apply)."""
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


def reach(n, cfg):
    """Lowest and highest height (cm) speaker n can be brought to."""
    offset = cfg['row_offsets_cm'][position(n)[0]]
    return ESP_MIN + offset, ESP_MAX + offset


def plan(n, height_cm, cfg):
    """What to send to bring speaker n to height_cm. 'problem' is set when it cannot get there."""
    row, col = position(n)
    offset = cfg['row_offsets_cm'][row]
    esp = round(height_cm - offset)
    low, high = reach(n, cfg)
    column_command = cfg['column_commands'][col]
    problem = None
    if not ESP_MIN <= esp <= ESP_MAX:
        problem = f'Speaker {n} reaches {_fmt(low)} … {_fmt(high)} cm, not {_fmt(height_cm)} cm'
    return {
        'speaker': n,
        'name': f'Speaker {n}',
        'row': row + 1,
        'column': COLUMN_NAMES[col],
        'esp': esp,
        'reach_cm': [low, high],
        'commands': [c for c in (column_command, f'ESP,{esp}') if c],
        'problem': problem,
    }


def plans(height_cm, cfg):
    """All 8 plans, plus the heights every speaker can reach (None if there are none)."""
    every = [plan(n, height_cm, cfg) for n in range(1, COUNT + 1)]
    low = max(p['reach_cm'][0] for p in every)
    high = min(p['reach_cm'][1] for p in every)
    return every, ([low, high] if low <= high else None)


def _fmt(value):
    return int(value) if float(value).is_integer() else value
