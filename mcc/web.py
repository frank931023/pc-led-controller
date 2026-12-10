"""Helpers shared by the routes: JSON responses, request parsing, input validation."""

import re

from flask import jsonify, request

from . import pi_client, services

# The ID ends up in URLs and in the HTML, so keep it to safe characters.
ID_RE = re.compile(r'^[A-Za-z0-9_.-]{1,32}$')
HOST_RE = re.compile(r'^[A-Za-z0-9.-]{1,253}$')      # hostname or IPv4, no scheme/path
MAX_NAME = 64
BAD_JSON = ('Request body must be a JSON object', 400)


def ok(**data):
    return jsonify({'status': 'success', **data})


def fail(message, http_status, **data):
    return jsonify({'status': 'error', 'error': message, **data}), http_status


def json_object():
    """
    The request body as a dict, or None.

    None (bad/missing JSON, or JSON that isn't an object) is reported separately from
    "valid JSON but a field is missing", so a broken client gets a message that
    points at the real problem.
    """
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def device_view(device_id, device, device_health=None):
    """A device as the API returns it: stored fields + live status + health.
    cart: what the Pi itself reports once it has been online, else the inventory's.
    cart_problem: why the two disagree (the page locks the controls until they agree), or None."""
    live = services.monitor.snapshot(device_id)
    if not device.get('host'):
        live['status'] = pi_client.NO_IP          # nothing to probe: known at once, no "checking"
    return {**device, **live, 'cart': live.get('cart') or device.get('cart') or None,
            'cart_problem': cart_problem(device.get('cart'), live.get('cart')),
            'health': device_health}


def cart_problem(inventory_cart, reported_cart):
    """The Pi runs as another kind of cart than inventory.yml says: its .env is out of date."""
    if inventory_cart and reported_cart and inventory_cart != reported_cart:
        return (f'inventory.yml says cart: {inventory_cart}, but the Pi runs as {reported_cart}: '
                'deploy it again (ansible-playbook site.yml)')
    return None
