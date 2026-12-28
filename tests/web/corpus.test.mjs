// A corpus's documents and files added from the page (web/corpus.mjs; 07 §9, plan demo-l4-l2 L2.2): a file's upload,
// what each answer shows, a selection registered under one submission with its keys, and the seal once none of it
// is in processing.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import {
  bind,
  demonstrate,
  entityTypes,
  entry,
  fresh,
  once,
  open,
  outcome,
  pending,
  seal,
  settle,
  supported,
  upload,
} from "../../web/corpus.mjs";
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

test("a folder's files are taken by extension at any depth, each under its path in the folder", () => {
  const inside = (webkitRelativePath) => ({ ...file(webkitRelativePath.split("/").at(-1)), webkitRelativePath });
  const chosen = ["n/a.txt", "n/b/a.TXT", "n/b/c.md", "n/scan.pdf", "n/.DS_Store", "n/txt"].map(inside);
  assert.deepEqual(supported(chosen).map((f) => entry(f).external_id), ["n/a.txt", "n/b/a.TXT", "n/b/c.md"]);
  assert.equal(entry(chosen[1]).title, "a");
});

test("a file of entity types is read, and one that breaks the format is refused with its reason", () => {
  const good = { threshold: 0.4, entities: [{ label: "code", description: "a serial number" }, { label: "place" }] };
  assert.deepEqual(entityTypes(JSON.stringify(good)), good);
  const entities = (...labels) => ({ entities: labels.map((label) => ({ label })) });
  for (const [given, reason] of [
    ["{", /not valid JSON/],
    [["a"], /the file is not an object/],
    [{ labels: ["a"] }, /unknown key "labels"/],
    [{}, /a list of 1 to 25/],
    [entities(), /a list of 1 to 25/],
    [entities(...Array.from({ length: 26 }, (_, n) => `l${n}`)), /a list of 1 to 25/],
    [entities("a", " "), /entity 2 needs a label/],
    [entities("a", "a "), /entity 2 repeats/],
    [{ entities: [{ label: "a" }, { label: "b", description: "a" }] }, /entity 2 repeats/],
    [{ entities: [{ label: "a", examples: [] }] }, /entity 1 has an unknown key "examples"/],
    [{ ...entities("a"), threshold: "0.5" }, /threshold/],
    [{ entities: ["x", "y"].map((c) => ({ label: c, description: c.repeat(251) })) }, /502 characters together; at most 500/],
  ]) {
    assert.throws(() => entityTypes(typeof given === "string" ? given : JSON.stringify(given)), reason);
  }
});

test("the entity types of the demonstrations follow the format, which the dialog checks them by", () => {
  const demos = new URL("../../evals/demos/", import.meta.url);
  const given = readdirSync(demos).map((name) => new URL(`${name}/entities.json`, demos)).filter(existsSync);
  assert.ok(given.length > 1);
  for (const file of given) assert.ok(entityTypes(readFileSync(file, "utf8")).entities.length > 1);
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
  await open({ ...api(true), create: async (title, types) => asked.push([title, types]) }, "A title", { entities: [] });
  assert.deepEqual(asked.splice(0), [["A title", { entities: [] }]]); // with entity types only a creation, or a refusal
  const refused = { corpus: async () => Promise.reject(Object.assign(new Error("no"), { status: 401 })) };
  await assert.rejects(open(refused, "A title"), (error) => error.status === 401);
});

test("a selection that keeps being processed is waited for past the bound, which counts from the last progress", async () => {
  let left = 20;
  const api = {
    submission: async () => ({ documents: { processing: left-- } }),
    seal: async () => (left === -1 ? (left -= 1, { batch_seq: 1 }) : null),
  };
  assert.equal(await settle(api, "s-1", async () => {}, () => {}, 4), 1);
});

test("the demonstration's corpus is new, and a creation whose answer was lost is taken up again", async () => {
  const made = [];
  let there = true;
  let lost = true;
  const missing = Object.assign(new Error("no corpus"), { status: 404 });
  const api = {
    corpus: async () => (there ? {} : Promise.reject(missing)),
    create: async (...given) => {
      made.push(given);
      there = true;
      if (lost) throw new Error("Failed to fetch");
    },
  };
  const tried = new Set();
  await assert.rejects(fresh(api, "T", "types", tried, "k"), /choose another ID/);
  assert.deepEqual([made, tried.size], [[], 0]); // one that existed before is never taken
  there = false;
  await assert.rejects(fresh(api, "T", "types", tried, "k"), /Failed to fetch/);
  lost = false;
  await fresh(api, "Title two", "types", tried, "k");
  assert.deepEqual(made, [["T", "types"], ["Title two", undefined]]); // the title alone: its types are set
  await assert.rejects(fresh(api, "T", "others", tried, "k2"), /choose another ID/); // other types need another corpus
});

test("a demonstration's own profiles are bound over those its corpus was created with", async () => {
  const asked = [];
  const api = {
    profile: async (given) => (asked.push(given.name), { profile_id: `${given.kind}:${given.name}@1` }),
    corpus: async () => ({
      profiles: { growth: "growth:g@1", analytics: "analytics:live@3", summary: "summary:s@3", agent: "agent:a@1" },
    }),
    bind: async (...given) => asked.push(given),
  };
  await bind(api, "T", []);
  assert.deepEqual(asked, []); // the deployment's stand
  const own = ["analytics", "layout"].map((kind) => ({ kind, name: `own-${kind}`, config: {} }));
  await bind(api, "T", own);
  const bound = {
    growth: "growth:g@1",
    analytics: "analytics:own-analytics@1",
    summary: "summary:s@3", // its descriptions and its agent stay
    agent: "agent:a@1",
    layout: "layout:own-layout@1",
  };
  assert.deepEqual(asked, ["own-analytics", "own-layout", ["T", bound]]);
});

test("a demonstration is created, bound and loaded in turn, and what failed on the way is sent again whole", async () => {
  const card = { profiles: [{ kind: "layout", name: "own", config: {} }] };
  const tried = new Set();
  let corpus = null;
  for (const [broken, before] of [["create", []], ["profile", ["create"]], ["load", ["create", "profile", "bind"]]]) {
    const asked = [];
    const step = (name, answer) => async (...given) => {
      if (name === broken) throw new Error(`no ${name}`);
      asked.push(name);
      return answer?.(...given);
    };
    const api = (over = {}) => ({
      corpus: async () => corpus ?? Promise.reject(Object.assign(new Error("none"), { status: 404 })),
      create: step("create", () => (corpus ??= { profiles: {} })),
      profile: step("profile", () => ({ profile_id: "layout:own@1" })),
      bind: step("bind"),
      load: step("load", (name) => assert.equal(name, "a-set")),
      ...over,
    });
    await assert.rejects(demonstrate(api(), { name: "a-set", card }, "T", undefined, tried, "k"), new RegExp(`no ${broken}`));
    assert.deepEqual(asked, before);
  }
  const loaded = [];
  const whole = {
    corpus: async () => corpus,
    create: async () => {},
    profile: async () => ({ profile_id: "layout:own@1" }),
    bind: async () => {},
    load: async (name) => loaded.push(name),
  };
  await assert.rejects(demonstrate(whole, { name: "b-set", card }, "T", undefined, tried, "k2"), /choose another ID/);
  await demonstrate(whole, { name: "a-set", card }, "T", undefined, tried, "k");
  assert.deepEqual(loaded, ["a-set"]);
});
