# When a step does not go through

| What you see | What it means | What to do |
|---|---|---|
| `onboard.py` prints `Director is not answering` | Director's server is not running or runs on another port | Read `port` in `config.json` in Director's folder, if it exists. If Director is really down you cannot continue: end your run; the page tells the person. |
| `pip_install` ends with `ok: false` | No internet, a proxy, or a library without a build for this Python | Read `output_tail`. Report `failed` with the one line that names the cause and the command the person can run themselves: `"<Director's Python>" -m pip install -r requirements.txt`. |
| `opencv_face_api` false with OpenCV installed | An old OpenCV without the face API | `do pip_install` upgrades it. Still false: the face comparison is unavailable; say so in `face_models` and go on. |
| `check comfyui` says not running, the person says it is | Another port, or ComfyUI is still starting | Ask them for the address shown in ComfyUI's window or browser tab. ComfyUI Desktop usually uses port 8000 or 8188. Save it with `write_config comfy_url`. |
| `found_from_comfyui` has no folders | A very old ComfyUI or one that does not report folders | Ask where ComfyUI is installed and derive the folders: `<base>/custom_nodes`, `<base>/input`, `<base>/output`, `<base>/user/default/workflows`. Confirm each exists by listing it before saving. |
| `install_bridge` fails with a permission error | ComfyUI is installed where this user cannot write | Report `failed`: the person copies the folder `bridge` from Director's folder to `custom_nodes/Director_Bridge` themselves, or runs Director once as the user who owns ComfyUI. |
| Bridge installed, never `connected` | ComfyUI not restarted, its window closed, or an old bridge still pointing at another address | `check bridge` again: `points_at` must equal `should_point_at`; if not, `do install_bridge` and ask for one more restart. The window must stay open (it may be minimised). |
| A workflow job is `error`: unknown node | ComfyUI is older than the workflow, or a node pack is missing | Tell the person to update ComfyUI, or open the workflow in ComfyUI and use Manager, Install missing custom nodes. Report `later`. |
| A workflow job lists missing models | The model files are not downloaded | Report `later` with the file names. Opening the workflow in ComfyUI offers the downloads. |
| `fetch_face_models` fails | GitHub not reachable | Report `later`; the Setup page in Director can be used again later, or run the setup again. |
| `create_project` says the folder is already a project | The setup was run before | Use `check project`; report `done` with the current project. |
| The same question comes back unanswered | Your previous run ended before the answer | `status` shows `open_question`. Do not ask again; end your run. |

If something happens that this table does not cover: report the step `failed` with what you saw (the exact message, shortened) and what you would try, and continue with the next step. Do not improvise changes to the system.
