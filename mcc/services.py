"""
The long-lived objects every route works with. create_app() fills them in once;
routes read them as `services.store`, `services.monitor`, ... (tests swap them out).
"""

import os

from .alerts import AlertEngine
from .beszel import BeszelClient, BeszelSync
from .devices import DeviceStore
from .fleet import load_fleet
from .monitor import StatusMonitor
from .room import Room, RoomConfig, RoomState, Simulation
from .scripts import SCRIPTS, ScriptRunner
from .setups import SetupStore

# The axis table that ships with the code; data/room.json (settings.room_file) overrides it.
BUNDLED_ROOM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'room.json')
# The Pis the room always has, one per cart (listed even before they are deployed).
FLEET = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fleet.json')
# Example setups that ship with the code (read only), e.g. the 14 MS Teams V5 setups.
SETUP_LIBRARY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'setup_library')

settings = None     # config.Settings
store = None        # devices.DeviceStore   — the device list (data/pi_config.json)
monitor = None      # monitor.StatusMonitor — status polling + one-command-per-device lock
health = None       # beszel.BeszelSync     — health data + two-way sync with Beszel
alerts = None       # alerts.AlertEngine    — alert rules and active alerts
room = None         # room.Room             — axis table, homed state, setup jobs
setups = None       # setups.SetupStore     — saved setups (data/setups/)
scripts = None      # scripts.ScriptRunner  — test scripts (Scripts page)


def init(app_settings):
    global settings, store, monitor, health, alerts, room, setups, scripts
    settings = app_settings
    # The fleet's Pis are always listed (without an IP until the deploy tool registers them with
    # PUT /api/pi/<id>); more can be added from the web UI.
    store = DeviceStore(settings.config_file, {})
    store.ensure(load_fleet(FLEET))
    monitor = StatusMonitor(store)
    alerts = AlertEngine(settings.alerts_file)
    health = BeszelSync(BeszelClient(settings.beszel_url, settings.beszel_email, settings.beszel_password), store)
    health.on_sync = alerts.evaluate      # alerts are re-evaluated after every health sync
    room = Room(RoomConfig([settings.room_file, BUNDLED_ROOM]), RoomState(settings.room_state_file),
                Simulation(settings.simulation_file))
    setups = SetupStore(settings.setups_dir, SETUP_LIBRARY)
    scripts = ScriptRunner(SCRIPTS)
