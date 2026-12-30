# Director

Director is a local app for making films, trailers and shorts with AI video models. It runs on your computer, in your browser, next to [ComfyUI](https://www.comfy.org). You bring the idea; Director takes it from a few sentences to a script, a shot list, the pictures each shot needs, generated takes, and a sequence of approved takes.

An AI assistant, Claude Code or Codex, works inside Director with you: it challenges your story, checks that shots will cut together, writes prompts for each video model, compares takes with their prompts, translates the whole app into your language, and sets Director up on your computer. **You remain the only one who approves anything**: a plan, a picture, a take.

[Story and shots](#working-with-director) · [Workflows](#workflows) · [Skill diagrams](#skills) · [Requirements](REQUIREMENTS.md)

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

### Turn a trailer script into shots

For **Trailer** and **Teaser**, proposing a split from a saved script adds an editing pass. The assistant groups consecutive script lines and proposes the picture changes within each passage. One line of dialogue can run across several shots. Two successive cues can share a continuous view. The proposal keeps cut duration separate from the length of a generated take.

After you use a proposal, open **Script lines and proposed picture changes**. Each V label links a proposed view to a shot through its purpose. Review unlinked views, combined views and order changes. The links do not establish that the image shows everything written in the script. Check participants, time, contact, reaction and outcome against the actual action and framing. Keep identities needed for staging in the action and use a separate screen description whenever those facts should stay hidden from a viewer. Changing the script or outline makes the old map stale.

### Check a storyboard before generating media

On **Story**, use **Check readings only** for a first impression at selected shots. **Deep check** also looks for missed events and separates the final dramatic action, title and ending. Pin a critical action by entering its shot number or a question such as `12 Can we see the lock engage?` on a separate line. A pin adds a stop immediately before that shot when possible. Automatic selection can miss an essential gesture.

Each deep stop starts two fresh assistant sessions. Each sees only the screen descriptions up to that stop, with durations and bracketed cues hidden from the text. If a separate description is absent, action and framing supply the text. Check that the fallback does not disclose identities or intent. Only the comparison editors see your questions and the story. Examine the quotations and differences, especially where the readers disagree. Two readings can share a mistake.

**Screen description notes** lists possible omissions and hints. **Test suggestions on a copy** spends another set of calls on temporary replacements. A suggestion can itself give away the answer. Check it against the original before editing. **Recheck the same shots** follows saved shot IDs after edits. It uses the previously selected version of the descriptions. Changed text and a changed interpretation are reported separately. None of these actions completes the full story review.

Deep checks can take minutes and use many tokens. **Pause after active sessions** lets the current calls finish. **Resume deep check** uses the saved questions and skips responses already recorded in the same project and check. Keep the story, assistant settings, language and app version unchanged. The two readers always have separate records. After a response repeatedly fails validation, close the paused check and start a fresh one. Closing ends recovery and retains the project archive.

**Assistant usage for this project** shows locally recorded CLI counters when available. The local `assistant-usage.sqlite3` stores attempt metadata under a hashed project identifier. It omits prompts, replies, media and account details. Cache and reasoning figures can be subsets of other counts. Missing counters are unknown. This log cannot measure your subscription balance.

### Inspect an image or a pair

In the asset library use **Inspect image** to examine a crop, contrast, clipping and detail locally. In a first-and-last-frame setup choose **Compare first and last**. Select a region and confirm comparable framing and focus only when appropriate. Director attempts to align common features and can flag a drop in fine detail. A new camera angle, a focus change, grain or a different subject can invalidate the comparison. Always check the crops yourself. These measurements do not identify a character, judge composition or verify continuity.

### Match the prompt

To investigate one existing take without generating another, open **Check required facts**. Write one observable fact per line or use **Suggest facts from the plan** and add the relevant items yourself. Check the source quotes and any gaps in the current prompt. **Check existing take only** requests a fresh local description of the latest take and can request one additional description. The comparison assistant receives text only. An unmentioned detail may have escaped the local description. Inspect the take before changing the prompt.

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

Director includes **25 [skills](skills/)**. Seven cover setup, story and prompts. Five more apply to trailers and teasers. The remaining thirteen supply craft advice for specific requests. Each name below opens the Markdown instructions that ship with Director.

[Story and editing](#story-and-editing) · [Shot plans and prompts](#shot-plans-and-prompts) · [Independent checks](#independent-checks) · [Craft helpers](#craft-helpers)

### Story and editing

Choose **Trailer** or **Teaser** in **Story** to add the five trailer skills. The diagram follows a proposed script through the full story review. Blue labels show general skills, orange labels show trailer skills and green labels in the following diagrams show craft helpers.

![Trailer workflow from logline and idea challenge through script, proposed picture changes, shot split, independent reading and full review.](docs/images/skills-story.svg)

| Skill | When Director uses it |
|---|---|
| [`planning-script`](skills/planning-script/SKILL.md) | Propose loglines, a script or a shot split. Challenge the idea or the split. |
| [`trailer-dramaturgy`](skills/trailer-dramaturgy/SKILL.md) | Find the trailer's central question and choose events for the logline, idea challenge and script. |
| [`trailer-reveal-design`](skills/trailer-reveal-design/SKILL.md) | Track what viewers can infer at the idea, script, edit and split stages. |
| [`trailer-montage`](skills/trailer-montage/SKILL.md) | Plan picture and sound together across the script, edit and shot split. |
| [`trailer-shot-design`](skills/trailer-shot-design/SKILL.md) | Turn script lines into proposed picture changes and stage them as shots with observable actions. |
| [`stitching-shots`](skills/stitching-shots/SKILL.md) | Check adjacent shots when proposing or challenging a split. Carry the joins into frame and video prompts when the shot has story context. |
| [`story-review`](skills/story-review/SKILL.md) | Review the full plan for engagement, surprise and points where a viewer might lose interest. |
| [`trailer-review`](skills/trailer-review/SKILL.md) | Compare intended reveals with the evidence in screen order during the full trailer or teaser review. |

**Follow one event through the edit.** A trailer script proposal includes an editable outline. A block such as `B1` records what the audience learns. When you [propose a split from a saved script](#turn-a-trailer-script-into-shots), the edit plan assigns labels such as `V1` and `V2` to proposed pictures. Shot purposes link back to these labels. Older and pasted scripts can work without an outline. If the outline and script disagree, the script takes precedence.

For example, the script says a woman locks a door and a child hears the click. One view might show the bolt sliding home. The next might show the child looking up as the click carries across the cut. Both labels could be present even if the split only shows the woman's hand resting on the handle. Check that the bolt actually moves and the child reacts.

The split shows label references and the shortest and longest spans of five consecutive timed rows. Unknown lengths break a span. These observations help locate passages to inspect. They do not measure artistic quality. Enter edit lengths in seconds, including fractions. Set source take duration separately when generating. Installed workflows still control their own durations.

### Shot plans and prompts

The shot plan has two reviewers. The first considers staging, performance, voice and light. The second looks for continuity and design issues. When you choose **Write prompt**, the selected model determines which model guidance Director sends. You decide when to generate through your ComfyUI window.

![Setup skill, the two shot plan reviewers, image and video prompting skills, and the extra guidance for neighbouring shots.](docs/images/skills-production.svg)

| Skill | When Director uses it |
|---|---|
| [`director-onboarding`](skills/director-onboarding/SKILL.md) | Guide setup and check requirements before production. |
| [`still-prompt-composition`](skills/still-prompt-composition/SKILL.md) | Choose what an image contains, where the camera stands and which instant to show. |
| [`image-prompting`](skills/image-prompting/SKILL.md) | Describe references, edits and photographic detail for Nano Banana, Seedream 5.5 or Ideogram 4.6. |
| [`video-prompting`](skills/video-prompting/SKILL.md) | Describe motion, timing and sound for LTX, MiniMax H3 or Seedance 2.6. |

A Library portrait can use costume and lighting advice without a neighbouring shot. A first or last frame linked to a story shot also gets the context for the cut. For example, if a sleeve is rolled up at the end of one shot, check the same arm in the next frame.

For a reusable garment, accessory or close-up, choose **Object** in the Library and describe the view and visible details. For a fitted outfit, use a **Character** variant. In the Library or Shot Assets, add your references and open **Reference roles for the prompt assistant**. Assign any partial references, then use **Write prompt**. Check the image numbers and the intended wearer before pressing **Generate**. Roles guide prompt writing only. Recheck the text whenever references change. The effect of extra detail images is unproven. See the [one-detail comparison](skills/costume-design/references/detail-test.md).

### Independent checks

The first reading and the full review answer different questions. A reader reports what can be understood **up to a selected shot**. The full reviewer can compare those observations with the intended story. [Deep check](#check-a-storyboard-before-generating-media), [image inspection](#inspect-an-image-or-a-pair) and [take comparison](#match-the-prompt) have separate inputs and limits.

![What the independent readers, full reviewer, local image checks and take comparison assistant can see.](docs/images/skills-checks.svg)

**Separate production facts from screen evidence.** In the door example, the action can identify the woman as the child's aunt. If that relationship is a later reveal, the screen description could say “A woman slides the bolt. A click sounds. The child looks up.” Include a sound bridge here if it appears only in the cut notes. Leaving this field blank gives the reader the action and framing, which can disclose the relationship.

**Choose stops.** In a standard trailer or teaser review, an editor selects three stops around clues, reveals and returning details. Director adds the ending. Plans with four shots or fewer use every shot. A comma-separated list replaces the selection. For other formats, enter explicit stop numbers to opt in. Leaving the field empty in those formats keeps the single full-plan review.

**Read independently.** Each standard stop starts a fresh assistant session with screen text and shot durations from the beginning through that stop. It has no project brief, outline, purpose, cut notes, selection reasons, previous feedback or later rows. The reader can flag possible hints in the text, but cannot undo seeing them. In **Deep check**, two readers work separately at each stop with durations and bracketed cues hidden.

The usual full-plan review compares the recorded observations, expectations and evidence with the intended story. The full curve is retrospective. **Check readings only** runs a separate comparison without changing the curve, findings or required reviews. **Recheck the same shots** follows saved shot IDs through edits and compares the last two checks. A removed shot is left unmatched. Extending an automatically checked ending adds the new ending. If all the saved stops disappeared, start a new check. A review from before this feature needs a new check to establish those IDs.

For automatically selected moments, the comparison editor receives the same diagnostic question each time, only after the independent responses are recorded. Check that the question still applies after a rewrite. Run a new selection if the story has moved on. A guess about the next event alone is insufficient evidence of an early reveal.

Editing the plan hides stale comparisons. If you change the action or framing while keeping a separate screen description, update, clear or confirm it before reading again. Saving alone never calls the assistant. A standard readings-only check needs one request per stop and one comparison, plus one selection request for automatic stops on longer splits. Invalid selections and misquoted evidence are retried once. The same text can produce different readings. These checks do not screen footage or approve anything.

### Craft helpers

Director adds short decision cards to the requests shown below. The assistant uses a card only when the material raises its question. You decide story facts and approve plans, images and takes.

![Default helper assignments across story, split, both shot plan reviews, image prompts and video prompts. The table below lists the same assignments.](docs/images/skills-helpers.svg)

- `story` covers the idea challenge and script proposal. Logline proposals use no craft cards by default.
- `split` covers the split proposal and challenge. The earlier edit plan uses the three trailer skills shown in the [story diagram](#story-and-editing).
- `plan-main` and `plan-edge` are the first and second shot plan reviews.
- `image` and `video` cover prompt writing. Location images skip `costume-design` by default.

| Helper | What it examines | Default requests |
|---|---|---|
| [`horror-direction`](skills/horror-direction/SKILL.md) | What viewers know and fear, when clues appear and how they pay off | `story`, `split` |
| [`suspense-direction`](skills/suspense-direction/SKILL.md) | How a wait is built and held inside a shot or a short run of shots | `story`, `split`, `plan-edge` |
| [`visual-language`](skills/visual-language/SKILL.md) | What repeats and what changes in space, tone, colour and rhythm | `story`, `split`, `plan-edge`, `video` |
| [`assistant-director`](skills/assistant-director/SKILL.md) | Breakdown, shared dependencies, readiness and order of preparation | `split` |
| [`blocking-and-camera`](skills/blocking-and-camera/SKILL.md) | Camera placement and movement, sightlines, axis, height, shot size and coverage | `split`, `plan-main`, `video` |
| [`directing-performance`](skills/directing-performance/SKILL.md) | What a character wants, the cue and the change it causes | `plan-main`, `video` |
| [`voice-direction`](skills/voice-direction/SKILL.md) | How a line, an off-screen voice, breath or silence sounds | `plan-main`, `video` |
| [`cinematic-lighting`](skills/cinematic-lighting/SKILL.md) | Where the light comes from, what it does to faces, what must match between angles | `plan-main`, `image`, `video` |
| [`production-design`](skills/production-design/SKILL.md) | What makes a place or an object the same one in every shot | `plan-edge`, `image` |
| [`costume-design`](skills/costume-design/SKILL.md) | Garment construction, fabric, wear and accessory continuity | `plan-edge`, `image` |
| [`script-supervision`](skills/script-supervision/SKILL.md) | Props, hands, wardrobe, injuries and voice carried from shot to shot | `plan-edge` |
| [`effects-previsualization`](skills/effects-previsualization/SKILL.md) | The stages of a visible change, physical contact, what must stay recognisable | `plan-edge` |
| [`creature-design`](skills/creature-design/SKILL.md) | A creature or changed body as a construction that holds between frames | `plan-edge`, `image` |

**Project settings.** A list under `craft_helpers` replaces the defaults for that request. For example, `{"story": [], "image": ["cinematic-lighting"]}` turns off story cards and sends only lighting cards for image prompts. Other requests keep their defaults. An explicit image list also applies to locations.

A project can supply its own story, prompt or helper instructions under `.claude/skills/<name>/` or `.agents/skills/<name>/` in the project folder. See the [trailer stages](server/trailer.py), [story requests](server/story.py), [helper assignments](server/helpers.py) and [model guidance](server/prompting.py) for how Director builds requests.

The cards were written from books on directing, cinematography, design and production, in our own words. Each helper names its sources and says what they do not cover. `blocking-and-camera` and `creature-design` are preliminary because one of their sources could not be read in full.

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
| `docs/` | Production guides, review plans and the [skill diagrams](docs/images/) |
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
