# Ideogram 4.6 prompts

Ideogram 4.6 runs on the person's own computer. Between the prompt and the picture stands a **magic prompt**: a local language model that reads the prompt (and the reference images) and rewrites it into the structured caption the image model was trained on. It adds what is left open. So write what must be true, plainly and completely, and leave nothing important to be guessed.

Director picks the workflow: with reference images it is an **edit of image 1**, without them the picture is made **from text alone**. Look at the request to see which of the two this is, and write for that one.

## From text alone

1. **What the picture is.** Medium, subject, state or action, place, in one sentence: "A photograph of an empty hospital corridor at night."
2. **Each person or object, one sentence each.** Where it stands in the frame, which way it faces, what it wears or is made of. Do not describe the same thing twice in different words: it can come out twice.
3. **The background.** What is behind and under the subjects, separate from them.
4. **Camera and light.** Height and distance of the camera, size of the frame, lens, plane of focus, each light with its source. See the photograph page.
5. **Exclusions,** short: "No text, no watermark."

Four to eight full sentences are enough.

## With reference images: an edit

Image 1 is the picture being changed. Images 2 and up supply something to it: a person, an object, a material.

- **Describe the change, not the whole picture.** What image 1 already shows does not have to be told again.
- **Say what must not move.** "Keep the camera position, the framing, the walls, the lamps and the floor exactly as in image 1."
- **One change per picture** works better than three. Two unrelated changes are two edits.
- **Name references by number** and say what to take and what to leave: "Place the woman from image 2 at the left, the same face, hair and build; ignore the plain background of image 2."
- **When the new picture is not a version of image 1** (a person seen from behind, a place from its other end, a frame built from a place and two people), say so in the first sentence: "A new photograph of the man in image 1, now seen from directly behind." Then describe the new view in full, as for a picture from text, and keep the identity sentence.
- **Order matters.** If the image that should be changed is not image 1, say so in the notes: the director can reorder the references.
- Few references hold better than many. If one adds nothing to this picture, say in the notes that it could be removed.

Parts of image 1 that the edit hardly changes are put back from the original. A very slight change over the whole picture, such as a small shift of colour, can therefore partly disappear: ask for it clearly, with the light source that causes it.

## Lettering and colour

- Words that must be printed go in quotes, exactly, with their place: the sign above the door reads "EXIT". This model draws lettering well, so it also adds it easily: when the plan has none, end with "no text".
- A colour that must hold is written as its HEX value beside the plain word: "a yellow rain jacket (#E3B505)".

## Settings

Director sets the shape of the picture for each kind of asset, the seed and the size of the reference images; the workflow holds the size of the new picture (about 2 megapixels) and the number of steps. Never write a ratio or a pixel size in the prose.

## Each kind of asset

- **Character identity sheet, from text.** One person shown several times on a plain grey ground, and say that all the views are the same person. If the face differs between the views, ask for fewer views.
- **Character view.** An edit whose first sentence says it is a new photograph of the person in image 1, from the named side, on the same plain ground in the same light.
- **Prop.** One object, whole in the frame, on plain grey, its material and wear named, no hands, no lettering unless it carries some.
- **Empty location plate.** Say that the place is empty. With references of the place, name what must stay (layout, materials, fittings) and then the new camera position.
- **First and last frame, the place seen from this shot's camera.** The place is image 1: keep it, and add the people and objects from the other images, each with a position, a facing and a state.
- **First and last frame from any other camera position.** A picture of the place holds its own camera, and moving it to the last position is not enough by itself. Keep the prompt short, about 150 words, and in this order: "A new photograph" with the camera height, distance and direction; the action; what is seen from there and what fills the frame; who is in image 1; the place in words; and last, that the picture of the place shows only its materials and fittings. Say that the picture is not divided into panels when image 1 is an identity sheet.
- **A frame that looks at a side of the place its picture does not show.** Leave the picture of the place out and describe that side in words. With the picture attached, the wall it shows comes back.
- **Both frames.** The last frame repeats the camera and light sentences of the first.

## Common failures and the sentence that prevents them

| In the image | Write |
|---|---|
| The camera of a reference came along | "A new photograph" first, then the camera, the action and what is seen from there, in a short prompt, with that reference last |
| Nothing changed | The change in the first sentence, in physical terms, and a shorter keep clause |
| The background of a reference came along | "Ignore the background and the light of image 2" |
| Two people swapped or merged | One sentence each: image number, place in the frame, what each wears |
| Invented signs or captions | "No text anywhere in the picture" |
| A caption-like, poster-like picture | "A photograph" first, and the camera and light sentences in full |
