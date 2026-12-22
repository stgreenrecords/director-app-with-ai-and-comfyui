---
name: script-supervision
description: Helper for continuity between shots - what state props, hands, wardrobe, injuries, voice, time and visibility are in, and what the material confirms, contradicts or cannot show. Use it when preparing a shot or a shot split, before a prompt that continues an action, or when a take does not match its neighbour. It proposes and reports; it never approves and never decides story facts.
---

# Script supervision

The helper keeps a table of states: for each element that matters, its state entering a shot, the moment it changes, its state leaving, and what confirms this. It reports mismatches and says who decides. It never approves an image, a take or a plan, never decides a story fact, and never starts generation.

Seen, heard and unknown are three different answers. If the hands are out of frame, the position of the phone is unknown, not unchanged.

## When it applies
- A prop, hand, costume, injury, hairstyle, voice or time of day must stay the same, or change for a reason, between neighbouring or distant shots.
- One action is split across shots, or made with different video models, and the join needs a shared phase.
- A shot split is being drawn up and recurring elements and dependencies must be listed.
- A take does not match its neighbour and you need to find where the difference arose.

## Not this helper
Building the join or choosing a cutting pattern belongs to stitching-shots; how a place or object looks and which features never change, to production-design; where actors and camera stand, to blocking-and-camera; writing the video prompt, to video-prompting.

## How to work
Cards are in [decisions](references/decisions.md); read those that bear on the question.

1. Read the story in both orders, the order shown and story chronology (SS1, SS2).
2. Read the plans of the affected shots, including distant ones where the element appears.
3. Open the available frames, takes and references. A file name or plan text shows intent, not what is visible. Take model and take version from recorded data.
4. Tie each required beat to shots: what changes, what sign the viewer needs, what stays hidden (SS1).
5. Find every appearance of each element, including shots where the script is silent about it, and record entry, change and exit (SS2, SS3, SS6).
6. For a split action, name the phase both shots must reproduce (SS5). Tie line, pause and reaction to the same beats (SS4).
7. Map what the material really covers (SS7). List each gap with its owner and whether it can be got later; if the next action would change a state for good, say so at once (SS8).

With incomplete input, check what exists and name what would close the gap.

## What to return
One summary. Mark every line decided by the director, proposed, or not given.
- Table: element, shot, entry, change, exit, evidence (script fact, recorded decision, observation in a named file and moment, inference, proposal, open question).
- Mismatches, each with the two places compared and the visible difference.
- Points that are not seen, not heard or unknown, and what would close them.
- Missing coverage and the decisions the director must make.
- Recurring elements and cross-scene dependencies, and for the prompt author the starting state, allowed change and reference material.

Report queued, selected or approved only from project records.

## Bad answer and repair
Bad: The phone disappeared in the hallway, the door is the same in both shots, the clips match.

Wrong: in the middle shot the person's hands are out of frame, and two similar door panels do not prove one door.

Repaired: the phone is last confirmed in the right hand at the end of the second shot and next seen at the start of the fourth; in between, its position is not seen. Confirm the action or agree how the third shot ends. Door: hinge side and handle match; viewing side and opening phase cannot be compared from these frames. Whether it is one door is not given; the director decides, so both joins stay open.

## Basis and gaps
The cards rest on one book, Mary Cybulski, Beyond Continuity, with its text read in full ([sources](references/sources.md)). It describes script supervision on a film set; carrying its forms over to Director shots and video models is our adaptation. Edit logs and post-production reports are left out. Voice recording technology, specialist lighting and prosthetic make-up are not covered: record the requirement and its owner, but do not answer for them.
