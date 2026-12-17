"""
The device list = the Pis in deploy/ansible/inventory.yml (mcc/inventory.py: id, name, cart,
address) + what was set for each on the web page, kept in data/device_settings.json:

    alternative_name   display name ("" = the inventory's alias)
    park               parking position
    speakers           Camera lift cart: speaker button settings
    beszel_system_id   link to a Beszel system ("" = auto-match, "none" = unlinked on purpose)
    beszel_name        name both sides agreed on at the last Beszel sync

Nothing from the inventory is copied into that file, so the inventory is the only place an
address or a name is ever changed. Runtime state such as online/offline lives in
monitor.StatusMonitor, so status polling never rewrites the file.
"""

import copy
import json
import logging
import math
import os
import re
import shutil
import threading
import time

from . import speakers
from .storage import write_json_atomic

log = logging.getLogger(__name__)

# What the web page sets; everything else about a Pi comes from the inventory.
SETTINGS = ('alternative_name', 'park', 'speakers', 'beszel_system_id', 'beszel_name')


class StoreError(Exception):
    """The settings file could not be written to disk."""


class DeviceStore:
    """
    Thread-safe. The settings file is re-read whenever its modification time changes, so
    editing it by hand while the server runs still works; the inventory likewise.
    Settings of a Pi that is no longer in the inventory are kept (it comes back with them).
    """

    def __init__(self, path, inventory, legacy=None):
        """legacy: the old data/pi_config.json; its web-page settings are taken over once."""
        self.path = path
        self.inventory = inventory
        self._lock = threading.RLock()
        self._settings = {}
        self._mtime = None

        with self._lock:
            if os.path.exists(path):
                self._reload_if_changed()
            else:
                self._settings = _import_legacy(legacy)
                self._write(self._settings)

    # ----- public API (all return copies, never internal references) -----

    def all(self):
        """{device id: device} for every Pi in the inventory, in its order."""
        with self._lock:
            self._reload_if_changed()
            return {i: self._device(i, p) for i, p in self.inventory.pis().items()}

    def get(self, device_id):
        with self._lock:
            self._reload_if_changed()
            pi = self.inventory.pis().get(device_id)
            return self._device(device_id, pi) if pi else None

    def update(self, device_id, **fields):
        """Change web-page settings (SETTINGS only). Returns the device, or None if not in the inventory."""
        unknown = set(fields) - set(SETTINGS)
        if unknown:
            raise ValueError(f'not a web-page setting: {", ".join(sorted(unknown))} (edit inventory.yml)')
        with self._lock:
            self._reload_if_changed()
            if device_id not in self.inventory.pis():
                return None
            new = copy.deepcopy(self._settings)
            new[device_id] = _clean({**new.get(device_id, {}), **fields})
            if new != self._settings:
                self._commit(new)
            return self.get(device_id)

    # ----- internals -----

    def _device(self, device_id, pi):
        return {**pi, **_clean(self._settings.get(device_id, {}))}

    def _commit(self, new):
        # Write first, swap in memory second: if the disk write fails the in-memory
        # state stays consistent with what is actually on disk.
        self._write(new)
        self._settings = new

    def _reload_if_changed(self):
        try:
            mtime = os.stat(self.path).st_mtime_ns
        except FileNotFoundError:
            return  # deleted while running: keep what we have, next save recreates it
        if mtime == self._mtime:
            return

        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            devices = raw.get('devices') if isinstance(raw, dict) else None
            if not isinstance(devices, dict):
                raise ValueError("top-level 'devices' object is missing")
        except (OSError, ValueError) as e:
            # ⚠ Do NOT fall back to empty settings here: the next save would overwrite the
            # user's real settings. Keep the broken file aside so nothing is lost.
            backup = f"{self.path}.broken-{time.strftime('%Y%m%d-%H%M%S')}"
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                backup = '(backup failed)'
            log.error("Cannot read %s (%s). Copy saved to %s; keeping previous settings.",
                      self.path, e, backup)
            self._mtime = mtime  # don't re-parse and re-backup on every request
            return

        self._settings = {str(k): _clean(v) for k, v in devices.items() if isinstance(v, dict)}
        self._mtime = mtime

    def _write(self, settings):
        try:
            write_json_atomic(self.path, {
                '_about': 'Set on the web page. The Pis themselves (names, addresses) are in '
                          'deploy/ansible/inventory.yml.',
                'devices': settings})
            self._mtime = os.stat(self.path).st_mtime_ns
        except OSError as e:
            log.error("Cannot save %s: %s", self.path, e)
            raise StoreError(str(e)) from e


def _import_legacy(path):
    """The web-page settings from an old data/pi_config.json (which also held the device list)."""
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, encoding='utf-8') as f:
            pis = json.load(f).get('pis') or {}
        settings = {str(i): _clean(d) for i, d in pis.items() if isinstance(d, dict)}
    except (OSError, ValueError, AttributeError) as e:
        log.error('Cannot read the old %s (%s): starting with no web-page settings', path, e)
        return {}
    settings = {i: s for i, s in settings.items() if s != _clean({})}
    log.info('Took the web-page settings of %d devices from %s (no longer used, can be deleted)',
             len(settings), path)
    return settings


def _clean(info):
    """Normalise one device's settings; tolerates hand-edited JSON with missing or odd fields."""
    return {
        'alternative_name': str(info.get('alternative_name') or '').strip(),
        # Link to a Beszel system (see beszel.BeszelSync):
        #   ""      not linked yet, auto-match by name allowed
        #   "none"  user unlinked it on purpose, never auto-match
        #   other   the Beszel system record id
        'beszel_system_id': str(info.get('beszel_system_id') or '').strip(),
        # Name both sides agreed on at the last sync; tells which side renamed since.
        'beszel_name': str(info.get('beszel_name') or '').strip(),
        # Parking position, by absolute-move command: {"SXMA": 200, "RM": 90}. "Home & park"
        # homes every axis, then moves each listed axis here. Axes left out stay home.
        'park': clean_park(info.get('park')),
        # Camera lift cart only: the speaker buttons' settings (mcc/speakers.py). {} = defaults.
        'speakers': speakers.clean(info.get('speakers')),
    }


PARK_KEY_RE = re.compile(r'^[A-Z]{1,8}$')     # absolute-move commands: SXMA, SZMA, RM, ESP, TO ...


def clean_park(park):
    """Keep only {PREFIX: finite number}; anything else (null, text, bad keys) is dropped."""
    if not isinstance(park, dict):
        return {}
    result = {}
    for key, value in park.items():
        if not PARK_KEY_RE.match(str(key)) or isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            result[str(key)] = int(number) if number.is_integer() else number
    return result
