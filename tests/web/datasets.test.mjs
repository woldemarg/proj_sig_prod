// The datasets view's logic (web/datasets.mjs): a dataset's row, what can be asked of it, the corpus its title
// suggests, files gathered into a dataset and processed, and a dataset sent to a corpus of its own.

import assert from "node:assert/strict";
import { test } from "node:test";

import { build, gather, offers, row, suggested } from "../../web/datasets.mjs";

const ID = "25676bac-1634-4425-bbdf-3542aeb17021";
const dataset = (more) => ({ dataset_id: ID, title: "Field notes", state: "processed", files: { ready: 2 }, build: null, ...more });

test("a row counts a dataset's files, says how they came out, and where its graph is", () => {
  assert.deepEqual(row(dataset()), {
    id: ID,
    title: "Field notes",
    files: "2 files",
    state: { text: "processed · 2 ready", tone: "ok" },
    graph: { text: "none yet", tone: "quiet" },
  });
  const mixed = row(dataset({ files: { ready: 1, review_required: 2, failed: 1 } }));
  assert.equal(mixed.files, "4 files");
  assert.deepEqual(mixed.state, { text: "processed · 3 ready, 1 failed", tone: "warn" });
  assert.equal(row(dataset({ files: { failed: 1 } })).state.tone, "bad");
  const busy = row(dataset({ state: "processing", files: { ready: 1, processing: 1, queued: 3 } }));
  assert.deepEqual(busy.state, { text: "in processing · 1 ready", tone: "busy" });
  assert.deepEqual(row(dataset({ state: "draft", files: {} })).state, { text: "not processed", tone: "quiet" });
  const sent = row(dataset({ build: { corpus_id: "notes", state: "sent", reason: null } }));
  assert.deepEqual(sent.graph, { text: "sent", tone: "ok", corpus: "notes" });
});

test("a dataset is asked only for what its state allows", () => {
  const files = (...states) => states.map((state) => ({ state }));
  const asked = (more) => Object.entries(offers({ build: null, ...more })).filter(([, on]) => on).map(([name]) => name);
  assert.deepEqual(asked({ state: "draft", files: files() }), []);
  assert.deepEqual(asked({ state: "draft", files: files("added") }), ["process"]);
  assert.deepEqual(asked({ state: "processing", files: files("ready", "queued", "failed") }), []);
  assert.deepEqual(asked({ state: "processed", files: files("ready", "failed") }), ["again", "build"]);
  assert.deepEqual(asked({ state: "processed", files: files("review_required") }), ["build"]);
  assert.deepEqual(asked({ state: "processed", files: files("failed") }), ["again"]);
  const built = (state) => asked({ state: "processed", files: files("ready", "failed"), build: { state } });
  assert.deepEqual([built("queued"), built("sending"), built("sent")], [[], [], []]); // one corpus a dataset
  assert.deepEqual(built("failed"), ["again", "build"]);
});

test("a title suggests a corpus ID the service takes, or the dataset's own when it has no Latin letter", () => {
  const of = (title) => suggested({ dataset_id: ID, title });
  assert.equal(of("Field notes, 2026"), "field-notes-2026");
  assert.equal(of("  2nd set!"), "nd-set");
  assert.equal(of("Польові нотатки"), "dataset-25676bac");
  assert.equal(of(`${"a".repeat(39)} b`), "a".repeat(39));
  for (const title of ["Field notes", "Звіт 7 (final)", "-", "a".repeat(200)]) assert.match(of(title), /^[a-z][a-z0-9-]{0,39}$/);
});

const refused = () => Object.assign(new Error("the file is empty"), { code: "invalid_request" });

function fake(failing = []) {
  const calls = [];
  return {
    calls,
    gather: async (title) => (calls.push(["gather", title]), { dataset_id: ID }),
    addFile: async (id, file) => {
      calls.push(["addFile", id, file.name]);
      if (failing.includes(file.name)) throw refused();
    },
    process: async (id) => calls.push(["process", id]),
    build: async (id, corpus) => calls.push(["build", id, corpus]),
  };
}

test("files are gathered in turn and then processed; one that is refused leaves the others", async () => {
  const api = fake(["b.pdf"]);
  const shown = [];
  const files = [{ name: "a.pdf" }, { name: "b.pdf" }, { name: "c.docx" }];
  assert.equal(await gather(api, "Field notes", files, (at, answer) => shown.push([at, answer.text, answer.tone])), ID);
  assert.deepEqual(shown, [[0, "added", "ok"], [1, "invalid_request: the file is empty", "bad"], [2, "added", "ok"]]);
  assert.deepEqual(api.calls, [
    ["gather", "Field notes"],
    ["addFile", ID, "a.pdf"],
    ["addFile", ID, "b.pdf"],
    ["addFile", ID, "c.docx"],
    ["process", ID],
  ]);
  const none = fake(["b.pdf"]);
  await gather(none, "Field notes", [{ name: "b.pdf" }], () => {});
  assert.ok(!none.calls.some(([name]) => name === "process")); // nothing to process
});

test("a dataset goes to a corpus created for it, and one that exists is not renamed", async () => {
  const corpus = (status) => {
    const calls = [];
    const read = async () => {
      if (status) throw Object.assign(new Error("none"), { status });
    };
    return { calls, corpus: read, create: async (title) => calls.push(title) };
  };
  const api = fake();
  const [absent, present] = [corpus(404), corpus(null)];
  await build(api, absent, dataset(), "notes");
  await build(api, present, dataset(), "notes");
  assert.deepEqual([absent.calls, present.calls], [["Field notes"], []]);
  assert.deepEqual(api.calls, [["build", ID, "notes"], ["build", ID, "notes"]]);
  await assert.rejects(build(api, corpus(403), dataset(), "notes")); // and nothing is sent
  assert.equal(api.calls.length, 2);
});
