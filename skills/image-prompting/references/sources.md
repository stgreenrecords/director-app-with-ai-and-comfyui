# Image prompting: sources

For maintainers. Nothing in this file is sent to a model.

## Pages read

Both were read on 2026-12-22. The skill restates them in our own words; no passage is copied.

- **Prompting guide** — Google Cloud Blog, "The ultimate Nano Banana 3 prompting guide", 9 December 2026. https://cloud.google.com/blog/products/ai-machine-learning/ultimate-prompting-guide-for-nano-banana
- **Model page** — Google Cloud documentation, Gemini Nano Banana 3 (model ID `gemini-nano-banana-3`). https://docs.cloud.google.com/gemini/platform/models/gemini/nano-banana-3

## What comes from where

| In the skill | Source |
|---|---|
| Sentences describing a scene, not keyword lists; subject, action, place, composition, treatment | Prompting guide |
| A photographer's brief: camera, lens, film stock, light, imperfect texture, then a short list of what to avoid | Prompting guide |
| Name every light source and shut out the others | Prompting guide |
| Say what is there; keep "no ..." for clean exclusions and removals | Prompting guide |
| Reference images by number and by role; say what not to copy | Prompting guide |
| Edits: the change, the target, the detail, a keep clause; one change at a time; target by position or image number | Prompting guide |
| One approved anchor image, then change only the optics | Prompting guide |
| People that look pasted in: skin texture, varied pose, how light lands on skin, hair and eyes | Prompting guide |
| Quality softens over long edit chains; branch one or two steps from the best image; upscale last | Prompting guide |
| Quote exact lettering; unspecified text gets invented | Prompting guide |
| HEX values for exact colours | Prompting guide |
| Up to 14 input images; preset aspect ratios; 1K to 8K outputs; thinking supported; sampling parameters not accepted by the API | Model page |
| The lens table, aperture wording, exposure sentences, colour and grade wording, traces of the camera, the behaviour of people, the table of what looks artificial | Our own working practice. Neither page gives aperture values or grading terms |
| The order of sentences and the prompt for each kind of asset | Our own, fitted to Director's assets and to still-prompt-composition |

## Ideogram 4.6

`references/ideogram.md` was written from the notes inside the two Comfy Org workflow templates (`image_ideogram_4_6_text_to_image`, `image_ideogram_4_6_image_edit`) and from the descriptions of ComfyUI's own Ideogram nodes, read on 25 December 2026. The advice for each kind of asset is our own, fitted to Director's assets.

## Not settled by the pages

- Neither page says how many of the reference images can hold a person's identity at once.
- The two pages differ on whether 4K and 8K are generated directly or reached by upscaling. Director asks ComfyUI's `GeminiNanoBanana3` node for 4K either way (`IMAGE_RESOLUTION` in `server/pipeline.py`); the node offers 1K, 2K, 4K, 8K and a custom size.
- The model page links a separate best-practices page and a developer guide, and the prompting guide links an earlier guide for Nano Banana 2 and Pro. None of these was read.
- Director's workflow connects at most ten reference images, fewer than the model accepts. The skill states Director's number.

## When the model changes

`references/nano-banana.md` and `references/ideogram.md` are the only files tied to one model. A different image model gets its own page beside it and its own entry in `IMAGE_GUIDANCE` in `server/prompting.py`; `photorealism.md` and `SKILL.md` stay.
