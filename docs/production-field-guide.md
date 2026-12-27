# Production field guide

Use one short scene to test one change. The examples below are original trial prompts. The linked creators describe their own productions, often on other engines. Treat their results as leads. See the [ranked plan and experiments](production-techniques.md) for what still needs building and [workflow controls](../workflows/README.md#optional-partner-workflows) for what Director can run.

## Before spending a credit

1. Put the intended opening, contact, reaction and closing stills in order. Read the line aloud with the pause. Mark the first sound, point of contact, speaker change and last usable pose. Allow a little stillness on each side of the edit. If the read runs long, revise the duration or the cut before generating.
2. Draw the floor plan once. Mark which side of the axis the camera occupies, the height of the eyes, two fixed landmarks and the source of light. For a reverse angle, locate the same door and the dark side of each face again. A room with one door seldom survives a simple flip.
3. Give each input ownership of something visible or audible. A portrait supplies identity, a layout supplies position, a swatch supplies a surface, one source supplies lighting. Crop distractions in a copy. Put the files in the same order as the prompt. After removing a file, check **every** number.
4. Choose three visible checks and one unacceptable change before a trial. Keep the original, the prompt, the reference order and failed versions. The person decides which differences matter.

[Timing with an animatic](https://higgsfield.ai/@mroksenenko/projects/tuesday) · [Reverse angles](https://higgsfield.ai/@seanalami/blogs/i-fought-a-giant-in-gym-shorts-every-prompt-how-i-made-it-free) · [Coverage and geography](https://higgsfield.ai/@blackgogobg/projects/gallop)

## 1. Put surface detail where it belongs

**Seedream 5.5, Shot Assets or Library.** Start with a chosen base. For a simple test, duplicate the setup and add one square, frame-filling close-up under diffuse light. Exclude the silhouette, a hand holding the sample, a cast shadow and any recognizable background. Compare the same crop at delivery size. If the pattern is too large, give its scale relative to a seam, button or finger. A second trial can add leather or metal. Give each a different destination.

> Keep the pose, folds, brass fasteners and side light of Image 1. Use Image 2 only for the coarse linen of the satchel flap. Five ridges fit across the stitched border. The shoulder strap stays smooth brown leather.

- **Geometry first.** For armour or a creature, choose the unpainted silhouette and joints first. Add surfaces to that same base in one pass. Compare both outlines, gaps between fingers, the number of fasteners and the face. In the [dress and fan example](https://higgsfield.ai/@adilinthewildtempo/blogs/how-to-create-creatures-that-look-real-now-in-4k) the fan and collar survive, while the gaze, face, background and lighting also change. The comparison cannot isolate a texture gain. Another [creature project](https://higgsfield.ai/@fotachu/projects/@id__04c4bc78-f259-4f6f-aaf7-b66701d16f00) starts with clay and assigns actual shell, hide, feather and fur textures. Try contrasting two surfaces on adjacent parts and inspect the boundary.
- **Flat surfaces.** Photograph a section square-on and record the real width it covers. Try this on plaster, tile or a tabletop. Look for perspective baked into the surface, oversize cracks or repeating stains. The [architectural example](https://higgsfield.ai/@balnura/blogs/kowloon-city-blender-three-js) used maps for 3D. A still editor may interpret the scale differently.
- **Skin.** Keep an identity portrait separate from cheek, hairline or brow detail. Try one small imperfection and the transition between lit and shaded skin. Compare apparent age, iris colour, hairline and hand texture. Avoid asking for pores below the visible scale. Compare single crops with an [eight-panel detail sheet](https://higgsfield.ai/@yosoyneza/blogs/el-esqu-que-nunca-toc-suelo-fable-5-2-blender-seedance-2-5) combining the same person’s hair, skin, costume and current injuries. Watch for grid lines and details appearing on the wrong body part. [Portrait examples](https://higgsfield.ai/@nishitbaria/blogs/why-ai-portraits-look-like-plastic) and [eye crops missed by a similarity score](https://higgsfield.ai/@ricardopujol/blogs/does-a-character-sheet-beat-one-mugshot-i-scored-30-stills-to-find-out).
- **Small repair.** First change only the named region in the original. If the target is tiny, test a larger crop with surrounding context, then compare the edges at full size before compositing. A prompt alone cannot guarantee unchanged pixels. Keep the clean master. Director has no general crop-and-paste repair tool.
- **Several people.** Bind each face to an existing position, gaze and action. Compare the gaps between people, their relative size and contact with furniture. Use a single light direction for the finished group. [Group reference example](https://higgsfield.ai/@sia/blogs/make-a-realistic-group-photo-with-character-references).

## 2. Capture identity, voice and performance separately

**Seedance 2.6, references.** Use only likenesses and recordings cleared for the intended hosted service. Start with the chosen face and wardrobe. Record a clean, natural voice in a quiet room with one speaker. Keep a 10–15 second source and cut a short complete line with pauses for the experiment. Keep the original audio for comparison.

Try a 5–8 second uncut test on a plain grey background under soft light. Frame the face clearly, make a small turn and return, then speak. If generating the reference from a still and a recording, compare the resulting mouth, profile, clothes and voice to the originals before reusing it. Make separate references for lasting changes such as a wet coat or an injury.

| Trial | Inputs | What to look for |
|---|---|---|
| Baseline | Portrait only | Identity in profile and at the end of the line |
| Voice | Same portrait plus a clean recording | Pronunciation, timbre, pace, first and last consonants |
| Motion | Same pair plus a silent neutral turn | Head shape through rotation, posture and unwanted studio features |
| Combined | A speaking close-up with its own sound | Whether the old words, background or delivery leak into the new scene |
| Alternate layout | Full figure turning beside a locked speaking portrait | Extra figures, a dividing line, copied cuts, small facial features |

The last two are different production recipes. Only the first three isolate additions. A full-body view helps with gait and wardrobe. A close-up gives the mouth more pixels. For a performance test, replace the neutral clip with a recording of one intended gesture at the final tempo. Keep the face source unchanged.

Example for the third trial, with all three inputs attached

> @image1 sets the clerk's face and coat. @video1 supplies her posture and head turn only. Use @audio1 for her quiet speaking voice. One continuous view inside the station. A bell rings off screen. She looks up, waits a beat and says in English, "The last train left." Her hand stays on the ledger. Rain continues against the window.

Check the waveform or listen at the beginning **and** end before cutting in the original line. A new performance can start late and catch up. A voice reference does not lock the waveform. Try a complete exchange in one take if separate lines lose rhythm. For overlapping mouths, isolate one speaker and cut to the listener.

[Single and split layouts](https://higgsfield.ai/guides/arena-zero) · [Recorded voice and detail views](https://higgsfield.ai/@adilinthewildtempo/blogs/make-a-cinematic-ai-short-film-with-higgsfield-the-workflow) · [Dialogue coverage](https://higgsfield.ai/@higgsfield.studio/blogs/ai-animation-that-doesn-t-feel-like-ai-a-dialogue-scene-breakdown-with-full-prompts) · [One continuous recording](https://higgsfield.ai/@boyp/projects/@id__d4d17b2a-daa8-4ac5-bf16-48784641d92d)

## 3. Direct the camera with visible constraints

For an establishing shot give the headroom, bottom crop, near obstruction, far landmark and operator height. For a move, choose one stable point, one moving edge and the final reveal. A focal length can supplement these instructions. Test the result by tracking those points.

| Intent | Instruction to try | Failure to inspect |
|---|---|---|
| Follow on foot | Start at shoulder height, just behind. A footfall nudges the view. When she turns, the operator catches up half a step later and settles. | Uniform shaking, anticipation before the turn |
| Lateral track | Keep her face on the right third. A near post crosses quickly, the ticket booth slides slowly behind her. | Flat background, reversed parallax, face changes after cover |
| Pan or focus pull | Keep the camera planted. Pan to the opening door, or keep the frame fixed and shift focus from the glass to the face behind it. | Unwanted push, unplanned change of room scale |
| Power change | Stage the same exchange from the seated listener's eye height and from the standing speaker's. Keep the blocking. | Unplanned change of eyeline, axis or subject height |
| Complex move | Give a grey layout clip the camera path, landmarks and contact times. Give a separate still the finished look. | A prop disappears, the camera passes through a wall, grey surfaces survive |

In the [three-panel ad comparison](https://higgsfield.ai/@khaledelrefay/blogs/delivery-ad-blender-vs-prompt), both wide views show three people. The gold vessel in front of the close view distinguishes the guided version. Count foreground occlusions as well as people. Stills cannot establish the path between them.

[Handheld movement and exposure](https://higgsfield.ai/@davro/blogs/doomsday-arrived-while-i-was-in-paris) · [Camera height](https://higgsfield.ai/@auraclepeters/projects/stray) · [Camera paths](https://higgsfield.ai/@spxce_vfx/blogs/seedance-2-6-12-camera-moves-blender) · [Timed layout](https://higgsfield.ai/@grupoaresrd/blogs/nine-shots-one-single-generation)

## 4. Match light, exposure and physical contact

- Choose a motivated key, its side, softness and what remains dark. In a backlit scene compare preserving the sky with exposing for the face. Change only that choice. Check the near wall, skin highlights and shadow under the chin together. Keep the source fixed in world space across a reverse angle.
- For a composite, check contact shadows at shoes and fingers, reflected colour under the jaw, the direction of catchlights and whether a shared shadow continues across wall and clothing. A person against a bright window can be darker than the background.
- For a relight, test a middle frame from a locked take. Let the frame own the geometry and another image own the lighting alone. Replace the old frontal fill explicitly. Check whether a shadow moves across several surfaces. A global colour wash can leave the old shadows intact. Transferring that still back through a video editor is a separate experiment outside the bundled modes. For a [location change](https://higgsfield.ai/@samurairamen4131/projects/location-swapping), check both the new backdrop and how its light falls on the original subject.
- For realism, name the force, contact, consequence and remainder. The box resists, slides after the push, stops against the sill and leaves dust on the hand. A sleeve and hanging cloth should respond to the same gust. Give smoke a delay and a direction. Check for reactions before contact.
- Separate the main action from follow-through. When a turning body stops, try a sleeve, hair or a tassel that travels a little farther and settles. Check that the rigid prop stays in the same hand. This comes from a [Kling production](https://higgsfield.ai/@fotachu/projects/@id__17ed0aef-6405-45bf-aa69-19687d904f01). Test the timing again on Seedance.
- For a moving light, choose which surfaces brighten in order and where darkness returns. For a period look, test one visible property such as halation around bright lamps. Check lettering and skin before applying grain at the end.

[Relighting one clip](https://higgsfield.ai/@ashokreddy/blogs/how-i-relit-one-clip-into-five-film-genres) · [Wardrobe and light](https://higgsfield.ai/@callsheetlab/blogs/how-to-get-a-cinematic-look-from-ai-characters-12-rounds-1-sweater-lessons-learned) · [Physical interaction](https://higgsfield.ai/@legionframes/blogs/stop-making-ai-slop-the-physics-prompt-checklist-hollywood-would-use) · [Film looks](https://higgsfield.ai/@mattozstudio/blogs/one-shot-25-film-looks-what-camera-words-actually-do-in-seedance-2-5)

## 5. Give a reaction a cause

Choose what the character wants the partner to believe. Start from a neutral action, place one cue, allow a delay and choose one involuntary sign before the recovery. For a wide shot use posture or hands. For a close-up use gaze, breath or jaw. Too many simultaneous signs make the timing hard to diagnose.

> The clerk keeps counting coins. At the second knock her thumb stops over the last coin. She looks toward the door without lifting her head. After a short breath she returns the coin to the tray and resumes counting.

Check the first change relative to the second knock. Try a listening angle with closed lips and a reaction after the final word. Compare the same cut with the next sound starting early or the previous voice continuing over the listener. Keep dialogue, room tone, contact sounds and music separable for editing. First listen without music.

[Delayed response](https://higgsfield.ai/@shox_digital/projects/ocd-in-peace) · [Acting direction](https://higgsfield.ai/@seanalami/blogs/why-your-ai-acting-still-looks-like-ai-3-mistakes-the-prompt-fixes-free) · [Room tone](https://higgsfield.ai/@yuyuyu0425/blogs/give-dialogue-a-room-before-you-give-it-music) · [Sound across cuts](https://higgsfield.ai/@drdig/projects/roy)

## 6. Keep state across a cut

- **Two endpoints.** In Seedream edit the first frame into the last. Check door edges, horizon, hand, prop and newly visible space. If the room jumps before motion, fix the pair. In Seedance first/last mode describe how the change happens, including the instant of contact. Leave the reference tags out.
- **Remove an obsolete cue.** In [Magic Door](https://higgsfield.ai/@platothecreator/blogs/magic-door), the entrance kept reappearing after the character had left. The creator cropped it out of the location reference. Try a clean crop of the remaining scenery before adding more exclusions. Keep both versions for earlier and later shots.
- **Momentum.** A still gives position. Compare a clean 2–4 second tail in reference mode for speed, gait or a continuing turn. Watch for repeated movement, a copied cut and drift after several continuations. Return to the original identity inputs at a natural break. This mode offers no exact extension guarantee.
- **Change of state.** Before cutting under cover, check the last visible pose, complete occlusion and first reveal. If the old and new states must never overlap, inspect the intermediate frames. For a new room or wardrobe, try a separate pair of endpoints.
- **Working prop.** For an unfamiliar object, compare three consistent still views against a slow orbit with breathing room at the edges. Test a separate locked view of the mechanism opening. Include a still of the hand gripping it for scale. Director takes one video per trial.
- **Cut on motion.** Carry one action over the edit. Mark its outgoing direction, speed and height, then start the next angle in the next phase of the same movement. Check that the subject does not fall twice. See this [wide action breakdown](https://higgsfield.ai/@higgsfield.studio/blogs/ai-animation-tutorial-full-scene-breakdown).
- **Repair.** Check the first wrong frame before rerolling. If trimming, a cutaway or a still repair solves it, retain the original. For a bridge, inspect both joins and the soundtrack at playback speed.

[Clip carryover](https://higgsfield.ai/@axelfilm/blogs/mbara-building-a-sci-fi-series-that-looks-like-it-was-filmed) · [Prop views](https://higgsfield.ai/@higgsfield.studio/blogs/how-to-create-consistent-ai-animated-characters) · [Occlusion](https://higgsfield.ai/@noornoir/blogs/which-ai-video-model-wins-impossible-shot) · [Endpoint trials](https://higgsfield.ai/@studio_suksuk/blogs/make-photoreal-product-commercials-with-blender-previz-seedance-2-5-8-ads-96-clips-850-credits)

## Trial record

| Shot and engine | Changed input | Fixed checks | First deviation and time | Person's usable span | Credits and minutes including rejects |
|---|---|---|---|---|---|
| | | | | | |

Keep the exact prompt, input order and version with each row. Use the same delivery size and playback speed. A single pair can reveal a failure. Repeat before treating an apparent improvement as reliable. If two inputs changed together, record that limitation.
