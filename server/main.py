"""Director app server.

Run:  python server/main.py [--no-browser]   (config: director_app/config.json or env DIRECTOR_CONFIG)
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402
from fastapi import Body, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Request
from urllib.parse import urlsplit

from comfy import ComfyError  # noqa: E402
from config import APP_DIR, load_config  # noqa: E402
from converter import ConverterError  # noqa: E402
from director import Director  # noqa: E402
import prompting  # noqa: E402
from assistant import PROVIDERS, Assistant, AssistantError  # noqa: E402
from images import ImageShelf  # noqa: E402
from assets import AssetStudio  # noqa: E402
from pipeline import ROLES as JOBS, VIDEO_ROLES, Pipeline, recommend  # noqa: E402
from setups import ShotSetups  # noqa: E402
from plans import REVIEW_SCHEMA, VERIFY_SCHEMA, ShotPlans  # noqa: E402
from projects import FIRST_PROJECT, Projects, owner as job_owner  # noqa: E402
import language as language_module  # noqa: E402
import onboarding as onboarding_module  # noqa: E402
import story as story_module  # noqa: E402
from story import StoryBoard  # noqa: E402
import takes as takes_module  # noqa: E402
from takes import TakeInbox  # noqa: E402
from workflows import ROLES, BlockedError  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

CFG = load_config(os.environ.get("DIRECTOR_CONFIG"))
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
    "workflows": {}})


class Workspace:
    """Everything that belongs to one project: its takes, images, shot plans, assets and workflows."""

    def __init__(self, project: dict):
        self.project = project
        self.cfg = cfg = PROJECTS.cfg_for(project)
        data = Path(cfg["data_dir"])
        data.mkdir(parents=True, exist_ok=True)
        Path(cfg["take_reviews_dir"]).mkdir(parents=True, exist_ok=True)
        self.inbox = TakeInbox(cfg, data)
        self.shelf = ImageShelf(cfg, data)
        self.plans = ShotPlans(cfg, self.inbox, self.shelf)
        self.plans.dir.mkdir(parents=True, exist_ok=True)
        self.studio = AssetStudio(cfg, self.inbox, self.plans, self.shelf, DIRECTOR)
        self.pipeline = Pipeline(cfg, DIRECTOR.comfy, project.get("workflows"))
        self.studio.pipeline = self.pipeline
        self.story = StoryBoard(cfg, self.inbox)
        self.setups = ShotSetups(self.plans)


_WORKSPACES: dict[str, Workspace] = {}


def workspace(project_id: str | None = None) -> Workspace | None:
    """The current project's workspace, or the one a job was queued from."""
    project = PROJECTS.get(project_id)
    if project_id and project["id"] != project_id:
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
    await INBOX.stop()
    await DIRECTOR.stop()


app = FastAPI(title="Director", lifespan=lifespan)
_comfy_origin = '{0.scheme}://{0.netloc}'.format(urlsplit(CFG['comfy_url']))
_bridge_origins = [_comfy_origin, _comfy_origin.replace('127.0.0.1', 'localhost')]
app.add_middleware(CORSMiddleware, allow_origins=_bridge_origins,
                   allow_methods=['POST'], allow_headers=['Content-Type'])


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
    return {key: project.get(key) for key in ("id", "name", "root", "blurb", "look", "output_prefix")}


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
    cfg = current.cfg
    data["folders"] = {"Project folder": cfg["project_root"], "Asset library": f"{cfg['project_root']}/reference_images",
                       "Shot plans": str(current.plans.dir), "Approved takes": cfg["approved_video_dir"],
                       "ComfyUI workflows": cfg["workflows_dir"], "ComfyUI output": cfg["comfy_output_dir"]}
    return data


@app.get("/api/setup")
async def setup():
    return await _setup()


@app.post("/api/setup/check")
async def setup_check():
    """Ask ComfyUI again which nodes and models it has, and read the workflow files again."""
    await DIRECTOR.comfy.ping()
    await DIRECTOR.comfy.refresh_object_info()
    workspace().pipeline._cache.clear()
    return await _setup()


@app.post("/api/setup/workflow")
async def setup_workflow(body: dict = Body(...)):
    role, name = body.get("role"), body.get("file") or None
    current = workspace()
    if role not in JOBS:
        _err(ValueError("Unknown job"), 404)
    if name and name not in current.pipeline.files():
        _err(ValueError("That workflow file is not in ComfyUI's workflows folder"), 404)
    chosen = dict(current.project.get("workflows") or {})
    if name:
        chosen[role] = name
    else:
        chosen.pop(role, None)
    PROJECTS.update(current.project["id"], workflows=chosen)
    current.pipeline.choices = dict(chosen)
    return await _setup()


async def _open_project(change):
    """Run a change to the project list with the take scanner stopped, then scan for the project now open."""
    await INBOX.stop()
    try:
        return change()
    finally:
        for other in _WORKSPACES.values():  # folders that now belong to another project
            other.inbox.exclude = takes_module.folder_list(PROJECTS.cfg_for(other.project)["inbox_exclude"])
        await INBOX.start()


@app.get("/api/projects")
async def projects_list():
    return {"current": PROJECTS.current()["id"], "projects": [_project_card(p) for p in PROJECTS.list()]}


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
    project = PROJECTS.update(project_id, name=name or None, blurb=str(body.get("blurb") or "").strip() or None,
                              look=str(body.get("look") or "").strip() or None)
    _WORKSPACES.pop(project_id, None) if project_id != PROJECTS.current()["id"] else None
    current = _WORKSPACES.get(project_id)
    if current is not None:  # wording used in the assistant's requests
        current.cfg.update(project_name=project["name"], project_blurb=project["blurb"], project_look=project["look"])
        current.studio.look = project["look"]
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
    try:
        if action == 'heartbeat':
            return DIRECTOR.bridge.heartbeat(body.get('client_id'), body.get('authenticated'))
        if action == 'claim':
            return {'request': await DIRECTOR.claim_native_job(body.get('client_id'))}
        if action == 'receipt':
            return {'job': await DIRECTOR.native_receipt(body.get('job_id'), body)}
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
    return {"jobs": list(reversed(DIRECTOR.jobs.data[-200:])), "comfy_online": DIRECTOR.comfy.online}


@app.post("/api/jobs/{job_id}/cancel")
async def cancel(job_id: str):
    try:
        return await DIRECTOR.cancel(job_id)
    except KeyError as e:
        _err(e, 404)
    except Exception as e:
        _err(e, 409)


@app.post("/api/jobs/clear")
async def clear():
    await DIRECTOR.clear_finished()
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
@app.post("/api/sequence/queue")
async def sequence_queue(body: dict = Body(...)):
    """Queue takes for several shots at once, each with its own saved workflow, prompt and images. The jobs go
    onto ComfyUI's queue one after another and run there while the director carries on."""
    current = workspace()
    queued, skipped = [], []
    for item in body.get("shots") or []:
        shot_id = str(item.get("id"))
        saved = current.setups.load(shot_id)
        try:
            shot = current.inbox.sequence_shot(shot_id)
        except KeyError:
            continue
        if not saved or not saved.get("prompt"):
            skipped.append({"shot": shot["name"], "why": "it has no saved setup yet"})
            continue
        request = {**saved, "shot_id": shot_id, "count": int(item.get("count") or saved.get("count") or 8)}
        try:
            if request.get("prompt"):
                request["prompt"] = await _english(request["prompt"], "a video generation model", body.get("provider"))
            jobs = await DIRECTOR.queue_takes(current.inbox, current.shelf, request, current.pipeline)
            queued.append({"shot": shot["name"], "takes": len(jobs)})
        except (BlockedError, ComfyError, KeyError) as e:
            skipped.append({"shot": shot["name"], "why": str(e).strip("'\"")})
    return {"queued": queued, "skipped": skipped, "takes": sum(q["takes"] for q in queued)}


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
@app.get("/api/story")
async def story_get():
    return STORY.load()


@app.post("/api/story")
async def story_save(body: dict = Body(...)):
    return STORY.save(body)


@app.post("/api/story/challenge")
async def story_challenge(body: dict = Body(...)):
    """The mandatory challenge of the idea or of the shot split, by the chosen assistant with the planning-script skill."""
    import asyncio
    provider, stage = body.get("provider"), str(body.get("stage"))
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    current = workspace()
    try:
        request = current.story.challenge_request(stage)
    except (ValueError, FileNotFoundError) as e:
        _err(e, 409)
    try:
        schema = {"split": story_module.SPLIT_CHALLENGE_SCHEMA, "review": story_module.REVIEW_SCHEMA}.get(
            stage, story_module.CHALLENGE_SCHEMA)
        result = await asyncio.to_thread(ASSISTANT.run, provider, request, [], schema, 900)
    except AssistantError as e:
        _err(e, 409)
    return current.story.add_round(stage, result["data"], PROVIDERS.get(result["provider"], result["provider"]))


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
    """A logline, a script draft or a shot split proposed by the assistant. Nothing is saved; the page shows it."""
    import asyncio
    provider, kind = body.get("provider"), str(body.get("kind"))
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    try:
        request = STORY.proposal_request(kind, str(body.get("instruction") or ""))
    except (ValueError, FileNotFoundError) as e:
        _err(e, 409)
    try:
        result = await asyncio.to_thread(ASSISTANT.run, provider, request, [], story_module.PROPOSAL_SCHEMAS[kind], 900)
    except AssistantError as e:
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
    return {"assets": STUDIO.catalog(), "work": STUDIO.library_work(), "client": DIRECTOR.bridge.status()}


@app.post("/api/assets/library/target")
async def assets_library_target(body: dict = Body(...)):
    try:
        return STUDIO.library_target(str(body.get("kind")), str(body.get("asset") or ""), str(body.get("variant") or ""),
                                     str(body.get("description") or ""))
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")))


@app.post("/api/assets/library/generate")
async def assets_library_generate(body: dict = Body(...)):
    """The user's click on Generate in the Library: Nano Banana images for a new variant or a new asset."""
    try:
        prompt = await _english(body.get("prompt"), "an image generation model", body.get("provider"))
        description = await _english(str(body.get("description") or ""), "an image generation model", body.get("provider"))
        return await STUDIO.generate_library(str(body.get("kind")), str(body.get("asset") or ""),
                                             str(body.get("variant") or ""), description,
                                             int(body.get("count") or 4), prompt)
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
            folder = PLANS.folder(body["shot_id"])
            plan_text = (folder / "plan.md").read_text(encoding="utf-8") if (folder / "plan.md").is_file() else ""
            if need["kind"] == "frame":   # a first or last frame is one side of a join: write it with the neighbours in view
                stitch, stitch_skill = _stitching(body["shot_id"])
                if stitch:
                    plan_text += "\n\n" + stitch + "\n\n" + "\n\n".join(f"### {e['file']}\n{e['text']}" for e in stitch_skill)
        else:
            need = STUDIO.library_target(str(body.get("kind")), str(body.get("asset") or ""),
                                         str(body.get("variant") or ""), str(body.get("description") or ""))
            plan_text = ""
    except KeyError as e:
        _gone(e)
    except FileNotFoundError as e:
        _err(e, 409)
    files, captions = await asyncio.to_thread(STUDIO.write_material, need["refs"])
    request = STUDIO.write_request(need["title"], need["kind"], need["why"], str(body.get("current") or need["prompt"]),
                                   captions, plan_text, str(body.get("instruction") or ""))
    try:
        result = await asyncio.to_thread(ASSISTANT.run, provider, request, files, prompting.PROMPT_SCHEMA)
    except AssistantError as e:
        _err(e, 409)
    data = result["data"]
    return {"prompt": str(data.get("prompt") or "").strip(), "notes": data.get("notes") or [],
            "questions": data.get("questions") or [], "provider": result["provider"]}


@app.get("/api/sequence/{shot_id}/assets")
async def shot_assets(shot_id: str):
    try:
        return {**STUDIO.needs(shot_id), "client": DIRECTOR.bridge.status()}
    except KeyError as e:
        _gone(e)


@app.post("/api/sequence/{shot_id}/assets/generate")
async def shot_assets_generate(shot_id: str, body: dict = Body(...)):
    """The user's click on Generate: queue Nano Banana images through their signed-in ComfyUI window."""
    try:
        prompt = await _english(body.get("prompt"), "an image generation model", body.get("provider"))
        queued = await STUDIO.generate(shot_id, str(body.get("need")), int(body.get("count") or 4), prompt)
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
    reports = {role: current.pipeline.check(role) for role in VIDEO_ROLES}
    healthy = {role: report["status"] in ("ok", "warning") for role, report in reports.items()}
    advice = recommend(bool(images["first"]), bool(images["last"]), len(images["references"]), plan.get("model"), healthy)
    return {"images": images, "model": plan.get("model"), "summary": current.plans.answer(plan["answers"], "summary"),
            "duration": current.plans.answer(plan["answers"], "duration"),
            "saved": current.setups.load(shot_id), "recommended": advice,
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
        INBOX.sequence_shot(shot_id)
        return {"saved": workspace().setups.save(shot_id, body)}
    except KeyError as e:
        _gone(e)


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
                     "model": plan.get("model"),
                     "story": {k: (told.get(view["key"]) or {}).get(k) for k in ("action", "purpose", "seconds")},
                     "plan": {"status": plan["status"], "answered": answered, "of": total,
                              "open_findings": sum(f["state"] == "open" for f in plan.get("findings") or []),
                              "reviewed": bool(plan.get("review_log"))},
                     "assets": {"ready": needs["ready"], "total": needs["total"], "open": needs["open"],
                                "running": len([j for j in needs["jobs"] if j["status"] != "error"])},
                     "takes": {"total": takes_, **view["counts"]},
                     "final": view.get("approved_take")})
    unsorted = sum(sum(v["counts"].values()) for v in listing["shots"] if v["kind"] == "source")
    return {"shots": rows, "unsorted": unsorted,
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


@app.post("/api/sequence/{shot_id}/plan/review")
async def plan_review(shot_id: str, body: dict = Body(...)):
    """Round 1: two reviewers read the plan independently (main scenario, edge cases)."""
    import asyncio
    provider = body.get("provider")
    if provider not in PROVIDERS:
        _err(ValueError("Choose Codex or Claude Code"))
    try:
        material, images, captions = await asyncio.to_thread(PLANS.review_material, shot_id)
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)

    def one(layer):
        return ASSISTANT.run(provider, PLANS.review_request(layer, material, captions), images, REVIEW_SCHEMA)

    try:
        main_result, edge_result = await asyncio.gather(asyncio.to_thread(one, "main"), asyncio.to_thread(one, "edge"))
    except AssistantError as e:
        _err(e, 409)
    return PLANS.add_findings(shot_id, {"main": main_result["data"].get("findings") or [],
                                        "edge": edge_result["data"].get("findings") or []}, provider)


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
    try:
        plan = PLANS.load(shot_id)
        fixed = [f for f in plan.get("findings") or [] if f["state"] == "fixed" and not str(f.get("verify", "")).startswith("confirmed")]
        if not fixed:
            _err(ValueError("Mark the findings you fixed first; there is nothing to verify"), 409)
        material, images, _ = await asyncio.to_thread(PLANS.review_material, shot_id)
        result = await asyncio.to_thread(ASSISTANT.run, provider, PLANS.verify_request(material, fixed), images, VERIFY_SCHEMA)
    except KeyError:
        _err(ValueError("That shot is no longer in the sequence"), 404)
    except AssistantError as e:
        _err(e, 409)
    return PLANS.apply_verification(shot_id, result["data"].get("results") or [], provider)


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


@app.get("/api/assistant")
async def assistant_info():
    import asyncio
    providers = await asyncio.to_thread(ASSISTANT.providers)
    guidance = {family: [entry["file"] for entry in _guidance(family)] for family in prompting.DEFAULT_GUIDANCE}
    return {"providers": providers, "guidance": guidance, "preferred": ONBOARD.state["assistant"].get("provider")}


@app.post("/api/assistant/prompt")
async def assistant_prompt(body: dict = Body(...)):
    """Suggest a prompt for one model. The page shows it; nothing is queued or saved here."""
    import asyncio
    family = body.get("family")
    if family not in prompting.DEFAULT_GUIDANCE:
        _err(ValueError("Prompt help is available for LTX and MiniMax H3 workflows"))
    guidance = _guidance(family)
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
    request = prompting.prompt_request(family, str(body.get("shot") or ""), images, body.get("duration"),
                                       str(body.get("instruction") or ""), str(body.get("draft") or ""),
                                       body.get("other") or {}, guidance + stitch_skill, plan_text,
                                       workspace().cfg.get("project_blurb") or "this project", stitch)
    try:
        result = await asyncio.to_thread(ASSISTANT.run, body.get("provider"), request, files, prompting.PROMPT_SCHEMA)
    except AssistantError as e:
        _err(e, 409)
    data = result["data"]
    return {"prompt": str(data.get("prompt") or "").strip(), "notes": data.get("notes") or [],
            "questions": data.get("questions") or [], "provider": result["provider"],
            "guidance": [entry["file"] for entry in guidance + stitch_skill]}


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
    mine = PROJECTS.current()["id"]
    jobs = [job for job in DIRECTOR.take_jobs() if job_owner(job) == mine]
    return {"jobs": jobs, "client": DIRECTOR.bridge.status(), "comfy_online": DIRECTOR.comfy.online}


@app.post("/api/takes/queue/cancel")
async def take_queue_cancel():
    return {"cancelled": await DIRECTOR.cancel_take_jobs()}


@app.post("/api/takes/generate")
async def take_generate(body: dict = Body(...)):
    try:
        current = workspace()
        if body.get("shot_id"):   # remember what this shot is generated with, in the director's own wording
            current.setups.save(str(body["shot_id"]), body)
        if body.get("prompt"):
            body = {**body, "prompt": await _english(body["prompt"], "a video generation model", body.get("provider"))}
        jobs = await DIRECTOR.queue_takes(current.inbox, current.shelf, body, current.pipeline)
        return {"queued": len(jobs), "shot": jobs[0]["shot"]}
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")), 404)
    except (BlockedError, ComfyError) as e:
        _err(e, 409)


@app.get("/api/takes/{sha}/base")
async def take_base(sha: str):
    import asyncio
    import compose
    import copy
    from urllib.parse import quote
    if sha.startswith("wf:"):  # a new setup starts from the project's workflow file
        if sha[3:] not in JOBS:
            _err(ValueError("Unknown workflow"), 404)
        try:
            loaded = await asyncio.to_thread(workspace().pipeline.require, sha[3:])
        except BlockedError as e:
            _err(e, 409)
        info = copy.deepcopy(loaded["describe"])
        for slot in info["slots"]:
            slot["url"] = f"/api/images/thumb?token={quote('input:' + slot['file'])}" if slot["exists"] else None
        return {**info, "shot": "Unsorted", "name": loaded["file"], "paid": DIRECTOR.paid_nodes(loaded["api"])}
    try:
        base = await asyncio.to_thread(INBOX.base, sha)
    except KeyError as e:
        _err(ValueError(str(e).strip("'\"")), 404)
    info = compose.describe(base["api"], base["generation"])
    files = [entry["file"] for entry in base["generation"].get("inputs") or []]
    for slot in info["slots"]:
        slot["url"] = f"/api/takes/{sha}/input/{files.index(slot['file'])}" if slot["exists"] else None
    return {**info, "shot": base["shot"], "name": base["name"], "paid": DIRECTOR.paid_nodes(base["api"])}


@app.get("/api/images")
async def images(source: str = "output"):
    try:
        return {"sources": SHELF.sources(), "images": SHELF.list(source)}
    except KeyError as e:
        _err(e, 404)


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
    for name in assets:
        v = int((WEB / name).stat().st_mtime)
        html = html.replace(f"/static/{name}", f"/static/{name}?v={v}")
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


STUDIO_ASSETS = ("style.css", "takes.css", "takes.js", "generate.js", "assist.js", "plan.js", "studio.js", "setup.js", "story.js", "i18n.js")


ONBOARD_ASSETS = ("style.css", "takes.css", "onboarding.js", "i18n.js")


@app.get("/")
async def index():
    if not ONBOARD.finished():   # Director opens only after the guided setup
        return _page("onboarding.html", ONBOARD_ASSETS)
    return _page("takes.html", STUDIO_ASSETS)


@app.get("/setup-again")
async def setup_again():
    from fastapi.responses import RedirectResponse
    ONBOARD.reopen()
    return RedirectResponse("/")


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
    """Restart Director so new settings take effect. The launcher starts it again (exit code 3)."""
    import threading
    ONBOARD.state["restart_needed"] = False
    ONBOARD.save()
    threading.Timer(0.8, lambda: os._exit(3)).start()
    return {"restarting": True}


@app.get("/takes")
async def takes_page():
    return _page("takes.html", STUDIO_ASSETS)


app.mount("/static", StaticFiles(directory=WEB), name="static")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://{CFG['host']}:{CFG['port']}/"
    if not a.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    print(f"Director app: {url}  (ComfyUI: {CFG['comfy_url']}, workflows: {CFG['workflows_dir']})")
    uvicorn.run(app, host=CFG["host"], port=CFG["port"], log_level="warning")
