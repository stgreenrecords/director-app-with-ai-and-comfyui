# Sound design in a generation prompt

LTX and MiniMax generate picture and sound together, so every video prompt carries the shot's sound design. Write it from the shot plan's answers (dialogue, sound design, sound) and from what the visible action must sound like. This applies to both models; only the place in the prompt differs.

## What to write, in this order

1. **Dialogue.** The exact words in quotation marks, who says them, and how: volume, pace, breath, distance from the camera, on screen or off. No words the plan does not give. No dialogue means say so: "No one speaks."
2. **Sounds the action makes.** Every visible action that would be heard gets its sound, at the moment it happens: footsteps and their surface, cloth, breath, a door, an impact, debris. If the plan says something is heard before it is seen, write it in that order.
3. **The place.** One line of ambience that belongs to the location and weather: wind in pines, distant road, fluorescent hum, room tone. Keep it constant unless the plan changes it.
4. **Silence and dynamics.** Where the plan asks for quiet, say what drops away and what remains. A scare needs the quiet before it: state the lull, then the loud event.
5. **Designed sound and music.** Only what the plan asks for under "Sound design". If the plan chose natural sound only, write "No music." Never add a score, a drone, a riser or a stinger on your own; put such an idea under questions for the director.

## Rules

- Every sound has a source the audience could point at, on screen or plausibly just off it. A sound with no source in the plan is a question, not a prompt line.
- Tie each sound to its moment with the action ("as his heel lands", "after her last word"), not to timestamps, unless the plan fixes a time.
- Describe sound in plain physical terms: what makes it, how loud, how close, how long. Avoid mood labels such as "ominous audio".
- Keep one consistent acoustic space for the shot: outdoors stays dry and open, a tiled room stays hard and reflective.
- A voice heard through a phone or a wall is described that way: thin, band-limited, muffled.
- If two takes of the same character must match in voice, describe the voice the same way in every prompt: age, pitch, breathiness, accent.

## Where it goes

- **LTX:** inside the one prose paragraph, each sound next to the action that causes it; end with the ambience and "No music" or the requested score.
- **MiniMax:** dialogue and effects in `detailed_description` beside the action, the full picture again under `overall_soundscape`, and the score, or `None`, under `non_diegetic_music`.

## Check before returning the prompt

- Each line of dialogue matches the plan word for word and has a speaker.
- Each audible action in the prompt has its sound, and no sound lacks a visible or stated source.
- The loudest moment has a quieter moment before it.
- Nothing musical or designed was added that the plan did not ask for.
