"""
The rig as measured in the room (mcc/rig_survey.json): where each cart's reference point is, in
absolute room coordinates (cm), for any firmware position of its axes. The axis table the control
center moves the rig with is built from it (Survey.axes), so there is one set of numbers.

A measurement is what a tape gives: "at firmware position fw, the reference point is cm from wall W".
Two measurements on one axis fix where it is and how far it goes per firmware unit (a straight line
through both). The firmware's own unit (mm, or cm for the camera elevator) is only used to report how
far the measured line is from it (`scale`: 1.0 = exactly one firmware unit per mm), never to correct
it: the Front ceiling Z really goes 82 cm for 920 "mm". With a single measurement the axis is assumed
to go one firmware unit per firmware unit, away from the wall it was measured from, and its far end
is not known. A rotation (ch R) needs no measurement: -180 … 180 degrees, and Home ends at 0.

A cart that turns may name its tracked point (the yellow dot on a mic ring, the HATS mouth): the
point the 3D room's side panel shows and sets. It is `distance` cm from the reference point
horizontally, turning with the rotation axis, and `above` cm higher (TrackedPoint.at). RoomConfig
.edit_cart() changes those numbers and the rest of a cart's measurements from the 3D room (its
Settings): it writes them to the first path of the config (data/rig_survey.json), so the bundled
file is never changed. That file holds only the measurements set there: it goes on top of the
bundled file, which says what there is (merged). Each of them notes the bundled number it replaced,
so a later change of the bundled file under it shows (overrides: "stale"); export() is the
survey as this machine uses it, laid out as the bundled file is (format_survey), to be committed
as the new mcc/rig_survey.json.

A position a cart stands at (fixed, or put there by a choice) is measured like a point: cm from
a wall of its axis ("from", the near wall when not given).

Nothing here moves anything.
"""

import copy
import json
import logging
import math
import os
import threading
from dataclasses import dataclass, field
from typing import NamedTuple
from datetime import date

from ..storage import write_json_atomic
from .axes import CHANNELS, CHOICE_COMMANDS, Axis

log = logging.getLogger('mcc.room')

SURVEY_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rig_survey.json')

ROOM_AXES = ('x', 'y', 'z')
# wall -> (room axis, at the room's far end, cm grows away from it)
WALLS = {
    'left': ('x', False), 'right': ('x', True),
    'dixie': ('y', False), 'elevator': ('y', True),
    'floor': ('z', False),
}
SIDE_WALLS = ('left', 'right', 'dixie', 'elevator')
NEAR_WALL = {'x': 'left', 'y': 'dixie', 'z': 'floor'}     # a position's wall when it names none
HOME_ENDS = ('min', 'max')
ANGLE = 'R'
LABELS = {'x': 'X', 'y': 'Y', 'z': 'Z', 'top': 'Table height', 'rot': 'Rotation'}
# What a rule says (rules in rig_survey.json):
#   before-home  `command` (on `carts`) needs `needs` first
#   no-rotation  the cart must not turn within `cm` of wall `from` ("walls": every wall, at its rotation radius)
#   note         something to know about one axis (`cart`, `axis`)
#   order        along room axis `axis`, `carts` stay in this order: each at least as far as the next
#                (Front ceiling Y >= HAT Y >= Rear ceiling Y); checked before every job, on every step
RULE_KINDS = ('before-home', 'no-rotation', 'note', 'order')
EDIT_LIMITS = (0, 500)      # cm: what the side panel may set a tracked point, rotation radius or offset to


def rule_carts(rule):
    return rule.get('carts') or [rule.get('cart')]


class SurveyError(ValueError):
    pass


@dataclass(frozen=True)
class Point:
    fw: float
    at: float               # room coordinate, cm
    wall: str
    cm: float               # as measured: distance from the wall
    estimated: bool = False
    basis: str = ''


class Position(NamedTuple):
    """Where a cart stands along a room axis it does not move along (fixed, or a choice's place)."""
    at: float               # room coordinate, cm
    estimated: bool
    basis: str
    wall: str               # measured from
    cm: float               # as measured: distance from that wall

    def view(self):
        return {'at': self.at, 'cm': self.cm, 'from': self.wall, 'estimated': self.estimated, 'basis': self.basis}


@dataclass(frozen=True)
class SurveyAxis:
    cart: str
    name: str               # the cart's axis: x / y / z / top / rot
    ch: str
    label: str
    room_axis: str | None   # x / y / z; None for a rotation
    points: tuple
    home: str | None        # min / max: the end Home drives to; None: no homing (elevator, table top)
    slope: float            # room units per firmware unit (sign = direction in the room)
    offset: float           # room value at firmware 0

    @property
    def id(self):
        return f'{self.cart}.{self.name}'

    @property
    def is_angle(self):
        return self.ch == ANGLE

    @property
    def unit(self):
        return 'deg' if self.is_angle else 'cm'

    @property
    def estimated(self):
        return any(p.estimated for p in self.points)

    @property
    def measured(self):
        """Every number it needs was measured: both ends (a rotation needs none)."""
        return self.is_angle or (len(self.points) == 2 and not self.estimated)

    @property
    def fw_range(self):
        """(lowest, highest) firmware position known (measured or estimated); one point: (fw, None)."""
        if self.is_angle:
            return CHANNELS[ANGLE].limits
        fws = sorted(p.fw for p in self.points)
        return (fws[0], fws[-1] if len(fws) > 1 else None)

    @property
    def home_fw(self):
        if self.is_angle:
            return 0                        # RH homes, backs off, and ends at 0
        low, high = self.fw_range
        return {'min': low, 'max': high}.get(self.home)

    @property
    def scale(self):
        """How far one firmware unit really goes, in firmware units (1.0 = as the firmware says)."""
        return 1.0 if self.is_angle else abs(self.slope) / CHANNELS[self.ch].cm

    def to_room(self, fw):
        return self.offset + self.slope * fw

    def to_fw(self, at):
        return (at - self.offset) / self.slope

    @property
    def span(self):
        """(low, high) room values it reaches; one point: (that value, that value)."""
        low, high = self.fw_range
        ends = [self.to_room(low)] + ([] if high is None else [self.to_room(high)])
        return min(ends), max(ends)

    def view(self):
        low, high = self.fw_range
        return {
            'id': self.id, 'cart': self.cart, 'name': self.name, 'label': self.label, 'ch': self.ch,
            'unit': self.unit, 'room_axis': self.room_axis, 'firmware_unit': CHANNELS[self.ch].firmware_unit,
            'fw_min': low, 'fw_max': high,
            'at_min': round(self.to_room(low), 1), 'at_max': None if high is None else round(self.to_room(high), 1),
            'home': 'zero' if self.is_angle else self.home, 'home_fw': self.home_fw,
            'home_at': None if self.home_fw is None else round(self.to_room(self.home_fw), 1),
            'cm_per_unit': None if self.is_angle else round(self.slope, 5), 'scale': round(self.scale, 4),
            'estimated': self.estimated, 'measured': self.measured,
            'points': [{'fw': p.fw, 'from': p.wall, 'cm': p.cm, 'at': round(p.at, 1),
                        'estimated': p.estimated, 'basis': p.basis} for p in self.points],
        }


@dataclass(frozen=True)
class Choice:
    """A mechanism with two positions and nothing in between (the camera slider, a table folded)."""
    cart: str
    name: str
    label: str
    ch: str
    options: dict           # option -> command, or None when `by` another axis
    by: dict                # option -> axis id of the same cart that does it
    at: dict = field(default_factory=dict)      # option -> {room axis: Position}: where it puts the cart
    turn: dict = field(default_factory=dict)    # option -> degrees its turntable turns to (the Dixie camera)
    home: str | None = None                     # the option Home leaves it in (None: not known)

    @property
    def id(self):
        return f'{self.cart}.{self.name}'

    @property
    def default(self):
        return self.home or next(iter(self.options))

    def view(self):
        return {'id': self.id, 'name': self.name, 'label': self.label, 'ch': self.ch,
                'options': self.options, 'by': self.by, 'home': self.home, 'turn': self.turn,
                'at': {o: {k: p.view() for k, p in place.items()} for o, place in self.at.items()}}


@dataclass(frozen=True)
class TrackedPoint:
    """
    The point a cart that turns is about: `distance` cm from its reference point horizontally,
    turning with its rotation axis, and `above` cm higher. 0° points at the Dixie wall, +90° at
    the right wall (as the 3D model turns), so at angle a:
        x = ref.x + distance * sin(a),   y = ref.y - distance * cos(a),   z = ref.z + above
    distance and above: (cm, estimated, basis).
    """
    label: str
    distance: tuple
    above: tuple

    def at(self, ref, degrees):
        a = math.radians(degrees)
        d = self.distance[0]
        return {'x': ref['x'] + d * math.sin(a), 'y': ref['y'] - d * math.cos(a), 'z': ref['z'] + self.above[0]}

    def view(self):
        return {'label': self.label,
                **{k: {'value': v, 'estimated': est, 'basis': basis}
                   for k, (v, est, basis) in (('distance', self.distance), ('above', self.above))}}


@dataclass(frozen=True)
class Cart:
    id: str
    device: str
    label: str
    model: str              # which 3D model draws it (static/room/carts.js); "" = none
    reference: str
    rotation_radius: float | None
    rotation_estimated: bool
    fixed: dict             # room axis -> Position, for the axes the cart cannot move along
    axes: dict = field(default_factory=dict)        # name -> SurveyAxis
    choices: dict = field(default_factory=dict)     # name -> Choice
    offsets: dict = field(default_factory=dict)     # name -> (cm, estimated, basis)
    offset_labels: dict = field(default_factory=dict)   # name -> what it is, for the 3D room (optional)
    offset_toward: dict = field(default_factory=dict)   # name -> the wall it points to from the reference point (optional)
    tracked_point: TrackedPoint | None = None

    def reach_along(self, axis, room):
        """(lowest, highest) room cm the reference point can be at along a room axis: where it stands,
        its travel, or its choice's places; else the middle of the room (the floor along z)."""
        if axis in self.fixed:
            return self.fixed[axis].at, self.fixed[axis].at
        for a in self.axes.values():
            if a.room_axis == axis:
                return a.span
        places = [p[axis].at for c in self.choices.values() for p in c.at.values() if axis in p]
        if places:
            return min(places), max(places)
        middle = 0.0 if axis == 'z' else room[axis] / 2
        return middle, middle

    def offsets_beyond_walls(self, room):
        """Each offset that points to a wall (toward) and, from somewhere the reference point can be,
        ends beyond that wall: a number measured from the wrong wall, or too big."""
        out = []
        for name, wall in self.offset_toward.items():
            axis, far = WALLS[wall]
            low, high = self.reach_along(axis, room)
            gap = room[axis] - high if far else low
            value = self.offsets[name][0]
            if value > gap + 1e-9:
                out.append(f'{self.offset_labels.get(name) or name}: the reference point can be {gap:g} cm from the '
                           f'{wall} wall, so {value:g} cm toward it ends {value - gap:g} cm beyond the wall')
        return out

    def view(self):
        return {
            'id': self.id, 'device': self.device, 'label': self.label, 'model': self.model,
            'reference': self.reference,
            'tracked_point': self.tracked_point.view() if self.tracked_point else None,
            'rotation_radius': self.rotation_radius, 'rotation_estimated': self.rotation_estimated,
            'fixed': {k: p.view() for k, p in self.fixed.items()},
            'axes': {name: a.view() for name, a in self.axes.items()},
            'choices': {name: c.view() for name, c in self.choices.items()},
            'offsets': {k: {'value': v, 'estimated': est, 'basis': basis, 'label': self.offset_labels.get(k, ''),
                            'toward': self.offset_toward.get(k)} for k, (v, est, basis) in self.offsets.items()},
        }


@dataclass(frozen=True)
class Survey:
    room: dict              # x / y / z: inside size, cm
    carts: dict             # id -> Cart
    rules: tuple
    speed: dict             # firmware channel -> room units per second
    choice_seconds: float

    def axis(self, axis_id):
        cart, _, name = axis_id.partition('.')
        return self.carts[cart].axes[name]

    def axes(self):
        """The axis table: every axis and choice, cart by cart in file order (also the move order)."""
        out = []
        for cart in self.carts.values():
            for a in cart.axes.values():
                low, high = a.span
                out.append(Axis(
                    id=a.id, cart=cart.id, device=cart.device, ch=a.ch, label=f'{cart.label} — {a.label}', short=a.label,
                    unit=a.unit, min=round(low, 4), max=round(high, 4),
                    scale=1 / a.slope, origin=a.offset, home_fw=a.home_fw, speed=self.speed[a.ch],
                    default=round(a.to_room(a.home_fw) if a.home_fw is not None else low, 4),
                    verified=a.measured,
                    note='' if a.measured else 'Not every number of it is measured yet (rig_survey.json)'))
            for c in cart.choices.values():
                out.append(Axis(
                    id=c.id, cart=cart.id, device=cart.device, ch=c.ch, label=f'{cart.label} — {c.label}', short=c.label,
                    unit='choice', speed=self.choice_seconds, default=c.default,
                    verified=True, options=dict(c.options), by=dict(c.by), home_option=c.home))
        return out

    def order_axes(self, rule):
        """An order rule's axis ids, the one that must be furthest along first."""
        return [next(a.id for a in self.carts[cid].axes.values() if a.room_axis == rule['axis'])
                for cid in rule['carts']]

    def no_rotation(self, cart_id):
        """Where the cart must not turn: [{rule, label, wall, cm}], each "the reference point is at
        most cm from that wall". A rule `from: walls` is every wall at the cart's rotation radius."""
        cart = self.carts[cart_id]
        out = []
        for rule in self.rules:
            if rule['kind'] != 'no-rotation' or cart_id not in rule_carts(rule):
                continue
            walls = SIDE_WALLS if rule['from'] == 'walls' else (rule['from'],)
            cm = cart.rotation_radius if rule['from'] == 'walls' else float(rule['cm'])
            out += [{'rule': rule['id'], 'label': rule['label'], 'wall': w, 'cm': cm} for w in walls]
        return out

    def view(self):
        return {'units': {'length': 'cm', 'angle': 'deg'}, 'room': self.room,
                'carts': {k: {**c.view(), 'no_rotation': self.no_rotation(k)} for k, c in self.carts.items()},
                'rules': list(self.rules)}


# ── reading the file ─────────────────────────────

def _number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SurveyError(f'{where}: expected a number, got {value!r}')
    return float(value)


def _maybe_estimated(value):
    """A number, or {"value": n, "estimated": true, "basis": "..."} -> (n, estimated, basis)."""
    if isinstance(value, dict):
        return value.get('value'), bool(value.get('estimated')), value.get('basis', '')
    return value, False, ''


def _point(raw, room, where):
    wall = raw.get('from')
    if wall not in WALLS:
        raise SurveyError(f'{where}: "from" must be one of {", ".join(WALLS)}, got {wall!r}')
    axis, far = WALLS[wall]
    cm = _number(raw.get('cm'), f'{where}.cm')
    return Point(fw=_number(raw.get('fw'), f'{where}.fw'), at=room[axis] - cm if far else cm,
                 wall=wall, cm=cm, estimated=bool(raw.get('estimated')), basis=raw.get('basis', ''))


def _axis(cart, name, raw, room, where):
    ch = raw.get('ch')
    if ch not in CHANNELS:
        raise SurveyError(f'{where}.ch: unknown firmware axis {ch!r} (one of {", ".join(CHANNELS)})')
    label = str(raw.get('label') or LABELS.get(name, name))
    if ch == ANGLE:
        if raw.get('points') or raw.get('home'):
            raise SurveyError(f'{where}: a rotation needs no points and no home (-180 … 180°, Home ends at 0)')
        return SurveyAxis(cart=cart, name=name, ch=ch, label=label, room_axis=None, points=(), home=None,
                          slope=1.0, offset=0.0)
    home = raw.get('home')
    if home is not None and home not in HOME_ENDS:
        raise SurveyError(f'{where}.home: must be min or max, got {home!r}')
    points = tuple(_point(p, room, f'{where}.points[{i}]') for i, p in enumerate(raw.get('points') or []))
    if not points:
        raise SurveyError(f'{where}: needs at least one measured point')
    room_axes = {WALLS[p.wall][0] for p in points}
    if len(room_axes) != 1:
        raise SurveyError(f'{where}: all points must be measured along the same room axis (walls {sorted(room_axes)})')
    if len(points) == 1:
        p = points[0]
        slope = (-1 if WALLS[p.wall][1] else 1) * CHANNELS[ch].cm
    else:
        a, b = points[0], points[-1]
        if a.fw == b.fw:
            raise SurveyError(f'{where}: the two points need different firmware positions')
        slope = (b.at - a.at) / (b.fw - a.fw)
    limits = CHANNELS[ch].limits
    low, high = min(p.fw for p in points), max(p.fw for p in points)
    if limits and (high < limits[0] or low > limits[1]):
        raise SurveyError(f'{where}: firmware {low:g} … {high:g} is outside what {CHANNELS[ch].move} accepts '
                          f'({limits[0]} … {limits[1]} {CHANNELS[ch].firmware_unit})')
    return SurveyAxis(cart=cart, name=name, ch=ch, label=label, room_axis=room_axes.pop(), points=points,
                      home=home, slope=slope, offset=points[0].at - slope * points[0].fw)


def _position(value, axis, room, where):
    """cm, "centre", or {"value": cm or "centre", "from": wall, "estimated": true, "basis": ...}
    along room axis `axis` -> Position. "from" is a wall of that axis (the near one when not given)."""
    v, est, basis = _maybe_estimated(value)
    wall = (value.get('from') if isinstance(value, dict) else None) or NEAR_WALL[axis]
    if WALLS.get(wall, (None,))[0] != axis:
        walls = ' or '.join(w for w, (a, _) in WALLS.items() if a == axis)
        raise SurveyError(f'{where}.from: along {axis} a position is measured from the {walls} wall, got {wall!r}')
    if v == 'centre':
        v, wall, basis = room[axis] / 2, NEAR_WALL[axis], basis or 'the middle of the room'
    cm = _number(v, where)
    return Position(at=room[axis] - cm if WALLS[wall][1] else cm, estimated=est, basis=basis, wall=wall, cm=cm)


def _place(raw, room, where):
    """An option's `at`: {room axis: a position (_position)}."""
    out = {}
    for k, value in (raw or {}).items():
        if k not in ROOM_AXES:
            raise SurveyError(f'{where}: {k!r} is not a room axis (x, y, z)')
        out[k] = _position(value, k, room, f'{where}.{k}')
    return out


def _choice(cart, name, raw, axes, room, where):
    options, by, channels, at, turn = {}, {}, set(), {}, {}
    for option, o in (raw.get('options') or {}).items():
        o = o if isinstance(o, dict) else {}
        if o.get('at'):
            at[option] = _place(o['at'], room, f'{where}.options.{option}.at')
        if 'turn' in o:
            turn[option] = _number(o['turn'], f'{where}.options.{option}.turn')
        if o.get('by'):
            if o['by'] not in axes:
                raise SurveyError(f'{where}.options.{option}: "by" names no axis of this cart ({o["by"]!r})')
            options[option], by[option] = None, f'{cart}.{o["by"]}'
            channels.add(axes[o['by']].ch)
        elif o.get('command') in CHOICE_COMMANDS:
            options[option] = o['command']
            channels.add(CHOICE_COMMANDS[o['command']])
        else:
            raise SurveyError(f'{where}.options.{option}: needs "command" (one of {", ".join(CHOICE_COMMANDS)}) '
                              f'or "by" (an axis of this cart)')
    if len(options) < 2 or len(channels) != 1:
        raise SurveyError(f'{where}: needs at least two options, and commands on one firmware axis')
    if at and (set(at) != set(options) or len({tuple(sorted(p)) for p in at.values()}) != 1):
        raise SurveyError(f'{where}: "at" must give every option the same room axes')
    if turn and set(turn) != set(options):
        raise SurveyError(f'{where}: "turn" must be given for every option')
    home = raw.get('home')
    if home is not None and home not in options:
        raise SurveyError(f'{where}.home: must be one of its options ({", ".join(options)}), got {home!r}')
    return Choice(cart=cart, name=name, label=str(raw.get('label') or name.capitalize()), ch=channels.pop(),
                  options=options, by=by, at=at, turn=turn, home=home)


def _tracked_point(raw, axes, where):
    """tracked_point: {"label", "distance": cm, "above": cm} (each may be {"value", "estimated", "basis"})."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SurveyError(f'{where}: must be an object with "label", "distance" and "above"')
    if not any(a.is_angle for a in axes.values()):
        raise SurveyError(f'{where}: only a cart with a rotation axis has a tracked point')
    parts = {}
    for key in ('distance', 'above'):
        v, est, basis = _maybe_estimated(raw.get(key, 0))
        parts[key] = (_number(v, f'{where}.{key}'), est, basis)
    if parts['distance'][0] < 0:
        raise SurveyError(f'{where}.distance: must be 0 or more')
    return TrackedPoint(label=str(raw.get('label') or 'Tracked point'), **parts)


def _cart(cart_id, raw, room):
    where = f'carts.{cart_id}'
    if not raw.get('device'):
        raise SurveyError(f'{where}: needs the "device" (Device ID) of its Pi')
    rot, rot_est, _ = _maybe_estimated(raw.get('rotation_radius'))
    axes = {name: _axis(cart_id, name, a, room, f'{where}.axes.{name}') for name, a in (raw.get('axes') or {}).items()}
    used = {}
    for name, a in axes.items():
        if a.ch in used:
            raise SurveyError(f'{where}: firmware axis {a.ch} is used by {used[a.ch]} and {name}')
        used[a.ch] = name
    choices = {name: _choice(cart_id, name, c, axes, room, f'{where}.choices.{name}')
               for name, c in (raw.get('choices') or {}).items()}
    if set(axes) & set(choices):
        raise SurveyError(f'{where}: {sorted(set(axes) & set(choices))} is both an axis and a choice')
    offsets, offset_labels, offset_toward = {}, {}, {}
    for name, value in (raw.get('offsets') or {}).items():
        v, est, basis = _maybe_estimated(value)
        offsets[name] = (_number(v, f'{where}.offsets.{name}'), est, basis)
        described = value if isinstance(value, dict) else {}
        if described.get('label'):
            offset_labels[name] = str(described['label'])
        if described.get('toward') is not None:
            if described['toward'] not in WALLS:
                raise SurveyError(f'{where}.offsets.{name}.toward: one of {", ".join(WALLS)}, got {described["toward"]!r}')
            offset_toward[name] = described['toward']
    fixed = {k: _position(raw[k], k, room, f'{where}.{k}') for k in ROOM_AXES if k in raw}
    moving = {a.room_axis for a in axes.values() if a.name != 'top' and a.room_axis}
    placed = {k for c in choices.values() for p in c.at.values() for k in p}
    for what, both in (('both moves and is fixed', moving & set(fixed)), ('is set by a choice and fixed', placed & set(fixed)),
                       ('is set by a choice and by an axis', placed & moving)):
        if both:
            raise SurveyError(f'{where}: {sorted(both)} {what}')
    return Cart(id=cart_id, device=raw['device'], label=raw.get('label', cart_id),
                model=str(raw.get('model') or ''), reference=raw.get('reference', ''),
                rotation_radius=None if rot is None else _number(rot, f'{where}.rotation_radius'),
                rotation_estimated=rot_est, fixed=fixed, axes=axes, choices=choices, offsets=offsets,
                offset_labels=offset_labels, offset_toward=offset_toward,
                tracked_point=_tracked_point(raw.get('tracked_point'), axes, f'{where}.tracked_point'))


def _motion(raw, carts):
    motion = raw.get('motion') or {}
    speed = {}
    for ch, v in (motion.get('speed') or {}).items():
        speed[ch] = _number(v, f'motion.speed.{ch}')
        if speed[ch] <= 0:
            raise SurveyError(f'motion.speed.{ch}: must be above 0')
    used = {a.ch for c in carts.values() for a in c.axes.values()}
    if used - set(speed):
        raise SurveyError(f'motion.speed: needs a speed for {", ".join(sorted(used - set(speed)))}')
    seconds = _number(motion.get('choice_seconds'), 'motion.choice_seconds')
    return speed, seconds


def _rule(rule, carts, where):
    for key in ('id', 'label', 'reason'):
        if not isinstance(rule.get(key), str) or not rule[key]:
            raise SurveyError(f'{where}: needs a "{key}" text')
    where = f'{where} ({rule["id"]})'
    if rule.get('kind') not in RULE_KINDS:
        raise SurveyError(f'{where}: "kind" must be one of {", ".join(RULE_KINDS)}, got {rule.get("kind")!r}')
    for cid in rule_carts(rule):
        if cid not in carts:
            raise SurveyError(f'{where}: no cart {cid!r}')
    if rule['kind'] == 'order':
        if rule.get('axis') not in ROOM_AXES or len(rule.get('carts') or []) < 2:
            raise SurveyError(f'{where}: an order rule needs "axis" (x, y or z) and at least two "carts"')
        for cid in rule['carts']:
            if not any(a.room_axis == rule['axis'] for a in carts[cid].axes.values()):
                raise SurveyError(f'{where}: {cid} has no axis along {rule["axis"]}')
        return
    if rule['kind'] != 'no-rotation':
        return
    if rule.get('from') not in ('walls', *SIDE_WALLS):
        raise SurveyError(f'{where}: "from" must be walls or one of {", ".join(SIDE_WALLS)}, got {rule.get("from")!r}')
    if rule['from'] != 'walls':
        _number(rule.get('cm'), f'{where}.cm')
    for cid in rule_carts(rule):
        cart = carts[cid]
        if cart.rotation_radius is None or not any(a.is_angle for a in cart.axes.values()):
            raise SurveyError(f'{where}: {cid} has no rotation (a rotation axis and a rotation_radius)')


def parse_survey(raw):
    room = {k: _number((raw.get('room') or {}).get(k), f'room.{k}') for k in ROOM_AXES}
    carts = {cid: _cart(cid, c, room) for cid, c in (raw.get('carts') or {}).items()}
    if not carts:
        raise SurveyError('needs at least one cart')
    devices = [c.device for c in carts.values()]
    twice = sorted({d for d in devices if devices.count(d) > 1})
    if twice:
        raise SurveyError(f'every cart needs its own Pi: {", ".join(twice)} is in more than one cart')
    for i, rule in enumerate(raw.get('rules') or []):
        _rule(rule, carts, f'rules[{i}]')
    speed, choice_seconds = _motion(raw, carts)
    return Survey(room=room, carts=carts, rules=tuple(raw.get('rules') or ()), speed=speed,
                  choice_seconds=choice_seconds)


def load_survey(path=SURVEY_FILE):
    with open(path, encoding='utf-8') as f:
        return parse_survey(json.load(f))


def _edit_number(value, name, low, high=EDIT_LIMITS[1], unit=' cm'):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)             or not low <= value <= high:
        raise SurveyError(f'{name} must be a number {low:g} … {high:g}{unit}')
    return int(value) if float(value).is_integer() else float(value)


def _object(value, name, what):
    if not isinstance(value, dict) or not value:
        raise SurveyError(f'{name}: send {what}')
    return value


def _edit_position(value, name, axis):
    """{"cm", "from"}: a position along room axis `axis`, measured from one of its walls -> (cm, wall)."""
    if axis not in ROOM_AXES:
        raise SurveyError(f'{name}: {axis!r} is not a room axis (x, y, z)')
    walls = [w for w, (a, _) in WALLS.items() if a == axis]
    if not isinstance(value, dict) or set(value) != {'cm', 'from'}:
        raise SurveyError(f'{name}: send {{"cm", "from"}} ("from": {" or ".join(walls)})')
    if value['from'] not in walls:
        raise SurveyError(f'{name}.from: along {axis} it is measured from the {" or ".join(walls)} wall')
    return _edit_number(value['cm'], f'{name}.cm', 0, math.inf), value['from']


EDITABLE = ('points', 'fixed', 'places', 'rotation_radius', 'offsets', 'tracked_point')


def cart_edits(changes):
    """
    What the side panel may change on a cart (each part optional):
      points         {axis: [{"fw", "cm", "from"}, ...]}   an axis's measured points, all of them
      fixed          {room axis: {"cm", "from"}}           where it stands along an axis it cannot move
      places         {choice: {option: {room axis: {"cm", "from"}}}}   where a choice's option puts it
      rotation_radius cm
      offsets        {name: cm}                            the other points it measures from
      tracked_point  {"distance", "above"}
    -> (numbers [(keys, value, wall it is measured from or None)], points {axis: [points]}).
    Only the shape and the numbers are checked here; edit_cart() checks them against the cart.
    Raises SurveyError.
    """
    if not isinstance(changes, dict) or not changes:
        raise SurveyError(f'Nothing to change: send any of {", ".join(EDITABLE)}')
    unknown = sorted(set(changes) - set(EDITABLE))
    if unknown:
        raise SurveyError(f'Cannot change {", ".join(unknown)} here (only {", ".join(EDITABLE)})')
    numbers, points = [], {}
    if 'tracked_point' in changes:
        point = _object(changes['tracked_point'], 'tracked_point', '"distance" and / or "above" (cm)')
        if set(point) - {'distance', 'above'}:
            raise SurveyError('tracked_point: send "distance" and / or "above" (cm)')
        low = {'distance': EDIT_LIMITS[0], 'above': -EDIT_LIMITS[1]}
        numbers += [(('tracked_point', k), _edit_number(v, f'tracked_point.{k}', low[k]), None) for k, v in point.items()]
    if 'rotation_radius' in changes:
        numbers.append((('rotation_radius',), _edit_number(changes['rotation_radius'], 'rotation_radius', EDIT_LIMITS[0]), None))
    for k, v in _object(changes['offsets'], 'offsets', '{name: cm} for offsets the cart has').items()             if 'offsets' in changes else ():
        numbers.append((('offsets', str(k)), _edit_number(v, f'offsets.{k}', EDIT_LIMITS[0]), None))
    for k, v in _object(changes['fixed'], 'fixed', '{room axis: {"cm", "from"}}').items() if 'fixed' in changes else ():
        numbers.append(((str(k),), *_edit_position(v, f'fixed.{k}', k)))
    for choice, options in _object(changes['places'], 'places', '{choice: {option: {room axis: {"cm", "from"}}}}').items()             if 'places' in changes else ():
        for option, place in _object(options, f'places.{choice}', '{option: {room axis: {"cm", "from"}}}').items():
            for k, v in _object(place, f'places.{choice}.{option}', '{room axis: {"cm", "from"}}').items():
                numbers.append((('choices', str(choice), 'options', str(option), 'at', str(k)),
                                *_edit_position(v, f'places.{choice}.{option}.{k}', k)))
    for axis, given in _object(changes['points'], 'points', '{axis: [{"fw", "cm", "from"}, ...]}').items()             if 'points' in changes else ():
        if not isinstance(given, list) or not given or not all(isinstance(p, dict) for p in given):
            raise SurveyError(f'points.{axis}: send a list of {{"fw", "cm", "from"}}')
        points[str(axis)] = [{'fw': _edit_number(p.get('fw'), f'points.{axis}[{i}].fw', -math.inf, math.inf, ''),
                              'from': p.get('from'),
                              'cm': _edit_number(p.get('cm'), f'points.{axis}[{i}].cm', 0, math.inf)}
                             for i, p in enumerate(given)]
    return numbers, points


def _measured(value):
    """A number with its flags ({"value", "estimated", "basis"}) or a measured point ({"fw", "cm", "from"})."""
    return isinstance(value, dict) and ('value' in value or 'fw' in value)


# What a measurement says; anything else in it (label, toward) describes it: the bundled file's
MEASUREMENT_KEYS = ('value', 'fw', 'cm', 'from', 'estimated', 'basis')
NUMBER_KEYS = ('value', 'fw', 'cm', 'from')            # what is measured (not how sure, or why)


def _numbers(value):
    """What a measurement measures: a bare number, or its NUMBER_KEYS."""
    return {k: value[k] for k in NUMBER_KEYS if k in value} if isinstance(value, dict) else {'value': value}


def merged(base, over):
    """
    The bundled survey `base` with the measurements of `over` (data/rig_survey.json) on top.
    The bundled file says what there is: an object keeps its keys (a key only `over` has is from
    an older bundled file and is dropped), a list its length (`over` goes item by item, null =
    the bundled item). From `over` only a measurement counts: a number with its flags, or a point,
    that is not estimated replaces the bundled one's measurement (MEASUREMENT_KEYS); what describes
    it (label, toward) stays the bundled file's. An estimate in `over` is an old copy of a bundled
    one, so the bundled one (maybe newer) stays.
    """
    if _measured(over):
        if over.get('estimated'):
            return copy.deepcopy(base)
        described = {k: v for k, v in base.items() if k not in MEASUREMENT_KEYS} if isinstance(base, dict) else {}
        return copy.deepcopy({**described, **{k: v for k, v in over.items() if k in MEASUREMENT_KEYS}})
    if isinstance(base, dict) and isinstance(over, dict):
        return {k: merged(v, over[k]) if k in over else copy.deepcopy(v) for k, v in base.items()}
    if isinstance(base, list) and isinstance(over, list) and len(base) == len(over):
        return [copy.deepcopy(b) if o is None else merged(b, o) for b, o in zip(base, over)]
    return copy.deepcopy(base)


def overlay(base, new):
    """
    What `new` (the survey changed in the 3D room) changes on `base` (the bundled one): the
    measurements that differ, for data/rig_survey.json, so merged(base, overlay(base, new)) == new.
    None: nothing.
    """
    if _measured(base) or _measured(new):
        return None if new == base else new
    if isinstance(base, dict) and isinstance(new, dict):
        out = {k: d for k, v in new.items() if k in base for d in (overlay(base[k], v),) if d is not None}
        return out or None
    if isinstance(base, list) and isinstance(new, list) and len(base) == len(new):
        items = [overlay(b, n) for b, n in zip(base, new)]
        return None if all(i is None for i in items) else items
    return None if new == base else new


def remember_replaced(over, base, previous):
    """`over` (data/rig_survey.json) with each measurement noting the bundled one it replaces
    ("replaced"), kept from `previous` (the file before this edit) while that measurement is the same."""
    if _measured(over):
        keep = _measured(previous) and 'replaced' in previous and _numbers(previous) == _numbers(over)
        return {**over, 'replaced': previous['replaced'] if keep else _numbers(base)}
    sub = lambda layer, key: layer[key] if isinstance(layer, dict) and key in layer else None       # noqa: E731
    item = lambda layer, i: layer[i] if isinstance(layer, list) and i < len(layer) else None        # noqa: E731
    if isinstance(over, dict):
        return {k: remember_replaced(v, sub(base, k), sub(previous, k)) for k, v in over.items()}
    if isinstance(over, list):
        return [None if o is None else remember_replaced(o, item(base, i), item(previous, i)) for i, o in enumerate(over)]
    return over


def overrides(base, over, path=()):
    """
    Each number data/rig_survey.json sets over the bundled survey: [{"path", "value", "basis",
    "bundled", "stale"}]. stale: the bundled file changed that number since it was set here (it no
    longer is the one noted as replaced) and this machine still has another one, which wins.
    """
    if _measured(over):
        if over.get('estimated'):
            return []
        now, was = _numbers(base), over.get('replaced')
        return [{'path': '.'.join(map(str, path)), 'value': _numbers(over), 'basis': over.get('basis', ''),
                 'bundled': now, 'stale': was is not None and was != now and _numbers(over) != now}]
    if isinstance(base, dict) and isinstance(over, dict):
        return [o for k, v in over.items() if k in base for o in overrides(base[k], v, path + (k,))]
    if isinstance(base, list) and isinstance(over, list) and len(base) == len(over):
        return [o for i, (b, v) in enumerate(zip(base, over)) if v is not None for o in overrides(b, v, path + (i,))]
    return []


# ── the file's layout ─────────────────────────────
LINE = 110          # what fits in this many characters stays on one line


def _inline(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, dict):
        return '{ ' + ', '.join(f'{json.dumps(k, ensure_ascii=False)}: {_inline(v)}' for k, v in value.items()) + ' }' if value else '{}'
    if isinstance(value, list):
        return '[' + ', '.join(_inline(v) for v in value) + ']'
    return json.dumps(value, ensure_ascii=False)


def _laid_out(value, indent, column, spaced=False):
    one = _inline(value)
    if column + len(one) <= LINE or not isinstance(value, (dict, list)) or not value:
        return one
    pad, end = ' ' * (indent + 2), '\n' + ' ' * indent
    joint = ',\n\n' if spaced else ',\n'
    if isinstance(value, dict):
        items = []
        for k, v in value.items():
            key = f'{pad}{json.dumps(k, ensure_ascii=False)}: '
            items.append(key + _laid_out(v, indent + 2, len(key), spaced=(k == 'carts')))
        return '{\n' + joint.join(items) + end + '}'
    return '[\n' + joint.join(pad + _laid_out(v, indent + 2, len(pad)) for v in value) + end + ']'


def format_survey(raw):
    """The survey as text, laid out as mcc/rig_survey.json is: what fits on a line stays on one,
    the top-level parts and the carts a blank line apart."""
    return _laid_out(raw, 0, 0, spaced=True) + '\n'


def _position_name(keys):
    """("y",) -> fixed.y; ("choices", c, "options", o, "at", "x") -> places.c.o.x"""
    return f'fixed.{keys[0]}' if len(keys) == 1 else f'places.{keys[1]}.{keys[3]}.{keys[5]}'


def _check_edit_target(cart_id, cart, keys):
    """A number edit must change something the cart has (an offset, a fixed position, a place)."""
    kind = keys[0]
    if kind == 'offsets' and keys[1] not in (cart.get('offsets') or {}):
        raise SurveyError(f'{cart_id} has no offset {keys[1]}')
    if kind in ROOM_AXES and kind not in cart:
        raise SurveyError(f'{cart_id} is not fixed along {kind}: it moves there, or a choice puts it there')
    if kind == 'choices':
        _, choice, _, option, _, axis = keys
        at = ((((cart.get('choices') or {}).get(choice) or {}).get('options') or {}).get(option) or {}).get('at') or {}
        if axis not in at:
            raise SurveyError(f'{cart_id}: {choice} {option} has no place along {axis}')


class RoomConfig:
    """
    The survey and the axis table built from it, reloaded when one of its files changes. The last
    path is the base (the bundled mcc/rig_survey.json); each existing path before it brings its
    measurements on top (merged: data/rig_survey.json, where the 3D room's edits are written, and
    only they: overlay). So what the bundled file adds or re-estimates shows up even when a data
    copy exists, what it drops goes, and a measured number stays. A broken edit keeps the last
    good survey and reports the error instead of taking the room down.
    """

    def __init__(self, paths):
        self._paths = list(paths)
        self._lock = threading.Lock()
        self._survey = None
        self._axes = []
        self._error = None
        self._signature = None
        self._path = None
        self._raw = None
        self._base = None       # the survey under the first path (None: only that path exists)
        self._over = None       # the first path's own file (data/rig_survey.json), when there is a base

    def _reload(self):
        found = [p for p in self._paths if os.path.isfile(p)]
        if not found:
            self._error, self._signature = f'No rig survey at {" or ".join(self._paths)}', None
            return
        try:
            signature = tuple((p, os.path.getmtime(p)) for p in found)
        except OSError:
            return
        if signature == self._signature:
            return
        self._signature, self._path = signature, found[0]
        where = found[0]
        try:
            raw = base = over = None
            for where in reversed(found):
                with open(where, encoding='utf-8') as f:
                    layer = json.load(f)
                raw = layer if raw is None else merged(raw, layer)
                if where != self._paths[0]:
                    base = raw
                elif base is not None:
                    over = layer
            survey = parse_survey(raw)
            self._survey, self._axes, self._raw, self._base, self._over, self._error = \
                survey, survey.axes(), raw, base, over, None
        except (OSError, ValueError) as e:
            self._error = f'{where}: {e}'
            log.error('Rig survey not loaded (%s); keeping the previous one', self._error)

    def axes(self):
        with self._lock:
            self._reload()
            return list(self._axes)

    def survey(self):
        """The survey (None when no good one was ever read)."""
        with self._lock:
            self._reload()
            return self._survey

    def info(self):
        with self._lock:
            self._reload()
            return {'path': self._path, 'error': self._error}

    def overrides(self):
        """The numbers this machine's file sets over the bundled one (see overrides())."""
        with self._lock:
            self._reload()
            return overrides(self._base, self._over) if self._base is not None and self._over else []

    def export(self):
        """The survey as this machine uses it (bundled + its own numbers), as file text; None before a
        good one was read."""
        with self._lock:
            self._reload()
            return None if self._raw is None else format_survey(self._raw)

    def edit_cart(self, cart_id, changes):
        """
        Change a cart's numbers from the 3D room (cart_edits: measured points, fixed position,
        choice places, rotation radius, offsets, tracked point), e.g.
        {"points": {"x": [{"fw": 0, "cm": 32, "from": "left"}, {"fw": 2746, "cm": 36, "from": "right"}]},
         "rotation_radius": 30, "offsets": {"speaker_height": 13}}.
        A number typed in is a measurement: it loses its "estimated" flag and its basis says where
        it was set (a value, or a point, that does not change keeps both). After the changed survey
        is checked, the measurements that differ from the bundled file are written to the first
        path (data/rig_survey.json, overlay). Returns the survey. Raises SurveyError (nothing written).
        """
        numbers, points = cart_edits(changes)
        with self._lock:
            self._reload()
            if self._raw is None:
                raise SurveyError(self._error or 'No rig survey to change')
            cart = (self._raw.get('carts') or {}).get(cart_id)
            if not isinstance(cart, dict):
                raise SurveyError(f'No cart {cart_id!r} in the rig survey')
            changed = copy.deepcopy(self._raw)
            room = changed.get('room') or {}
            host_cart = changed['carts'][cart_id]
            basis = f'set in the 3D room on {date.today().isoformat()}'
            for keys, value, wall in numbers:
                _check_edit_target(cart_id, cart, keys)
                host = host_cart
                for key in keys[:-1]:
                    host = host.setdefault(key, {})
                prev = host.get(keys[-1])
                if wall is None:
                    same, number = _maybe_estimated(prev)[0] == value, {'value': value}
                else:                           # a position: cm from a wall of its axis
                    axis, name = keys[-1], _position_name(keys)
                    if value > room.get(axis, 0):
                        raise SurveyError(f'{name}: {value:g} cm from the {wall} wall is outside the room (0 … {room.get(axis, 0):g} cm)')
                    old = _position(prev, axis, room, name)
                    same, number = (old.cm, old.wall) == (value, wall), {'value': value, 'from': wall}
                if not same:      # a measurement now: keeps its label, loses "estimated" and the old basis
                    keep = {k: v for k, v in prev.items() if k not in ('value', 'from', 'estimated', 'basis')} \
                        if isinstance(prev, dict) else {}
                    host[keys[-1]] = {**keep, **number, 'basis': basis}
            for name, new in points.items():
                axis = (host_cart.get('axes') or {}).get(name)
                if not isinstance(axis, dict) or not axis.get('points'):
                    raise SurveyError(f'{cart_id} has no measured axis {name!r}')
                if len(new) != len(axis['points']):
                    raise SurveyError(f'points.{name}: send all {len(axis["points"])} of its points')
                limits = CHANNELS[axis['ch']].limits if axis.get('ch') in CHANNELS else None
                for i, p in enumerate(new):
                    if p['from'] in WALLS and p['cm'] > room.get(WALLS[p['from']][0], 0):
                        raise SurveyError(f'points.{name}[{i}]: {p["cm"]:g} cm from the {p["from"]} wall is outside the room')
                    if limits and not limits[0] <= p['fw'] <= limits[1]:
                        raise SurveyError(f'points.{name}[{i}].fw: {CHANNELS[axis["ch"]].move} takes {limits[0]} … {limits[1]}')
                axis['points'] = [old if (old.get('fw'), old.get('cm'), old.get('from')) == (p['fw'], p['cm'], p['from'])
                                  else {**p, 'basis': basis} for old, p in zip(axis['points'], new)]
            try:
                survey = parse_survey(changed)
            except (SurveyError, ValueError, TypeError) as e:
                raise SurveyError(f'Not saved: {e}') from e
            beyond = survey.carts[cart_id].offsets_beyond_walls(survey.room)
            if beyond:
                raise SurveyError('Not saved: ' + '; '.join(beyond))
            if self._base is None:
                write_json_atomic(self._paths[0], changed)
            else:
                write_json_atomic(self._paths[0], remember_replaced(overlay(self._base, changed) or {}, self._base, self._over))
            self._signature = None
            self._reload()
            return survey
