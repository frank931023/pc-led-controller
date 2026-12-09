"""
Device list: list / get / edit what the web page sets.
The Pis themselves come from deploy/ansible/inventory.yml (mcc/inventory.py): to add, remove,
rename or re-address one, edit that file. There is no API for it on purpose.
"""

from flask import Blueprint

from .. import services, speakers
from ..devices import clean_park
from ..web import BAD_JSON, MAX_NAME, device_view, fail, json_object, ok
from .monitoring import beszel_summary

bp = Blueprint('devices', __name__)


@bp.get('/api/pis')
def list_pis():
    """All devices with their last known status (from memory, never blocks)."""
    devices = services.store.all()
    health = services.health.health_by_device(devices)
    pis = {i: device_view(i, d, health.get(i)) for i, d in devices.items()}
    for device_id, others in same_address(devices).items():
        pis[device_id]['same_address_as'] = others
    return ok(pis=pis, beszel=beszel_summary(devices), alerts=services.alerts.active(),
              inventory=services.store.inventory.state())


def same_address(devices, host=None, port=None):
    """
    {device id: [other ids at the same host:port]}: two Pis in the inventory with one address,
    so one of them is wrong (also listed in the inventory problems). With host / port: just the
    ids at that address.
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
        return fail(f"'{pi_id}' is not in inventory.yml", 404)
    services.monitor.probe_now(pi_id, device)
    return ok(pi=device_view(pi_id, device))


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
        return fail(f"'{pi_id}' is not in inventory.yml", 404)
    if 'alternative_name' in changes:
        services.health.wake()   # push the new name to the linked Beszel system right away
    return ok(pi_id=pi_id, pi=device_view(pi_id, device))
