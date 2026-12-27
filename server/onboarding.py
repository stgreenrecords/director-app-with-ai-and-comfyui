"""Guided setup, run by the assistant.

Director does not open until an assistant (Codex or Claude Code) is connected. Then the assistant works through the
list of requirements below with the director-onboarding skill. It reads facts with checks, changes things only
through Director's own actions (so every change is a known, logged step, and nothing it does needs the assistant
to be allowed to write outside its sandbox), reports what it is doing, and asks the person when only they can
answer. The page shows every step, what is happening now and what is left.

The assistant returns structured decisions. Director checks and executes the allowed actions for each step.
"""
from __future__ import annotations

import asyncio
import ctypes
import importlib.metadata
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx
from config import edit_config, load_config
from pipeline import IDEOGRAM_EDIT_WORKFLOW, IDEOGRAM_WORKFLOW, IMAGE_WORKFLOW, MUSIC_WORKFLOW

APP = Path(__file__).resolve().parent.parent
STATES = ("pending", "running", "done", "failed", "needs_user", "skipped", "later")

# Every requirement Director has, in the order the setup goes through them. `blocking` steps must be done (or the
# person must accept leaving them for later) before Director opens.
STEPS = [
    {"id": "assistant", "title": "Assistant connected", "blocking": True,
     "what": "Codex or Claude Code is installed, signed in and answers. Everything else in Director depends on it."},
    {"id": "system", "title": "Computer and graphics card", "blocking": False,
     "what": "Operating system, memory, free disk space and the graphics card ComfyUI will use."},
    {"id": "python", "title": "Python and Director's libraries", "blocking": True,
     "what": "Python 3.11 or newer in Director's own environment, with every library from requirements.txt."},
    {"id": "environment", "title": "Environment, paths and launcher", "blocking": False,
     "what": "Where the assistant's program is, that Director's port is free, the launcher can run, optional tools."},
    {"id": "comfyui", "title": "ComfyUI installed and running", "blocking": True,
     "what": "ComfyUI (Desktop or a manual install) is running and answers at its address."},
    {"id": "comfyui_folders", "title": "ComfyUI's folders", "blocking": True,
     "what": "Where ComfyUI keeps workflows, input and output files and extensions, written into Director's settings."},
    {"id": "bridge", "title": "Director bridge in ComfyUI", "blocking": True,
     "what": "A small ComfyUI extension that lets Director send jobs through the ComfyUI window you are signed in to."},
    {"id": "comfy_account", "title": "ComfyUI account for paid image models", "blocking": False,
     "what": "Image models such as Nano Banana run as ComfyUI API nodes and use your ComfyUI credits."},
    {"id": "workflows", "title": "Workflows for images and video", "blocking": False,
     "what": "Director's nine workflows are copied into ComfyUI (images with Nano Banana 3, two local Ideogram 4.6 "
             "image routes, LTX from a first and last frame, LTX from a first frame, LTX music video, and three MiniMax "
             "routes) and "
             "checked: their nodes and models must be installed in ComfyUI."},
    {"id": "face_models", "title": "Face models for the take check", "blocking": False,
     "what": "Two small OpenCV models that compare faces in generated takes with your character sheets."},
    {"id": "project", "title": "Your first project", "blocking": True,
     "what": "A name and a folder for the first film or trailer you work on."},
    {"id": "language", "title": "Working language", "blocking": False,
     "what": "The language Director and the assistant use with you. Any of twenty; it can be changed at any time."},
    {"id": "shortcut", "title": "Shortcut to start Director", "blocking": False,
     "what": "A desktop shortcut that starts Director (Windows)."},
    {"id": "finish", "title": "Ready", "blocking": True,
     "what": "A summary of what was set up and what is left; Director restarts once if its settings changed."},
]
STEP_IDS = [step["id"] for step in STEPS]
CONFIG_KEYS = {"comfy_url", "workflows_dir", "comfy_input_dir", "comfy_output_dir", "comfy_custom_nodes_dir",
               "claude_cli", "codex_cli", "project_root", "project_name"}
REQUIRED_PACKAGES = {"fastapi": "fastapi", "uvicorn": "uvicorn", "httpx": "httpx", "websockets": "websockets",
                     "PIL": "pillow", "numpy": "numpy", "cv2": "opencv-python-headless", "av": "av"}
# The workflows shipped with Director, one per job. They are copied into ComfyUI's workflows folder by the setup.
PACKAGED_WORKFLOWS = {
    "image": IMAGE_WORKFLOW,
    "image_ideogram": IDEOGRAM_WORKFLOW,
    "image_ideogram_edit": IDEOGRAM_EDIT_WORKFLOW,
    "video_ltx": "Director - LTX - First and Last Frame.json",
    "video_ltx_first": "Director - LTX - First Frame.json",
    "video_ltx_audio": MUSIC_WORKFLOW,
    "video_minimax": "Director - MiniMax - Reference Pictures.json",
    "video_minimax_first_last": "Director - MiniMax - First and Last Frame.json",
    "video_minimax_first": "Director - MiniMax - First Frame.json",
}
ACTION_TEXT = {   # what the person reads while an action runs
    "pip_install": "Installing Director's Python libraries. This can take a few minutes.",
    "write_config": "Saving a setting in Director's settings file: {key}.",
    "install_bridge": "Copying Director's extension into ComfyUI.",
    "install_workflows": "Copying Director's workflows into ComfyUI.",
    "fetch_face_models": "Downloading the two face models (about 37 MB).",
    "create_project": "Creating the project \"{name}\".",
    "set_language": "Saving the working language.",
    "create_shortcut": "Creating the desktop shortcut.",
}
CONNECT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["ok", "model"],
                  "properties": {"ok": {"type": "boolean"}, "model": {"type": "string"}}}
STEP_ACTIONS = {
    "python": ("pip_install",), "environment": ("write_config",), "comfyui": ("write_config",),
    "comfyui_folders": ("write_config",), "bridge": ("install_bridge",), "workflows": ("install_workflows",),
    "face_models": ("fetch_face_models",), "project": ("create_project",), "language": ("set_language",),
    "shortcut": ("create_shortcut",),
}
STEP_SETTINGS = {"environment": {"claude_cli", "codex_cli"}, "comfyui": {"comfy_url"},
                 "comfyui_folders": {"workflows_dir", "comfy_input_dir", "comfy_output_dir", "comfy_custom_nodes_dir"}}
SETUP_FIELDS = ("action", "key", "value", "name", "folder", "code", "detail", "field")
SETUP_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["decision", *SETUP_FIELDS, "options"],
    "properties": {
        "decision": {"type": "string", "enum": ["action", "ask", "done", "later", "skipped", "failed"]},
        **{key: {"type": "string"} for key in SETUP_FIELDS},
        "options": {"type": "array", "items": {"type": "string"}},
    },
}
INSTALL_HELP = {
    "claude": "Install Claude Code from https://claude.com/claude-code (the desktop app includes it, or run "
              "'npm install -g @anthropic-ai/claude-code' with Node.js 18 or newer). Then open a terminal, run 'claude' "
              "once and sign in. Press Connect again afterwards.",
    "codex": "Install Codex from https://developers.openai.com/codex (the desktop app includes it, or run "
             "'npm install -g @openai/codex' with Node.js 18 or newer). Then open a terminal, run 'codex' once and sign "
             "in. Press Connect again afterwards.",
}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _run(command: list[str], timeout: int = 20) -> tuple[int, str]:
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="replace")
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return -1, str(error)


def _memory_gb() -> float | None:
    try:
        if sys.platform == "win32":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("free", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                            ("page_free", ctypes.c_ulonglong), ("virtual_total", ctypes.c_ulonglong),
                            ("virtual_free", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]
            status = Status()
            status.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return round(status.total / 2 ** 30, 1)
        if Path("/proc/meminfo").is_file():
            kb = int(re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1))
            return round(kb / 2 ** 20, 1)
        code, out = _run(["sysctl", "-n", "hw.memsize"])
        return round(int(out) / 2 ** 30, 1) if code == 0 else None
    except Exception:
        return None


def _free_gb(path) -> float | None:
    path = Path(path)
    while not path.exists() and path.parent != path:
        path = path.parent
    try:
        return round(shutil.disk_usage(path).free / 2 ** 30, 1)
    except OSError:
        return None


class Onboarding:
    def __init__(self, ctx):
        """ctx: object with cfg, assistant, director, projects, workspace (callable), language, config_path, port."""
        self.ctx = ctx
        self.file = Path(ctx.cfg["data_dir"]) / "onboarding.json"
        self.lock = threading.RLock()
        try:
            self.state = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}
        self.state.setdefault("assistant", {"provider": None, "connected": False})
        self.state.setdefault("steps", {})
        for step in STEP_IDS:
            self.state["steps"].setdefault(step, {"state": "pending", "detail": "", "updated": None})
        self.state.setdefault("question", None)
        self.state.setdefault("answers", [])
        self.state.setdefault("now", "")
        self.state.setdefault("log", [])
        self.state.setdefault("run", {"state": "idle"})
        self.state.setdefault("finished", None)
        self.state.setdefault("restart_needed", False)
        self.state.setdefault("language_pending", None)
        if self.state["run"].get("state") == "running":   # Director was restarted while a run was going
            self.state["run"].update(state="stopped", error="Director restarted during the setup")
        self.process = None
        self.save()

    # ------------------------------------------------------------------ state
    def save(self):
        with self.lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            temp = self.file.with_suffix(".tmp")
            temp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temp, self.file)

    def finished(self) -> bool:
        return bool(self.state.get("finished"))

    def view(self) -> dict:
        steps = [{**spec, **self.state["steps"][spec["id"]]} for spec in STEPS]
        done = sum(1 for s in steps if s["state"] in ("done", "skipped", "later"))
        return {**{k: v for k, v in self.state.items() if k != "steps"}, "steps": steps, "done": done,
                "total": len(steps), "providers": self.ctx.assistant.providers(),
                "install_help": INSTALL_HELP, "director_url": f"http://127.0.0.1:{self.ctx.port}"}

    def note(self, text: str):
        with self.lock:
            self.state["now"] = text
            self.state["log"] = (self.state["log"] + [{"at": now(), "text": text}])[-200:]
            self.save()

    def set_step(self, step: str, state: str, detail: str = ""):
        if step not in STEP_IDS:
            raise ValueError(f"Unknown step {step}")
        if state not in STATES:
            raise ValueError(f"Unknown state {state}")
        with self.lock:
            self.state["steps"][step] = {"state": state, "detail": str(detail)[:2000], "updated": now()}
            if state == "running":
                self.state["now"] = f"{next(s['title'] for s in STEPS if s['id'] == step)}: {detail}" if detail else \
                    next(s["title"] for s in STEPS if s["id"] == step)
            self.state["log"] = (self.state["log"] + [{"at": now(), "text": f"[{step}] {state}: {detail}".strip()}])[-200:]
            self.save()
        return self.view()

    def ask(self, step: str, text: str, options: list[str], field: str | None):
        if step not in STEP_IDS:
            raise ValueError(f"Unknown step {step}")
        with self.lock:
            self.state["question"] = {"step": step, "text": str(text)[:3000], "options": [str(o)[:200] for o in options][:8],
                                      "field": field, "asked": now()}
            self.state["steps"][step].update(state="needs_user", updated=now())
            self.save()
        return self.view()

    def answer(self, text: str) -> dict:
        with self.lock:
            question = self.state.get("question")
            if not question:
                raise ValueError("There is no open question")
            self.state["answers"].append({"step": question["step"], "question": question["text"],
                                          "answer": str(text)[:2000], "at": now()})
            self.state["question"] = None
            self.state["steps"][question["step"]].update(state="pending", updated=now())
            self.save()
        return self.view()

    def answered(self, text: str) -> dict:
        """Record the answer and carry on: start a run, or let the run that is still ending start the next one."""
        self.answer(text)
        with self.lock:
            if self.state["run"].get("state") == "running":
                self.state["run"]["again"] = True
                self.save()
                return self.view()
        return self.start_run()

    # ------------------------------------------------------------------ step 1: the assistant
    def connect(self, provider: str) -> dict:
        paths = self.ctx.assistant.paths(refresh=True)
        if provider not in paths:
            raise ValueError("Choose Codex or Claude Code")
        if not paths[provider]:
            raise ValueError(f"{'Claude Code' if provider == 'claude' else 'Codex'} was not found on this computer. "
                             + INSTALL_HELP[provider])
        self.note(f"Asking {'Claude Code' if provider == 'claude' else 'Codex'} for a first answer...")
        started = time.time()
        result = self.ctx.assistant.run(provider, "This is a connection test from the Director app. Answer with ok set "
                                        "to true and model set to the name of the model you are.", [], CONNECT_SCHEMA, 240)
        if not result["data"].get("ok"):
            raise ValueError("The assistant answered, but not with the expected test answer")
        with self.lock:
            self.state["assistant"] = {"provider": provider, "connected": True, "path": paths[provider],
                                       "model": str(result["data"].get("model") or "")[:80], "checked_at": now(),
                                       "seconds": round(time.time() - started)}
            self.state["steps"]["assistant"] = {"state": "done", "updated": now(),
                                                "detail": f"{'Claude Code' if provider == 'claude' else 'Codex'} answered "
                                                          f"in {round(time.time() - started)} s from {paths[provider]}"}
            self.save()
        self.note("Assistant connected.")
        return self.view()

    # ------------------------------------------------------------------ the assistant's run
    def agent_request(self) -> str:
        skill_dir = APP / "skills" / "director-onboarding"
        skill = []
        for path in [skill_dir / "SKILL.md", *sorted((skill_dir / "references").glob("*.md"))]:
            text = re.sub(r"\A---.*?---\s*", "", path.read_text(encoding="utf-8"), flags=re.S).strip()
            skill += [f"### {path.relative_to(skill_dir).as_posix()}", "", text, ""]
        python = Path(sys.executable)
        view = self.view()
        state = {"steps": [{k: s[k] for k in ("id", "title", "blocking", "state", "detail")} for s in view["steps"]],
                 "answers": view["answers"], "open_question": view["question"]}
        return "\n".join([
            "You are advising Director's setup for the person who installed it. Director runs the checks and actions. "
            "Return a single structured decision for the current step. The onboard.py examples below describe the same "
            "operations for a human using the terminal. Return the decision as data without running commands.", "",
            f"Director's folder (your working folder): {APP}",
            f"Director's Python: {python}",
            f"Operating system: {platform.platform()}", "",
            "Current state of the setup (continue from here; never redo a step that is done unless a check says it "
            "broke; use the person's answers):", json.dumps(state, ensure_ascii=False, indent=1), "",
            "## The director-onboarding skill", "", *skill])

    def start_run(self) -> dict:
        with self.lock:
            if not self.state["assistant"].get("connected"):
                raise ValueError("Connect an assistant first")
            if self.state["run"].get("state") == "running":
                raise ValueError("The setup is already running")
            if self.state.get("question"):
                raise ValueError("Answer the open question first")
            self.state["run"] = {"state": "running", "started": now(), "finished": None, "error": None, "runs":
                                 self.state["run"].get("runs", 0) + 1}
            self.save()
        threading.Thread(target=self._run_agent, daemon=True).start()
        return self.view()

    def _run_agent(self):
        provider = self.state["assistant"]["provider"]
        error, tail = None, ""
        try:
            tail = asyncio.run(self._guide(provider))
        except Exception as problem:   # the run is over either way; what is left shows on the page
            error = f"{type(problem).__name__}: {problem}"
        with self.lock:
            open_steps = [s for s in STEP_IDS if self.state["steps"][s]["state"] in ("pending", "running", "failed")]
            state = "waiting" if self.state.get("question") else "finished" if self.state.get("finished") else \
                "stopped" if open_steps or error else "finished"
            again = self.state["run"].pop("again", False) and not self.state.get("question") \
                and not self.state.get("finished") and not error
            self.state["run"].update(state=state, finished=now(), error=error, output_tail=str(tail)[-1500:])
            for step in STEP_IDS:   # a step the assistant left "running" did not finish
                if self.state["steps"][step]["state"] == "running":
                    self.state["steps"][step]["state"] = "pending"
            self.save()
        if again:   # the person answered while this run was still ending
            self.start_run()

    async def _guide(self, provider: str) -> str:
        for step in STEP_IDS[1:-1]:
            if self.state["steps"][step]["state"] in ("done", "skipped", "later"):
                continue
            previous = ""
            for _ in range(10):
                facts = self.check(step)
                if step == "comfyui_folders" and facts.get("ready"):
                    self.set_step(step, "done", "Verified all four ComfyUI folders in Director's settings.")
                    break
                self.set_step(step, "running", self.state["steps"][step].get("detail") or f"Checking {step}")
                prompt = "\n".join([
                    self.agent_request(), f"Current step: {step}.", f"Facts: {json.dumps(facts, default=str)}",
                    f"Previous action result: {previous}",
                    f"Allowed actions: {', '.join(STEP_ACTIONS.get(step, ())) or 'none'}.",
                    f"Allowed settings: {', '.join(sorted(STEP_SETTINGS.get(step, ()))) or 'none'}.",
                    "Choose action to apply an allowed change, ask to ask the director one question, "
                    "or done, later, skipped, or failed to report the result. Put user-facing text in detail. "
                    "Use empty strings and an empty options list for fields you do not need.",
                ])
                result = await asyncio.to_thread(self.ctx.assistant.run, provider, prompt, [], SETUP_SCHEMA, 300)
                data = result["data"]
                decision = data["decision"]
                detail = data.get("detail", "")[:3000]
                if decision == "ask":
                    if not detail:
                        raise ValueError("The setup assistant returned an empty question")
                    self.ask(step, detail, data.get("options") or [], data.get("field") or None)
                    return detail
                if decision == "action":
                    previous = json.dumps(await self._guided_action(step, data, facts), default=str)[:4000]
                    continue
                if decision not in ("done", "later", "skipped", "failed"):
                    raise ValueError("The setup assistant returned an unknown decision")
                self.set_step(step, decision, detail)
                break
            else:
                self.set_step(step, "failed", "Setup could not resolve this step after repeated checks")
        self.finish()
        return "Guided setup finished."

    async def _guided_action(self, step: str, data: dict, facts: dict) -> dict:
        action = data.get("action")
        if action not in STEP_ACTIONS.get(step, ()):
            raise ValueError("That action is outside the current setup step")
        if action == "write_config":
            key, value = data.get("key"), data.get("value")
            if key not in STEP_SETTINGS.get(step, ()):
                raise ValueError("That setting is outside the current setup step")
            answers = {a["answer"].strip() for a in self.state["answers"] if a["step"] == step}
            found = facts.get("found_from_comfyui") or {}
            if value != found.get(key) and value not in answers:
                raise ValueError("Use the detected setting or ask the director to supply its value")
            args = {"key": key, "value": value}
        elif action == "create_project":
            answers = {a["answer"].strip() for a in self.state["answers"] if a["step"] == step}
            name, folder = data.get("name", "").strip(), data.get("folder", "").strip()
            if name not in answers or (folder and folder not in answers):
                raise ValueError("Use a project name and folder confirmed by the director")
            args = {"name": name, "folder": folder}
        elif action == "set_language":
            args = {"code": data.get("code")}
        else:
            args = {}
        return await self.action(action, args)

    # ------------------------------------------------------------------ checks: facts for the assistant
    def check(self, step: str) -> dict:
        method = getattr(self, f"_check_{step}", None)
        if method is None:
            raise ValueError(f"No check for {step}")
        return method()

    def _check_assistant(self):
        return {"connected": self.state["assistant"].get("connected"), **self.state["assistant"],
                "found": self.ctx.assistant.providers()}

    def _check_system(self):
        code, gpu = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
        gpus = [dict(zip(("name", "memory", "driver"), [part.strip() for part in line.split(",")]))
                for line in gpu.splitlines() if code == 0 and line.strip()]
        cfg = self.ctx.cfg
        return {"os": platform.platform(), "machine": platform.machine(), "cpus": os.cpu_count(), "memory_gb": _memory_gb(),
                "nvidia_gpus": gpus, "nvidia_smi": "found" if code == 0 else "not found",
                "free_gb": {"director": _free_gb(APP), "projects": _free_gb(cfg["project_root"]),
                            "comfy_output": _free_gb(cfg["comfy_output_dir"])},
                "guide": "Local video models (LTX, MiniMax) need an NVIDIA card; 16 GB of video memory is what Director "
                         "was tested with, 12 GB works with smaller settings. Paid image models run in the cloud and need "
                         "no card. Keep at least 30 GB free for models and takes."}

    def _check_python(self):
        packages = {}
        for module, package in REQUIRED_PACKAGES.items():
            found = importlib.util.find_spec(module) is not None
            try:
                version = importlib.metadata.version(package if package != "opencv-python-headless" else "opencv-python-headless")
            except importlib.metadata.PackageNotFoundError:
                version = None
                if module == "cv2" and found:
                    for name in ("opencv-python", "opencv-contrib-python", "opencv-contrib-python-headless"):
                        try:
                            version = importlib.metadata.version(name)
                            break
                        except importlib.metadata.PackageNotFoundError:
                            pass
            packages[package] = {"installed": found, "version": version}
        face_api = False
        if packages["opencv-python-headless"]["installed"]:
            try:
                import cv2
                face_api = hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF")
            except Exception:
                face_api = False
        return {"python": sys.version.split()[0], "executable": sys.executable,
                "own_environment": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
                "version_ok": sys.version_info >= (3, 11), "packages": packages, "opencv_face_api": face_api,
                "missing": [p for p, info in packages.items() if not info["installed"]],
                "fix": "run the action pip_install"}

    def _check_environment(self):
        paths = self.ctx.assistant.paths(refresh=True)
        on_path = {name: shutil.which(name) for name in ("claude", "codex", "git", "node", "npm", "nvidia-smi")}
        policy = None
        if sys.platform == "win32":
            code, out = _run(["powershell", "-NoProfile", "-Command", "Get-ExecutionPolicy -Scope CurrentUser"])
            policy = out if code == 0 else None
        config_path = Path(self.ctx.config_path)
        return {"assistant_programs": paths, "on_path": on_path,
                "config_file": str(config_path), "config_exists": config_path.is_file(),
                "config_writable": os.access(config_path if config_path.exists() else config_path.parent, os.W_OK),
                "director_port": self.ctx.port, "launchers": {n: (APP / n).is_file() for n in
                                                               ("start.bat", "start.ps1", "start.sh", "install.ps1", "install.sh")},
                "powershell_execution_policy_current_user": policy,
                "environment_variables_used": {name: os.environ.get(name) for name in
                                               ("DIRECTOR_CONFIG", "CLAUDE_CLI", "CODEX_CLI", "DIRECTOR_REVIEW_PYTHON",
                                                "DIRECTOR_FACE_MODELS", "PYTHONUTF8")},
                "guide": "Director needs no system-wide environment variables: its launcher sets what it needs. It finds "
                         "the assistant's program on PATH or in the usual install folders; if it is somewhere else, save "
                         "its full path with write_config claude_cli or codex_cli. start.bat runs start.ps1 with "
                         "-ExecutionPolicy Bypass for that one script, so the execution policy does not need changing."}

    def _comfy(self, path: str):
        url = self.ctx.cfg["comfy_url"].rstrip("/") + path
        try:
            response = httpx.get(url, timeout=6)
            response.raise_for_status()
            return response.json()
        except Exception as error:
            return {"error": f"{type(error).__name__}: {error}"}

    def _desktop_installs(self) -> list[dict]:
        found = []
        roots = [os.environ.get("APPDATA", ""), os.path.expanduser("~/Library/Application Support"), os.path.expanduser("~/.config")]
        for root in roots:
            for name in ("ComfyUI", "Comfy Desktop", "comfyui-electron"):
                config = Path(root) / name / "config.json"
                if config.is_file():
                    try:
                        data = json.loads(config.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        continue
                    found.append({"config": str(config), "basePath": data.get("basePath")})
        return found

    def _check_comfyui(self):
        stats = self._comfy("/api/system_stats")
        running = "error" not in stats
        system = stats.get("system", {}) if running else {}
        return {"url": self.ctx.cfg["comfy_url"], "running": running, "error": stats.get("error"),
                "version": system.get("comfyui_version"), "frontend": system.get("required_frontend_version"),
                "python": system.get("python_version"), "devices": [
                    {"name": d.get("name"), "vram_gb": round((d.get("vram_total") or 0) / 2 ** 30, 1)}
                    for d in stats.get("devices", [])] if running else [],
                "desktop_installs_found": self._desktop_installs(),
                "guide": "If ComfyUI is not running, ask the person to start it (Desktop: open the ComfyUI app). If it runs "
                         "at another address, save it with write_config comfy_url. Without ComfyUI nothing can be generated."}

    def _check_comfyui_folders(self):
        stats, folders = self._comfy("/api/system_stats"), self._comfy("/internal/folder_paths")
        if "error" in stats:
            return {"running": False, "error": stats["error"]}
        argv = stats.get("system", {}).get("argv", [])

        def arg(name):
            return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None

        custom = (folders.get("custom_nodes") or [None])[0] if isinstance(folders, dict) else None
        base = arg("--base-directory") or (str(Path(custom).parent) if custom else None)
        found = {"comfy_custom_nodes_dir": custom,
                 "comfy_input_dir": arg("--input-directory") or (str(Path(base) / "input") if base else None),
                 "comfy_output_dir": arg("--output-directory") or (str(Path(base) / "output") if base else None),
                 "workflows_dir": str(Path(arg("--user-directory") or (Path(base) / "user")) / "default" / "workflows")
                 if base else None}
        # Setup saves paths for the next launch while the running Director still uses its startup configuration.
        config_path = Path(self.ctx.config_path)
        cfg = load_config(config_path) if config_path.is_file() else self.ctx.cfg
        configured = {key: cfg.get(key) for key in found}
        exists = {key: bool(folder and Path(folder).is_dir()) for key, folder in found.items()}
        matches = {key: bool(folder and configured[key]) and Path(configured[key]).resolve() == Path(folder).resolve()
                   for key, folder in found.items()}
        return {"found_from_comfyui": found, "exists": exists, "configured": configured, "matches": matches,
                "ready": all(exists.values()) and all(matches.values()),
                "comfyui_arguments": argv,
                "guide": "Write each found folder into Director's settings with write_config (it takes effect when Director "
                         "restarts at the end of the setup). If a folder is missing, ComfyUI creates it when it first "
                         "saves something there; a missing workflows folder means no workflow was saved yet."}

    def _bridge_target(self) -> Path | None:
        custom = self.ctx.cfg.get("comfy_custom_nodes_dir")
        if not custom or "comfy-not-set" in str(custom):
            found = self._check_comfyui_folders().get("found_from_comfyui", {}).get("comfy_custom_nodes_dir")
            custom = found
        return Path(custom) / "Director_Bridge" if custom else None

    def _check_bridge(self):
        target = self._bridge_target()
        installed = bool(target and (target / "web" / "director_bridge.js").is_file())
        url = None
        if installed:
            try:
                url = json.loads((target / "web" / "director.json").read_text(encoding="utf-8")).get("director")
            except (OSError, ValueError):
                url = None
        client = self.ctx.director.bridge.status()
        return {"installed": installed, "folder": str(target) if target else None, "points_at": url,
                "should_point_at": f"http://127.0.0.1:{self.ctx.port}", "connected": client["connected"],
                "guide": "Install with the action install_bridge. ComfyUI loads extensions only when it starts, so the "
                         "person must restart ComfyUI once and keep its window open (it may be minimised). When the "
                         "window has loaded, connected becomes true within a few seconds; a window in the background can "
                         "take up to a minute."}

    def _check_comfy_account(self):
        return {"checkable": False, "guide": "Director cannot see whether the person is signed in to ComfyUI; ask them. "
                                             "Signing in happens in the ComfyUI window (the account button), never in "
                                             "Director, and Director never sees the password or the credits."}

    def _workflows_target(self) -> Path | None:
        """ComfyUI's workflows folder: from Director's settings, or as ComfyUI itself reports it."""
        folder = self.ctx.cfg.get("workflows_dir")
        if not folder or "comfy-not-set" in str(folder):
            folder = self._check_comfyui_folders().get("found_from_comfyui", {}).get("workflows_dir")
        return Path(folder) if folder else None

    def _packaged(self) -> list[dict]:
        target = self._workflows_target()
        rows = []
        for role, name in PACKAGED_WORKFLOWS.items():
            source, there = APP / "workflows" / name, (target / name) if target else None
            if there is None or not there.is_file():
                state = "not installed"
            elif there.read_bytes() == source.read_bytes():
                state = "installed"
            else:
                state = "installed, changed in ComfyUI since (yours is kept)"
            rows.append({"job": role, "file": name, "state": state})
        return rows

    def _check_workflows(self):
        current = self.ctx.workspace()
        target = self._workflows_target()
        result = {"folder": str(target) if target else None, "packaged": self._packaged(),
                  "settings_point_at_folder": bool(target) and Path(str(self.ctx.cfg["workflows_dir"])).resolve() == target.resolve(),
                  "guide": "Install Director's workflows with the action install_workflows: it copies the files that are "
                           "not there yet, never replaces a file the person changed, and makes them the project's "
                           "defaults. The health check below reads ComfyUI's workflows folder and needs ComfyUI "
                           "running. Problems it can report: a missing node (install it in "
                           "ComfyUI: Manager, Install missing custom nodes, or update ComfyUI) or a missing model file "
                           "(open the workflow in ComfyUI once: it lists the missing models with download buttons; LTX "
                           "and MiniMax models are large, tens of GB). The Nano Banana image workflow is a paid API "
                           "node and needs no local model; the two Ideogram 4.6 image workflows are the free alternative "
                           "and need about 20 GB of local models. Missing models do not block the setup: mark the step later and say exactly "
                           "which workflow needs which model. The Setup page in Director shows the same checks."}
        try:
            pipeline = current.pipeline
            if target and not result["settings_point_at_folder"]:
                found = self._check_comfyui_folders().get("found_from_comfyui", {})
                cfg = dict(self.ctx.cfg)
                cfg.update(workflows_dir=str(target), comfy_input_dir=found.get("comfy_input_dir") or cfg.get("comfy_input_dir"))
                choices = {**{r: n for r, n in PACKAGED_WORKFLOWS.items() if (target / n).is_file()},
                           **(current.project.get("workflows") or {})}
                pipeline = type(pipeline)(cfg, pipeline.comfy, choices)
            reports = pipeline.health()
            result["files_in_folder"] = pipeline.files()[:200]
            result["jobs"] = [{k: r.get(k) for k in ("role", "label", "file", "status", "problems", "wires", "paid", "models")}
                              for r in reports if not r.get("optional")]
        except Exception as error:
            result["health_error"] = str(error)
        return result

    def _check_face_models(self):
        folder = APP / "tools" / "models" / "face"
        files = {name: (folder / name).is_file() for name in ("face_detection_yunet_2023mar.onnx",
                                                              "face_recognition_sface_2021dec.onnx")}
        return {"folder": str(folder), "files": files, "ready": all(files.values()),
                "download": "about 37 MB from the OpenCV model zoo on GitHub; run the action fetch_face_models"}

    def _check_project(self):
        projects = self.ctx.projects.list()
        current = self.ctx.workspace()
        story = current.story.load()
        return {"projects": [{k: p.get(k) for k in ("id", "name", "root")} for p in projects],
                "current": current.project["id"], "placeholder_unused": len(projects) == 1 and not story["idea"].strip()
                and not story["shots"], "default_parent": str(Path.home() / "Director Projects")}

    def _check_language(self):
        state = self.ctx.language.state()
        return {"current": state["code"], "languages": [f"{l['code']}: {l['name']}" for l in state["languages"]],
                "pending": self.state.get("language_pending"),
                "guide": "Ask which language the person wants to work in. If it is not English, save it with the action "
                         "set_language; Director translates everything with the assistant right after the setup."}

    def _check_shortcut(self):
        desktop = Path(os.path.expanduser("~")) / "Desktop"
        return {"windows": sys.platform == "win32", "desktop": str(desktop),
                "exists": (desktop / "Director.lnk").is_file()}

    def _check_finish(self):
        view = self.view()
        return {"steps": [{k: s[k] for k in ("id", "state", "blocking", "detail")} for s in view["steps"]],
                "restart_needed": self.state.get("restart_needed"),
                "blocking_not_done": [s["id"] for s in view["steps"] if s["blocking"] and s["id"] != "finish"
                                      and s["state"] not in ("done", "later", "skipped")]}

    # ------------------------------------------------------------------ actions: the only way the setup changes things
    async def action(self, name: str, args: dict) -> dict:
        if name not in ACTION_TEXT:
            raise ValueError(f"Unknown action {name}")
        method = getattr(self, f"_do_{name}")
        self.note(ACTION_TEXT.get(name, name).format(**{"key": "", "name": "", **{k: str(v) for k, v in args.items()}}))
        result = method(**args)
        if asyncio.iscoroutine(result):
            result = await result
        return result

    def _do_write_config(self, key: str, value: str):
        if key not in CONFIG_KEYS:
            raise ValueError(f"{key} cannot be set by the setup")
        path = Path(self.ctx.config_path)
        with edit_config(path) as settings:
            settings[key] = value
        if key == "comfy_url":
            self.ctx.cfg["comfy_url"] = value
        with self.lock:
            self.state["restart_needed"] = True
            self.save()
        return {"saved": key, "value": value, "takes_effect": "when Director restarts at the end of the setup"}

    def _do_pip_install(self):
        code, out = _run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r",
                          str(APP / "requirements.txt")], timeout=1800)
        return {"ok": code == 0, "output_tail": out[-2500:]}

    def _do_install_bridge(self):
        target = self._bridge_target()
        if not target:
            raise ValueError("ComfyUI's extension folder is not known yet; run the comfyui_folders step first")
        source = APP / "bridge"
        target.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        settings = {"director": f"http://127.0.0.1:{self.ctx.port}", "pairing": self.ctx.bridge_token}
        (target / "web" / "director.json").write_text(json.dumps(settings) + "\n",
                                                      encoding="utf-8")
        return {"installed": str(target), "points_at": f"http://127.0.0.1:{self.ctx.port}",
                "next": "ComfyUI must be restarted once to load it"}

    def _use_packaged(self, project: dict, target: Path) -> dict:
        """Make the packaged workflows the project's defaults for every job it has no choice for yet."""
        chosen = dict(project.get("workflows") or {})
        for role, name in PACKAGED_WORKFLOWS.items():
            if not chosen.get(role) and (target / name).is_file():
                chosen[role] = name
        self.ctx.projects.update(project["id"], workflows=chosen)
        return chosen

    def _do_install_workflows(self):
        target = self._workflows_target()
        if not target:
            raise ValueError("ComfyUI's workflows folder is not known yet; run the comfyui_folders step first")
        target.mkdir(parents=True, exist_ok=True)
        copied, kept = [], []
        for name in PACKAGED_WORKFLOWS.values():
            source, there = APP / "workflows" / name, target / name
            if not there.exists():
                shutil.copyfile(source, there)
                copied.append(name)
            elif there.read_bytes() != source.read_bytes():
                kept.append(name)   # the person changed it in ComfyUI: theirs stays
        defaults = {p["name"]: self._use_packaged(p, target) for p in self.ctx.projects.list()}
        with self.lock:
            self.state["restart_needed"] = True
            self.save()
        return {"folder": str(target), "copied": copied, "already_there_and_changed_kept": kept,
                "project_defaults": defaults, "takes_effect": "when Director restarts at the end of the setup",
                "next": "In ComfyUI the files appear under Workflows (refresh the list). Run check workflows now."}

    def _do_fetch_face_models(self):
        code, out = _run([sys.executable, str(APP / "tools" / "take_review.py"), "fetch-face-models"], timeout=900)
        return {"ok": code == 0, "output_tail": out[-1500:], **self._check_face_models()}

    def _do_create_project(self, name: str, folder: str = ""):
        name = " ".join(str(name).split())
        folder = folder or str(Path.home() / "Director Projects" / name)
        before = self._check_project()
        project = self.ctx.projects.add(name, folder, "")
        if before["placeholder_unused"]:   # the empty first project made at install goes; its folder stays on disk
            try:
                self.ctx.projects.remove(before["projects"][0]["id"])
            except (ValueError, KeyError):
                pass
        self.ctx.projects.switch(project["id"])
        project["language"] = self.ctx.language.saved["code"]
        self.ctx.projects.file.save()
        target = self._workflows_target()
        if target:
            self._use_packaged(project, target)
        return {"created": {k: project.get(k) for k in ("id", "name", "root")}}

    def _do_set_language(self, code: str):
        names = {l["code"]: l["name"] for l in self.ctx.language.state()["languages"]}
        if code not in names:
            raise ValueError("Unknown language code")
        with self.lock:
            self.state["language_pending"] = code if code != self.ctx.language.saved["code"] else None
            self.save()
        return {"language": names[code], "when": "translated with the assistant right after the setup"}

    def _do_create_shortcut(self):
        if sys.platform != "win32":
            return {"ok": False, "reason": "only on Windows; start Director with ./start.sh"}
        desktop = Path(os.path.expanduser("~")) / "Desktop"
        link, target = desktop / "Director.lnk", APP / "start.bat"
        script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = $env:TARGET; "
                  "$s.WorkingDirectory = $env:WORKDIR; $s.Description = 'Start Director'; $s.Save()")
        env = {**os.environ, "LINK": str(link), "TARGET": str(target), "WORKDIR": str(APP)}
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, env=env,
                              timeout=60)
        return {"ok": proc.returncode == 0 and link.is_file(), "shortcut": str(link), "error": proc.stderr[-400:]}

    def finish(self) -> dict:
        view = self.view()
        missing = [s["title"] for s in view["steps"] if s["blocking"] and s["id"] != "finish"
                   and s["state"] not in ("done", "later", "skipped")]
        if missing:
            raise ValueError("These steps are not done yet: " + ", ".join(missing))
        with self.lock:
            self.state["steps"]["finish"] = {"state": "done", "detail": "Setup complete", "updated": now()}
            self.state["finished"] = now()
            self.state["now"] = "Setup complete."
            self.save()
        return self.view()

    def reopen(self) -> dict:
        with self.lock:
            self.state["finished"] = None
            for step in STEP_IDS:
                if step != "assistant":
                    self.state["steps"][step] = {"state": "pending", "detail": "", "updated": now()}
            self.state["question"] = None
            self.state["run"] = {"state": "idle"}
            self.save()
        return self.view()
