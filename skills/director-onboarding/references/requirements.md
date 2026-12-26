# What Director needs, step by step

For each step: what must be true, how to check it, how to fix it, and when to ask. The human-readable version of this list is `REQUIREMENTS.md` in Director's folder.

## system: computer and graphics card (optional)

- **Needs:** Windows 10/11, macOS or Linux, 64-bit. For local video models (LTX, MiniMax H3) an NVIDIA graphics card; Director was tested with 16 GB of video memory. 16 GB of system memory or more. About 1 GB for Director itself; tens of GB for video models inside ComfyUI; space for takes.
- **Check:** `check system` gives the system, memory, graphics cards and free space.
- **Report:** `done` with the facts. No NVIDIA card, less than 12 GB of video memory or less than 30 GB free are warnings to put in the detail, not failures: paid image models run in the cloud and Director itself runs anywhere.

## python: Python and libraries (required)

- **Needs:** Python 3.11 or newer in Director's own environment (`.venv`), with every library in `requirements.txt`: fastapi, uvicorn, httpx, websockets, pillow, numpy, opencv-python-headless (with the face API), av.
- **Check:** `check python`: `version_ok`, `own_environment`, `missing`, `opencv_face_api`.
- **Fix:** anything missing: `do pip_install` (a few minutes; say so with `now`), then check again. `version_ok` false cannot be fixed from here: report `failed` and tell the person to install Python 3.11 or newer from python.org and run the installer (`install.ps1` or `install.sh`) again.

## environment: paths and launcher (optional)

- **Needs:** nothing system-wide. Director sets what it needs in its launcher (`PYTHONUTF8=1`). It finds the assistant's program on PATH or in the usual install folders. Optional variables it honours: `DIRECTOR_CONFIG` (another settings file), `CLAUDE_CLI`, `CODEX_CLI` (full path of the assistant's program), `DIRECTOR_FACE_MODELS`, `DIRECTOR_REVIEW_PYTHON`.
- **Check:** `check environment`: the settings file is writable, the launchers exist, the assistant's program is found, optional tools (git, node, nvidia-smi).
- **Fix:** if the assistant's program was found only in an unusual place, save it: `do write_config --key claude_cli --value "<full path>"` (or `codex_cli`). A settings file that is not writable: report `failed` with the file's path. Do not set environment variables or change the PowerShell execution policy; neither is needed.

## comfyui: ComfyUI installed and running (required)

- **Needs:** ComfyUI (the Desktop app or a manual install), recent enough to have the workflows' nodes, running and answering at its address (default `http://127.0.0.1:8188`).
- **Check:** `check comfyui`: `running`, version, devices, `desktop_installs_found`.
- **Not running:** ask the person to start it. Options: "ComfyUI is running now", "I do not have ComfyUI yet", "It runs at another address". No ComfyUI yet: tell them to install ComfyUI Desktop from https://www.comfy.org/download, start it once, and answer when it shows its window; then check again. Another address: ask for it with `--field`, save it with `do write_config --key comfy_url --value <address>`, check again.

## comfyui_folders: ComfyUI's folders (required)

- **Needs:** Director's settings name ComfyUI's four folders: workflows, input, output, custom_nodes.
- **Check:** `check comfyui_folders`: `found_from_comfyui`, `exists`, `matches`.
- **Fix:** for every key that does not match: `do write_config --key <key> --value "<folder>"` with the keys `workflows_dir`, `comfy_input_dir`, `comfy_output_dir`, `comfy_custom_nodes_dir`. They take effect when Director restarts at the end. A workflows folder that does not exist yet is created by `install_workflows`. If ComfyUI reports no folder at all, ask the person where ComfyUI is installed.

## bridge: Director bridge in ComfyUI (required)

- **Needs:** the folder `Director_Bridge` in ComfyUI's `custom_nodes`, pointing at this Director's address; ComfyUI restarted once since; ComfyUI's window open. Director sends every job through that window, so generation uses the account the person is signed in to and Director never holds credentials.
- **Check:** `check bridge`: `installed`, `points_at` equals `should_point_at`, `connected`.
- **Fix:** not installed or pointing elsewhere: `do install_bridge`. Then, unless `connected` is already true, ask: "I installed Director's extension into ComfyUI. Please close ComfyUI completely and start it again, wait until its window has loaded, and keep that window open." Options: "I restarted ComfyUI", "I will do it later". After "I restarted": check up to six times, ten seconds apart (a background window can take a minute). Connected: `done`. Still not: ask once more whether the window is open; then `later` with the detail that generation will not work until ComfyUI was restarted with its window open.

## comfy_account: ComfyUI account (optional)

- **Needs:** for paid image models (Nano Banana) the person is signed in inside ComfyUI and has credits. Director cannot see this.
- **Ask:** "Image generation uses paid models that run through your ComfyUI account and use your ComfyUI credits. Are you signed in to ComfyUI (the account button in ComfyUI's window)?" Options: "Yes, I am signed in", "I will sign in later", "I will not use paid image models". Report `done`, `later` or `skipped` accordingly.

## workflows: workflows for images and video (optional, strongly advised)

- **Needs:** Director's nine workflows in ComfyUI's workflows folder, each passing Director's check: images (Nano Banana 3, paid API), Ideogram 4.6 text to image and Ideogram 4.6 image edit (local, free, about 20 GB of models), LTX first + last frame, LTX first frame, LTX music video, MiniMax reference pictures, MiniMax first + last frame, MiniMax first frame.
- **Fix:** `do install_workflows` copies the files that are missing (a file the person changed is kept) and makes them the project's defaults. Then `check workflows` and read `jobs`: each has `status` (`ok`, `warning`, `error`), `problems` and `models`.
- **Report:** all `ok`: `done`. Otherwise `later`, naming exactly which workflow lacks which node or model file and how to get it: open the workflow in ComfyUI (Workflows panel, the files start with "Director - "); ComfyUI lists missing models with download buttons and missing nodes can be installed from its Manager. The LTX and MiniMax models are large (tens of GB); do not treat their absence as a failure, and say that video generation with that model works once they are downloaded. Do not ask a question unless the person must choose something.

## face_models: face models for the take check (optional)

- **Needs:** two OpenCV model files in `tools/models/face`. With them, Director can compare faces in takes with character sheets; without them every other measurement still works.
- **Check:** `check face_models`: `ready`.
- **Fix:** not ready: ask "Download two small face models (about 37 MB) from OpenCV's model collection on GitHub?" Options: "Yes, download", "Later". Yes: `do fetch_face_models`, check again.

## project: the first project (required)

- **Check:** `check project`: `placeholder_unused` true means only the empty placeholder exists.
- **Ask:** the name of the first film or trailer (`--field "Name of your film"`). Then the folder: first option the default (`default_parent` + the name), second option "Another folder" with `--field "Full path of the folder"`. Then `do create_project --name "<name>" --folder "<folder>"`. The folder is created if it does not exist; nothing in an existing folder is changed.
- If projects already exist (the setup is run again), report `done` naming the current project and do not ask.

## language: working language (optional)

- **Ask:** "Which language do you want to work in? Director and the assistant will use it for everything; you can switch at any time." Options: "English" and the three or four languages most likely for this person (for example those of the system's locale), plus `--field "Or type a language"`. `check language` lists the twenty available.
- English: `done`. Another: `do set_language --code <code>`; report `done` saying Director translates itself right after the setup, which takes several minutes and shows its progress.

## shortcut: desktop shortcut (optional)

- Windows only. Ask "Create a desktop shortcut that starts Director?" Yes: `do create_shortcut`. On macOS and Linux report `skipped` with "Start Director with ./start.sh".

## finish

`check finish`: `blocking_not_done` must be empty. Run `finish`. Last `now` line: what is set up, what is left for later.
