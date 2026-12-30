# Director quality review implementation plan

**Start here for Claude or Codex.** Read AGENTS.md, CLAUDE.md, README.md and REQUIREMENTS.md first. The pilot lives in [quality-review-pilot.json](quality-review-pilot.json). Several steps have software tests. Validation on labelled media is still outstanding.

**Current implementation.** The checklist in Match the prompt checks an existing take against the current prompt. A person chooses the required facts. Suggestions must cite the saved shot plan or action. For missing evidence the comparison can request one follow-up description. A contradiction or unsupported critical fact stops for inspection. The technical inspection in Assets, Library and Generate shows source measurements. The paired test needs confirmation of comparable view and focus, plus matching landmarks. Semantic still review, exact workflow delivery transforms, region-specific follow-up questions, human waiver controls and calibration on labelled media remain open.

## Purpose

Find the first point where the film stops making sense. A prompt can omit the indispensable action. A beautiful still can put the lever out of reach. Two sharp endpoints can disagree about which hand holds it. A clip can contain every object and reverse cause and effect. Report these as separate findings with evidence and the cheapest useful retest.

Evaluate one short scene before scaling to a project of thirty shots. The person alone chooses the plan, look, images, takes and usable edit. Never produce a global quality score or an automatic approval. A completed check only describes the evidence available.

The review answers five questions and keeps the answers apart. A sharp clip can make no sense, and a clear one can look flat.

| Question | Answered in |
|---|---|
| Is the picture or clip technically usable? | Q2, Q5 |
| Is there enough detail, and do the two end frames match in detail? | Q2, Q3 |
| Does it show what the story needs, in the right order? | Q1, Q5 |
| Is it cinematic? | Q4, as a verdict from named criteria |
| Do the shots hold together as one film? | Q4 and Q6, as remarks on the whole sequence |

## What exists and where it falls short

| Read first | What can be reused | Gap to cover |
|---|---|---|
| `server/plans.py`, `server/main.py` | Two plan reviewers, neighbouring shots, reference images, revision snapshots | Bind requirements to actual generated candidates, including the moment each requirement matters |
| `server/assets.py`, `web/studio.js` | Ordered references, candidates, selection history and neighbouring review JPEGs | No dedicated inspection of each candidate or the exact pair going to video |
| `server/helpers.py` and `skills/*/references/decisions.md` | Blocking, lighting, performance, production design, visual language and continuity cards used in planning and prompting | Trigger a small relevant subset when reviewing observed results |
| `server/cinematography.py` | Coverage and consistency of camera descriptions from story, plans and prompts | These describe intent. Verify the actual frame edges, scale, landmarks, motion and focus |
| `tools/take_review.py` | Per-frame luma, sharpness, differences, abrupt changes, freezes, flicker, sampled faces and endpoint similarity | Whole-frame summaries miss a disappearing object, a wrong grip or detail loss within one region |
| `server/evidence.py` | Up to eight general frames, brief changes, motion estimates, crops, local visual questions and transcription | Record exact support for each fact, sample short events and distinguish unavailable evidence |
| `server/prompting.py`, `server/loop.py` | Text comparison, UNKNOWN and mismatch, allowances, cached descriptions | `result_of` can return `passed` when half the beats are observed or accepted and none contradict. A missing decisive beat can remain UNKNOWN. The comparison target is the prompt |

## Work in this order

Each checkbox is a reviewable change. Keep storage local. Do not start a batch or generate replacement media as a side effect of review. Use the smallest relevant test set after each change and the complete suite at milestones.

**Budget checkpoint.** Q0–Q1 exercise the reducer with fixtures only. Q2–Q3 are the first useful product milestone, a report on a still and a selected pair before paying for video. Prototype Q4 against the same report. Only then add Q5 and the sequence work in Q6. R0 and R1 of the remake trial cost no generation. Do R0 beside Q1, then repeat R1 after each of Q2 to Q5, so that every new check is measured on real film. Reuse an existing review when its inputs are unchanged. During the pilot, cap review at one shared text comparison per shot and one targeted local follow-up for unresolved critical facts. Do not request one assistant call per card. For a zero-credit session, use saved observations and synthetic records with the deterministic reducer alone.

**Baseline measured in the working tree.** Calling `loop.result_of` with `OBSERVED, UNKNOWN, UNKNOWN, OBSERVED` returned `passed`. The two missing observations could be the pull and click in S3. The pilot has five contiguous shots, fourteen source requirements and sixteen diagnostic cases. IDs and links were checked. No detector has yet been evaluated on labelled media.

### Q0. Establish a reproducible baseline

- [x] Read the pilot and add `tests/test_quality_contract.py`. Load the fixture and check unique IDs, ordered events, valid shot references, allowed exceptions and expected reasons. Use a copy of the fixture with the expected labels removed as reviewer input.
- [x] Demonstrate the existing half-coverage case in `tests/test_loop.py`. Capture a second case where every prompt beat is observed but the prompt omits the plan's central event. Capture a third where a planned silhouette is intentional. Keep a record of the old outcomes for comparison.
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
- [ ] Measure tone and colour for the verdict: the largest fully white area and the width of the ramp around it, the tint of near-neutral greys in dark, middle and light areas, and the brightness of the face beside its surroundings. Report numbers only. The share of black or white pixels alone proves nothing.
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

- [ ] Add review request types to `server/helpers.py` and tests to `tests/test_helpers.py`. Start with existing cards. Add one new skill, `cinematic-review`, with one card per criterion of the verdict and per whole-film check below. It refers to existing cards by ID and does not repeat them. Follow the repository's card format and count tests. Keep the checklist in plain English and leave decisions to the person.
- [ ] Use the still-image cards that exist. `still-prompt-composition` (P10 to P29) already says how a frame should be built. `photo-critique` (K1 to K34) says how to inspect one and choose among candidates, but it is only installed beside Director on the development machine. Bring it into `skills/` in the repository's card format and in English, with its source list and a count test.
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

#### The cinematic verdict

Each still, end-frame pair and take gets one of three answers: **cinematic**, **not cinematic** or **cannot tell**. Code computes the answer from the criteria below. No model is asked “is this cinematic?”, because the reply cannot be checked. Keep that question only as a baseline that the criteria must beat.

Each criterion has a weight. A **veto** marks a visible error that no style excuses unless the plan says so. A **remark** marks a weakness that good films also contain.

- **Not cinematic:** a veto criterion that applies is contradicted, or three or more remarks are, and the person has not accepted them as intended.
- **Cannot tell:** not the above, but a veto criterion is still unknown after the one allowed recheck, enough remarks are unknown to reach three, or fewer than four criteria apply.
- **Cinematic:** every veto criterion that applies is supported and the remarks cannot reach three.

The first version let any single criterion reject a picture and allowed each to be wrong on 1 good frame in 20. If the errors are independent, eight such criteria reject about 34% of good stills and twelve reject about 46% of good takes. With vetoes wrong on 1 in 100, remarks on 1 in 20 and a limit of three remarks, the same estimate is about 4% for stills and 7% for takes. Real errors are not independent, so R1 measures the whole verdict as well.

The verdict always lists the failed criteria with the region or time, the reason and the smallest repair. It never selects, approves, hides or queues anything. Celebrated photographs break nearly every criterion below on purpose, so the person sees every candidate, including those with a bad verdict. The person can overrule it with a reason, and that case joins the calibration set.

| ID | Criterion | Weight | What is measured or asked | Contradicted when | Fine when planned | Cards |
|---|---|---|---|---|---|---|
| C1 | One clear subject | Remark | What is seen first? Compare local contrast and sharpness at the subject with the rest. The brightest area is not always the subject | Something the shot is not about draws the eye first | The subject is hidden until a reveal | VL1, CL6, K5, K10 |
| C2 | Light has a source | Veto | Where does the light come from, which side of the face and objects is lit, and are the shadow edges sharp or gradual? | Lit sides, shadows or shadow edges clearly disagree and no second source explains it | Overcast sky, several visible sources, a visible lamp that roughly explains the light, a look that ignores light logic | CL1, CL17, P25 |
| C3 | Light gives shape | Remark | Difference between the lit and shadow side. Separation from the background by brightness or by colour. A reflection in the eyes | The face is evenly lit from the front and merges with the background, or the eyes show no light | A flat or very bright look, a silhouette | CL2, CL7, CL16, K17 |
| C4 | The subject belongs in the place | Veto | Contact shadow, brightness against nearby surfaces, light side, edge quality, sharpness, grain, scale against a known object | The person, sky or object looks pasted in | A screen, dream or collage in the plan | CL5, PD6, K21 |
| C5 | Depth | Remark | Which things are nearer and farther, and what shows it? Does blur grow with distance, and are things at one distance equally sharp? | Only one readable plane, or blur that ignores distance | Flat composition, macro insert | VL4, BC10, P24 |
| C6 | Deliberate framing | Veto for a part the action needs, otherwise a remark | Subject height as a share of the frame, headroom, what each edge cuts | Veto: an edge cuts a hand, head or prop the action needs. Remark: the shot size differs from the plan | A planned crop | VL5, BC2, P13, K13 |
| C7 | Real surfaces | Remark | Describe skin, cloth, wood and metal separately at full size. Compare fine detail between areas of similar brightness | Different materials share one smooth, glossy or waxy surface | Out of focus, too far away or too dark to see | PD14 |
| C8 | Controlled tone and colour | Remark | Largest white area and the ramp around it, detail left in the shadows, face brightness, tint of greys beside skin, spread of saturation, colours against the chosen look | Light areas end abruptly in flat white, greys carry a tint no light explains, or every colour is equally strong | A look the person chose | VL8, CL18, P28 |
| C9 | The camera has a reason | Remark | Path, start, end and speed. What does the move reveal or follow? Near things grow faster than far things when the camera travels, equally when it zooms | It drifts, reverses or stops without a cause in the shot, or a planned move is only an enlargement | Handheld or drifting view in the plan | BC8, BC9 |
| C10 | Weight and contact | Veto | What touches what, when, and what moves afterwards? Can this thing work this way? | Things slide, pass through each other or react before contact | A supernatural rule in the plan | FX5, FX6 |
| C11 | Acting has a cause | Remark | What changes in the eyes, breath and body, and after which event? | The expression never changes, or changes before its cue | A held face in the plan | DP3, DP5 |
| C12 | Detail survives motion | Veto | Fine detail of the named regions from the first to the last frame. Fine noise that changes at random every frame is grain | Texture melts, boils or fades while the region stays in focus | Motion blur, focus change | PD14 |
| C13 | The cut has a reason | Veto | Size, angle, screen direction, action phase and new information on both sides. Is the point of interest at the same place on the screen? | The two views are nearly the same, the action repeats, or the screen direction flips | A planned jump cut | BC11, CL9 |
| C14 | Outlines are clear | Veto for a part the action needs, otherwise a remark | Where do two things touch or overlap so that their edges are hard to tell apart? Which parts of each face and hand are hidden, and by what? | A pole grows from a head, two bodies fuse, an arm or prop covers the eye, hand or object that matters | Embrace, crowd, planned concealment | P16, P17, K14 to K18 |
| C15 | A caught moment | Remark | Where does each person look? What has just happened and what is about to happen? What is the person doing if the figure is filled with black? | People face the lens and hold still, or the gesture has neither begun nor finished | Singing or speaking to the camera, a portrait, a confrontation | P15, P21, K19, K22, K28 |
| C16 | A lived-in place | Remark | Who lives or works here, and which three things show it? What is out of place or cannot be identified? What does each edge cut? | Everything is new and whole inside the frame, or the picture holds people, objects or lettering that nobody planned | A bare set, a studio | P13, P14, K10 |
| C17 | Motion looks filmed | Remark | Blur length divided by the shift per frame. Ordinary filming at 24 frames per second gives about 0.5 | Fast movement is crisp and stutters, or it is smeared far beyond its speed | Slow motion, a short shutter | None yet |

C1 to C8 and C14 to C16 apply to stills and takes, C9 to C12 and C17 to takes, C13 to two neighbouring shots. The verdict on a pair is the weaker of its two frames. Not cinematic is weaker than cannot tell.

For an opening frame C14 and C15 matter most. An arm that merges with the body leaves the video model to guess where it is. The opening frame should hold a gesture about to begin, the closing frame a finished one.

- [ ] Write the cards and `cinematic_verdict` in `server/quality.py`. Store the weight and the measured values with each result. Test all three answers, one contradicted veto, two and three contradicted remarks, unknown remarks that could change the answer, a planned exception, an overruled verdict and a shot where too few criteria apply.
- [ ] Observe locally with neutral questions, then send one text comparison per shot. The connected assistant already receives reference pictures when it writes prompts, so also try it as a second observer of stills with the same neutral questions. Keep whichever finds more real faults. Takes stay local.
- [ ] Compare candidates criterion by criterion. For two stills of one shot ask “A, B or no visible difference?” for each criterion, in both orders. An answer that changes with the order counts as no difference. Report the candidate that loses nothing the shot needs, or name the trade-off. The person chooses.
- [ ] Change the rule in AGENTS.md in the same commit. It now says that the assistant never gives an overall quality verdict. Director's owner asked for this one on 27 December 2026. Say that code derives it from named criteria and that it approves nothing.
- [ ] Calibrate in R1. A veto that fails on more than 1 in 100 frames of real film becomes a remark. A remark that fails on more than 1 in 20 is rewritten or only shown without counting. The limit of three remarks is provisional.

**Done when** the verdict accepts the real film, names a reason the person agrees with on pictures they rejected, and does both better than the plain question to a model.

#### The whole film

A shot can pass alone and still not belong to the film. These checks look at all selected stills or takes together, in story order. They only produce remarks. The film gets no verdict.

| ID | What holds the film together | What is measured or asked | Fine when |
|---|---|---|---|
| F1 | One look inside a scene | Black level, middle brightness, contrast, skin, near-neutral greys and saturation of each shot. Compare only shots in the same place and time. Compare light in the space of the scene, because two people who face each other are lit from opposite sides of the screen | A dream, a memory, a second world |
| F2 | Varied views | Face height and position in the frame, head direction and camera height over the film. Show it when nearly all are alike | One view is the idea, such as a song performed to the camera |
| F3 | Rhythm | Length of each shot beside the number of faces, planes and words to read. Show runs of nearly equal lengths | Deliberately slow or very fast cutting |
| F4 | Place and performance carry over | Does one shot of the scene show everybody? Does each person keep looking to the same side of the screen? Do face and posture at the out-frame fit the next in-frame? | Disorientation, a jump in time |
| F5 | Sound | Gaps of digital silence, jumps of the background level at joins, speech against music, and the spoken words against the script. Which contacts are visible, and is each one heard? Measure the final mix, not the raw takes | A planned silence |

F1 needs to know which shots share a place and a time. Take it from the story and the shot plans, and ask the person when they do not say.

**Done when** a shot with a foreign colour cast, a scene without orientation, a run of identical framings and a silent gap at a join are each found, and a change of place is not reported as a fault.

### Q5. Inspect time, performance and meaning

- [ ] Reuse `tools/take_review.py` measurements and `server/evidence.py` event detection. Keep general samples. Add a bounded second pass at contacts, reveals, cuts, motion peaks and sudden changes. Include frames on both sides and use actual presentation timestamps. Preserve short events. Scan long takes in chunks to avoid holding full-resolution frames in memory.
- [ ] Track stable scene points separately from moving subjects. Check trajectory, direction, framing, residual wobble, speed and end hold. Restart tracks at cuts and after occlusion. Report lost tracking. Do not infer a lens or exact 3D camera move from one 2D estimate. Compare how near and far points grow to tell a move from a zoom.
- [ ] Measure motion blur against the shift per frame for C17. Compare a region in motion with the same region at rest, because soft skin otherwise reads as blur. Report a sudden change of view inside a take and whether each end of the take is at rest. A take that starts or ends at rest cannot join on an action unless it is trimmed.
- [ ] Extract an observed event list without giving the model the expected action. Compare ordered relations such as before, after, remains, disappears and returns. Require evidence before and after each irreversible change. A still cannot establish causation. If the decisive instant is between samples, inspect that interval once and show any remaining gap.
- [ ] Compare the selected out-frame and in-frame across cuts, including audio lead or tail. Separate evidence of a spoken line from the person speaking it. The person can mark a usable span without approving a take. Flag adjacent checks for refresh when that span changes.

**Done when** a three-frame disappearance, wrong event order, early reaction, jump in motion, wrong speaking face and duplicated action have distinct reproducible cases and time-localized findings. No extra generation is triggered.

### Q6. Integrate and measure

- [ ] Create local, project-scoped records outside ComfyUI outputs. Key observations by content digest, crop or sample timestamps, observer model, settings and question version. Key comparisons by observation IDs, plan revision, prompt, reference order and roles, active cards, waivers and neighbouring trims. Changing the plan reuses eligible observations but invalidates the comparison. Changing media invalidates dependent observations and joins.
- [ ] Add read-only review routes in `server/main.py` and a shared view for Studio, Generate and Takes. Show outstanding critical contradictions, unknowns, waivers and evidence separately. A click opens the crop or timestamp inside Director. Provide recheck and a reasoned human exception. Do not repurpose the existing approval button.
- [ ] Add the checks F1 to F5 as a report on the selected stills and takes of the film. Show a contact sheet with the outliers marked. Refresh only the shots whose selection or trim changed.
- [ ] Keep review jobs separate from generation jobs. A local ComfyUI graph goes through the person's window and existing bridge. The server never submits directly. Keep the take, frames, crops and audio local. The connected assistant only receives evidence text for take comparison. The first implementation can use the same local-only observation policy for stills.
- [ ] Run the pilot below and compare against Q0. Log review latency, model calls, false alarms, evidence gaps and how many rerenders the person avoided. Stop if review costs more effort than fixing the detected problems.

## Remake trial: a known short film

Recreate up to one minute of a known short film, shot by shot, and compare it with the original. The original shows whether the checks accept real cinema. The remake shows at which stage Director goes wrong.

**Film.** The first suggestion is [Tears of Steel](https://en.wikipedia.org/wiki/Tears_of_Steel) by the Blender Foundation, 12 minutes 14 seconds, live action with computer graphics, released under a Creative Commons Attribution licence. The project's own pages could not be read while this was written. Read the licence that comes with the download first and record the credit it asks for. Two limits to confirm there: actors' images from the source footage may not be used in commercials, and the soundtrack files are reported to forbid derivatives. Cast original characters made for the trial, never the actors' faces, and use separate sound. The person may choose another film whose rights allow this.

**Excerpt.** Take 30 to 60 seconds without gaps, about 6 to 12 shots in one place. It needs a wide shot, a close-up, a conversation with a reverse angle, an action with a visible result and a camera move. The couple's talk on the bridge is the first candidate. Check it against this list on the actual copy. The person confirms where it starts and ends.

The remake is an ordinary Director project. No code may name the film. The film, its frames and the shot list stay in the project folder and never enter this repository. If a remake of another film already exists on the machine, review its stills and takes first, because they cost nothing.

### R0. Break the original down

- [ ] Find the cuts with the abrupt-change detection in `tools/take_review.py`. The person confirms them. Record the first and last frame of each shot.
- [ ] Write the script and the shot list from the excerpt. For each shot note size, camera height and side, start and end framing, camera move, positions, screen direction, light source and side, every event with its time, the spoken line, the sound and the join. Mark what cannot be seen as unknown.
- [ ] Enter them through the Story page and the shot plans like any other film. Write down each fact that Director has no place for. That is already a finding.
- [ ] Keep the timed events as the answer key. No observer receives it.

**Done when** watching the excerpt again beside the shot list finds no missing shot or event.

### R1. Check the checks on the original

- [ ] Run every finished check on the original shots and their end frames. A complaint about the original counts as a false alarm unless the person agrees with it.
- [ ] Make damaged copies: mirror a shot, swap two shots, remove the frames where the action happens, soften one end frame, erase a prop, shift a cut, flatten the light, freeze the end. Each fault must be found at its place and time.
- [ ] Add at least ten stills and takes the person has rejected, with their reason. No rejection is recorded in the projects on the development machine yet, so ask the person to reject bad takes with a reason in Takes from now on. Until then nobody knows whether a check finds bad pictures. Approved takes only show whether it complains about good ones.
- [ ] Measure false alarms on about 300 frames of real film, one per shot, from films whose rights allow it. Twenty frames cannot show that a veto is wrong on fewer than 1 in 100.
- [ ] Test the local observer on near-equal pictures. A contact-sheet book the person owns can supply about fifteen pairs of a chosen frame and its neighbour. Hide the editor's marks, show both orders and count how often the observer names the difference that decided. Keep the pages local. This can expose a useless observer but cannot prove a good one.
- [ ] Set the thresholds here and freeze them before R2.

**Done when** at most 1 in 10 of the real film frames are called “not cinematic”, at least 9 of 10 damaged copies are found, and at least 8 of 10 rejected pictures get a reason the person accepts. These are proposed targets.

### R2. Remake three neighbouring shots

- [ ] Choose three shots that include the hardest one. Agree with the person on the local models and the number of takes per shot before starting.
- [ ] Work the normal way, from the script and the plans. Do not feed original frames to the image or video model, because that tests copying. As a separate second run, try grey layouts that repeat the original camera and positions.
- [ ] Review the stills and pairs before any video is made. Save the review first and the person's opinion second, without showing one to the other.
- [ ] Compare each shot with the original using the table. Never compare pixels. Faces and sets are meant to differ.

| Compared | Close enough to start with |
|---|---|
| Shot order and length | Same order, within 3 frames after trimming |
| Framing | Same shot size and side of the frame, subject height within 10% of the frame height |
| Action | Every event present, in the same order, each within half a second |
| Camera | Same kind and direction of move, or equally still |
| Light | Same side for the source and for the lit half of the face |
| Speech | Same words from the right person, starting within half a second |

- [ ] For every difference name the stage where it first appeared: script, plan, prompt, still, pair, motion or cut. The stage with the most faults decides what to improve in Director next.

**Done when** the review has found at least half of the faults the person found, and has caught the faults already visible in a still before its video was made. Otherwise fix the review and repeat R2.

### R3. Remake the whole excerpt

- [ ] Make the remaining shots and assemble them to the original timing. Show the remake beside the original inside Director.
- [ ] Ask one viewer who has not seen the film to watch only the remake and retell what happened. Compare the retelling with the answer key.
- [ ] Report faults by stage, what the review found and missed, takes per shot and time spent.

**Done when** the viewer retells the main events in order and the report names the next weakest stage.

## First implementation interface

Keep the first tests independent of FastAPI, ComfyUI and the connected assistant. The exact names can change with the implementation.

| Function | Inputs | Output |
|---|---|---|
| `validate_contract` | Shot requirements, critical IDs, event order and source revision | Typed contract or specific input errors |
| `compare_prompt` | Contract and the actual prompt | Explicit missing or conflicting instructions, separate from media findings |
| `reduce_evidence` | Contract, observations, proposed findings and scoped human waivers | One result per requirement plus lists of contradictions, unknowns, waivers and invalid evidence references |
| `cinematic_verdict` | Results for C1 to C17 with their weights, planned exceptions and the person's overrulings | Cinematic, not cinematic or cannot tell, with the failed criteria, evidence and repair |
| `compare_candidates` | Answers for each criterion on two candidates in both orders | The candidate that loses nothing the shot needs, a trade-off or no difference. Never a selection |
| `film_consistency` | Measurements of the selected stills or takes in story order, with their place and time | Remarks F1 to F5 with the outlying shots. Never a verdict |
| `review_next_step` | Results, media revision and whether a targeted recheck has been used | Request local evidence, show the person the outstanding issue, or finish observation. Never queue a render |

Example for S3. The expected fact R6 is a downward pull after the grip. The observer only gets a neutral question such as “What moves in this region, in which direction, and when?” It reports a closed hand at 10.8 seconds and an illuminated shade at 13.2 seconds. That is insufficient to support R6. Request the intervening frames around the hand once. If still hidden, retain `unknown`, identify the gap and ask for inspection. Never rewrite the prompt or invent a pull because the lamp lit up. Times here illustrate a synthetic case.

## Pilot and measurement

Use [the 1895 Lumière film](https://catalogue-lumiere.com/arroseur-et-arrose-i/) as an optional reference for the ordering of a visible cause, interruption, investigation and consequence. [Larousse describes its fixed single shot](https://www.larousse.fr/encyclopedie/film/lArroseur_arros%C3%A9/782). For a copy supplied for analysis, time the actual version, mark events and compare directly against those marks. A single fixed view cannot test continuity across edits. The desk lamp pilot and the remake trial cover that gap. Do not present invented timecodes as annotations of the film.

The [pilot fixture](quality-review-pilot.json) specifies five shots totalling 25 seconds. Start with just the middle contact and consequence. Reuse an existing still, its intended endpoint and one take per shot if available. Review without generation first. For a live trial with the person's budget, change one input at a time and keep the original. Do not render a full minute to test an unproven detector. The remake trial reaches a full minute only in R3.

1. Blind the cases. Record expected issue, affected region or event interval and allowed exceptions separately. Use clean examples as well as controlled defects. Measure software logic with fixtures and actual detection with human-labelled media separately.
2. Compare the current loop, deterministic measurements alone, local observations plus measurements, then text comparison with targeted cards. Keep inputs identical. Measure each addition against the previous condition.
3. For each category report actual counts of true positives, missed defects, false alarms and unknowns. A hit needs the right subject and relationship, plus the labelled region or time interval. A vague warning receives no credit. Unknowns on observable defects count as misses for recall. Correctly deferred hidden facts are recorded separately. Record clean controls falsely flagged and cases sent for manual inspection.
4. Development target for a later held-out batch of ten critical defects and ten clean controls is at least nine localized hits and at most one clean false alarm. Allow zero cases where a missing critical observation gets reported as supported. These are proposed targets. A small pilot cannot establish reliability. Freeze thresholds before a second scene with different light, subject and camera.
5. The person decides which diagnostics help. Expand to more shots only after the second scene. Keep a record of failures by model and shot type.

## Trial measurements

Run on 27 December 2026 on 76 approved takes from three finished projects and 17 lit portraits from the ARRI handbook. Every take had been approved, so the trial shows only whether a method complains about good material. It does not show whether it finds bad material.

| Method | Result | Use |
|---|---|---|
| Sudden change of view inside a take | Two takes switch from a wide view to a close view within one frame. `tools/take_review.py` already reports such events | Ready |
| Rest at the ends of a take | 47 of 76 takes move at less than half their usual rate at the start or the end | Ready, for C13 |
| Face size, position and direction over a film | In one film 27 of 28 faces look straight ahead and 26 are centred. No single shot shows that | Ready, for F2 |
| Colour difference between neighbours | The largest differences are real changes of place. One pair in the same room was a true fault: a brown floor turned blue | Ready for F1 once the place is known |
| Level jump at joins | More than 12 dB at 0 of 29, 14 of 22 and 18 of 22 joins, measured on the raw takes | Ready for F5 on the final mix |
| Blur against shift | Known shutters of 0, 0.25, 0.5 and 1 measured 0.16, 0.32, 0.47 and 0.84. In real takes soft skin was mistaken for blur | Needs the comparison with rest |
| Face against background brightness | Less than one stop apart in 15 of 47 approved takes | Hint only. Add colour |
| Share of black pixels | Up to 79% in an approved take | Useless alone |
| Repeated frames | Three reports, all false | Not usable in this form |
| Light and shadow side of the face from two cheek patches | 0.09 to 0.64 stops for portraits that range from flat to dramatic, and false values on tilted heads | Not usable. Never apply a lighting ratio from a book to pixel values |
| Reflection in the eyes from local contrast | Nearly the same for every face | Not usable. Ask about an enlarged eye |

Figure masks, depth order and the questions to a local model have not been tried. A background-removal model is installed on the development machine. No depth model was found.

## Sources for the criteria

The criteria restate these works in our own words: the [ARRI Lighting Handbook](https://arri.com/en/learn-help/lighting/lighting-handbook) for C2 and C3, the Kodak [Essential Reference Guide for Filmmakers](https://www.kodak.com/en/motion/page/essential-reference-guide-for-filmmakers) for C2, C3, C8, C9, C17 and F1, [Moving Pictures](https://uark.pressbooks.pub/movingpictures/) by Russell Sharman for C13, C15 to C17 and F1 to F5, *No-Nonsense Filmmaking* for C3, C5, F2 and F5, and Tim Smith's [Attentional Theory of Cinematic Continuity](https://eprints.bbk.ac.uk/id/eprint/6679) for C13. C5, C6 and C14 to C16 also draw on *The Photographer's Eye*, *The Nature of Photographs* and *Magnum Contact Sheets*, which are the sources of the P and K cards. The weights, the limit of three remarks and all thresholds are ours and untested.

## Local model choices

Start with installed models recognized by `evidence.choose_models`. Try [Qwen3-VL 8B](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct) on images and existing Gemma speech support, then compare the smaller 4B vision model on identical crops. Verify ComfyUI sees the files and measure memory and time before choosing. Avoid loading generation and analysis together on a constrained GPU.

On the development machine the selector recognized Qwen3-VL 8B INT8 and Gemma 4 E2B INT8 by filename in the shared model directory. This was an offline discovery check. Model loading, memory use, speed and accuracy remain unmeasured. Keep all model paths configurable.

For motion begin with [OpenCV feature tracking](https://docs.opencv.org/4.13.0/d4/dee/tutorial_optical_flow.html) and forward/backward consistency. Only if correspondence across appearance changes remains a measured problem, evaluate [DINOv2](https://github.com/facebookresearch/dinov2) features on matching regions offline. Similar features do not prove the count, orientation or function of a prop. No new dependency is required to begin Q0–Q3.

## Handoff for the next implementation session

Replay `tests/test_quality_contract.py`, `tests/test_loop.py`, `tests/test_image_evidence.py`, `tests/test_prompting.py` and `tests/test_director_regressions.py`. Next verify critical unknowns and deliberate exceptions on a short labelled sample, and compare the source patch measurements to the actual workflow input after resizing. Preserve the blind local observation boundary. Mark boxes only after verification. Do not install models, spend credits or touch user media to complete the software tests.
