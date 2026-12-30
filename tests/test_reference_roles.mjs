import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const source = await readFile(new URL("../web/studio.js", import.meta.url), "utf8");
function el(tag, cls, text) {
  return {tag, cls, text, children: [],
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute() {}};
}
const picker = vm.runInNewContext(source.slice(source.indexOf("function imageReferences("),
  source.indexOf("function imageEngine(")) + "\nimageReferences", { el, thumbUrl: t => t });

test("A detail role follows its file across moves and clears on removal or reset", () => {
  const refs = picker(10, ["face", "jacket", "swatch"]);
  const panel = () => refs.element.children[2];
  const strip = () => refs.element.children[1];
  function choose(index, role) {
    const select = panel().children[index + 2].children[1];
    select.value = role;
    select.onchange();
  }
  choose(2, "fabric");
  strip().children[2].children[1].children[0].onclick();
  assert.deepEqual([...refs.value()], ["face", "swatch", "jacket"]);
  assert.deepEqual({...refs.assignments()}, {swatch: "fabric"});
  assert.equal(panel().children[3].children[1].value, "fabric");
  strip().children[1].children[1].children[2].onclick();
  assert.deepEqual({...refs.assignments()}, {});
  choose(1, "costume");
  refs.element.children[0].children[2].onclick();
  assert.deepEqual({...refs.assignments()}, {});
  assert.deepEqual([...refs.value()], ["face", "jacket", "swatch"]);
});

test("An empty picker and a location have no wardrobe controls", () => {
  let allowed = true;
  const refs = picker(10, [], null, () => {}, new Map(), () => allowed);
  assert.equal(refs.element.children.length, 2);
  refs.suggest(["coat"]);
  assert.equal(refs.element.children.length, 3);
  allowed = false;
  refs.suggest(["room"]);
  assert.equal(refs.element.children.length, 2);
  assert.deepEqual({...refs.assignments()}, {});
});
