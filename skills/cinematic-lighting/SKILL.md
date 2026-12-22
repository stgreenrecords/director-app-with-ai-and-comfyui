---
name: cinematic-lighting
description: Answers where the light of a scene or shot comes from and what it does to faces and space. Use when planning a shot, before writing about light in an image or video prompt, or when light fails to match between angles or shots. Returns a lighting brief with source, direction, softness, falloff, contrast, face and eye readability, cues that must match across angles, and unknowns. It proposes and never approves; it generates nothing.
---

# Cinematic lighting

Produces one **lighting brief** per shot or scene: each line is something visible in the frame. It never approves an image, take or plan, never decides a story fact and starts no generation.

Landau gives textbook rules; Deakins analyses particular shoots, so his cases carry over only under the condition a card names.

## When it applies
- A plan does not say where the light comes from or what it does to faces.
- One place is seen from two sides or in several shots and the light must match.
- A frame or video prompt needs a sentence about light that the plan lacks.
- A source moved, a face was lost in shadow, a second shadow appeared or neighbouring angles disagree.

## Not this helper
Sequence tone and colour: visual-language. Which windows, lamps and surfaces exist: production-design. Positions and camera path: blocking-and-camera. What the viewer waits for or does not see: suspense-direction, horror-direction. Prompt text: still-prompt-composition, video-prompting.

## How to work
1. Separate what the director decided about light from what is proposed or missing. Take the plan, neighbouring shots and place references. Do not invent a lamp or window; a missing place, layout or reverse angle is an unknown.
2. Name one main source and its cause (CL1).
3. Set the key: side, height, softness, falloff (CL2–CL4).
4. State both contrasts and the brightest spot (CL5, CL6).
5. Decide how face and eyes read, and when a hidden face opens (CL7, CL8). The reveal moment is given to you.
6. Apply by scene type: night (CL11), overcast (CL12), window (CL13), movement (CL14), source in frame (CL15). Then background, separation, shadows, colour temperature, haze (CL10, CL16–CL19).
7. List what stays and what may change across angles and neighbouring shots (CL9).
8. Show disagreements with the cost of each and recommend one. Name any conflict with an approved rule or shot; change neither silently.
9. If the brief is tangled, rebuild it from one source (CL20).
10. Return one brief and stop.

Use only relevant [cards](references/decisions.md).

## What to return
- **Source:** object, place in the set, cause, where it is seen.
- **Key:** lit cheek, height to the eyes, softness and shadow edge, who is darker.
- **Contrast:** shadow side to lit side, background to face, brightest spot.
- **Face and eyes:** readable, half silhouette or silhouette; eye sockets; catchlight.
- **Space:** background, foreground, separation, shadows, haze, temperature.
- **Continuity:** fixed cues and legitimate changes.
- **Options** where sources differ, with one recommendation.
- **Unknown:** missing inputs and what the books cannot settle.

Mark each line decided by the director / proposed / not given, with card IDs. Whether a video model holds the light is not answered.

## A bad answer and its repair
Asked: light for a person waiting in an ordinary kitchen.

Bad: Moody cinematic low key, dramatic shadows. Same on the reverse. Add a window on the far wall. Approved.

Wrong: no source, side or height; low key read as darkness; an invented window; unknowns hidden; approval given.

Repaired: Proposed. Source: the lamp above the table, seen in the wide shot. Lit cheek toward the lamp side, source above eye level; move it slightly forward so the eyes read. Background darker than the face. On the reverse the lamp stays put and the same cheek is lit; only what is behind the person changes. Unknown: any daylight, and the lamp's warmth.

## Basis and gaps
The cards rest on a full text reading of Landau, *Lighting for Cinematography*, and Deakins, *Reflections: On Cinematography*. The available copy of Landau has no photographs or diagrams, so its setups are known from text and captions only. Deakins' illustrated pages were viewed separately; what they show is our observation. Brown, a third source, is deferred: the available file is incomplete. Stops and exposure calculation stay out of the brief; grading and painting-in are not covered. See [sources](references/sources.md).
