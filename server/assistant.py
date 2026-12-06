"""Ask Codex or Claude Code for structured help. The user picks the provider for every request.

Both run as their own command-line tool with the user's existing sign-in, in an empty temporary
folder, with images attached and a JSON schema for the answer. Director passes no credentials.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

PROVIDERS = {"codex": "Codex", "claude": "Claude Code"}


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

    def run(self, provider: str, prompt: str, images: list[Path], schema: dict, timeout: int = 420) -> dict:
        """-> {"data": answer matching the schema, "provider", "model"}"""
        if provider not in PROVIDERS:
            raise AssistantError("Choose Codex or Claude Code")
        path = self.paths().get(provider) or self.paths(refresh=True).get(provider)
        if not path:
            raise AssistantError(f"{PROVIDERS[provider]} was not found on this computer")
        model = (self.cfg.get("assistant_models") or {}).get(provider)
        with tempfile.TemporaryDirectory(prefix="director-assist-") as folder:
            job = Path(folder)
            names = []
            for index, image in enumerate(images):
                target = job / f"image-{index + 1}{Path(image).suffix.lower()}"
                shutil.copyfile(image, target)
                names.append(target.name)
            runner = self._codex if provider == "codex" else self._claude
            try:
                data = runner(path, job, prompt, names, schema, model, timeout)
            except subprocess.TimeoutExpired:
                raise AssistantError(f"{PROVIDERS[provider]} did not answer within {timeout} seconds") from None
        return {"data": data, "provider": provider, "model": model}

    def agent(self, provider: str, prompt: str, cwd, timeout: int = 3600, env: dict | None = None) -> str:
        """Run the assistant so that it can run commands and read files, working in `cwd` (the guided setup).
        Claude Code gets the Bash, Read, Glob and Grep tools and nothing else; Codex runs in its workspace sandbox
        with network access, which it needs for reaching Director on this computer. Returns the end of its output."""
        if provider not in PROVIDERS:
            raise AssistantError("Choose Codex or Claude Code")
        path = self.paths().get(provider) or self.paths(refresh=True).get(provider)
        if not path:
            raise AssistantError(f"{PROVIDERS[provider]} was not found on this computer")
        environment = {**os.environ, **(env or {}), "PYTHONIOENCODING": "utf-8"}
        model = (self.cfg.get("assistant_models") or {}).get(provider)
        if provider == "claude":
            environment = {k: v for k, v in environment.items() if not k.startswith(("CLAUDE_CODE", "CLAUDECODE"))}
            command = [path, "-p", "--output-format", "json", "--tools", "Bash,Read,Glob,Grep",
                       "--allowedTools", "Bash,Read,Glob,Grep", "--no-session-persistence", "--strict-mcp-config"]
        else:
            command = [path, "exec", "--cd", str(cwd), "--skip-git-repo-check", "--sandbox", "workspace-write",
                       "-c", "sandbox_workspace_write.network_access=true", "--ephemeral", "--ignore-user-config",
                       "-c", 'web_search="disabled"', "--json"]
        if model:
            command += ["--model", model]
        if provider == "codex":
            command.append("-")
        try:
            proc = subprocess.run(command, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout,
                                  cwd=str(cwd), env=environment)
        except subprocess.TimeoutExpired:
            raise AssistantError(f"{PROVIDERS[provider]} did not finish within {timeout // 60} minutes") from None
        out = proc.stdout.decode("utf-8", errors="replace")
        if provider == "claude":
            try:
                envelope = json.loads(out.strip())
            except ValueError:
                envelope = {}
            if envelope.get("is_error") or proc.returncode:
                detail = str(envelope.get("result") or proc.stderr.decode(errors="replace"))[-800:]
                raise AssistantError(f"Claude Code stopped: {detail}")
            return str(envelope.get("result") or "")[-3000:]
        if proc.returncode:
            raise AssistantError(f"Codex stopped: {(out + proc.stderr.decode(errors='replace'))[-800:]}")
        return out[-3000:]

    @staticmethod
    def _codex(path, job, prompt, names, schema, model, timeout):
        (job / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
        result = job / "result.json"
        command = [path, "exec", "--cd", str(job), "--skip-git-repo-check", "--sandbox", "read-only", "--ephemeral",
                   "--ignore-user-config", "--disable", "shell_tool", "-c", 'web_search="disabled"', "--json",
                   "--output-schema", str(job / "schema.json"), "--output-last-message", str(result)]
        if model:
            command += ["--model", model]
        for name in names:
            command += ["--image", str(job / name)]
        proc = subprocess.run([*command, "-"], input=prompt.encode("utf-8"), capture_output=True, timeout=timeout)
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
    def _claude(path, job, prompt, names, schema, model, timeout):
        if names:
            prompt = ("Before answering, open these image files in the current folder with the Read tool and look at "
                      "them: " + ", ".join(names) + ".\n\n" + prompt)
        command = [path, "-p", "--output-format", "json", "--json-schema", json.dumps(schema),
                   "--tools", "Read", "--allowedTools", "Read", "--no-session-persistence", "--strict-mcp-config"]
        if model:
            command += ["--model", model]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE", "CLAUDECODE"))}
        proc = subprocess.run(command, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout, cwd=str(job),
                              env=env)
        text = proc.stdout.decode("utf-8", errors="replace").strip()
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
