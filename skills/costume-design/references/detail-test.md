# Does one detail reference help?

This is a proposed pilot for the owner. It does not establish that more inputs improve an image. Use Director's Library and Shot Assets with a supported image edit model. Generate through the owner's connected ComfyUI window only. A paid model needs the owner's spending decision.

## Set up one comparison

1. Pick a base picture that already shows the intended wearer, viewpoint, pose and lighting. Pick one visible, testable target. For example, a cuff should have a narrow double stripe ending at the seam. Record its location and shape before generating. Reserve a close view of the correct detail for the evaluator in both conditions.
2. Keep the same base as image 1 for both runs. Use the same model, workflow, aspect, crop, output dimensions, number of candidates, and wording of the physical target. The base supplies the existing outfit and wearer. Leave its role on **Use the brief**. Do not select **Identity only** if the base must also preserve the jacket.
3. **A** uses only the base. **B** adds one clear detail as image 2 with **Fabric or pattern only**, **Garment only** or **Accessory only** under **Reference roles for the prompt assistant**. Keep the target area visible. Never displace the base to add a swatch.
4. Use **Write prompt** and inspect the editable text. Keep the A wording in B and add only the sentence assigning image 2. If the assistant rewrites other elements, restore the shared wording before comparing. The role control instructs the assistant when writing. It does not constrain the model directly.

Shared example for the cuff test

> Keep the person, dark jacket, pose, crop, background and light of image 1. Two narrow cream stripes follow the curved outer edge of the left cuff and end at its seam. The rest of the sleeve stays plain.

Additional sentence for B

> Use image 2 only for the weave, colour and spacing of the cuff stripes at their natural scale. Ignore the donor's hand, pose and setting.

## Observe

Start with a small balanced sample such as three candidates per condition. Alternate which condition goes first. Record the actual seeds from the candidates. Director normally samples new image seeds, so do not claim matched randomness. Keep every attempt, including failures. If the target cannot be seen in the base, choose another base before starting. If it disappears in the output, record that failure.

Hide condition labels and shuffle the outputs. Ask the observer to describe visible features without the prompt or expected answer. Compare the resulting descriptions against the prewritten criteria separately. Use present, contradicted, unknown or not applicable per field. Have the owner check disputed details at intended viewing size and at the same crop in both variants.

| Candidate | Seed | Target and placement | Face and build | Jacket cut | Pose and crop | Light | Extra detail or donor leakage | Unknowns |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

Reveal the labels after recording observations. Report correct detail counts over all candidates, unknowns and regressions separately. A cuff that improves while the face changes is a trade-off. Repeat at a second distance and with a different material before generalising. Test the first and last frame separately, then check whether the same feature stays on the correct side through the change of pose. Leave the final choice with the owner.
