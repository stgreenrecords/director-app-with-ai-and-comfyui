"""Director service: settings, queueing, job polling, approval and archive."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from comfy import ComfyClient, ComfyError
from native_bridge import NativeBridge
from converter import ConverterError
from store import AssetStore, JsonFile, State, make_thumb, safe_copy
from references import ReferenceCatalog
from workflows import ROLE_LABELS, ROLES, UPSTREAM, BlockedError, Branch, ShotWorkflow, WorkflowLibrary

log = logging.getLogger("director")
ACTIVE = ("submitting", "awaiting_client", "client_submitting", "queued", "running")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Director:
    def __init__(self, cfg):
        self.cfg = cfg
        data_dir = Path(cfg["data_dir"])
        data_dir.mkdir(parents=True, exist_ok=True)
        self.comfy = ComfyClient(cfg["comfy_url"], data_dir)
        self.bridge = NativeBridge()
        self.library = WorkflowLibrary(cfg, self.comfy.object_info)
        self.state = State(data_dir / "state.json")
        self.jobs = JsonFile(data_dir / "jobs.json", [])
        self.assets = AssetStore(Path(cfg["assets_dir"]))
        self.references = ReferenceCatalog(cfg["project_root"], self.assets, self.state)
        self.lock = asyncio.Lock()
        self._poll_task = None
        self.last_queue = None
        self._missing: dict[str, int] = {}

    # ------------------------------------------------------------------ lifecycle
    async def start(self):
        # A restart loses in-memory prepared requests. Never automatically resubmit them.
        for job in self.jobs.data:
            if job['status'] in ('submitting', 'awaiting_client', 'client_submitting'):
                job.update(status='error', error='Director restarted before receiving the native-client receipt. Check ComfyUI history before generating again.', finished=now())
        self.jobs.save()
        await self.comfy.refresh_object_info()
        # Native frontend owns the only execution websocket; it forwards progress.
        self._poll_task = asyncio.create_task(self._poll_loop())

    async def stop(self):
        if self._poll_task:
            self._poll_task.cancel()
        await self.comfy.close()

    # ------------------------------------------------------------------ settings
    def item_settings(self, sw: ShotWorkflow, role: str) -> dict:
        br = sw.branches.get(role)
        s = self.state.item(sw.key, role)
        res_key = s.get("resolution", "default")
        size = self.cfg.resolution(res_key, br.kind) if br else None
        return {
            "prompt": s.get("prompt") if s.get("prompt") is not None else (br.prompt if br else None),
            "prompt_overridden": s.get("prompt") is not None,
            "seed": s.get("seed") if s.get("seed") is not None else (br.seed if br else None),
            "seed_overridden": s.get("seed") is not None,
            "seed_mode": s.get("seed_mode") or self.cfg["default_seed_mode"],
            "resolution": res_key,
            "width": size[0] if size else (br.width if br else None),
            "height": size[1] if size else (br.height if br else None),
            "duration": s.get("duration") if s.get("duration") is not None else (br.duration if br else None),
            "duration_overridden": s.get("duration") is not None,
            "use_upstream": s.get("use_upstream", True),
            "references": s.get("references", {}),
            "excluded_upstream": s.get("excluded_upstream", []),
        }

    def update_item_settings(self, key: str, role: str, body: dict):
        if 'duration' in body and body['duration'] not in (None, ''):
            if role != 'video':
                raise ValueError('Duration is only available for video generation')
            value = body['duration']
            try:
                duration = int(value)
                valid = not isinstance(value, bool) and duration > 0 and float(value) == duration
            except (TypeError, ValueError, OverflowError):
                valid = False
            if not valid:
                raise ValueError('Video duration must be a positive whole number of seconds')
            body = {**body, 'duration': duration}
        if "references" in body:
            bindings = body["references"]
            if not isinstance(bindings, dict):
                raise ValueError("references must map image input positions to bindings")
            sw = self.library.get(int(key.split("_")[1]))
            for pos, binding in bindings.items():
                if not str(pos).isdigit() or int(pos) >= len(sw.branches[role].ports):
                    raise ValueError("Unknown shared reference input")
                self.references.validate_binding(binding, role, int(pos))
        s = self.state.item(key, role)
        if "excluded_upstream" in body:
            if not isinstance(body["excluded_upstream"], list) or not all(isinstance(v, str) for v in body["excluded_upstream"]):
                raise ValueError("excluded_upstream must be a list of asset IDs")
            s["excluded_upstream"] = body["excluded_upstream"]
        if "references" in body:
            s["references"] = body["references"]
        for f in ("prompt", "seed", "seed_mode", "resolution", "use_upstream", "duration"):
            if f in body:
                v = body[f]
                if f == "seed" and v not in (None, ""):
                    v = int(v)
                if f == "seed" and v == "":
                    v = None
                if f == 'duration' and v == '':
                    v = None
                if f == "seed_mode" and v not in ("fixed", "random"):
                    raise ValueError("seed_mode must be fixed or random")
                if f == "resolution" and v not in [p["key"] for p in self.cfg["resolution_presets"]]:
                    raise ValueError(f"Unknown resolution {v}")
                s[f] = v
        self.state.save()

    def reset_item_settings(self, key: str, role: str):
        self.state.shot(key)["items"].pop(role, None)
        self.state.save()

    def update_shot_settings(self, sw: ShotWorkflow, body: dict):
        shot = self.state.shot(sw.key)
        if "description" in body:
            d = (body["description"] or "").strip()
            shot["description"] = d or None
        for role in sw.branches:
            item = self.state.item(sw.key, role)
            if body.get("resolution"):
                item["resolution"] = body["resolution"]
            if body.get("seed_mode"):
                item["seed_mode"] = body["seed_mode"]
        if body.get("reset_items"):
            shot["items"] = {}
        self.state.save()

    # ------------------------------------------------------------------ listing
    def shots(self) -> list[dict]:
        out = []
        assets_by = {}
        for a in self.assets.list("candidates"):
            assets_by.setdefault((a["shot"], a["role"]), []).append(a)
        jobs = self.jobs.data
        for sw in self.library.scan():
            shot_state = self.state.shot(sw.key)
            items = {}
            for role in ROLES:
                import_only = role in ("env_first", "env_last") and role not in sw.branches
                br = Branch(role, "image", 0, 0, [], None, None, None, None) if import_only else sw.branches.get(role)
                if br is None:
                    items[role] = {"role": role, "label": ROLE_LABELS[role], "available": False}
                    continue
                appr = self.state.approved(sw.key, role)
                approved_ids = {h["id"] for h in appr["history"]} if role == "video" else ({appr["current"]} if appr["current"] else set())
                lst = []
                for a in assets_by.get((sw.key, role), []):
                    lst.append({k: a.get(k) for k in ("id", "url", "thumb", "kind", "created", "seed", "width", "height", "prompt", "job_id")}
                               | {"approved": a["id"] in approved_ids,
                                  "workflow_sha256": a.get("workflow_sha256"),
                                  "current_revision": a.get("workflow_sha256") == sw.sha256 or sw.sha256 in a.get("compatible_workflow_hashes", [])})
                rjobs = [j for j in jobs if j["shot_key"] == sw.key and j["role"] == role and j["status"] in ACTIVE]
                running = next((j for j in rjobs if j["status"] == "running"), None)
                items[role] = {
                    "role": role, "label": ROLE_LABELS[role], "available": True, "kind": br.kind,
                    "import_only": import_only,
                    "uses_paid_api": self.library.uses_paid_api(sw, role),
                    "settings": self.item_settings(sw, role),
                    "workflow": {"prompt": br.prompt, "seed": br.seed, "width": br.width, "height": br.height,
                                 "duration": br.duration, "fps": br.fps},
                    "ports": [{"label": p.label, "linked": p.linked, "file": p.source_file} for p in br.ports],
                    "upstream": {str(k): v for k, v in UPSTREAM.get(role, {}).items()},
                    "assets": lst,
                    "approved_current": appr["current"],
                    "queued": len([j for j in rjobs if j["status"] != "running"]),
                    "running": bool(running),
                    "progress": running.get("progress") if running else None,
                    "notes": br.notes,
                }
            vid = sw.branches.get("video")
            out.append({
                "number": sw.number, "key": sw.key, "file": sw.file, "path": str(sw.path),
                "mtime": datetime.fromtimestamp(sw.mtime).isoformat(timespec="seconds"), "sha256": sw.sha256,
                "description": shot_state.get("description") or sw.description,
                "description_source": "director" if shot_state.get("description") else sw.description_source,
                "workflow_description": sw.description,
                "duration": vid.duration if vid else None, "fps": vid.fps if vid else None,
                "items": items,
            })
        return out

    # ------------------------------------------------------------------ generation
    def plan_inputs(self, sw: ShotWorkflow, role: str, use_upstream: bool, bindings=None) -> list[dict]:
        """Decide the source of every generator image port for the next run.

        Order for ports that belong to the approval chain (frame IMAGE 1, video first/last frame):
        1. the current approved upstream take (if "use approved upstream" is on),
        2. otherwise whatever the workflow sets as that input: its wired loader, or the LoadImage the workflow
           designates for the port (e.g. "FIRST FRAME — IMAGE 1 — …") even if it is not wired.
        Other ports always keep the workflow wiring unchanged.
        """
        br = sw.branches[role]
        if bindings is None:
            bindings = self.state.item(sw.key, role).get("references", {})
        plan = []
        for pos, p in enumerate(br.ports):
            up_role = UPSTREAM.get(role, {}).get(pos)
            mandatory = pos == 0 or br.kind == "video"
            entry = {"pos": pos, "index": p.index, "label": p.label, "mandatory": mandatory, "warning": None}
            appr = self.state.approved(sw.key, up_role)["current"] if up_role else None
            if appr in self.state.item(sw.key, role).get("excluded_upstream", []):
                appr = None
                entry["warning"] = "Previous shot-action approval excluded; select or approve a compatible replacement"
            binding = bindings.get(str(pos))
            if binding:
                try:
                    ref = self.references.validate_binding(binding, role, pos)
                    entry.update(kind="library", reference=ref, source=f"shared library: {ref['label']} · {ref['status']}")
                    entry["warning"] = ("Draft reference; not user approved" if ref["approval_scope"] == "none" else
                                        "Approved for its source shot; cross-shot spatial compatibility still needs review" if ref["approval_scope"] == "shot" else None)
                except BlockedError as e:
                    entry.update(kind="missing", source=str(e), warning=str(e))
            elif appr and use_upstream:
                entry.update(kind="approved", up_role=up_role, asset=appr,
                             source=f"approved {ROLE_LABELS[up_role]} take ({appr.split('__')[-1]})")
            elif p.linked:
                entry.update(kind="workflow", file=p.source_file, source=f"workflow: {p.source_title} — {p.source_file or ''}")
            elif up_role and p.fallback_node is not None and p.fallback_file:
                entry.update(kind="workflow", file=p.fallback_file, inject_file=p.fallback_file,
                             source=f"workflow: {p.fallback_title} — {p.fallback_file}")
                if "PLACEHOLDER" in (p.fallback_title or "").upper():
                    entry["warning"] = "the workflow marks this input as PLACEHOLDER — check it is a real image"
            else:
                entry.update(kind="missing" if mandatory else "unused",
                             source="not connected in the workflow" + ("" if mandatory else " (optional)"))
            plan.append(entry)
        return plan

    async def _resolve_inputs(self, sw: ShotWorkflow, role: str, use_upstream: bool, upload: bool, bindings=None):
        """-> (inject {port index: comfy input name}, sources for the job record, plan)"""
        plan = self.plan_inputs(sw, role, use_upstream, bindings)
        inject, sources = {}, {}
        for e in plan:
            if e["kind"] == "missing" and (e["mandatory"] or e.get("warning")):
                raise BlockedError(f"{ROLE_LABELS[role]}: {e['label']}: {e['source']}")
            if e["kind"] == "library":
                ref = e["reference"]
                src = Path(ref["path"])
                name = f"ref_{ref['sha256']}{src.suffix.lower()}"
                inject[e["index"]] = (await self.comfy.upload_image(src, name, self.cfg["comfy_input_subfolder"]) if upload
                                      else f"{self.cfg['comfy_input_subfolder']}/{name}")
                sources[e["label"]] = {"library_id": ref["id"], "sha256": ref["sha256"], "path": str(src),
                                        "approval_scope": ref["approval_scope"], "status": ref["status"],
                                        "location_revision": ref.get("location_revision"), "comfy_input": inject[e["index"]]}
            elif e["kind"] == "approved":
                if upload:
                    up_role, aid = e["up_role"], e["asset"]
                    hist = next((h for h in reversed(self.state.approved(sw.key, up_role)["history"]) if h["id"] == aid), None)
                    # Candidate media is immutable; approval handoff paths may be replaced later.
                    _, src, _ = self.assets.find(aid)
                    name = f"{sw.key}_{up_role}_approved_{aid[-4:]}{src.suffix}"
                    inject[e["index"]] = await self.comfy.upload_image(src, name, self.cfg["comfy_input_subfolder"])
                else:
                    inject[e["index"]] = f"{self.cfg['comfy_input_subfolder']}/(approved {e['up_role']})"
                _, src, _ = self.assets.find(e["asset"])
                _, _, sidecar = self.assets.find(e["asset"])
                upstream_meta = json.loads(sidecar.read_text(encoding="utf-8"))
                sources[e["label"]] = {"approved_asset": e["asset"], "sha256": self.references.digest(src),
                                       "location_revision": upstream_meta.get("location_revision"),
                                       "comfy_input": inject[e["index"]]}
            elif e["kind"] == "workflow":
                if e["mandatory"] and not e.get("file"):
                    raise BlockedError(f"{ROLE_LABELS[role]}: {e['label']} has no selected workflow image")
                if e.get("inject_file"):
                    inject[e["index"]] = e["inject_file"]
                sources[e["label"]] = {"workflow_input": e.get("file")}
            if e["kind"] != "missing" and e.get("file") and self.comfy.online:
                if not await self.comfy.input_exists(e["file"]):
                    e["warning"] = f"'{e['file']}' is not in ComfyUI's input folder"
                    if upload:
                        raise BlockedError(f"{ROLE_LABELS[role]}: workflow input {e['label']} uses '{e['file']}', "
                                           "which is not in ComfyUI's input folder")
        return inject, sources, plan

    @staticmethod
    def _describe(plan):
        return [{"label": e["label"], "source": e["source"], "kind": e["kind"], "mandatory": e["mandatory"],
                 "warning": e.get("warning")} for e in plan]

    async def preview(self, number: int, role: str) -> dict:
        sw = self.library.get(number)
        s = self.item_settings(sw, role)
        params = {"prompt": s["prompt"], "seed": s["seed"], "width": s["width"], "height": s["height"], "duration": s.get('duration') if role == 'video' else None}
        plan = self.plan_inputs(sw, role, s["use_upstream"])
        try:
            inject, _, plan = await self._resolve_inputs(sw, role, s["use_upstream"], upload=False)
            built = self.library.build(sw, role, params, inject)
            return {"blocked": None, "api": built["api"], "inputs": self._describe(plan)}
        except (BlockedError, ConverterError, ComfyError) as e:
            return {"blocked": str(e), "api": None, "inputs": self._describe(plan)}

    async def generate(self, number: int, role: str, overrides: dict | None = None) -> dict:
        sw = self.library.get(number)
        self.bridge.require(self.library.uses_paid_api(sw, role))
        if self.library.uses_paid_api(sw, role) and not (overrides or {}).get("confirm_spend"):
            raise BlockedError("Nano Banana uses hosted inference and may consume Comfy credits. Confirm this generation before submitting.")
        if role not in sw.branches:
            raise BlockedError(f"{ROLE_LABELS.get(role, role)} is not present in {sw.file}")
        br = sw.branches[role]
        s = self.item_settings(sw, role)
        s.update({k: v for k, v in (overrides or {}).items() if v is not None})
        seed = s["seed"] if s["seed_mode"] == "fixed" and s["seed"] is not None else random.randint(0, 2 ** 48)
        params = {"prompt": s["prompt"], "seed": seed, "width": s["width"], "height": s["height"], "duration": s.get('duration') if role == 'video' else None}
        job = {"id": secrets.token_hex(6), "shot_key": sw.key, "shot": sw.number, "role": role,
               "label": f"SHOT {sw.number} · {ROLE_LABELS[role]}", "status": "submitting", "created": now(),
               "params": params, "workflow_file": sw.file, "workflow_sha256": sw.sha256, "progress": None,
               "error": None, "assets": [], "prompt_id": None}
        async with self.lock:
            self.jobs.data.append(job)
            self.jobs.save()
        try:
            inject, sources, _ = await self._resolve_inputs(sw, role, s["use_upstream"], upload=True, bindings=s["references"])
            built = self.library.build(sw, role, params, inject)
            api = built["api"]
            prefix = self.cfg["output_prefix"].format(nn=sw.nn, role=role, seed=seed, shot=sw.number)
            api[str(br.save_id)]["inputs"]["filename_prefix"] = prefix
            self.bridge.prepare(job['id'], api, built['workflow'])
            job.update(status='awaiting_client', client_id=self.bridge.selected,
                       inputs=sources, save_node=str(br.save_id))
        except (BlockedError, ConverterError, ComfyError) as e:
            job.update(status="error", error=str(e), finished=now())
            async with self.lock:
                self.jobs.save()
            raise
        except Exception as e:  # network etc.
            job.update(status="error", error=f"{type(e).__name__}: {e}", finished=now())
            async with self.lock:
                self.jobs.save()
            raise ComfyError(str(e)) from e
        async with self.lock:
            self.jobs.save()
        return job

    # ------------------------------------------------------------------ batch takes from an existing take
    def paid_nodes(self, api: dict) -> list[str]:
        info = self.comfy.object_info()
        return sorted({n.get("class_type") for n in api.values() if (info.get(n.get("class_type")) or {}).get("api_node")})

    async def queue_takes(self, inbox, shelf, body: dict, pipeline=None) -> list[dict]:
        """Queue `count` new seeds of the workflow stored in an existing take, with optional changes."""
        import compose
        import hashlib
        import re
        self.bridge.require()
        base_id = str(body.get("base") or "")
        if base_id.startswith("wf:"):
            loaded = await asyncio.to_thread(pipeline.require, base_id[3:])
            base = {"api": loaded["api"], "workflow": loaded["workflow"], "generation": loaded["generation"],
                    "shot": "Unsorted", "shot_id": None, "name": loaded["file"]}
        else:
            base = await asyncio.to_thread(inbox.base, base_id)
        api, generation = base["api"], base["generation"]
        paid = self.paid_nodes(api)
        if paid:
            raise BlockedError(f"This take was made with a hosted, paid node ({', '.join(paid)}). "
                               "Batch generation in Director is for local models only.")
        try:
            count = int(body.get("count") or 1)
        except (TypeError, ValueError):
            raise BlockedError("Number of takes must be a whole number") from None
        if not 1 <= count <= 30:
            raise BlockedError("Queue between 1 and 30 takes at a time")
        info = compose.describe(api, generation)

        async def comfy_name(token):
            name = shelf.comfy_input_name(token)
            if name:
                return name
            path = shelf.path(token)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
            return await self.comfy.upload_image(path, f"{digest}_{path.name}", self.cfg["comfy_input_subfolder"])

        try:
            images = {slot: await comfy_name(token) for slot, token in (body.get("images") or {}).items() if token}
            pictures = None
            if body.get("pictures") is not None:
                pictures = [await comfy_name(token) for token in body["pictures"] if token]
        except KeyError as e:
            raise BlockedError(f"Image not found: {e}") from e
        for slot in info["slots"]:
            replaced = slot["slot"] in images or (pictures is not None and slot["slot"].startswith("picture"))
            if not replaced and not slot["exists"]:
                raise BlockedError(f"The {slot['slot']} image of this take ({slot['file']}) is no longer in ComfyUI's "
                                   "input folder. Choose an image for it.")
        shot_id = body.get("shot_id") or None
        shot, prefix = base["shot"], None
        if shot_id:
            try:
                target = inbox.sequence_shot(shot_id)
            except KeyError as e:
                raise BlockedError("That shot is no longer in the sequence") from e
            shot = f"{target['number']} · {target['name']}"
            prefix = f"{inbox.prefix}/shots/{inbox.slug(target['name'])}/{(info['family'] or 'take').split()[0]}"
        elif base_id.startswith("wf:"):
            prefix = f"{inbox.prefix}/unsorted/{(info['family'] or 'take').split()[0]}"
        prompt = body.get("prompt")
        if isinstance(prompt, str) and not prompt.strip():
            raise BlockedError("The prompt is empty")
        jobs = []
        for _ in range(count):
            try:
                new_api, record = compose.compose(api, generation, prompt=prompt, duration=body.get("duration"),
                                                  images=images or None, pictures=pictures, prefix=prefix)
            except compose.ComposeError as e:
                raise BlockedError(str(e)) from e
            job = {"id": secrets.token_hex(6), "kind": "take", "shot_key": "TAKES", "shot": shot, "shot_id": shot_id, "role": "video",
                   "project": inbox.cfg.get("project_id"),
                   "label": f"{shot} · take", "status": "awaiting_client", "created": now(),
                   "params": {"seed": record["seed"], "prompt": record.get("prompt") or info["prompt"],
                              "width": None, "height": None, "duration": record.get("duration") or info["duration"]},
                   "changes": {k: v for k, v in record.items() if k != "prompt"}, "base": body.get("base"),
                   "base_name": base["name"], "model": info["family"], "workflow_file": None, "workflow_sha256": None,
                   "progress": None, "error": None, "assets": [], "prompt_id": None, "client_id": self.bridge.selected}
            self.bridge.prepare(job["id"], new_api, base["workflow"])
            jobs.append(job)
        async with self.lock:
            self.jobs.data.extend(jobs)
            self.jobs.save()
        return jobs

    def _workspace(self, job: dict, part: str):
        """The inbox or studio of the project a job belongs to (jobs can finish after a project switch)."""
        resolver = getattr(self, "workspace_for", None)
        if resolver is not None:
            from projects import owner
            workspace = resolver(owner(job))
            return getattr(workspace, part, None)
        return getattr(self, part, None)

    def take_jobs(self, limit: int = 80) -> list[dict]:
        keep = ("id", "shot", "label", "status", "created", "started", "finished", "progress", "error", "model",
                "base_name", "position", "outputs", "project")
        jobs = [j for j in self.jobs.data if j.get("kind") in ("take", "asset")][-limit:]
        return [{k: j.get(k) for k in keep} | {"seed": j["params"]["seed"], "duration": j["params"].get("duration"),
                                               "kind": j.get("kind"), "what": j.get("label")}
                for j in reversed(jobs)]

    async def cancel_take_jobs(self) -> int:
        cancelled = 0
        for job in list(self.jobs.data):
            if job.get("kind") in ("take", "asset") and job["status"] in ("awaiting_client", "queued", "running"):
                await self.cancel(job["id"])
                cancelled += 1
        return cancelled

    async def claim_native_job(self, client_id):
        async with self.lock:
            request = self.bridge.claim(client_id)
            if request:
                job = next(j for j in self.jobs.data if j['id'] == request['job_id'])
                job.update(status='client_submitting')
                self.jobs.save()
            return request

    async def native_receipt(self, job_id, body):
        async with self.lock:
            self.bridge.validate(job_id, body.get('client_id'), body.get('claim'))
            job = next(j for j in self.jobs.data if j['id'] == job_id)
            if job['status'] != 'client_submitting':
                return job  # An acknowledgement retry never submits again.
            result = body.get('result') or {}
            if body.get('error'):
                job.update(status='error', error=str(body['error'])[:600], finished=now())
            elif isinstance(result.get('prompt_id'), str) and result['prompt_id']:
                job.update(status='queued', prompt_id=result['prompt_id'], queue_number=result.get('number'))
            else:
                raise ComfyError('Native client did not return a prompt ID')
            self.jobs.save()
            # Keep only receipt identity for idempotency, discard the prepared graph.
            self.bridge.pending[job_id].pop('output', None)
            self.bridge.pending[job_id].pop('workflow', None)
            return job

    async def cancel(self, job_id: str):
        job = next((j for j in self.jobs.data if j["id"] == job_id), None)
        if not job:
            raise KeyError(job_id)
        if job['status'] == 'awaiting_client':
            self.bridge.pending.pop(job_id, None)
            job.update(status='cancelled', finished=now())
        elif job['status'] == 'client_submitting':
            raise ComfyError('Your ComfyUI client is submitting this job; wait for its receipt before cancelling.')
        if job["status"] == "queued":
            await self.comfy.delete_from_queue(job["prompt_id"])
            job.update(status="cancelled", finished=now())
        elif job["status"] == "running":
            await self.comfy.interrupt(job["prompt_id"])
            job.update(status="cancelling")
        async with self.lock:
            self.jobs.save()
        return job

    async def clear_finished(self):
        async with self.lock:
            self.jobs.data[:] = [j for j in self.jobs.data if j["status"] in ACTIVE + ("cancelling",)]
            self.jobs.save()

    # ------------------------------------------------------------------ polling
    async def _poll_loop(self):
        tick = 0
        while True:
            try:
                await self.poll_once()
                tick += 1
                if tick % 30 == 0 and self.comfy._object_info is None:
                    await self.comfy.refresh_object_info()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # keep polling
                log.exception("poll error: %s", e)
            await asyncio.sleep(self.cfg["poll_seconds"])

    async def poll_once(self):
        q = await self.comfy.ping()
        self.last_queue = q
        if q is None:
            return
        if self.comfy._object_info is None:
            await self.comfy.refresh_object_info()
        running = {item[1] for item in q.get("queue_running", [])}
        pending = {item[1]: k for k, item in enumerate(q.get("queue_pending", []))}
        changed = False
        for job in list(self.jobs.data):
            if job["status"] not in ("queued", "running", "cancelling") or not job.get("prompt_id"):
                continue
            pid = job["prompt_id"]
            if pid in running:
                if job["status"] == "queued":
                    job.update(status="running", started=now())
                    changed = True
                p = self.comfy.progress.get(pid)
                if p and p.get("max"):
                    job["progress"] = round(100 * p["value"] / p["max"])
                continue
            if pid in pending:
                job["position"] = pending[pid] + 1
                continue
            hist = await self.comfy.history(pid)
            if hist is None:
                self._missing[pid] = self._missing.get(pid, 0) + 1
                if self._missing[pid] > 15:
                    job.update(status="error", error="Job disappeared from ComfyUI (restarted?)", finished=now())
                    changed = True
                continue
            await self._finish(job, hist)
            changed = True
        if changed:
            async with self.lock:
                self.jobs.save()

    async def _finish(self, job: dict, hist: dict):
        status = hist.get("status") or {}
        if status.get("status_str") == "error" or not status.get("completed", True):
            msg = "ComfyUI reported an error"
            for kind, data in status.get("messages", []):
                if kind == "execution_error":
                    msg = f"{data.get('node_type')}: {data.get('exception_message', '').strip()}"[:600]
                elif kind == "execution_interrupted":
                    msg = "Interrupted"
            job.update(status="cancelled" if msg == "Interrupted" else "error", error=msg, finished=now())
            return
        outputs = hist.get("outputs") or {}
        if job.get("kind") == "asset":
            made = []
            for output in outputs.values():
                for value in output.values():
                    if isinstance(value, list):
                        made += [f for f in value if isinstance(f, dict) and f.get("filename") and f.get("type") == "output"]
            names = ["/".join(p for p in (f.get("subfolder", "").replace("\\", "/"), f["filename"]) if p) for f in made]
            studio = self._workspace(job, "studio")
            if studio is not None and names:
                studio.finished(job, names)
            job.update(status="done" if names else "error", finished=now(), progress=100, outputs=names,
                       error=None if names else "Finished without an image")
            return
        if job.get("kind") == "take":
            # The take inbox picks the file up from ComfyUI's output folder; only say which shot it belongs to.
            made = []
            for output in outputs.values():
                for value in output.values():
                    if isinstance(value, list):
                        made += [f for f in value if isinstance(f, dict) and f.get("filename") and f.get("type") == "output"]
            names = ["/".join(p for p in (f.get("subfolder", "").replace("\\", "/"), f["filename"]) if p) for f in made]
            inbox = self._workspace(job, "inbox")
            for name in names:
                if inbox is not None and job.get("shot_id"):
                    inbox.expect(name, job["shot_id"])
            job.update(status="done" if names else "error", finished=now(), progress=100, outputs=names,
                       error=None if names else "Finished without output files")
            return
        files = []
        node_out = outputs.get(job.get("save_node")) or {}
        for key, val in node_out.items():
            if isinstance(val, list):
                files += [f for f in val if isinstance(f, dict) and f.get("filename")]
        if not files:  # fall back to any output files
            for o in outputs.values():
                for val in o.values():
                    if isinstance(val, list):
                        files += [f for f in val if isinstance(f, dict) and f.get("filename") and f.get("type") == "output"]
        for f in files:
            aid = self.assets.new_id(job["shot_key"], job["role"])
            meta = {"created": now(), "job_id": job["id"], "seed": job["params"]["seed"], "prompt": job["params"]["prompt"],
                    "width": job["params"]["width"], "height": job["params"]["height"],
                    "duration": job["params"].get('duration'),
                    "workflow_file": job["workflow_file"], "workflow_sha256": job["workflow_sha256"],
                    "inputs": job.get("inputs"), "comfy": {"prompt_id": job["prompt_id"], **f}}
            revisions = {s.get("location_revision") for s in (job.get("inputs") or {}).values() if s.get("location_revision")}
            meta["location_revision"] = next(iter(revisions)) if len(revisions) == 1 else None
            meta["library_compatibility"] = "unverified; user shot approval does not accept atlas geometry"
            dest = self.assets.write(job["shot_key"], job["role"], aid, f["filename"], meta)
            await self.comfy.download(f["filename"], f.get("subfolder", ""), f.get("type", "output"), dest)
            self.assets.update_meta(aid, sha256=self.references.digest(dest))
            if dest.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                await asyncio.to_thread(make_thumb, dest, dest.parent / f"{aid}.thumb.jpg")
            job["assets"].append(aid)
        job.update(status="done", finished=now(), progress=100)
        if not files:
            job.update(status="error", error="Finished without output files")

    # ------------------------------------------------------------------ approve / archive
    def import_environment(self, number: int, role: str, body: dict) -> dict:
        if role not in ('env_first', 'env_last'):
            raise BlockedError('Only environment roles can use the environment import endpoint')
        return self.import_image(number, role, body)

    def import_image(self, number: int, role: str, body: dict) -> dict:
        if role not in ('env_first', 'env_last', 'first', 'last'):
            raise BlockedError('Only environment and first/last frame stages can import images')
        sw = self.library.get(number)
        if body.get("reference_id"):
            ref = self.references.get(body["reference_id"])
            allowed = ('location', 'environment') if role.startswith('env_') else ('location', 'environment', 'frame')
            if not ref['selectable'] or ref['kind'] not in allowed:
                raise BlockedError('Select a usable scene image from the matching library')
            src = Path(ref["path"])
        else:
            src = self.references.local(body.get("path"))
            if src is None or not src.is_file() or not src.is_relative_to(self.references.root / "reference_images"):
                raise BlockedError("Import a real agent image from the project's reference_images folder")
            if body.get("origin") not in ("agent_generated", "provided_reference"):
                raise BlockedError("Specify agent_generated or provided_reference origin")
            if body.get("origin") == "agent_generated" and (not body.get("agent") or not body.get("assessment_path")):
                raise BlockedError("Agent-generated environments need the agent name and visual assessment path")
            ref = {"id": None, "sha256": self.references.digest(src), "location_revision": body.get("location_revision")}
        return self._store_import(sw, role, src, ref, body)

    def import_uploaded_image(self, number: int, role: str, filename: str, content: bytes) -> dict:
        if role not in ('env_first', 'env_last', 'first', 'last'):
            raise BlockedError('Only image stages can import images')
        from store import IMAGE_EXT
        from tempfile import TemporaryDirectory
        filename = Path(filename.replace('\\', '/')).name
        if Path(filename).suffix.lower() not in IMAGE_EXT:
            raise BlockedError('Choose a PNG, JPEG or WebP image')
        sw = self.library.get(number)
        with TemporaryDirectory(prefix='director_import_') as folder:
            src = Path(folder) / filename
            src.write_bytes(content)
            ref = {'id': None, 'sha256': self.references.digest(src), 'location_revision': None, 'source_path': None}
            return self._store_import(sw, role, src, ref, {'origin': 'provided_reference'})

    def _store_import(self, sw, role, src, ref, body):
        from PIL import Image
        try:
            with Image.open(src) as image:
                image.verify()
            with Image.open(src) as image:
                image.load()
                width, height = image.size
        except (OSError, ValueError, SyntaxError) as error:
            raise BlockedError('The selected file is not a valid, readable image') from error
        aid = self.assets.new_id(sw.key, role)
        meta = {"created": now(), "origin": body.get("origin", ref.get("origin", "provided_reference")), "agent": body.get("agent", ref.get("agent")),
                "assessment_path": body.get("assessment_path", ref.get("assessment_path")), "prompt": body.get("prompt"), "seed": None,
                "width": width, "height": height, "workflow_file": sw.file, "workflow_sha256": sw.sha256,
                "location_revision": ref.get("location_revision"), "sha256": ref["sha256"],
                "inputs": {"imported environment" if role.startswith("env_") else "imported frame": {"library_id": ref["id"], "path": ref.get("source_path", str(src)), "filename": src.name, "sha256": ref["sha256"]}},
                "library_compatibility": "Agent review and user approval are distinct; atlas acceptance is separate"}
        dest = self.assets.write(sw.key, role, aid, src.name, meta)
        shutil.copy2(src, dest)
        make_thumb(dest, dest.parent / f"{aid}.thumb.jpg")
        return {"asset": aid, "approved": False, "path": str(dest)}

    def approve(self, asset_id: str) -> dict:
        area, media, _ = self.assets.find(asset_id)
        if area != "candidates":
            raise BlockedError("Restore the asset from the archive before approving it")
        shot_key, role = self.assets.parse(asset_id)
        nn = shot_key.split("_")[1]
        meta = json.loads((media.parent / f"{asset_id}.json").read_text(encoding="utf-8"))
        if role == "video":
            dest = Path(self.cfg["approved_video_dir"]) / f"{shot_key}_{asset_id.split('__')[-1]}{media.suffix}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                import shutil
                shutil.copy2(media, dest)
            superseded = None
        else:
            dest = self.cfg.target_for(role, nn)
            superseded = safe_copy(media, dest)
        side = {"approved_by": "user (Director app)", "approved_at": now(), "asset_id": asset_id,
                "source_candidate": str(media), **{k: meta.get(k) for k in
                ("workflow_file", "workflow_sha256", "prompt", "seed", "width", "height", "duration", "inputs", "comfy", "created", "location_revision", "library_compatibility")}}
        dest.with_name(dest.name + ".director.json").write_text(json.dumps(side, indent=1, ensure_ascii=False), encoding="utf-8")
        appr = self.state.approved(shot_key, role)
        appr["current"] = asset_id
        appr["history"].append({"id": asset_id, "path": str(dest), "at": now(),
                                "superseded": str(superseded) if superseded else None})
        self.state.save()
        self.assets.update_meta(asset_id, approved_at=side["approved_at"], approved_path=str(dest))
        return {"asset": asset_id, "path": str(dest), "superseded": str(superseded) if superseded else None}

    def archive(self, asset_id: str) -> dict:
        shot_key, role = self.assets.parse(asset_id)
        meta = self.assets.move(asset_id, "archive")
        appr = self.state.approved(shot_key, role)
        if appr["current"] == asset_id:
            appr["current"] = None
            self.state.save()
        return meta

    def restore(self, asset_id: str) -> dict:
        return self.assets.move(asset_id, "candidates")
