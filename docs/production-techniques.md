# Production techniques for Director

These are proposals for Director. The ranking estimates potential benefit. The order of experiments below accounts for dependencies and cost. Current features refer to Director at `d50d672`.

Written on 27 December 2026 from creator reports, model documentation and ComfyUI node definitions. The sources are linked below.

## How far to trust this

- **No production gain has been measured in Director.** The optional workflows below have offline checks only. Many reports concern Seedance 2.5. Retest each technique on the intended engine.
- Statements about motion, acting, voices and lip sync are the authors' own. We read text and looked at stills, not at videos.
- Most published comparisons are one take per version.

The evidence column identifies what a source actually shows. A model accepting an input establishes feasibility. A creator's result suggests an experiment. A comparison is specific to its model and setup. None establishes a gain in Director.

## The list, by expected benefit

| # | Improvement | Fault it addresses | Where it could run | Size | Evidence |
|---|---|---|---|---|---|
| 1 | Talking reference clip of a character | Face, build, manner and voice change between shots | MiniMax H3 locally, Seedance | Medium | Creator reports on Seedance. H3 inputs documented |
| 2 | Close-up photos of materials beside the main picture | Plastic skin, one surface for everything | Nano Banana 3, Seedream, Ideogram edit | Small | Examples change other variables too |
| 3 | A stated role for every reference | Light, background, pose or extra people leak in | Workflows with references | Small | Creator reports and existing prompt guidance |
| 4 | Grey 3D blockout that sets camera, positions and cuts | Wrong camera path, people in the wrong places | MiniMax H3, LTX 2.5 with an extra adapter, Seedance | Small first step, large in full | Seedance comparison, MAGI-2 examples, one H3 motion-clip report, LTX documentation |
| 5 | Regenerate only the bad part of a take | A good take is lost to three bad seconds | First and last frame workflows | Medium | Two Kling 4.5 examples |
| 6 | Voice first, then the picture | Lines do not fit the shot or pauses are lost | LTX, MiniMax H3, Seedance | Small to start | Reported offsets on Seedance, LTX audio routing documented |
| 7 | A face portrait and a separate sheet for body and clothes | Face drift, changed eye colour | Workflows with references | Small | Scored comparison of portrait versus sheet only |
| 8 | Edit from the original picture | Skin and identity wear away | Image editing | Small | Creator example of a start-frame fix |
| 9 | Draft, review, then finish | Full renders spent on wrong motion | LTX, SeedVR2, Seedance | Medium | Mixed finishing reports |
| 10 | Prompt check and more exact craft rules | Glossy look, pasted-in people, flat acting | Prompt writing | Small | Model-specific comparisons and heuristics |
| 11 | Take review with more frames and a stored state | Faults between frames, props and sides change at a cut | Local review | Medium | Reported missed faults. Sampling strategy untested |

## 1. Talking reference clip of a character

Try a short studio clip on plain grey. On the left the whole person turns once. On the right the face speaks one calm line in the intended voice. Ask for face, build, clothes, manner and voice while excluding the studio, turn, light and original words. Check whether the split layout itself leaks into the take.

- Start with a still chosen by the person. Use one clean, authorized voice without music or room echo.
- Use a clip without cuts, and one clip per lasting state (wounded, wet, other clothes).
- Try about five seconds. The [local H3 model card](https://huggingface.co/MiniMaxAI/MiniMax-H3) specifies 2–15 seconds per clip, with separate 15-second totals for video and audio. Check the installed node's handling of paired sound.

**Today.** The `MiniMaxH3ReferenceToVideo` node accepts up to nine pictures, three videos and three audio clips. Director's reference workflow has video and audio inputs, but nothing is connected to them, and `server/compose.py` binds pictures only, five at most. The MiniMax prompt page does not mention `<Video 1>` or `<Audio 1>`.

**To add.** Store the clip, voice and character state together. In the [ComfyUI H3 node](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy_extras/nodes_minimax_h3.py), video frames at 24 fps and the matching soundtrack use separate inputs with the same index (`ref_videos` and `ref_video_audios`). Standalone sound uses `ref_audios`. The paired track consumes an audio number before standalone tracks. Build tags from the actual connections. With one voiced clip and one separate recording, verify that `<Video 1>` has `<Audio 1>` and the separate recording has `<Audio 2>`. Repeat after muting or reordering. Check retained frame count and audio sync after the node trims a clip.

**Limit.** H3-Base uses separate Ref2VA and FL2VA checkpoints for semantic references and first/last frames. A timed guide is a separate experiment. Check whether the installed ComfyUI has `MiniMaxH3AddGuide` and test a guide at the moment of contact against endpoints alone before assuming the two modes can be mixed.

**Availability.** The [MiniMax H3 Community License](https://huggingface.co/MiniMaxAI/MiniMax-H3/blob/main/LICENSE) excludes the EU, UK, South Korea and US. Check that the intended use and territory are covered before planning a local H3 trial. See [MiniMax's deployment guide](https://platform.minimax.io/docs/guides/local-deploy-h3) for separate licensing.

## 2. Close-up photos of materials

The main picture gives shape and pose. Beside it goes one square macro photo per material, tied to a named part and used for its surface only.

- Start with the main picture, then the face if needed, then one to four distinct samples as a trial.
- The material fills the frame, the object cannot be recognised, the light is even.
- Watch for similar samples blending into one. Keep the main picture fixed so changes in pose or light are easier to spot.
- For creatures, armour and sets, let the person choose an unpainted clay version before asking for a photographic pass.
- For close shots, try a separate sheet of skin and hair macros. Check for changes in age or identity.

**Today.** Up to ten ordered reference images per generation. The [Seedream guide](../skills/image-prompting/references/seedream.md) now explains this use. The role itself is still manual.

**To add.** An asset kind "material" with a macro recipe, a field for the part it belongs to, and a sentence in the frame recipe.

## 3. A role for every reference

Store the purpose of each picture, video or sound with the asset's use in this shot. Generate the corresponding instructions from the final input order.

| Role | Take | Ignore |
|---|---|---|
| Face | Features, hair, skin | Clothes, background, light |
| Clothes | Cut and fabric | Body, pose |
| Place | Layout, materials | Camera position, people |
| Material | Surface of the named part | Angle, light, shape |
| Light | Source, side, colour | The room, people |
| Talking clip | Face, manner, voice | Studio, turning, words |
| Blockout | Camera, positions, cuts | Colours, shapes, stiffness |

Flag competing instructions for the same subject, property and moment. Two people can each have a face reference. Two different keys for the same face need clarification. Offer to crop or cover unwanted details in a derived copy.

**Today.** `server/assets.py` already writes role sentences for suggested references. The image assistant and `skills/video-prompting/references/minimax.md` ask for the purpose of each numbered input. What is missing is an editable assignment that follows the file through reordering, removal, saving and reloading. Flag stale numbers in hand-written prompts for the person to review.

## 4. Grey 3D blockout

A scene made of plain blocks at real size, one colour per person, with the planned camera path. In the published stills the planned framing holds with it and changes without it.

- No arms or faces unless a gesture matters, and no small debris. The model copies what it sees.
- Try a little extra space at the edges if a test comes out too tight.
- Start with stills for a simple conversation. Try a blockout when eyelines or occlusion fail.
- Let the place picture rule the look and the blockout only camera and timing. Describe every person and effect in words. Without this, one author got striped tubes for people and grey boxes for buildings.
- Leave mouths off the grey figures. One author reports that a moving grey mouth makes the model talk nonsense.
- Mark where each face points, for example with a small white ball, and state how many people are in the shot.

**The cheapest first step is a grey still, not a video.** Save the view of the planned camera from a 3D scene and give it to the image model as the layout, together with the character sheets. In the published pair we looked at, the desk, chair, racks, trolley, clock and doorway stay in the same places. A colour-coded floor plan seen from above is a lighter version of the same idea.

**Possible routes**

| Route | Needs | State |
|---|---|---|
| LTX 2.5 Layout to Render | The blockout, and a finished picture made from its first frame | Official adapter, separate download; the ComfyUI workflow has no sound |
| MiniMax H3 reference video | The approved frame as `<Picture 1>`, the blockout as `<Video 1>` | One author did this for a drawn film on the hosted version; untested here |
| MiniMax H3 Fun ControlNet | A control video | Described for the text-to-video model; may not combine with identity references |
| Seedance | The blockout as a reference video | Best documented; paid |

Test one simple scene made in any 3D tool before building a scene editor: first the grey still, then MiniMax, then LTX. For LTX, match the look still to the opening layout. At 24 fps use an `8k+1` frame guide. The documented workflow shortens 72 frames to 65, enough to move a planned cut. Compare framing and action on the actual output timeline.

## 5. Regenerate only the bad part

Mark the damaged interval inside the take. Keep the last good frame before it and the first good frame after it as anchors. Try a trim or crop first. A locked shot with an unchanged background may need only a patch from a clean frame. For a bridge, render between the anchors, count each shared frame once and check direction, speed and sound at both joins. Preserve the original and preview a separate edit.

Size the repair in frames. At 24 fps a five-second request in the shipped MiniMax first/last workflow yields a target of 124 frames (`17k+5`). A five-second timeline slot has 120 frames. Preview the difference and choose handles or another cut point before splicing. H3-Base documents 4–15 seconds of output, so a three-second repair may need a longer render.

**Today.** Director has first/last workflows. `server/assets.py` can offer the first or last review JPEG of an approved neighbouring take. The missing pieces are arbitrary full-resolution frames from inside a take, editable in/out points, and a preview of the join that preserves the source timing and chosen soundtrack.

## 6. Voice first

- Record the line, measure it, and set the shot length from it.
- As a first test, isolate one speaking face for a short phrase. Keep the listener’s mouth closed. Compare with one continuous exchange before splitting a line.
- Compare the original recording with the generated track before replacing it in the edit. Authors report offsets of up to 0.4 seconds in one case and late starts of 0.4 to 0.9 seconds in another. Check the end as well as the start.

**Today.** The LTX music-video workflow needs a first frame and uses the supplied clip for conditioning and output. It rounds video length up, so picture can outlast sound. Director recommends it for music videos. Check speech onset, pauses, final consonants and lip movement before offering it for dialogue.

For Seedance, one author found that attaching the recorded line itself, not a voice sample, was the only way to keep a real accent and sync. For an invented character, two authors cut a short sample from a line in an accepted take and attach it to every later shot.

Another author reports that Seedance often stresses Russian words wrongly. They write the pronunciation beside each line, with the stressed syllable in capitals, and check it after every take.

New words in a recorded voice need another route: the `LTXVReferenceAudio` node with the ID-LoRA adapter and about five seconds of speech. It is documented for LTX 2.3, not 2.5.

## 7. Portrait and sheet

The one scored test we found used 30 stills from Nano Banana Pro:

| Attached | Average face score | Over the line |
|---|---|---|
| Words only | 0.45 | 2 of 10 |
| One front portrait | 0.63 | 9 of 10 |
| Full character sheet | 0.60 | 8 of 10 |

The author used SFace with a 0.51 threshold derived from their comparison set and scored against the same portrait used as an input. They called the result a tie. The score missed an eye-colour change. The combined portrait and body sheet was never tested in this comparison. Use a held-out face reference and review eyes, distinctive marks and clothes separately.

**Today.** The `sheet` recipe asks for a front close-up, a waist-up view, two three-quarter views, a profile, a back view and three small expression faces on plain white.

**Proposed, if the test supports it.** A front portrait as the only source of the face; a body and clothes sheet on even mid-grey; expressions on their own sheet, since one author got a subtle expression only by attaching a picture of it; a comparison of eyes and marks against the portrait.

## 8. Edit from the original

Keep the original and record each edit's parent. Compare a chain of edits with a fresh edit from the original that includes all intended changes. Check whether earlier changes survive and whether untouched areas drift.

**Today.** The Ideogram edit workflow restores the untouched parts of image 1 when shape and size allow it. Missing: the same for Nano Banana, a count of edits since the original, and "edit from the original".

## 9. Draft, review, finish

1. Write down what would make the take fail.
2. Have the person check motion, framing and acting on a draft. Reserve fine skin checks for the delivery scale.
3. Compare an upscale with a rebuild guided by depth and the original pictures. Check if either changes the face, detail, timing or performance.
4. Add grain and titles last.

Upscaling may not repair plastic skin. One author tried six upscalers, and none added texture that was missing. Regenerating those shots from better keyframes worked.

**Today.** No finishing step. Local candidates are the LTX 2.5 Refine Details adapter and SeedVR2.

## 10. Prompt check and craft rules

Much of this is in the craft helpers already. Treat these suggestions as prompts for a comparison. They vary by shot and model.

- **Light.** Name one source, its side and what stays dark. A person looks pasted in when the face is brighter than the surface beside it, or when the feet have no contact shadow.
- **Skin.** Start with a few local cues and a small imperfection in a close shot. Check whether added detail reads as dirt or changes apparent age.
- **Framing.** Try naming what touches the top and bottom edge. In one test, focal length, aperture and shot-size labels barely changed the framing. Director already describes shot size, angle, lens and focus.
- **Camera.** Start with one move per shot. Specify the start, path, speed, end and what stays still.
- **Last frame.** Make it by editing the first. One author rejects a pair when walls shift by more than about 3% of the width.
- **Acting.** Cause, reaction of the body, what the person wants from the partner. "Subtle" alone nearly switched the acting off.
- **Film looks.** Describe the faults. "VHS", "Super 8" and "anamorphic" alone changed nothing visible in one Seedance test.
- **Exclusions.** They work for categories such as music or text, and can backfire when they describe a picture.

**To add.** Offer optional warnings for vague praise, conflicting light directions, unplanned camera reversals, invisible skin detail and dialogue that exceeds the shot. Compare with the intended plan and allow deliberate exceptions. Check for overlap with camera guidance before adding rules.

## 11. Take review and state

**Today.** `tools/take_review.py` measures every frame. In `server/evidence.py`, the general description uses up to eight frames. Director also looks for brief changes across the take and can send targeted crops and follow-up questions to the local model.

**To add**

- Compare the current method with extra samples around measured events and near the end. Cap the work per take. Record the sample indices and model version. Use a fresh description and comparison for each method because `server/loop.py` can reuse both.
- A "usable from, to" span on each take.
- Record the observed state at the last usable frame (position, hand, prop, wounds, light) separately from the plan. Keep occluded details unknown. The person confirms what carries over. If the take or trim changes, flag affected joins for review.
- Show recurring faults alongside shared inputs so the person can investigate the cause.

Keep "Match the prompt" blind. Local models receive open questions without the prompt or expected state. The assistant compares text only. A match never approves a take.

## One short scene before a batch

Try these three additions together on a 15–30 second scene with a reverse angle, a moving prop and one spoken line. These are proposals drawn from project notes, with no controlled comparison.

1. **Play the plan.** Director's sequence player skips shots without an approved take. Add a separate timed preview using selected stills, explicit placeholders for missing shots and a temporary voice track. Log timing changes before rendering the hardest shot.
2. **Check the space.** Start with Director's empty location plate. Add a reverse view and mark the fixed landmarks the action depends on. Check the line of sight, screen direction and the side of each landmark across the cut. Mirroring fails in an asymmetric room.
3. **Hear the cut.** The stitching skill already plans sound across cuts. Preview the line or room tone across two shots with independent sound and picture boundaries. Compare it with a hard audio cut and check for clipped words and doubled ambience.

Record which problems the person noticed in the preview and which first appeared in motion. Keep planned timing, rendered duration and the chosen edit separate.

## Optional workflows in this change

Two model families use three bundled graphs. See [how to run them](../workflows/README.md#optional-partner-workflows) and the [production field guide](production-field-guide.md) for experiments. The nine setup workflows stay unchanged.

- [Seedance 2.6](https://docs.comfy.org/tutorials/partner-nodes/bytedance/seedance-2-6) has separate reference and first/last nodes. Director offers up to five pictures, one MP4 and one voice track in reference mode. The two-frame mode takes endpoints only. Check [prompt examples for each mode](../skills/video-prompting/references/seedance.md). A 2.5 Draft promotion is a different workflow.
- [Seedream 5.5](https://docs.byteplus.com/en/docs/ModelArk/seedream-5-5) is a third image engine for new stills and edits with up to ten ordered pictures. See [prompt examples](../skills/image-prompting/references/seedream.md) for layout, texture and preservation. The bundled graph produces opaque 2K images.
- The [ComfyUI nodes](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy_api_nodes/nodes_bytedance.py) use hosted services through the person's ComfyUI window. Check access, region, permissions for voice and likeness, and the credit cost before a trial. A node appearing in Setup says nothing about account access or output quality.

## Experiments before further implementation

Assign each reference a role by hand first. Keep a baseline, input order, model version, actual duration, cost and failures. Hold other choices fixed within each pair. The person picks usable spans. Compare credits and time per usable second, including retries. Repeat close calls before drawing conclusions.

| # | Compare | What to check |
|---|---|---|
| 1 | Current sheet, portrait alone, portrait plus body sheet. Try three views with three takes per condition on a local model. | Held-out face, eye colour, build, clothes |
| 2 | Portrait, portrait plus recorded voice, same pair plus a neutral silent turn. Then try the clip with its own sound alone. | Voice, articulation, posture, background leakage. Use Seedance with consent or prototype H3 clip wiring first. |
| 3 | Base with and without a single material macro in Ideogram edit | Weave scale, seam count, unchanged silhouette, face and light |
| 4 | Same first frame and line with LTX audio conditioning versus a timing prompt | Onset, last consonant, pauses, extra frames |
| 5 | Hard cut versus a bridge using two extracted anchors from one take | Check both joins at speed and frame by frame. Requires frame extraction. |
| 6 | Same camera move with and without a blockout: a grey still as the layout, then a grey clip through MiniMax, then LTX | Edge crossings, foreground occlusion and contact time. LTX needs its layout adapter. |
| 7 | Repeat test 3 on Seedream and Nano Banana separately if paid trials are wanted | Retained surface and collateral changes per engine |
| 8 | Match a cut by still versus a short tail video in reference mode | Velocity, direction and double action |
| 9 | Compare a mood adjective with a cue, delay and physical response | First visible reaction, listening face and final hold |
| 10 | Compare the existing review with extra samples on known short defects and clean controls | Missed events, false alarms, runtime and sample positions |

Start with the no-render checks in the [field guide](production-field-guide.md). Make one small comparison on the current tools before adding asset types, a layout editor or automatic repair.

## Where the sources disagree

- **Joining clips by a shared frame.** Works for continuous action; others see a jump at every join.
- **Writing actions by the second.** Useful for fights and cuts; for acting, a motive works better.
- **Repeating the look in every video prompt.** Helps without a first frame; with one it may freeze the movement.
- **A 480p draft upscaled equals 4K.** The example is a cartoon. One author finished live action from 480p; three others report soft, waxy or aged faces.

## Sources

**Documentation**

- LTX: [Layout to Render](https://docs.ltx.io/open-source-model/vfx-post-production/layout-to-render), [Audio-to-Video](https://docs.ltx.io/open-source-model/usage-guides/audio-to-video), [IC-LoRA adapters](https://docs.ltx.io/open-source-model/integration-tools/ic-lo-ra-adapters), [voice cloning](https://ltx.io/blog/voice-cloning-with-ltx)
- MiniMax: [local H3](https://platform.minimax.io/docs/guides/local-deploy-h3), [video generation API](https://platform.minimax.io/docs/api-reference/video-generation-v2-create)
- ByteDance models: [Seedance 2.5 prompt guide](https://higgsfield.ai/enterprise-help-center/platform/seedance-prompt-guides)

**Articles, by section**

- 1: [a short film workflow](https://higgsfield.ai/@adilinthewildtempo/blogs/make-a-cinematic-ai-short-film-with-higgsfield-the-workflow), [Arena Zero](https://higgsfield.ai/guides/arena-zero), [consistent animated characters](https://higgsfield.ai/@higgsfield.studio/blogs/how-to-create-consistent-ai-animated-characters)
- 2: [creatures that look real](https://higgsfield.ai/@adilinthewildtempo/blogs/how-to-create-creatures-that-look-real-now-in-4k), [photo references for a dinosaur](https://higgsfield.ai/@adilinthewildtempo/blogs/10-000-vfx-vs-ai-who-wins), [a monster workshop](https://higgsfield.ai/@huongedit/blogs/xuong-quai-vat-video-ai-4k-seedance-2-5), [a 20-minute film](https://higgsfield.ai/@pythagoraspanda2246/blogs/how-i-made-a-20-minute-ai-film-the-queens-monster)
- 3: [covering what must not transfer](https://higgsfield.ai/@lowlightstudioworld/blogs/how-to-get-chased-across-your-old-computer-s-minesweeper-with-happywan)
- 4: [one ad with and without a blockout](https://higgsfield.ai/@khaledelrefay/blogs/delivery-ad-blender-vs-prompt), [boxes against mannequins](https://higgsfield.ai/@okihiro/blogs/magi-2-blender-previz-boxes), [grey stills and a motion clip for MiniMax](https://higgsfield.ai/@acid_states/projects/scythers), [when the model copies the blockout](https://higgsfield.ai/@davro/blogs/doomsday-arrived-while-i-was-in-paris), [no mouths on grey figures](https://higgsfield.ai/@sandwerm/projects/maa-aayegi), [floor plans](https://higgsfield.ai/@gorillastudios/projects/ordinary-day)
- 5: [replacing an opening with a bridge](https://higgsfield.ai/@xmrabba/blogs/the-monolith-kling-4-5-workflow), [two four-second bridges](https://higgsfield.ai/@callsheetlab/blogs/how-i-remade-my-anime-short-twelve-in-kling-4-5)
- 6: [a real voice, measured](https://higgsfield.ai/@alpius/blogs/magi-2-with-a-real-voice-ugc-with-seed-audio-1-5-for-under-half-the-seedance-price), [late and faster speech](https://higgsfield.ai/@trymaliah/blogs/ugc-ads-parenting-app-seedance), [the recorded line itself](https://higgsfield.ai/@aizuriet_scl/projects/angel-studios-night-talk-show), [voice samples and Russian stress](https://higgsfield.ai/@riemannchinchilla1431/projects/together), [voices from earlier clips](https://higgsfield.ai/@craftsmandragonfly1792/projects/unholy-combination)
- 7: [sheet against portrait, 30 stills](https://higgsfield.ai/@ricardopujol/blogs/does-a-character-sheet-beat-one-mugshot-i-scored-30-stills-to-find-out), [expressions by picture](https://higgsfield.ai/@chip_frames/projects/a-long-lunch)
- 8: [fix the start frame](https://higgsfield.ai/@bravinostore/blogs/fix-the-start-frame-not-the-video-how-we-saved-an-ai-ad-for-1-credit)
- 9: [finishing a 480p take](https://higgsfield.ai/@alpius/blogs/draft-mode-without-draft-mode-finish-your-480p-seedance-take-at-4k), [SeedVR2 in ComfyUI](https://higgsfield.ai/@murdocprod/blogs/how-i-turned-480p-seedance-2-5-videos-into-cinematic-1080p-with-comfyui), [regenerate instead of upscaling](https://higgsfield.ai/@atman/projects/hands-open)
- 10: [camera and lens wording](https://higgsfield.ai/@rahamthebuilder/blogs/ai-video-camera-and-lens-guide-24mm-to-200mm-free-skill), [25 film looks](https://higgsfield.ai/@mattozstudio/blogs/one-shot-25-film-looks-what-camera-words-actually-do-in-seedance-2-5), [plastic portraits](https://higgsfield.ai/@nishitbaria/blogs/why-ai-portraits-look-like-plastic), [96 clips from start and end frames](https://higgsfield.ai/@studio_suksuk/blogs/make-photoreal-product-commercials-with-blender-previz-seedance-2-5-8-ads-96-clips-850-credits)
- 11: [a chase film and its faults](https://higgsfield.ai/@onceuponahighshow/blogs/a-120-second-ai-chase-film-480-credits-5-versions-and-everything-that-broke-so-yours-costs-half)
