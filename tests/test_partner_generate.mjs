import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const source = await readFile(new URL("../web/generate.js", import.meta.url), "utf8");

function page() {
  const elements = {};
  const $ = id => elements[id] ??= { value: "", addEventListener() {}, close() {} };
  const requests = [];
  const context = {
    $, setInterval() {}, api: async () => ({jobs: [], client: {connected: true}}), toast() {},
    projectStorage: key => key, localStorage: {getItem() {}, setItem() {}},
    drafts: {bind() {}}, ask: async () => null,
    queueRequest: async (path, body) => { requests.push(body); return {queued: 1}; }
  };
  const dialog = vm.runInNewContext(source + "\n({gen, bindGenerationFields, validateGenerate, generateBody, queueGenerate, promptKey})", context);
  $("#gen-shot").value = "one";
  $("#gen-count").value = 8;
  $("#gen-prompt").value = "Match @video1 and @audio1.";
  $("#gen-duration").value = "6";
  const gen = dialog.gen;
  gen.base = "wf:video_seedance";
  gen.info = {kind: "pictures", family: "Seedance 2.6"};
  gen.clips = {video: {shot: "one", token: "video:turn.mp4"}, voice: {shot: "one", token: "soundtrack:line.wav"}};
  dialog.bindGenerationFields();
  return {...dialog, $, context, requests};
}

test("reference clips stay with the shot and mode, and stale tags block submission", () => {
  const {gen, $, validateGenerate, generateBody, promptKey} = page();
  const original = promptKey();
  assert.equal(validateGenerate(), true);
  assert.equal(generateBody().reference_video, "video:turn.mp4");
  $("#gen-shot").value = "two";
  assert.equal(generateBody().reference_voice, undefined);
  assert.equal(validateGenerate(), false);
  $("#gen-shot").value = "one";
  gen.base = "wf:video_seedance_first_last";
  gen.info.kind = "first_last";
  gen.images = [{role: "first", token: "a"}, {role: "last", token: "b"}];
  assert.notEqual(promptKey(), original);
  assert.equal(validateGenerate(), false);
  $("#gen-prompt").value = "Turn the key.";
  assert.equal(validateGenerate(), true);
  assert.equal(generateBody().reference_video, undefined);
  assert.equal(generateBody().images.last, "b");
});

test("cancel queues nothing and confirmation sends one paid take", async () => {
  const {context, requests, queueGenerate, generateBody} = page();
  await queueGenerate();
  assert.equal(requests.length, 0);
  context.ask = async () => ({});
  await queueGenerate();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].count, 1);
  assert.equal(requests[0].confirm_spend, true);
  assert.equal(generateBody().confirm_spend, undefined);
});
