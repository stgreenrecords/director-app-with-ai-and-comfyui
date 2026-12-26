# Instructions for AI agents working in this repository

This is Director, a local app for making films with ComfyUI and AI video models. Read [README.md](README.md) for what it does and [REQUIREMENTS.md](REQUIREMENTS.md) for what it needs.

## If the person has just installed Director

Use the [director-onboarding](skills/director-onboarding/SKILL.md) skill. Normally Director's own guided setup starts it: the person runs `install.bat` or `./install.sh`, the browser opens, they connect an assistant, and the setup runs from there. If they ask you directly to set Director up, start Director (`start.bat` or `./start.sh`) and follow the same skill with `onboard.py`.

## Rules that hold everywhere

- **The person is the only creative authority.** The assistant proposes, measures and observes. It never approves a plan, an image or a take, and never gives an overall quality verdict.
- **Generation goes through the person's ComfyUI window.** Never add an API key client, never ask for or store credentials, never submit jobs to ComfyUI directly from the server.
- **Director never edits the person's workflow files and never moves or deletes ComfyUI output.**
- **Everything is done inside Director.** Do not send the person to ComfyUI or to a folder for something Director should do. Use Director's own dialogs; never the browser's `prompt`, `confirm` or `alert`.
- **A take is described locally and compared as text.** In the "Match the prompt" loop the local models never see the prompt or an expected answer, the assistant never sees the take, and a loop that stops with no mismatch has approved nothing.
- **No project is special.** Nothing in the code may assume a particular film, character or folder.
- **Translation is done only by the connected assistant,** for the whole app at once, without keeping earlier languages.

## Working on the code

- Python 3.11+, FastAPI, no build step. Pages are plain JavaScript in `web/`.
- Run a test file directly: `.venv/Scripts/python.exe tests/test_story.py` (Windows) or `.venv/bin/python tests/test_story.py`.
- Text shown to the person is plain English in the code; the language feature collects it from the source files, so write complete sentences as string literals.
- Skills are in `skills/<name>/SKILL.md` with `references/`. They are written in our own words; do not paste text from books or other copyrighted sources.
- Craft helpers are skills whose `references/decisions.md` holds one-line cards (`- **ID Title.** When: ... Rule: ... Unless: ... Check: ... [Author]`). `server/helpers.py` decides which helpers travel with which request; `tests/test_helpers.py` fixes the card shape and counts. Cards stay in English and name no project.
