import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const source = await readFile(new URL("../web/story.js", import.meta.url), "utf8");
const {storySeconds, trailerTimingText, trailerLinksText, readingStops} = vm.runInNewContext(
  source + "\n({storySeconds, trailerTimingText, trailerLinksText, readingStops})", {state: {}, window: {addEventListener() {}}});

test("Edit plan traces nonempty source lines and distinguishes missing shots from a stale script", () => {
  const render = vm.runInNewContext(source + "\ncutLinksText", {state: {}, window: {addEventListener() {}}});
  const text = render({rows:[{id:"V1", first:2,last:2,view:"Latch",shots:[3]},
    {id:"V2",first:2,last:2,view:"Release",shots:[]}],missing:["V2"], unknown:[],unmarked:[],merged:[],reordered:[]},
    "The door.\n\nIt clicks.");
  assert.match(text, /Unlinked views · V2/);
  assert.equal(text.match(/It clicks/g).length, 1);
  assert.match(text, /Latch → 3/);
  assert.doesNotMatch(text, /The door/);
  assert.match(render({stale:true}), /changed/);
});

test("Independent stops use defaults or distinct in-range shot numbers", () => {
  assert.equal(readingStops(" ", 7), null);
  assert.deepEqual([...readingStops("7, 2 4", 7)], [2, 4, 7]);
  for (const bad of ["0", "1.5", "8", "4 4", "1, foo"]) assert.throws(() => readingStops(bad, 7));
});

test("Independent results keep viewer evidence separate from the intended change", () => {
  const el = (tag, cls, text) => ({
    tag, cls, text, children: [],
    append(...nodes) { this.children.push(...nodes); },
    setAttribute() {},
  });
  const draw = vm.runInNewContext(source + "\nindependentReadings",
    {state: {}, el, window: {addEventListener() {}}});
  const card = el("section");
  draw(card, {automatic: true, independent: {removed: [4], checks: [
    {stop: 3, shot: 1, status: "missing", observed: "A lock", reason: "Test a return",
    before: {stop: 2, status: "supported", inference: "Previously visible", expects: "A key", difference: "Then"},
    screen_changed: true, goal_changed: true,
    inference: "Door closed", unresolved: "Locked?", expects: "A knock", contamination: "A label",
    intended: "No escape", difference: "Bolt hidden", suggestion: "Show bolt", evidence: [{shot: 1, quote: "<lock>"}]}]}});
  const box = card.children.find(n => n.tag === "details");
  assert.equal(card.children.find(n => n.tag === "input").placeholder, "Automatic selection");
  assert.match(JSON.stringify(card), /Recheck the same shots/);
  assert.match(JSON.stringify(card), /no match in this check: 4/);
  assert.equal(box.open, true);
  const raw = JSON.stringify(box);
  for (const word of ["<lock>", "Door closed", "A label", "No escape", "Bolt hidden", "Show bolt", "Compare at shot 1",
    "Visible support → Missing cue", "Test a return", "Previously visible", "purpose of this shot changed"]) {
    assert.ok(raw.includes(word), word);
  }
  const optIn = el("section");
  draw(optIn, {});
  assert.ok(optIn.children.some(n => n.text?.includes("Leave this blank")));
});

test("Edit totals preserve short inserts and missing durations stay visible", () => {
  assert.equal(storySeconds(.1 + .2), .3);
  assert.equal(trailerTimingText(null), "");
  assert.equal(trailerTimingText({missing: []}), "");
  const text = trailerTimingText({missing: [6], shortest: {first: 1, last: 5, seconds: 2.25},
    longest: {first: 7, last: 11, seconds: 10}});
  for (const part of ["6", "partial", "1–5", "2.25 s", "7–11", "10 s"]) assert.ok(text.includes(part));
});

test("The label display preserves returns, unassigned blocks and unknown references", () => {
  assert.equal(trailerLinksText({}), "");
  const text = trailerLinksText({rows: {B1: [1, 3], B2: []}, unknown: ["B9"], unmarked: [4]});
  for (const part of ["B1 → 1, 3", "B2 → —", "B9", "4"]) assert.ok(text.includes(part));
});
