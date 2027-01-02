// The start view (web/start.mjs; 07 §9, PL-101): a corpus's row, the demonstrations' cards and the id suggested for
// one's corpus, when a load is retried, what a refusal shows, and a load's progress.

import assert from "node:assert/strict";
import { test } from "node:test";

import { demoId, progress, refusal, row, showDemos } from "../../web/start.mjs";
import { all, element, page } from "./dom.mjs";

const corpus = (id, batch = null, epoch = null) => ({
  corpus_id: id,
  title: `Title ${id}`,
  last_sealed_batch: batch,
  last_epoch: epoch,
});
const load = (status, documents, result = null) => ({
  declared_documents: 10,
  documents,
  job: { job_id: "job-1", status, result },
});

test("the id suggested for a demonstration's corpus is its card's, or the first after it that no corpus has", () => {
  assert.equal(demoId([], "demo"), "demo");
  assert.equal(demoId(["other"], "demo"), "demo");
  assert.equal(demoId(["demo-2", "demo"], "demo"), "demo-3");
});

test("a demonstration's card says what it shows and loads it, and one that cannot be loaded says why", () => {
  page();
  const card = { title: "A set", about: "Two <b>texts</b>.", documents: 2, source: "jsonl" };
  const demos = [
    { name: "set", unavailable: null, card },
    { name: "live", unavailable: null, card: { ...card, title: "Live", documents: 1, source: "articles" } },
    { name: "absent", unavailable: "its source is not here", card },
    { name: "garbled", unavailable: "demo.json: no JSON", card: null },
  ];
  const [list, loaded] = [element("ul"), []];
  showDemos(list, demos, (demo) => loaded.push(demo.name));
  assert.deepEqual(
    list.children.map((li) => li.children.map((one) => one.textContent)),
    [
      ["A set", "Two <b>texts</b>.", "2 documents", "Load"], // as text, no markup of it
      ["Live", "Two <b>texts</b>.", "1 document · live, from the network", "Load"],
      ["A set", "Two <b>texts</b>.", "2 documents", "Not available: its source is not here"],
      ["garbled", "Not available: demo.json: no JSON"],
    ],
  );
  const buttons = all(list, (one) => one.tag === "button");
  assert.deepEqual(buttons.map((one) => one.ariaLabel), ["Load A set", "Load Live"]);
  buttons[1].onclick();
  assert.deepEqual(loaded, ["live"]);
});

test("a running load counts its documents whose processing has ended against those declared, and its failed", () => {
  const now = progress(load("running", { registered: 1, processing: 2, ready: 3, failed: 1 }));
  const text = "load running · 4 of 10 documents, 1 failed";
  const parts = [["load running · 4 of 10 documents", "busy"], [", 1 failed", "bad"]];
  assert.deepEqual(now, { value: 4, max: 10, text, parts, tone: "busy", retry: null });
  assert.equal(progress(load("queued", {})).value, 0);
});

test("a finished load reads as complete, what it skipped counted", () => {
  const done = progress(load("succeeded", { ready: 7, failed: 1 }, { documents: 8, skipped: 2, batches: [1] }));
  assert.deepEqual(done, {
    value: 10,
    max: 10,
    text: "load succeeded · 8 documents, 1 failed, 2 skipped",
    parts: [["load succeeded · 8 documents", "ok"], [", 1 failed", "bad"], [", 2 skipped", "quiet"]],
    tone: "ok",
    retry: null,
  });
  const one = progress(load("succeeded", { ready: 1 }, { documents: 1, skipped: 9, batches: [1] }));
  assert.equal(one.text, "load succeeded · 1 document, 9 skipped");
  const none = progress(load("succeeded", { ready: 1 }, { documents: 1, skipped: 0, batches: [1] }));
  assert.deepEqual(none.parts.at(-1), [", 0 skipped", "ok"]); // none skipped keeps the load's tone
});

test("only a load whose job died offers its retry", () => {
  assert.equal(progress(load("dead", { ready: 2 })).retry, "job-1");
  assert.equal(progress(load("dead", { ready: 2 })).tone, "bad");
  for (const status of ["queued", "running", "succeeded", "failed", "cancelled"]) {
    const result = status === "succeeded" ? { documents: 0, skipped: 10, batches: [] } : null;
    assert.equal(progress(load(status, {}, result)).retry, null, status);
  }
});

test("a corpus's row holds its record, its map's state as coloured text and its newest load", () => {
  const files = { total: 12, total_bytes: 3 * 1024 * 1024 };
  const served = row(corpus("c", 7, 6), load("running", { ready: 1 }), { map_state: "served" }, files);
  assert.deepEqual(
    { ...served, load: served.load.text },
    {
      id: "c",
      title: "Title c",
      documents: 12,
      size: "3.0 MB",
      batch: 7,
      epoch: 6,
      map: { text: "map served", tone: "ok" },
      load: "load running · 1 of 10 documents",
    },
  );
  const empty = row(corpus("c"), undefined, { map_state: "no_run" });
  const quiet = { text: "no map yet", tone: "quiet" };
  assert.deepEqual([empty.batch, empty.epoch, empty.map, empty.load], ["none", "none", quiet, null]);
  const laying = row(corpus("c"), { job: null }, { map_state: "no_layout" });
  assert.deepEqual([laying.map, laying.load], [{ text: "map in layout", tone: "busy" }, null]);
  assert.deepEqual(row(corpus("c"), undefined, { map_state: "pruned" }).map, { text: "map pruned", tone: "warn" });
  assert.deepEqual(row(corpus("c"), undefined, null).map, { text: "map unknown", tone: "quiet" });
  assert.equal(row({ ...corpus("c"), title: "" }, undefined, null).title, "c");
  const unread = row(corpus("c"), undefined, null, null); // the documents could not be read
  assert.deepEqual([unread.documents, unread.size], ["—", "—"]);
});

test("a refusal shows the service's code and reason", () => {
  const error = { status: 403, code: "forbidden", message: "this operation needs the role admin" };
  assert.equal(refusal(error), "forbidden: this operation needs the role admin");
  assert.equal(refusal({ message: "Failed to fetch" }), "error: Failed to fetch");
});
