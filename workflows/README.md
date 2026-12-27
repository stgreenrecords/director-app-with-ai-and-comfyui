# Workflows shipped with Director

The guided setup copies these nine files into ComfyUI's workflows folder (`<ComfyUI>/user/default/workflows`) and makes them the defaults of your project. In ComfyUI they appear in the Workflows panel.

| File | Job in Director | What it needs |
|---|---|---|
| `Director - Images - Nano Banana 3.json` | Images: characters, places, props, and frames with up to ten ordered references | ComfyUI with the `GeminiNanoBanana3` node and an account with credits |
| `Director - Images - Ideogram 4.6 - Text to Image.json` | Images made from the prompt alone, on your computer | Ideogram 4.6, its Qwen3-VL 8B text encoder, the magic prompt LoRA and the FLUX.2 VAE in ComfyUI, about 20 GB |
| `Director - Images - Ideogram 4.6 - Image Edit.json` | Images made from one to ten reference images, on your computer | The same model files |
| `Director - LTX - First and Last Frame.json` | Video from a first and a last frame, LTX 2.5 | LTX 2.5 model files in ComfyUI |
| `Director - LTX - First Frame.json` | Video from a first frame, LTX 2.5 | LTX 2.5 model files in ComfyUI |
| `Director - LTX - Music Video.json` | Local LTX 2.5 video from a first frame and a pre-cut soundtrack | LTX 2.5 distilled transformer, Gemma text encoder, video and audio VAEs, and 2× latent upscaler |
| `Director - MiniMax - Reference Pictures.json` | Video from up to five reference pictures, MiniMax H3 | MiniMax H3 reference model files in ComfyUI |
| `Director - MiniMax - First and Last Frame.json` | Video from a first and a last frame, MiniMax H3 | MiniMax H3 frame model files in ComfyUI |
| `Director - MiniMax - First Frame.json` | Video from a first frame, MiniMax H3 | MiniMax H3 frame model files in ComfyUI |

Open a workflow in ComfyUI once: ComfyUI lists the model files it is missing, with download buttons. The video models are large (tens of GB). Director's Setup page shows for every job whether its workflow is ready and what is missing.

## How Director uses them

Director never edits these files. For each take it reads the file, sets the prompt, the images, the length and a new seed in a copy, and sends that copy through your open ComfyUI window. You are free to change a workflow in ComfyUI (steps, resolution, models): save it, press "Check again" on Director's Setup page, and Director uses your version. The setup never replaces a file you changed.

The job that describes a finished take in words (Takes → Match the prompt) has no file here: Director builds it for each take from ComfyUI's own Load Video, Image From Batch and Generate Text nodes and the local models it finds in `text_encoders`.

You can also use your own workflows instead: save them in ComfyUI and choose them per job on the Setup page. A workflow fits a job when Director finds in it a prompt, the image inputs the job needs (a first frame, a last frame, or reference pictures), the length, and a video or image output.

The music-video workflow also runs directly from the bundled copy. Cut and upload one audio clip per shot, up to 30 seconds. Director sets the audio start to zero and uses the full supplied clip for conditioning and output. The video frame count rounds up to the nearest supported LTX frame grid so the picture covers the audio. The soundtrack can end slightly before the final video frame.

The image workflow also runs from the bundled copy. Director always asks Nano Banana 3 for 4K output, whatever size a saved copy of the workflow holds, so one image serves both a 720p and a 4K video; the video workflows scale the frame down themselves. A 4K image uses more credits than a 2K one. On upgrade, Director switches projects using its previous bundled image workflow to Nano Banana 3. In Shot Assets or the Library, use **Add reference image…** and arrange the images in the order you want the prompt to refer to them. The prompt assistant and generation use the same order. An empty list generates from the prompt alone.

### Choosing an image model

Next to **Generate** in Shot Assets and the Library you pick the image model. With Ideogram 4.6 Director chooses the workflow itself: **Image Edit** when the request has reference images, **Text to Image** when it has none. Both run from the bundled copies too, and you can choose your own files for them on the Setup page.

- **Text to Image** keeps the size set in the workflow (2 megapixels) and gets the shape of the asset: square for people and objects, 16:9 for places and frames.
- **Image Edit** treats image 1 as the picture being changed and the others as references. Director gives every image to the magic prompt and to the reference node in the same order, and scales image 1 to at most 2 megapixels and the others to at most 1, so that a 4K library image fits on a home graphics card. If image 1 has another shape than the asset needs, or is small, the new picture gets its own 2-megapixel canvas; otherwise the parts the edit did not touch are restored from image 1.
- Both workflows rewrite your prompt with the local magic prompt before the picture is made. To send your own words unchanged, switch the "Magic prompt" node off in ComfyUI and save the workflow.

## Optional partner workflows

These three files run from Director's bundled copies. Guided setup leaves them out of the nine defaults. A missing partner node should affect only the corresponding option. Director checks the model variant in **Setup**. Account access, regional availability and cost are separate. These graphs have been checked offline against ComfyUI 0.49.3. A paid render is still unverified.

| Bundled file | Where to select it | Inputs |
|---|---|---|
| `Director - Images - Seedream 5.5.json` | Shot Assets or Library → image model | Prompt alone or up to ten ordered images. Opaque 2K, square for people and objects, 16:9 for locations and frames. |
| `Director - Seedance 2.6 - Reference Pictures.json` | Generate takes → Model and workflow → Seedance 2.6 · references | One to five pictures or one MP4, or both. Optional separate voice. 16:9. |
| `Director - Seedance 2.6 - First and Last Frame.json` | Generate takes → Model and workflow → Seedance 2.6 · first + last frame | Assign both endpoints. Match their proportions. The first frame supplies the aspect ratio. |

1. For a [Seedream edit](../skills/image-prompting/references/seedream.md), place the base first. Give each other image one purpose. A material close-up can supply the weave of a named panel. Check the original seams, lighting and face.
2. In a story sequence, choose a [Seedance mode](../skills/video-prompting/references/seedance.md) manually. Both start at 720p with generated sound. Choose 4–30 whole seconds. In reference mode address pictures in order as `@image1`, `@image2` and so on. Preview the optional `@video1` and `@audio1` in the same dialog. Each upload is 2–30 seconds and up to 100 MB. Describe its purpose when asking for prompt help. The assistant receives only the selected stills and text. For two endpoints describe the change between them without tags.
3. Check what will leave your computer. Uploading a clip stores it locally as ComfyUI input for the shot. Removing it from the selection leaves the file in place. Generation through your open ComfyUI window sends the prompt and selected media to the hosted service and spends ComfyUI credits. Use only material authorized for that service. Confirm the number of images or one video take in Director. Director cannot see your balance.
4. Saved shot setups retain the selections. Each paid video needs fresh confirmation. Sequence batches skip these shots. Set new takes to zero to check existing takes in **Match the prompt**. Installed SHOT projects keep their installed video branch.

See the [field guide](../docs/production-field-guide.md) for small comparisons you can try before planning a batch.

## Where they come from

The Ideogram workflows are the Comfy Org templates `image_ideogram_4_6_text_to_image` and `image_ideogram_4_6_image_edit` with the sample prompt, the sample picture and the before-and-after comparison removed.

The image, frame and MiniMax workflows come from the Comfy Org templates under the MIT licence. Director renamed the workflows and added recognisable image-input labels and a last-frame input to the MiniMax first-and-last workflow. In the LTX first-and-last and the two MiniMax frame workflows the input frames are scaled down with the lanczos filter instead of nearest-neighbour, because Director's frames are 4K and nearest-neighbour leaves jagged edges at that reduction. [Comfy Org template licence](LICENSE-ComfyOrg-templates.txt)

Director adapted `api_nano_banana_pro_3_image_edit` by removing the sample image and preview and filling the native image inputs for each request. [Pinned Comfy Org template](https://github.com/Comfy-Org/workflow_templates/blob/6c27c3440b9a553b6eac75a6f1cbccf31fcb955a/templates/api_nano_banana_pro_3_image_edit.json)

Director modified the Lightricks audio-to-video example for local music-video generation. The packaged graph requires a first frame, removes hosted text encoding and optional prompt enhancement, and rounds the frame count up to cover the source soundtrack. The example and this adapted workflow are subject to the LTX-2 Community License and its Attachment A. [Pinned upstream workflow](https://github.com/Lightricks/ComfyUI-LTXVideo/blob/db476dacc1469b2f17ccc5735693916afcb6fac1/example_workflows/2.5/LTX-2.5_A2V_Two_Stage_Distilled.json) · [LTX-2 Community License](LICENSE-Lightricks-LTX-2.txt)
