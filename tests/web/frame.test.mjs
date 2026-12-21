// An epoch's frame (tools/compose/frame.mjs; docs/plans/lifelong-demo.md §5): taken only once the page is on that
// epoch as its newest, its fonts are loaded, nothing has been asked for two seconds, and two captures a second apart
// are equal.

import assert from "node:assert/strict";
import { test } from "node:test";

import { QUIET, ready } from "../../tools/compose/frame.mjs";

const look = (more = {}) => ({ status: "map at epoch 7 of 7", fonts: "loaded", quiet: QUIET, png: "a", ...more });

test("two settled looks with equal captures are ready", () => {
  assert.equal(ready(look(), look(), 7), true);
  assert.equal(ready(look(), look({ status: "map at epoch 7 of 7 · 1 sealed batch not yet in an epoch" }), 7), true);
});

test("the status must name the epoch as the map's and the newest", () => {
  const others = ["map at epoch 6 of 7", "map at epoch 7 of 70", "map at epoch 70 of 70", "no map yet · epoch 7", ""];
  for (const status of others) assert.equal(ready(look({ status }), look({ status }), 7), false, status);
  assert.equal(ready(look(), look({ status: "map at epoch 6 of 7" }), 7), false); // the second look counts too
});

test("fonts still loading, or a request within two seconds, is not ready", () => {
  assert.equal(ready(look({ fonts: "loading" }), look(), 7), false);
  assert.equal(ready(look(), look({ quiet: QUIET - 1 }), 7), false);
  assert.equal(ready(look({ quiet: 0 }), look(), 7), false); // in flight
});

test("captures that differ are not ready", () => {
  assert.equal(ready(look(), look({ png: "b" }), 7), false);
});
