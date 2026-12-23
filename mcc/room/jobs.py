"""
Setup jobs: check a setup completely, then move the room there one axis at a time.

A job's mode is fixed when it is submitted:
  rig     real hardware (RigRunner)
  auto    simulation that plays out by itself (SimulatedRunner)
  manual  simulation that waits for someone to mark it done / failed on the web page

Two kinds of job: a setup (move axes to targets: submit) and Home of one cart (its device's Home
sequence: home). Simulation follows the same rules as the rig: nothing moves before it is homed.
"""

import json
import logging
import math
import os
import threading
import time
import uuid
from collections import OrderedDict

from .. import pi_client, services
from .axes import CHANNELS, CHOICE_COMMANDS, command_name, firmware_failure, parse_command
from .survey import HEADINGS, WALLS, facing, order_gap, rule_carts
from .runners import RigRunner, SimulatedRunner, StepFailed
from .state import Simulation, SimulationError

log = logging.getLogger('mcc.room')

ACTIVE = ('queued', 'running', 'aborting')      # queued: waiting for someone to press Run (ask=True)
MOVING = ('running', 'aborting')
APPROVAL_SECONDS = 300  # a queued job nobody answers is cancelled after this
KEEP_JOBS = 20          # finished jobs kept for polling (memory only)
# The command catalogs of the carts (a copy of the Pi project's commands.py, by cart type): what
# Home sends while simulating. On the rig the Pi's own catalog is asked.
CATALOGS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             'static', 'catalogs.json')


class RoomError(Exception):
    """A request was refused before anything moved. problems lists every reason."""

    def __init__(self, message, http_status, problems=()):
        super().__init__(message)
        self.http_status = http_status
        self.problems = list(problems)


# ════════════════════════════════════════════════════════════════════════════
#  Checks done before a job is accepted (each raises RoomError)
# ════════════════════════════════════════════════════════════════════════════

def check_targets(by_id, targets):
    """
    {axis id: float, or a choice's option} from a setup's targets, or RoomError 400 listing every
    problem. A choice set to an option done by another axis (a table "open") needs that axis's
    target; set to its own command (a table "folded"), that other axis is left out: folded, the
    table has no height to go to.
    """
    if not isinstance(targets, dict) or not targets:
        raise RoomError('No axes to move: send {"axes": {"<axis id>": <target>, ...}}', 400)
    problems, wanted = [], {}
    for aid, raw in targets.items():
        problem = _target_problem(aid, by_id.get(aid), raw)
        if problem:
            problems.append(problem)
        else:
            wanted[aid] = raw if by_id[aid].is_choice else float(raw)
    for aid, option in list(wanted.items()):
        ax = by_id[aid]
        if not ax.is_choice:
            continue
        if option in ax.by and ax.by[option] not in wanted:
            problems.append(f'{aid} ({ax.label}) {option}: needs a target for {ax.by[option]} as well')
        elif ax.options[option]:
            for other in ax.by.values():
                wanted.pop(other, None)
    if problems:
        raise RoomError('The setup has invalid axes', 400, problems)
    return wanted


def _target_problem(aid, ax, raw):
    """Why `raw` is not a target axis `ax` can go to; None when it is."""
    if ax is None:
        return f'Unknown axis "{aid}"'
    if ax.is_choice:
        if raw in ax.options:
            return None
        return f'{aid} ({ax.label}): must be one of {", ".join(ax.options)}, got {raw!r}'
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return f'{aid}: target must be a number, got {raw!r}'
    if not ax.min <= raw <= ax.max:
        return f'{aid} ({ax.label}): {raw:g} is outside {ax.min:g} … {ax.max:g} {ax.unit}'
    firmware = ax.firmware_limits_problem(ax.to_device(raw))
    return f'{aid} ({ax.label}): {raw:g} {ax.unit} — {firmware}' if firmware else None


def check_ready_for_rig(by_id, wanted):
    """An axis with a number that is only estimated never moves for real (503)."""
    unverified = [aid for aid in wanted if not by_id[aid].verified]
    if unverified:
        raise RoomError('Some axes are not measured on the real rig yet', 503,
                        ['Estimated in rig_survey.json, measure them first: ' + ', '.join(unverified)])


def check_homed(by_id, wanted, homed):
    """
    Nothing is homed automatically, on the rig or in simulation: an axis with a home switch moves
    only after someone homed it since its Arduino last restarted (Home this cart in the 3D room,
    Home on the Devices page, Home & park). Before that its zero is wherever it
    stood at power-on, so an absolute move could end up anywhere. 409: home them, then send the
    setup again. homed(axis) -> bool.
    """
    missing = [f'{aid} ({by_id[aid].device} {by_id[aid].home_command})' for aid in wanted
               if by_id[aid].needs_home and not homed(by_id[aid])]
    if missing:
        raise RoomError('Some axes are not homed since their Arduino last restarted: home them first '
                        '(Home this cart in the 3D room, or Home on the Devices page), then try again', 409,
                        ['Not homed: ' + ', '.join(missing)])


def check_all_known(by_id, wanted, positions):
    """
    Nothing moves until the control center knows where every axis of every cart is, not only the
    ones the setup moves: whether carts collide depends on all of them, and a cart can be pushed by
    hand while it is off. Two kinds need no position now: an axis this job sets (it is known once
    it got there, and the only way to learn where the camera elevator or the Dixie camera is when
    Check all positions cannot tell), and an axis a choice leaves out (a folded table has no
    height). Axes in an order or facing rule are checked again there (check_order, job_moves).
    positions: axis id -> position (a choice's option), None = not known. 409: Check all positions
    (it asks each axis, nothing moves), or home the carts it cannot tell.
    """
    state = {aid: wanted.get(aid, positions.get(aid)) for aid in by_id}
    left_out = {other for ax in by_id.values() if ax.is_choice and ax.options.get(state[ax.id])
                for other in ax.by.values()}
    unknown = {}
    for aid, ax in by_id.items():
        if positions.get(aid) is None and aid not in wanted and aid not in left_out:
            unknown.setdefault(ax.label.split(' — ')[0], []).append(ax.short or ax.label)
    if unknown:
        raise RoomError('Where every cart is must be known before anything moves: Check all positions '
                        '(nothing moves), or home the carts it cannot tell', 409,
                        [f'{cart}: {", ".join(axes)} not known' for cart, axes in unknown.items()])


def check_order(survey, by_id, wanted, now):
    """
    Order rules (rig_survey.json, kind "order"): along an axis the carts stay in order, each at least
    the rule's gap (cm, 0 when not given) further than the next (Front ceiling Y >= Rear ceiling Y + 35).
    A job moves one axis at a time in axis-table order, so the order is checked after every step, not
    only at the end.
    now: axis id -> room value, None = not known. A cart of the rule whose place is not known
    cannot be checked: 409, home it first. Breaking the order: 400.
    """
    broken, unknown = [], []
    for rule in survey.rules:
        if rule['kind'] != 'order':
            continue
        chain, gap = survey.order_axes(rule), order_gap(rule)
        if not any(aid in wanted for aid in chain):
            continue
        at = {aid: now.get(aid) for aid in chain}
        missing = [aid for aid in chain if at[aid] is None and aid not in wanted]
        if missing:
            unknown.append(f'{rule["label"]}: where {", ".join(by_id[a].label for a in missing)} is, is not known')
            continue
        final = {**at, **{aid: wanted[aid] for aid in chain if aid in wanted}}
        for ax in by_id.values():                       # the order the job moves them in
            if ax.id not in chain or ax.id not in wanted:
                continue
            at[ax.id] = wanted[ax.id]
            bad = _out_of_order(chain, at, gap)
            if bad:
                a, b = bad
                way = '' if _out_of_order(chain, final, gap) else ' on the way (the axes move one at a time, in axis-table order)'
                broken.append(f'{rule["label"]}: moving {ax.label} to {wanted[ax.id]:g} cm leaves {by_id[a].label} '
                              f'at {at[a]:g} cm, {_behind(gap)} {by_id[b].label} at {at[b]:g} cm{way}')
                break
    if broken:
        raise RoomError('The setup breaks the order of the carts', 400, broken)
    if unknown:
        raise RoomError('The order of the carts cannot be checked: home the carts whose place is not known first', 409,
                        unknown)


def job_moves(survey, by_id, wanted, now):
    """
    What a job moves, in order: [(axis id, target, why)], why '' for the setup's own moves. Axis-table
    order, one axis at a time, plus the turns the facing rules need (rig_survey.json, kind "facing"):
    before the cart that turns and a cart it faces get closer along the rule's axis (either one
    moving) with its back to that cart, it turns to face it, to the setup's own angle when that faces
    it (at most 90° from it), else straight at it (the HAT: 0° to the Front table, ±180° to the Rear
    table). Its own turn is then left out when done, or made at the end. A turn where the cart must
    not turn (a no-rotation rule), or a step that needs it to face two carts: 400. now: axis id -> room
    value, None = not known: 409, home it first.
    """
    rules = _facing_rules(survey, by_id, wanted, now)
    state, moves, broken, turned = dict(now), [], [], set()

    def backs_into(axis, cart, mover, rot, others, aid, target):
        """The carts this move brings closer to `cart` with its back to them."""
        after = {**state, aid: target}
        return [o for o in others if abs(after[o] - after[mover]) < abs(state[o] - state[mover]) - 1e-9
                and _side(state, mover, o) * facing(cart.heading(state[rot]), axis) < -1e-9]

    for ax in by_id.values():                       # axis-table order
        if ax.id not in wanted:
            continue
        target = wanted[ax.id]
        if ax.id in turned and abs(state[ax.id] - target) < 1e-9:
            continue                                # turned there already, to face a cart
        for rule, cart, mover, rot, others in rules:
            behind = backs_into(rule['axis'], cart, mover, rot, others, ax.id, target) if ax.id in (mover, *others) else []
            if not behind:
                continue
            angle = _angle_facing(cart, rule['axis'], _side(state, mover, behind[0]), wanted.get(rot), state[rot])
            stops = survey.rotation_stops(cart.id, {a.room_axis: state[a.id] for a in cart.axes.values() if a.room_axis})
            if stops:
                broken.append(f'{rule["label"]}: before moving {ax.label} to {target:g} cm, {cart.label} has to turn '
                              f'to {angle:g}° to face {others[behind[0]]}, but it must not turn where it is '
                              f'({stops[0]["label"]}): move it away from there first')
                continue
            moves.append((rot, angle, f'turns to face {others[behind[0]]} first ({rule["label"]})'))
            state[rot] = angle
            turned.add(rot)
            if backs_into(rule['axis'], cart, mover, rot, others, ax.id, target):
                broken.append(f'{rule["label"]}: moving {ax.label} to {target:g} cm brings {cart.label} closer to '
                              f'two carts on opposite sides: it cannot face both')
        moves.append((ax.id, target, ''))
        if not ax.is_choice:
            state[ax.id] = target
    for rot in (aid for aid in by_id if aid in turned and aid in wanted):     # axis-table order
        if abs(state[rot] - wanted[rot]) > 1e-9:
            moves.append((rot, wanted[rot], "turns to the setup's angle at the end"))
            state[rot] = wanted[rot]
    if broken:
        raise RoomError('The setup cannot keep a cart facing the carts it gets closer to', 400, broken)
    return moves


def _facing_rules(survey, by_id, wanted, now):
    """The facing rules this setup touches: [(rule, cart, mover, rot, others)], mover / rot: the
    turning cart's axis along the rule's axis and its rotation axis, others: {axis id: cart label} of
    the carts it faces. Every place they need must be known, else RoomError 409."""
    rules, unknown = [], []
    for rule in survey.rules:
        if rule['kind'] != 'facing':
            continue
        cart = survey.carts[rule['cart']]
        mover, rot = cart.axis_along(rule['axis']).id, cart.rotation.id
        others = {survey.carts[cid].axis_along(rule['axis']).id: survey.carts[cid].label for cid in rule['toward']}
        if not any(aid in wanted for aid in (mover, *others)):
            continue
        place = [a.id for a in cart.axes.values() if a.room_axis]          # where it turns: all of it
        missing = [aid for aid in dict.fromkeys((mover, rot, *others, *place)) if now.get(aid) is None]
        if missing:
            unknown.append(f'{rule["label"]}: where {", ".join(by_id[a].label for a in missing)} is, is not known')
        else:
            rules.append((rule, cart, mover, rot, others))
    if unknown:
        raise RoomError('Which way the carts face cannot be checked: home the carts whose place is not known first',
                        409, unknown)
    return rules


def _side(at, mover, other):
    """+1 when `other` is further along the axis than `mover`, else -1."""
    return 1 if at[other] > at[mover] else -1


def _angle_facing(cart, axis, side, wanted, now):
    """The angle `cart` turns to to face along `axis` toward `side` (+1: the far wall): the setup's
    own (`wanted`) when that faces it, else straight at it, the nearer way round at ±180°."""
    if wanted is not None and side * facing(cart.heading(wanted), axis) >= -1e-9:
        return wanted
    wall = next(w for w, (a, far) in WALLS.items() if a == axis and far == (side > 0))
    angle = (cart.heading(0) - HEADINGS[wall]) * -cart.rotation.sense
    angle = (angle + 180) % 360 - 180               # -180 … 180
    return 180.0 if angle == -180 and now >= 0 else float(angle)


def ends_out_of_order(survey, by_id, wanted):
    """
    The order rules a setup breaks where it ends, between carts it sets itself: refused by
    check_order wherever the carts start. (A cart the setup leaves where it is, and the order on the
    way, depend on where the carts are when it is applied: check_order sees those then.)
    """
    broken = []
    for rule in survey.rules:
        if rule['kind'] != 'order':
            continue
        chain, gap = survey.order_axes(rule), order_gap(rule)
        bad = _out_of_order(chain, {aid: wanted.get(aid) for aid in chain}, gap)
        if bad:
            a, b = bad
            broken.append(f'{rule["label"]}: {by_id[a].label} at {wanted[a]:g} cm ends {_behind(gap)} '
                          f'{by_id[b].label} at {wanted[b]:g} cm')
    return broken


def _out_of_order(chain, at, gap=0.0):
    """The first pair (a, b) of the chain, a before b, with a less than gap cm ahead of b; None when in order."""
    return next(((a, b) for i, a in enumerate(chain) for b in chain[i + 1:]
                 if at[a] is not None and at[b] is not None and at[a] < at[b] + gap - 1e-9), None)


def _behind(gap):
    return f'less than {gap:g} cm ahead of' if gap else 'behind'


def home_plan(sequence, rules, cart_id):
    """A device's Home sequence with the cart's before-home rules applied: a command that needs
    another first (a table's SYH needs TF) gets it right before, unless it is already earlier."""
    plan = list(sequence)
    for rule in rules:
        if rule['kind'] != 'before-home' or cart_id not in rule_carts(rule) or rule['command'] not in plan:
            continue
        at = plan.index(rule['command'])
        if rule['needs'] not in plan[:at]:
            plan.insert(at, rule['needs'])
    return plan


def device_catalog(device_id, simulated):
    """The command catalog Home is planned from: the Pi's own (as Home on the Devices page uses);
    while simulating, the copy for its cart type (static/catalogs.json). Raises RoomError."""
    device = services.store.get(device_id)
    if device is None:
        raise RoomError(f'{device_id} is not in inventory.yml', 503)
    if not simulated:
        try:
            return pi_client.commands(device)
        except pi_client.PiError as e:
            raise RoomError(f'{device_id}: could not read its command list: {e}', 503) from e
    try:
        with open(CATALOGS_FILE, encoding='utf-8') as f:
            catalogs = json.load(f)
    except (OSError, ValueError) as e:
        raise RoomError(f'static/catalogs.json: {e}', 500) from e
    if device.get('cart') not in catalogs:
        raise RoomError(f'{device_id}: no command list for its cart type {device.get("cart")!r} (inventory.yml)', 503)
    return catalogs[device['cart']]


def command_timeout(catalog, command):
    """A command's timeout from the catalog, as the Devices page takes it."""
    actions = [a for g in catalog.get('groups') or [] for a in g.get('actions') or []]
    return next((a.get('timeout') for a in actions if a.get('cmd') == command), None) or catalog.get('default_timeout')


def check_devices(devices):
    """Busy (worth retrying later) is 409; offline / missing / no Arduino is 503."""
    busy, down = [], []
    for device_id in devices:
        if services.store.get(device_id) is None:
            down.append(f'{device_id} is not in inventory.yml')
        elif services.monitor.running(device_id):
            busy.append(f'{device_id} is running {services.monitor.running(device_id)}')
        elif services.store.get(device_id).get('host') == '':
            down.append(f'{device_id} has no IP address yet (not deployed)')
        elif services.monitor.status(device_id) != pi_client.ONLINE:
            down.append(f'{device_id} is {services.monitor.status(device_id)}')
    if busy or down:
        raise RoomError('Some devices cannot move right now', 409 if busy else 503, busy + down)


# ════════════════════════════════════════════════════════════════════════════
#  The room
# ════════════════════════════════════════════════════════════════════════════

class Room:
    def __init__(self, config, state, simulation=None, sleep=time.sleep):
        self.config = config
        self.state = state
        self.sim = simulation or Simulation(None)
        self._lock = threading.RLock()
        self._jobs = OrderedDict()          # id -> job (newest last)
        self._current = None                # id of the newest job
        self._runners = {'rig': RigRunner(self), 'auto': SimulatedRunner(self, sleep)}
        self.on_finish = None               # called with the job's view once it ends (in its own thread)
        self.approval_seconds = APPROVAL_SECONDS

    # ----- axes and positions -----

    def axes(self):
        return self.config.axes()

    def _axis_table(self):
        by_id = {a.id: a for a in self.config.axes()}
        if not by_id:
            raise RoomError(f'The axis table is not usable: {self.config.info()["error"]}', 503)
        return by_id

    def sync_sessions(self, device_ids):
        for device_id in device_ids:
            self.state.note_session(device_id, services.monitor.info(device_id).get('arduino_session'))

    def position(self, ax, simulated=False):
        """Where the axis is in firmware units (a choice: its option), or None when that is not known."""
        if simulated:
            value = self.sim.position(ax.id)
            return None if value is None else value if ax.is_choice else ax.to_device(value)
        if ax.needs_home and not self.state.homed(ax.device, ax.ch):
            return None
        if ax.is_choice:
            return ax.option_after(self.state.last_command(ax.device, ax.ch))
        return self.state.position(ax.device, ax.ch)

    def room_value(self, ax, pos):
        """A position from position() in room units (a choice's option as it is)."""
        return pos if ax.is_choice or pos is None else ax.to_room(pos)

    def homed(self, ax, simulated=False):
        """May move: needs no homing, or homed since its Arduino last restarted (in simulation:
        homed by a simulated Home)."""
        if not ax.needs_home:
            return True
        return self.sim.homed(ax.device, ax.ch) if simulated else self.state.homed(ax.device, ax.ch)

    def room_values(self, by_id, simulated):
        """axis id -> room value (None = not known), for every axis that is not a choice."""
        return {aid: self.room_value(ax, self.position(ax, simulated)) for aid, ax in by_id.items() if not ax.is_choice}

    def with_choices(self, targets):
        """Targets plus the choices they set on the way, as the rig does: a table is open once its
        height moved (its last command is then TO)."""
        out = dict(targets)
        for ax in self.config.axes():
            for option, other in ax.by.items():
                if other in targets:
                    out[ax.id] = option
        return out

    def device_positions(self, axis_ids, simulated=False):
        """{device: {"SZMA": firmware value}} for the given axes whose position is known
        (the format ACQUA sends its targets in)."""
        out = {}
        for ax in self.config.axes():
            if ax.id in axis_ids and not ax.is_choice:
                pos = self.position(ax, simulated)
                if pos is not None:
                    out.setdefault(ax.device, {})[ax.move_key] = pos
        return out

    # ----- called for every command (see dispatch.run) -----

    def observe(self, device_id, command, body):
        self.state.observe(device_id, command, body, failed=firmware_failure(command, body) is not None,
                           home_fw=self._home_fw(device_id, command))

    def read_position(self, device_id, ch, value):
        """A position query answered (Check all positions, mcc/positions.py): the channel is homed
        and where the answer says. value: a number in the firmware's units, or the command of the
        fixed position it is on (Dixie: RT / RB). A choice on that channel is at the option the
        answer means. A query whose number is not the position (TP) only says it is homed."""
        channel = CHANNELS[ch]
        if isinstance(value, (int, float)) and not channel.query_reads:
            self.state.read(device_id, ch)
            return
        last = None
        for ax in self.config.axes():
            if ax.device == device_id and ax.ch == ch and ax.is_choice:
                option = ax.option_at(value)
                if option:
                    last = ax.options[option] or channel.move
        self.state.read(device_id, ch, fw=value if isinstance(value, (int, float)) else None, last=last)

    def simulate_command(self, device_id, command):
        """Simulation: what this command does to the pretend positions, as observe() does on the
        rig: Home homes its channel and leaves its axes where Home does, a choice follows its
        option (TF folds a table), a forgetting command (TF) loses the height."""
        name = command_name(command)
        parsed = parse_command(command)
        ch = parsed[1] if parsed else CHOICE_COMMANDS.get(name)
        homing = bool(parsed and parsed[0] == 'home')
        if homing:
            self.sim.home(device_id, ch)
        for ax in self.config.axes():
            if ax.device != device_id or ax.ch != ch:
                continue
            if ax.is_choice:
                option = ax.option_after(name)
                self.sim.arrive({ax.id: option}) if option else self.sim.forget(ax.id)
            elif homing:
                self.sim.arrive({ax.id: ax.to_room(self._home_fw(device_id, command))})
            elif parsed and parsed[0] == 'forget':
                self.sim.forget(ax.id)

    def home_all_simulated(self):
        """Simulation only: every firmware axis homed at once and every other axis known, as on the
        rig after someone homed each cart by hand and pressed Check all positions (the test scripts
        start from there, as ACQUA does once the rig is ready). An axis Home leaves unknown (nothing
        to home, or a choice Home does not pick) is where it is if that is known, else at its default."""
        done = set()
        for ax in self.config.axes():
            if ax.needs_home and (ax.device, ax.ch) not in done:
                done.add((ax.device, ax.ch))
                self.simulate_command(ax.device, ax.home_command)
        self.sim.arrive({ax.id: ax.default for ax in self.config.axes() if self.sim.position(ax.id) is None})

    def _home_fw(self, device_id, command):
        """Where Home leaves the channel this command homes (0 unless the survey says otherwise)."""
        parsed = parse_command(command)
        if not parsed or parsed[0] != 'home':
            return 0
        ax = next((a for a in self.config.axes() if a.device == device_id and a.ch == parsed[1]
                   and not a.is_choice), None)
        return ax.home_fw if ax and ax.home_fw is not None else 0

    def job_holding(self, device_id):
        """Name of the running setup that owns this device, or None. A queued one does not: while
        it waits, the reason Run is refused can be fixed (Home, Check all positions)."""
        with self._lock:
            job = self._jobs.get(self._current)
            if job and job['state'] in MOVING and device_id in job['devices']:
                return job['name']
            return None

    # ----- submitting -----

    def submit(self, targets, name='', source='api', check=False, meta=None, ask=False):
        """
        Check a setup completely and start moving. A setup that cannot be completed is
        refused before a single axis moves. Raises RoomError. Returns the job (state
        "done" right away when every axis is already there). check: only check and plan it (the
        3D room asks this before its confirmation dialog); nothing is started. meta: kept with the
        job as it is (ACQUA's request_id, setup_id, where to report). ask: the job waits as
        "queued" until someone presses Run (approve) or Cancel (abort) on a page, for at most
        approval_seconds; a job with nothing to move is done at once, nothing to ask.
        """
        with self._lock:
            job = self._prepare(targets, name, source)
            job['meta'] = dict(meta or {})
            if check:
                return self._view(job)
            return self._hold(job) if ask and job['steps'] else self._begin(job)

    def _prepare(self, targets, name, source, waiting=None):
        """Caller holds the lock: every check, then the plan (job_moves). waiting: the id of the
        queued job being approved (it is not "another setup")."""
        by_id = self._axis_table()
        wanted = check_targets(by_id, targets)
        settings = self.sim.settings()
        mode = settings['mode'] if settings['on'] else 'rig'
        simulated = mode != 'rig'
        if not simulated:
            check_ready_for_rig(by_id, wanted)
        devices = list(OrderedDict.fromkeys(by_id[aid].device for aid in by_id if aid in wanted))
        self._check_idle(waiting)
        if not simulated:
            check_devices(devices)
            self.sync_sessions(devices)
        check_homed(by_id, wanted, lambda ax: self.homed(ax, simulated))
        check_all_known(by_id, wanted, {aid: self.position(ax, simulated) for aid, ax in by_id.items()})
        now = self.room_values(by_id, simulated)
        check_order(self.config.survey(), by_id, wanted, now)
        moves = job_moves(self.config.survey(), by_id, wanted, now)
        return self._plan(by_id, moves, wanted, devices, name, source, mode, settings['speed'])

    def _hold(self, job):
        """Caller holds the lock: keep the job as "queued" until approve() or abort(); cancelled
        by itself after approval_seconds. Its devices are not held (job_holding): Run checks again."""
        job['state'], job['finished'] = 'queued', None
        job['asked_until'] = time.time() + self.approval_seconds
        self._jobs[job['id']] = job
        self._current = job['id']
        self._trim()
        timer = threading.Timer(self.approval_seconds, self._expire, args=(job['id'],))
        timer.daemon = True
        timer.start()
        return self._view(job)

    def approve(self, job_id):
        """Run a queued job. Checked and planned again first (the rig may have changed while it
        waited): refused (RoomError), it stays queued, so the reason can be fixed and Run pressed again."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise RoomError('Job not found', 404)
            if job['state'] != 'queued':
                raise RoomError(f'"{job["name"]}" is not waiting to be run ({job["state"]})', 409)
            fresh = self._prepare(job['targets'], job['name'], job['source'], waiting=job_id)
            for key in ('mode', 'simulated', 'speed', 'state', 'steps', 'unchanged', 'devices', 'eta',
                        'started', 'finished', 'index'):
                job[key] = fresh[key]
            return self._begin(job)

    def cancel(self, job_id):
        """Cancel in the modal: only a queued job (a running one is stopped with abort())."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise RoomError('Job not found', 404)
            if job['state'] != 'queued':
                raise RoomError(f'"{job["name"]}" is not waiting to be run ({job["state"]})', 409)
            return self.abort(job_id)

    def _expire(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job['state'] == 'queued':
                job['error'] = f'No one pressed Run on the control center within {self.approval_seconds / 60:g} min'
                self._finish(job, 'aborted', skip_from=0)

    def home(self, cart_id, source='api'):
        """
        Home one cart: its device's Home sequence (the Pi's own, as Home on the Devices page sends
        it), with the cart's before-home rules applied (home_plan), one command at a time. Refused
        while another job runs, and on the rig when the device is not online. Returns the job.
        """
        settings = self.sim.settings()
        mode = settings['mode'] if settings['on'] else 'rig'
        simulated = mode != 'rig'
        cart, steps = self.home_steps(cart_id, simulated)
        with self._lock:
            self._check_idle()
            if not simulated:
                check_devices([cart.device])
                self.sync_sessions([cart.device])
            job = self._job(f'Home {cart.label}', source, mode, settings['speed'], steps, [], {}, [cart.device])
            return self._begin(job)

    def home_steps(self, cart_id, simulated):
        """(cart, steps): what Home of one cart sends. Raises RoomError."""
        by_id = self._axis_table()
        survey = self.config.survey()
        cart = survey.carts.get(cart_id) if survey else None
        if cart is None:
            raise RoomError(f'No cart {cart_id!r} in rig_survey.json', 404)
        catalog = device_catalog(cart.device, simulated)
        plan = home_plan(catalog.get('home_sequence') or [], survey.rules, cart_id)
        if not plan:
            raise RoomError(f'{cart.device} has nothing to home', 409)
        return cart, [self._home_step(by_id, cart, c, command_timeout(catalog, c), simulated) for c in plan]

    def _home_step(self, by_id, cart, command, timeout, simulated):
        name = command_name(command)
        parsed = parse_command(command)
        ch = parsed[1] if parsed else CHOICE_COMMANDS.get(name)
        homing = bool(parsed and parsed[0] == 'home')
        on = [a for a in by_id.values() if a.cart == cart.id and a.ch == ch]
        ax = next((a for a in on if not a.is_choice), on[0] if on else None)
        pos = self.position(ax, simulated) if ax else None
        start = self.room_value(ax, pos) if pos is not None else None
        if ax is None:
            goal, seconds = None, 0.0
        elif ax.is_choice:
            goal, seconds = ax.option_after(name), ax.speed
        else:
            goal = ax.to_room(ax.home_fw) if homing and ax.home_fw is not None else None
            seconds = (ax.max - ax.min) / ax.speed if start is None or goal is None else ax.seconds(start, goal)
        return {
            'kind': 'home', 'axis': ax.id if ax else None, 'device': cart.device,
            'label': f'{cart.label} — ' + (f'Home {CHANNELS[ch].title}' if homing else command),
            'unit': ax.unit if ax else 'cm', 'from': start, 'to': goal, 'known_from': start is not None,
            'command': command, 'timeout': timeout, 'seconds': round(seconds, 1),
            'state': 'pending', 'error': None, 'started': None, 'finished': None, 'log': [],
            '_axis': ax, '_phase': None, '_simulated': simulated,
        }

    def _begin(self, job):
        """Caller holds the lock: keep the job, start it, return its view."""
        job['_fault'] = self.sim.take_fault() if job['mode'] == 'auto' else None
        self._jobs[job['id']] = job
        self._current = job['id']
        self._trim()
        view = self._view(job)
        self._start(job)
        if job['state'] not in ACTIVE:              # every axis there already: done at once
            self._ended(job)
        return view

    def _check_idle(self, waiting=None):
        current = self._jobs.get(self._current)
        if current and current['state'] in ACTIVE and current['id'] != waiting:
            if current['state'] == 'queued':
                raise RoomError(f'Another setup is waiting for someone to press Run: "{current["name"]}"', 409)
            raise RoomError(f'Another setup is still moving: "{current["name"]}"', 409)

    def _plan(self, by_id, moves, wanted, devices, name, source, mode, speed):
        """Steps in the order of moves (job_moves); an axis already at its target is left out."""
        simulated = mode != 'rig'
        speed = speed if mode == 'auto' else 1.0
        # an option done by another axis (a table opens with its height): that axis moves even when
        # it is already at its target, unless the choice is already at that option
        force = {by_id[aid].by[t] for aid, t in wanted.items()
                 if by_id[aid].is_choice and by_id[aid].options[t] is None
                 and self.position(by_id[aid], simulated) != t}
        steps, unchanged, last = [], [], {}
        for aid, target, why in moves:
            ax = by_id[aid]
            if ax.is_choice and ax.options[target] is None:
                continue
            pos = self.position(ax, simulated)
            if aid not in last and aid not in force and pos is not None \
                    and pos == (target if ax.is_choice else ax.to_device(target)):
                unchanged.append(aid)
                continue
            if aid in unchanged:
                unchanged.remove(aid)               # it turns after all, to face a cart
            known = aid in last or pos is not None
            start = last[aid] if aid in last else self.room_value(ax, pos) if pos is not None else ax.default
            last[aid] = target
            steps.append({
                'kind': 'move', 'axis': aid, 'label': ax.label, 'device': ax.device, 'unit': ax.unit, 'why': why,
                'from': start if ax.is_choice else round(start, 4), 'to': target, 'known_from': known,
                'command': ax.move_command(target), 'timeout': None,
                'seconds': round(ax.seconds(start, target), 1),
                'state': 'pending', 'error': None,
                'started': None, 'finished': None, 'log': [],
                '_axis': ax, '_phase': None, '_simulated': simulated,
            })
        return self._job(name or 'Setup', source, mode, speed, steps, unchanged, wanted, devices)

    def _job(self, name, source, mode, speed, steps, unchanged, targets, devices):
        now = time.time()
        return {
            'id': uuid.uuid4().hex[:12], 'name': name, 'source': source,
            'mode': mode, 'simulated': mode != 'rig', 'speed': speed,
            'state': 'running' if steps else 'done', 'error': None,
            'created': now, 'started': now, 'finished': None if steps else now,
            'index': 0, 'steps': steps, 'unchanged': unchanged, 'targets': targets,
            'devices': devices, 'eta': round(sum(s['seconds'] for s in steps) / speed, 1), 'meta': {},
        }

    def _trim(self):
        while len(self._jobs) > KEEP_JOBS:
            oldest = next(iter(self._jobs))
            if self._jobs[oldest]['state'] in ACTIVE:
                break
            del self._jobs[oldest]

    def _start(self, job):
        """Run the job in the background. A manual simulated job has no runner: it waits
        for finish_simulated()."""
        runner = self._runners.get(job['mode'])
        if job['state'] == 'running' and runner:
            threading.Thread(target=self._run, args=(job, runner), daemon=True, name='room-job').start()

    # ----- running (the same loop for every runner) -----

    def _run(self, job, runner):
        for index, step in enumerate(job['steps']):
            with self._lock:
                if job['state'] == 'aborting':
                    self._finish(job, 'aborted', skip_from=index)
                    return
                job['index'] = index
                step['started'] = time.time()
            try:
                runner.run_step(job, step)
            except StepFailed as e:
                self._fail(job, step, index, str(e))
                return
            except Exception as e:                      # a bug must not leave the job "running"
                log.exception('Setup "%s" crashed', job['name'])
                self._fail(job, step, index, f'Internal error: {e}')
                return
            with self._lock:
                step['state'], step['finished'] = 'done', time.time()
        with self._lock:
            job['index'] = len(job['steps'])
            self._finish(job, 'aborted' if job['state'] == 'aborting' else 'done')

    def _fail(self, job, step, index, reason):
        with self._lock:
            step['state'], step['error'], step['finished'], step['_phase'] = 'failed', reason, time.time(), None
            job['error'] = f'{step["device"]} {step["label"]}: {reason}'
            self._finish(job, 'error', skip_from=index + 1)
        log.warning('Setup "%s" failed: %s', job['name'], job['error'])

    def _finish(self, job, state, skip_from=None):
        """Caller holds the lock."""
        if skip_from is not None:
            for s in job['steps'][skip_from:]:
                s['state'] = 'skipped'
        job['state'], job['finished'] = state, time.time()
        self._ended(job)

    def _ended(self, job):
        """Caller holds the lock: on_finish gets the job in a thread of its own (a report may be slow)."""
        if self.on_finish:
            threading.Thread(target=self.on_finish, args=(self._view(job),), daemon=True, name='job-ended').start()

    def begin_phase(self, step, phase, goal, speed=1.0):
        """A step starts homing / moving towards goal. Returns how long it should take."""
        with self._lock:
            start = self.estimate(step)
            known = step['_axis'] is not None and start is not None and goal is not None
            seconds = (step['_axis'].seconds(start, goal) if known else step['seconds']) / speed
            step['state'] = phase
            step['_phase'] = {'from': start, 'to': goal, 'at': time.time(), 'seconds': seconds}
            return seconds

    def end_phase(self, step, command, response):
        with self._lock:
            step['log'].append({'command': command, 'response': response})
            step['_phase'] = None

    # ----- reading -----

    def estimate(self, step):
        """Where a step's axis probably is now (room units): linear from start to goal over
        the phase's duration. The serial line is busy until OK / ERROR, so it cannot be asked."""
        phase = step.get('_phase')
        ax = step['_axis']
        if ax is None:
            return None
        if not phase:
            pos = self.position(ax, step['_simulated'])
            return self.room_value(ax, pos) if pos is not None else step['from']
        frac = 1.0 if phase['seconds'] <= 0 else min(1.0, (time.time() - phase['at']) / phase['seconds'])
        if ax.is_choice or phase['from'] is None or phase['to'] is None:     # no position in between
            return phase['to'] if frac >= 1 else phase['from']
        return phase['from'] + (phase['to'] - phase['from']) * frac

    def _view(self, job):
        if job is None:
            return None
        out = {k: v for k, v in job.items() if not k.startswith('_')}
        out['steps'] = [{k: v for k, v in s.items() if not k.startswith('_')} for s in job['steps']]
        out['targets'] = dict(job['targets'])
        return out

    def job(self, job_id):
        with self._lock:
            return self._view(self._jobs.get(job_id))

    def jobs(self):
        with self._lock:
            return [self._view(j) for j in reversed(self._jobs.values())]

    def current(self):
        """The newest job, running or finished (None before the first one)."""
        with self._lock:
            return self._view(self._jobs.get(self._current))

    def abort(self, job_id=None):
        """Stop after the axis moving now (the firmware has no stop command); a manual
        simulated job, where nothing moves, stops at once. Returns the job, or None when
        nothing was running."""
        with self._lock:
            job = self._jobs.get(job_id or self._current)
            if not job or job['state'] not in ACTIVE:
                return None
            if job['state'] == 'queued':
                job['error'] = 'Cancelled on the control center'
                self._finish(job, 'aborted', skip_from=0)
            elif job['mode'] == 'manual':
                self._finish(job, 'aborted', skip_from=0)
            else:
                job['state'] = 'aborting'
            return self._view(job)

    # ----- simulation -----

    def set_simulation(self, on=None, mode=None, speed=None):
        """Change the simulation settings. Switching on / off is refused while a job runs."""
        try:
            Simulation.check(on, mode, speed)
        except SimulationError as e:
            raise RoomError(str(e), 400) from e
        with self._lock:
            job = self._jobs.get(self._current)
            if on is not None and on != self.sim.on and job and job['state'] in ACTIVE:
                raise RoomError(f'Finish or stop "{job["name"]}" first', 409)
            self.sim.update(on=on, mode=mode, speed=speed)
            return self.sim.settings()

    def waiting_job(self):
        """The manual simulated job waiting for someone to mark it done, or None."""
        with self._lock:
            job = self._jobs.get(self._current)
            if job and job['mode'] == 'manual' and job['state'] == 'running':
                return self._view(job)
            return None

    def finish_simulated(self, job_id, success, error=''):
        """Mark a waiting manual job done (axes arrive at their targets) or failed."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise RoomError('Job not found', 404)
            if job['mode'] != 'manual' or job['state'] != 'running':
                raise RoomError(f'"{job["name"]}" is not waiting for a simulated result ({job["state"]})', 409)
            now = time.time()
            if success:
                for s in job['steps']:
                    s['state'], s['started'], s['finished'] = 'done', s['started'] or now, now
                    if s['kind'] == 'home':
                        self.simulate_command(s['device'], s['command'])
                self.sim.arrive(self.with_choices(job['targets']))
                job['index'] = len(job['steps'])
                self._finish(job, 'done')
            else:
                first = job['steps'][0]
                first['state'], first['error'] = 'failed', error or 'Simulated failure'
                job['error'] = f'{first["device"]} {first["label"]}: {first["error"]} (simulated)'
                self._finish(job, 'error', skip_from=1)
            return self._view(job)

    # ----- the 3D room -----

    def snapshot(self):
        """Every axis's position, the current job, and the devices: what the 3D room shows."""
        axes = self.config.axes()
        devices = list(OrderedDict.fromkeys(a.device for a in axes))
        simulated = self.sim.on
        if not simulated:
            self.sync_sessions(devices)
        with self._lock:
            job = self._jobs.get(self._current)
            moving = {}
            if job and job['state'] in ACTIVE:
                moving = {s['axis']: self.estimate(s) for s in job['steps']
                          if s['state'] in ('homing', 'moving') and s['axis']}
                moving = {k: v for k, v in moving.items() if v is not None}
            out_axes = {}
            for ax in axes:
                pos = self.position(ax, simulated)
                known = pos is not None
                value = moving.get(ax.id, self.room_value(ax, pos) if known else ax.default)
                out_axes[ax.id] = {
                    'value': value if ax.is_choice else round(value, 4),
                    'estimated': ax.id in moving or not known,
                    'known': known,
                    'homed': self.homed(ax, simulated),
                    'ready': ax.verified,               # may move on the real rig
                }
            job_view = self._view(job)
        return {'axes': out_axes, 'job': job_view, 'devices': self._device_views(devices),
                'config': self.config.info(), 'simulation': simulated}

    def _device_views(self, devices):
        out = {}
        for device_id in devices:
            device = services.store.get(device_id)
            if device is None:
                out[device_id] = {'status': 'missing', 'note': 'not in inventory.yml'}
                continue
            out[device_id] = {
                'status': services.monitor.status(device_id),
                'name': device.get('alternative_name') or device.get('name') or device_id,
                'homed': self.state.homed_channels(device_id),
            }
        return out
