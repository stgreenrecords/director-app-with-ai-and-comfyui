# Production techniques: what to add to Director

A plan, not a description of existing features. It lists techniques that people making films with AI video models report as useful, compares each one with what Director does today, and names the test that should come before the work.

Written on 27 December 2026 from published articles by video creators and from the LTX, MiniMax and ByteDance documentation. Everything is in our own words. The articles are listed at the end.

## How far to trust this

- **None of it has been tested in Director yet.** Most articles describe Seedance 2.5, a hosted model. Whether a technique carries over to LTX 2.5, MiniMax H3 or Ideogram 4.6 is an open question unless a line below says otherwise.
- Statements about motion, acting, voices and lip sync are the authors' own. We read text and looked at stills, not at videos.
- Most published comparisons are one take per version.

Evidence is marked **strong** (several independent authors, partly visible in their stills), **medium** (two or three authors, or one careful measurement) or **weak** (one author, no comparison).

## The list, by expected benefit

| # | Improvement | Fault it addresses | Where it could run | Size | Evidence |
|---|---|---|---|---|---|
| 1 | Talking reference clip of a character | Face, build, manner and voice change between shots | MiniMax H3 locally, Seedance | Medium | Strong on Seedance, untested on MiniMax |
| 2 | Close-up photos of materials beside the main picture | Plastic skin, one surface for everything | Nano Banana 3, Seedream; Ideogram to be tested | Small | Strong that it works; the gain is not measured |
| 3 | A stated role for every reference | Light, background, pose or extra people leak in | Everywhere | Small | Strong |
| 4 | Grey 3D blockout that sets camera, positions and cuts | Wrong camera path, people in the wrong places | MiniMax H3, LTX 2.5 with an extra adapter, Seedance | Small first step, large in full | Strong on Seedance; one author on MiniMax, documentation only for LTX |
| 5 | Regenerate only the bad part of a take | A good take is lost to three bad seconds | First and last frame workflows | Medium | Strong |
| 6 | Voice first, then the picture | Lines do not fit the shot; pauses are lost | LTX, MiniMax H3, Seedance | Small to start | Strong |
| 7 | A face portrait, and a separate sheet for body and clothes | Face drift, changed eye colour | Everywhere | Small | Medium |
| 8 | Edit from the original picture, not from the last edit | Skin and identity wear away | Everywhere | Small | Strong |
| 9 | Draft, judge, then finish | Full renders spent on wrong motion | LTX, SeedVR2, Seedance | Medium | Strong for drafting, medium for finishing |
| 10 | Prompt check, and more exact craft rules | Glossy look, pasted-in people, flat acting | Everywhere | Small | Strong |
| 11 | Take review with more frames and a stored state | Faults between frames; props and sides change at a cut | Everywhere | Medium | Strong |

## 1. Talking reference clip of a character

A short studio clip on plain grey. On the left the whole person turns once; on the right the face speaks one calm line in the final voice. Later shots take face, build, clothes, manner and voice from it, and are told to ignore the studio, the turn, the light and the words.

- Approve the still first. Use a clean recording: no music, echo or second voice.
- Use a clip without cuts, and one clip per lasting state (wounded, wet, other clothes).
- Keep it near 5 seconds. MiniMax's hosted API allows 15 seconds for all reference videos together and 15 seconds for all reference audio.

**Today.** The `MiniMaxH3ReferenceToVideo` node accepts up to nine pictures, three videos and three audio clips. Director's reference workflow has video and audio inputs, but nothing is connected to them, and `server/compose.py` binds pictures only, five at most. The MiniMax prompt page does not mention `<Video 1>` or `<Audio 1>`.

**To add.** An asset kind for the clip with its voice and state; video and audio bindings; the tags and their roles in the prompt page.

**Limit.** MiniMax cannot combine references with a first or last frame. Each mode has its own model.

## 2. Close-up photos of materials

The main picture gives shape and pose. Beside it goes one square macro photo per material, tied to a named part and used for its surface only.

- Order: main picture, face, then materials. About four materials at most.
- The material fills the frame, the object cannot be recognised, the light is even.
- Two similar samples get blended into one.
- For creatures, armour and sets, first approve an unpainted grey clay version, then turn it into a photograph in one pass.
- For close shots of a person, a separate sheet of skin and hair macros does the same job.

**Today.** Up to ten ordered reference images per generation, with no material role.

**To add.** An asset kind "material" with a macro recipe, a field for the part it belongs to, and a sentence in the frame recipe.

## 3. A role for every reference

Director stores what each picture, video or sound is for, and writes the "take this, ignore that" sentence itself.

| Role | Take | Ignore |
|---|---|---|
| Face | Features, hair, skin | Clothes, background, light |
| Clothes | Cut and fabric | Body, pose |
| Place | Layout, materials | Camera position, people |
| Material | Surface of the named part | Angle, light, shape |
| Light | Source, side, colour | The room, people |
| Talking clip | Face, manner, voice | Studio, turning, words |
| Blockout | Camera, positions, cuts | Colours, shapes, stiffness |

It should warn when two references claim one role, above all light. When something must not carry over, offer to crop it or cover it: several authors found that this works where "take only the size" did not.

**Today.** The recipes in `server/assets.py` already write such sentences for people, places and props they add themselves. References the person adds have no role.

## 4. Grey 3D blockout

A scene made of plain blocks at real size, one colour per person, with the planned camera path. In the published stills the planned framing holds with it and changes without it.

- No arms or faces unless a gesture matters, and no small debris. The model copies what it sees.
- Place the camera slightly further back; results tend to come out tighter.
- Two people talking do not need one.
- Let the place picture rule the look and the blockout only camera and timing. Describe every person and effect in words. Without this, one author got striped tubes for people and grey boxes for buildings.
- Leave mouths off the grey figures: a moving grey mouth makes the model talk nonsense.
- Mark where each face points, for example with a small white ball, and state how many people are in the shot.

**The cheapest first step is a grey still, not a video.** Save the view of the planned camera from a 3D scene and give it to the image model as the layout, together with the character sheets. In the published pair we looked at, the desk, chair, racks, trolley, clock and doorway stay in the same places. A colour-coded floor plan seen from above is a lighter version of the same idea.

**Possible routes**

| Route | Needs | State |
|---|---|---|
| LTX 2.5 Layout to Render | The blockout, and a finished picture made from its first frame | Official adapter, separate download; the ComfyUI workflow has no sound |
| MiniMax H3 reference video | The approved frame as `<Picture 1>`, the blockout as `<Video 1>` | One author did this for a drawn film on the hosted version; untested here |
| MiniMax H3 Fun ControlNet | A control video | Described for the text-to-video model; may not combine with identity references |
| Seedance | The blockout as a reference video | Best documented; paid |

Test one simple scene made in any 3D tool before building a scene editor: first the grey still, then MiniMax, then LTX.

## 5. Regenerate only the bad part

Mark the good span. Director takes the real frames at its edges, makes a 3 to 5 second bridge with a first and last frame workflow, and joins the result. Try cheaper repairs first: trim, then crop, then a bridge, then a new take.

**Today.** The first and last frame workflows exist. Marking a span, exporting exact frames and joining do not.

## 6. Voice first

- Record the line, measure it, and set the shot length from it.
- One speaking face per shot, roughly ten words or 3 to 8 seconds. Everyone else starts with a closed mouth.
- Put the clean recording back in the edit. Seedance speaks the line again in its own timing: one author measured lines up to 0.4 seconds off, another a start 0.4 to 0.9 seconds late.

**Today.** The LTX music-video workflow keeps the supplied sound unchanged and builds the picture to it. Director recommends it only for music videos. If lip movement holds for speech, it could be offered for recorded lines too.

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

The author calls portrait and sheet a tie. The sheet also changed blue eyes to green, and the score missed it. About ten other authors advise one large face per character and body views without a head, without a controlled comparison.

**Today.** The `sheet` recipe asks for a front close-up, a waist-up view, two three-quarter views, a profile, a back view and three small expression faces on plain white.

**Proposed, if the test supports it.** A front portrait as the only source of the face; a body and clothes sheet on even mid-grey; expressions on their own sheet, since one author got a subtle expression only by attaching a picture of it; a comparison of eyes and marks against the portrait.

## 8. Edit from the original

Repeated edits visibly damage skin after five to ten passes. Make one change at a time and return to the original when it fails. Put back only the changed area.

**Today.** The Ideogram edit workflow restores the untouched parts of image 1 when shape and size allow it. Missing: the same for Nano Banana, a count of edits since the original, and "edit from the original".

## 9. Draft, judge, finish

1. Write down what would make the take fail.
2. Render a draft. Judge movement, framing and acting, not skin.
3. Finish it by **upscaling** (same take, little new detail) or by **rebuilding** from a depth map and the original pictures (real detail, slightly different performance).
4. Add grain and titles last.

Upscaling does not repair plastic skin. One author tried six upscalers, and none added texture that was missing. Regenerating those shots from better keyframes worked.

**Today.** No finishing step. Local candidates are the LTX 2.5 Refine Details adapter and SeedVR2.

## 10. Prompt check and craft rules

Much of this is in the craft helpers already. These points are more exact than what we have:

- **Light.** Name one source, its side and what stays dark. A person looks pasted in when the face is brighter than the surface beside it, or when the feet have no contact shadow.
- **Skin.** Three to five cues with a place on the face and one flaw. Fifteen look dirty. State the age. Pores only in close shots.
- **Framing.** Say what touches the top and bottom edge of the picture. In one test, millimetres, f-numbers and "close-up" barely changed the framing. Our recipes rely on millimetres.
- **Camera.** One move per shot: start, path, speed, end, and what stays still.
- **Last frame.** Make it by editing the first. One author rejects a pair when walls shift by more than about 3% of the width.
- **Acting.** Cause, reaction of the body, what the person wants from the partner. "Subtle" alone nearly switched the acting off.
- **Film looks.** Describe the faults. "VHS", "Super 8" and "anamorphic" alone changed nothing visible in one Seedance test.
- **Exclusions.** They work for categories such as music or text, and can backfire when they describe a picture.

**To add.** A check in code for empty praise words, two owners of the light, more than one camera move, skin detail in a wide shot, and a line longer than its shot.

## 11. Take review and state

**Today.** `tools/take_review.py` measures every frame. The general description used by "Match the prompt" is made from eight frames, whatever the length of the take.

**To add**

- Frames in proportion to the length, with extra ones in the last second.
- A "usable from, to" span on each take.
- The state at the last usable frame (who stands where, what is in each hand, wounds, light), confirmed by the person and passed to the next shot.
- A hint when most takes share one fault: the prompt or a reference is then the likely cause.

## Seedance and Seedream workflows

Both are partner nodes in ComfyUI. They use the person's Comfy account and credits, the same route as Nano Banana 3, so the rule about generating through the person's ComfyUI window holds. Limits below were read from the nodes on 27 December 2026.

**Seedance**

| | 2.6 | 2.5 | 2.5 Draft | 2.5 Flash | 2.0 |
|---|---|---|---|---|---|
| Seconds | 4–30 | 4–30 | 4–30 | 4–30 | 4–15 |
| Resolution | 720p–4K | 480p–4K | 480p | 480p, 720p | 480p–4K |
| Pictures / videos / sounds | 30 / 10 / 10 | 30 / 10 / 10 | 30 / 10 / 10 | 10 / 5 / 5 | 9 / 3 / 3 |

Proposed workflows: references (`ByteDance2ReferenceNodeV2`); first and last frame (`ByteDance2FirstLastFrameNode`); draft to final (`ByteDance2DraftToFinalVideoNode`, within seven days). Creators find five to eight references practical. Numbers in the prompt must match the order of the files.

**Seedream** (`ByteDanceSeedreamNodeV3`)

| | 5.5 | 5.0 Pro | 5.0 Flash | 4.5 |
|---|---|---|---|---|
| Reference pictures | 10 | 10 | 10 | 10 |
| Preset sizes | 1K–4K | 1K–2K | 1K–2K | 2K–4K |

It would be a third entry in `IMAGE_ENGINES`. Creators prefer it for turning a layout into a photograph and for combining references. It tends to drop small details.

**Check first:** price in Comfy credits, and availability by country. Some sources say that Seedance 2.5 and Seedream 5.5 are not offered in the United States.

## Tests before building

| # | Test | Decides |
|---|---|---|
| 1 | Current sheet against portrait plus body sheet, MiniMax, three shots with three takes each | Section 7 |
| 2 | MiniMax with pictures only, with pictures and voice, with a talking clip | Section 1 |
| 3 | One frame with and without material photos, Ideogram edit | Section 2 |
| 4 | A recorded line through the LTX music-video workflow | Section 6 |
| 5 | A bridge between two frames of a take | Section 5 |
| 6 | One blockout in three steps: grey still as layout, grey video through MiniMax, then LTX Layout to Render | Section 4 |
| 7 | Test 3 on Nano Banana 3 and Seedream 5.5 (paid) | Section 2 |

Suggested order: tests 1 to 5; then roles, craft rules, the prompt check and LTX for recorded lines; then Seedream and Seedance; then whatever the tests support.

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
