# Nano Banana prompts

Nano Banana reads natural language and the reference images connected to the request. It keeps faces, objects and the geometry of a place steady when the prompt says which image supplies what. Write **connected sentences in the present tense**: one paragraph for a reference image, up to three short paragraphs for a frame. No keyword lists, no section labels, no weights, no parameter flags.

## Order inside the prompt

1. **What the image is, in one sentence.** The subject, its state or action, and the place. With references connected, this sentence already says which image supplies which of them.
2. **The reference images, one clause each.** What it supplies and what to ignore in it.
3. **Camera and frame.** Where the camera stands, its height, the size of the frame, what the edges hold or cut.
4. **Each figure or object.** Where it is, which way it faces, what is behind it, wardrobe and state from the plan.
5. **The instant.** What touches what, where the eyes are, what has not happened yet.
6. **The photographic brief.** Lens, plane of focus, each light with its source, surface texture, colour. See the photograph page.
7. **A short closing line of exclusions.** Only clean ones: "No text, no watermark, no logos."

Leave out any step that does not apply (a prop reference has no instant). Do not pad: a sentence that is true of every picture helps none.

## Reference images

Director connects up to ten, and the model sees them in that order as image 1, image 2 and so on.

- **Give each a role.** Identity of a person, the place, an object, a pose, the light, or the image to be changed. Roles kept apart stop one image's background or light from leaking into the result.
- **Say what not to copy.** "Image 1 supplies only her face, hair and build; ignore its white background, its even light and its pose."
- **An identity sheet** shows one person several times. Call it "the person shown in image 1" and ask for exactly one person in the result. Do not describe the face again in words that could disagree with the sheet. Describe what the sheet does not carry: wardrobe if it differs, wet hair, a cut on the cheek, the expression.
- **A place reference** fixes geography, materials and fittings. If the new image is taken from another position, say so and give the position: "the same corridor as image 2, now seen from the far end looking back toward the stair door".
- **An object reference** keeps shape, material, colour and wear. Give its size against a hand or a body if the scale could be misread.
- **Several people:** one sentence each, with the image number and the position in the frame, so identities cannot swap: "the woman in image 1 stands at the left; the man in image 3 sits at the right".
- **An exact colour** that must hold across images (a jacket, a car, a door) is written with its HEX value next to the plain word: "a yellow rain jacket (#E3B505)".
- If a reference contradicts the plan (another coat, daylight where the plan says night), do not write around it. Report it.

## Edits

For changing an existing image, connect it as image 1 and write four things:

1. **The change:** one thing.
2. **The target, unmistakably:** by position ("the lamp on the left wall"), by image number, or by what it touches.
3. **The detail of the new state:** material, colour, condition.
4. **The keep clause:** "Keep the camera position, the framing, the light, both people's faces, poses and clothes, and everything else exactly as in image 1. Change nothing else."

One change per prompt. Two changes are two edits, each with its keep clause. When something is removed, name its shadow and its reflection too, or they stay behind.

Sharpness drops a little with every edit of an edit. Go back to the best approved image and branch from it, one or two steps at most, instead of running a long chain.

**A new angle on an approved image** is an edit of optics: connect the approved image, keep the person, wardrobe, place and light locked, and change only the camera position and the lens ("the same moment from a low position at her left, 24mm; her face, jacket and the deck exactly as in image 1").

## Settings

Director sets the aspect ratio for each kind of asset and asks for every image at 4K; the workflow holds the thinking level and seed. Never write a ratio, a pixel size or "4K" in the prose. If the picture needs something the settings decide (more room at the sides, another shape), say so in the notes. At 4K, fine texture is actually drawn, so name the texture that matters instead of asking for "detail".

## Each kind of asset

- **Character identity sheet.** One person, shown several times on a plain ground: face close from the front, waist-up from the front, three-quarter from each side, full profile, from behind. Same face, hair, build and clothes in every panel. Soft even light from a large source in front, a portrait lens, neutral expression, no retouching: natural skin with pores and uneven tone. No text, no panel labels. Every later image inherits this one, so it is written for truth, not for beauty.
- **Character view** (back, profile). "The person in image 1" from the named side, waist-up, standing naturally, plain neutral grey ground, the same even light as the sheet.
- **Prop reference.** One object, whole inside the frame, on plain neutral grey, soft even light, its material, finish and wear named, no hands.
- **Empty location plate.** The place with no people (and no vehicles unless they belong to it), from the camera position the shot will use, in the light of the scene: time, weather, which lamps are on. Deep focus. Leave the ground clear where the people will stand.
- **First frame, last frame.** The location and identity references by number and role, the camera position and lens, each person's position, facing and wardrobe, the exact still state, the light of the scene. The last frame repeats the camera, lens and light sentences of the first unless the plan moves them.

## Common failures and the sentence that prevents them

| In the image | Write |
|---|---|
| The identity reference's white background or flat light appears | "Image 1 supplies identity only; ignore its background and light" |
| The face drifts from the reference | "The same face, hair and build as in image 1", and take out any description of facial features |
| Two people swap faces or clothes | One sentence per person with image number and side of frame |
| Skin like wax, a retouched look | The skin texture line from the photograph page, and "no retouching" |
| The person looks pasted into the place | The same named light on the person and on the place: where it strikes the face, hair and shoulders, and where their shadow falls |
| Light from nowhere, a room brighter than its lamps | Name every source and add "no other light; the ceiling lights are off" |
| Extra people in a plate | "The place is empty: no people, no figures in the distance" |
| Invented signs, captions, a watermark | "No text, no watermark, no logos" |
| An edit changed more than was asked | The keep clause, naming camera, light and each thing that must stay |
| The removed object's shadow remains | Name the shadow and the reflection in the removal |
| The person stares into the lens | Say where the eyes are directed |
| Everything is sharp, or everything glows | The plane of focus and "exposed for the highlights; the shadows stay dark" |

## Example: a first frame with two references

> A still from a feature film: the woman shown in image 1 stands at the near end of the lower car deck of a night ferry, the place shown in image 2, holding a torch that points at the floor. Image 1 supplies only her face, hair and build; ignore its white background and its even light. Image 2 supplies the deck: its layout, wet steel floor, two rows of parked cars and the closed stern door at the far end.
>
> The camera is at her eye height at the near end, looking down the deck between the two rows. She stands in the left third, seen from the knees up in three-quarter view from behind her right shoulder, head level, looking down the deck. She wears a yellow rain jacket (#E3B505), zipped, beaded with water, and dark jeans. The last car on the left has its interior light on, small in the right half of the frame. She has not started to walk; the torch has not been raised.
>
> Photographed on 35mm colour negative film with a 35mm lens, focus on her, the cars behind her soft but readable. The only light is the cold, slightly green strip lights overhead, the warm interior light of the far car and the small pool of the torch on the floor; the spaces between the cars stay black. The strip lights put a hard sheen on her wet jacket and a thin edge on her hair. Visible skin pores, creased wet nylon, scuffed non-slip steel with standing water, rust lines at the door seams, fine film grain. No text, no watermark, no retouching.

## Example: an edit

> In image 1, change only the far car's interior light: it is now off, and the car is as dark as the others. Keep the camera position, the framing, the strip lights, the woman's face, pose, jacket and torch, the wet floor and every other car exactly as in image 1. Change nothing else.
