import {readFile} from "node:fs/promises";
import assert from "node:assert/strict";
import test from "node:test";
import vm from "node:vm";

const src = await readFile(new URL("../web/inspection.js", import.meta.url), "utf8");
const endpoints = vm.runInNewContext(src + "\nendpointTokens");
test("The pair uses only the first active endpoint of each role in opening to closing order", () => {
  const images = [{role:"last", token:"closing"}, {role:"ref", token:"detail"},
    {role:"first", token:"opening"}, {role:"first", token:"unused"}];
  assert.deepEqual([...endpoints("first_last", images)], ["opening", "closing"]);
  for (const kind of ["pictures", "first_audio", "first", "fixed"]) assert.equal(endpoints(kind, images), null);
  images[2].missing = true;
  assert.equal(endpoints("first_last", images), null);
});
