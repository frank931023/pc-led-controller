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
.edit_cart() changes those numbers (and the rotation radius) from the side panel: it writes the
first path of the config (data/rig_survey.json), so the bundled file is never changed.

Nothing here moves anything.
"""

import copy
import json
import logging
import math
import os
import threading
from dataclasses import dataclass, field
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
EDIT_LIMITS = (0, 500)      # cm: what the side panel may set a tracked point or rotation radius to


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
    at: dict = field(default_factory=dict)      # option -> {room axis: (cm, estimated, basis)}: where it puts the cart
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
                'at': {o: {k: {'at': v, 'estimated': est, 'basis': basis} for k, (v, est, basis) in place.items()}
                       for o, place in self.at.items()}}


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
    fixed: dict             # room axis -> (cm, estimated) for the axes the cart cannot move along
    axes: dict = field(default_factory=dict)        # name -> SurveyAxis
    choices: dict = field(default_factory=dict)     # name -> Choice
    offsets: dict = field(default_factory=dict)     # name -> (cm, estimated, basis)
    tracked_point: TrackedPoint | None = None

    def view(self):
        return {
            'id': self.id, 'device': self.device, 'label': self.label, 'model': self.model,
            'reference': self.reference,
            'tracked_point': self.tracked_point.view() if self.tracked_point else None,
            'rotation_radius': self.rotation_radius, 'rotation_estimated': self.rotation_estimated,
            'fixed': {k: {'at': v, 'estimated': est} for k, (v, est) in self.fixed.items()},
            'axes': {name: a.view() for name, a in self.axes.items()},
            'choices': {name: c.view() for name, c in self.choices.items()},
            'offsets': {k: {'value': v, 'estimated': est, 'basis': basis} for k, (v, est, basis) in self.offsets.items()},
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


def _place(raw, where):
    """An option's `at`: {room axis: cm or {"value": cm, "estimated": true, "basis": ...}}."""
    out = {}
    for k, value in (raw or {}).items():
        if k not in ROOM_AXES:
            raise SurveyError(f'{where}: {k!r} is not a room axis (x, y, z)')
        v, est, basis = _maybe_estimated(value)
        out[k] = (_number(v, f'{where}.{k}'), est, basis)
    return out


def _choice(cart, name, raw, axes, where):
    options, by, channels, at, turn = {}, {}, set(), {}, {}
    for option, o in (raw.get('options') or {}).items():
        o = o if isinstance(o, dict) else {}
        if o.get('at'):
            at[option] = _place(o['at'], f'{where}.options.{option}.at')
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
    choices = {name: _choice(cart_id, name, c, axes, f'{where}.choices.{name}')
               for name, c in (raw.get('choices') or {}).items()}
    if set(axes) & set(choices):
        raise SurveyError(f'{where}: {sorted(set(axes) & set(choices))} is both an axis and a choice')
    offsets = {}
    for name, value in (raw.get('offsets') or {}).items():
        v, est, basis = _maybe_estimated(value)
        offsets[name] = (_number(v, f'{where}.offsets.{name}'), est, basis)
    fixed = {}
    for k in ROOM_AXES:
        if k not in raw:
            continue
        value, est, _ = _maybe_estimated(raw[k])
        fixed[k] = (room[k] / 2 if value == 'centre' else _number(value, f'{where}.{k}'), est)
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


def _edit_number(value, name, low):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not low <= value <= EDIT_LIMITS[1]:
        raise SurveyError(f'{name} must be a number {low:g} … {EDIT_LIMITS[1]:g} cm')
    return int(value) if float(value).is_integer() else float(value)


def cart_edits(changes):
    """What the side panel may change on a cart -> [(keys, cm)]. Raises SurveyError."""
    if not isinstance(changes, dict) or not changes:
        raise SurveyError('Nothing to change: send "tracked_point" ({"distance", "above"}) and / or "rotation_radius"')
    unknown = sorted(set(changes) - {'tracked_point', 'rotation_radius'})
    if unknown:
        raise SurveyError(f'Cannot change {", ".join(unknown)} here (only tracked_point and rotation_radius)')
    out = []
    point = changes.get('tracked_point')
    if point is not None:
        if not isinstance(point, dict) or not point or set(point) - {'distance', 'above'}:
            raise SurveyError('tracked_point: send "distance" and / or "above" (cm)')
        low = {'distance': EDIT_LIMITS[0], 'above': -EDIT_LIMITS[1]}
        out += [(('tracked_point', k), _edit_number(v, f'tracked_point.{k}', low[k])) for k, v in point.items()]
    if 'rotation_radius' in changes:
        out.append((('rotation_radius',), _edit_number(changes['rotation_radius'], 'rotation_radius', EDIT_LIMITS[0])))
    return out


class RoomConfig:
    """
    The survey and the axis table built from it, reloaded when its file changes. The first
    existing path wins (data/rig_survey.json overrides the bundled mcc/rig_survey.json). A broken
    edit keeps the last good survey and reports the error instead of taking the room down.
    """

    def __init__(self, paths):
        self._paths = list(paths)
        self._lock = threading.Lock()
        self._survey = None
        self._axes = []
        self._error = None
        self._signature = None
        self._path = None

    def _reload(self):
        path = next((p for p in self._paths if os.path.isfile(p)), None)
        if path is None:
            self._error, self._signature = f'No rig survey at {" or ".join(self._paths)}', None
            return
        try:
            signature = (path, os.path.getmtime(path))
        except OSError:
            return
        if signature == self._signature:
            return
        self._signature, self._path = signature, path
        try:
            survey = load_survey(path)
            self._survey, self._axes, self._error = survey, survey.axes(), None
        except (OSError, ValueError) as e:
            self._error = f'{path}: {e}'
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

    def edit_cart(self, cart_id, changes):
        """
        Change a cart's tracked point (distance / above) and rotation radius, e.g.
        {"tracked_point": {"distance": 15}, "rotation_radius": 30}. A number typed in is a
        measurement: it loses its "estimated" flag and its basis says where it was set (a value
        that does not change keeps both). Written to the first path (data/rig_survey.json, a copy of
        the file in use the first time) after the changed survey is checked. Returns the survey.
        Raises SurveyError (nothing written).
        """
        edits = cart_edits(changes)
        with self._lock:
            self._reload()
            if self._path is None:
                raise SurveyError(self._error or 'No rig survey to change')
            with open(self._path, encoding='utf-8') as f:
                raw = json.load(f)
            cart = (raw.get('carts') or {}).get(cart_id)
            if not isinstance(cart, dict):
                raise SurveyError(f'No cart {cart_id!r} in {self._path}')
            changed = copy.deepcopy(raw)
            basis = f'set in the 3D room on {date.today().isoformat()}'
            for keys, value in edits:
                host = changed['carts'][cart_id]
                for key in keys[:-1]:
                    host = host.setdefault(key, {})
                if _maybe_estimated(host.get(keys[-1]))[0] != value:
                    host[keys[-1]] = {'value': value, 'basis': basis}
            try:
                survey = parse_survey(changed)
            except (SurveyError, ValueError, TypeError) as e:
                raise SurveyError(f'Not saved: {e}') from e
            write_json_atomic(self._paths[0], changed)
            self._signature = None
            self._reload()
            return survey
