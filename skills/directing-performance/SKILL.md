---
name: directing-performance
description: Turns a line, a reaction or a silent shift of gaze into playable, checkable direction - what the character wants and from whom, which cue they hear or see, and what then changes. Use for planning a performed shot or scene, before a video prompt with a line or reaction, or to correct the acting in a reviewed take. It proposes and never approves.
---

# Directing performance

For a live or generated performer, this helper answers what the character does, toward whom and in response to what, so that it can be played or prompted and then checked. It returns one proposal. It never approves a plan or a take, never decides a story fact and never starts generation.

## When it applies
- A shot or scene has a line, a reaction to a voice or sound, a silent shift of gaze, or physical business with a partner.
- A video prompt has to describe behaviour that can be observed instead of naming an emotion.
- A take has a specific acting problem: the reaction comes before its cue, the character plays a state, the speech ignores what was heard, a pause has no cause.

## Not this helper
Positions, camera and occlusion belong to blocking-and-camera. How a line sounds (tempo, breath, stress, distance, silence) belongs to voice-direction. Props and carry-over between shots belong to script-supervision. What the viewer knows and fears belongs to horror-direction. Stages of a transformation belong to effects-previsualization.

## How to work
The cards are in [references/decisions.md](references/decisions.md); use only those that bear on the question.
1. Separate the required event, what the material confirms and what you assume. Note the exact lines, who speaks them, and what the character knows before and at the cue (DP6). If a line, cue or gaze target is missing, give what you can and name the gap. For a take, require a concrete observation with a frame or time reference; without one, ask for it.
2. Start from the activity already under way. Give one objective: the person addressed, what is wanted from them, and the response that shows success (DP1). Keep one through-objective (DP7).
3. Build the chain cue, response, change. For a silent reaction: first focus of attention, cue, new focus. Nothing starts before the cue (DP3, DP5).
4. Replace the emotion word with action: what stops, where the eyes go, what the hand does. If the obvious reading gives away a turn early, try an opposing action (DP4).
5. Vary one thing per trial, e.g. move the partner's pause and check that the answer moves with it (DP2). Hold marks, contact points and cues fixed (DP8).
6. For a generated performer, write the start state, the order of observable events, the line or the condition for answering, the required change and the sign to look for. This mapping is our adaptation. The prompt author checks with video-prompting whether the chosen model supports sound, speech and timing.
7. Return one note and stop. Pass questions of position, visibility or props to their owners.

## What to return
Mark every line decided by the director (only on an explicit decision), proposed or not given:
- required event, and what the character knows and is doing at the start;
- objective, person addressed, sign of success;
- cue, response, change, with fixed points;
- one variable for a comparison trial and what should change with it;
- what must be seen and heard in a take, and in what order;
- two or three lines of behaviour ready for a video prompt;
- open dependencies and who owns each.

## A bad answer and its repair
Bad: She grows more and more anxious and freezes in terror as she senses someone behind her. There is no cue she can perceive and nothing observable to do.

Repaired (proposed): She is drying a cup, eyes on it. A floorboard creaks behind her. Only after the creak do her hands stop; then her eyes move to the doorway and stay there. If someone already stands behind her, that is information for the viewer; her reaction needs a cue she can hear or see.

## Basis and gaps
The cards rest on Judith Weston, Directing Actors, text read in full, diagrams and tables viewed separately; a few unreadable advertising pages at the end carry no card. The book is about live actors; everything about prompts and models is our adaptation. These cards do not cover voice recording, specialist lighting or prosthetics: record such questions instead of answering from general opinion. See [sources](references/sources.md).
