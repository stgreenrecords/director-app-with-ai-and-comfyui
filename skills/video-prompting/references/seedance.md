# Seedance 2.6 in Director

Start from the selected mode. Keep the shot, dialogue, duration and intended cuts the person chose. If the prompt comes from another model, translate its instructions into this form and remove its tags, schema and settings.

## References

- Use the displayed order, from `@image1` through the last connected picture. Identify each subject or object once. Name the visible feature to carry over and any competing feature to leave behind. Use a character reference with the right costume and injury state for this point in the story.
- Give each face a position and an action. Fix screen direction with a visible landmark. Say who holds a prop, which hand makes contact, and where the prop ends up. Keep background figures distinct. If two sources disagree about the same detail, flag that in notes.
- A location supplies geography. A portrait supplies identity. A lighting example can guide the direction of light without bringing its room into the shot. Use only the roles the person intended. Director can attach up to five pictures, one MP4 (`@video1`) and one recorded voice (`@audio1`). Use a picture or a video as the visual anchor. The assistant sees only the pictures. Use the person's description of a clip, and ask about its role when unclear.
- Try a neutral 5–8 second clip of a slow turn and a short line under even light. Take identity, natural motion and, if requested, voice from that clip. Leave out its pose, background and sample words. With a separate clean recording, assign voice to `@audio1` and movement to `@video1`. Avoid giving two inputs the same job. A voice reference may be performed again with different timing.
- If a passed landmark keeps reappearing, propose a tighter copy of the location plate without it. Check that the remaining view still fixes the horizon and direction. For a cut on motion, start the next view at the next phase of the action.
- A phone recording can supply the mechanics of a difficult gesture. Use the hand's approach, contact and release while ignoring the demonstrator's appearance. A moving tail from a previous shot can instead supply speed and direction. Identify the chosen purpose explicitly.

Example for a continuous shot with two references

> @image1 supplies the courier's face and navy coat. Leave out the studio backdrop. @image2 supplies the depot and the light from the high window on the left. The courier walks right toward the yellow door. The camera tracks beside her at shoulder height. A latch clicks. She stops with her right hand above the handle and looks back over her left shoulder. The camera settles with the door still at screen right. A fan hums behind the door.

## First and last frame

The endpoint inputs define the composition and the first frame supplies the aspect ratio. Leave out numbered reference tags. Compare the two frames before writing. Describe how the subject, camera and occlusions get from one state to the other. If a door changes sides or a prop appears without a cause, ask about it in notes. Avoid repeating a full appearance brief that competes with the frames.

Example for two supplied endpoints

> The camera stays level at the counter. The clerk turns the key with her left hand, lets go and slides the drawer open toward herself. Keys rattle against the wood. She looks down as the drawer stops. The green lamp and the stack of envelopes stay fixed.

## Timing, camera and sound

- Use a short sequence of visible causes and effects. For a timed stunt, write contiguous beat ranges inside the selected duration. Give each beat a visible result. For acting, a cue, a pause and a reaction may be enough. Reserve time for the ending. Mark a cut only where the plan calls for one.
- Describe the camera's starting view, direction, speed relative to the subject and final view. For a tracking shot, state what holds its place in frame and what slips past. For a pan, keep the camera position fixed. Describe the edge of the frame where a reveal occurs.
- For a handheld follow, connect the movement to the operator's steps and a small correction after the subject turns. Check near objects against the slower background. For contact, name the resistance and visible result. If fabric or hair trails the action, say when it settles.
- For a reaction, give the listener an ordinary action, a cue, a short delay and a change visible at this shot size. Keep the listener's lips closed while the speaker talks unless the plan calls for overlap.
- Attribute each line to one speaker. Keep the exact words in double quotes, with language and delivery outside the quotes. Place a physical sound at its cause. Include ambience, silence or music as planned. A reference picture carries no voice.
- For a transformation, give the cover a beginning and an end. Check that the old shape is fully hidden before the new one appears. When diagnosing a miss, locate the first wrong beat in the description, then change one instruction or flag a conflicting input. Never infer that a good-looking result followed every action.

Director sets whole seconds from 4 to 30. The bundled workflows start at 720p with generated sound. The seed triggers a new run and cannot guarantee a repeat. Surface a timing conflict in notes. A paid retry is the person's decision.

## Basis

[ComfyUI reference syntax and frame inputs](https://docs.comfy.org/tutorials/partner-nodes/bytedance/seedance-2-6), [Higgsfield's 2.6 guide](https://higgsfield.ai/blog/how-to-make-videos-with-seedance-2-6), [state changes](https://higgsfield.ai/guides/arena-zero), [screen direction and timed beats](https://higgsfield.ai/@brunobenetti/blogs/corre-ai-commercial-seedance-2-6-every-prompt), [camera paths](https://higgsfield.ai/@spxce_vfx/blogs/seedance-2-6-12-camera-moves-blender), [missed actions](https://higgsfield.ai/@okihiro/blogs/seedance-2-6-on-higgsfield-the-best-looking-fight-in-my-test-but-not-the-most-obedient), [occlusion test](https://higgsfield.ai/@noornoir/blogs/which-ai-video-model-wins-impossible-shot). Creator reports suggest checks. Their results are specific to their shots.
