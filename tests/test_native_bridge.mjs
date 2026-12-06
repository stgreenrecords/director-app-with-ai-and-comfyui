import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const source = name => readFile(new URL(`../bridge/web/${name}`, import.meta.url), "utf8");
const helperSource = await source("native_queue.js");
const {queueThroughClient} = await import("data:text/javascript;base64," + Buffer.from(helperSource).toString("base64"));
const request = {job_id: "job", client_id: "original-tab", claim: "fixture-claim",
  output: {"14": {class_type: "SaveVideo", inputs: {}}}, workflow: {nodes: []}};

test("native queue uses one Run and restores hooks after acceptance or failure", async () => {
  for (const scenario of ["success", "accepted-then-ui-error", "rejected"]) {
    let runs = 0, submissions = 0;
    const build = async () => ({original: true});
    const queue = async (position, data) => {
      submissions++;
      assert.deepEqual(data, {output: request.output, workflow: request.workflow});
      if (scenario === "rejected") throw new Error("validation failed");
      return {prompt_id: "fixture", number: 7};
    };
    const api = {queuePrompt: queue};
    const app = {graphToPrompt: build, async queuePrompt(position) {
      runs++;
      await api.queuePrompt(position, await app.graphToPrompt());
      if (scenario === "accepted-then-ui-error") throw new Error("UI failed after accepting");
    }};
    if (scenario === "rejected") await assert.rejects(() => queueThroughClient(app, api, request), /validation failed/);
    else assert.deepEqual(await queueThroughClient(app, api, request), {prompt_id: "fixture", number: 7});
    assert.equal(runs, 1);
    assert.equal(submissions, 1);
    assert.equal(app.graphToPrompt, build);
    assert.equal(api.queuePrompt, queue);
  }
});

test("a fresh bridge tab replays the saved receipt without repeating native submission", async () => {
  const contents = (await source("director_bridge.js"))
    .replace(/^import .*;$/gm, "")
    .replace("import.meta.url", "'http://127.0.0.1:8188/extensions/fixture/director_bridge.js'");
  const local = new Map(), posts = [];
  let submissions = 0;
  const storage = {
    get length() { return local.size; },
    key: index => [...local.keys()][index],
    getItem: key => local.get(key),
    setItem: (key, value) => local.set(key, value),
    removeItem: key => local.delete(key),
  };
  async function tab(clientId, dropReceipt) {
    let setup;
    const context = {
      app: {registerExtension(extension) { setup = extension.setup; }},
      api: {clientId, addEventListener() {}}, localStorage: storage, URL, window: {},
      setInterval() {}, async queueThroughClient() { submissions++; return {prompt_id: "fixture"}; },
      async fetch(url, options) {
        if (typeof url !== "string") return {json: async () => ({director: "http://127.0.0.1:8777", pairing: "test-pairing"})};
        const action = url.split("/").pop();
        const body = JSON.parse(options.body);
        assert.equal(options.headers["X-Director-Bridge"], "test-pairing");
        posts.push({action, body});
        if (action === "receipt" && dropReceipt) throw new Error("transport lost");
        return {ok: true, json: async () => action === "heartbeat" ? {client_id: clientId}
          : action === "claim" && dropReceipt ? {request} : {request: null}};
      }
    };
    await vm.runInNewContext(`(async () => { ${contents} })()`, context);
    await setup();
  }
  await tab("original-tab", true);
  assert.equal(submissions, 1);
  assert.equal(local.size, 1);
  await tab("replacement-tab", false);
  assert.equal(submissions, 1);
  assert.equal(local.size, 0);
  const receipts = posts.filter(p => p.action === "receipt");
  assert.equal(receipts.length, 2);
  assert.deepEqual(receipts[0].body, receipts[1].body);
  assert.equal(receipts[1].body.client_id, "original-tab");
});
