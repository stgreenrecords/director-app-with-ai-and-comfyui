"""Command-line client the assistant uses during Director's guided setup.

It talks to the running Director over its local HTTP API; it changes nothing itself. Every command prints JSON.

    python onboard.py status                         where the setup stands
    python onboard.py check <step>                   facts for one step
    python onboard.py step <step> <state> [detail]   report a step: running, done, failed, skipped, later
    python onboard.py now "<what is happening>"      the line the person sees as "Now"
    python onboard.py ask <step> "<question>" [--option "<choice>"]... [--field "<hint for a typed answer>"]
                                                     ask the person; then end your run
    python onboard.py do <action> [--<name> <value>]...
                                                     write_config --key K --value V | pip_install | install_bridge |
                                                     install_workflows | fetch_face_models |
                                                     create_project --name N [--folder F] | set_language --code C |
                                                     create_shortcut
    python onboard.py finish                         complete the setup
"""
from __future__ import annotations

import json
from http.cookiejar import CookieJar
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def director_url() -> str:
    if os.environ.get("DIRECTOR_URL"):
        return os.environ["DIRECTOR_URL"].rstrip("/")
    config = Path(__file__).resolve().parent / "config.json"
    try:
        port = json.loads(config.read_text(encoding="utf-8")).get("port", 8777)
    except (OSError, ValueError):
        port = 8777
    return f"http://127.0.0.1:{port}"


def call(path: str, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    base = director_url()
    request = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json",
                                                                     "X-Director-Request": "1"})
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    try:
        with opener.open(base + "/", timeout=15):
            pass
        with opener.open(request, timeout=3600) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("detail")
        except ValueError:
            detail = str(error)
        return {"error": detail, "status": error.code}
    except urllib.error.URLError as error:
        return {"error": f"Director is not answering at {director_url()}: {error.reason}"}


def options(args: list[str]) -> dict:
    found, index = {}, 0
    while index < len(args):
        name = args[index]
        if not name.startswith("--"):
            raise SystemExit(f"Expected --name value, got {name}")
        value = args[index + 1] if index + 1 < len(args) else ""
        key = name[2:].replace("-", "_")
        if key == "option":
            found.setdefault("options", []).append(value)
        else:
            found[key] = value
        index += 2
    return found


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    command, rest = argv[0], argv[1:]
    if command == "status":
        result = call("/api/onboarding")
        result = {k: result.get(k) for k in ("steps", "question", "answers", "now", "finished", "restart_needed",
                                             "language_pending", "done", "total")} if "error" not in result else result
    elif command == "check" and rest:
        result = call(f"/api/onboarding/check/{rest[0]}")
    elif command == "step" and len(rest) >= 2:
        result = call("/api/onboarding/step", {"step": rest[0], "state": rest[1], "detail": " ".join(rest[2:])})
        result = {"ok": "error" not in result, **({"error": result["error"]} if "error" in result else {})}
    elif command == "now" and rest:
        result = call("/api/onboarding/now", {"text": " ".join(rest)})
    elif command == "ask" and len(rest) >= 2:
        extra = options(rest[2:])
        result = call("/api/onboarding/ask", {"step": rest[0], "text": rest[1], "options": extra.get("options", []),
                                              "field": extra.get("field")})
        result = {"asked": "error" not in result, "next": "End your run now. The setup continues when the person "
                                                         "answers.", **({"error": result["error"]} if "error" in result else {})}
    elif command == "do" and rest:
        result = call("/api/onboarding/action", {"action": rest[0], "args": options(rest[1:])})
    elif command == "finish":
        result = call("/api/onboarding/finish", {})
        result = {"finished": "error" not in result, **({"error": result["error"]} if "error" in result else {})}
    else:
        print(__doc__)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 1 if isinstance(result, dict) and result.get("error") else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
