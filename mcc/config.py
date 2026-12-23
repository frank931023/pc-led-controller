"""Every setting the control center reads from the environment (.env in Docker), in one place."""

import os
from dataclasses import dataclass

from .room.survey import SURVEY_FILE


@dataclass
class Settings:
    # The Pis: deploy/ansible/inventory.yml, the same file Ansible deploys from (mcc/inventory.py).
    # Docker mounts deploy/ansible read-only, so edits show up without rebuilding.
    inventory_file: str
    # What the web page sets per Pi (display name, parking, Beszel link): data/device_settings.json.
    # The whole data/ directory is mounted in Docker, not single files: bind-mounting a
    # file that doesn't exist yet makes Docker create a *directory* with that name.
    settings_file: str
    # The old device list (data/pi_config.json): its web-page settings are taken over once.
    legacy_config_file: str
    # Alert rules (same data/ directory, same Docker mount).
    alerts_file: str
    # The 3D room / setups: mcc/rig_survey.json (the rig as measured, in git; Docker mounts this one
    # file, so the 3D room's Settings change the checkout's copy), data/room_state.json (homed axes,
    # positions), data/setups/ (saved setups).
    survey_file: str
    room_state_file: str
    setups_dir: str
    # Simulation switch + pretend positions (data/simulation.json), see mcc/room/state.py.
    simulation_file: str
    # The link to ACQUA Automation: its PC and the token both sides use (data/acqua.json, set on the
    # ⚙ Settings page; never in git), see mcc/acqua.py.
    acqua_file: str

    # Seconds a single command may take. Each Pi reports its own COMMAND_TIMEOUT and
    # MAX_COMMAND_TIMEOUT in /api/status and those win; these are only used before the
    # first successful status check (or with a Pi too old to report them).
    default_command_timeout: float
    max_command_timeout: float

    # Optional shared secret. When set, every request that changes something (and the
    # agent settings, which contain the Beszel registration token) needs
    # "Authorization: Bearer <API_TOKEN>". The web UI asks for it once and remembers it.
    api_token: str

    # Beszel hub (health monitoring). Empty beszel_url turns monitoring off.
    beszel_url: str            # how *this server* reaches the hub
    beszel_email: str
    beszel_password: str
    beszel_port: int           # hub port published on the PC
    beszel_public_url: str     # how browsers / Pis reach the hub; empty = same host as this page


def load_settings():
    # DATA_DIR; an old .env may still say CONFIG_FILE=/app/data/pi_config.json: same directory.
    data_dir = os.getenv('DATA_DIR') or os.path.dirname(os.getenv('CONFIG_FILE', '')) or 'data'
    return Settings(
        inventory_file=os.getenv('INVENTORY_FILE', os.path.join('deploy', 'ansible', 'inventory.yml')),
        settings_file=os.path.join(data_dir, 'device_settings.json'),
        legacy_config_file=os.path.join(data_dir, 'pi_config.json'),
        alerts_file=os.getenv('ALERTS_FILE', os.path.join(data_dir, 'alerts.json')),
        survey_file=os.getenv('SURVEY_FILE', SURVEY_FILE),
        room_state_file=os.path.join(data_dir, 'room_state.json'),
        setups_dir=os.path.join(data_dir, 'setups'),
        simulation_file=os.path.join(data_dir, 'simulation.json'),
        acqua_file=os.path.join(data_dir, 'acqua.json'),
        default_command_timeout=float(os.getenv('DEFAULT_COMMAND_TIMEOUT', '130')),
        max_command_timeout=float(os.getenv('MAX_COMMAND_TIMEOUT', '300')),
        api_token=os.getenv('API_TOKEN', ''),
        beszel_url=os.getenv('BESZEL_URL', ''),
        beszel_email=os.getenv('BESZEL_EMAIL', ''),
        beszel_password=os.getenv('BESZEL_PASSWORD', ''),
        beszel_port=int(os.getenv('BESZEL_PORT', '8090')),
        beszel_public_url=os.getenv('BESZEL_PUBLIC_URL', '').rstrip('/'),
    )
