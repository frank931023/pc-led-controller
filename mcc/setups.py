"""
Saved setups: named sets of axis targets, one JSON file each.

    {"id": "20261124-101530-3fa1", "name": "Near field 0.5 m", "description": "...",
     "created": "...", "updated": "...", "source": "setup" | "live" | "library",
     "axes": {"hat.z": 68, "hat.rot": 90, "frontTable.table": "open", ...},
     "key_points": {"hat": {"Mouth (HATS MRP)": [170.5, 245, 141]}, ...},
     "overlays": {"points": [...], "circles": [...], "distances": [...]},
     "warnings": ["..."]}

Everything is in room coordinates (cm, degrees; see mcc/rig_survey.json), a choice by its option.

The axes keys are the axis ids of the axis table (built from mcc/rig_survey.json), so a saved setup can be sent
to POST /api/room/apply as is. The axes are the carts' reference points (the turntable centre, ...);
key_points is where the points a test is about (the HATS mouth, Speaker 1 … 8, ...) were when it was
saved (mcc/room/keypoints.py), so mcc/room/review.py can tell when a later change of the rig survey
moved one. source tells whether the numbers were drawn in the 3D room
("setup"), read back from the rig ("live"), or ship with the code ("library").

overlays are drawing aids for the 3D room only (they never move anything): marker points
attached to objects (e.g. the DUT on the table, offset in cm along the room's x / y / z), white
dashed reference circles (radii in cm), and pinned distances between objects. Their meaning lives
in static/room/overlays.js.

Setups from before the room coordinates (metres in the old 3D scene, ids like "hats.mrp") are
converted by migrate(): at start for the saved ones (the old file is kept in data/setups/_old/).
A value the rig cannot reach is set to the nearest one it can, and the setup says so in
"warnings".

Two places:
  data/setups/        setups saved from the 3D room (read / write)
  mcc/setup_library/  examples that ship with the code, e.g. the 14 MS Teams V5 setups
                      (read only: save a copy to change one)
"""

import json
import math
import os
import re
import secrets
import shutil
import threading
from datetime import datetime

from .speakers import stack_of
from .storage import write_json_atomic

SETUP_ID_RE = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
REF_RE = re.compile(r'^[A-Za-z0-9_.-]{1,32}$')       # ids of points, circles, objects
MAX_NAME = 120
MAX_DESCRIPTION = 4000
MAX_LABEL = 80
LIMITS = {'points': 40, 'circles': 20, 'distances': 30}
POINT_STYLES = ('dut', 'ghost', 'point')
MAX_OFFSET = 1000           # cm: offsets of points and circles, circle radii
MIN_RADIUS = 5              # cm
MAX_WARNINGS = 40


class SetupError(ValueError):
    pass


def clean_axes(raw, axes):
    """Keep the axes the table knows, clamped to their travel (a choice: one of its options).
    Returns (axes, dropped ids)."""
    by_id = {a.id: a for a in axes}
    out, dropped = {}, []
    for aid, value in (raw or {}).items() if isinstance(raw, dict) else []:
        ax = by_id.get(aid)
        if ax is not None and ax.is_choice and value in ax.options:
            out[aid] = value
        elif ax is None or ax.is_choice or isinstance(value, bool) or not isinstance(value, (int, float)):
            dropped.append(str(aid))
        else:
            out[aid] = round(min(ax.max, max(ax.min, float(value))), 2)
    return out, dropped


def _num(v, low, high, default=0.0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return round(min(high, max(low, float(v))), 4)


def _vec(v):
    """An offset along the room's x / y / z, cm."""
    v = v if isinstance(v, list) and len(v) == 3 else [0, 0, 0]
    return [_num(x, -MAX_OFFSET, MAX_OFFSET) for x in v]


def _ref(v):
    v = str(v or '')
    return v if REF_RE.match(v) else None


def _label(v):
    return str(v or '').strip()[:MAX_LABEL]


def clean_overlays(raw):
    """
    The overlays of a setup with every field checked (a broken item is dropped, not the setup).
    References (point "on", circle "at", distance ends) are only checked for shape here: the
    3D room knows which objects exist and skips what it cannot resolve.
    """
    if not isinstance(raw, dict):
        return {'points': [], 'circles': [], 'distances': []}
    points, circles, distances = [], [], []
    for p in (raw.get('points') or [])[:LIMITS['points']]:
        if isinstance(p, dict) and _ref(p.get('id')) and _ref(p.get('on')):
            points.append({'id': p['id'], 'label': _label(p.get('label')), 'on': p['on'],
                           'offset': _vec(p.get('offset')),
                           'style': p.get('style') if p.get('style') in POINT_STYLES else 'point'})
    for c in (raw.get('circles') or [])[:LIMITS['circles']]:
        if not (isinstance(c, dict) and _ref(c.get('id')) and _ref(c.get('at'))):
            continue
        radii = [_num(r, MIN_RADIUS, MAX_OFFSET) for r in (c.get('radii') or [])[:6]
                 if isinstance(r, (int, float)) and not isinstance(r, bool) and r > 0]
        if radii:
            circles.append({'id': c['id'], 'at': c['at'], 'offset': _vec(c.get('offset')), 'radii': radii,
                            'span': 'half' if c.get('span') == 'half' else 'full',
                            'level': 'mouth' if c.get('level') == 'mouth' else 'anchor',
                            'label': _label(c.get('label'))})
    for d in (raw.get('distances') or [])[:LIMITS['distances']]:
        if isinstance(d, dict) and _ref(d.get('from')) and _ref(d.get('to')) and d['from'] != d['to']:
            distances.append({'from': d['from'], 'to': d['to']})
    return {'points': points, 'circles': circles, 'distances': distances}


# ── setups from before the room coordinates ─────────
# The old 3D scene: metres, origin in the middle of the floor, x to the right, z towards the Dixie
# end, y up; one object per cart. Old object -> the cart where it stood: its "Front DUT table" and
# "Mic boom 1" were at the Dixie end, which is the rear (the front is the camera elevator end).
OLD_CARTS = {'speakers': 'cameraLift', 'screen': 'dixie', 'hats': 'hat', 'tableFront': 'rearTable',
             'tableBack': 'frontTable', 'micRig1': 'rearCeiling', 'micRig2': 'frontCeiling'}
OLD_TABLE_THICKNESS = 0.05  # m: the old scene's table top was its "lift" plus this
NO_MOTOR = {'speakers.x': 'speaker array left / right', 'screen.lift': 'display height',
            'screen.z': 'display position (the Dixie cart does not move)', 'hats.head': 'HATS head tilt'}


def _old_axes(survey):
    """old id -> (new id, old value -> new value)."""
    room = survey.room
    x = lambda v: v * 100 + room['x'] / 2               # noqa: E731
    y = lambda v: room['y'] / 2 - v * 100               # noqa: E731
    table_top = lambda v: (v + OLD_TABLE_THICKNESS) * 100                # noqa: E731
    return {
        'speakers.lift': ('cameraLift.z', lambda v: v * 100 - stack_of(survey.carts['cameraLift']).top / 2),
        'hats.x': ('hat.x', x), 'hats.z': ('hat.y', y),
        'hats.mrp': ('hat.z', lambda v: v * 100 - survey.carts['hat'].tracked_point.above[0]),     # the mouth
        'hats.rot': ('hat.rot', float),
        'tableFront.z': ('rearTable.y', y), 'tableFront.lift': ('rearTable.top', table_top),
        'tableBack.z': ('frontTable.y', y), 'tableBack.lift': ('frontTable.top', table_top),
        'micRig1.x': ('rearCeiling.x', x), 'micRig1.z': ('rearCeiling.y', y), 'micRig1.h': ('rearCeiling.z', lambda v: v * 100),
        'micRig2.x': ('frontCeiling.x', x), 'micRig2.z': ('frontCeiling.y', y), 'micRig2.h': ('frontCeiling.z', lambda v: v * 100),
    }


def is_old(setup):
    return any(str(k).split('.')[0] in OLD_CARTS for k in (setup.get('axes') or {}))


def _old_offset(v):
    """Old scene offset (m, x right / y up / z towards Dixie) -> room offset (cm, x / y / z)."""
    ox, oy, oz = (v if isinstance(v, list) and len(v) == 3 else [0, 0, 0])
    return [round(ox * 100, 1), round(-oz * 100, 1), round(oy * 100, 1)]


def _old_overlays(raw):
    ref = lambda r: OLD_CARTS.get(r, r)                 # noqa: E731
    o = raw if isinstance(raw, dict) else {}
    return {
        'points': [{**p, 'on': ref(p.get('on')), 'offset': _old_offset(p.get('offset'))} for p in o.get('points') or []],
        'circles': [{**c, 'at': ref(c.get('at')), 'offset': _old_offset(c.get('offset')),
                     'radii': [round(r * 100, 1) for r in c.get('radii') or [] if isinstance(r, (int, float))]}
                    for c in o.get('circles') or []],
        'distances': [{'from': ref(d.get('from')), 'to': ref(d.get('to'))} for d in o.get('distances') or []],
    }


def migrate(setup, survey, axes):
    """An old setup (metres in the old scene) in room coordinates. Values the rig cannot reach are
    set to the nearest one it can, and listed in "warnings"; axes the rig cannot move are dropped (a
    HATS head tilt stays as a note: it is set by hand)."""
    by_id = {a.id: a for a in axes}
    old = _old_axes(survey)
    values, warnings, notes = {}, [], []
    for aid, v in (setup.get('axes') or {}).items():
        if aid in NO_MOTOR:
            if aid == 'hats.head' and v:
                notes.append(f'HATS head tilt {v:g}° (set by hand: no motor)')
            continue
        if aid not in old or isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        new_id, convert = old[aid]
        ax = by_id[new_id]
        value = convert(v)
        kept = min(ax.max, max(ax.min, value))
        if abs(kept - value) > 0.05:
            warnings.append(f'{ax.label}: out of reach, set to {kept:g} {ax.unit} '
                            f'(it reaches {ax.min:g} – {ax.max:g} {ax.unit})')
        values[new_id] = round(kept, 1)
    for cart in ('frontTable', 'rearTable'):
        if f'{cart}.top' in values:
            values[f'{cart}.table'] = 'open'    # the old tables were always up
    description = setup.get('description') or ''
    if notes:
        description = '\n'.join([description, *notes]).strip()
    return {**setup, 'axes': values, 'description': description, 'overlays': clean_overlays(_old_overlays(setup.get('overlays'))),
            'warnings': warnings[:MAX_WARNINGS]}


class SetupStore:
    def __init__(self, directory, library_dir=None):
        self.dir = directory
        self.library_dir = library_dir
        self._lock = threading.Lock()

    def migrate_saved(self, survey, axes):
        """Convert the saved setups from before the room coordinates (see migrate()); the old
        file is kept in <dir>/_old/. Returns the ids converted."""
        done = []
        with self._lock:
            for setup_id, setup in self._read_dir(self.dir).items():
                if not is_old(setup):
                    continue
                path = self._path(setup_id)
                backup = os.path.join(self.dir, '_old', os.path.basename(path))
                os.makedirs(os.path.dirname(backup), exist_ok=True)
                if not os.path.exists(backup):
                    shutil.copyfile(path, backup)
                write_json_atomic(path, migrate(setup, survey, axes))
                done.append(setup_id)
        return done

    def _path(self, setup_id):
        if not SETUP_ID_RE.match(setup_id or ''):
            raise SetupError('Bad setup id')
        return os.path.join(self.dir, f'{setup_id}.json')

    @staticmethod
    def _read_dir(directory, **extra):
        out = {}
        if not directory or not os.path.isdir(directory):
            return out
        for name in sorted(os.listdir(directory)):
            if name.endswith('.json'):
                try:
                    with open(os.path.join(directory, name), encoding='utf-8') as f:
                        setup = json.load(f)
                except (OSError, ValueError):
                    continue                        # a broken file must not hide the others
                if isinstance(setup, dict) and setup.get('id'):
                    out[setup['id']] = {**setup, **extra}
        return out

    def _library(self):
        return self._read_dir(self.library_dir, readonly=True, source='library')

    def list(self):
        """Saved setups (newest change first), then the examples in file order."""
        saved = sorted(self._read_dir(self.dir).values(), key=lambda s: s.get('updated') or '', reverse=True)
        library = [s for s in self._library().values() if s['id'] not in {x['id'] for x in saved}]
        return saved + library

    def get(self, setup_id):
        try:
            with open(self._path(setup_id), encoding='utf-8') as f:
                return json.load(f)
        except SetupError:
            return None
        except (OSError, ValueError):
            return self._library().get(setup_id)

    def find(self, name):
        """The setup ACQUA means by `name` (its setup_id): the one with that id, else with that name,
        case not counted. None when there is none; SetupError when two setups go by it."""
        key = str(name).casefold()
        setups = self.list()
        for field in ('id', 'name'):
            hits = [s for s in setups if str(s.get(field) or '').casefold() == key]
            if len(hits) > 1:
                raise SetupError(f'{len(hits)} setups are called "{name}": rename all but one')
            if hits:
                return hits[0]
        return None

    def is_library(self, setup_id):
        return setup_id in self._library() and not os.path.isfile(self._path(setup_id))

    def save(self, data, axes, setup_id=None, key_points=None):
        """Create (setup_id None) or update a setup. key_points: axis values -> where the key points
        are (recorded with it). Raises SetupError / OSError."""
        name = str(data.get('name') or '').strip()
        if not name:
            raise SetupError('A setup needs a name')
        if len(name) > MAX_NAME:
            raise SetupError(f'Name: at most {MAX_NAME} characters')
        description = str(data.get('description') or '').strip()[:MAX_DESCRIPTION]
        values, dropped = clean_axes(data.get('axes'), axes)
        if not values:
            raise SetupError('A setup needs at least one known axis')

        now = datetime.now().isoformat(timespec='seconds')
        with self._lock:
            if setup_id and self.is_library(setup_id):
                raise SetupError('Examples are read only: save a copy instead')
            existing = self.get(setup_id) if setup_id else None
            if setup_id and existing is None:
                raise SetupError('Setup not found')
            setup = {
                'id': setup_id or f'{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}',
                'name': name, 'description': description,
                'created': existing['created'] if existing else now, 'updated': now,
                'source': data.get('source') if data.get('source') in ('setup', 'live') else 'setup',
                'axes': values,
                'key_points': key_points(values) if key_points else {},
                'overlays': clean_overlays(data.get('overlays')),
            }
            write_json_atomic(self._path(setup['id']), setup)
        return setup, dropped

    def delete(self, setup_id):
        """True when deleted. Examples cannot be deleted (raises SetupError)."""
        with self._lock:
            if self.is_library(setup_id):
                raise SetupError('Examples are read only')
            try:
                os.remove(self._path(setup_id))
                return True
            except (OSError, SetupError):
                return False
