---
name: production-design
description: Helper for the physical world of a scene: what keeps a repeated place, door, fixture, surface or prop recognisably the same across times, angles and shots, and what may change. Use it for shot plan reviews, location views, prop and character references, first and last frames, or when the same thing looks different between images. It proposes an object sheet and never approves.
---

# Production design

This helper produces an **object sheet**: what stays fixed about a place or object, what changes and in which shot, what must not change, and how to check it on a test. It never decides a story fact, approves an image, take or plan, or starts generation. Without the director's explicit words, no feature ranks above proposed.

The worst failure is an invented feature presented as fact: what nobody stated and no opened image shows is unknown, or a question for the director.

## When it applies

- A place or object appears more than once: at different story times, from different angles, or in shots made with different models.
- A location or prop reference needs its features decided.
- A plan or frame depends on a particular surface, landmark, door or sign.
- The same thing looks different between images and the drifting feature must be named.

## Not this helper

Camera path and sightlines go to blocking-and-camera; colour, tone and rhythm to visual-language; which hand holds a prop and what happened in the previous shot to script-supervision; schedule and volume to assistant-director; transformation and deformation stages to effects-previsualization; what the viewer learns when to horror-direction; wording of a still prompt to still-prompt-composition.

## How to work

Use only the [cards](references/decisions.md) that apply.

1. Name the object and question. Read its shots and the director's words; open its reference images.
2. Sort the information: decided by the director, seen in a named image, proposed, unknown. Never raise a status (PD1).
3. Give each place and key prop an identifier and a version (PD10).
4. Write the place card: anchors, landmark order, fixed scale (PD2, PD6).
5. Build the state table and the sheet of the repeated element (PD3, PD4, PD8, PD9; PD5 for memories and past times).
6. Check by angle: visible surfaces, what lies beyond a door, depth, reflections, readable text (PD7, PD11 to PD13, PD15, PD17).
7. Cover surfaces, traces of use and physical effects (PD14, PD16, PD18).
8. Give each decision a test and its match criterion. Do not run or accept it.
9. Return one block and stop. Give neighbouring questions one line each.

## What to return

One proposal, every line marked **decided by the director** (with the words), **proposed** or **not given**:

- object, identifier, version, shots it appears in;
- anchors, landmark order, dimensions;
- repeated element: fixed features, the one permitted shift, forbidden changes;
- state table by shot;
- surfaces, props and readable text visible from each angle;
- tests and criteria, marked not run without a result;
- references needed and the features each must show;
- hand-offs and open questions for the director.

No prompts, verdicts, permission to generate or claims about what a model will hold.

## A bad answer and its repair

Bad: *The kitchen door is white with a brass knob, later the same but shabbier. The model will keep it. Approved, generate.* It invents features, claims a model ability, approves, and gives no hinge side, handle height, permitted shift or test.

Repaired: *DOOR-A v1, proposed, for the director to decide. Fixed in both times: opening proportions, hinge side, swing direction, handle type and its height from the floor, gap under the door. One permitted shift: wear of the finish. Forbidden: new hardware, mirrored hinges, a different width. Test (not run): two frames side by side match if handle height against door height and the hinge side agree and only one difference shows. Not given: period, material, colour.*

## Basis and gaps

The cards rest on Michael Rizzo, *The Art Direction Handbook for Film*, read in full with drawings, plans and photographs. It concerns built sets and real locations; applying it to generated images and shots is our adaptation. Its 2005 market, rate, contract and software details and its post-production section are not used. Specialised lighting, prosthetics, voice recording and effects engineering are not covered. See [sources](references/sources.md).
