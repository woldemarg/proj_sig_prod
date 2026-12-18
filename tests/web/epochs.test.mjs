// A corpus's epochs on the page (web/epochs.mjs; 07 §9, plan demo-l4-l2 L2.3): the epoch the map is on, and each
// epoch of the strip with its batch and its run.

import assert from "node:assert/strict";
import { test } from "node:test";

import { epochLine, lagging, onEpoch, showEpochs, showTypes, stripped } from "../../web/epochs.mjs";

const run = (status, served = false) => ({ run_id: "r", status, finished_at: null, served });
const batch = (seq, added, retired = 0) => ({ batch_seq: seq, sealed_at: "t", chunks_added: added, chunks_retired: retired });
const epoch = (n, more = {}) => ({
  epoch: n,
  cause: "batch",
  published_at: "2026-12-16T10:07:30.5Z",
  through_batch_seq: n,
  batch: batch(n, 10),
  run: null,
  ...more,
});

test("the map is on the epoch of its served run, of the newest", () => {
  const items = [epoch(9), epoch(8, { run: run("running") }), epoch(7, { run: run("succeeded", true) })];
  assert.equal(onEpoch(items, "served"), "map at epoch 7 of 9");
  assert.equal(onEpoch([epoch(3, { run: run("succeeded", true) })], "served"), "map at epoch 3 of 3");
  assert.equal(onEpoch([epoch(0, { run: run("succeeded", true) })], "served"), "map at epoch 0 of 0"); // epoch 0 counts
});

test("a map whose epoch is past the strip, no map, and no epoch say so", () => {
  assert.equal(onEpoch([epoch(9), epoch(8)], "served"), "map at an epoch before 8, of 9");
  assert.equal(onEpoch([epoch(9), epoch(8, { run: run("running") })], "no_run"), "no map yet · epoch 9");
  assert.equal(onEpoch([epoch(9)], "no_layout"), "no map yet · epoch 9");
  assert.equal(onEpoch([], "no_run"), "no epoch yet");
  assert.equal(onEpoch([], "served"), "no epoch yet");
});

test("the sealed batches not yet in an epoch are said only when there are some", () => {
  assert.equal(lagging(0), "");
  assert.equal(lagging(null), "");
  assert.equal(lagging(1), " · 1 sealed batch not yet in an epoch");
  assert.equal(lagging(3), " · 3 sealed batches not yet in an epoch");
});

test("a pruned map draws nothing, so it is said, even on its own epoch", () => {
  const items = [epoch(9), epoch(8, { run: run("succeeded", true) })];
  assert.equal(onEpoch(items, "pruned"), "map pruned · epoch 9");
});

test("the corpus's line is the map's epoch and the lag", () => {
  const items = [epoch(9), epoch(8)];
  assert.equal(epochLine(items, { map_state: "served", lag: 2 }), "map at an epoch before 8, of 9 · 2 sealed batches not yet in an epoch");
  assert.equal(epochLine(items, { map_state: "no_layout", lag: null }), "no map yet · epoch 9");
});

test("an epoch shows its batch's chunks, or its cause, and its time", () => {
  const one = stripped(epoch(4));
  assert.equal(one.epoch, "epoch 4");
  assert.equal(one.when, "2026-12-16 10:07");
  assert.equal(one.batch, "batch 4 · +10 chunks");
  assert.equal(stripped(epoch(4, { batch: batch(4, 1) })).batch, "batch 4 · +1 chunk");
  assert.equal(stripped(epoch(4, { batch: batch(4, 0, 3) })).batch, "batch 4 · +0 chunks, −3");
  assert.equal(stripped(epoch(5, { cause: "consolidation", batch: null })).batch, "consolidation");
});

test("an epoch's run: on the map, running, failed, or none", () => {
  assert.deepEqual(stripped(epoch(1, { run: run("succeeded", true) })).run, { text: "run on the map", tone: "ok" });
  assert.deepEqual(stripped(epoch(1, { run: run("succeeded") })).run, { text: "run succeeded", tone: "quiet" });
  assert.deepEqual(stripped(epoch(1, { run: run("running") })).run, { text: "run running", tone: "busy" });
  assert.deepEqual(stripped(epoch(1, { run: run("superseded") })).run, { text: "run superseded", tone: "quiet" });
  assert.deepEqual(stripped(epoch(1, { run: run("failed") })).run, { text: "run failed", tone: "warn" });
  assert.deepEqual(stripped(epoch(1)).run, { text: "no run", tone: "quiet" });
  const served = epoch(1, { run: run("succeeded", true) });
  assert.deepEqual(stripped(served, "pruned").run, { text: "run pruned", tone: "warn" }); // as the line says
  assert.deepEqual(stripped(served, "served").run, { text: "run on the map", tone: "ok" });
});

test("the strip shows each epoch as text, the served run as the status says, and the types as labels", () => {
  const element = (tag) => ({
    tag,
    children: [],
    append(...c) {
      this.children.push(...c);
    },
    replaceChildren(...c) {
      this.children = c;
    },
  });
  globalThis.document = { createElement: element }; // the least of a document the strip needs
  const list = element("ol");
  const items = [epoch(2, { run: run("succeeded", true) }), epoch(1, { cause: "consolidation", batch: null })];
  showEpochs(list, items, "pruned");
  const [two, one] = list.children.map((li) => li.children);
  assert.deepEqual(two[0].children.map((c) => c.textContent), ["epoch 2", "2026-12-16 10:07"]);
  assert.deepEqual([two[1].textContent, two[2].textContent, two[2].className], ["batch 2 · +10 chunks", "run pruned", "state warn"]);
  assert.deepEqual([one[1].textContent, one[2].textContent], ["consolidation", "no run"]);
  const box = element("span");
  showTypes(box, ["<b>person</b>", "place"]);
  assert.deepEqual(box.children.map((c) => [c.textContent, c.className]), [["<b>person</b>", "type"], ["place", "type"]]);
  delete globalThis.document;
});
