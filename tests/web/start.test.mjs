// The start view (web/start.mjs; 07 §9, PL-101): a corpus's row, when the demonstration is offered and a load
// retried, what a refusal shows, a load's progress, and the demonstration's titles file.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { DEMO, offered, progress, refusal, row, titles } from "../../web/start.mjs";

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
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

test("a titles file is one title a line, blank lines and either line ending left out", () => {
  assert.deepEqual(titles("Alpha one\r\nBeta  \n\n  Gamma\r\n"), ["Alpha one", "Beta", "Gamma"]);
  assert.deepEqual(titles(""), []);
});

test("the demonstration's titles open with the reference titles in their order, and the offer counts them", () => {
  const demo = titles(read("web/demo/titles.txt"));
  const reference = titles(read("fixtures/reference/titles.txt"));
  assert.equal(reference.length, 40);
  assert.deepEqual(demo.slice(0, reference.length), reference);
  assert.equal(new Set(demo).size, demo.length);
  assert.match(read("web/index.html"), new RegExp(`the ${demo.length} article titles`));
});

test("the demonstration is offered with no corpus, and on a corpus demo with neither a load nor a sealed batch", () => {
  assert.equal(offered([], undefined), true);
  assert.equal(offered([corpus(DEMO)], undefined), true); // created, and its load never started
  assert.equal(offered([corpus(DEMO)], { job: null }), true); // a submission no load opened
  assert.equal(offered([corpus(DEMO)], load("dead", {})), false); // retried in its row instead
  assert.equal(offered([corpus(DEMO, 3, 3)], undefined), false); // a corpus of that name filled another way
  assert.equal(offered([corpus("other")], undefined), false);
});

test("a running load counts its documents whose processing has ended against the titles declared, and its failed", () => {
  const now = progress(load("running", { registered: 1, processing: 2, ready: 3, failed: 1 }));
  const text = "load running · 4 of 10 documents, 1 failed";
  const parts = [["load running · 4 of 10 documents", "busy"], [", 1 failed", "bad"]];
  assert.deepEqual(now, { value: 4, max: 10, text, parts, tone: "busy", retry: null });
  assert.equal(progress(load("queued", {})).value, 0);
});

test("a finished load reads as complete, the titles it skipped counted", () => {
  const done = progress(load("succeeded", { ready: 7, failed: 1 }, { documents: 8, skipped: 2, batches: [1] }));
  assert.deepEqual(done, {
    value: 10,
    max: 10,
    text: "load succeeded · 8 documents, 1 failed, 2 titles skipped",
    parts: [["load succeeded · 8 documents", "ok"], [", 1 failed", "bad"], [", 2 titles skipped", "quiet"]],
    tone: "ok",
    retry: null,
  });
  const one = progress(load("succeeded", { ready: 1 }, { documents: 1, skipped: 9, batches: [1] }));
  assert.equal(one.text, "load succeeded · 1 document, 9 titles skipped");
  const single = progress(load("succeeded", { ready: 1 }, { documents: 1, skipped: 1, batches: [1] }));
  assert.match(single.text, /, 1 title skipped$/);
  const none = progress(load("succeeded", { ready: 1 }, { documents: 1, skipped: 0, batches: [1] }));
  assert.deepEqual(none.parts.at(-1), [", 0 titles skipped", "ok"]); // none skipped keeps the load's tone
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
