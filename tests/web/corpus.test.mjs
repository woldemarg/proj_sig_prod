// A corpus's documents and files added from the page (web/corpus.mjs; 07 §9, plan demo-l4-l2 L2.2): a file's upload,
// what each answer shows, a selection registered under one submission with its keys, and the seal once none of it
// is in processing.

import assert from "node:assert/strict";
import { test } from "node:test";

import { entry, once, open, outcome, pending, seal, settle, upload } from "../../web/corpus.mjs";
import { size } from "../../web/start.mjs";

const file = (name, type = "") => ({ name, type });

test("a file is a document named by its file name, its media type from the extension the service takes", () => {
  assert.deepEqual(entry(file("notes.TXT")), {
    name: "notes.TXT",
    external_id: "notes.TXT",
    title: "notes",
    media_type: "text/plain",
  });
  assert.equal(entry(file("a.b.md")).title, "a.b");
  assert.equal(entry(file("a.markdown")).media_type, "text/markdown");
  assert.equal(entry(file("scan.pdf", "application/pdf")).media_type, "application/pdf"); // the service refuses it
  assert.equal(entry(file("README", "")).media_type, null);
  assert.equal(entry(file(".md")).title, ".md"); // no name before the dot: the file name whole
});

test("an answer shows a registered file, an unchanged one, a duplicate and a refusal", () => {
  assert.deepEqual(outcome({ state: "registered" }), { text: "registered", tone: "busy" });
  assert.deepEqual(outcome({ state: "ready" }), { text: "unchanged · ready", tone: "ok" });
  assert.deepEqual(outcome({ state: "duplicate" }), { text: "duplicate of another document", tone: "quiet" });
  const refused = Object.assign(new Error("not one of the accepted media types"), { code: "unsupported_media_type" });
  const text = "unsupported_media_type: not one of the accepted media types";
  assert.deepEqual(outcome(refused), { text, tone: "bad" });
});

test("a size is in bytes below a kibibyte, then in KB or MB with one decimal, and unknown as a dash", () => {
  assert.deepEqual([0, 1023, 1024, 1536, 1048575, 1048576, 5 * 1048576].map(size), [
    "0 B",
    "1023 B",
    "1.0 KB",
    "1.5 KB",
    "1024.0 KB",
    "1.0 MB",
    "5.0 MB",
  ]);
  assert.equal(size(null), "—");
});

test("a submission's documents wait while registered or processing", () => {
  assert.equal(pending({ registered: 2, processing: 1, ready: 4, failed: 1, duplicate: 1 }), 3);
  assert.equal(pending({}), 0);
});

function fake(failing = new Set()) {
  const calls = [];
  return {
    calls,
    submit: async (label, declared, key) => (calls.push(["submit", label, declared, key]), { submission_id: "s-1" }),
    register: async (one, body, submission, key) => {
      calls.push(["register", one.external_id, body, submission, key]);
      if (failing.has(one.external_id)) throw Object.assign(new Error("too large"), { code: "payload_too_large" });
      return { state: "registered" };
    },
  };
}

test("a selection opens one submission declaring its files, and registers each under it with its own key", async () => {
  const api = fake(new Set(["b.txt"]));
  const shown = [];
  const files = [file("a.txt"), file("b.txt"), file("c.md")];
  const sent = await upload(api, files, "k", (at, answer) => shown.push([at, answer.text]));
  assert.deepEqual(sent, { submission: "s-1", whole: false }); // a refusal: the same choice may be sent again
  assert.deepEqual(api.calls[0], ["submit", "3 files from the page", 3, "k"]);
  assert.deepEqual(
    api.calls.slice(1).map(([, id, body, s, key]) => [id, body, s, key]),
    [
      ["a.txt", files[0], "s-1", "k:0"],
      ["b.txt", files[1], "s-1", "k:1"],
      ["c.md", files[2], "s-1", "k:2"],
    ],
  );
  assert.deepEqual(shown, [
    [0, "registered"],
    [1, "payload_too_large: too large"], // a refusal does not stop the others
    [2, "registered"],
  ]);
});

test("a choice answered without a refusal is whole, and the same choice sent again repeats its keys", async () => {
  const first = fake();
  const again = fake();
  const files = [file("a.txt"), file("b.txt")];
  assert.deepEqual(await upload(first, files, "k", () => {}), { submission: "s-1", whole: true });
  await upload(again, files, "k", () => {});
  assert.deepEqual(first.calls.map((c) => c.at(-1)), again.calls.map((c) => c.at(-1)));
});

test("a seal is asked for until nothing is pending", async () => {
  const answers = [{ batch_seq: 4 }, { batch_seq: 5 }, null];
  assert.equal(await seal({ seal: async () => answers.shift() }), 2);
  assert.equal(await seal({ seal: async () => null }), 0);
});

test("a selection is sealed once none of its documents is registered or processing", async () => {
  const counts = [{ registered: 1, processing: 1 }, { ready: 1, processing: 1 }, { ready: 1, failed: 1 }];
  const asked = [];
  const sealed = [];
  const api = {
    submission: async (id) => (asked.push(id), { submission_id: id, documents: counts.shift() }),
    seal: async () => (sealed.push(asked.length), sealed.length === 1 ? { batch_seq: 9 } : null),
  };
  const naps = [];
  const told = [];
  assert.equal(await settle(api, "s-1", async (ms) => naps.push(ms), (n) => told.push(n)), 1);
  assert.deepEqual(asked, ["s-1", "s-1", "s-1"]);
  assert.equal(naps.length, 2); // it waited twice, while documents were in processing
  assert.deepEqual(told, [2, 1, 0]);
  assert.deepEqual(sealed, [3, 3]); // the seal only after the third count, then until nothing is pending
});

test("a selection still in processing after the last count is left unsealed", async () => {
  let asked = 0;
  const api = {
    submission: async () => {
      if (++asked > 10) throw new Error("unbounded");
      return { documents: { registered: 1 } };
    },
    seal: async () => assert.fail("sealed"),
  };
  assert.equal(await settle(api, "s-1", async () => {}, () => {}, 4), null);
  assert.equal(asked, 4);
});

test("a wait runs once at a time for its key, and again after it ended, however it ended", async () => {
  const running = new Set();
  const runs = [];
  let finish;
  const first = once(running, "s-1", () => new Promise((done) => (finish = done)));
  assert.equal(await once(running, "s-1", async () => runs.push("again")), undefined); // the first still runs
  finish("sealed");
  assert.equal(await first, "sealed");
  await assert.rejects(once(running, "s-1", async () => Promise.reject(new Error("refused"))));
  assert.equal(await once(running, "s-1", async () => "after"), "after"); // a failure ends the wait too
  assert.deepEqual(runs, []);
});

test("a corpus is created only when it does not exist, so an ID that exists never renames it", async () => {
  const asked = [];
  const missing = Object.assign(new Error("no corpus"), { status: 404 });
  const api = (found) => ({
    corpus: async () => (asked.push("read"), found ? { corpus_id: "c" } : Promise.reject(missing)),
    create: async (title) => asked.push(`create ${title}`),
  });
  await open(api(true), "A title");
  assert.deepEqual(asked.splice(0), ["read"]);
  await open(api(false), "A title");
  assert.deepEqual(asked.splice(0), ["read", "create A title"]);
  const refused = { corpus: async () => Promise.reject(Object.assign(new Error("no"), { status: 401 })) };
  await assert.rejects(open(refused, "A title"), (error) => error.status === 401);
});
