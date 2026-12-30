import {readFile} from "node:fs/promises";
import assert from "node:assert/strict";
import test from "node:test";
import vm from "node:vm";

const src = await readFile(new URL("../web/takes.js", import.meta.url), "utf8");
const poll = src.slice(src.indexOf("const loops ="), src.indexOf("async function loopAction"));

test("An idle poll preserves unfinished checklists and a late poll cannot undo a new check", async () => {
  const renders = [];
  let reply;
  const {loops, refreshLoop} = vm.runInNewContext(poll + "\n({loops, refreshLoop})",
    {api: () => reply, paintLoop: key => renders.push(key)});
  reply = {ready: true, state: null};
  await refreshLoop("A");
  reply = {...reply};
  await refreshLoop("A");
  assert.deepEqual(renders, ["A"]);
  let finish;
  reply = new Promise(resolve => {finish = resolve;});
  const pending = refreshLoop("A");
  loops.A = {ready: true, state: {status: "running"}};
  finish({ready: false});
  await pending;
  assert.equal(loops.A.state.status, "running");
  reply = {ready: true, state: {status: "done"}};
  await refreshLoop("A");
  assert.deepEqual(renders, ["A","A"]);
});
