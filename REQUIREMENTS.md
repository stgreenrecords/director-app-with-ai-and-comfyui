# Requirements

Everything Director needs, and who takes care of it. The installer handles the first two rows of the table; the guided setup (run by the assistant inside Director) checks and sets up the rest and asks you when only you can decide.

## At a glance

| # | Requirement | Required? | Who sets it up |
|---|---|---|---|
| 1 | Python 3.11 or newer | Yes | You install Python; the installer finds it |
| 2 | Director's own Python environment and libraries | Yes | Installer (`install.bat` / `install.sh`) |
| 3 | An AI assistant: Claude Code or Codex, installed and signed in | Yes, Director does not open without one | You; Director connects to it |
| 4 | ComfyUI installed and running | Yes | You; the setup checks it |
| 5 | ComfyUI's folders written into Director's settings | Yes | Setup |
| 6 | Director bridge extension in ComfyUI | Yes, for generating | Setup copies it; you restart ComfyUI once |
| 7 | ComfyUI account with credits | For hosted image and video models | You, inside ComfyUI |
| 8 | Workflows for images and video | For generating | Setup copies nine workflows and checks them |
| 9 | Model files for LTX, MiniMax and Ideogram 4.6 in ComfyUI | For local video and local images | You, from ComfyUI's download prompts |
| 10 | Face models for the take check (37 MB) | Optional | Setup downloads them if you agree |
| 11 | A first project (name and folder) | Yes | Setup asks you |
| 12 | Working language | Optional (English by default) | Setup asks you |
| 13 | Desktop shortcut | Optional, Windows | Setup asks you |

## Computer

- **System:** Windows 10 or 11 (tested), macOS or Linux (launch scripts included, not tested end to end), 64-bit.
- **Graphics card:** only ComfyUI needs one. For local video with LTX 2.5 or MiniMax H3 use an NVIDIA card; Director was developed and tested with 16 GB of video memory. Paid image models run in the cloud and need no card. Director itself needs none.
- **Memory:** 16 GB or more; 32 GB or more is comfortable next to ComfyUI.
- **Disk:** about 1 GB for Director with its environment. The video models are tens of GB inside ComfyUI. Takes are written to ComfyUI's output folder: plan for several GB per project.
- **Network:** internet for installing the libraries, for the assistant, and for paid image models. Director itself listens only on this computer (`127.0.0.1`).

## Software you install yourself

1. **Python 3.11 or newer** from https://www.python.org/downloads/ (on Windows tick "Add python.exe to PATH"; on Debian or Ubuntu also install `python3-venv`).
2. **An assistant**, at least one, signed in:
   - Claude Code: https://claude.com/claude-code (run `claude` once in a terminal and sign in), or
   - Codex: https://developers.openai.com/codex (run `codex` once and sign in).
   Director starts the program that is already installed and signed in on your computer. It never sees your password or key.
3. **ComfyUI**: the Desktop app from https://www.comfy.org/download, or a manual install. Keep it up to date; the shipped workflows use nodes of recent versions.

## What the installer does

`install.bat` (Windows) or `./install.sh` (macOS, Linux):

1. finds Python 3.11 or newer;
2. creates `.venv` in Director's folder (Director's own environment, separate from ComfyUI's and from the system's);
3. installs the libraries from `requirements.txt`;
4. starts Director.

It changes nothing outside Director's folder.

### Python libraries (`requirements.txt`)

| Library | Used for |
|---|---|
| fastapi, uvicorn | Director's local web server |
| httpx, websockets | Talking to ComfyUI |
| pillow | Reading and resizing images |
| numpy, opencv-python-headless, av | Measuring generated takes: frames, cuts, sharpness, faces |

## Environment variables and paths

**None are required.** Nothing is added to PATH and no system variable is set. The launcher sets `PYTHONUTF8=1` for Director's own process only.

Optional variables Director honours:

| Variable | Purpose |
|---|---|
| `DIRECTOR_CONFIG` | Full path of another settings file instead of `config.json` in Director's folder |
| `CLAUDE_CLI`, `CODEX_CLI` | Full path of the assistant's program, if it is not on PATH or in its usual install folder |
| `DIRECTOR_FACE_MODELS` | Another folder for the two face model files |
| `DIRECTOR_REVIEW_PYTHON` | Another Python (with numpy, OpenCV, PyAV, Pillow) for the take check |

Windows PowerShell's execution policy does not need changing: `start.bat` and `install.bat` run their script with the policy relaxed for that one script.

## Settings (`config.json`)

Written by the guided setup; `config.example.json` shows the keys. The ones that matter:

| Key | Meaning | Default |
|---|---|---|
| `port` | Director's address is `http://127.0.0.1:<port>` | 8777 |
| `comfy_url` | Where ComfyUI answers | `http://127.0.0.1:8188` |
| `workflows_dir` | ComfyUI's saved workflows (`<ComfyUI>/user/default/workflows`) | found by the setup |
| `comfy_input_dir`, `comfy_output_dir` | ComfyUI's input and output folders | found by the setup |
| `comfy_custom_nodes_dir` | ComfyUI's extensions folder | found by the setup |
| `claude_cli`, `codex_cli` | Full path of the assistant's program | found automatically |
| `assistant_models` | Optional model name per assistant, for example `{"claude": "...", "codex": "..."}` | the assistant's own default |
| `codex_reasoning_effort`, `claude_reasoning_effort` | Optional reasoning effort supported by the selected model, for example `"high"` | the assistant's own default |

If you change the port after the setup, run the guided setup again (Setup page, "Run the guided setup again") so the bridge in ComfyUI points at the new address.

In **Setup → Assistants**, choose **Configure** for Codex or Claude Code to select its model and reasoning effort. The model menu also accepts a custom model ID. Director uses the saved values on the next assistant request in any project.

## Inside ComfyUI

- **Director bridge** (`custom_nodes/Director_Bridge`): a small extension. Director prepares each job and hands it to your open ComfyUI window, which queues it the normal way with the account you are signed in to. That is why Director needs no API key and stores no credentials. ComfyUI loads extensions at start, so restart ComfyUI once after the setup and keep its window open while you generate (it may be minimised).
- **Account and credits:** the default image workflow uses ComfyUI's paid `GeminiNanoBanana3` node. Use a ComfyUI build with that node and sign in inside ComfyUI. Director cannot see your balance. The free alternative, Ideogram 4.6, needs no account: it runs on your graphics card with about 20 GB of model files and a ComfyUI build that has the `Ideogram46MagicPrompt` node.
- **Workflows.** Nine default files and three [optional paid workflows](workflows/README.md#optional-partner-workflows). Seedance 2.6 and Seedream 5.5 require compatible ByteDance partner nodes and access through your ComfyUI account. Local workflows work independently.
- **Models:** open each video workflow in ComfyUI once and download what it lists as missing.
- **Describing takes (optional).** "Match the prompt" needs a ComfyUI recent enough to have the Generate Text node, and local models in ComfyUI's `text_encoders` folder: a Qwen3-VL (8B or 4B) or Gemma 4 model to describe the frames, and a Gemma 4 "e" model (E2B or E4B) to transcribe the sound. Without them the rest of Director works and the loop says what is missing.

## Where Director keeps things

| What | Where |
|---|---|
| Settings | `config.json` in Director's folder |
| Director's own data (project list, setup state, language) | `data/` in Director's folder |
| A project: story, shot plans, asset library, approved takes | the project's folder, which you choose |
| Generated images and takes | ComfyUI's output folder; Director reads them there and never moves or deletes them |
| Face models | `tools/models/face/` in Director's folder |

## Ports

| Port | Used by |
|---|---|
| 8777 (changeable) | Director, on this computer only |
| 8188 (ComfyUI's own setting) | ComfyUI |
