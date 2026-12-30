"""Director app server.

Run:  python server/main.py [--no-browser]   (config: director_app/config.json or env DIRECTOR_CONFIG)
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import sys
import tempfile
import webbrowser
from contextlib import asynccontextmanager
from contextvars import ContextVar
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402
from fastapi import Body, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse  # noqa: E402
from starlette.background import BackgroundTask  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi import Request
from urllib.parse import urlsplit

from comfy import ComfyError  # noqa: E402
from config import APP_DIR, load_config  # noqa: E402
from converter import ConverterError  # noqa: E402
from director import Director  # noqa: E402
import helpers  # noqa: E402
import usage_log  # noqa: E402
import quality  # noqa: E402
import prompting  # noqa: E402
from assistant import PROVIDERS, Assistant, AssistantError  # noqa: E402
from images import ImageShelf  # noqa: E402
from assets import AssetStudio  # noqa: E402
from pipeline import MAX_IMAGE_REFERENCES, ROLES as JOBS, VIDEO_ROLES, Pipeline, recommend  # noqa: E402
from setups import ShotSetups  # noqa: E402
from store import JsonFile, VIDEO_EXT  # noqa: E402
from access import LocalAccess  # noqa: E402
from plans import REVIEW_SCHEMA, VERIFY_SCHEMA, ShotPlans  # noqa: E402
from projects import FIRST_PROJECT, Projects, owner as job_owner  # noqa: E402
import language as language_module  # noqa: E402
import onboarding as onboarding_module  # noqa: E402
import story as story_module  # noqa: E402
import cinematography  # noqa: E402
import soundtrack  # noqa: E402
from story import StoryBoard  # noqa: E402
from drafts import Drafts  # noqa: E402
from reading_job import ReadingJob  # noqa: E402
from export_project import build_export  # noqa: E402
import takes as takes_module  # noqa: E402
from takes import TakeInbox  # noqa: E402
from loop import LoopError, TakeLoops  # noqa: E402
from workflows import ROLES, ROLE_LABELS, BlockedError, WorkflowLibrary  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

RESTART_EXIT_CODE = 75  # Must match the launchers. Uvicorn uses 3 for startup failures.
CFG = load_config(os.environ.get("DIRECTOR_CONFIG"))
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    host, port = CFG["host"], CFG["port"]
    address = f"[{host}]" if ":" in host else host
    url = f"http://{address}:{port}/"
    try:
        listener = socket.create_server((host, port), family=socket.AF_INET6 if ":" in host else socket.AF_INET)
    except OSError as error:
        print(f"Director could not start on {url} ({error}). If Director is already running, open {url}", file=sys.stderr)
        raise SystemExit(1) from None

language_module.recover_translation(Path(CFG["data_dir"]))
ACCESS = LocalAccess(Path(CFG["data_dir"]))
Path(CFG["assets_dir"]).mkdir(parents=True, exist_ok=True)
DIRECTOR = Director(CFG)
ASSISTANT = Assistant(CFG)
# The project Director was first set up for becomes the first entry of the project list.
PROJECTS = Projects(CFG, Path(CFG["data_dir"]), {
    "id": FIRST_PROJECT, "name": CFG.get("project_name") or "First project",
    "root": Path(CFG["project_root"]).as_posix(),
    "blurb": CFG.get("project_blurb") or f'the film "{CFG.get("project_name") or "First project"}"',
    "look": CFG.get("project_look") or "a photorealistic film",
    "data_dir": Path(CFG["data_dir"]).as_posix(), "output_prefix": "Director", "inbox_roots": None,
    "inbox_exclude": list(CFG.get("inbox_exclude") or []), "approved_video_dir": CFG["approved_video_dir"],
    "aliases": {name: list(words) for name, words in takes_module.ALIASES.items()},
    "workflows": {}, "shot_source": CFG.get("shot_source", "sequence")})


class Workspace:
    """Everything that belongs to one project: its takes, images, shot plans, assets and workflows."""

    def __init__(self, project: dict):
        self.project = project
        self.cfg = cfg = PROJECTS.cfg_for(project)
        data = Path(cfg["data_dir"])
        data.mkdir(parents=True, exist_ok=True)
        Path(cfg["take_reviews_dir"]).mkdir(parents=True, exist_ok=True)
        self.inbox = TakeInbox(cfg, data)
        self.inbox.recovered_owner = PROJECTS.recovered_owner
        self.configure_shot_source()
        self.shelf = ImageShelf(cfg, data)
        self.plans = ShotPlans(cfg, self.inbox, self.shelf)
        self.plans.dir.mkdir(parents=True, exist_ok=True)
        self.studio = AssetStudio(cfg, self.inbox, self.plans, self.shelf, DIRECTOR)
        self.pipeline = Pipeline(cfg, DIRECTOR.comfy, project.get("workflows"), project.get("image_output"))
        self.studio.pipeline = self.pipeline
        self.story = StoryBoard(cfg, self.inbox)
        self.drafts = Drafts(data / "drafts.sqlite3")
        self.reading_job = ReadingJob(self.drafts)
        self.export_lock = asyncio.Lock()
        self.downloads = {}
        self.setups = ShotSetups(self.plans)
        self.queue_lock = asyncio.Lock()
        self.queue_operations = JsonFile(data / "queue-operations.json", {})
        self.loops = TakeLoops(cfg, self.inbox, self.plans, self.setups, self.shelf, self.pipeline, DIRECTOR, ASSISTANT,
                               english=lambda text, provider: _english(text, "a video generation model", provider),
                               guidance=lambda family: _loop_guidance(cfg, family))

    def configure_shot_source(self):
        self.inbox.workflow_source = (WorkflowLibrary(self.cfg, DIRECTOR.comfy.object_info)
                                      if self.project.get("shot_source") == "workflows" else None)


_WORKSPACES: dict[str, Workspace] = {}
_REQUEST_PROJECT = ContextVar("director_request_project", default=None)


def workspace(project_id: str | None = None) -> Workspace | None:
    """The current project's workspace, or the one a job was queued from."""
    if project_id is None and (bound := _REQUEST_PROJECT.get()) is not None:
        return bound
    project = PROJECTS.get(project_id)
    if (project_id and project["id"] != project_id) or project.get("shared_root_with"):
        return None
    if project["id"] not in _WORKSPACES:
        _WORKSPACES[project["id"]] = Workspace(project)
    return _WORKSPACES[project["id"]]


class _Current:
    """Stands for one part of whichever project is open, so the routes below need not care which it is."""

    def __init__(self, part: str):
        self._part = part

    def __getattr__(self, name):
        return getattr(getattr(workspace(), self._part), name)


INBOX, SHELF, PLANS, STUDIO = _Current("inbox"), _Current("shelf"), _Current("plans"), _Current("studio")
STORY = _Current("story")
LANGUAGE = language_module.LanguageDesk(Path(CFG["data_dir"]), ASSISTANT, PROJECTS, workspace)


class _SetupContext:
    """What the guided setup may use."""
    cfg, assistant, director, projects, language = CFG, ASSISTANT, DIRECTOR, PROJECTS, LANGUAGE
    config_path, port = CFG["_path"], CFG["port"]
    bridge_token = ACCESS.bridge

    @staticmethod
    def workspace():
        return workspace()


ONBOARD = onboarding_module.Onboarding(_SetupContext)
DIRECTOR.workspace_for = workspace


@asynccontextmanager
async def lifespan(_app):
    await DIRECTOR.start()
    await INBOX.start()
    pending = ONBOARD.state.get("language_pending")
    if ONBOARD.finished() and pending and ONBOARD.state["assistant"].get("provider"):
        ONBOARD.state["language_pending"] = None   # the language chosen during the setup: translate everything now
        ONBOARD.save()
        await LANGUAGE.switch(pending, ONBOARD.state["assistant"]["provider"])
    yield
    for current in list(_WORKSPACES.values()):
        await current.inbox.stop()
    await DIRECTOR.stop()


app = FastAPI(title="Director", lifespan=lifespan)
_comfy_origin = '{0.scheme}://{0.netloc}'.format(urlsplit(CFG['comfy_url']))
_bridge_origins = [_comfy_origin, _comfy_origin.replace('127.0.0.1', 'localhost')]
app.add_middleware(CORSMiddleware, allow_origins=_bridge_origins,
                    allow_methods=["POST"], allow_headers=["Content-Type", "X-Director-Bridge"])


@app.middleware("http")
async def project_scope(request: Request, call_next):
    path = request.url.path
    if path.startswith(("/static/", "/api/native-client/")):
        return await call_next(request)
    if path.startswith(("/api/", "/plans/", "/reviews/")):
        if not ACCESS.matches(request.cookies.get("director_session"), ACCESS.session):
            return JSONResponse({"detail": "Open Director to start a local session."}, status_code=401)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            own_origin = f"{request.url.scheme}://{request.url.netloc}"
            if request.headers.get("X-Director-Request") != "1" or (origin is not None and origin != own_origin):
                return JSONResponse({"detail": "This request must come from the local Director session."}, status_code=403)
    if path.startswith("/api/onboarding"):
        return await call_next(request)
    project_id = request.query_params.get("project")
    current = workspace(project_id)
    if current is None:
        return JSONResponse({"detail": "That project is no longer available. Open Director again to choose a project."},
                            status_code=404)
    legacy = (path == "/api/archive" or path.startswith(("/api/shots", "/api/library"))
              or re.fullmatch(r"/api/assets/[^/]+/(approve|archive|restore)", path))
    if legacy and current.project["id"] != FIRST_PROJECT:
        return JSONResponse({"detail": "This endpoint belongs to the original project. Use the project's Studio endpoints."},
                            status_code=404)
    token = _REQUEST_PROJECT.set(current)
    try:
        route = next((r for r in request.app.routes if getattr(r, "path_regex", None)
                      and request.method in (getattr(r, "methods", None) or {request.method})
                      and r.path_regex.fullmatch(path)), None)
        with usage_log.scope(current.project["id"], getattr(route, "name", "other")):
            return await call_next(request)
    finally:
        _REQUEST_PROJECT.reset(token)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


def _err(e: Exception, code=400):
    raise HTTPException(status_code=code, detail=str(e))


def _role(role: str):
    if role not in ROLES:
        _err(ValueError(f"Unknown item {role}"), 404)


@app.get("/api/status")
async def status():
    q = DIRECTOR.last_queue
    return {
        "comfy_online": DIRECTOR.comfy.online, "comfy_url": CFG["comfy_url"],
        "object_info": DIRECTOR.comfy._object_info is not None,
        "native_client": DIRECTOR.bridge.status(),
        "comfy_queue": {"running": len(q["queue_running"]), "pending": len(q["queue_pending"])} if q else None,
        "workflows_dir": CFG["workflows_dir"], "workflow_errors": DIRECTOR.library.errors,
        "assets_dir": CFG["assets_dir"], "approved_video_dir": CFG["approved_video_dir"],
        "resolution_presets": CFG["resolution_presets"], "alignment": CFG["alignment"],
    }


# ---------------------------------------------------------------------- working language
@app.get("/api/language")
async def language_state():
    import asyncio
    return await asyncio.to_thread(LANGUAGE.state)


@app.get("/api/language/texts")
async def language_texts():
    """The interface in the working language: what the page looks its wording up in."""
    return LANGUAGE.texts()


@app.post("/api/language/switch")
async def language_switch(body: dict = Body(...)):
    """Translate the whole app into another language with the chosen assistant: interface and every project's content."""
    provider = body.get("provider")
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    if any(job.get("status") in ("awaiting_client", "client_submitting", "queued", "running") for job in DIRECTOR.jobs.data):
        _err(ValueError("Images or takes are still being generated. Wait for the queue to finish, then switch language."), 409)
    try:
        await INBOX.stop()   # nothing else may write the project files while they are being rewritten
        return await LANGUAGE.switch(str(body.get("code")), provider)
    except ValueError as e:
        await INBOX.start()
        _err(e, 409)


@app.post("/api/language/finish")
async def language_finish():
    """The page calls this when it has seen the end of a switch: the take scanner starts again."""
    job = LANGUAGE.job
    if job and job["state"] == "running":
        _err(ValueError("The switch is still running"), 409)
    await INBOX.stop()
    await INBOX.start()
    return LANGUAGE.state()


async def _english(text, what: str, provider=None):
    """A prompt in the director's language becomes English on its way to a generation model."""
    import asyncio
    if not isinstance(text, str) or not text.strip() or LANGUAGE.saved["code"] == "en":
        return text
    try:
        return await asyncio.to_thread(LANGUAGE.for_model, text, what, provider if provider in PROVIDERS else None)
    except (AssistantError, ValueError) as e:
        raise BlockedError(f"The prompt could not be turned into English for the model: {e}") from e


# ---------------------------------------------------------------------- projects, ComfyUI and workflow health
TEMPLATE_LABELS = {role: JOBS[role]["label"] for role in VIDEO_ROLES}
_seen = {"online": None}


def _comfy_state() -> dict:
    client = DIRECTOR.bridge.status()
    queue = DIRECTOR.last_queue
    if not DIRECTOR.comfy.online:
        state, text = "offline", "ComfyUI is not running"
        fix = "Start ComfyUI. Director connects by itself within a few seconds."
    elif not client["connected"]:
        state, text = "window", "ComfyUI is running, but its window is not connected to Director"
        fix = ("Open the ComfyUI window and keep it open; Director sends every job through it. If it stays "
               "disconnected for more than a minute, restart ComfyUI once so the Director bridge loads.")
    else:
        state, text, fix = "ready", "ComfyUI is connected", ""
    return {"state": state, "text": text, "fix": fix, "url": CFG["comfy_url"],
            "nodes_known": DIRECTOR.comfy._object_info is not None,
            "queue": {"running": len(queue["queue_running"]), "pending": len(queue["queue_pending"])} if queue else None}


def _project_card(project: dict) -> dict:
    return {key: project.get(key) for key in ("id", "name", "root", "blurb", "look", "output_prefix",
                                               "unassigned_output_roots", "shot_source", "shared_root_with")}


async def _health() -> dict:
    import asyncio
    if DIRECTOR.comfy.online and not _seen["online"]:
        await DIRECTOR.comfy.refresh_object_info()  # ComfyUI (re)started: nodes and models may have changed
    _seen["online"] = DIRECTOR.comfy.online
    current = workspace()
    reports = await asyncio.to_thread(current.pipeline.health)
    return {"comfy": _comfy_state(), "workflows": reports, "project": _project_card(current.project),
            "projects": [_project_card(p) for p in PROJECTS.list()]}


@app.get("/api/health")
async def health():
    """Small and cheap: the top bar asks for it every few seconds."""
    data = await _health()
    data["workflows"] = [{"role": r["role"], "label": r["label"], "file": r["file"], "status": r["status"],
                          "problems": len(r["problems"])} for r in data["workflows"]]
    return data


async def _setup() -> dict:
    import asyncio
    data = await _health()
    current = workspace()

    def files():
        return [{"file": name, "kind": current.pipeline.kind_of(name), "family": current.pipeline.family_of(name)}
                for name in current.pipeline.files()]

    data["files"] = await asyncio.to_thread(files)
    data["fits"] = await asyncio.to_thread(lambda: {role: current.pipeline.fitting(role) for role in JOBS})
    data["jobs"] = {role: spec["kind"] for role, spec in JOBS.items()}
    data["assistants"] = await asyncio.to_thread(ASSISTANT.providers)
    data["assistant_settings"] = {provider: ASSISTANT.settings(provider) for provider in PROVIDERS}
    cfg = current.cfg
    data["folders"] = {"Project folder": cfg["project_root"], "Asset library": f"{cfg['project_root']}/reference_images",
                       "Shot plans": str(current.plans.dir), "Approved takes": cfg["approved_video_dir"],
                       "ComfyUI workflows": cfg["workflows_dir"], "ComfyUI output": cfg["comfy_output_dir"]}
    return data


@app.get("/api/setup")
async def setup():
    return await _setup()


@app.post("/api/setup/assistants/{provider}")
async def setup_assistant(provider: str, body: dict = Body(...)):
    try:
        return ASSISTANT.save_settings(CFG.path, provider, body.get("model"), body.get("reasoning_effort"))
    except ValueError as e:
        _err(e)
    except OSError as e:
        _err(e, 409)


@app.post("/api/setup/check")
async def setup_check():
    """Ask ComfyUI again which nodes and models it has, and read the workflow files again."""
    await DIRECTOR.comfy.ping()
    await DIRECTOR.comfy.refresh_object_info()
    workspace().pipeline._cache.clear()
    return await _setup()


@app.post("/api/setup/bridge")
async def setup_bridge():
    try:
        return await ONBOARD.action("install_bridge", {})
    except (ValueError, OSError) as e:
        _err(e, 409)


@app.get("/api/setup/unassigned-takes")
async def unassigned_takes():
    current = workspace()

    def collect():
        root = current.inbox.output
        allowed = set(current.project.get("unassigned_output_roots") or [])
        if not allowed or not root.is_dir():
            return []
        rows = []
        for folder in root.iterdir():
            if folder.name.casefold() not in allowed or not folder.is_dir():
                continue
            for path in folder.rglob("*"):
                if path.suffix.lower() not in VIDEO_EXT or not path.is_file():
                    continue
                relative = path.relative_to(root).as_posix()
                if PROJECTS.recovered_owner(relative) is None:
                    rows.append(relative)
        return sorted(rows, key=str.casefold)

    return {"files": await asyncio.to_thread(collect)}


@app.post("/api/setup/unassigned-takes")
async def recover_take(body: dict = Body(...)):
    current = workspace()
    root = current.inbox.output.resolve()
    rel = body.get("file")
    if not isinstance(rel, str):
        _err(ValueError("Choose a take to recover"), 422)
    path = (root / rel).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in VIDEO_EXT or not path.is_file():
        _err(ValueError("That take is no longer available"), 404)
    try:
        PROJECTS.recover_output(current.project, path.relative_to(root).as_posix())
    except (ValueError, OSError) as e:
        _err(e, 409)
    await asyncio.to_thread(current.inbox.scan)
    return {"ok": True}


@app.post("/api/setup/workflow")
async def setup_workflow(body: dict = Body(...)):
    role, name = body.get("role"), body.get("file") or None
    current = workspace()
    if role not in JOBS:
        _err(ValueError("Unknown job"), 404)
    if role == "image" and "output" in body:
        report = await asyncio.to_thread(current.pipeline.check, role)
        if body.get("output") not in {option["id"] for option in report.get("output_options", [])}:
            _err(ValueError("That image output is no longer available"), 409)
        current.pipeline.image_output = body["output"]
        PROJECTS.update(current.project["id"], image_output=body["output"])
        return await _setup()
    if name and name not in current.pipeline.files():
        _err(ValueError("That workflow file is not in ComfyUI's workflows folder"), 404)
    chosen = dict(current.project.get("workflows") or {})
    if name:
        chosen[role] = name
    else:
        chosen.pop(role, None)
    PROJECTS.update(current.project["id"], workflows=chosen)
    if role == "image":
        current.pipeline.image_output = None
        current.project.pop("image_output", None)
        PROJECTS.file.save()
    current.pipeline.choices = dict(chosen)
    return await _setup()


async def _open_project(change):
    """Keep existing project tabs scoped to their own scanners."""
    result = change()
    registered = {p["id"] for p in PROJECTS.list() if not p.get("shared_root_with")}
    for project_id, other in list(_WORKSPACES.items()):
        if project_id in registered:
            other.inbox.exclude = takes_module.folder_list(PROJECTS.cfg_for(other.project)["inbox_exclude"])
        else:
            await other.inbox.stop()
            _WORKSPACES.pop(project_id, None)
    await workspace(PROJECTS.current()["id"]).inbox.start()
    return result


@app.get("/api/projects")
async def projects_list():
    return {"current": PROJECTS.current()["id"], "projects": [_project_card(p) for p in PROJECTS.list()]}


@app.post("/api/export")
async def project_export():
    """Prepare a ZIP on disk. A native download keeps large video archives out of browser memory."""
    current = workspace()
    if current.export_lock.locked():
        _err(ValueError("An export is already running for this project."), 409)
    async with current.export_lock:
        archive = tempfile.TemporaryFile(suffix=".zip")
        try:
            totals = await asyncio.to_thread(build_export, current, archive)
            size = archive.tell()
            archive.seek(0)
        except (OSError, ValueError, KeyError) as error:
            archive.close()
            _err(ValueError(f"Could not export this project. {error}"), 409)
        except BaseException:
            archive.close()
            raise
        token = secrets.token_urlsafe(24)
        current.downloads[token] = archive

        def expire():
            unused = current.downloads.pop(token, None)
            if unused:
                unused.close()

        asyncio.get_running_loop().call_later(600, expire)
        return {"download": f"/api/export/{token}", "bytes": size, **totals}


@app.get("/api/export/{token}")
async def project_download(token: str):
    current = workspace()
    archive = current.downloads.pop(token, None)
    if archive is None:
        _err(ValueError("This download expired. Export the project again."), 404)
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", current.project["id"])
    size = os.fstat(archive.fileno()).st_size
    return StreamingResponse(iter(lambda: archive.read(1024 * 1024), b""), media_type="application/zip",
                             background=BackgroundTask(archive.close),
                             headers={"Content-Disposition": f'attachment; filename="Director-{name}.zip"',
                                      "Content-Length": str(size), "Cache-Control": "no-store"})


@app.post("/api/projects")
async def projects_add(body: dict = Body(...)):
    try:
        project = await _open_project(lambda: PROJECTS.add(str(body.get("name") or ""), str(body.get("root") or ""),
                                                           str(body.get("blurb") or "")))
    except ValueError as e:
        _err(e)
    project["language"] = LANGUAGE.saved["code"]   # a new project is written in the working language from the start
    PROJECTS.file.save()
    return _project_card(project)


@app.post("/api/projects/switch")
async def projects_switch(body: dict = Body(...)):
    try:
        project = await _open_project(lambda: PROJECTS.switch(str(body.get("id"))))
    except KeyError:
        _err(ValueError("That project is no longer in the list"), 404)
    except ValueError as e:
        _err(e, 409)
    return _project_card(project)


@app.post("/api/projects/{project_id}")
async def projects_update(project_id: str, body: dict = Body(...)):
    if not any(p["id"] == project_id for p in PROJECTS.list()):
        _err(ValueError("That project is no longer in the list"), 404)
    if body.get("remove"):  # off the list only; nothing on disk is touched
        try:
            removed = await _open_project(lambda: PROJECTS.remove(project_id))
        except ValueError as e:
            _err(e, 409)
        _WORKSPACES.pop(project_id, None)
        return {"removed": removed["name"], "current": PROJECTS.current()["id"]}
    name = " ".join(str(body.get("name") or "").split())
    source = body.get("shot_source")
    if source is not None and source not in ("sequence", "workflows"):
        _err(ValueError("Choose Story sequence or Installed workflows"), 422)
    project = PROJECTS.update(project_id, name=name or None, blurb=str(body.get("blurb") or "").strip() or None,
                              look=str(body.get("look") or "").strip() or None, shot_source=source)
    _WORKSPACES.pop(project_id, None) if project_id != PROJECTS.current()["id"] else None
    current = _WORKSPACES.get(project_id)
    if current is not None:  # wording used in the assistant's requests
        current.cfg.update(project_name=project["name"], project_blurb=project["blurb"], project_look=project["look"])
        current.studio.look = project["look"]
        if source is not None:
            current.configure_shot_source()
    return _project_card(project)


@app.get("/api/shots")
async def shots():
    try:
        return {"shots": DIRECTOR.shots(), "errors": DIRECTOR.library.errors}
    except ComfyError as e:
        return {"shots": [], "errors": [str(e)]}


@app.post('/api/native-client/{action}')
async def native_client(action: str, request: Request, body: dict = Body(...)):
    if request.headers.get('origin') not in _bridge_origins:
        _err(ValueError('Native bridge accepts only the configured ComfyUI frontend'), 403)
    if not ACCESS.matches(request.headers.get("X-Director-Bridge"), ACCESS.bridge):
        _err(ValueError("Install the paired Director bridge from Setup"), 403)
    try:
        if action == 'heartbeat':
            return DIRECTOR.bridge.heartbeat(body.get('client_id'), body.get('authenticated'))
        if action == 'claim':
            return {'request': await DIRECTOR.claim_native_job(body.get('client_id'))}
        if action == 'receipt':
            job = await DIRECTOR.native_receipt(body.get('job_id'), body)
            return {"status": job["status"]}
        if action == 'progress':
            pid = body.get('prompt_id')
            if body.get('client_id') != DIRECTOR.bridge.selected:
                _err(ValueError('Progress must come from the selected ComfyUI client'), 403)
            if any(j.get('prompt_id') == pid and j.get('client_id') == body.get('client_id') for j in DIRECTOR.jobs.data):
                value, maximum = body.get('value'), body.get('max')
                if isinstance(value, (int, float)) and isinstance(maximum, (int, float)) and maximum > 0:
                    DIRECTOR.comfy.progress[pid] = {'value': max(0, min(value, maximum)), 'max': maximum, 'node': body.get('node')}
            return {'ok': True}
        _err(ValueError('Unknown native-client operation'), 404)
    except ComfyError as e:
        _err(e, 409)


@app.get("/api/library")
async def shared_library():
    return DIRECTOR.references.snapshot()


@app.get("/api/library/{reference_id}/image")
async def library_image(reference_id: str):
    try:
        ref = DIRECTOR.references.get(reference_id)
        if not ref["exists"]:
            _err(ValueError("Reference image is missing"), 404)
        return FileResponse(ref["path"])
    except BlockedError as e:
        _err(e, 404)


@app.post("/api/shots/{number}/items/{role}/generate")
async def generate(number: int, role: str, body: dict | None = Body(default=None)):
    _role(role)
    try:
        job = await DIRECTOR.generate(number, role, (body or {}).get("overrides"))
        return {"job": job}
    except KeyError as e:
        _err(e, 404)
    except (BlockedError, ConverterError, ComfyError) as e:
        _err(e, 409)


@app.get("/api/shots/{number}/items/{role}/preview")
async def preview(number: int, role: str):
    _role(role)
    try:
        return await DIRECTOR.preview(number, role)
    except KeyError as e:
        _err(e, 404)


@app.post("/api/shots/{number}/environments/{role}/import")
async def import_environment(number: int, role: str, body: dict = Body(...)):
    try:
        return DIRECTOR.import_environment(number, role, body)
    except KeyError as e:
        _err(e, 404)
    except (BlockedError, OSError, ValueError) as e:
        _err(e, 409)


@app.put("/api/shots/{number}/items/{role}/settings")
async def put_item_settings(number: int, role: str, body: dict = Body(...)):
    _role(role)
    try:
        sw = DIRECTOR.library.get(number)
        DIRECTOR.update_item_settings(sw.key, role, body)
        return DIRECTOR.item_settings(sw, role)
    except KeyError as e:
        _err(e, 404)
    except ValueError as e:
        _err(e)
    except BlockedError as e:
        _err(e, 409)


@app.post('/api/shots/{number}/items/{role}/import')
async def import_image(number: int, role: str, body: dict = Body(...)):
    _role(role)
    try:
        return DIRECTOR.import_image(number, role, body)
    except KeyError as e:
        _err(e, 404)
    except (BlockedError, OSError, ValueError) as e:
        _err(e, 409)


@app.post('/api/shots/{number}/items/{role}/upload')
async def upload_image(number: int, role: str, request: Request, filename: str):
    _role(role)
    if role == 'video':
        _err(ValueError('Choose an image stage'), 409)
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 30 * 1024 * 1024:
            _err(ValueError('Image exceeds the 30 MB upload limit'), 413)
    try:
        return DIRECTOR.import_uploaded_image(number, role, filename, bytes(content))
    except KeyError as e:
        _err(e, 404)
    except (BlockedError, OSError, ValueError) as e:
        _err(e, 409)


@app.delete("/api/shots/{number}/items/{role}/settings")
async def reset_item_settings(number: int, role: str):
    _role(role)
    sw = DIRECTOR.library.get(number)
    DIRECTOR.reset_item_settings(sw.key, role)
    return DIRECTOR.item_settings(sw, role)


@app.put("/api/shots/{number}/settings")
async def put_shot_settings(number: int, body: dict = Body(...)):
    try:
        sw = DIRECTOR.library.get(number)
    except KeyError as e:
        _err(e, 404)
    DIRECTOR.update_shot_settings(sw, body)
    return {"ok": True}


@app.post("/api/assets/{asset_id}/approve")
async def approve(asset_id: str):
    try:
        return DIRECTOR.approve(asset_id)
    except KeyError as e:
        _err(e, 404)
    except (BlockedError, OSError) as e:
        _err(e, 409)


@app.post("/api/assets/{asset_id}/archive")
async def archive(asset_id: str):
    try:
        return DIRECTOR.archive(asset_id)
    except KeyError as e:
        _err(e, 404)


@app.post("/api/assets/{asset_id}/restore")
async def restore(asset_id: str):
    try:
        return DIRECTOR.restore(asset_id)
    except KeyError as e:
        _err(e, 404)


@app.get("/api/archive")
async def archived():
    return {"assets": DIRECTOR.assets.list("archive")}


@app.get("/api/jobs")
async def jobs():
    project_id = workspace().project["id"]
    own = [job for job in DIRECTOR.jobs.data if job_owner(job) == project_id]
    return {"jobs": [{k: v for k, v in job.items() if k != "native"} for job in reversed(own[-200:])],
            "comfy_online": DIRECTOR.comfy.online}


@app.post("/api/jobs/{job_id}/cancel")
async def cancel(job_id: str):
    try:
        job = await DIRECTOR.cancel(job_id, workspace().project["id"])
        return {k: v for k, v in job.items() if k != "native"}
    except KeyError as e:
        _err(e, 404)
    except Exception as e:
        _err(e, 409)


@app.post("/api/jobs/clear")
async def clear():
    await DIRECTOR.clear_finished(workspace().project["id"])
    return {"ok": True}


# ---------------------------------------------------------------------- take inbox
@app.get("/api/takes")
async def takes():
    return INBOX.listing()


@app.post("/api/takes/scan")
async def takes_scan():
    import asyncio
    found = await asyncio.to_thread(INBOX.scan)
    asyncio.create_task(INBOX.analyse_pending())
    return {"found": found}


@app.post("/api/takes/assign")
async def takes_assign(body: dict = Body(...)):
    try:
        return {"moved": INBOX.assign(body.get("takes") or [], body.get("shot_id") or None)}
    except KeyError:
        _err(ValueError("That take or shot no longer exists"), 404)


@app.post("/api/takes/hide")
async def takes_hide(body: dict = Body(...)):
    try:
        return {"changed": INBOX.hide(body.get("takes") or [], bool(body.get("hidden", True)))}
    except KeyError:
        _err(ValueError("That take no longer exists"), 404)


@app.post("/api/sequence")
async def sequence_add(body: dict = Body(...)):
    if not body.get("takes") and not STORY.may_add_shots():
        _err(ValueError("Shots come from the story. Open Story, have the idea and the shot split challenged, "
                        "then create the shots from there."), 409)
    try:
        shot = INBOX.add_shot(body.get("name"), body.get("note") or "")
        if body.get("takes"):
            INBOX.assign(body["takes"], shot["id"])
        return shot
    except KeyError:
        _err(ValueError("That take no longer exists"), 404)
    except ValueError as e:
        _err(e)


@app.post("/api/sequence/order")
async def sequence_order(body: dict = Body(...)):
    try:
        return {"sequence": INBOX.reorder(body.get("ids") or [])}
    except ValueError as e:
        _err(e)


# Declared before /api/sequence/{shot_id} so that "queue" is not read as a shot id.
def _count(value) -> int:
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", str(value)) or len(str(value)) > 2:
        _err(ValueError("Number of takes must be a whole number from 1 to 30"), 422)
    count = int(value)
    if not 1 <= count <= 30:
        _err(ValueError("Queue between 1 and 30 takes per shot"), 422)
    return count


def _operation(current, kind: str, body: dict):
    requested = body.get("operation_id")
    if requested is not None and (not isinstance(requested, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,100}", requested)):
        _err(ValueError("Invalid queue operation ID"), 422)
    key = f"{kind}:{requested or secrets.token_hex(16)}"
    payload = {k: v for k, v in body.items() if k != "operation_id"}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    operations = current.queue_operations
    if key not in operations.data:
        operations.data[key] = {"fingerprint": fingerprint}
        operations.save()
    record = operations.data[key]
    if record["fingerprint"] != fingerprint:
        _err(ValueError("This operation ID belongs to an earlier queue request"), 409)
    return key, record


def _operation_jobs(current, key: str) -> list:
    return [job for job in DIRECTOR.jobs.data if job_owner(job) == current.project["id"] and job.get("operation_key") == key]


@app.post("/api/sequence/queue")
async def sequence_queue(body: dict = Body(...)):
    """Queue takes for several shots at once, each with its own saved workflow, prompt and images. The jobs go
    onto ComfyUI's queue one after another and run there while the director carries on."""
    current = workspace()
    items = body.get("shots")
    if not isinstance(items, list) or not items or any(
        not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"] for item in items
    ):
        _err(ValueError("Choose one or more valid shots to queue"), 422)
    if len({item["id"] for item in items}) != len(items):
        _err(ValueError("Choose each shot only once"), 422)
    for item in items:
        if item.get("count") is not None:
            _count(item["count"])
    async with current.queue_lock:
        key, record = _operation(current, "sequence", body)
        if "result" in record:
            return record["result"]
        if "entries" not in record:
            entries = []
            for item in items:
                shot_id = item["id"]
                try:
                    shot = current.inbox.sequence_shot(shot_id)
                except KeyError:
                    entries.append({"shot": shot_id, "why": "This shot is no longer in the sequence"})
                    continue
                saved = current.setups.load(shot_id)
                if not saved or not saved.get("prompt"):
                    entries.append({"shot": shot["name"], "why": "This shot has no saved setup"})
                    continue
                if saved.get("base") in ("wf:video_seedance", "wf:video_seedance_first_last"):
                    entries.append({"shot": shot["name"], "why": "Queue each paid Seedance take in Generate with confirmation."})
                    continue
                count = _count(item["count"] if item.get("count") is not None else saved.get("count", 8))
                entries.append({"shot": shot["name"], "request": {
                    **saved, "shot_id": shot_id, "count": count, "_operation_key": f"{key}:{shot_id}"}})
            record["entries"] = entries
            current.queue_operations.save()
        queued, skipped = [], []
        for entry in record["entries"]:
            if "why" in entry:
                skipped.append(entry)
                continue
            name, request = entry["shot"], dict(entry["request"])
            if jobs := _operation_jobs(current, request["_operation_key"]):
                queued.append({"shot": name, "takes": len(jobs)})
                continue
            try:
                request["prompt"] = await _english(request["prompt"], "a video generation model", body.get("provider"))
                jobs = await DIRECTOR.queue_takes(current.inbox, current.shelf, request, current.pipeline)
                queued.append({"shot": name, "takes": len(jobs)})
            except (BlockedError, ComfyError, KeyError, ValueError, OSError) as e:
                skipped.append({"shot": name, "why": str(e).strip("'\"")})
        record["result"] = {"queued": queued, "skipped": skipped, "takes": sum(row["takes"] for row in queued)}
        current.queue_operations.save()
        return record["result"]


@app.post("/api/sequence/{shot_id}")
async def sequence_update(shot_id: str, body: dict = Body(...)):
    try:
        if body.get("remove"):
            return {"freed": INBOX.remove_shot(shot_id)}
        shot = INBOX.update_shot(shot_id, body.get("name"), body.get("note"))
        STORY.renamed_in_sequence(shot_id, body.get("name"), body.get("note"))
        return shot
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)
    except ValueError as e:
        _err(e)


# ---------------------------------------------------------------------- story: idea, script, shot split
@app.get("/api/drafts")
async def form_drafts():
    return workspace().drafts.fields()


@app.post("/api/drafts")
def edit_draft(body: dict = Body(...)):
    try:
        workspace().drafts.edit(body)
        return {"ok": True}
    except ValueError as e:
        _err(e)


@app.get("/api/story/scripts")
async def script_history():
    return workspace().drafts.view()


@app.post("/api/story/scripts/{action}")
async def script_action(action: str, body: dict = Body(...)):
    current = workspace()
    number = body.get("version")
    try:
        if action == "review":
            return await current.drafts.generate(current.story, ASSISTANT, body, review=True)
        if action == "import":
            return current.drafts.import_script(current.story, body)
        if action == "select":
            return current.drafts.select(number)
        if action == "use":
            version = current.drafts.version(number)
            if current.drafts.busy or not version["selected"]:
                raise ValueError("Reopen the saved draft before applying it.")
            current.story.use_script(number, version["answer"]["script"], body.get("expected"),
                                     version["answer"].get("trailer_outline", ""), body.get("expected_outline", ""))
            return current.drafts.select(None)
        _err(ValueError("Unknown script action."), 404)
    except (ValueError, FileNotFoundError, AssistantError) as e:
        _err(e, 409)


@app.get("/api/story")
async def story_get():
    return STORY.load()


@app.get("/api/story/cinematography")
def story_cinematography():
    return cinematography.project_review(workspace(), list(DIRECTOR.jobs.data))


@app.post("/api/story")
async def story_save(body: dict = Body(...)):
    try:
        return STORY.save(body)
    except ValueError as e:
        _err(e, 409)


@app.get("/api/assistant/usage")
async def assistant_usage():
    project = workspace().project["id"]
    return {key: usage_log.summary(CFG["data_dir"], project, key) for key in ("stage", "run", "total")}


@app.get("/api/story/deep")
async def deep_status():
    return workspace().reading_job.status()


@app.post("/api/story/deep")
async def deep_control(body: dict = Body(...)):
    try:
        return workspace().reading_job.control(body.get("action"), body.get("id"))
    except ValueError as e:
        _err(e, 409)


@app.post("/api/story/challenge")
async def story_challenge(body: dict = Body(...)):
    """The mandatory challenge of the idea or of the shot split, by the chosen assistant with the planning-script skill."""
    import asyncio
    provider, stage = body.get("provider"), str(body.get("stage"))
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    current = workspace()
    run_id = usage_log.new_run()
    def run(kind, request, schema):
        with usage_log.scope(current.project["id"], kind, run_id):
            result = ASSISTANT.run(provider, request, [], schema, 900, **options)
        current.drafts.remember_story_request(kind, request, result)
        return {**result, "provider": PROVIDERS.get(result["provider"], result["provider"])}

    try:
        if stage == "deep":
            return await asyncio.to_thread(current.reading_job.execute, current.story, current.project["id"],
                                           ASSISTANT, provider, body)
        snapshot = current.story.challenge_story()
        options = {"profile": ASSISTANT.settings(provider)} if stage in ("review", "readings") else {}
        if stage == "readings":
            record, revision = await asyncio.to_thread(
                current.story.run_readings, run, body.get("stops"), body.get("repeat") is True, snapshot)
            return current.story.save_readings(record, revision)
        data, name, revision = await asyncio.to_thread(
            current.story.run_challenge, stage, run, body.get("stops"), snapshot)
        return current.story.add_round(stage, data, name, revision)
    except (ValueError, FileNotFoundError, AssistantError) as e:
        _err(e, 409)


@app.post("/api/story/finding")
async def story_finding(body: dict = Body(...)):
    try:
        return STORY.set_finding(str(body.get("id")), body.get("state"), body.get("note"))
    except KeyError:
        _err(ValueError("That point no longer exists"), 404)
    except ValueError as e:
        _err(e)


@app.post("/api/story/propose")
async def story_propose(body: dict = Body(...)):
    """Keep script attempts in the project archive, separate from the director's working script."""
    import asyncio
    provider, kind = body.get("provider"), str(body.get("kind"))
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    try:
        if kind == "script":
            current = workspace()
            return await current.drafts.generate(current.story, ASSISTANT, body)
        current = workspace()
        profile = ASSISTANT.settings(provider)
        run_id = usage_log.new_run()
        def run(stage, request, schema):
            with usage_log.scope(current.project["id"], stage, run_id):
                result = ASSISTANT.run(provider, request, [], schema, 1800 if stage == "split" else 900, profile=profile)
            current.drafts.remember_story_request(stage, request, result)
            return result
        result = await asyncio.to_thread(current.story.run_proposal, kind, str(body.get("instruction") or ""), run)
    except (ValueError, FileNotFoundError, AssistantError) as e:
        _err(e, 409)
    return {"kind": kind, "provider": PROVIDERS.get(result["provider"], result["provider"]), **result["data"]}


@app.post("/api/story/apply")
async def story_apply():
    try:
        return STORY.apply()
    except PermissionError as e:
        _err(ValueError(f"Not yet: {e}"), 409)
    except ValueError as e:
        _err(e)


@app.post("/api/story/rows/{row_id}/remove")
async def story_remove_row(row_id: str):
    try:
        return STORY.remove_row(row_id)
    except KeyError:
        _err(ValueError("That shot is no longer in the split"), 404)
    except ValueError as e:
        _err(e, 409)


@app.post("/api/story/shot/{shot_id}")
async def story_edit_shot(shot_id: str, body: dict = Body(...)):
    try:
        return STORY.edit_shot(shot_id, body)
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)
    except ValueError as e:
        _err(e)


# ---------------------------------------------------------------------- assets
def _gone(e):
    _err(ValueError(str(e).strip("'\"")), 404)


@app.get("/api/assets/library")
async def assets_library():
    return {"assets": STUDIO.catalog(), "work": STUDIO.library_work(), "client": DIRECTOR.bridge.status(),
            "reference_limit": MAX_IMAGE_REFERENCES, "engines": await asyncio.to_thread(workspace().studio.engines)}


@app.post("/api/assets/library/target")
async def assets_library_target(body: dict = Body(...)):
    try:
        return STUDIO.library_target(str(body.get("kind")), str(body.get("asset") or ""), str(body.get("variant") or ""),
                                     str(body.get("description") or ""), body.get("refs"))
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")))
    except BlockedError as e:
        _err(e, 409)


@app.post("/api/assets/library/generate")
async def assets_library_generate(body: dict = Body(...)):
    """The user's click on Generate in the Library: images for a new variant or a new asset, with the image model they picked."""
    try:
        if body.get("engine") == "seedream" and body.get("confirm_spend") is not True:
            raise BlockedError("Confirm the paid Seedream generation before queueing images.")
        target = "Seedream 5.5" if body.get("engine") == "seedream" else "an image generation model"
        prompt = await _english(body.get("prompt"), target, body.get("provider"))
        description = await _english(str(body.get("description") or ""), "an image generation model", body.get("provider"))
        return await STUDIO.generate_library(str(body.get("kind")), str(body.get("asset") or ""),
                                             str(body.get("variant") or ""), description,
                                             int(body.get("count") or 4), prompt, body.get("refs"), body.get("engine"))
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")))
    except (BlockedError, ComfyError, ValueError) as e:
        _err(e, 409)


@app.post("/api/assets/library/decide")
async def assets_library_decide(body: dict = Body(...)):
    try:
        return STUDIO.decide_library(str(body.get("target")), str(body.get("candidate")), bool(body.get("approve")))
    except KeyError as e:
        _gone(e)
    except OSError as e:
        _err(e, 409)


@app.post("/api/assets/write")
async def assets_write(body: dict = Body(...)):
    """Ask the chosen assistant to write an image prompt. The page shows it; nothing is generated or saved here."""
    import asyncio
    provider = body.get("provider")
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    try:
        if body.get("shot_id"):
            need = next((n for n in STUDIO.needs(body["shot_id"])["needs"] if n["id"] == body.get("need")), None)
            if need is None:
                raise KeyError("This shot no longer needs that asset")
            refs = STUDIO.reference_tokens(body.get("refs"), need["refs"])
            folder = PLANS.folder(body["shot_id"])
            plan_text = (folder / "plan.md").read_text(encoding="utf-8") if (folder / "plan.md").is_file() else ""
            if need["kind"] == "frame":   # a first or last frame is one side of a join: write it with the neighbours in view
                stitch, stitch_skill = _stitching(body["shot_id"])
                if stitch:
                    plan_text += "\n\n" + stitch + "\n\n" + "\n\n".join(f"### {e['file']}\n{e['text']}" for e in stitch_skill)
        else:
            need = STUDIO.library_target(str(body.get("kind")), str(body.get("asset") or ""),
                                         str(body.get("variant") or ""), str(body.get("description") or ""),
                                         body.get("refs"))
            refs = need["refs"]
            plan_text = ""
        files, captions = await asyncio.to_thread(STUDIO.write_material, refs, body.get("reference_roles"))
    except KeyError as e:
        _gone(e)
    except (BlockedError, FileNotFoundError) as e:
        _err(e, 409)
    guidance, cards = _image_guidance(body.get("engine")), _craft_cards("image", asset_kind=need["kind"])
    current = body.get("current") or need["prompt"]
    # The generic library view recipe treats every image as a picture of the same person.
    # With partial references, start from the user's brief unless they supplied or saved their own prompt.
    if (not body.get("shot_id") and need["kind"] == "character" and body.get("reference_roles")
            and current == need["default_prompt"]):
        current = body.get("description") or need["title"]
    request = STUDIO.write_request(need["title"], need["kind"], need["why"], str(current),
                                   captions, plan_text, str(body.get("instruction") or ""), guidance, cards)
    try:
        result = await asyncio.to_thread(ASSISTANT.run, provider, request, files, prompting.PROMPT_SCHEMA)
    except AssistantError as e:
        _err(e, 409)
    data = result["data"]
    return {"prompt": str(data.get("prompt") or "").strip(), "notes": data.get("notes") or [],
            "questions": data.get("questions") or [], "provider": result["provider"],
            "guidance": [entry["file"] for entry in guidance + cards]}


@app.get("/api/sequence/{shot_id}/assets")
async def shot_assets(shot_id: str):
    try:
        return {**STUDIO.needs(shot_id), "client": DIRECTOR.bridge.status(), "reference_limit": MAX_IMAGE_REFERENCES,
                "engines": await asyncio.to_thread(workspace().studio.engines)}
    except KeyError as e:
        _gone(e)


@app.post("/api/sequence/{shot_id}/assets/generate")
async def shot_assets_generate(shot_id: str, body: dict = Body(...)):
    """The user's click on Generate: queue images with the image model they picked, through their ComfyUI window."""
    try:
        if body.get("engine") == "seedream" and body.get("confirm_spend") is not True:
            raise BlockedError("Confirm the paid Seedream generation before queueing images.")
        target = "Seedream 5.5" if body.get("engine") == "seedream" else "an image generation model"
        prompt = await _english(body.get("prompt"), target, body.get("provider"))
        queued = await STUDIO.generate(shot_id, str(body.get("need")), int(body.get("count") or 4), prompt,
                                       body.get("refs"), body.get("engine"))
        return {"queued": queued, **STUDIO.needs(shot_id)}
    except KeyError as e:
        _gone(e)
    except (BlockedError, ComfyError, ValueError) as e:
        _err(e, 409)


@app.post("/api/sequence/{shot_id}/assets/{action}")
async def shot_assets_action(shot_id: str, action: str, body: dict = Body(...)):
    need = str(body.get("need"))
    try:
        if action == "approve":
            return STUDIO.approve(shot_id, need, str(body.get("candidate")))
        if action == "discard":
            return STUDIO.discard(shot_id, need, str(body.get("candidate")))
        if action == "adopt":
            return STUDIO.adopt(shot_id, need, str(body.get("token")))
        if action == "use":
            return STUDIO.use_variant(shot_id, need, body.get("variant"))
        if action == "prompt":
            STUDIO.set_prompt(shot_id, need, body.get("prompt"))
            return STUDIO.needs(shot_id)
    except KeyError as e:
        _gone(e)
    except OSError as e:
        _err(e, 409)
    _err(ValueError("Unknown asset action"), 404)


def _shot_setup(current, shot_id: str) -> dict:
    """What a shot has to generate with, what it was last set up with, and which workflow suits it."""
    plan = current.plans.load(shot_id)
    images = current.studio.setup_images(shot_id)
    if current.inbox.workflow_source is not None:
        shot = current.inbox.sequence_shot(shot_id)
        return {"images": images, "model": plan.get("model"), "summary": current.plans.answer(plan["answers"], "summary"),
                "duration": shot["seconds"], "saved": current.setups.load(shot_id), "recommended": None,
                "installed": {"id": f"installed:{shot_id}", "label": shot["workflow"], "branches": shot["branches"],
                              "problem": None if "video" in shot["branches"] else "This workflow has no video branch"}}
    reports = {role: current.pipeline.check(role) for role in VIDEO_ROLES}
    healthy = {role: report["status"] in ("ok", "warning") for role, report in reports.items()}
    music = current.story.load()["format"].strip().casefold() == "music video"
    advice = recommend(bool(images["first"]), bool(images["last"]), len(images["references"]), plan.get("model"), healthy, music)
    saved = current.setups.load(shot_id)
    audio = None
    if saved and saved.get("audio"):
        try:
            name = soundtrack.selected_name(current.cfg, shot_id, saved["audio"])
            audio = soundtrack.preview(current.cfg, shot_id, name)
        except ValueError:
            pass
    return {"images": images, "model": plan.get("model"), "summary": current.plans.answer(plan["answers"], "summary"),
            "duration": current.plans.answer(plan["answers"], "duration"),
            "saved": saved, "recommended": advice, "audio": audio,
            "workflows": [{"role": role, "id": f"wf:{role}", "label": JOBS[role]["label"], "kind": JOBS[role]["kind"],
                           "family": JOBS[role]["family"], "file": reports[role]["file"], "ready": healthy[role]}
                          for role in VIDEO_ROLES]}


@app.get("/api/sequence/{shot_id}/setup")
async def shot_setup(shot_id: str):
    import asyncio
    try:
        return await asyncio.to_thread(_shot_setup, workspace(), shot_id)
    except KeyError as e:
        _gone(e)


@app.post("/api/sequence/{shot_id}/setup")
async def shot_setup_save(shot_id: str, body: dict = Body(...)):
    """Keep a shot's setup (workflow, prompt, images, length, takes) without queueing anything."""
    try:
        current = workspace()
        current.inbox.sequence_shot(shot_id)
        if current.inbox.workflow_source is not None:
            if body.get("base") != f"installed:{shot_id}":
                _err(ValueError("Choose this shot's installed workflow"), 409)
            body = {**body, "duration": None}
        elif body.get("base") == "wf:video_ltx_audio":
            images = body.get("images")
            if not isinstance(images, dict) or not isinstance(images.get("first"), str) or not images["first"]:
                _err(ValueError("Choose a first frame for this shot"), 422)
            try:
                current.shelf.path(images["first"])
            except KeyError:
                _err(ValueError("The first frame is no longer available"), 409)
            name = soundtrack.selected_name(current.cfg, shot_id, body.get("audio"))
            length = await asyncio.to_thread(soundtrack.duration, soundtrack.input_path(current.cfg, name))
            body = {**body, "duration": length}
        return {"saved": current.setups.save(shot_id, body)}
    except KeyError as e:
        _gone(e)
    except (TypeError, ValueError) as e:
        _err(e, 422)


@app.get("/api/sequence/setups")
async def sequence_setups():
    """One line per shot for queueing several shots together."""
    import asyncio
    current = workspace()

    def build():
        healthy = {role: current.pipeline.check(role)["status"] in ("ok", "warning") for role in VIDEO_ROLES}
        rows = []
        for number, shot in enumerate(current.inbox.sequence(), 1):
            saved = current.setups.load(shot["id"])
            role = str((saved or {}).get("base") or "")[3:]
            state = "ready"
            if not saved or not saved.get("prompt"):
                state = "no setup"
            elif role not in JOBS:
                state = "from a take"
            elif JOBS[role].get("optional"):
                state = "manual"
            elif not healthy.get(role):
                state = "workflow not ready"
            rows.append({"id": shot["id"], "number": number, "name": shot["name"], "state": state,
                         "workflow": JOBS[role]["label"] if role in JOBS else None,
                         "count": (saved or {}).get("count") or 8, "saved": (saved or {}).get("saved")})
        return rows

    return {"shots": await asyncio.to_thread(build), "client": DIRECTOR.bridge.status()}


@app.get("/api/board")
async def board():
    """One line per sequence shot for the home screen: where each step stands."""
    listing = INBOX.listing()
    story = STORY.load()
    told = {row["shot_id"]: row for row in story["shots"] if row.get("shot_id")}
    rows = []
    for view in listing["shots"]:
        if view["kind"] != "shot":
            continue
        plan = PLANS.load(view["key"])
        answered = sum(p["answered"] for p in plan["progress"].values())
        total = sum(p["of"] for p in plan["progress"].values()) or 1
        needs = STUDIO.needs(view["key"])
        takes_ = sum(view["counts"].values())
        rows.append({"key": view["key"], "number": view["number"], "name": view["label"], "note": view.get("note"),
                     "workflow": view.get("workflow"), "branches": view.get("branches"),
                     "model": plan.get("model"),
                      "story": {**{k: (told.get(view["key"]) or {}).get(k) for k in ("action", "purpose")},
                                "seconds": view.get("seconds") if listing["workflow_backed"] else
                                (told.get(view["key"]) or {}).get("seconds")},
                     "plan": {"status": plan["status"], "answered": answered, "of": total,
                              "open_findings": sum(f["state"] == "open" for f in plan.get("findings") or []),
                               "reviewed": plan["status"] == "reviewed"
                               and plan.get("reviewed_content") == PLANS.content_revision(plan)},
                     "assets": {"ready": needs["ready"], "total": needs["total"], "open": needs["open"],
                                "running": len([j for j in needs["jobs"] if j["status"] != "error"])},
                     "takes": {"total": takes_, **view["counts"]},
                     "final": view.get("approved_take")})
    unsorted = sum(sum(v["counts"].values()) for v in listing["shots"] if v["kind"] == "source")
    return {"shots": rows, "unsorted": unsorted, "workflow_backed": listing["workflow_backed"],
            "story": {k: story[k] for k in ("step", "todo", "can_apply", "unlinked", "logline", "seconds")}
            | {"idea": story["idea"][:400], "shots": len(story["shots"])}}


# ---------------------------------------------------------------------- shot plans
@app.get("/api/plan/questions")
async def plan_questions():
    try:
        return PLANS.bank()
    except (OSError, ValueError) as e:
        _err(e, 404)


@app.get("/api/sequence/{shot_id}/plan")
async def plan_get(shot_id: str):
    try:
        return PLANS.load(shot_id)
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)


@app.post("/api/sequence/{shot_id}/plan")
async def plan_save(shot_id: str, body: dict = Body(...)):
    try:
        return PLANS.save(shot_id, body.get("answers"), body.get("model"))
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)
    except ValueError as e:
        _err(e)


def _loop_guidance(cfg, family: str) -> list[dict]:
    """How prompts for this model are written: the model's own page only, to keep the request short."""
    page = {"LTX": "ltx.md", "MiniMax H3": "minimax.md", "Seedance 2.6": "seedance.md"}.get(family)
    wanted = {family: [".claude/skills/video-prompting/references/revising-from-a-description.md"]
              + ([f".claude/skills/video-prompting/references/{page}"] if page else [])}
    return prompting.load_guidance(cfg["project_root"], family, wanted, shared_root=APP_DIR)


@app.get("/api/sequence/{shot_id}/loop")
async def shot_loop(shot_id: str):
    """The shot's loop: its rounds so far, the take that passed, and whether takes can be described here."""
    try:
        return await asyncio.to_thread(workspace().loops.view, shot_id)
    except KeyError as e:
        _gone(e)


@app.post("/api/sequence/{shot_id}/requirements")
async def shot_requirements(shot_id: str, body: dict = Body(...)):
    current = workspace()
    def material():
        return quality.suggestion_request(current.story.camera_rows(), shot_id, current.plans.load(shot_id),
                                          current.setups.load(shot_id) or {})
    try:
        request, schema, sources = material()
        answer = await asyncio.to_thread(ASSISTANT.run, body.get("provider"), request, [], schema)
        if request != material()[0]:
            raise ValueError("The shot changed. Request new suggestions.")
        prompt = (current.setups.load(shot_id) or {}).get("prompt") or ""
        return {"items": quality.suggestions(answer["data"], sources, prompt)}
    except KeyError as e:
        _gone(e)
    except (ValueError, AssistantError) as e:
        _err(e, 409)


def _loop_options(body: dict) -> tuple:
    if body.get("provider") not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    new_takes = body.get("new_takes")
    allow = body.get("allow") or []
    if not isinstance(allow, list) or not all(isinstance(key, str) for key in allow):
        _err(ValueError("The accepted differences must be a list"), 422)
    return (body["provider"], 8 if new_takes is None else _loop_count(new_takes),
            body["first"] if body.get("first") in ("new", "recheck", "shot", "shot_again") else "existing", allow)


def _loop_count(value) -> int:
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,2}", str(value)) or int(value) > 30:
        _err(ValueError("Allow between 0 and 30 new takes"), 422)
    return int(value)


@app.post("/api/sequence/{shot_id}/loop")
async def shot_loop_action(shot_id: str, body: dict = Body(...)):
    """Start or stop the loop that looks for a take whose description matches its prompt, or take the loop's
    prompt as the shot's prompt. Nothing here approves a take."""
    loops = workspace().loops
    action = body.get("action")
    try:
        if action == "start":
            await loops.start(shot_id, *_loop_options(body), required=body.get("required"))
        elif action == "stop":
            await loops.stop(shot_id)
        elif action == "adopt":
            await asyncio.to_thread(loops.adopt, shot_id)
        else:
            _err(ValueError("Unknown loop action"), 404)
        return await asyncio.to_thread(loops.view, shot_id)
    except KeyError as e:
        _gone(e)
    except (LoopError, ComfyError, BlockedError, ValueError) as e:
        _err(e, 409)


@app.get("/api/loops")
async def loops_summary():
    """Every shot of the sequence with where its loop stands and which take passed."""
    loops = workspace().loops
    models = loops.models()
    from loop import ALLOW
    return {"shots": await asyncio.to_thread(loops.summary), "ready": models["problem"] is None,
            "problem": models["problem"], "client": DIRECTOR.bridge.status(), "allowances": ALLOW}


@app.post("/api/loops/start")
async def loops_start(body: dict = Body(...)):
    """Start the loop for every shot that has no passing take yet. -> {"started": [...], "skipped": [{"shot", "why"}]}"""
    try:
        return await workspace().loops.start_all(*_loop_options(body))
    except (LoopError, ComfyError, BlockedError) as e:
        _err(e, 409)


@app.post("/api/loops/stop")
async def loops_stop():
    return {"stopped": await workspace().loops.stop_all()}


@app.post("/api/sequence/{shot_id}/plan/review")
async def plan_review(shot_id: str, body: dict = Body(...)):
    """Round 1: two reviewers read the plan independently (main scenario, edge cases)."""
    import asyncio
    provider = body.get("provider")
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    plans = workspace().plans
    try:
        _, material, images, captions, revision = plans.review_snapshot(shot_id)
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)

    def one(layer):
        return ASSISTANT.run(provider, plans.review_request(layer, material, captions), images, REVIEW_SCHEMA)

    try:
        main_result, edge_result = await asyncio.gather(asyncio.to_thread(one, "main"), asyncio.to_thread(one, "edge"))
    except AssistantError as e:
        _err(e, 409)
    try:
        if plans.review_snapshot(shot_id)[-1] != revision:
            _err(ValueError("The shot plan changed during review. Run it again on the current draft."), 409)
        return plans.add_findings(shot_id, {"main": main_result["data"].get("findings") or [],
                                            "edge": edge_result["data"].get("findings") or []}, provider)
    except (KeyError, OSError):
        _err(ValueError("The shot or its references are no longer available"), 409)


@app.post("/api/sequence/{shot_id}/plan/finding")
async def plan_finding(shot_id: str, body: dict = Body(...)):
    try:
        return PLANS.set_finding(shot_id, str(body.get("id")), body.get("state"))
    except KeyError:
        _err(ValueError("That finding or shot no longer exists"), 404)
    except ValueError as e:
        _err(e)


@app.post("/api/sequence/{shot_id}/plan/verify")
async def plan_verify(shot_id: str, body: dict = Body(...)):
    """Round 2: one fresh reviewer checks only the findings marked fixed."""
    import asyncio
    provider = body.get("provider")
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    plans = workspace().plans
    try:
        plan, material, images, _, revision = plans.review_snapshot(shot_id)
        fixed = [f for f in plan.get("findings") or [] if f["state"] == "fixed" and not str(f.get("verify", "")).startswith("confirmed")]
        if not fixed:
            _err(ValueError("Mark the findings you fixed first; there is nothing to verify"), 409)
        result = await asyncio.to_thread(ASSISTANT.run, provider, plans.verify_request(material, fixed), images, VERIFY_SCHEMA)
        if plans.review_snapshot(shot_id)[-1] != revision:
            _err(ValueError("The shot plan changed during verification. Run it again on the current draft."), 409)
        return plans.apply_verification(shot_id, result["data"].get("results") or [], provider)
    except (KeyError, OSError):
        _err(ValueError("The shot or its references are no longer available"), 409)
    except AssistantError as e:
        _err(e, 409)


def _stitching(shot_id) -> tuple[str, list[dict]]:
    """(neighbours and joins of a shot, the stitching-shots skill): required in every prompt written for a shot."""
    current = workspace()
    if not shot_id:
        return "", []
    approved = {}
    for record in list(current.inbox.db.data["takes"].values()):
        if record.get("decision") == "approved" and record.get("shot_id") and not record.get("missing"):
            report = current.inbox.report(record)
            if report:
                approved[record["shot_id"]] = takes_module.main_prompt(report.get("generation") or {})
    text = current.story.stitch_context(str(shot_id), approved)
    if not text:
        return "", []
    skill = story_module.load_skill(current.cfg["project_root"], story_module.STITCHING)
    if not skill:
        raise FileNotFoundError("The stitching-shots skill was not found; it is a required part of every prompt")
    return text, skill


def _guidance(family: str) -> list[dict]:
    cfg = workspace().cfg
    return prompting.load_guidance(cfg["project_root"], family, cfg.get("assistant_guidance"),
                                   shared_root=APP_DIR)


def _craft_cards(use: str, *, asset_kind=None) -> list[dict]:
    """The craft helper cards that go with a prompt request (see helpers.py): video | image."""
    cfg = workspace().cfg
    return helpers.load(cfg["project_root"], use, cfg.get("craft_helpers"), asset_kind=asset_kind)


def _image_guidance(engine=None) -> list[dict]:
    """The still-image skill, sent with every request for an image prompt (a project's own copy comes first)."""
    cfg = workspace().cfg
    return prompting.load_image_guidance(cfg["project_root"], cfg.get("assistant_guidance"), shared_root=APP_DIR,
                                         engine=engine)


@app.get("/api/assistant")
async def assistant_info():
    import asyncio
    providers = await asyncio.to_thread(ASSISTANT.providers)
    cards = helpers.files(_craft_cards("video"))
    guidance = {family: [entry["file"] for entry in _guidance(family)] + cards for family in prompting.DEFAULT_GUIDANCE}
    return {"providers": providers, "guidance": guidance, "preferred": ONBOARD.state["assistant"].get("provider")}


@app.post("/api/assistant/prompt")
async def assistant_prompt(body: dict = Body(...)):
    """Suggest a prompt for one model. The page shows it; nothing is queued or saved here."""
    import asyncio
    family = body.get("family")
    if family not in prompting.DEFAULT_GUIDANCE:
        _err(ValueError("Prompt help is available for LTX, MiniMax H3 and Seedance 2.6 workflows"))
    guidance, cards = _guidance(family), _craft_cards("video")
    images, files = [], []
    try:
        for item in (body.get("images") or [])[:5]:
            files.append(await asyncio.to_thread(SHELF.thumb, item["token"], 1024))
            images.append({"use": str(item.get("use") or "image"), "name": str(item.get("name") or "")})
    except (KeyError, OSError) as e:
        _err(ValueError(f"An image for the prompt could not be read: {e}"), 409)
    plan_text = ""
    if body.get("shot_id"):
        try:
            folder = PLANS.folder(str(body["shot_id"]))
            plan_text = (folder / "plan.md").read_text(encoding="utf-8") if (folder / "plan.md").is_file() else ""
            plan_text = plan_text.split("## Dependencies")[0]
        except KeyError:
            plan_text = ""
    try:
        stitch, stitch_skill = await asyncio.to_thread(_stitching, body.get("shot_id"))
    except FileNotFoundError as e:
        _err(e, 409)
    instruction = str(body.get("instruction") or "")
    if family == "Seedance 2.6" and body.get("workflow_kind") == "pictures":
        media = [tag for key, tag in (("reference_video", "@video1"), ("reference_voice", "@audio1")) if body.get(key)]
        instruction = ("Reference mode. Additional connected inputs: " + (", ".join(media) or "none")
                       + ". Their content is not visible to you. Use the director's notes for their roles.\n" + instruction)
    if family == "LTX" and body.get("workflow_kind") == "first_audio":
        instruction = ("This is an audio-conditioned music-video shot. The soundtrack is already fixed. "
                       "Describe only visible performance, movement, framing and camera timing. "
                       "Use any musical cues the director supplied and leave other beats unspecified.\n\n" + instruction)
    request = prompting.prompt_request(family, str(body.get("shot") or ""), images, body.get("duration"),
                                       instruction, str(body.get("draft") or ""),
                                       body.get("other") or {}, guidance + stitch_skill, plan_text,
                                       workspace().cfg.get("project_blurb") or "this project", stitch, cards, workflow_kind=body.get("workflow_kind"))
    try:
        result = await asyncio.to_thread(ASSISTANT.run, body.get("provider"), request, files, prompting.PROMPT_SCHEMA)
    except AssistantError as e:
        _err(e, 409)
    data = result["data"]
    return {"prompt": str(data.get("prompt") or "").strip(), "notes": data.get("notes") or [],
            "questions": data.get("questions") or [], "provider": result["provider"],
            "guidance": [entry["file"] for entry in guidance + stitch_skill + cards]}


@app.post("/api/takes/fit")
async def takes_fit(body: dict = Body(...)):
    import asyncio
    if body.get("provider") not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    takes_ = [sha for sha in body.get("takes") or [] if isinstance(sha, str)][:40]
    if (INBOX.status.get("fit") or {}).get("current"):
        _err(ValueError("A prompt check is already running; wait for it to finish"), 409)
    asyncio.create_task(INBOX.check_many(ASSISTANT, takes_, body["provider"]))
    return {"queued": len(takes_)}


@app.post("/api/takes/{sha}/fit")
async def take_fit(sha: str, body: dict = Body(...)):
    import asyncio
    try:
        await asyncio.to_thread(INBOX.check_fit, ASSISTANT, sha, body.get("provider"))
        return INBOX.detail(sha)
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")), 404)
    except AssistantError as e:
        _err(e, 409)


@app.get("/api/takes/templates")
async def take_templates():
    """What a new setup can start from: the project's video workflows, each with its health."""
    import asyncio
    current = workspace()

    def build():
        result = []
        for role, label in TEMPLATE_LABELS.items():
            report = current.pipeline.check(role)
            blocking = next((p for p in report["problems"] if p["level"] in ("error", "unknown")), None)
            result.append({"id": f"wf:{role}", "label": label, "kind": JOBS[role]["kind"], "family": report.get("family"),
                           "from": report["file"], "status": report["status"],
                           "problem": f"{blocking['text']} {blocking['fix']}" if blocking else None})
        return result

    return {"templates": await asyncio.to_thread(build)}


@app.get("/api/takes/queue")
async def take_queue():
    jobs = DIRECTOR.take_jobs(project_id=workspace().project["id"])
    return {"jobs": jobs, "client": DIRECTOR.bridge.status(), "comfy_online": DIRECTOR.comfy.online}


@app.post("/api/takes/queue/cancel")
async def take_queue_cancel():
    results = await DIRECTOR.cancel_take_jobs(workspace().project["id"])
    return {"cancelled": sum(job["status"] in ("cancelled", "cancelling") for job in results), "jobs": results}


@app.post("/api/takes/generate")
async def take_generate(body: dict = Body(...)):
    current = workspace()
    try:
        count = _count(body.get("count", 1))
        if not isinstance(body.get("base"), str) or not body["base"]:
            _err(ValueError("Choose a workflow for this take"), 422)
        for field in ("images", "bindings"):
            if body.get(field) is not None and (not isinstance(body[field], dict)
                                               or not all(isinstance(value, str) for value in body[field].values())):
                _err(ValueError(f"Invalid {field} selection"), 422)
        if body.get("pictures") is not None and (not isinstance(body["pictures"], list)
                                                  or not all(isinstance(value, str) for value in body["pictures"])):
            _err(ValueError("Invalid reference picture selection"), 422)
        if body.get("prompt") is not None and not isinstance(body["prompt"], str):
            _err(ValueError("The prompt must be text"), 422)
        if body.get("audio") is not None and not isinstance(body["audio"], str):
            _err(ValueError("Choose a soundtrack uploaded for this shot"), 422)
        async with current.queue_lock:
            key, record = _operation(current, "take", body)
            if "result" in record:
                return record["result"]
            jobs = _operation_jobs(current, key)
            warning = None
            if not jobs:
                shot_id = body.get("shot_id")
                before = current.setups.load(shot_id) if shot_id else None
                request = {**body, "_operation_key": key}
                if body.get("prompt"):
                    target = JOBS.get(body["base"].removeprefix("wf:"), {}).get("family")
                    model = "Seedance 2.6" if target == "Seedance 2.6" else "a video generation model"
                    request["prompt"] = await _english(body["prompt"], model, body.get("provider"))
                jobs = await DIRECTOR.queue_takes(current.inbox, current.shelf, request, current.pipeline,
                                                  confirm_spend=body.get("confirm_spend") is True)
                if shot_id:
                    try:
                        if current.setups.load(shot_id) == before:
                            saved = {**body, "count": count}
                            if body.get("audio"):
                                saved["duration"] = jobs[0]["params"]["duration"]
                            current.setups.save(shot_id, saved)
                        else:
                            warning = "The setup changed during generation. The newer saved setup was kept."
                    except (KeyError, OSError, ValueError):
                        warning = "Takes were queued, but the setup could not be saved."
            record["result"] = {"queued": len(jobs), "shot": jobs[0]["shot"], "warning": warning}
            current.queue_operations.save()
            return record["result"]
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")), 404)
    except (BlockedError, ComfyError) as e:
        _err(e, 409)
    except (TypeError, ValueError) as e:
        _err(e, 422)


@app.get("/api/takes/{sha}/base")
async def take_base(sha: str, binding: str | None = None):
    import asyncio
    import compose
    from urllib.parse import quote
    try:
        bindings = json.loads(binding) if binding else {}
        if not isinstance(bindings, dict) or not all(isinstance(node, str) for node in bindings.values()):
            raise ValueError("Invalid workflow node selection")
    except ValueError as e:
        _err(e, 422)

    def describe(api, generation):
        try:
            return compose.describe(api, generation, bindings)
        except compose.ComposeError as e:
            _err(e, 409)

    def paid_nodes(api, info):
        selected = info["bindings"].get("output")
        branch = compose.upstream(api, selected) if selected else api
        return DIRECTOR.paid_nodes(branch if len(branch) > 1 else api)

    if sha.startswith("installed:"):
        current = workspace()
        try:
            shot = current.inbox.sequence_shot(sha.removeprefix("installed:"))
            if current.inbox.workflow_source is None:
                raise KeyError(sha)
            workflow = current.inbox.workflow_source.get(shot["number"])
            branch = workflow.branches["video"]
        except KeyError:
            _err(ValueError("That installed shot or its video branch is no longer available"), 404)
        slots = []
        for port, role in zip(branch.ports, ("first", "last")):
            file = port.source_file
            exists = bool(file and (Path(current.cfg["comfy_input_dir"]) / file).is_file())
            slots.append({"slot": role, "file": file, "exists": exists,
                          "url": f"/api/images/thumb?token={quote('input:' + file)}" if exists else None})
        generator = next(n for n in workflow.data["nodes"] if n["id"] == branch.generator_id)
        subgraph = next((graph for graph in (workflow.data.get("definitions") or {}).get("subgraphs", [])
                         if graph.get("id") == generator.get("type")), {})
        model_nodes = " ".join(str(node.get("type") or "") for node in [generator, *subgraph.get("nodes", [])]).lower()
        family = "MiniMax H3" if "minimax" in model_nodes else "LTX" if "ltx" in model_nodes else "installed workflow"
        return {"name": workflow.file, "shot": shot["name"], "family": family,
                "kind": "first_last" if len(slots) > 1 else "first" if slots else "fixed",
                "prompt": branch.prompt, "duration": branch.duration, "duration_locked": True, "slots": slots,
                "branches": [{"id": role, "label": ROLE_LABELS[role]} for role in ROLES if role in workflow.branches],
                "bindings": {}, "binding_options": {}, "paid": []}

    if sha.startswith("wf:"):  # a new setup starts from the project's workflow file
        if sha[3:] not in JOBS:
            _err(ValueError("Unknown workflow"), 404)
        try:
            loaded = await asyncio.to_thread(workspace().pipeline.require, sha[3:])
        except BlockedError as e:
            _err(e, 409)
        info = describe(loaded["api"], loaded["generation"])
        for slot in info["slots"]:
            slot["url"] = f"/api/images/thumb?token={quote('input:' + slot['file'])}" if slot["exists"] else None
        return {**info, "shot": "Unsorted", "name": loaded["file"], "paid": paid_nodes(loaded["api"], info)}
    try:
        base = await asyncio.to_thread(INBOX.base, sha)
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")), 404)
    info = describe(base["api"], base["generation"])
    files = [entry["file"] for entry in base["generation"].get("inputs") or []]
    for slot in info["slots"]:
        slot["url"] = f"/api/takes/{sha}/input/{files.index(slot['file'])}" if slot["exists"] else None
    if info["kind"] == "first_audio" and base.get("shot_id"):
        name = info["soundtrack"]["file"]
        info["audio"] = await asyncio.to_thread(soundtrack.preview, workspace().cfg, base["shot_id"], name)
    return {**info, "shot": base["shot"], "name": base["name"], "paid": paid_nodes(base["api"], info)}


@app.get("/api/images")
async def images(source: str = "output"):
    try:
        return {"sources": SHELF.sources(), "images": SHELF.list(source)}
    except KeyError as e:
        _err(e, 404)


@app.post("/api/images/inspect")
async def inspect_images(body: dict = Body(...)):
    import frame_pair
    tokens = body.get("tokens")
    if not isinstance(tokens, list) or not 1 <= len(tokens) <= 2 or not all(isinstance(t, str) for t in tokens):
        _err(ValueError("Choose one image or two ordered endpoint images."), 422)
    try:
        paths = [workspace().shelf.path(t) for t in tokens]
        return await asyncio.to_thread(frame_pair.review, paths, body.get("rect"), body.get("comparable") is True)
    except KeyError as e:
        _err(e, 404)
    except (ValueError, OSError) as e:
        _err(e, 422)


@app.get("/api/images/thumb")
async def image_thumb(token: str, width: int = 360):
    import asyncio
    try:
        return FileResponse(await asyncio.to_thread(SHELF.thumb, token, max(120, min(int(width), 1600))))
    except (KeyError, OSError) as e:
        _err(e, 404)


@app.get("/api/images/file")
async def image_file(token: str):
    try:
        return FileResponse(SHELF.path(token))
    except KeyError as e:
        _err(e, 404)


@app.post("/api/images/upload")
async def image_upload(request: Request, filename: str):
    import hashlib
    import tempfile
    name = Path(filename.replace("\\", "/")).name
    if Path(name).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        _err(ValueError("Choose a PNG, JPEG or WebP image"), 409)
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 30 * 1024 * 1024:
            _err(ValueError("Image exceeds the 30 MB upload limit"), 413)
    with tempfile.TemporaryDirectory(prefix="director_upload_") as folder:
        path = Path(folder) / name
        path.write_bytes(bytes(content))
        try:
            stored = await DIRECTOR.comfy.upload_image(path, f"{hashlib.sha256(content).hexdigest()[:10]}_{name}",
                                                       CFG["comfy_input_subfolder"])
        except Exception as e:  # ComfyUI offline etc.
            _err(ValueError(f"Could not store the image in ComfyUI's input folder: {e}"), 409)
    return {"token": f"input:{stored}", "name": name}


@app.post("/api/audio/upload")
async def upload_soundtrack(request: Request, shot_id: str, filename: str):
    return await _upload_clip(request, shot_id, filename, video=False)


@app.post("/api/reference-video/upload")
async def upload_reference_video(request: Request, shot_id: str, filename: str):
    return await _upload_clip(request, shot_id, filename, video=True)


async def _upload_clip(request: Request, shot_id: str, filename: str, *, video: bool):
    current = workspace()
    try:
        current.inbox.sequence_shot(shot_id)
    except KeyError as e:
        _gone(e)
    name = Path(filename.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if video and suffix != ".mp4":
        _err(ValueError("Choose an MP4 reference clip."), 422)
    if not video and suffix not in soundtrack.AUDIO_EXT:
        _err(ValueError("Choose a WAV, MP3, FLAC, M4A, Ogg, Opus or AAC audio file"), 422)
    stem = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(name).stem).strip("._-")[:96] or "soundtrack"
    digest, size = hashlib.sha256(), 0
    with tempfile.TemporaryDirectory(prefix="director_audio_") as temporary:
        path = Path(temporary) / f"clip{suffix}"
        with path.open("wb") as file:
            async for chunk in request.stream():
                size += len(chunk)
                if size > soundtrack.MAX_UPLOAD:
                    _err(ValueError("The clip exceeds the 100 MB upload limit"), 413)
                digest.update(chunk)
                file.write(chunk)
        try:
            length = await asyncio.to_thread(soundtrack.video_duration if video else soundtrack.duration, path)
        except ValueError as e:
            _err(e, 422)
        group = (soundtrack.video_folder if video else soundtrack.folder)(current.cfg, shot_id)
        upload = DIRECTOR.comfy.upload_video if video else DIRECTOR.comfy.upload_audio
        try:
            stored = await upload(path, f"{digest.hexdigest()[:16]}_{stem}{suffix}", group)
        except Exception as e:
            _err(ValueError(f"Could not store the clip in ComfyUI's input folder: {e}"), 409)
    source = "video" if video else "soundtrack"
    return {"token": f"{source}:{Path(stored).name}", "name": name, "duration": length}


@app.get("/api/reference-video/file")
async def reference_video_file(shot_id: str, token: str):
    current = workspace()
    try:
        current.inbox.sequence_shot(shot_id)
        name = await asyncio.to_thread(soundtrack.reference_name, current.cfg, shot_id, token, "video")
        return FileResponse(Path(current.cfg["comfy_input_dir"]) / name)
    except (KeyError, ValueError) as e:
        _err(e, 404)


@app.get("/api/audio/file")
async def soundtrack_file(shot_id: str, token: str):
    current = workspace()
    try:
        current.inbox.sequence_shot(shot_id)
        name = soundtrack.selected_name(current.cfg, shot_id, token)
        return FileResponse(soundtrack.input_path(current.cfg, name))
    except (KeyError, ValueError) as e:
        _err(e, 404)


@app.get("/api/takes/{sha}")
async def take_detail(sha: str):
    try:
        return INBOX.detail(sha)
    except KeyError as e:
        _err(e, 404)


@app.get("/api/takes/{sha}/video")
async def take_video(sha: str):
    try:
        path = Path(INBOX.get(sha)["path"])
    except KeyError as e:
        _err(e, 404)
    if not path.is_file():
        _err(ValueError("The take's file is no longer on disk"), 404)
    return FileResponse(path)


@app.get("/api/takes/{sha}/input/{index}")
async def take_input(sha: str, index: int):
    try:
        return FileResponse(INBOX.input_file(sha, index))
    except KeyError as e:
        _err(e, 404)


@app.post("/api/takes/{sha}/decision")
async def take_decision(sha: str, body: dict = Body(...)):
    try:
        return INBOX.decide(sha, body.get("decision"), body.get("reasons"), body.get("note"))
    except KeyError as e:
        _err(e, 404)
    except ValueError as e:
        _err(e)
    except OSError as e:
        _err(e, 409)


@app.exception_handler(Exception)
async def unhandled(_req, exc):
    logging.exception("unhandled: %s", exc)
    return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)


app.mount("/media", StaticFiles(directory=CFG["assets_dir"]), name="media")
WEB = APP_DIR / "web"


def _file_under(folder, rel: str):
    base = Path(folder).resolve()
    path = (base / rel).resolve()
    if base not in path.parents or not path.is_file():
        _err(ValueError("Not found"), 404)
    return FileResponse(path)


@app.get("/plans/{rel:path}")
async def plan_file(rel: str):
    return _file_under(PLANS.dir, rel)


@app.get("/reviews/{rel:path}")
async def review_file(rel: str):
    return _file_under(workspace().cfg["take_reviews_dir"], rel)


def _page(file: str, assets):
    # cache-bust static assets so a browser never keeps an outdated script or stylesheet after an update
    html = (WEB / file).read_text(encoding="utf-8")
    html = html.replace("<head>", f'<head>\n<meta name="director-project" content="{escape(workspace().project["id"])}">', 1)
    for name in assets:
        v = int((WEB / name).stat().st_mtime)
        html = html.replace(f"/static/{name}", f"/static/{name}?v={v}")
    response = HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})
    response.set_cookie("director_session", ACCESS.session, httponly=True, samesite="strict")
    return response


STUDIO_ASSETS = ("style.css", "takes.css", "drafts.js", "takes.js", "generate.js", "assist.js", "plan.js", "studio.js", "setup.js", "story.js", "i18n.js")


ONBOARD_ASSETS = ("style.css", "takes.css", "drafts.js", "onboarding.js", "i18n.js")


@app.get("/")
async def index():
    if not ONBOARD.finished():   # Director opens only after the guided setup
        return _page("onboarding.html", ONBOARD_ASSETS)
    return await takes_page()


@app.post("/api/onboarding/reopen")
async def setup_again():
    ONBOARD.reopen()
    return {"ok": True}


# ---------------------------------------------------------------------- guided setup
def _setup_error(e: Exception):
    _err(ValueError(str(e).strip("'\"")), 409)


@app.get("/api/onboarding")
async def onboarding_state():
    import asyncio
    return await asyncio.to_thread(ONBOARD.view)


@app.post("/api/onboarding/connect")
async def onboarding_connect(body: dict = Body(...)):
    import asyncio
    try:
        return await asyncio.to_thread(ONBOARD.connect, str(body.get("provider")))
    except (ValueError, AssistantError) as e:
        _setup_error(e)


@app.post("/api/onboarding/run")
async def onboarding_run():
    try:
        return ONBOARD.start_run()
    except ValueError as e:
        _setup_error(e)


@app.post("/api/onboarding/answer")
async def onboarding_answer(body: dict = Body(...)):
    """The person's answer to the setup's question; the setup continues by itself."""
    try:
        return ONBOARD.answered(str(body.get("answer") or ""))
    except ValueError as e:
        _setup_error(e)


@app.get("/api/onboarding/check/{step}")
async def onboarding_check(step: str):
    import asyncio
    try:
        return await asyncio.to_thread(ONBOARD.check, step)
    except ValueError as e:
        _err(e, 404)


@app.post("/api/onboarding/step")
async def onboarding_step(body: dict = Body(...)):
    try:
        return ONBOARD.set_step(str(body.get("step")), str(body.get("state")), str(body.get("detail") or ""))
    except ValueError as e:
        _setup_error(e)


@app.post("/api/onboarding/now")
async def onboarding_now(body: dict = Body(...)):
    ONBOARD.note(str(body.get("text") or "")[:500])
    return {"ok": True}


@app.post("/api/onboarding/ask")
async def onboarding_ask(body: dict = Body(...)):
    try:
        return ONBOARD.ask(str(body.get("step")), str(body.get("text") or ""), list(body.get("options") or []),
                           body.get("field"))
    except ValueError as e:
        _setup_error(e)


@app.post("/api/onboarding/action")
async def onboarding_action(body: dict = Body(...)):
    try:
        return await ONBOARD.action(str(body.get("action")), dict(body.get("args") or {}))
    except (ValueError, KeyError, OSError, TypeError) as e:
        _setup_error(e)


@app.post("/api/onboarding/finish")
async def onboarding_finish():
    try:
        return ONBOARD.finish()
    except ValueError as e:
        _setup_error(e)


@app.post("/api/onboarding/restart")
async def onboarding_restart():
    """Ask the launcher to restart Director so new settings take effect."""
    import threading
    ONBOARD.state["restart_needed"] = False
    ONBOARD.save()
    threading.Timer(0.8, lambda: os._exit(RESTART_EXIT_CODE)).start()
    return {"restarting": True}


@app.get("/takes")
async def takes_page():
    await workspace().inbox.start()
    return _page("takes.html", STUDIO_ASSETS)


app.mount("/static", StaticFiles(directory=WEB), name="static")


if __name__ == "__main__":
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    print(f"Director app: {url}  (ComfyUI: {CFG['comfy_url']}, workflows: {CFG['workflows_dir']})", flush=True)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    with listener:
        server.run(sockets=[listener])
    if not server.started:
        raise SystemExit(1)
