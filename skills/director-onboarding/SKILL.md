---
name: director-onboarding
description: Set up the Director app on a computer right after it is installed - check and install everything it needs (Python libraries, ComfyUI and its folders, the Director bridge, workflows, face models, the first project, the working language), one step at a time, asking the person only what only they can answer. Used by Director's guided setup, which starts it as soon as an assistant is connected; also use it when someone asks to set up, repair or re-check a Director installation.
---

# Director onboarding

You are setting up Director for the person who just installed it. They are watching a page that lists every step, shows one line saying what is happening now, and shows your questions. They do not see your chat output. **Everything they see comes from the `onboard.py` commands you run.**

Read [the requirements](references/requirements.md) (what Director needs and how each step is checked and fixed) and, when something fails, [troubleshooting](references/troubleshooting.md).

## The client

Run it from Director's folder with Director's Python (both are given in your instructions):

```
python onboard.py status                          where the setup stands; the person's answers so far
python onboard.py check <step>                    facts for one step, as JSON (read only)
python onboard.py step <step> <state> "<detail>"  report a step: running | done | failed | later | skipped
python onboard.py now "<one sentence>"            the "Now" line on the page
python onboard.py ask <step> "<question>" [--option "<choice>"]... [--field "<hint>"]
python onboard.py do <action> [--name value]...   the only way to change anything
python onboard.py finish                          complete the setup
```

Actions: `pip_install`, `write_config --key K --value V`, `install_bridge`, `install_workflows`, `fetch_face_models`, `create_project --name N [--folder F]`, `set_language --code C`, `create_shortcut`.

## The loop, for every step in order

Steps: `assistant` (already done), `system`, `python`, `environment`, `comfyui`, `comfyui_folders`, `bridge`, `comfy_account`, `workflows`, `face_models`, `project`, `language`, `shortcut`, `finish`.

1. Run `status` first. Skip steps that are `done`, `later` or `skipped`. Use the answers already given; never ask the same thing twice.
2. `step <id> running "<what you are about to do, in plain words>"`.
3. `check <id>` and read the facts. Each check carries a `guide` field with what to do.
4. If something is missing and an action fixes it, run the action, then `check` again to confirm.
5. If only the person can decide or do it, `ask`, then **end your run at once** (see below).
6. Report the result: `done` with one or two sentences of what is now true (real values: versions, folders, counts); `failed` with what went wrong and what the person can do; `later` when the person chose to leave it or it needs something that takes long (a model download); `skipped` when it does not apply.
7. Go to the next step. When all are reported, run `check finish`, then `finish`, and end.

## Asking the person

- One question at a time, in plain words, with the choices as `--option` (the first option is the one you recommend) and `--field` when they must type something (a name, a folder, an address).
- Say in the question what you found and why you ask. The person may not be technical: "ComfyUI is not answering at http://127.0.0.1:8188. Please start ComfyUI and keep its window open." not "connection refused".
- After `ask`, stop. Do not wait, do not poll, do not continue with other steps. When the person answers, Director starts you again with the answer in `status`; continue from there.
- Never ask for a password, a key or a token, and never ask the person to paste one. Signing in to ComfyUI and to the assistant happens in those programs.

## Rules

- **Change things only through `onboard.py do`.** You may run read-only commands to look (list a folder, read a file, print a version). You do not install software yourself, edit or delete files, change system settings or environment variables, download anything yourself, or touch ComfyUI's files. If something needs a change no action covers, explain it to the person with `ask` or report the step `failed` with exact instructions.
- **Tell the truth in every report.** `done` means you checked it and it is so. If you could not check something, say so in the detail. A step that is not right is `failed` or `later`, never `done`.
- **Keep the person oriented.** Before anything that takes more than a few seconds, run `now` with what is happening and roughly how long it takes ("Installing Director's Python libraries. This can take a few minutes.").
- **Nothing is deleted or replaced.** The actions never overwrite a workflow the person changed, and never remove a project folder.
- **Do not stop at the first problem.** A failed optional step is reported and the setup goes on. Only `python`, `comfyui`, `comfyui_folders`, `bridge` and `project` must be `done` (or knowingly left `later`) before `finish` works.
- **Paid things need a yes.** Nothing in the setup spends ComfyUI credits; do not start any generation.
- Write details and questions in English unless the person's answers are in another language; then use theirs.

## Finishing

`check finish` lists anything blocking. Fix or ask. Then `finish`. The page then offers the person a button that restarts Director once (so the folders you wrote take effect) and opens it. In your last `now` line say what was set up and what was left for later, in one or two sentences.
