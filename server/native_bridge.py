"""Dispatch prepared jobs to the user's existing ComfyUI frontend, never credentials."""
from copy import deepcopy
import secrets
import time

from comfy import ComfyError


class NativeBridge:
    def __init__(self, jobs):
        self.clients = {}
        self.selected = None
        self.jobs = jobs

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

    @staticmethod
    def prepare(job, output, workflow):
        graph = deepcopy(workflow) if isinstance(workflow, dict) else {"nodes": [], "links": [], "version": 0.4}
        extra = graph.get("extra")
        graph["extra"] = {**(extra if isinstance(extra, dict) else {}), "director_job_id": job["id"]}
        job["native"] = {"output": output, "workflow": graph}

    def claim(self, client_id):
        if client_id != self.selected or not self.online():
            return None
        # Keep long renders in Director so they can be cancelled without filling ComfyUI's queue.
        busy_batches = {j["render_batch"] for j in self.jobs if j.get("render_batch")
                        and j["status"] in ("client_submitting", "submission_unknown", "queued", "running", "cancelling")}
        for job in self.jobs:
            if job.get("render_batch") in busy_batches:
                continue
            native = job.get("native") or {}
            if job["status"] == "awaiting_client" and "output" in native and not native.get("claim"):
                return job, {"job_id": job["id"], "client_id": client_id, "claim": secrets.token_hex(16),
                             "output": native["output"], "workflow": native["workflow"]}
        return None

    @staticmethod
    def validate(job, client_id, claim):
        native = job.get("native") or {}
        if job.get("client_id") != client_id or not isinstance(claim, str) or not claim or not secrets.compare_digest(
            (native.get("claim") or "").encode(), claim.encode()
        ):
            raise ComfyError('Invalid native-client job receipt')

    @staticmethod
    def job_marker(prompt):
        if not isinstance(prompt, (list, tuple)) or len(prompt) < 4 or not isinstance(prompt[3], dict):
            return None
        png = prompt[3].get("extra_pnginfo")
        workflow = png.get("workflow") if isinstance(png, dict) else None
        extra = workflow.get("extra") if isinstance(workflow, dict) else None
        return extra.get("director_job_id") if isinstance(extra, dict) else None
