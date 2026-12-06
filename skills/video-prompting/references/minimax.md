# MiniMax H3 prompts

MiniMax H3 takes a structured prompt. Use these six sections, in this order, each starting on its own line with its label:

```
subject_definitions:
summary:
retention_analysis:
detailed_description:
overall_soundscape:
non_diegetic_music:
```

## What goes in each section

1. **`subject_definitions:`** One line per subject: `<Subject 1>` bound to a name and a visible look, and to the picture that shows it. Then one line per connected picture saying what it supplies: identity, environment, opening composition, ending composition. A picture that shows only who someone is must be called identity only, so its background is not copied into the shot.
2. **`summary:`** One or two sentences: what the shot is and that it is one continuous shot (or where its cuts are).
3. **`retention_analysis:`** For each subject and picture, what must stay as shown and what may change. This states what is asked for; it is not proof the take kept it.
4. **`detailed_description:`** The action and the camera in the order they happen. One `[Shot 1]` block for a continuous shot; more blocks only for real cuts. End with the final composition and the look.
5. **`overall_soundscape:`** Dialogue with speaker, the sounds of the action, the ambience. See the sound design page.
6. **`non_diegetic_music:`** The score the plan asks for, or `None`.

## Pictures and tags

- Tags are `<Picture 1>`, `<Picture 2>`, ... in the order the pictures are connected in Director (the order shown in the Generate dialog). Never name a picture that is not connected, and never skip one that is.
- **Reference pictures workflow:** every picture is a reference the model reads for meaning. Say for each what it is for.
- **First frame / first and last frame workflows:** the frames fix the opening and ending compositions. Refer to them as the first frame and the last frame; the sections are the same.
- Subject numbers are local to the prompt. A subject still needs its look in words.

## Length

The workflow sets the length and rounds it to the model's frame grid, so the result can be a fraction of a second longer than asked. Do not put a second-by-second schedule in the prompt unless the plan fixes a time for a beat.

## Common failures and what prevents them

| In the take | Write |
|---|---|
| The character's reference background appears in the shot | "identity only; ignore its background" on that picture |
| Extra cuts | "one continuous shot" in the summary and a single `[Shot 1]` block |
| Invented music | `non_diegetic_music: None` |
| The wrong person speaks | The speaker's subject tag next to the line, in both the description and the soundscape |
| The ending arrives at once | The steps in between, in order, with the ending composition last |

## Example

```
subject_definitions:
<Subject 1> is Mara, a woman in her thirties with short black hair and a yellow rain jacket, as shown in <Picture 1> (identity only; ignore its background).
<Picture 2> is the environment: the lower car deck of a night ferry, wet steel floor, two rows of parked cars under cold strip lights.
summary:
One continuous shot: <Subject 1> walks down the car deck with a torch and stops when she sees a lit car at the far end.
retention_analysis:
<Subject 1>: face, hair and jacket fully preserved; pose and position change. <Picture 2>: layout, light and materials fully preserved; the camera position changes as it follows her.
detailed_description:
[Shot 1] Wide, eye-level view down the deck. <Subject 1> stands at the near end, torch pointing at the floor. She walks forward between the rows at an even pace, the beam sliding over bonnets. Halfway along she stops and raises the torch toward the last car on the left, whose interior light is on. The camera follows behind her at walking pace and stops when she stops, holding her in the left third with the lit car small at the right. Cold, slightly green practical light, deep shadows between the cars.
overall_soundscape:
Boots ringing on wet steel, a steady engine drone, water slapping the hull. No one speaks.
non_diegetic_music:
None
```
