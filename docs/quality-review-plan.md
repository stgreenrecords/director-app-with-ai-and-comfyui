# Director quality review implementation plan

**Start here for Claude or Codex.** Read AGENTS.md, CLAUDE.md, README.md and REQUIREMENTS.md first. This is a proposed work plan, not a feature announcement. The pilot lives in [quality-review-pilot.json](quality-review-pilot.json). The first change is Q0 and Q1 below. It needs no generation, new models, account or network. Run tests directly with the project's Python. Preserve uncommitted camera work. This plan works on main independently of PR #2.

## Purpose

Find the first point where the film stops making sense. A prompt can omit the indispensable action. A beautiful still can put the lever out of reach. Two sharp endpoints can disagree about which hand holds it. A clip can contain every object and reverse cause and effect. Report these as separate findings with evidence and the cheapest useful retest.

Evaluate one short scene before scaling to a project of thirty shots. The person alone chooses the plan, look, images, takes and usable edit. Never produce a global quality score, a cinematic yes/no verdict or an automatic approval. A completed check only describes the evidence available.

## What exists and where it falls short

| Read first | What can be reused | Gap to cover |
|---|---|---|
| `server/plans.py`, `server/main.py` | Two plan reviewers, neighbouring shots, reference images, revision snapshots | Bind requirements to actual generated candidates, including the moment each requirement matters |
| `server/assets.py`, `web/studio.js` | Ordered references, candidates, selection history and neighbouring review JPEGs | No dedicated inspection of each candidate or the exact pair going to video |
| `server/helpers.py` and `skills/*/references/decisions.md` | Blocking, lighting, performance, production design, visual language and continuity cards used in planning and prompting | Trigger a small relevant subset when reviewing observed results |
| `server/cinematography.py` if present in the working tree | Coverage and consistency of camera descriptions from story, plans and prompts | These describe intent. Verify the actual frame edges, scale, landmarks, motion and focus |
| `tools/take_review.py` | Per-frame luma, sharpness, differences, abrupt changes, freezes, flicker, sampled faces and endpoint similarity | Whole-frame summaries miss a disappearing object, a wrong grip or detail loss within one region |
| `server/evidence.py` | Up to eight general frames, brief changes, motion estimates, crops, local visual questions and transcription | Record exact support for each fact, sample short events and distinguish unavailable evidence |
| `server/prompting.py`, `server/loop.py` | Text comparison, UNKNOWN and mismatch, allowances, cached descriptions | `result_of` can return `passed` when half the beats are observed or accepted and none contradict. A missing decisive beat can remain UNKNOWN. The comparison target is the prompt |

## Work in this order

Each checkbox is a reviewable change. Keep storage local. Do not start a batch or generate replacement media as a side effect of review. Use the smallest relevant test set after each change and the complete suite at milestones.

**Budget checkpoint.** Q0–Q1 exercise the reducer with fixtures only. Q2–Q3 are the first useful product milestone, a report on a still and a selected pair before paying for video. Prototype Q4 against the same report. Only then add Q5 and the sequence work in Q6. Reuse an existing review when its inputs are unchanged. During the pilot, cap review at one shared text comparison per shot and one targeted local follow-up for unresolved critical facts. Do not request one assistant call per card. For a zero-credit session, use saved observations and synthetic records with the deterministic reducer alone.

**Baseline measured in the working tree.** Calling `loop.result_of` with `OBSERVED, UNKNOWN, UNKNOWN, OBSERVED` returned `passed`. The two missing observations could be the pull and click in S3. The pilot has five contiguous shots, fourteen source requirements and sixteen diagnostic cases. IDs and links were checked. No detector has yet been evaluated on labelled media.

### Q0. Establish a reproducible baseline

- [ ] Read the pilot and add `tests/test_quality_contract.py`. Load the fixture and check unique IDs, ordered events, valid shot references, allowed exceptions and expected reasons. Use a copy of the fixture with the expected labels removed as reviewer input.
- [ ] Demonstrate the existing half-coverage case in `tests/test_loop.py`. Capture a second case where every prompt beat is observed but the prompt omits the plan's central event. Capture a third where a planned silhouette is intentional. Keep a record of the old outcomes for comparison.
- [ ] Collect existing stills and takes locally through Director where available. Start with one location, one actor, one prop, one reaction and a cut. Assign random trial IDs. Keep the person's annotations separate from all observer inputs. Use mock evidence until media and labels exist.

**Done when** the baseline and the same three cases can be replayed offline. Separate software fixtures from evidence that the observer can actually see a defect.

### Q1. Define the shot requirements and evidence rules

- [ ] Create `server/quality.py` with pure functions for normalizing requirements, observations and findings. Keep IDs stable across prompt changes. A requirement records source and revision, shot, subject, relation, reference role, region, time window, criticality and an explicit exception if any.
- [ ] Use the current assistant to extract a short checklist from the shot plan, story purpose, continuity and actual input order. Preserve the source phrase. Separate explicit requirements, optional craft suggestions and unresolved choices. Compare the prompt to that checklist before looking at media. Surface omissions and conflicting sources. Never turn an assistant suggestion into a mandatory creative rule.
- [ ] Implement a deterministic reducer. Each check has one of `supported`, `contradicted`, `unknown`, `waived` or `not_applicable`. Separate individual checks from a summary of outstanding evidence. A critical contradiction is shown even if every other check agrees. A critical unknown requests inspection. A waiver requires a recorded human decision with scope and revision. It never counts as observed evidence.
- [ ] In `server/loop.py` keep legacy comparisons readable. A shot with a new checklist must never end as matched if a required fact is absent, contradicted or unknown. If evidence is insufficient, request one bounded local recheck, then stop for inspection. Do not spend a generation retry on a missing observation. Preserve existing explicit allowances. A checklist-free old result stays labelled as legacy coverage until rechecked.
- [ ] Test omitted critical events, missing IDs, duplicate IDs, empty evidence, contradictory observations, unsupported quotes, occlusion, deliberate exceptions and stale decisions. Save human labels outside the observation and comparison requests.

**Done when** all required items are accounted for individually. Three observed objects cannot hide an unknown causal event. The assistant may flag a missing planned fact even when the prompt itself matches perfectly.

### Q2. Inspect one still before animation

- [ ] Add `server/image_evidence.py` using the existing image libraries. Decode the original with orientation applied. Record dimensions, aspect, intended delivery crop, clipped highlights and shadows, gradients at two scales and local contrast. Save normalized boxes and both source and delivery sizes. Include a whole-frame preview and native-resolution crops of focus, contact and identifying details.
- [ ] Reuse the local vision path in `server/evidence.py` for one image. Ask open questions about visible subjects, counts, positions, occlusions, readable lettering, hands, props, floor contact, gaze, lighting and depth. Every answer cites the crop or image. Missing local models leave semantic fields unknown and preserve the technical report.
- [ ] Compare the observation text to the checklist separately. A visibly empty, unobstructed region can contradict a requirement. A hidden hand or unreadable letter stays unknown. Distinguish a prompt omission from a visible generation error. Check character state and clothes against the intended version.
- [ ] Add a read-only **Inspect image** action to Shot Assets and Library in `web/studio.js`. Show the named region, what was observed, the planned fact, evidence and a proposed repair. Keep asset selection separate. Never overwrite an original.

**Done when** the inspection can locate an incorrect hand, missing visible prop and impossible contact in labelled trials, while a hidden prop is reported as unknown. Record what it misses. A deliberately soft background never fails merely for low sharpness.

### Q3. Inspect the actual first and last frame together

- [ ] Add `server/frame_pair.py`. Resolve the exact ordered inputs selected in Generate, including replacements and crops. Check aspect and effective resolution. Record roles such as endpoint, identity, texture, layout and lighting. Do not treat semantic references as endpoints.
- [ ] Match only regions expected to persist. Locate stable background landmarks and estimate alignment with inlier support. Normalize comparable crops to the smaller usable size and common luminance range. Compare edge energy at more than one scale, local contrast and presence of named features such as eyes, buttons, seam or lettering. Record both raw and normalized values. Check both endpoints against a clean reference when possible. Two equally degraded endpoints can agree.
- [ ] Use the following provisional diagnostic only for calibration. When a comparable in-focus region loses over a third of fine-scale edge energy and local contrast also falls, show a side-by-side region for inspection. A missing named feature gets its own check even if edge energy rises. Grain, sharpening halos, dense repeating patterns and moiré can increase energy. Test each. Avoid any automatic rejection based on this threshold.
- [ ] Disable pixel comparison for occlusion, newly exposed areas, intended rack focus, motion blur, new angle or unsupported alignment. Check geometry by relationships and separate view-specific landmarks instead. A different frame angle does not establish a moved wall. A single homography cannot explain depth parallax.
- [ ] In `web/generate.js` show paired crops at the same scale and list expected changes next to unexpected ones. Offer a specific action such as rebuilding only the closing frame from the chosen opening or replacing a poor source. Preserve the person's choice to continue.

**Done when** a softened foreground with sharp background, swapped prop, moved doorway, missing seam and equally weak pair are distinguishable from a planned focus change and a reverse angle. Validate on actual resized inputs. Record whether each flag predicted a visible defect in motion. Do not assume a softer endpoint necessarily causes a flat video.

**Source-driven controls.** Test an input with missing skin texture before trying an upscale, following [Hands Open](https://higgsfield.ai/@atman/projects/hands-open). Test repeating hatching for shimmer in motion and compare a specific facial study against an emotion word, following [A Long Lunch](https://higgsfield.ai/@chip_frames/projects/a-long-lunch). For spatial failures, compare a single grey camera view with the generated still before attempting a full motion guide, following [Scythers](https://higgsfield.ai/@acid_states/projects/scythers). Label foreground occluders and shelf, door and desk positions. Verify subject size against a reference object and also as a fraction of frame height. These are author reports that motivate tests.

### Q4. Turn craft guidance into concrete checks

- [ ] Add review request types to `server/helpers.py` and tests to `tests/test_helpers.py`. Start with existing cards. Add a dedicated review skill only for missing instructions. Follow the repository's card format and count tests. Keep the checklist in plain English and leave decisions to the person.
- [ ] Route only the relevant cards to the text comparator. The observer never receives the desired result. Require one evidence reference per claim and ask what remains unobservable. Return a proposed minimal repair and an alternative explanation.
- [ ] Add tests for each row below, with one intentional exception. Include the assistant's returned check IDs, regions and timestamps in validation. Drop invented observations and show them as unknown.

| Trigger and helper | What to compare | Flag or exception |
|---|---|---|
| Any story beat, visual-language | First readable subject, competing bright area, silhouette, negative space and what is concealed until the reveal | The crucial object is hidden at the reveal. Early concealment may be intentional |
| Framing or movement, blocking-and-camera | Headroom, bottom crop, subject fraction of the frame, horizon, eye height, camera side, near and far movement | The camera crosses the axis and reverses the action without a planned crossing. An intentional crossing needs a visible transition |
| Multiple actors or contact, production-design and blocking-and-camera | Left/right and front/behind graph, scale against a known object, reach, support, finger contact, gaze target | The hand passes behind a closed surface or the person looks away from the planned target. Unknown depth stays unknown |
| Lighting, cinematic-lighting | Source direction in world space, fill, exposure on the subject and adjacent surface, catchlights, contact shadows, depth separation | Independent light changes on the face. Allow silhouettes, soft overcast scenes and a moving source |
| Close-up or reaction, directing-performance | Neutral action, stimulus, first physical response, recovery, gaze and mouth movement | Reaction precedes the cue. A deliberately held expression needs no extra gesture |
| Speech, voice-direction | Speaker, exact words, onset, pauses, listener and final consonant | A transcript supports words only. Synchronization, stress and timbre need separate evidence or listening |
| Action or effects, effects-previsualization | Force, contact, displacement, delayed secondary motion and persistent result | A result happens before contact. A motivated supernatural exception must be in the plan |
| Neighbouring shots, script-supervision and stitching-shots | Hand, wardrobe state, injuries, screen direction, light, cut phase and sound bridge | An object returns to a previous state or an action repeats. Deliberate ellipses and inserts have their own rules |

**Done when** each finding names the affected moment, observation, intended relationship and repair. Feedback such as “make it more cinematic” without a concrete discrepancy is rejected.

### Q5. Inspect time, performance and meaning

- [ ] Reuse `tools/take_review.py` measurements and `server/evidence.py` event detection. Keep general samples. Add a bounded second pass at contacts, reveals, cuts, motion peaks and sudden changes. Include frames on both sides and use actual presentation timestamps. Preserve short events. Scan long takes in chunks to avoid holding full-resolution frames in memory.
- [ ] Track stable scene points separately from moving subjects. Check trajectory, direction, framing, residual wobble, speed and end hold. Restart tracks at cuts and after occlusion. Report lost tracking. Do not infer a lens or exact 3D camera move from one 2D estimate.
- [ ] Extract an observed event list without giving the model the expected action. Compare ordered relations such as before, after, remains, disappears and returns. Require evidence before and after each irreversible change. A still cannot establish causation. If the decisive instant is between samples, inspect that interval once and show any remaining gap.
- [ ] Compare the selected out-frame and in-frame across cuts, including audio lead or tail. Separate evidence of a spoken line from the person speaking it. The person can mark a usable span without approving a take. Flag adjacent checks for refresh when that span changes.

**Done when** a three-frame disappearance, wrong event order, early reaction, jump in motion, wrong speaking face and duplicated action have distinct reproducible cases and time-localized findings. No extra generation is triggered.

### Q6. Integrate and measure

- [ ] Create local, project-scoped records outside ComfyUI outputs. Key observations by content digest, crop or sample timestamps, observer model, settings and question version. Key comparisons by observation IDs, plan revision, prompt, reference order and roles, active cards, waivers and neighbouring trims. Changing the plan reuses eligible observations but invalidates the comparison. Changing media invalidates dependent observations and joins.
- [ ] Add read-only review routes in `server/main.py` and a shared view for Studio, Generate and Takes. Show outstanding critical contradictions, unknowns, waivers and evidence separately. A click opens the crop or timestamp inside Director. Provide recheck and a reasoned human exception. Do not repurpose the existing approval button.
- [ ] Keep review jobs separate from generation jobs. A local ComfyUI graph goes through the person's window and existing bridge. The server never submits directly. Keep the take, frames, crops and audio local. The connected assistant only receives evidence text for take comparison. The first implementation can use the same local-only observation policy for stills.
- [ ] Run the pilot below and compare against Q0. Log review latency, model calls, false alarms, evidence gaps and how many rerenders the person avoided. Stop if review costs more effort than fixing the detected problems.

## First implementation interface

Keep the first tests independent of FastAPI, ComfyUI and the connected assistant. The exact names can change with the implementation.

| Function | Inputs | Output |
|---|---|---|
| `validate_contract` | Shot requirements, critical IDs, event order and source revision | Typed contract or specific input errors |
| `compare_prompt` | Contract and the actual prompt | Explicit missing or conflicting instructions, separate from media findings |
| `reduce_evidence` | Contract, observations, proposed findings and scoped human waivers | One result per requirement plus lists of contradictions, unknowns, waivers and invalid evidence references |
| `review_next_step` | Results, media revision and whether a targeted recheck has been used | Request local evidence, show the person the outstanding issue, or finish observation. Never queue a render |

Example for S3. The expected fact R6 is a downward pull after the grip. The observer only gets a neutral question such as “What moves in this region, in which direction, and when?” It reports a closed hand at 10.8 seconds and an illuminated shade at 13.2 seconds. That is insufficient to support R6. Request the intervening frames around the hand once. If still hidden, retain `unknown`, identify the gap and ask for inspection. Never rewrite the prompt or invent a pull because the lamp lit up. Times here illustrate a synthetic case.

## Pilot and measurement

Use [the 1895 Lumière film](https://catalogue-lumiere.com/arroseur-et-arrose-i/) as an optional reference for the ordering of a visible cause, interruption, investigation and consequence. [Larousse describes its fixed single shot](https://www.larousse.fr/encyclopedie/film/lArroseur_arros%C3%A9/782). For a copy supplied for analysis, time the actual version, mark events and compare directly against those marks. A single fixed view cannot test continuity across edits. The separate original pilot covers that gap. Do not present invented timecodes as annotations of the film.

The [pilot fixture](quality-review-pilot.json) specifies five shots totalling 25 seconds. Start with just the middle contact and consequence. Reuse an existing still, its intended endpoint and one take per shot if available. Review without generation first. For a live trial with the person's budget, change one input at a time and keep the original. Do not render a full minute to test an unproven detector.

1. Blind the cases. Record expected issue, affected region or event interval and allowed exceptions separately. Use clean examples as well as controlled defects. Measure software logic with fixtures and actual detection with human-labelled media separately.
2. Compare the current loop, deterministic measurements alone, local observations plus measurements, then text comparison with targeted cards. Keep inputs identical. Measure each addition against the previous condition.
3. For each category report actual counts of true positives, missed defects, false alarms and unknowns. A hit needs the right subject and relationship, plus the labelled region or time interval. A vague warning receives no credit. Unknowns on observable defects count as misses for recall. Correctly deferred hidden facts are recorded separately. Record clean controls falsely flagged and cases sent for manual inspection.
4. Development target for a later held-out batch of ten critical defects and ten clean controls is at least nine localized hits and at most one clean false alarm. Allow zero cases where a missing critical observation gets reported as supported. These are proposed targets. A small pilot cannot establish reliability. Freeze thresholds before a second scene with different light, subject and camera.
5. The person decides which diagnostics help. Expand to more shots only after the second scene. Keep a record of failures by model and shot type.

## Local model choices

Start with installed models recognized by `evidence.choose_models`. Try [Qwen3-VL 8B](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) on images and existing Gemma speech support, then compare the smaller 4B vision model on identical crops. Verify ComfyUI sees the files and measure memory and time before choosing. Avoid loading generation and analysis together on a constrained GPU.

On the development machine the selector recognized Qwen3-VL 8B INT8 and Gemma 4 E2B INT8 by filename in the shared model directory. This was an offline discovery check. Model loading, memory use, speed and accuracy remain unmeasured. Keep all model paths configurable.

For motion begin with [OpenCV feature tracking](https://docs.opencv.org/4.13.0/d4/dee/tutorial_optical_flow.html) and forward/backward consistency. Only if correspondence across appearance changes remains a measured problem, evaluate [DINOv2](https://github.com/facebookresearch/dinov2) features on matching regions offline. Similar features do not prove the count, orientation or function of a prop. No new dependency is required to begin Q0–Q3.

## Handoff for the next implementation session

Read the pilot. Implement Q0 and Q1 first in a small change. Start with a failing critical-unknown test, then a pure reducer and adapter for the existing loop. Keep the existing no-checklist behavior explicitly covered. Run `tests/test_quality_contract.py`, `tests/test_loop.py`, `tests/test_prompting.py` and `tests/test_director_regressions.py` directly. Report what was measured, what is still unknown and the next unchecked item. Mark boxes only after verification. Do not install models, spend credits or touch user media to complete this step.
