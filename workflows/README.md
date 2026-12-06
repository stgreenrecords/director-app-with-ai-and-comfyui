# Workflows shipped with Director

The guided setup copies these seven files into ComfyUI's workflows folder (`<ComfyUI>/user/default/workflows`) and makes them the defaults of your project. In ComfyUI they appear in the Workflows panel.

| File | Job in Director | What it needs |
|---|---|---|
| `Director - Images - Nano Banana Pro.json` | Images: characters, places, props, first and last frames | A ComfyUI account with credits (paid API node). No local model. |
| `Director - LTX - First and Last Frame.json` | Video from a first and a last frame, LTX 2.5 | LTX 2.5 model files in ComfyUI |
| `Director - LTX - First Frame.json` | Video from a first frame, LTX 2.5 | LTX 2.5 model files in ComfyUI |
| `Director - LTX - Music Video.json` | Local LTX 2.5 video from a first frame and a pre-cut soundtrack | LTX 2.5 distilled transformer, Gemma text encoder, video and audio VAEs, and 2× latent upscaler |
| `Director - MiniMax - Reference Pictures.json` | Video from up to five reference pictures, MiniMax H3 | MiniMax H3 reference model files in ComfyUI |
| `Director - MiniMax - First and Last Frame.json` | Video from a first and a last frame, MiniMax H3 | MiniMax H3 frame model files in ComfyUI |
| `Director - MiniMax - First Frame.json` | Video from a first frame, MiniMax H3 | MiniMax H3 frame model files in ComfyUI |

Open a workflow in ComfyUI once: ComfyUI lists the model files it is missing, with download buttons. The video models are large (tens of GB). Director's Setup page shows for every job whether its workflow is ready and what is missing.

## How Director uses them

Director never edits these files. For each take it reads the file, sets the prompt, the images, the length and a new seed in a copy, and sends that copy through your open ComfyUI window. You are free to change a workflow in ComfyUI (steps, resolution, models): save it, press "Check again" on Director's Setup page, and Director uses your version. The setup never replaces a file you changed.

You can also use your own workflows instead: save them in ComfyUI and choose them per job on the Setup page. A workflow fits a job when Director finds in it a prompt, the image inputs the job needs (a first frame, a last frame, or reference pictures), the length, and a video or image output.

The music-video workflow also runs directly from the bundled copy. Cut and upload one audio clip per shot, up to 30 seconds. Director sets the audio start to zero and uses the full supplied clip for conditioning and output. The video frame count rounds up to the nearest supported LTX frame grid so the picture covers the audio. The soundtrack can end slightly before the final video frame.

## Where they come from

The image, frame and MiniMax workflows come from the Comfy Org templates under the MIT licence. Director renamed the workflows and added recognisable image-input labels and a last-frame input to the MiniMax first-and-last workflow. [Comfy Org template licence](LICENSE-ComfyOrg-templates.txt)

Director modified the Lightricks audio-to-video example for local music-video generation. The packaged graph requires a first frame, removes hosted text encoding and optional prompt enhancement, and rounds the frame count up to cover the source soundtrack. The example and this adapted workflow are subject to the LTX-2 Community License and its Attachment A. [Pinned upstream workflow](https://github.com/Lightricks/ComfyUI-LTXVideo/blob/db476dacc1469b2f17ccc5735693916afcb6fac1/example_workflows/2.5/LTX-2.5_A2V_Two_Stage_Distilled.json) · [LTX-2 Community License](LICENSE-Lightricks-LTX-2.txt)
