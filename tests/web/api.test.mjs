// The navigation API's client (web/api.mjs): the paths and parameters it sends, the token, and the error body.

import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError, client, query } from "../../web/api.mjs";

function recorder(status = 200, body = {}) {
  const calls = [];
  const fetching = async (url, init) => {
    calls.push({ url, init });
    return { ok: status < 400, status, statusText: "status", json: async () => body };
  };
  return { calls, fetching };
}

test("a query string repeats an array and leaves out what is missing", () => {
  assert.equal(query({}), "");
  assert.equal(query({ a: null, b: undefined }), "");
  assert.equal(query({ seeds: ["entity:1", "entity:2"], hops: 2 }), "?seeds=entity%3A1&seeds=entity%3A2&hops=2");
});

test("every call names the corpus and carries the token", async () => {
  const { calls, fetching } = recorder();
  const api = client("secret", "a b", fetching);
  await api.status();
  assert.equal(calls[0].url, "/v1/corpora/a%20b/status");
  assert.equal(calls[0].init.headers.Authorization, "Bearer secret");
});

test("the map takes a parent and a window as bbox", async () => {
  const { calls, fetching } = recorder();
  const api = client("t", "c", fetching);
  await api.map({ parent: null, bbox: null });
  await api.map({ parent: "community:4", bbox: { x0: -1, y0: -0.5, x1: 1, y1: 0.5 } });
  assert.equal(calls[0].url, "/v1/corpora/c/map");
  assert.equal(calls[1].url, "/v1/corpora/c/map?parent=community%3A4&bbox=-1%2C-0.5%2C1%2C0.5");
});

test("reads name their node, chunk and relations", async () => {
  const { calls, fetching } = recorder();
  const api = client("t", "c", fetching);
  await api.node("concept:3");
  await api.neighbors("entity:5", "MENTIONS", 50);
  await api.subgraph(["entity:5"], 2, ["MENTIONS", "ACTIVATES"]);
  await api.chunk(12);
  assert.deepEqual(
    calls.map((c) => c.url),
    [
      "/v1/corpora/c/nodes/concept%3A3",
      "/v1/corpora/c/nodes/entity%3A5/neighbors?relation=MENTIONS&limit=50",
      "/v1/corpora/c/subgraph?seeds=entity%3A5&hops=2&relations=MENTIONS&relations=ACTIVATES",
      "/v1/corpora/c/chunks/12",
    ],
  );
});

test("the start view lists the corpora and demonstrations, creates one, loads it, lists its loads and retries a job", async () => {
  const { calls, fetching } = recorder();
  const api = client("t", "a b", fetching);
  await api.corpora();
  await api.demonstrations();
  await api.create("A title");
  await api.profile({ kind: "analytics", name: "own", config: {} });
  await api.bind("A title", { analytics: "own@1" });
  await api.submissions(1);
  await api.load("a-set");
  await api.retry("job 1");
  assert.deepEqual(
    calls.map((c) => [c.init.method ?? "GET", c.url, c.init.body && JSON.parse(c.init.body)]),
    [
      ["GET", "/v1/corpora", undefined],
      ["GET", "/v1/demonstrations", undefined],
      ["PUT", "/v1/corpora/a%20b", { title: "A title" }],
      ["POST", "/v1/profiles", { kind: "analytics", name: "own", config: {} }],
      ["PUT", "/v1/corpora/a%20b", { title: "A title", profiles: { analytics: "own@1" } }],
      ["GET", "/v1/corpora/a%20b/submissions?limit=1", undefined],
      ["POST", "/v1/corpora/a%20b/submissions:load", { label: "a-set", demonstration: "a-set" }],
      ["POST", "/v1/jobs/job%201:retry", undefined],
    ],
  );
  assert.ok(calls.every((c) => c.init.headers.Authorization === "Bearer t"));
});

test("search posts its question as JSON", async () => {
  const { calls, fetching } = recorder();
  await client("t", "c", fetching).search("a question", "lexical");
  assert.equal(calls[0].init.method, "POST");
  assert.equal(calls[0].init.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(calls[0].init.body), { query: "a question", mode: "lexical" });
});

test("a refusal is an ApiError with the error body's code", async () => {
  const body = { error: { code: "unauthenticated", message: "the request carries no role token" } };
  const api = client("t", "c", recorder(401, body).fetching);
  await assert.rejects(api.status(), (error) => {
    assert.ok(error instanceof ApiError);
    assert.deepEqual([error.status, error.code, error.message], [401, "unauthenticated", body.error.message]);
    return true;
  });
});

test("a summary is asked for as a stream and read as text as it comes, a character cut between pieces", async () => {
  const bytes = new TextEncoder().encode("event: delta\ndata: {\"text\": \"é\"}\n\n");
  const cut = bytes.indexOf(0xc3) + 1; // inside the two bytes of one character
  const calls = [];
  const fetching = async (url, init) => {
    calls.push({ url, init });
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(bytes.slice(0, cut));
        controller.enqueue(bytes.slice(cut));
        controller.close();
      },
    });
    return { ok: true, status: 200, body };
  };
  const signal = new AbortController().signal;
  const pieces = [];
  for await (const piece of client("t", "c", fetching).summary("concept:3", true, signal)) pieces.push(piece);
  assert.equal(pieces.join(""), new TextDecoder().decode(bytes));
  assert.equal(calls[0].url, "/v1/corpora/c/nodes/concept%3A3/summary");
  const { method, body, signal: sent } = calls[0].init;
  assert.deepEqual([method, JSON.parse(body), sent], ["POST", { refresh: true }, signal]);
  assert.equal(calls[0].init.headers.Accept, "text/event-stream");
  assert.equal(calls[0].init.headers.Authorization, "Bearer t");
});

test("a summary refused before its stream is an ApiError", async () => {
  const body = { error: { code: "conflict", message: "no summary profile" } };
  const summary = client("t", "c", recorder(409, body).fetching).summary("concept:3", false);
  const refused = (error) => error instanceof ApiError && error.status === 409 && error.code === "conflict";
  await assert.rejects(summary.next(), refused);
});

test("a node's documents and a corpus's documents are two reads", async () => {
  const { calls, fetching } = recorder();
  const api = client("t", "c", fetching);
  await api.documents("concept:3", 10);
  await api.files({ limit: 500 });
  await api.submission("s 1");
  assert.deepEqual(
    calls.map((c) => c.url),
    [
      "/v1/corpora/c/nodes/concept%3A3/documents?limit=10",
      "/v1/corpora/c/documents?limit=500",
      "/v1/corpora/c/submissions/s%201",
    ],
  );
});

test("files are added as forms under a submission with their keys, and a seal of nothing is null", async () => {
  const { calls, fetching } = recorder();
  const api = client("t", "c", fetching);
  await api.submit("a label", 2, "k");
  const entry = { name: "a.txt", external_id: "a.txt", title: "a", media_type: null };
  await api.register(entry, new Blob(["text"]), "s-1", "k:0");
  assert.deepEqual(JSON.parse(calls[0].init.body), { label: "a label", declared_documents: 2 });
  assert.equal(calls[0].init.headers["Idempotency-Key"], "k");
  const { url, init } = calls[1];
  assert.equal(url, "/v1/corpora/c/documents");
  assert.equal(init.headers["Idempotency-Key"], "k:0");
  assert.equal(init.headers["Content-Type"], undefined); // the form sets its own, with its boundary
  assert.deepEqual([...init.body.keys()], ["external_id", "title", "submission_id", "file"]);
  assert.equal(init.body.get("file").name, "a.txt");
  const nothing = async () => ({ ok: true, status: 204, json: async () => JSON.parse("") });
  assert.equal(await client("t", "c", nothing).seal(), null);
});

test("a corpus's epochs, by page, and its entity types are status reads", async () => {
  const { calls, fetching } = recorder();
  const api = client("t", "c", fetching);
  await api.epochs({ limit: 50 });
  await api.epochs({ limit: 50, cursor: "25" });
  await api.types();
  assert.deepEqual(
    calls.map((c) => c.url),
    [
      "/v1/corpora/c/status/epochs?limit=50",
      "/v1/corpora/c/status/epochs?limit=50&cursor=25",
      "/v1/corpora/c/status/entity-types",
    ],
  );
});

test("the agent is asked in a session: its turn is streamed under a key, read again and stopped", async () => {
  const { calls, fetching } = recorder(200, { session_id: "s1" });
  const api = client("secret", "a b", fetching);
  assert.deepEqual(await api.openSession(), { session_id: "s1" });
  await api.session("s/1");
  await api.turn("s1", "t1");
  await api.cancel("s1", "t1");
  await api.sessions();
  await api.forget("s/1");
  await api.notes("s1");
  const base = "/v1/corpora/a%20b/agent/sessions";
  assert.deepEqual(
    calls.map(({ url, init }) => [init.method ?? "GET", url]),
    [
      ["POST", base], ["GET", `${base}/s%2F1`], ["GET", `${base}/s1/turns/t1`], ["POST", `${base}/s1/turns/t1:cancel`],
      ["GET", `${base}?limit=100`], ["DELETE", `${base}/s%2F1`], ["GET", `${base}/s1/workspace`],
    ],
  );
  assert.equal(calls.at(-1).init.headers.Accept, "application/json"); // or the service may give the archive
  const body = new Response("event: done\ndata: {}\n\n").body;
  const asked = [];
  const { signal } = new AbortController();
  const answering = async (url, init) => asked.push({ url, init }) && { ok: true, body };
  const pieces = [];
  for await (const piece of client("secret", "a b", answering).ask("s1", "What is alpha?", "k1", signal)) pieces.push(piece);
  assert.equal(pieces.join(""), "event: done\ndata: {}\n\n");
  const [{ url, init }] = asked;
  assert.deepEqual([init.method, url, init.signal, JSON.parse(init.body)], ["POST", `${base}/s1/turns`, signal, { question: "What is alpha?" }]);
  assert.equal(init.headers["Idempotency-Key"], "k1");
  assert.equal(init.headers.Accept, "text/event-stream");
  assert.equal(init.headers.Authorization, "Bearer secret");
});

test("a refusal carries the details the service gave, and none is an empty object", async () => {
  const refused = async (error) => client("t", "c", recorder(409, { error }).fetching).openSession().catch((e) => e.details);
  assert.deepEqual(await refused({ code: "conflict", message: "no profile", details: { kind: "agent" } }), { kind: "agent" });
  assert.deepEqual(await refused({ code: "conflict", message: "another key" }), {});
});
