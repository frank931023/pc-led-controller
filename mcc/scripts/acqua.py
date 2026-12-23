"""
A stand-in for ACQUA Automation: talks to the motion API exactly as ACQUA's HttpCrane
does (acqua/crane.py, docs/MCC_MOTION_API.md), with the token of the ⚙ Settings page:

    POST /api/motion/check      {"setup_id"}                  before a run, for every setup it uses
    POST /api/motion/jobs       {"setup_id", "request_id"}
    GET  /api/motion/jobs/<id>  once per poll interval, until done / error / aborted

It goes through Flask's test client instead of the network on purpose: every request
takes the real path (routing, token, JSON parsing, validation, status codes) with no
port, address or firewall to configure, so a script tests what ACQUA will really hit.
It sends no report_url: there is no ACQUA here to receive the report.
"""

import time
from dataclasses import dataclass

FINISHED = ('done', 'error', 'aborted')


@dataclass
class Answer:
    status: int
    body: dict

    @property
    def error(self):
        return self.body.get('error') or ''


class AcquaClient:
    def __init__(self, client, token, ctx):
        self._client = client
        self._headers = {'Authorization': f'Bearer {token}'} if token else {}
        self._ctx = ctx

    # ----- HTTP -----

    def check(self, setup_id):
        return self.send({'setup_id': setup_id}, path='/api/motion/check')

    def post(self, setup_id):
        return self.send({'setup_id': setup_id, 'request_id': f'{int(time.time() * 1000):x}'})

    def send(self, body=None, raw=None, path='/api/motion/jobs', headers=None):
        """POST anything (raw: a string sent as is, for broken-JSON tests; headers: instead of the token)."""
        headers = self._headers if headers is None else headers
        if raw is not None:
            resp = self._client.post(path, data=raw, headers=headers, content_type='application/json')
        else:
            resp = self._client.post(path, json=body, headers=headers)
        return Answer(resp.status_code, resp.get_json(silent=True) or {})

    def get(self, job_id):
        resp = self._client.get(f'/api/motion/jobs/{job_id}', headers=self._headers)
        return Answer(resp.status_code, resp.get_json(silent=True) or {})

    def stop(self):
        resp = self._client.post('/api/room/stop', headers=self._headers)
        return Answer(resp.status_code, resp.get_json(silent=True) or {})

    # ----- polling -----

    def wait(self, job_id, timeout, until=None):
        """
        Poll like ACQUA until the job ends (or until(job) is true). Returns the last job
        view, or None after `timeout` seconds. Progress changes are written to the log.
        """
        deadline = time.monotonic() + timeout
        seen = None
        while True:
            answer = self.get(job_id)
            if answer.status != 200:
                self._ctx.log(f'GET /api/motion/jobs/{job_id} -> HTTP {answer.status}: {answer.error}')
                return None
            job = answer.body['job']
            progress = (job['state'], job['progress']['done'])
            if progress != seen:
                seen = progress
                self._ctx.log(f'  {job["state"]} · {job["progress"]["done"]}/{job["progress"]["total"]} axes')
            if job['state'] in FINISHED or (until and until(job)):
                return job
            if time.monotonic() >= deadline:
                return None
            self._ctx.sleep(self._ctx.poll_interval)
