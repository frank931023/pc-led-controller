"""
The link to ACQUA Automation (its docs/MCC_MOTION_API.md): which PC it runs on and the token both
sides use, set on the ⚙ Settings page and kept in data/acqua.json (never in git: it holds the token).

  - Every /api/motion/* request needs "Authorization: Bearer <token>"; without a link set up the
    motion API answers no one. The source address cannot be checked instead: Docker Desktop
    rewrites it to its own gateway (172.17.0.1) for every connection.
  - When a job ends, its report goes to that PC only: the port and path of the job's report_url
    with the host replaced by the bound one, with the same token.
  - ask (on unless switched off there): a job from ACQUA waits as "queued" until someone presses
    Run or Cancel in the modal on a page (Room.approve / abort), else it starts at once.
"""

import hmac
import json
import logging
import re
import threading
import time
from collections import deque
from urllib.parse import urlsplit

import requests

from .storage import write_json_atomic
from .web import HOST_RE

log = logging.getLogger('mcc.acqua')

TOKEN_RE = re.compile(r'^[\x21-\x7e]{8,128}$')       # printable ASCII, no spaces
REPORT_TIMEOUT = 5
REPORT_PORT = 5000                                   # ACQUA's web port when report_url names none
KEEP_REPORTS = 10
FINISHED = ('done', 'error', 'aborted')


class LinkError(ValueError):
    pass


class AcquaLink:
    def __init__(self, path, post=requests.post):
        self.path = path
        self._post = post
        self._lock = threading.Lock()
        self._reports = deque(maxlen=KEEP_REPORTS)
        self._data = self._read()
        self.paused_asking = False          # a test script runs: it plays ACQUA, nobody is asked

    def _read(self):
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
        except FileNotFoundError:
            return {'host': '', 'token': '', 'ask': True}
        except (OSError, ValueError) as e:
            log.error('%s cannot be read (%s): the motion API stays closed until ⚙ Settings saves it', self.path, e)
            return {'host': '', 'token': '', 'ask': True}
        return {'host': str(data.get('host') or ''), 'token': str(data.get('token') or ''),
                'ask': data.get('ask') is not False}

    # ----- settings -----

    def view(self):
        """What the Settings page shows: never the token itself."""
        with self._lock:
            return {'host': self._data['host'], 'token_set': bool(self._data['token']), 'ask': self._data['ask'],
                    'ready': self._ready(), 'reports': list(self._reports)}

    def _ready(self):
        return bool(self._data['host'] and self._data['token'])

    def update(self, host=None, token=None, ask=None):
        """host: ACQUA's PC (IP or name), '' unbinds. token: None or '' keeps the stored one.
        ask: true / false, None keeps it. Raises LinkError (nothing saved) or OSError."""
        with self._lock:
            new = dict(self._data)
            if host is not None:
                host = str(host).strip()
                if host and not HOST_RE.match(host):
                    raise LinkError('ACQUA PC: an IP address or host name (no http://, no port)')
                new['host'] = host
            if token:
                token = str(token)
                if not TOKEN_RE.match(token):
                    raise LinkError('Token: 8 to 128 characters, no spaces')
                new['token'] = token
            if ask is not None:
                if not isinstance(ask, bool):
                    raise LinkError('ask: true or false')
                new['ask'] = ask
            write_json_atomic(self.path, new)
            self._data = new
        return self.view()

    # ----- requests from ACQUA -----

    def refuse(self, authorization):
        """None when the request carries the token, else (message, HTTP status)."""
        with self._lock:
            token, ready = self._data['token'], self._ready()
        if not ready:
            return 'ACQUA is not set up on the control center: set its PC and token in ⚙ Settings', 503
        given = (authorization or '').removeprefix('Bearer ').strip()
        if not hmac.compare_digest(given.encode(), token.encode()):
            return 'Missing or wrong token (Authorization: Bearer <the token in ⚙ Settings>)', 401
        return None

    def token(self):
        with self._lock:
            return self._data['token']

    def asks(self):
        """Does a job from ACQUA wait for someone to press Run?"""
        with self._lock:
            return self._data['ask'] and not self.paused_asking

    # ----- reports to ACQUA -----

    def report_url(self, given):
        """Where a job's report goes: the bound host with the port and path of the report_url ACQUA
        sent, or None (no report_url, or no link). Raises LinkError for a report_url that is not
        an http URL."""
        if not given:
            return None
        parts = urlsplit(str(given))
        try:
            port = parts.port
        except ValueError:
            port = -1
        if parts.scheme != 'http' or not parts.hostname or port == -1:
            raise LinkError('report_url: an http://<host>:<port>/<path> URL')
        with self._lock:
            host = self._data['host']
        return f'http://{host}:{port or REPORT_PORT}{parts.path or "/"}' if host else None

    def job_ended(self, job):
        """Room.on_finish: a finished job with a report address is reported (in this thread)."""
        meta = job.get('meta') or {}
        if job['state'] not in FINISHED or not meta.get('report_url'):
            return
        body = {'request_id': meta.get('request_id'), 'job_id': job['id'], 'setup_id': meta.get('setup_id'),
                'state': job['state'], 'error': job['error']}
        entry = {'at': time.time(), 'url': meta['report_url'], **body, 'answer': None}
        try:
            resp = self._post(meta['report_url'], json=body, timeout=REPORT_TIMEOUT,
                              headers={'Authorization': f'Bearer {self.token()}'})
            entry['answer'] = f'HTTP {resp.status_code}'
        except requests.RequestException as e:
            entry['answer'] = f'not delivered: {type(e).__name__}'
        if entry['answer'] != 'HTTP 200':
            log.warning('Report of job %s to %s: %s', job['id'], meta['report_url'], entry['answer'])
        with self._lock:
            self._reports.appendleft(entry)
