// The chat's canvas (web/chat.mjs): one model of a turn from its stream and from its stored rows, each row's line, a
// reply's draft, and a canvas that keeps the nodes of the rows that have not changed.

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { account, asked, came, canvas, paint, rowed, stepped, stored } from "../../web/chat.mjs";
import { all, page } from "./dom.mjs";

beforeEach(page);

const DOC = "document:00000000-0000-4000-8000-000000000001";
const row = (seq, call, kind, rest) => ({ seq, call, kind, at: "2026-12-25T10:00:00Z", ...rest });
const tool = (seq, name, input, rest) =>
  row(seq, 1, "tool", { tool: name, input, outcome: "ok", error: null, counts: {}, refs: [], result_chars: 0, duration_ms: 40, ...rest });
const SEARCH = tool(2, "search", { query: "alpha", scope: null }, { counts: { results: 10, documents: 6 }, duration_ms: 812 });
const ROWS = [row(0, 1, "think", { text: "Where to look." }), row(1, 1, "say", { text: "I will look for alpha." }), SEARCH];
const ANSWER = { text: "Alpha is a letter [chunk:12].", citations: [{ n: 1, ref: "chunk:12", title: null, document: DOC, chunk_id: 12 }], inclusions: [], notes: [], grounded: true, removed: 0, partial: false };
const BUDGET = { steps: 40, seconds: 600, tokens: 1000000 };
const USAGE = { model: "m", calls: 2, prompt_tokens: 9, cached_prompt_tokens: 4, completion_tokens: 3 };
const TURN = {
  turn_id: "t1", session_id: "s1", question: "What is alpha?", state: "running", agent_profile: "p", budget: BUDGET,
  basis: null, steps: [], answer: null, usage: { ...USAGE, calls: 0 }, error: null, started_at: "2026-12-25T10:00:00Z", finished_at: null,
};
const END = { state: "answered", basis: { epoch: 7, run_id: null }, usage: USAGE, finished_at: "2026-12-25T10:00:09Z" };

test("a turn is the same from its stream and from its stored rows, a call's row that comes twice among them", () => {
  const started = { ...SEARCH, outcome: "started", counts: {}, duration_ms: 0 };
  const stream = [["turn", TURN], ["think", ROWS[0]], ["say", ROWS[1]], ["step", started], ["step", SEARCH], ["answer", ANSWER], ["done", END]];
  const live = stream.reduce((turn, [event, data]) => stepped(turn, event, data), asked(TURN.question));
  assert.deepEqual(live, stored({ ...TURN, ...END, steps: ROWS, answer: ANSWER }));
});

test("a call that runs when its turn ends has no row, as none is stored, whatever ended the turn", () => {
  const started = { ...SEARCH, outcome: "started", counts: {}, duration_ms: 0 };
  const running = [["turn", TURN], ["say", ROWS[1]], ["step", started]].reduce((turn, [event, data]) => stepped(turn, event, data), asked("q"));
  const part = canvas("q");
  paint(part, running);
  assert.equal(part.box.children[1].children.length, 2);
  const error = { code: "internal_error", message: "it broke", retryable: true };
  for (const [event, data] of [["done", { ...END, state: "cancelled" }], ["error", { error }]]) {
    assert.deepEqual(stepped(running, event, data).rows, [ROWS[1]]);
  }
  paint(part, stored({ ...TURN, steps: [ROWS[1]] })); // the stream broke in the call: the stored turn does not have it yet
  assert.deepEqual(part.box.children[1].children.map((node) => node.className), ["row say md"]);
  paint(part, stored({ ...TURN, steps: ROWS }));
  assert.deepEqual(part.box.children[1].children.map((node) => node.className), ["row think", "row say md", "row tool ok"]);
});

test("an event this page does not know changes nothing, and an error ends the turn", () => {
  const turn = stepped(asked("q"), "turn", TURN);
  assert.equal(stepped(turn, "later", { call: 1 }), turn);
  const error = { code: "upstream_error", message: "no answer came", retryable: true };
  const failed = stepped(turn, "error", { error });
  assert.deepEqual([failed.state, failed.error, failed.ended], ["failed", error, true]);
});

test("the stream of a turn that has ended already is read to its last event", () => {
  const over = { ...TURN, ...END, answer: ANSWER };
  const stream = [["turn", over], ["think", ROWS[0]], ["say", ROWS[1]], ["step", SEARCH], ["answer", ANSWER], ["done", END]];
  const turns = stream.map((_, n) => stream.slice(0, n + 1).reduce((turn, [event, data]) => stepped(turn, event, data), asked("q")));
  assert.deepEqual(turns.map((turn) => turn.ended), [false, false, false, false, false, true]);
  assert.deepEqual(turns.at(-1), stored({ ...over, steps: ROWS }));
});

test("a stored turn has ended unless it runs", () => {
  assert.equal(stored(TURN).ended, false);
  for (const state of ["answered", "failed", "cancelled"]) assert.equal(stored({ ...TURN, state }).ended, true);
});

test("a call's input is one line: its words, then what says itself, then the rest by name", () => {
  const scope = { all: [{ in: ["community:7"] }, { mentions: ["entity:1", "entity:2"], within: "document" }, { not: { text: "beta" } }] };
  const line = (name, input) => account({ tool: name, input });
  assert.equal(line("search", { query: "alpha", mode: "bridge", scope: null, k: 20 }), "“alpha” · bridge · k 20");
  assert.equal(
    line("search", { query: "alpha", scope }),
    "“alpha” · in community:7 · mentions entity:1, entity:2 (whole documents) · not with “beta”",
  );
  assert.equal(line("facet", { scope, by: "entity_type" }).startsWith("by entity type · in community:7"), true);
  assert.equal(line("read", { refs: ["chunk:1", "chunk:2", "chunk:3", "chunk:4", "chunk:5"] }), "chunk:1, chunk:2, chunk:3 and 2 more");
  assert.equal(line("notes", { command: "create", path: "findings/a.md", body: "long", title: "A" }), "create · findings/a.md");
  assert.equal(line("map", {}), "");
});

test("a scope of any shape a model may write has a line, and never an error", () => {
  const line = (scope) => account({ tool: "facet", input: { scope } });
  assert.equal(line({ all: [{ dated: { from: "2026-01-01" } }, { kind: ["a", "b"] }] }), "dated 2026-01-01 to … · of kind a, b");
  assert.equal(line({ all: [{ any: [{ in: "community:1" }, { text: ["x", "y"] }] }] }), "in community:1 or with “x”, “y”");
  assert.equal(line({ all: [{ in: { a: 1 } }, { any: [{ in: "community:1" }, {}] }, { not: {} }] }), 'in {"a":1} · in community:1');
  assert.equal(line({ in: ["community:1"] }), "in community:1"); // a clause by itself is a scope too
  assert.equal(line({ mentions: ["entity:5"], within: "document" }), "mentions entity:5 (whole documents)");
  assert.equal(line({}), "");
  assert.equal(account({ tool: "search", input: { query: { toString: 1 }, near: { a: [1] } } }), '“{"toString":1}” · near {"a":[1]}');
  for (const odd of [{}, { all: null }, { all: [null, 7, {}] }, { all: { in: null } }, "community:1", { all: [{ not: null }] }]) {
    assert.equal(typeof line(odd), "string", JSON.stringify(odd));
  }
});

test("what came back of a call is its counts and its time, or why it failed", () => {
  assert.equal(came(SEARCH), "10 results · 6 documents · 0.8 s");
  assert.equal(came({ ...SEARCH, counts: { chunks: 44066 }, duration_ms: 12400 }), "44,066 chunks · 12 s");
  assert.equal(came({ ...SEARCH, counts: { scope_documents: 1, entities: 1 }, duration_ms: 49 }), "1 scope document · 1 entity · <0.1 s");
  assert.equal(came({ ...SEARCH, outcome: "started" }), "running");
  const error = { code: "invalid_arguments", message: "`by`: choose one" };
  assert.equal(came({ ...SEARCH, outcome: "error", error }), "`by`: choose one (invalid_arguments) · 0.8 s");
});

test("what the loop did is said in words, and a mark this page does not know by its code", () => {
  const said = (code, details = {}) => rowed(row(3, 2, "mark", { code, details })).textContent;
  assert.match(said("notice", { tokens_left: 640 }), /: 640 tokens left$/);
  assert.equal(said("notice", { steps_left: 5, seconds_left: 80, tokens_left: 40000 }), "close to the end of its budget: 5 steps, 80 seconds, 40k tokens left");
  assert.equal(said("budget", { budget: "steps" }), "its budget of steps has ended: the answer is written from the notes and what was read");
  assert.equal(said("handoff"), "a fresh context, started again from the notes");
  const again = { cut: "that reply was cut short", empty: "that reply was empty", crowded: "that reply made too many calls", broken: "that reply broke off", written: "that reply wrote a call as text" };
  for (const [reason, why] of Object.entries(again)) assert.equal(said("again", { reason }), `${why}: asked for once more`);
  assert.equal(said("again", { reason: "draft" }), "the answer is written once more, from the passages that were read");
  assert.equal(said("again", { reason: "unfinished" }), "that is not all yet: it looks for what is left");
  assert.equal(said("again", { reason: "nothing" }), "nothing came of it: it answers with what it has");
  assert.equal(said("again", { reason: "later" }), "that reply was no answer: asked for once more");
  assert.equal(said("repair", { failed: 2 }), "2 of its sources did not hold: the answer is written once more");
  assert.equal(said("basis", { before: 7, epoch: 8 }), "the graph moved on while it worked: epoch 7 to 8");
  assert.equal(said("later"), "later");
});

test("what the model wrote stands without the blank lines around it", () => {
  for (const kind of ["think", "say"]) assert.equal(rowed(row(0, 1, kind, { text: "\nI look.\n\n" })).textContent, "I look.");
});

test("what the model wrote is Markdown, a reference in it a button by its name", () => {
  const node = rowed(row(0, 1, "say", { text: "I **look** at [chunk:12]." }), {});
  assert.equal(node.textContent, "I look at [chunk:12].");
  assert.deepEqual(all(node, (n) => ["strong", "button"].includes(n.tag)).map((n) => n.textContent), ["look", "[chunk:12]"]);
});

const piece = (call, kind, text) => ["delta", { call, kind, text }];
const after = (...events) => events.reduce((turn, [event, data]) => stepped(turn, event, data), stepped(asked("q"), "turn", TURN));
const drafted = ({ draft }) => draft && [draft.think, draft.say];

test("the pieces of a reply add up to its draft, which another reply's first piece replaces", () => {
  const pieces = [piece(1, "think", "Wh"), piece(1, "think", "ere?"), piece(1, "say", "I "), piece(1, "say", "look.")];
  assert.deepEqual(drafted(after(...pieces)), ["Where?", "I look."]);
  assert.deepEqual(drafted(after(...pieces, piece(2, "say", "So"))), ["", "So"]);
  assert.equal(after(...pieces).rows.length, 0); // no row until it is stored
});

test("what comes after a draft takes its place: a thought its reasoning alone, anything else the whole of it", () => {
  const pieces = [piece(1, "think", "Where?"), piece(1, "say", "It is")];
  assert.deepEqual(drafted(after(...pieces, ["think", ROWS[0]])), ["", "It is"]);
  assert.equal(after(["think", ROWS[0]]).draft, null);
  const marked = (code) => ["mark", row(3, 1, "mark", { code, details: {} })];
  const error = { code: "upstream_error", message: "broken", retryable: true };
  for (const next of [["say", ROWS[1]], ["step", SEARCH], marked("repair"), marked("again"), ["answer", ANSWER], ["done", END], ["error", { error }]]) {
    assert.equal(after(...pieces, next).draft, null, next[0]);
  }
  assert.deepEqual(drafted(after(...pieces, ["later", {}])), ["Where?", "It is"]);
});

test("a draft is shown under the rows as a row of its kind, above how far the turn is", () => {
  const part = canvas("q");
  const shown = (...events) => {
    paint(part, after(...events));
    return part.box.children.slice(2).flatMap((place) => place.children).map((n) => [n.className, n.textContent, n.ariaBusy]);
  };
  const busy = ["row busy", "working", undefined];
  assert.deepEqual(shown(piece(1, "think", "Wh")), [["row think", "Wh", "true"], busy]);
  assert.deepEqual(shown(piece(1, "think", "Wh"), piece(1, "say", "It **is**")), [["row think", "Wh", "true"], ["row say md", "It is", "true"], busy]);
  assert.deepEqual(shown(piece(1, "say", "\n")), [busy]); // nothing to read yet
  assert.equal(shown(piece(1, "say", "It is"), ["answer", ANSWER])[0][0], "answer md");
});

test("a call's row holds its input whole and its references, a document's button only where a chunk of it was read", () => {
  const refs = [
    { ref: "chunk:12", read: true, title: null, document: DOC },
    { ref: "chunk:13", read: false, title: null, document: DOC }, // the next one, which was not read
    { ref: DOC, read: false, title: "A title", document: null },
    { ref: DOC.replace(/1$/, "2"), read: false, title: "Another", document: null },
  ];
  const opened = [];
  const node = rowed({ ...SEARCH, refs }, { document: (id) => opened.push(id), chunk: () => {} });
  assert.equal(node.className, "row tool ok");
  assert.deepEqual(JSON.parse(all(node, (n) => n.tag === "pre")[0].textContent), SEARCH.input);
  const buttons = all(node, (n) => n.tag === "button");
  assert.deepEqual(buttons.map((b) => b.textContent), ["chunk:12", "chunk:13", "A title"]);
  buttons[2].onclick();
  assert.deepEqual(opened, ["12"]);
  assert.equal(all(node, (n) => n.textContent === "read" && n.tag === "span").length, 1);
});

test("a row that has not changed keeps its node, one that has is replaced in its place and stays open", () => {
  const part = canvas("What is alpha?");
  const [question, rows, draft, end] = part.box.children;
  assert.equal(question.textContent, "What is alpha?");
  let turn = stepped(asked("What is alpha?"), "turn", TURN);
  paint(part, turn);
  assert.equal(end.textContent, "working");
  for (const one of [ROWS[1], { ...SEARCH, outcome: "started" }]) turn = stepped(turn, "step", one);
  paint(part, turn);
  assert.equal(end.textContent, "working · step 1 of 40");
  const [said, search] = rows.children;
  search.open = true;
  paint(part, (turn = stepped(stepped(turn, "step", SEARCH), "think", ROWS[0]))); // an earlier row, come late
  assert.deepEqual(rows.children.map((n) => n.className), ["row think", "row say md", "row tool ok"]);
  assert.equal(rows.children[1], said);
  assert.equal(rows.children[2].open, true);
  const shown = end.children[0];
  const before = [...rows.children];
  paint(part, JSON.parse(JSON.stringify(turn))); // read again: the same rows, other objects
  assert.deepEqual(rows.children.map((node, n) => node === before[n]), [true, true, true]);
  for (const text of ["Alpha ", "is"]) paint(part, (turn = stepped(turn, "delta", { call: 2, kind: "say", text })));
  assert.equal(draft.textContent, "Alpha is");
  assert.equal(end.children[0], shown); // the line that says how far it is, unchanged, is not announced again
});

test("a turn ends in its answer, in why it has none, or stopped", () => {
  const ends = (turn) => {
    const part = canvas("q");
    paint(part, turn);
    return part.box.children[3].children.map((n) => [n.className, n.textContent]);
  };
  const turn = stored({ ...TURN, ...END });
  assert.deepEqual(ends({ ...turn, answer: ANSWER })[0], ["answer md", "Alpha is a letter [1]."]);
  const error = { code: "upstream_error", message: "no answer came" };
  assert.deepEqual(ends({ ...turn, state: "failed", error }), [["row failed", "No answer: no answer came (upstream_error)"]]);
  assert.deepEqual(ends({ ...turn, state: "cancelled" }), [["row did", "stopped"]]);
});
