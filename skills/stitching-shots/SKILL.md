---
name: stitching-shots
description: Sub-skill of planning-script. Check that neighbouring shots will cut together before any of them is made - classify every join between two shots into a cutting pattern, check what the pattern needs at the last moment of one shot and the first moment of the next, and say what to change. Mandatory whenever a shot split is proposed or challenged, and whenever a prompt is written for a shot or for its first or last frame, with the previous and the following shot in view.
---

# Stitching shots

A film planned as separate shots only works if each shot can be cut to its neighbours. Here every shot is made on its own, so a join cannot be rescued by shooting more; it has to be right on paper. This skill checks every join **before** the shots exist, and again each time a prompt is written.

The practice is distilled, in our own words, from three books: Edward Dmytryk, *On Film Editing* (seven rules of cutting, the invisible cut, cutting on movement, looks and reactions, what must be shot); Walter Murch, *In the Blink of an Eye* (why cuts work, the six ranked criteria, where a shot ends); and Michael Ondaatje, *The Conversations* (Murch on carrying the eye, joins between scenes, sound across cuts, restructuring). Name the author and the idea behind every point. Do not quote the books. Sections marked **adaptation** are ours, for footage generated shot by shot.

## When it runs

1. **With every shot split**, proposed or challenged: every pair of neighbouring shots, in order.
2. **With every prompt** written for a shot, and for its first or last frame: the join in from the previous shot and the join out to the next.

It is part of `planning-script`, not a separate optional pass. A split without join verdicts is not finished.

## What makes a cut work

- **A shot is one thought; the cut is the blink that ends it** (Murch). A shot should end where its thought has landed and the wish to see the next thing is highest: not before, not after it has gone stale.
- **A cut needs a reason** (Dmytryk, rule 1): the next shot shows something the viewer now needs, better than staying would. "It had run long enough" is not a reason.
- **The change must be decisive or invisible, never in between** (Murch; Dmytryk). Two neighbouring views of the same subject must differ clearly in size, in angle or in who is in frame. A slightly tighter or slightly shifted repeat is the classic jump.
- **The eye is carried** (Murch). Know where the viewer is looking at the last frame, and which way that point is moving; put the next shot's point of interest there, unless a jolt is wanted.
- **Six things a cut should satisfy, in this order of importance** (Murch): the emotion of the moment; the story moving forward; rhythm; eye-trace; the flat grammar of the screen (who is on which side, the line between two people); the real space. If something must be given up, give it up from the bottom. Emotion outweighs the rest together, and getting the top three right hides small faults in the bottom three; never the other way round.
- **Substance first** (Dmytryk, rule 7): a join between two shots that have no job in the story cannot be fixed by technique. Check purpose (the parent skill) before joins.

## Method

For each pair of neighbours A then B:

1. **State the two moments.** A's last moment and B's first moment: who is where in frame, facing and moving which way, doing what; light, weather, wardrobe, props, injuries; what is heard. If the split does not say, that is already a finding: the shots cannot be made to match.
2. **Name the pattern** from [patterns](references/patterns.md): which kind of join this is, or should be. The text usually tells you (the cues are listed with each pattern). If no pattern fits, the cut has no mechanism.
3. **Check the pattern's requirements** and the general ones in [checks](references/checks.md): reason, decisive change, eye, direction and side of screen, continuity of facts, movement, sound, live action at both ends.
4. **Apply the adaptation rules** in [generated footage](references/generated-footage.md): which joins need a shared frame, which need spare action, which patterns are risky to generate.
5. **Give the verdict:**
   - **ok**: joins as written.
   - **risk**: will probably show unless something is specified; say exactly what to add to which shot.
   - **conflict**: the two shots contradict each other or break the pattern; one of them has to change. Say which, and how.

Then look at runs of joins: the same pattern or the same set-up repeated, a tempo that does not fit the material, a sequence whose way in and way out disagree.

## Output

For a split: one entry per pair with `from`, `to`, `kind` (the pattern), `status` and `note` (what matches, what changes, and the exact edit to which shot). Raise the joins that matter as points with both shot numbers. When proposing a split, give each shot its `framing` and its `join` to the next shot, and write the action so the first and last state are explicit.

For a prompt: make the first described moment continue from the previous shot's last moment and the last described moment leave what the next shot starts from. In the notes write `Join in:` and `Join out:` lines naming the pattern, what matches and what changes. A conflict between neighbours goes to the director as a question; do not hide it by quietly changing either shot.

## Rules

- The director decides. A join that is "wrong" on purpose (a collision, a jump, a broken line) is legitimate when it serves the feeling: ask whether it is intended, then record it as intended.
- Cut for value, not for match (Dmytryk, rule 6): the join belongs where the drama needs it. Solve the match around it; never move the cut to a dramatically wrong place because that is where things line up.
- Fix upstream first (Murch's "referred pain"): a join that fails may be failing because of what the viewer was not given earlier.
- Fewer cuts that do the job beat more (Murch). Where two shots carry one thought and nothing changes between them, propose one shot.

Worked cases, including a full join table for a trailer split, are in [examples](references/examples.md).
