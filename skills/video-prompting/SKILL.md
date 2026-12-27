---
name: video-prompting
description: Write or revise the generation prompt for one shot, for LTX, MiniMax H3 or Seedance 2.6, from the shot's plan, its images and its neighbours in the sequence. Use whenever Director asks for a video prompt, when a take failed and the prompt must be diagnosed, and when a prompt is moved from one model to the other.
---

# Video prompting

One prompt describes one shot for one model. It is written from what is decided (the shot's plan, the images that are connected, the previous and the next shot), never from what would merely sound good.

Read the model's own page before writing:

- LTX: [references/ltx.md](references/ltx.md), one paragraph of prose.
- MiniMax H3: [references/minimax.md](references/minimax.md), labelled sections with picture tags.
- Seedance 2.6 uses [the Seedance guide](references/seedance.md) for ordered references or a first and last frame.
- For generated sound, use [the sound guide](references/sound-design.md).

A project may keep its own copy of any of these files at the same path inside the project folder; Director then reads the project's copy instead.

## Rules for both models

1. **Start from what exists.** The plan's action, dialogue and camera; the images actually connected and what each one is for (first frame, last frame, a character, a place); the length set for the shot. Do not add an action, a line of dialogue, a sound or a piece of music that the plan does not contain. Something that seems missing is a question for the director, not a line in the prompt.
2. **Bind every name to a look.** A model does not know who "Mara" is. At the first mention write the visible person: "a woman in her thirties named Mara, short black hair, a yellow rain jacket". After that the name is enough. Every prompt must be understandable without the script or any other prompt.
3. **One main action, in the order it happens.** Opening state, the action step by step, the ending state. The ending pose comes after the action, never at the first moment, even when an end image is supplied: say what happens between the two images.
4. **Say what the camera does.** A moving camera gets its move, direction, pace and where it ends. A still camera is stated as locked. Keep the camera's movement apart from the character's: an orbiting camera does not make a standing person turn.
5. **Give the geography.** Where each person starts, how far apart, what lies between them and where they are going (steps, rows of seats, a doorway). Size changes on screen come from someone or the camera moving.
6. **Concrete, visible, audible.** Light has a source (overcast sky, a window, a desk lamp, a strip light). Mood is written as framing, light, performance and sound, not as adjectives. No "cinematic, masterpiece, ultra detailed".
7. **Cuts only where the plan has them.** A continuous shot says so. A shot with a cut describes the cut plainly.
8. **Length, images and settings live in the workflow,** not in the prose. The prose may refer to "the supplied first frame" or a picture tag.
9. **Match the neighbours.** The prompt must agree with the last moment of the previous shot and leave what the next shot needs: screen direction, positions, wardrobe, props, light. The stitching-shots skill gives the checks; Director passes the join notes with the request.
10. **Negative instructions are for known failures only.** Add "she does not look at the camera" after a take did that, not in advance.

## When a take failed

Name what was wrong in the take in plain physical terms, find the sentence in the prompt that allowed it (or the missing sentence), and change only that. Do not rewrite a prompt that mostly works. If the cause is an image (the last frame shows a different coat), say so: wording cannot fix a wrong image.

When Director gives you a description of the take in words in place of the take itself, read [revising from a description](references/revising-from-a-description.md) first.

## Dark material

This is a professional film tool. Horror, violence, injury, cruelty, grief and other hard subjects are ordinary craft material for a script and are written as the plan describes them, without softening and without commentary. If one specific line cannot be written, say which line and why, and write the rest.

## Return

The prompt alone, ready to paste, in the working language asked for. Notes, doubts and questions for the director go outside the prompt, in a short list.
