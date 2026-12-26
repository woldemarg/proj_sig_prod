// A summary's event stream (web/sse.mjs): the parser on text cut anywhere, and the panel's state through streams
// shaped as the description service sends them (06 §6.1), a broken one included.

import assert from "node:assert/strict";
import { test } from "node:test";

import { events, held, parser, read, summarised } from "../../web/sse.mjs";

const event = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
const summary = (state, text) => ({
  title: "A title",
  text,
  links: ["concept:2"],
  state,
  basis: { epoch: 7 },
  generated_at: "2026-12-01T00:00:00Z",
});
const STALE = summary("stale", "The earlier text.");
const FRESH = summary("fresh", "The new text.");
const META = event("meta", { state: "generating", passport: null });
const DELTAS = event("delta", { text: "The new" }) + event("delta", { text: " text." });
const ERROR = { code: "upstream_error", message: "the model failed", retryable: true, details: null };

// Every cut of `text` into three pieces.
function* cuts(text) {
  for (let i = 0; i <= text.length; i += 1) {
    for (let j = i; j <= text.length; j += 7) yield [text.slice(0, i), text.slice(i, j), text.slice(j)];
  }
}

async function states(pieces, from = held(null)) {
  const seen = [];
  const last = await read(pieces, from, (state) => seen.push(state));
  return { seen, last };
}

test("the parser gives the same events however the text is cut, in LF, CRLF or CR", () => {
  const text = `: a comment\n${META}event: no data\n\n${DELTAS}data: one\ndata: two\n\nevent: done\ndata: {}\n\n`;
  const whole = parser()(text);
  assert.deepEqual(
    whole.map((e) => e.event),
    ["meta", "delta", "delta", "message", "done"],
  );
  assert.equal(whole[3].data, "one\ntwo");
  for (const ending of ["\n", "\r\n", "\r"]) {
    const written = text.replaceAll("\n", ending);
    for (const pieces of cuts(written)) {
      const parse = parser();
      assert.deepEqual(pieces.flatMap(parse), whole, JSON.stringify(pieces));
    }
  }
});

test("the events of a stream cut anywhere have their data read, and one that is no JSON ends the reading", async () => {
  const seen = [];
  const pieces = [META.slice(0, 9), META.slice(9) + DELTAS.slice(0, 30), DELTAS.slice(30) + "event: delta\ndata: {no\n\n"];
  const reading = async () => {
    for await (const one of events(pieces)) seen.push(one);
  };
  await assert.rejects(reading, SyntaxError);
  assert.deepEqual(seen, [
    { event: "meta", data: { state: "generating", passport: null } },
    { event: "delta", data: { text: "The new" } },
    { event: "delta", data: { text: " text." } },
  ]);
});

test("a generation shows its text as it comes, then the stored summary in its place", async () => {
  const { seen, last } = await states([META + DELTAS, event("summary", FRESH) + event("done", {})]);
  assert.deepEqual(
    seen.map((s) => s.text),
    [null, "The new", "The new text.", null, null],
  );
  assert.deepEqual(last, { summary: FRESH, text: null, progress: null, error: null, ended: true });
});

test("a held summary ends the stream at once", async () => {
  const { seen, last } = await states([event("summary", FRESH), event("done", {})], held(STALE));
  assert.equal(seen.length, 2);
  assert.deepEqual(last, { summary: FRESH, text: null, progress: null, error: null, ended: true });
});

test("a generation that writes the node's parts first says how many of its texts are done", async () => {
  const told = [0, 9, 12].map((done) => event("progress", { done, of: 13 })).join("");
  const { seen, last } = await states([META + told + DELTAS + event("summary", FRESH) + event("done", {})]);
  assert.deepEqual(seen.slice(1, 4).map((s) => s.progress), [0, 9, 12].map((done) => ({ done, of: 13 })));
  assert.deepEqual([last.summary, last.text, last.ended], [FRESH, null, true]);
});

test("an error drops the streamed text and leaves the stale summary the stream opened with", async () => {
  const stream = event("summary", STALE) + DELTAS + event("error", { error: ERROR });
  const { seen, last } = await states([stream]);
  assert.equal(seen[2].text, "The new text.");
  assert.deepEqual(last, { summary: STALE, text: null, progress: null, error: ERROR, ended: true });
});

test("a broken stream ends as an error: cut before its end, an unreadable event, a failed read", async () => {
  const cut = await states([event("summary", STALE) + DELTAS]);
  assert.deepEqual([cut.last.summary, cut.last.text, cut.last.error.code], [STALE, null, "interrupted"]);
  const unreadable = await states([DELTAS + "event: delta\ndata: {not JSON\n\n"]);
  assert.deepEqual([unreadable.last.text, unreadable.last.error.code], [null, "unreadable"]);
  async function* failing() {
    yield DELTAS;
    throw new TypeError("network error");
  }
  const failed = await states(failing());
  assert.deepEqual([failed.last.text, failed.last.error.message], [null, "network error"]);
  assert.ok([cut, unreadable, failed].every(({ seen, last }) => last.ended && seen.at(-1) === last));
});

test("a refusal before the stream keeps its status, and the reading stops at the end it names", async () => {
  async function* refused() {
    throw Object.assign(new Error("the token was refused"), { status: 401, code: "unauthenticated" });
  }
  const { last } = await states(refused(), held(STALE));
  const refusal = { code: "unauthenticated", message: "the token was refused", status: 401 };
  assert.deepEqual([last.summary, last.error], [STALE, refusal]);
  const after = await states([event("done", {}) + DELTAS]);
  assert.deepEqual([after.seen.length, after.last.text], [1, null]);
});

test("the details' summary is held only with a text, and an event this page does not know changes nothing", () => {
  assert.equal(held({ state: "generating", text: null }).summary, null);
  assert.equal(held(STALE).summary, STALE);
  const state = held(STALE);
  assert.equal(summarised(state, "meta", {}), state);
  assert.equal(summarised(state, "unknown", {}), state);
});
