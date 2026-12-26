// The Chat tab's work (web/talk.mjs): a question sent and followed, by its stream or by reading it again, a session
// shown, a turn stopped, and what a refusal does to the question.

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { ApiError } from "../../web/api.mjs";
import { refused, talk } from "../../web/talk.mjs";
import { element, page } from "./dom.mjs";

beforeEach(page);

const brief = (id, state = "running") => ({ turn_id: id, question: `question ${id}`, state });
const answer = (id) => ({ text: `answer ${id}`, citations: [], inclusions: [], grounded: true });
const turn = (id, state, steps = []) => ({
  ...brief(id, state), session_id: "s1", budget: { steps: 40 }, steps, error: null,
  answer: state === "answered" ? answer(id) : null,
});
const said = (seq, text) => ({ seq, call: 1, kind: "say", text });
const sse = (...events) => events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
const WHOLE = sse(["turn", turn("t1", "running")], ["say", said(0, "I look.")], ["answer", answer("t1")], ["done", { state: "answered" }]);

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
    wait: () => new Promise((done) => setTimeout(done, 0, (store.waits += 1))),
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
  assert.equal(document.activeElement, it.form.question); // not the button, which is gone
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
  it.form.stop.focus();
  await it.one.stop();
  assert.equal(document.activeElement, it.form.question);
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
  const it = chat({ ...opening, ask: slow, cancel: async () => { throw new TypeError("no network"); } });
  const sent = it.send("q");
  await new Promise((done) => setTimeout(done));
  await it.one.stop();
  assert.deepEqual([it.form.stop.disabled, it.form.note.textContent], [false, "The service cannot be reached."]);
  go();
  await sent;
});

test("a question the service did not take goes back to its box and keeps its key until it is taken", async () => {
  const busy = new ApiError(429, "rate_limited", "full");
  const answers = [busy, new TypeError("no network"), null, null];
  const it = chat({ ...opening, ask: () => { const error = answers.shift(); return streamed(error ? [] : WHOLE, error); } });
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
  const it = chat({ ...opening, ask: () => { const error = answers.shift(); return streamed(error ? [] : WHOLE, error); } });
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
    turn: async () => { const one = reads.shift(); if (one instanceof Error) throw one; return one; },
  });
  await it.send("q");
  assert.deepEqual(it.names(), ["openSession", "ask", "turn", "turn", "turn"]);
  assert.deepEqual(it.asked.at(-1), ["turn", "s1", "t1"]);
  assert.deepEqual(it.lines(), [["q", "I look.", "answer t1"]]);
  assert.deepEqual([it.told.at(-1), it.form.note.textContent, it.store.waits], [false, "", 2]); // none after its end
});

test("a session that is deleted while its turn is followed leaves the canvas as it is and is asked for no more", async () => {
  const gone = async () => { throw new ApiError(404, "not_found", "no such session"); };
  const it = chat({ ...opening, ask: () => streamed(WHOLE.slice(0, 2)), turn: gone });
  await it.send("q");
  assert.deepEqual([it.names().at(-1), it.asked.length, it.lines()], ["turn", 3, [["q", "I look.", "working · step 1 of 40"]]]);
  assert.match(it.form.note.textContent, /no longer kept/);
  assert.deepEqual([it.form.send.hidden, it.one.session(), it.store.last], [false, null, null]); // the next one starts another
});

test("a question to a session that is no longer kept opens another, and what was typed meanwhile stays", async () => {
  const answers = [new ApiError(404, "not_found", "no such session"), null];
  const it = chat({ ...opening, session: async () => ({ turns: [] }), ask: () => {
    const error = answers.shift();
    it.form.question.value = error ? "typed meanwhile" : "";
    return streamed(error ? [] : WHOLE, error);
  } }, "s0");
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
  const gone = chat({ session: async () => { throw new ApiError(404, "not_found", "no such session"); } }, "s1");
  await gone.one.open(null);
  assert.deepEqual([gone.store.last, gone.one.session(), gone.form.send.disabled], [null, null, false]);
  assert.match(gone.form.note.textContent, /no longer kept/);
});

test("a session that cannot be read is read again until it is shown, and no question goes meanwhile", async () => {
  const answers = [new ApiError(503, "dependency_unavailable", "down", {}), new TypeError("no network"), null];
  const notes = [];
  const it = chat(
    {
      session: async () => {
        notes.push([it.form.note.textContent, it.form.send.disabled]);
        const error = answers.shift();
        if (error) throw error;
        return { turns: [brief("t1", "answered")] };
      },
      turn: async () => turn("t1", "answered"),
    },
    "s1",
  );
  await it.one.open(null);
  assert.deepEqual(notes, [["", true], ["dependency_unavailable: down", true], ["The service cannot be reached.", true]]);
  assert.deepEqual(it.lines(), [["question t1", "answer t1"]]);
  assert.deepEqual([it.form.note.textContent, it.form.send.disabled, it.store.last, it.store.waits], ["", false, "s1", 2]);
});

test("a new conversation leaves the one shown, whose turn goes on, and the next question opens it", async () => {
  let signal;
  let opened = 0;
  const it = chat({
    openSession: async () => ({ session_id: `s${(opened += 1)}` }),
    ask: (id, question, key, given) => ((signal ??= given), id === "s1" ? streamed(WHOLE.slice(0, 1)) : streamed(WHOLE)),
    turn: () => new Promise(() => {}),
  });
  it.send("q"); // its turn runs on
  await new Promise((done) => setTimeout(done, 5));
  assert.equal(it.one.session(), "s1");
  it.form.stop.focus();
  it.one.fresh();
  assert.deepEqual([it.lines(), it.one.session(), it.store.last, signal.aborted], [[], null, null, true]);
  assert.deepEqual([it.form.send.hidden, it.told.at(-1), document.activeElement], [false, null, it.form.question]);
  await it.send("another");
  assert.deepEqual([it.one.session(), it.names().includes("cancel")], ["s2", false]);
});

test("a session that is read again asks only for the turns that did not come", async () => {
  let failing = 1;
  const it = chat({
    session: async () => ({ turns: ["t1", "t2", "t3"].map((id) => brief(id, "answered")) }),
    turn: async (_, id) => {
      if (id === "t2" && failing--) throw new TypeError("no connection");
      return turn(id, "answered");
    },
  }, "s1");
  await it.one.open();
  assert.deepEqual(it.lines().map(([question]) => question), ["question t1", "question t2", "question t3"]);
  assert.deepEqual(it.asked.filter(([name]) => name === "turn").map(([, , id]) => id), ["t1", "t2", "t3", "t2"]);
});

test("a turn read as it ran is read again with those that did not come: it may have ended since", async () => {
  const held = [[brief("t1", "answered"), brief("t2")], ["t1", "t2", "t3"].map((id) => brief(id, "answered"))];
  let first = true;
  const it = chat({
    session: async () => ({ turns: held.shift() }),
    turn: async (_, id) => {
      if (first && id === "t1") throw new TypeError("no connection");
      const one = turn(id, first ? "running" : "answered");
      first = false;
      return one;
    },
  }, "s1");
  await it.one.open();
  assert.deepEqual(it.asked.filter(([name]) => name === "turn").map(([, , id]) => id), ["t1", "t2", "t1", "t2", "t3"]);
  assert.deepEqual(it.lines(), ["t1", "t2", "t3"].map((id) => [`question ${id}`, `answer ${id}`]));
});

test("a question refused because a turn of its session runs shows that turn, with a stop for it", async () => {
  const stops = [];
  const turns = [brief("t0", "answered")];
  const it = chat({
    ask: () => {
      turns.push(brief("t1")); // from another tab
      return streamed([], new ApiError(409, "conflict", "a turn runs", { turn_id: "t1" }));
    },
    session: async () => ({ turns }),
    turn: async (_, id) => {
      if (id === "t0") return turn(id, "answered");
      stops.push([it.form.stop.hidden, it.form.stop.disabled]);
      return turn(id, stops.length < 3 ? "running" : "answered");
    },
  }, "s1");
  await it.one.open();
  await it.send("q");
  assert.deepEqual(stops, [[true, true], [false, false], [false, false]]);
  assert.deepEqual(it.lines(), [["question t0", "answer t0"], ["question t1", "answer t1"]]);
  assert.deepEqual([it.form.question.value, it.form.send.hidden, it.store.last], ["q", false, "s1"]);
  const other = chat({ ...opening, ask: () => streamed([], new ApiError(409, "conflict", "the window", { rule: 2 })) });
  await other.send("q");
  assert.deepEqual([other.names(), other.form.note.textContent], [["openSession", "ask"], "conflict: the window"]);
});

test("an address that names a session the service does not know leaves the one last on", async () => {
  const it = chat({
    session: async (id) => {
      if (id === "s9") throw new ApiError(404, "not_found", "no such session");
      return { turns: [] };
    },
  }, "s1");
  await it.one.open("s9");
  assert.deepEqual([it.store.last, it.one.session(), it.told.at(-1)], ["s1", null, null]);
  await it.one.open("s2");
  assert.deepEqual([it.store.last, it.one.session()], ["s2", "s2"]);
});

test("a question's key is not kept for another session", async () => {
  const answers = [new TypeError("no network"), null];
  const it = chat({ ...opening, session: async () => ({ turns: [] }), ask: () => { const error = answers.shift(); return streamed(error ? [] : WHOLE, error); } });
  await it.send("q");
  await it.one.open("s2");
  await it.send("q");
  const [first, second] = it.asked.filter(([name]) => name === "ask");
  assert.deepEqual([first[1], second[1]], ["s1", "s2"]);
  assert.notEqual(first[3], second[3]);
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

test("a failure of a chat that is no longer shown is not told, and it is asked for no more", async () => {
  let no;
  const gate = new Promise((_, failed) => (no = failed));
  const it = chat({ session: () => gate }, "s1");
  const opened = it.one.open(null);
  it.one.close();
  no(new ApiError(503, "dependency_unavailable", "down", {}));
  await opened;
  assert.deepEqual([it.form.note.textContent, it.names(), it.store.waits, it.store.last], ["", ["session"], 0, "s1"]);
});

test("an answer that comes after its chat was left is not shown, and clears no note", async () => {
  let go;
  const gate = new Promise((done) => (go = done));
  const it = chat({ session: () => gate, turn: async () => turn("t1", "answered") }, "s1");
  const opened = it.one.open(null);
  it.one.close();
  it.form.note.textContent = "of the next chat";
  go({ turns: [brief("t1", "answered")] });
  await opened;
  assert.deepEqual([it.form.note.textContent, it.lines()], ["of the next chat", []]);
});

test("a chat's own question is followed though the reader had scrolled up, and another session from its end", async () => {
  const it = chat({ ...opening, session: async () => ({ turns: [] }), ask: () => streamed(WHOLE) });
  Object.assign(it.log, { scrollHeight: 1000, scrollTop: 200 });
  await it.send("q");
  assert.equal(it.log.scrollTop, 1000);
  it.log.scrollTop = 200;
  it.one.seen();
  await it.one.open("s2");
  it.log.scrollTop = 0; // hidden: its place is not read
  it.log.clientHeight = 0;
  it.one.follow();
  assert.equal(it.log.scrollTop, 1000);
});

test("a token that is refused ends the page's session, wherever it is met", async () => {
  const refuse = async () => { throw new ApiError(401, "unauthorized", "no"); };
  const asking = chat({ openSession: refuse });
  await asking.send("q");
  const showing = chat({ session: refuse }, "s1");
  await showing.one.open(null);
  const following = chat({ ...opening, ask: () => streamed(WHOLE.slice(0, 1)), turn: refuse });
  await following.send("q");
  const stopping = chat({ session: async () => ({ turns: [brief("t1")] }), turn: async () => turn("t1", "running"), cancel: refuse }, "s1");
  const opened = stopping.one.open(null);
  await new Promise((done) => setTimeout(done));
  await stopping.one.stop();
  await opened;
  for (const it of [asking, showing, following, stopping]) assert.deepEqual([it.told.at(-1), it.lines()], [401, []]);
});

test("the canvas follows its end unless the reader has scrolled up, and shows it when its tab comes back", async () => {
  const it = chat({ ...opening, ask: async function* () { for (const piece of WHOLE) { it.log.scrollHeight += 30; yield piece; } } });
  Object.assign(it.log, { scrollHeight: 1000, scrollTop: 880 });
  await it.send("q");
  assert.equal(it.log.scrollTop, 1000 + 30 * WHOLE.length);
  let at;
  const reader = chat({ ...opening, ask: async function* () { for (const piece of WHOLE) { reader.log.scrollTop = at = 300; yield piece; } } });
  Object.assign(reader.log, { scrollHeight: 1000 });
  await reader.send("q");
  assert.equal(reader.log.scrollTop, at);
  for (const [left, back] of [[880, 1000], [200, 200]]) {
    const hidden = chat({ ...opening, ask: async function* () { yield WHOLE[0]; hide(); yield* WHOLE.slice(1); } });
    const hide = () => {
      Object.assign(hidden.log, { scrollHeight: 1000, scrollTop: left });
      hidden.one.seen(); // another tab comes to the front
      Object.assign(hidden.log, { clientHeight: 0, scrollHeight: 0, scrollTop: 0 });
    };
    await hidden.send("q");
    hidden.one.seen(); // and goes behind this one
    Object.assign(hidden.log, { clientHeight: 100, scrollHeight: 1000, scrollTop: left });
    hidden.one.follow();
    assert.equal(hidden.log.scrollTop, back);
  }
});

test("each refusal a reader can meet has words of its own, any other the service's", () => {
  const error = (status, code, details) => new ApiError(status, code, "the reason", details);
  assert.match(refused(error(409, "conflict", { kind: "agent" })), /no agent: an administrator binds/);
  assert.match(refused(error(409, "conflict", { turn_id: "t1" })), /still being answered/);
  assert.match(refused(error(503, "dependency_unavailable", { route: "agent" })), /no chat model/);
  assert.match(refused(error(429, "rate_limited")), /as many questions as it may at once/);
  for (const status of [400, 404]) assert.match(refused(error(status, "not_found")), /no longer kept/);
  assert.equal(refused(error(409, "conflict", { rule: 2 })), "conflict: the reason");
  assert.equal(refused(error(503, "dependency_unavailable")), "dependency_unavailable: the reason");
  assert.match(refused(new TypeError("Failed to fetch")), /cannot be reached/);
});
