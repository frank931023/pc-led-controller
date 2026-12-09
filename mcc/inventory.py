"""
The Pis: deploy/ansible/inventory.yml is the one and only list. Ansible deploys from it and the
control center reads the same file, so nothing is copied or registered anywhere:

    pi-02:                          -> device id (= the Pi's host name)
      alias: Front ceiling cart     -> name
      cart: ceiling                 -> kind of cart (firmware)
      ansible_host: 192.168.1.33    -> address ("" = not deployed yet: "No IP yet")
      pi_port: 5000                 -> port (optional; else the group's / group_vars/all.yml / 5000)
      register_host: ...            -> optional: the address the control center should use instead

The file is read again whenever it (or group_vars/all.yml) changes, so an edit shows up on the
pages within seconds, without a restart. What is set on the web page instead (display name,
parking position, Beszel link) is kept in data/device_settings.json (see devices.DeviceStore).
"""

import copy
import logging
import os
import threading

import yaml

from .web import HOST_RE, ID_RE, MAX_NAME

log = logging.getLogger(__name__)

# Kinds of cart, i.e. firmware (the Pi project's commands.py CARTS)
CARTS = ('camera-lift', 'ceiling', 'dixie', 'hat', 'table')
DEFAULT_PORT = 5000


def _literal(value):
    """A plain value from the YAML, or '' for nothing / a Jinja expression ("{{ ... }}")."""
    text = '' if value is None else str(value).strip()
    return '' if '{{' in text else text


def parse_inventory(doc, default_port=DEFAULT_PORT):
    """
    ({device id: {"name", "cart", "host", "port"}}, [problems]) from an inventory document.
    A Pi with a problem is still listed when it has a usable id, so one typo does not hide it.
    """
    try:
        group = doc['all']['children']['pis']
        hosts = group.get('hosts') or {}
    except (TypeError, KeyError, AttributeError):
        return {}, ['needs all: children: pis: hosts: (see inventory.example.yml)']
    if not isinstance(hosts, dict):
        return {}, ['pis: hosts: must be a list of Pis by name']
    group_vars = group.get('vars') or {}
    all_vars = (doc.get('all') or {}).get('vars') or {}

    pis, problems = {}, []
    for device_id, v in hosts.items():
        device_id = str(device_id)
        v = v if isinstance(v, dict) else {}
        if not ID_RE.match(device_id):
            problems.append(f'{device_id}: not a valid name (letters, digits, - _ . up to 32)')
            continue
        name = _literal(v.get('alias')) or device_id
        if len(name) > MAX_NAME:
            problems.append(f'{device_id}: alias is limited to {MAX_NAME} characters')
            name = name[:MAX_NAME]
        cart = _literal(v.get('cart'))
        if cart not in CARTS:
            problems.append(f'{device_id}: cart must be one of {", ".join(CARTS)}')
            cart = ''
        port_text = next((_literal(src.get('pi_port')) for src in (v, group_vars, all_vars)
                          if _literal(src.get('pi_port'))), '') or str(default_port)
        try:
            port = int(port_text)
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            problems.append(f'{device_id}: pi_port {port_text!r} is not a port number')
            port = DEFAULT_PORT
        host = _literal(v.get('register_host')) or _literal(v.get('ansible_host'))
        if host and not HOST_RE.match(host):
            problems.append(f'{device_id}: {host!r} is not a host name or IPv4 address (no http://, no port)')
            host = ''
        pis[device_id] = {'name': name, 'cart': cart, 'host': host, 'port': port}

    by_address = {}
    for device_id, p in pis.items():
        if p['host']:
            by_address.setdefault((p['host'].lower(), p['port']), []).append(device_id)
    for (host, port), ids in by_address.items():
        if len(ids) > 1:
            problems.append(f'{" and ".join(ids)} have the same address {host}:{port}: one of them is wrong')
    return pis, problems


class Inventory:
    """deploy/ansible/inventory.yml, read again whenever it changes. Thread-safe."""

    def __init__(self, path):
        self.path = path
        self._group_vars = os.path.join(os.path.dirname(path), 'group_vars', 'all.yml')
        self._lock = threading.Lock()
        self._stamp = None
        self._pis = {}
        self._error = None
        self._problems = []

    def pis(self):
        """{device id: {"name", "cart", "host", "port"}} in inventory order."""
        with self._lock:
            self._reload_if_changed()
            return copy.deepcopy(self._pis)

    def state(self):
        """For the pages: which file, and what is wrong with it (shown above the device list)."""
        with self._lock:
            self._reload_if_changed()
            return {'path': self.path, 'error': self._error, 'problems': list(self._problems)}

    def _mtime(self, path):
        try:
            return os.stat(path).st_mtime_ns
        except OSError:
            return None

    def _reload_if_changed(self):
        stamp = (self._mtime(self.path), self._mtime(self._group_vars))
        if stamp == self._stamp:
            return
        self._stamp = stamp
        if stamp[0] is None:
            self._pis, self._problems = {}, []
            self._error = (f'{self.path} not found: copy inventory.example.yml to inventory.yml '
                           f'next to it and fill in the Pis')
            log.error('%s', self._error)
            return
        try:
            default_port = DEFAULT_PORT
            if stamp[1] is not None:
                with open(self._group_vars, encoding='utf-8') as f:
                    default_port = _literal((yaml.safe_load(f) or {}).get('pi_port')) or DEFAULT_PORT
            with open(self.path, encoding='utf-8') as f:
                doc = yaml.safe_load(f)
        except (OSError, yaml.YAMLError, AttributeError) as e:
            # Keep the last good list: a half-saved edit must not empty every page.
            self._error = f'Cannot read {self.path}: {e}'.splitlines()[0]
            log.error('%s', self._error)
            return
        self._pis, self._problems = parse_inventory(doc, default_port)
        self._error = None
        for problem in self._problems:
            log.warning('%s: %s', self.path, problem)
        log.info('Inventory: %d Pis from %s', len(self._pis), self.path)
