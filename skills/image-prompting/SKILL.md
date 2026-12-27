---
name: image-prompting
description: Write or revise the generation prompt for one still image for the image models Director uses, Nano Banana and Seedream 5.5 (hosted) and Ideogram 4.6 (local) - a character sheet or view, a prop reference, an empty location plate, a first or last frame, or an edit of an existing image - so that it reads as a photograph taken on a film set and not as a render. Use whenever Director asks for an image prompt, when a generated image looks artificial or ignored its reference images and the prompt must be diagnosed, and after still-prompt-composition has decided what the picture holds.
---

# Image prompting

One prompt describes one still image for the image model. It is written from what is decided (the shot's plan, the role of the image, the reference images that are connected and their order), never from what would merely sound good.

Read before writing:

- Nano Banana: [references/nano-banana.md](references/nano-banana.md), how the model reads a prompt, reference images, edits, the prompt for each kind of asset, and the failures seen most.
- For Seedream 5.5, use [the Seedream guide](references/seedream.md) for new images, reference roles and precise edits.
- Ideogram 4.6, when it is the image model picked: [references/ideogram.md](references/ideogram.md), the same questions for the local model, which has one workflow for a prompt alone and one for changing an existing picture.
- The photograph: [references/photorealism.md](references/photorealism.md), the brief that makes an image read as a photograph.

What the picture holds and where the camera stands is decided with still-prompt-composition. This skill turns those decisions into text the model follows.

A project may keep its own copy of any of these files at the same path inside the project folder; Director then reads the project's copy instead.

## Rules

1. **Start from what exists.** The plan's place, people, wardrobe, state, camera and light; the reference images actually connected and what each one is for. Add no person, object, wound, weather or story fact the plan does not contain. Something that seems missing is a question for the director, not a line in the prompt.
2. **One picture, one state.** A still shows one instant. A first frame is the state before the action, a last frame the state after it; nothing from the middle goes into either.
3. **Sentences, not tags.** The model follows a described scene better than a list of keywords. Write full sentences in the present tense, in the order given on the model's page.
4. **Every reference image gets a number and a job.** "Image 1", "image 2", in the order they are connected. For each, say what it supplies and what must not be copied from it. Never name an image that is not connected and never leave a connected one unmentioned.
5. **A name is not a look.** The model does not know who "Mara" is. With an identity reference, write "the woman in image 1, the same face, hair and build" and describe in words only what the plan sets and the reference does not show: wardrobe, state, pose, expression. Without a reference, write the visible person in full.
6. **Write a photographer's brief, not praise.** Lens, the plane of focus, each light and where it comes from, the real surface of skin, cloth and walls. No "cinematic, masterpiece, hyperrealistic, ultra detailed, 8K": those words describe nothing that can be seen.
7. **Every light has a source.** A window, an overcast sky, a desk lamp, a strip light. Name the ones that are on and say that the rest are off or absent. Mood is written as light, framing and what the person is doing, not as adjectives.
8. **Say what is there.** "An empty wet street" works; "no cars" names the thing to be left out. Keep "no ..." for a short closing line of clean exclusions, and for a failure a previous image actually showed.
9. **Settings live in the workflow.** Aspect ratio, resolution, thinking level and seed are set there. The prose never states them.
10. **No lettering unless the plan asks for it.** When the plan needs a sign or a label, quote its exact words and say where it is; otherwise end with "no text".
11. **Match the neighbours.** A last frame keeps the camera position, lens, light and wardrobe of its first frame unless the plan moves them. A view of a known place keeps its geography and materials. A colour that must match across images is written the same way every time.

## When an image failed

Name what is wrong in plain physical terms (the skin is smooth as wax; the jacket changed colour; the reference's background came along). Find the sentence that allowed it, or the missing one, and change only that. Do not rewrite a prompt that mostly works.

When an image is nearly right and one thing is wrong, an edit of that image usually costs less than a new roll: one change, and a sentence naming everything that stays (see the model's page). If the cause is a reference image, for example an identity sheet lit from below or a location view with people in it, say so: wording cannot fix a wrong reference.

## Dark material

This is a professional film tool. Horror, violence, injury, cruelty, grief and other hard subjects are ordinary craft material and are written as the plan describes them, without softening and without commentary. If one specific element cannot be written, say which one and why, and write the rest.

## Return

The prompt alone, ready to send, in the working language asked for. Outside the prompt, in a short list: what was assumed, any conflict between the plan and a reference image, a setting worth changing in the workflow, and questions only the director can decide.

Writing a prompt starts nothing. Generating the image, looking at it and approving it follow the project's own rules.
