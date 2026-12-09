"""Device list: list / get / add / create-or-update / edit / remove."""

import logging

from flask import Blueprint, request

from .. import services, speakers
from ..beszel import UNLINKED, BeszelError
from ..devices import DeviceExists, clean_park
from ..fleet import load_fleet
from ..web import (BAD_ID, BAD_JSON, ID_RE, MAX_NAME, device_view, fail, json_object, ok,
                   validate_device_fields)
from .monitoring import beszel_summary

bp = Blueprint('devices', __name__)
log = logging.getLogger(__name__)


@bp.get('/api/pis')
def list_pis():
    """All devices with their last known status (from memory, never blocks)."""
    devices = services.store.all()
    health = services.health.health_by_device(devices)
    pis = {i: device_view(i, d, health.get(i)) for i, d in devices.items()}
    for device_id, others in same_address(devices).items():
        pis[device_id]['same_address_as'] = others
    return ok(pis=pis, beszel=beszel_summary(devices), alerts=services.alerts.active())


def same_address(devices, host=None, port=None):
    """
    {device id: [other ids at the same host:port]}: two devices that are one Pi (e.g. one added
    by hand before Ansible registered the same Pi as pi-02). With host / port: just the ids at
    that address.
    """
    by_address = {}
    for device_id, d in devices.items():
        if d.get('host'):
            by_address.setdefault((d['host'].lower(), d['port']), []).append(device_id)
    if host is not None:
        return by_address.get((host.lower(), port), [])
    return {i: [o for o in ids if o != i] for ids in by_address.values() if len(ids) > 1 for i in ids}


@bp.get('/api/pi/<pi_id>')
def get_pi(pi_id):
    """One device, probed right now (blocks up to pi_client.STATUS_TIMEOUT)."""
    device = services.store.get(pi_id)
    if device is None:
        return fail('Pi not found', 404)
    services.monitor.probe_now(pi_id, device)
    return ok(pi=device_view(pi_id, device))


@bp.post('/api/pi')
def add_pi():
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)

    pi_id = str(data.get('pi_id', '')).strip()
    if not ID_RE.match(pi_id):
        return fail(BAD_ID, 400)

    fields, error = validate_device_fields(data)
    if error:
        return fail(error, 400)
    taken = same_address(services.store.all(), fields['host'], fields['port'])
    if taken:
        # One Pi, one device: a second entry would show the same Pi twice (and split its health data).
        return fail(f"{fields['host']}:{fields['port']} is already {taken[0]}: one Pi is one device "
                    f"(rename that one instead, or remove it first)", 400)

    # Optional: link straight to a Beszel system ("Add as device" from an unlinked agent).
    sid = str(data.get('beszel_system_id') or '').strip()
    if sid:
        if services.health.system(sid) is None:
            return fail('Unknown Beszel system (it may have just been deleted)', 400)
        if any(d['beszel_system_id'] == sid for d in services.store.all().values()):
            return fail('That Beszel system is already linked to another device', 400)
        fields['beszel_system_id'] = sid

    try:
        device = services.store.add(pi_id, fields)
    except DeviceExists:
        return fail(f"Pi '{pi_id}' already exists", 400)

    # Don't make the user wait for the probe; the UI shows "Checking" until it lands.
    services.monitor.check_soon(pi_id)
    services.health.wake()
    return ok(message=f"Pi '{pi_id}' added", pi_id=pi_id, pi=device_view(pi_id, device))


@bp.put('/api/pi/<pi_id>')
def upsert_pi(pi_id):
    """
    Create or update a device from a deploy tool's inventory (e.g. Ansible):
      {"host": "192.168.1.100", "port": 5000, "name": "pi-01"}
    Safe to repeat. alternative_name, the parking position and the Beszel link set in
    the UI are kept unless the body names them. 201 when created, 200 when it existed.
    """
    if not ID_RE.match(pi_id):
        return fail(BAD_ID, 400)
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    fields, error = validate_device_fields(data)
    if error:
        return fail(error, 400)

    _, created = services.store.upsert(pi_id, fields)
    removed, cleared = take_address(pi_id, fields['host'], fields['port'])
    device = services.store.get(pi_id)
    services.monitor.check_soon(pi_id)
    services.health.wake()
    # Left over only when a command was running on the other entry; the page flags it.
    others = [o for o in same_address(services.store.all(), fields['host'], fields['port']) if o != pi_id]
    body = ok(pi_id=pi_id, created=created, pi=device_view(pi_id, device),
              same_address_as=others, removed=removed, cleared=cleared)
    return (body, 201) if created else body


def fleet_ids():
    """Ids in mcc/fleet.json, or None if it cannot be read (then nothing is ever removed)."""
    try:
        return {p['id'] for p in load_fleet(services.FLEET)}
    except (OSError, ValueError):
        return None


def take_address(pi_id, host, port):
    """
    The deploy inventory wins (PUT /api/pi/<id>): this device now is the Pi at host:port, so any
    other entry at that address is out of date:
      - not in the fleet (added by hand for the same Pi) -> removed; its Beszel link and parking
        position are handed over when this device has none that works
      - in the fleet (the Pi that had this IP before, e.g. after DHCP moved the addresses around)
        -> its address is cleared ("No IP yet") until its own deploy registers it again
    An entry with a command running is left alone (and flagged on the page).
    Returns (removed ids, cleared ids).
    """
    removed, cleared = [], []
    if not host:
        return removed, cleared
    fleet = fleet_ids()
    for other in same_address(services.store.all(), host, port):
        if other == pi_id or services.monitor.running(other):
            continue
        if fleet is not None and other not in fleet:
            hand_over(other, pi_id)
            services.store.remove(other)
            services.monitor.forget(other)
            removed.append(other)
        else:
            services.store.update(other, host='')
            cleared.append(other)
    if removed or cleared:
        log.info('%s registered at %s:%s: removed %s, cleared the address of %s',
                 pi_id, host, port, removed or 'none', cleared or 'none')
    return removed, cleared


def hand_over(old_id, new_id):
    """Give new_id what old_id (an extra entry for the same Pi) set up, where new_id has nothing."""
    old, new = services.store.get(old_id), services.store.get(new_id)
    changes = {}
    if not new['park'] and old['park']:
        changes['park'] = old['park']
    sid, mine = old['beszel_system_id'], new['beszel_system_id']
    mine_works = (services.health.system(mine) or {}).get('status') == 'up'
    if sid not in ('', UNLINKED) and services.health.system(sid) is not None and not mine_works:
        changes.update(beszel_system_id=sid, beszel_name='')
        # first the move (so the old system is no longer "linked elsewhere"), then retire it if dead
        services.store.update(old_id, beszel_system_id='')
        services.store.update(new_id, **changes)
        if mine not in ('', UNLINKED):
            services.health.retire(mine, new_id)
        return
    if changes:
        services.store.update(new_id, **changes)


@bp.patch('/api/pi/<pi_id>')
def update_pi(pi_id):
    """
    Change what the UI edits in place:
      {"alternative_name": "Left rail"}       "" clears it (the UI falls back to name)
      {"park": {"SXMA": 200, "RM": 90}}       parking position; {} clears it
      {"speakers": {"row_offsets_cm": [...]}} speaker button settings (mcc/speakers.py); {} = defaults
    """
    data = json_object()
    if data is None:
        return fail(*BAD_JSON)
    changes = {}

    if 'alternative_name' in data:
        alt = str(data.get('alternative_name') or '').strip()
        if len(alt) > MAX_NAME:
            return fail(f'alternative_name is limited to {MAX_NAME} characters', 400)
        changes['alternative_name'] = alt

    if 'park' in data:
        park = data['park']
        if not isinstance(park, dict):
            return fail('park must be an object like {"SXMA": 200}', 400)
        cleaned = clean_park(park)
        dropped = [k for k, v in park.items() if v is not None and k not in cleaned]
        if dropped:
            # Say so instead of silently saving less than the user typed.
            return fail(f'Invalid parking value for: {", ".join(map(str, dropped))}', 400)
        changes['park'] = cleaned

    if 'speakers' in data:
        try:
            changes['speakers'] = speakers.validate(data['speakers'])
        except speakers.SpeakerError as e:
            return fail(str(e), 400)

    if not changes:
        return fail('Nothing to change: send alternative_name, park and/or speakers', 400)

    device = services.store.update(pi_id, **changes)
    if device is None:
        return fail('Pi not found', 404)
    if 'alternative_name' in changes:
        services.health.wake()   # push the new name to the linked Beszel system right away
    return ok(pi_id=pi_id, pi=device_view(pi_id, device))


@bp.delete('/api/pi/<pi_id>')
def delete_pi(pi_id):
    """
    Remove a device. ?beszel=1 also deletes its linked Beszel system (and its history).
    ⚠ If that Pi's agent is still running it registers again a few seconds later and
    shows up under "Unlinked agents"; stop the agent on the Pi to remove it for good.
    """
    if services.monitor.running(pi_id):
        return fail('A command is still running on this device', 409)
    device = services.store.get(pi_id)
    if device is None:
        return fail('Pi not found', 404)

    beszel_deleted = False
    sid = device['beszel_system_id']
    if request.args.get('beszel') == '1' and sid not in ('', UNLINKED):
        # Beszel first: if it fails, nothing is deleted and the user can retry or untick.
        try:
            services.health.client.delete_system(sid)
            beszel_deleted = True
        except BeszelError as e:
            return fail(f'Device not removed: could not delete it from Beszel ({e})', 502)

    services.store.remove(pi_id)
    services.monitor.forget(pi_id)
    services.health.wake()
    return ok(message=f"Pi '{pi_id}' deleted", beszel_deleted=beszel_deleted)
