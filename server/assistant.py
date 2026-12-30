"""Ask Codex or Claude Code for structured help. The user picks the provider for every request.

Both run as their own command-line tool with the user's existing sign-in, in an empty temporary
folder, with images attached and a JSON schema for the answer. Director passes no credentials.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from config import edit_config
import usage_log

PROVIDERS = {"codex": "Codex", "claude": "Claude Code"}
MODEL_OPTIONS = {
    "codex": {
        "gpt-6.3-astra": "GPT-6.3 Astra",
        "gpt-6.2-sol": "GPT-6.2 Sol", "gpt-6.2-astra": "GPT-6.2 Astra",
        "gpt-6.1-sol": "GPT-6.1 Sol", "gpt-6.1-terra": "GPT-6.1 Terra",
        "gpt-6-astra": "GPT-6 Astra", "gpt-6-luna": "GPT-6 Luna",
    },
    "claude": {"sonnet": "Sonnet", "opus": "Opus", "haiku": "Haiku", "fable": "Fable",
               "claude-fable-5-2": "Fable 5.2"},
}
EFFORT_LEVELS = {
    "codex": ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"),
    "claude": ("low", "medium", "high", "xhigh", "max"),
}
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]*(?:\[[A-Za-z0-9._+\-]+\])?")


class AssistantError(RuntimeError):
    pass


def _find_codex(cfg) -> str | None:
    for candidate in (cfg.get("codex_cli"), os.environ.get("CODEX_CLI"), shutil.which("codex")):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    try:  # the Codex desktop app ships the CLI inside its package; the folder changes with each update
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-AppxPackage -Name 'OpenAI.Codex' | Sort-Object Version -Descending | Select-Object -First 1).InstallLocation"],
            capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    path = Path(out) / "app" / "resources" / "codex.exe" if out else None
    return str(path) if path and path.is_file() else None


def _find_claude(cfg) -> str | None:
    for candidate in (cfg.get("claude_cli"), os.environ.get("CLAUDE_CLI"), shutil.which("claude")):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    local = os.environ.get("LOCALAPPDATA", "")
    found = glob.glob(os.path.join(local, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe")) + \
        glob.glob(os.path.join(os.path.expanduser("~"), ".local", "bin", "claude*"))
    found = [p for p in found if Path(p).is_file()]
    return max(found, key=os.path.getmtime) if found else None


class Assistant:
    def __init__(self, cfg):
        self.cfg = cfg
        self._paths: dict[str, str | None] | None = None

    def paths(self, refresh=False) -> dict:
        if self._paths is None or refresh:
            self._paths = {"codex": _find_codex(self.cfg), "claude": _find_claude(self.cfg)}
        return self._paths

    def providers(self) -> list[dict]:
        paths = self.paths()
        return [{"id": key, "label": label, "available": bool(paths[key]), "path": paths[key]}
                for key, label in PROVIDERS.items()]

    def settings(self, provider: str) -> dict:
        cfg = self.cfg.copy()
        return {"model": (cfg.get("assistant_models") or {}).get(provider) or "",
                "reasoning_effort": cfg.get(f"{provider}_reasoning_effort") or "",
                "model_options": [{"value": value, "label": label} for value, label in MODEL_OPTIONS[provider].items()],
                "effort_options": EFFORT_LEVELS[provider]}

    def save_settings(self, path: Path, provider: str, model, effort) -> dict:
        if provider not in PROVIDERS:
            raise ValueError("Choose Codex or Claude Code.")
        if not isinstance(model, str) or not isinstance(effort, str):
            raise ValueError("Enter a model name and choose a reasoning effort. Blank values use CLI defaults.")
        model, effort = model.strip(), effort.strip()
        if model and (len(model) > 160 or not MODEL_NAME.fullmatch(model)):
            raise ValueError("Enter a model name or alias supported by the assistant's command-line tool.")
        if effort and effort not in EFFORT_LEVELS[provider]:
            raise ValueError("Choose a reasoning effort offered for this assistant.")

        effort_key = f"{provider}_reasoning_effort"
        with edit_config(path) as settings:
            models = settings.get("assistant_models") or {}
            if not isinstance(models, dict):
                raise ValueError("The assistant models setting must be an object.")
            if model:
                models[provider] = model
            else:
                models.pop(provider, None)
            settings["assistant_models"] = models
            if effort:
                settings[effort_key] = effort
            else:
                settings.pop(effort_key, None)
        self.cfg.update({"assistant_models": models, effort_key: effort or None})
        return self.settings(provider)

    def run(self, provider: str, prompt: str, images: list[Path], schema: dict, timeout: int = 420,
            *, profile: dict | None = None) -> dict:
        """-> {"data": answer matching the schema, "provider", "model"}"""
        if provider not in PROVIDERS:
            raise AssistantError("Choose Codex or Claude Code")
        path = self.paths().get(provider) or self.paths(refresh=True).get(provider)
        if not path:
            raise AssistantError(f"{PROVIDERS[provider]} was not found on this computer")
        settings = profile or self.settings(provider)
        model = settings["model"] or None
        with tempfile.TemporaryDirectory(prefix="director-assist-") as folder:
            job = Path(folder)
            names = []
            for index, image in enumerate(images):
                target = job / f"image-{index + 1}{Path(image).suffix.lower()}"
                shutil.copyfile(image, target)
                names.append(target.name)
            runner = self._codex if provider == "codex" else self._claude
            def invoke(cli, retry):
                with usage_log.attempt(self.cfg.get("data_dir"), provider, model, settings["reasoning_effort"], retry):
                    return runner(cli, job, prompt, names, schema, model, timeout, settings["reasoning_effort"])
            try:
                try:
                    data = invoke(path, False)
                except FileNotFoundError:
                    # The tool was updated while Director was running: its folder is named after its version,
                    # so the path found earlier is gone. Look for it again and try once more.
                    fresh = self.paths(refresh=True).get(provider)
                    if not fresh or fresh == path:
                        raise AssistantError(f"{PROVIDERS[provider]} was not found on this computer") from None
                    try:
                        data = invoke(fresh, True)
                    except FileNotFoundError:
                        raise AssistantError(f"{PROVIDERS[provider]} was not found on this computer") from None
            except subprocess.TimeoutExpired:
                raise AssistantError(f"{PROVIDERS[provider]} did not answer within {timeout} seconds") from None
        return {"data": data, "provider": provider, "model": model, "effort": settings["reasoning_effort"]}

    @staticmethod
    def _codex(path, job, prompt, names, schema, model, timeout, effort):
        (job / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
        result = job / "result.json"
        command = [path, "exec", "--cd", str(job), "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral",
                   "--ignore-user-config", "--disable", "shell_tool", "-c", 'web_search="disabled"', "--json",
                   "--output-schema", str(job / "schema.json"), "--output-last-message", str(result)]
        if model:
            command += ["--model", model]
        if effort:
            command += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        for name in names:
            command += ["--image", str(job / name)]
        proc = subprocess.run([*command, "-"], input=prompt.encode("utf-8"), capture_output=True, timeout=timeout)
        usage_log.capture("codex", proc.stdout)
        raw = result.read_text(encoding="utf-8-sig") if result.exists() else ""
        if proc.returncode or not raw:
            events = proc.stdout.decode("utf-8", errors="replace")
            for line in events.splitlines():  # the service's own message, e.g. a usage limit
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "error" and event.get("message"):
                    raise AssistantError(f"Codex: {event['message']}")
            detail = (events + "\n" + proc.stderr.decode(errors="replace"))[-900:]
            raise AssistantError(f"Codex did not return an answer. {detail.strip()}")
        try:
            return json.loads(raw)
        except ValueError:
            raise AssistantError("Codex returned an answer that is not valid JSON") from None

    @staticmethod
    def _claude(path, job, prompt, names, schema, model, timeout, effort):
        if names:
            prompt = ("Before answering, open these image files in the current folder with the Read tool and look at "
                      "them: " + ", ".join(names) + ".\n\n" + prompt)
        command = [path, "-p", "--output-format", "json", "--json-schema", json.dumps(schema),
                   "--tools", "Read" if names else "", "--no-session-persistence", "--strict-mcp-config"]
        if names:
            command += ["--allowedTools", "Read"]
        if model:
            command += ["--model", model]
        if effort:
            command += ["--effort", effort]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE", "CLAUDECODE"))}
        proc = subprocess.run(command, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout, cwd=str(job),
                              env=env)
        text = proc.stdout.decode("utf-8", errors="replace").strip()
        usage_log.capture("claude", text)
        try:
            envelope = json.loads(text)
        except ValueError:
            detail = (text + "\n" + proc.stderr.decode(errors="replace"))[-900:]
            raise AssistantError(f"Claude Code did not return an answer. {detail.strip()}") from None
        if envelope.get("is_error"):
            raise AssistantError(f"Claude Code reported: {str(envelope.get('result'))[:600]}")
        data = envelope.get("structured_output")
        if data is None:
            answer = str(envelope.get("result") or "")
            start, end = answer.find("{"), answer.rfind("}")
            try:
                data = json.loads(answer[start:end + 1])
            except ValueError:
                raise AssistantError("Claude Code returned an answer that is not valid JSON") from None
        return data
