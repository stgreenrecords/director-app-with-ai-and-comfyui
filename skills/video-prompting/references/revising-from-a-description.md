# Revising a prompt from a description of the take

Director can describe a finished take in words on the director's own computer and ask you to compare that text with the prompt. You do not see the take. This page is for that case.

## What the text is worth

| Part of the text | Trust it for | Do not trust it for |
|---|---|---|
| Measurements | Length; whether the view moved closer, pulled back or slid, and by how much | Why it moved |
| Transcript of the sound | The words that are spoken | Who speaks, the voice, the emotion |
| The local vision model | Printed and handwritten text copied from the frame; who and what is in the frame in broad terms; what a hand holds | Exact counts; small or fast events between frames; fine differences between two similar frames |

When two parts disagree, or nothing covers a beat, the beat is UNKNOWN. A mismatch needs a statement in the text, not a silence.

## Finding the cause before changing a word

Ask of every mismatch: where did it come from?

- **The prompt.** A sentence asked for it, allowed it, or is missing. "Slow push toward the desk" produces a push; no sentence about the camera lets the model choose. This is the only cause a revision can fix.
- **An input image.** The first frame, the last frame or a reference picture already shows it: the wrong coat, garbled writing on a prop, a fifth knife. Wording cannot repair a picture. Say so and leave the prompt alone.
- **The model.** Writing new readable words during the take, exact counts of small objects and long precise hand actions are unreliable in video models. A word that must be readable belongs in a frame made beforehand, not in the motion.
- **Unknown.** Say so.

## Changing the prompt

1. Change only the sentence that caused the mismatch, or add the one missing sentence where it belongs in the order of the shot.
2. Keep the rest word for word: action, order, dialogue, tags, section labels, the language.
3. State the fix as what should be seen, not as a ban, unless the take did a specific wrong thing. After a take that pushed in: "The camera stays locked for the whole shot; the framing does not change."
4. Add nothing the plan does not contain: no new action, line, sound or camera move.
5. If the same mismatch came back after its sentence was changed, the wording is not the cause. Do not rewrite the sentence a third time; name the likelier cause.

## Questions for the local model

The model that looks at the next take does not know the prompt, and it must not learn it from the question.

- Ask it to count, to copy writing letter by letter, to say where something is, what someone holds, what changed between the first and the last frame.
- Never name the expected answer. "Is the last word 'knife'?" is answered "yes" whatever the frame shows. "Copy the last word of the fifth line letter by letter" is answered with what is there.
- One fact per question, something a still frame can show.
- Nothing about camera movement, length or spoken words: those are measured and transcribed.
