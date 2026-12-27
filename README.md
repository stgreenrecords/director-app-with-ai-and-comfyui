# Director

Director is a local app for making films, trailers and shorts with AI video models. It runs on your computer, in your browser, next to [ComfyUI](https://www.comfy.org). You bring the idea; Director takes it from a few sentences to a script, a shot list, the pictures each shot needs, generated takes, and a sequence of approved takes.

An AI assistant, Claude Code or Codex, works inside Director with you: it challenges your story, checks that shots will cut together, writes prompts for each video model, compares takes with their prompts, translates the whole app into your language, and sets Director up on your computer. **You remain the only one who approves anything**: a plan, a picture, a take.

## What it does

- **Story.** Start from an idea. Bring your own script and shot split, or develop them with the assistant. The idea and the split are challenged against screenwriting practice (`planning-script`), every cut between two shots is checked (`stitching-shots`), and a fresh reader reviews the finished plan for grip and surprise (`story-review`). Craft helpers add decision cards on suspense, light, blocking, performance, voice, design and continuity to story challenges, plan reviews and prompts. Everything stays editable: the whole story and every single shot.
- **Shots.** Each shot goes through four steps: plan it (a short interview), get its assets ready (characters, places, props, first and last frames, generated or imported into a shared library), generate takes, and pick the final take. Shot Assets and the Library let you pick the image model next to **Generate**: Nano Banana 3 or Seedream 5.5 (hosted, use ComfyUI credits), or Ideogram 4.6 (runs on your own graphics card, free). You can add, remove, and order up to ten reference images per generation.
- **Workflows per shot.** Every shot can use a different ComfyUI workflow and model: LTX from a first and last frame, LTX from a first frame, MiniMax H3 from reference pictures, from a first and last frame, or from a first frame. Director recommends one from the shot's plan and the pictures it has; you can always choose another. For a paid alternative choose Seedance 2.6 manually with references or two endpoints. A shot's setup (workflow, prompt, images, length, number of takes) is saved with the shot.
- **Queue.** Queue takes for one shot, or tick several shots and queue them together, each with its own setup. Jobs run through ComfyUI one after another while you keep working.
- **Take review.** Finished takes are measured (cuts, frozen or soft spans, flicker, faces against character sheets) and can be compared with their prompt beat by beat. These are observations to help you choose, never a verdict.
- **Match the prompt.** For one shot or for all of them: local models in your ComfyUI describe each take in words, the assistant compares that text with the prompt, and new takes are made, with the prompt corrected when its wording was at fault, until one passes. The take that passed is named. Assistant tokens are spent on text only.
- **Projects.** Any number of projects, each with its own folder, story, library and takes.
- **Twenty languages.** Switch the working language at any time; the assistant translates the entire app and your project's texts in one go, with visible progress. Prompts are sent to the models in English.
- **Your ComfyUI, your account.** Director sends every job through your open ComfyUI window. It holds no API keys and never changes or deletes your workflows or your output.

## Requirements in short

- Windows 10 or 11 (tested). macOS and Linux scripts are included but were not tested end to end.
- Python 3.11 or newer.
- Claude Code or Codex, installed and signed in. Director does not open without one.
- ComfyUI, running. For local video an NVIDIA graphics card (tested with 16 GB of video memory) and the model files; for hosted image and video models a ComfyUI account with credits.

The full list, with every dependency, folder, setting and optional variable, is in [REQUIREMENTS.md](REQUIREMENTS.md).

## Install

1. Install Python, an assistant and ComfyUI if you do not have them (links in [REQUIREMENTS.md](REQUIREMENTS.md)). Start ComfyUI.
2. Get Director:

   ```
   git clone https://github.com/stgreenrecords/director-app-with-ai-and-comfyui.git
   ```

   or download the repository as a ZIP and unpack it.
3. Run the installer in Director's folder:
   - **Windows:** double-click `install.bat`.
   - **macOS, Linux:** `./install.sh`

   It creates Director's own Python environment in the folder, installs the libraries and starts Director. Nothing outside the folder is changed.

Later, start Director with `start.bat` (Windows) or `./start.sh`. It opens at http://127.0.0.1:8777.

## First start: the guided setup

The first start opens the guided setup instead of the app.

1. **Connect an assistant.** Choose Claude Code or Codex. Director asks it for a first answer to make sure it works. Nothing else starts before this.
2. **The assistant sets up the rest.** It goes through every requirement, one step at a time, using the `director-onboarding` skill:

   | Step | What happens |
   |---|---|
   | Computer and graphics card | Reads system, memory, disk and graphics card |
   | Python and libraries | Checks the environment, installs anything missing |
   | Environment, paths, launcher | Checks the settings file, the launchers, the assistant's program |
   | ComfyUI | Checks that ComfyUI answers; asks you to start it if not |
   | ComfyUI's folders | Reads them from ComfyUI and writes them into Director's settings |
   | Director bridge | Copies the extension into ComfyUI; asks you to restart ComfyUI once |
   | ComfyUI account | Asks whether you are signed in (for hosted image and video models) |
   | Workflows | Copies the nine workflows into ComfyUI and checks nodes and models |
   | Face models | Offers a 37 MB download for comparing faces in takes |
   | First project | Asks for a name and a folder |
   | Working language | Asks which language you want |
   | Shortcut | Offers a desktop shortcut (Windows) |

   The page lists every step with its result, shows what is happening now and what is left, and shows the assistant's questions with buttons to answer. The assistant changes things only through a fixed set of actions (install libraries, save a setting, copy the bridge, copy the workflows, download the face models, create the project, save the language, create the shortcut); everything else it can only look at.
3. **Restart and open.** One click restarts Director with its new settings and opens it.

Steps that cannot be finished right away (for example model downloads, or restarting ComfyUI) are marked "left for later" with exact instructions. The Setup page inside Director shows the same checks at any time, and "Run the guided setup again" repeats the setup. The assistant returns structured decisions. Director checks each action against the current step before executing it.

## Working with Director

1. **Story** page: write the idea, choose how to develop it, have it challenged, write or generate the script and the shot split, answer the points raised, run the story review, then create the shots.
2. **Sequence** page: your shots in film order. Open a shot: Plan, Assets, Takes, Final.
3. In **Takes**, press Generate: Director shows the recommended workflow for the shot and why, with the length from the shot plan. A frame workflow is given the shot's frames; a reference workflow is given up to five reference pictures. Choose another workflow if you prefer, write the prompt or let the assistant write it for that model, set the number of takes, then "Queue takes" or "Save setup".
4. **Queue shots…** on the Sequence page queues several shots at once, each with its saved setup.
5. Review the takes, mark the ones you like, approve the final take. "Play approved takes" plays the film so far.

### Match the prompt

**Match all shots…** on the Sequence page, or **Run until it matches** in a shot's Takes step, looks for a take whose description matches its prompt:

1. The takes the shot already has are checked first, newest first. A take is described once; later runs reuse what was said about it.
2. Director measures the take itself: its length, and how far the view moved closer, pulled back or slid. It also checks that the first frame lines up with the last, which catches things that slide or appear while the camera is still, and it looks through every frame for something that shows up for a moment and is gone at the end, such as a flash of light or a stray hand. Such a place is shown to the vision model up close.
3. A local vision model in ComfyUI describes what happens in eight frames of the take and answers open questions about them, and a local model transcribes what is said. Neither is shown the prompt: a question that names the answer gets it back. The description always has two named parts, **what happens in the take** and **what is said in the take**; it is shown with the take and kept beside the take's review files as `description.json`.
4. The assistant compares that text with the prompt, beat by beat, and names the cause of each mismatch: the wording, an input image, or the limits of the video model. Only text is sent to it.
5. When no existing take passes, new takes are made, up to the number you allow. When the wording was the cause, the assistant changes only the responsible sentences and the next take uses the new prompt.

The loop ends when a take passes and names that take: in the table, and in the shot's Takes step, where a click opens it. It also ends when the new takes you allowed are used up, or when three takes in a row went wrong because of an input image, which a new take cannot change.

**Accepted differences.** Some demands of a prompt are beyond a video model. You can tick, for a run, differences that do not matter to you: small writing that need not be readable, sound when nobody speaks (you replace it in the edit), small differences in where things lie. A take that differs only in those ways passes, the beat is marked ACCEPTED, and the take's name carries a star.

Passing is not an approval: the description comes from a small local model that miscounts and misses small things, so look at the take. The shot keeps its own prompt until you press **Use the last prompt for this shot**.

The local models are chosen from ComfyUI's `text_encoders` folder: a Qwen3-VL or Gemma 4 model for the frames and a Gemma 4 "e" model for the sound. Set `describe_vision_model` and `describe_speech_model` in `config.json` to choose others. Without a speech model the loop runs and spoken lines stay unknown.

The **Setup** page shows the project, the connection to ComfyUI, and for each job which workflow is used and whether it is ready.

Choose **Installed SHOT workflows** as the project's shot source when the files in the configured ComfyUI workflows folder already define the sequence. Director reads the shot numbers, branches and saved video durations from those files. Plans and takes stay attached to the workflow shot IDs. Video generation uses the installed video branch through the native ComfyUI window.

After upgrading an existing installation, use **Install or repair the ComfyUI bridge** in Setup and restart ComfyUI. Director can recover a submitted job using its receipt or matching queue or history entry. An unconfirmed submission stays visible in Queue.

## Workflows

Director ships nine setup workflows and three [optional partner workflows](workflows/README.md#optional-partner-workflows). See the [production field guide](docs/production-field-guide.md) for experiments with material photos, recorded voices, camera movement and light. You can change the installed copies in ComfyUI or select a custom workflow per job on the Setup page.

For a **Music video** in the story sequence, Director recommends **LTX 2.5 · music video**. For each shot, choose a first frame and upload the pre-cut audio clip for that shot. You decide the cut before upload. Director uses the full clip, shows its duration and lets you preview it before queueing.

## Skills

The assistant's working methods are plain Markdown files in `skills/`. Director puts them into the assistant's instructions when the task calls for them.

| Skill | Used when |
|---|---|
| `director-onboarding` | The guided setup |
| `planning-script` | The idea and the shot split are challenged |
| `stitching-shots` | A split is proposed or challenged, and every time a prompt is written for a shot |
| `story-review` | The finished plan is reviewed by a fresh reader, in a new session |
| `video-prompting` | A prompt is written or diagnosed for LTX, MiniMax H3 or Seedance 2.6 |
| `still-prompt-composition` | An image prompt is written: what the picture holds and where the camera stands |
| `image-prompting` | An image prompt is written or diagnosed for Nano Banana, Seedream 5.5 or Ideogram 4.6: reference images, edits, and the photographer's brief that makes it read as a photograph |

A project can override a skill by keeping its own copy at `.claude/skills/<name>/` or `.agents/skills/<name>/` inside the project's folder.

The story skills were written from well-known books on screenwriting, editing and directing, in our own words, with the sources named in each skill.

### Craft helpers

Twelve more skills hold short decision cards on one film craft each. Director adds the cards that suit a request to the end of it, and the assistant uses a card only where the material raises its question. Helpers propose; they never approve a plan, an image or a take, and never decide a story fact.

| Helper | Its question | Sent with |
|---|---|---|
| `horror-direction` | What the viewer knows and fears, and the order of reveal; setup and payoff | Idea and split challenges, script and split proposals |
| `suspense-direction` | How a wait is built and held inside a shot or a short run of shots | Idea and split challenges, plan review |
| `visual-language` | What repeats and what changes in space, tone, colour and rhythm | Idea and split challenges, plan review |
| `assistant-director` | Breakdown, shared dependencies, readiness and order of preparation | Split challenge and split proposal |
| `blocking-and-camera` | Positions, camera place and path, who sees what and when; axis, height, shot size and coverage | Plan review, video prompts |
| `directing-performance` | What a character wants, the cue and the change it causes | Plan review, video prompts |
| `voice-direction` | How a line, an off-screen voice, breath or silence sounds | Plan review, video prompts |
| `cinematic-lighting` | Where the light comes from, what it does to faces, what must match between angles | Plan review, video prompts, image prompts |
| `production-design` | What makes a place or an object the same one in every shot | Plan review, image prompts |
| `script-supervision` | Props, hands, wardrobe, injuries and voice carried from shot to shot | Plan review |
| `effects-previsualization` | The stages of a visible change, physical contact, what must stay recognisable | Plan review |
| `creature-design` | A creature or changed body as a construction that holds between frames | Plan review, image prompts |

The two reviewers of a shot plan read different helpers: the first reads blocking, performance, voice and light; the second reads continuity, design, effects, creatures, suspense and visual language. A project can change the lists in its settings under `craft_helpers`, for example `{"story": [], "image": ["cinematic-lighting"]}`; an empty list switches the helpers off for that request. The request names are `story`, `split`, `plan-main`, `plan-edge`, `video` and `image`.

The cards were written from books on directing, cinematography, design and production, in our own words; each helper names its sources and says what they do not cover. `blocking-and-camera` and `creature-design` are preliminary: one of their sources could not be read in full.

## Dark material

Director is a professional film tool. Horror, violence, crime, grief and difficult relationships are ordinary material for films, and the assistant is told to treat them as craft: no softening and no moralising. Each assistant still applies its own usage policies; when one declines a specific line, Director asks it to name that line so you can write it yourself.

## Privacy

- Director runs on your computer and listens only on `127.0.0.1`.
- The assistant and ComfyUI use their own sign-ins. Director stores a local browser session secret and a separate pairing secret for its ComfyUI extension.
- What you write (idea, script, prompts) is sent to the assistant you connected when you ask it to work on it, and prompts and images are sent to a model provider when you generate with a paid image model. Optional Seedance generation sends the prompt and attached pictures, video and voice to the hosted service. Use media you have permission to share. Local video generation stays on your computer.

## Tests

```
.venv\Scripts\python.exe tests\test_onboarding.py
```

Each file in `tests/` runs on its own, without ComfyUI or an assistant. `tests/test_loop.py` covers the loop with stand-ins for both.

## Layout

| Folder | What |
|---|---|
| `server/` | The local server (Python, FastAPI) |
| `web/` | The pages (plain JavaScript) |
| `bridge/` | The ComfyUI extension |
| `workflows/` | Nine setup workflows and three optional partner workflows |
| `skills/` | The assistant's skills |
| `tools/` | The take review tool |
| `defaults/` | The shot-planning question list |
| `tests/` | Tests |

## Licence

Director is published under the MIT licence: see [LICENSE](LICENSE). The shipped workflows are built from ComfyUI's official templates by Comfy Org, also MIT: see [workflows/LICENSE-ComfyOrg-templates.txt](workflows/LICENSE-ComfyOrg-templates.txt).

## Status and limits

- Tested on Windows 11 with ComfyUI Desktop 0.47, an NVIDIA card with 16 GB, and Claude Code. Codex uses the same interface but was tested less. macOS and Linux were not tested.
- The guided setup was tested from a fresh copy through all steps. The bridge connects only after ComfyUI is restarted.
- Right-to-left languages are translated, but the layout was not checked for them.
- The packaged workflows follow ComfyUI's official templates; when ComfyUI or a model changes its nodes, update ComfyUI and check the Setup page.
