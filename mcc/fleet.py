"""
The Pis the room always has (mcc/fleet.json): one per cart, listed on every page even
before they are deployed. See DeviceStore.ensure for how they are merged into the device list.
"""

import json

from .web import ID_RE, MAX_NAME

# Kinds of cart, i.e. firmware (the Pi project's commands.py CARTS)
CARTS = ('camera-lift', 'ceiling', 'dixie', 'hat', 'table')


class FleetError(ValueError):
    pass


def parse_fleet(data):
    """[{"id", "name", "cart"}, ...] from a fleet.json document. Raises FleetError."""
    rows = data.get('pis') if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise FleetError('needs a "pis" list')
    fleet, errors, seen = [], [], set()
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            errors.append(f'pis[{i}]: not an object')
            continue
        pid, name, cart = str(row.get('id') or ''), str(row.get('name') or '').strip(), row.get('cart')
        problems = []
        if not ID_RE.match(pid) or pid in seen:
            problems.append('id missing, invalid or repeated')
        if not name or len(name) > MAX_NAME:
            problems.append(f'name must be 1 – {MAX_NAME} characters')
        if cart not in CARTS:
            problems.append(f'cart must be one of {", ".join(CARTS)}')
        if problems:
            errors.append(f'pis[{i}] ({pid or "no id"}): {"; ".join(problems)}')
            continue
        seen.add(pid)
        fleet.append({'id': pid, 'name': name, 'cart': cart})
    if errors:
        raise FleetError('; '.join(errors))
    return fleet


def load_fleet(path):
    with open(path, encoding='utf-8') as f:
        return parse_fleet(json.load(f))
