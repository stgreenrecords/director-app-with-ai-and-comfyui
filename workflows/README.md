# Workflows shipped with Director

The guided setup copies these six files into ComfyUI's workflows folder (`<ComfyUI>/user/default/workflows`) and makes them the defaults of your project. In ComfyUI they appear in the Workflows panel; their names start with "Director - ".

| File | Job in Director | What it needs |
|---|---|---|
| `Director - Images - Nano Banana Pro.json` | Images: characters, places, props, first and last frames | A ComfyUI account with credits (paid API node). No local model. |
| `Director - LTX - First and Last Frame.json` | Video from a first and a last frame, LTX 2.5 | LTX 2.5 model files in ComfyUI |
| `Director - LTX - First Frame.json` | Video from a first frame, LTX 2.5 | LTX 2.5 model files in ComfyUI |
| `Director - MiniMax - Reference Pictures.json` | Video from up to five reference pictures, MiniMax H3 | MiniMax H3 reference model files in ComfyUI |
| `Director - MiniMax - First and Last Frame.json` | Video from a first and a last frame, MiniMax H3 | MiniMax H3 frame model files in ComfyUI |
| `Director - MiniMax - First Frame.json` | Video from a first frame, MiniMax H3 | MiniMax H3 frame model files in ComfyUI |

Open a workflow in ComfyUI once: ComfyUI lists the model files it is missing, with download buttons. The video models are large (tens of GB). Director's Setup page shows for every job whether its workflow is ready and what is missing.

## How Director uses them

Director never edits these files. For each take it reads the file, sets the prompt, the images, the length and a new seed in a copy, and sends that copy through your open ComfyUI window. You are free to change a workflow in ComfyUI (steps, resolution, models): save it, press "Check again" on Director's Setup page, and Director uses your version. The setup never replaces a file you changed.

You can also use your own workflows instead: save them in ComfyUI and choose them per job on the Setup page. A workflow fits a job when Director finds in it a prompt, the image inputs the job needs (a first frame, a last frame, or reference pictures), the length, and a video or image output.

## Where they come from

They are built from the official ComfyUI workflow templates by Comfy Org (`video_ltx2_5_flf2v`, `video_ltx2_5_i2v`, `video_minimax_h3_r2v`, `video_minimax_h3_i2v`, `api_nano_banana_pro`), which are published under the MIT licence; see `LICENSE-ComfyOrg-templates.txt`. Changes made for Director: the files were renamed, image inputs were given titles Director recognises where needed ("Load First Frame", "Load Last Frame"), and the MiniMax first and last frame workflow got a second image input connected to the template's existing last-frame input.
