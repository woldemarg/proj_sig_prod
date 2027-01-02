// What the agent wrote for a reader (web/answer.mjs): the marks of a text, an answer with its included notes, its
// sources and what it took, and a note.

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { answered, noted, opener, written } from "../../web/answer.mjs";
import { all, page } from "./dom.mjs";

beforeEach(page);

const DOC = "document:00000000-0000-4000-8000-000000000001";
const BARE = "document:00000000-0000-4000-8000-000000000002";
const CITED = [
  { n: 1, ref: "chunk:12", title: "Alpha", document: DOC, chunk_id: 12 },
  { n: 2, ref: DOC, title: "Alpha", document: DOC, chunk_id: 7 },
  { n: 3, ref: "community:4", title: null, document: null, chunk_id: null },
];
const TURN = {
  answer: { text: "It is **so** [chunk:12].", citations: [CITED[0]], inclusions: [], notes: [], grounded: true, removed: 0, partial: false },
  usage: { model: "m", calls: 9, prompt_tokens: 230000, cached_prompt_tokens: 199800, completion_tokens: 1400 },
  basis: { epoch: 4, run_id: null }, started_at: "2026-12-25T10:00:00Z", finished_at: "2026-12-25T10:00:32Z",
};
const opening = (opened = []) => [
  Object.fromEntries(["node", "entity", "chunk", "document"].map((name) => [name, (id) => opened.push([name, id])])),
  opened,
];
const holding = (nodes) => ({ tag: "", className: "", children: nodes });
const buttons = (nodes) => all(holding(nodes), (node) => node.tag === "button");
const texts = (nodes) => nodes.map((node) => [node.className, node.textContent]);

test("a reference opens its node, its entity or its chunk, and a document a chunk of its own that was read", () => {
  const [go, opened] = opening();
  for (const ref of ["concept:3", "community:4", "entity:5", "chunk:6"]) opener(ref, go)();
  opener(DOC, go, 12)();
  assert.deepEqual(opened, [["node", "concept:3"], ["node", "community:4"], ["entity", "entity:5"], ["chunk", "6"], ["document", 12]]);
  assert.equal(opener(DOC, go), null);
});

test("a cited reference is the button of its number, several in one bracket each their own", () => {
  const [go, opened] = opening();
  const nodes = written(`So [chunk:12, ${DOC}] and [community:4] and [chunk:12].`, go, CITED);
  assert.equal(nodes[0].textContent, "So [1][2] and [3] and [1].");
  const marks = buttons(nodes);
  assert.deepEqual(marks.map((mark) => [mark.className, mark.title, mark.ariaLabel]), [
    ["mark", "Alpha · chunk:12", "Source 1: Alpha · chunk:12"], ["mark", "Alpha", "Source 2: Alpha"],
    ["mark", "community:4", "Source 3: community:4"], ["mark", "Alpha · chunk:12", "Source 1: Alpha · chunk:12"],
  ]);
  for (const mark of marks.slice(0, 3)) mark.onclick();
  assert.deepEqual(opened, [["chunk", "12"], ["document", 7], ["node", "community:4"]]);
});

test("a reference that has no number is shown as it is, a button where it opens", () => {
  const nodes = written(`I read [chunk:12, ${BARE}].`, opening()[0]);
  assert.equal(nodes[0].textContent, `I read [chunk:12][${BARE}].`);
  assert.deepEqual(buttons(nodes).map((mark) => mark.textContent), ["[chunk:12]"]);
});

test("an answer is its text, its sources and what it took", () => {
  const [go, opened] = opening();
  const shown = answered(TURN, go);
  assert.deepEqual(texts(shown), [
    ["answer md", "It is so [1]."],
    ["sources", "Sources: 11. Alpha · chunk:12"],
    ["meta", "9 steps · 32 s · 231k tokens, 200k of them from the cache · epoch 4"],
  ]);
  buttons(shown).at(-1).onclick();
  assert.deepEqual(opened, [["chunk", "12"]]);
  buttons(answered({ ...TURN, answer: { ...TURN.answer, citations: CITED } }, go)).at(-2).onclick();
  assert.deepEqual(opened[1], ["document", 7]);
});

test("an answer is shown before its turn has ended, and one without sources or an epoch says neither", () => {
  const bare = { ...TURN, answer: { ...TURN.answer, text: "No.", citations: [] }, basis: null };
  assert.deepEqual(texts(answered({ ...bare, finished_at: null }, {})), [["answer md", "No."]]);
  assert.deepEqual(texts(answered(bare, {})).at(-1), ["meta", "9 steps · 32 s · 231k tokens, 200k of them from the cache"]);
  assert.equal(answered(bare, {}).length, 2);
  const short = { ...bare, basis: { epoch: null, run_id: null }, usage: { ...TURN.usage, calls: 1 } }; // a corpus without an epoch
  assert.match(texts(answered(short, {})).at(-1)[1], /^1 step · .* from the cache$/);
});

test("an answer cut by its budget, or with sources taken out, says so", () => {
  const said = (rest) => texts(answered({ ...TURN, answer: { ...TURN.answer, ...rest } }, {}))[1];
  assert.deepEqual(said({ partial: true }), ["warned", "The look ended early: it is written from what was found by then."]);
  assert.deepEqual(said({ grounded: false, removed: 2 }), ["warned", "Marks that did not hold were taken out of it: 2."]);
  assert.equal(said({ partial: true, grounded: false, removed: 1 })[1].match(/\./g).length, 2);
});

test("an included note stands in its mark's place with those that continue it, numbered as the answer is", () => {
  const copy = (path, under, title, body) => ({ path, under, title, body });
  const answer = {
    ...TURN.answer, text: "Before.\n\n[[findings/a.md]]\n\nAfter.\n\n[[findings/x.md]]", citations: CITED,
    inclusions: [
      copy("findings/a.md", "findings/a.md", "The list", "| a | b |\n|---|---|\n| 1 | [chunk:12] |"),
      copy("findings/a-2.md", "findings/a.md", "The list, on", "- [community:4]"),
      copy("findings/b.md", "findings/b.md", "Another", "none"),
    ],
  };
  const [text] = answered({ ...TURN, answer }, opening()[0]);
  assert.deepEqual(text.children.map((node) => node.tag), ["p", "section", "p", "p"]);
  const [, held, , missing] = text.children;
  assert.deepEqual(held.children.map((node) => [node.tag, node.textContent]), [["h4", "The list"], ["div", "ab1[1]"], ["h4", "The list, on"], ["ul", "[3]"]]);
  assert.equal(missing.textContent, "[[findings/x.md]]");
});

test("a note is its title with its kind, opened its text with its own sources numbered", () => {
  const note = {
    path: "findings/a.md", type: "finding", title: "A list", description: "What holds", status: "draft", body: `One [chunk:12]. Two [${BARE}].`,
    sources: [{ id: "c12", resource: "chunk:12", title: "Alpha" }, { id: "d", resource: BARE, title: "Beta" }],
  };
  const node = noted(note, opening()[0]);
  assert.equal(node.tag, "details");
  assert.deepEqual(texts(node.children), [
    ["", "A listfinding · draft"], ["meta", "findings/a.md · What holds"], ["md", "One [1]. Two [2]."],
    ["sources", "Sources: 21. Alpha · chunk:122. Beta"],
  ]);
  assert.deepEqual(buttons([node]).map((one) => one.textContent), ["[1]", "1. Alpha · chunk:12"]);
  assert.equal(noted({ ...note, sources: [], body: "None." }, {}).children.length, 3);
  const twice = noted({ ...note, sources: [note.sources[0], { ...note.sources[0], id: "s2" }, note.sources[1]] }, {});
  assert.equal(twice.children[2].textContent, "One [1]. Two [2]."); // one source under two footnotes
  assert.match(twice.children[3].textContent, /^Sources: 2/);
});
