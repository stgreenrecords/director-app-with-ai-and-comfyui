import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const source = await readFile(new URL("../web/drafts.js", import.meta.url), "utf8");

function page(project, storage, fetch) {
  const events = {};
  const context = {
    document: {
      querySelector: () => ({content: project}),
      addEventListener: (name, callback) => { events[name] = callback; }
    },
    localStorage: storage, performance, Blob, fetch, setTimeout, toast: assert.fail
  };
  const drafts = vm.runInNewContext(source + "\ndrafts", context);
  return {drafts, input(node, value) { node.value = value; events.input({target: node}); }};
}

function storage() {
  return {
    setItem(key, text) { this[key] = text; },
    getItem(key) { return this[key] ?? null; },
    removeItem(key) { delete this[key]; }
  };
}

test("every input writes immediately, with project scope, and older acknowledgements preserve newer edits", async () => {
  const writes = [];
  const {drafts, input} = page("A B", storage(), async (url, opts) => {
    assert.equal(url, "/api/drafts?project=A%20B");
    if (opts.method) {
      assert.equal(opts.headers["X-Director-Request"], "1");
      writes.push(JSON.parse(opts.body));
    }
    return {ok: true, json: async () => ({})};
  });
  await drafts.load();
  const field = {type: "textarea"};
  drafts.bind(field, "story", "script");
  input(field, "A");
  const clear = drafts.checkpoint([field]);
  input(field, "AB");
  clear();
  assert.deepEqual(writes.map(item => item.value), ["A", "AB"]);
  assert.ok(writes[1].stamp > writes[0].stamp);
  drafts.checkpoint([field])();
  assert.equal(writes[2].value, null);
  for (const type of ["file", "password", "hidden"]) {
    const node = {type};
    drafts.bind(node, "dialog", type);
    input(node, "not saved");
  }
  assert.equal(writes.length, 3);
});

test("reload during a large paste restores only the right project, shot and control", async () => {
  const local = storage();
  const first = page("A", local, () => new Promise(() => {}));
  const prompt = {type: "textarea"};
  const text = "Сценарий\n".repeat(15000);
  first.drafts.bind(prompt, "shot", 1, "prompt");
  first.input(prompt, text);
  const restored = {};
  const fetch = async (url, opts) => {
    if (opts.body) {
      const edit = JSON.parse(opts.body);
      restored[edit.name] = edit.value;
    }
    return {ok: true, json: async () => restored};
  };
  const other = page("B", local, fetch);
  await other.drafts.load();
  assert.equal(other.drafts.get("shot", 1, "prompt"), undefined);
  const second = page("A", local, fetch);
  await second.drafts.load();
  assert.equal(second.drafts.get("shot", 2, "prompt"), undefined);
  assert.equal(second.drafts.get("shot", 1, "prompt"), text);
  const third = page("A", storage(), fetch);
  await third.drafts.load();
  const node = {type: "textarea"};
  assert.equal(third.drafts.bind(node, "shot", 1, "prompt"), true);
  assert.equal(node.value, text);
});
