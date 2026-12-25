// The Chat tab's work (web/talk.mjs): a question sent and followed, by its stream or by reading it again, a session
// shown, a turn stopped, and what a refusal does to the question.

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { ApiError } from "../../web/api.mjs";
import { refused, talk } from "../../web/talk.mjs";
import { element, page } from "./dom.mjs";

beforeEach(page);

const brief = (id, state = "running") => ({ turn_id: id, question: `question ${id}`, state });
const turn = (id, state, steps = []) => ({
  ...brief(id, state), session_id: "s1", budget: { steps: 40 }, steps, error: null,
  answer: state === "answered" ? { text: `answer ${id}` } : null,
}); // prettier-ignore
const said = (seq, text) => ({ seq, call: 1, kind: "say", text });
const sse = (...events) => events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
const WHOLE = sse(["turn", turn("t1", "running")], ["say", said(0, "I look.")], ["answer", { text: "answer t1" }], ["done", { state: "answered" }]);

// A chat over `answers`, one per operation; what it asked, what it told the page, and its parts.
function chat(answers = {}, last = null) {
  const asked = [];
  const told = [];
  const store = { last, waits: 0 };
  const parts = {
    log: element("div"),
    form: { question: element("textarea", { value: "" }), send: element("button"), stop: element("button"), note: element("output") },
  };
  const api = Object.fromEntries(
    ["openSession", "session", "ask", "turn", "cancel"].map((name) => [
      name,
      (...given) => {
        asked.push([name, ...given]);
        return answers[name](...given);
      },
    ]),
  );
  const one = talk(parts, {
    api,
    go: {},
    kept: { get: () => store.last, set: (id) => (store.last = id), remove: () => (store.last = null) },
    told: { busy: (on) => told.push(on), session: (id) => told.push(id) },
    failed: (error) => told.push(error.status),
    wait: async () => (store.waits += 1),
  });
  told.length = 0;
  const lines = () => parts.log.children.map((part) => part.children.map((child) => child.textContent).filter(Boolean));
  const send = (question) => {
    parts.form.question.value = question;
    return one.ask();
  };
  return { ...parts, one, asked, told, store, lines, send, names: () => asked.map(([name]) => name) };
}
const opening = { openSession: async () => ({ session_id: "s1" }) };
async function* streamed(pieces, error) {
  yield* pieces;
  if (error) throw error;
}

test("a question opens a session once, is shown at once, and its turn as it comes", async () => {
  const it = chat({ ...opening, ask: () => streamed(WHOLE) });
  const first = it.send("  What is alpha?  ");
  assert.deepEqual(it.lines(), [["What is alpha?", "working"]]);
  assert.deepEqual([it.form.question.value, it.form.send.hidden, it.form.stop.hidden, it.form.stop.disabled], ["", true, false, true]);
  await first;
  assert.deepEqual(it.lines(), [["What is alpha?", "I look.", "answer t1"]]);
  assert.deepEqual([it.form.send.hidden, it.form.stop.hidden, it.store.last, it.one.session()], [false, true, "s1", "s1"]);
  assert.deepEqual(it.told, [true, "s1", true, false]);
  await it.send("And beta?");
  assert.deepEqual(it.names(), ["openSession", "ask", "ask"]);
  const [[, , , key], [, , , next]] = it.asked.slice(1);
  assert.deepEqual(it.asked[1].slice(0, 3), ["ask", "s1", "What is alpha?"]);
  assert.notEqual(key, next);
});

test("a turn can be stopped once the service has named it", async () => {
  let go;
  const gate = new Promise((done) => (go = done));
  async function* slow() {
    yield WHOLE[0];
    await gate;
    yield sse(["done", { state: "cancelled" }])[0];
  }
  const it = chat({ ...opening, ask: slow, cancel: async () => ({ turn_id: "t1", state: "running" }) });
  const sent = it.send("q");
  await new Promise((done) => setTimeout(done));
  assert.equal(it.form.stop.disabled, false);
  await it.one.stop();
  assert.deepEqual(it.asked.at(-1), ["cancel", "s1", "t1"]);
  assert.deepEqual([it.form.stop.disabled, it.form.note.textContent], [true, "It stops before its next step."]);
  go();
  await sent;
  assert.deepEqual(it.lines(), [["q", "stopped"]]);
  assert.deepEqual([it.form.note.textContent, it.form.stop.hidden], ["", true]);
});

test("a stop the service refuses can be asked again", async () => {
  let go;
  const gate = new Promise((done) => (go = done));
  async function* slow() {
    yield WHOLE[0];
    await gate;
    yield* WHOLE.slice(1);
  }
  const it = chat({ ...opening, ask: slow, cancel: async () => { throw new TypeError("no network"); } }); // prettier-ignore
  const sent = it.send("q");
  await new Promise((done) => setTimeout(done));
  await it.one.stop();
  assert.deepEqual([it.form.stop.disabled, it.form.note.textContent], [false, "The service cannot be reached: send it again."]);
  go();
  await sent;
});

test("a question the service did not take goes back to its box and keeps its key until it is taken", async () => {
  const busy = new ApiError(429, "rate_limited", "full");
  const answers = [busy, new TypeError("no network"), null, null];
  const it = chat({ ...opening, ask: () => { const error = answers.shift(); return streamed(error ? [] : WHOLE, error); } }); // prettier-ignore
  await it.send("q");
  assert.deepEqual([it.lines(), it.form.question.value], [[], "q"]);
  assert.match(it.form.note.textContent, /as many questions as it may/);
  assert.equal(it.form.stop.hidden, true);
  await it.one.ask();
  assert.match(it.form.note.textContent, /cannot be reached/);
  await it.one.ask();
  assert.deepEqual([it.lines().length, it.form.question.value, it.form.note.textContent], [1, "", ""]);
  await it.send("q"); // the same words again are another question
  const keys = it.asked.filter(([name]) => name === "ask").map((call) => call[3]);
  assert.equal(new Set(keys.slice(0, 3)).size, 1);
  assert.notEqual(keys[3], keys[0]);
});

test("another question in the place of one not taken has a key of its own", async () => {
  const answers = [new TypeError("no network"), null];
  const it = chat({ ...opening, ask: () => { const error = answers.shift(); return streamed(error ? [] : WHOLE, error); } }); // prettier-ignore
  await it.send("q");
  await it.send("another");
  const [first, second] = it.asked.filter(([name]) => name === "ask").map((call) => call[3]);
  assert.notEqual(first, second);
});

test("a stream that ends before it named its turn is a question not taken", async () => {
  const it = chat({ ...opening, ask: () => streamed([": quiet\n\n"]) });
  await it.send("q");
  assert.deepEqual([it.lines(), it.form.question.value, it.names()], [[], "q", ["openSession", "ask"]]);
});

test("a turn whose stream broke is read again until it has ended, a failed reading between", async () => {
  const reads = [turn("t1", "running", [said(0, "I look.")]), new TypeError("no network"), turn("t1", "answered", [said(0, "I look.")])];
  const it = chat({
    ...opening,
    ask: () => streamed(WHOLE.slice(0, 1), new TypeError("network error")),
    turn: async () => { const one = reads.shift(); if (one instanceof Error) throw one; return one; }, // prettier-ignore
  });
  await it.send("q");
  assert.deepEqual(it.names(), ["openSession", "ask", "turn", "turn", "turn"]);
  assert.deepEqual(it.asked.at(-1), ["turn", "s1", "t1"]);
  assert.deepEqual(it.lines(), [["q", "I look.", "answer t1"]]);
  assert.deepEqual([it.told.at(-1), it.form.note.textContent, it.store.waits], [false, "", 2]); // none after its end
});

test("a session that is deleted while its turn is followed leaves the canvas as it is and is asked for no more", async () => {
  const gone = async () => { throw new ApiError(404, "not_found", "no such session"); }; // prettier-ignore
  const it = chat({ ...opening, ask: () => streamed(WHOLE.slice(0, 2)), turn: gone });
  await it.send("q");
  assert.deepEqual([it.names().at(-1), it.asked.length, it.lines()], ["turn", 3, [["q", "I look.", "working · step 1 of 40"]]]);
  assert.match(it.form.note.textContent, /no longer kept/);
  assert.equal(it.form.send.hidden, false);
});

test("a question to a session that is no longer kept opens another, and what was typed meanwhile stays", async () => {
  const answers = [new ApiError(404, "not_found", "no such session"), null];
  const it = chat({ ...opening, session: async () => ({ turns: [] }), ask: () => {
    const error = answers.shift();
    it.form.question.value = error ? "typed meanwhile" : "";
    return streamed(error ? [] : WHOLE, error);
  } }, "s0"); // prettier-ignore
  await it.one.open(null);
  await it.send("q");
  assert.deepEqual([it.one.session(), it.store.last, it.form.question.value], [null, null, "typed meanwhile"]);
  await it.send("q");
  assert.deepEqual([it.names(), it.one.session()], [["session", "ask", "openSession", "ask"], "s1"]);
});

test("the session last on is shown again with its turns, and the last is followed while it runs", async () => {
  const states = ["running", "running", "answered"];
  const it = chat(
    {
      session: async () => ({ turns: [brief("t1", "answered"), brief("t2")] }),
      turn: async (_, id) => (id === "t1" ? turn("t1", "answered") : turn("t2", states.shift())),
    },
    "s1",
  );
  await it.one.open(null);
  assert.deepEqual(it.lines(), [["question t1", "answer t1"], ["question t2", "answer t2"]]);
  assert.deepEqual(it.told, [false, "s1", true, false]);
  await it.one.open("s1"); // it is shown already
  assert.equal(it.asked.filter(([name]) => name === "session").length, 1);
});

test("with no session kept nothing is asked, and one that is gone starts another", async () => {
  const none = chat();
  await none.one.open(null);
  assert.deepEqual(none.asked, []);
  const gone = chat({ session: async () => { throw new ApiError(404, "not_found", "no such session"); } }, "s1"); // prettier-ignore
  await gone.one.open(null);
  assert.deepEqual([gone.store.last, gone.one.session(), gone.form.send.disabled], [null, null, false]);
  assert.match(gone.form.note.textContent, /no longer kept/);
  const down = chat({ session: async () => { throw new ApiError(503, "dependency_unavailable", "down", {}); } }, "s1"); // prettier-ignore
  await down.one.open(null);
  assert.equal(down.store.last, "s1");
});

test("a question is not sent while another runs, while a session is read, or when it is empty", async () => {
  let go;
  const gate = new Promise((done) => (go = done));
  const it = chat({ session: () => gate, turn: async () => turn("t1", "answered") }, "s1");
  const opened = it.one.open(null);
  await it.send("q");
  assert.deepEqual([it.names(), it.form.question.value], [["session"], "q"]);
  go({ turns: [] });
  await opened;
  assert.equal(it.form.send.disabled, false);
  await it.send("   ");
  const running = chat({ ...opening, ask: () => streamed(WHOLE) });
  const first = running.send("q");
  await running.send("another");
  await first;
  assert.deepEqual([it.names(), running.names()], [["session"], ["openSession", "ask"]]);
});

test("leaving closes the stream, and what comes after it is not shown", async () => {
  let go;
  const gate = new Promise((done) => (go = done));
  async function* slow() {
    yield WHOLE[0];
    await gate;
    yield* WHOLE.slice(1);
  }
  const it = chat({ ...opening, ask: slow });
  const sent = it.send("q");
  await new Promise((done) => setTimeout(done));
  it.one.close();
  assert.equal(it.asked.at(-1)[4].aborted, true);
  go();
  await sent;
  assert.deepEqual([it.lines(), it.told.at(-1), it.form.send.hidden, it.store.last], [[], false, false, "s1"]);
});

test("a token that is refused ends the page's session, wherever it is met", async () => {
  const refuse = async () => { throw new ApiError(401, "unauthorized", "no"); }; // prettier-ignore
  const asking = chat({ openSession: refuse });
  await asking.send("q");
  const showing = chat({ session: refuse }, "s1");
  await showing.one.open(null);
  const following = chat({ ...opening, ask: () => streamed(WHOLE.slice(0, 1)), turn: refuse });
  await following.send("q");
  assert.deepEqual([asking.told.at(-1), showing.told.at(-1), following.told.at(-1)], [401, 401, 401]);
});

test("the canvas follows its end unless the reader has scrolled up, and shows it when its tab comes back", async () => {
  const it = chat({ ...opening, ask: async function* () { for (const piece of WHOLE) { it.log.scrollHeight += 30; yield piece; } } }); // prettier-ignore
  Object.assign(it.log, { scrollHeight: 1000, scrollTop: 880 });
  await it.send("q");
  assert.equal(it.log.scrollTop, 1000 + 30 * WHOLE.length);
  it.one.front();
  it.log.scrollTop = 200;
  it.one.front();
  assert.equal(it.log.scrollTop, 200); // nothing came while another tab was in front
  let at;
  const reader = chat({ ...opening, ask: async function* () { for (const piece of WHOLE) { reader.log.scrollTop = at = 300; yield piece; } } }); // prettier-ignore
  Object.assign(reader.log, { scrollHeight: 1000 });
  await reader.send("q");
  assert.equal(reader.log.scrollTop, at);
  const hidden = chat({ ...opening, ask: () => streamed(WHOLE) });
  Object.assign(hidden.log, { clientHeight: 0 });
  await hidden.send("q");
  Object.assign(hidden.log, { clientHeight: 100, scrollHeight: 1000, scrollTop: 0 });
  hidden.one.front();
  assert.equal(hidden.log.scrollTop, 1000);
});

test("each refusal a reader can meet has words of its own, any other the service's", () => {
  const error = (status, code, details) => new ApiError(status, code, "the reason", details);
  assert.match(refused(error(409, "conflict", { kind: "agent" })), /no agent: an administrator binds/);
  assert.match(refused(error(409, "conflict", { turn_id: "t1" })), /still being answered/);
  assert.match(refused(error(503, "dependency_unavailable", { route: "agent" })), /no chat model/);
  assert.match(refused(error(429, "rate_limited")), /as many questions as it may at once/);
  assert.match(refused(error(404, "not_found")), /no longer kept/);
  assert.equal(refused(error(409, "conflict", { rule: 2 })), "conflict: the reason");
  assert.equal(refused(error(503, "dependency_unavailable")), "dependency_unavailable: the reason");
  assert.match(refused(new TypeError("Failed to fetch")), /cannot be reached/);
});
