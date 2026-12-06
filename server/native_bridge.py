"""Dispatch prepared jobs to the user's existing ComfyUI frontend, never credentials."""
import secrets
import time

from comfy import ComfyError


class NativeBridge:
    def __init__(self):
        self.clients = {}
        self.selected = None
        self.pending = {}

    def heartbeat(self, client_id, authenticated):
        if not isinstance(client_id, str) or not client_id or len(client_id) > 200:
            raise ComfyError('ComfyUI frontend has no client ID yet')
        self.clients[client_id] = {'seen': time.monotonic(), 'authenticated': bool(authenticated)}
        if not self.online():
            self.selected = client_id
        return self.status()

    def online(self):
        client = self.clients.get(self.selected, {})
        # A ComfyUI window that is minimised or covered has its timers slowed to about one tick a minute.
        return self.selected in self.clients and time.monotonic() - client.get('seen', 0) < 90

    def status(self):
        return {'connected': self.online(), 'client_id': self.selected if self.online() else None}

    def require(self, paid=False):
        if not self.online():
            raise ComfyError('Your ComfyUI client is not connected. Restart ComfyUI once to load the Director bridge, then keep your existing ComfyUI window open.')

    def prepare(self, job_id, output, workflow):
        self.pending[job_id] = {'job_id': job_id, 'client_id': self.selected,
                                'output': output, 'workflow': workflow, 'claim': None}

    def claim(self, client_id):
        if client_id != self.selected or not self.online():
            return None
        for request in self.pending.values():
            if request['client_id'] == client_id and request['claim'] is None:
                request['claim'] = secrets.token_hex(16)
                # Claims are never reissued: losing a receipt must not double-charge a job.
                return dict(request)
        return None

    def validate(self, job_id, client_id, claim):
        request = self.pending.get(job_id)
        if not request or request['client_id'] != client_id or not claim or request['claim'] != claim:
            raise ComfyError('Invalid native-client job receipt')
        return request
