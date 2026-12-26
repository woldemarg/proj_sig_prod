// The Markdown of an answer and of a note as nodes (web/markdown.mjs): what it knows is drawn, the rest stays text.

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { markdown } from "../../web/markdown.mjs";
import { element, page } from "./dom.mjs";

beforeEach(page);

const DOCUMENT = "document:0f8fad5b-d9cb-469f-a165-70867728950e";
// A text's nodes as nested lists: a text by itself, an element by its tag and its children.
const shape = (node) => (node.tag === "#text" ? node.said : [node.tag, ...node.children.map(shape)]);
const drawn = (text, cite = (ref) => `<${ref}>`, placed) => markdown(text, cite, placed).map(shape);

test("a paragraph keeps its line breaks, and a blank line begins another", () => {
  assert.deepEqual(drawn("One line\nand the next.\n\n\nAnother.\n"), [["p", "One line\nand the next."], ["p", "Another."]]);
  assert.deepEqual(drawn(""), []);
});

test("a heading is a level or two under the page's own", () => {
  assert.deepEqual(drawn("# One\n### Three ##\n###### Six\ntext"), [["h3", "One"], ["h5", "Three"], ["h6", "Six"], ["p", "text"]]);
  assert.deepEqual(drawn("#nothing"), [["p", "#nothing"]]);
  assert.deepEqual(drawn("Here it is:\n# One ## \n# #\nC #"), [["p", "Here it is:"], ["h3", "One"], ["h3", "#"], ["p", "C #"]]);
});

test("bold, italic and code stand in a line, one in another, and a lone sign is text", () => {
  assert.deepEqual(drawn("a **b *c* d** `e **f**` *g*"), [["p", "a ", ["strong", "b ", ["em", "c"], " d"], " ", ["code", "e **f**"], " ", ["em", "g"]]]);
  for (const text of ["2 * 3 * 4, a*b*c, ** c **, `d", "*a*b", "a*b* c", "*м*с", "5 м*с, 3 К*с"]) assert.deepEqual(drawn(text), [["p", text]]);
  assert.deepEqual(drawn("***a*** **b *c***"), [["p", ["strong", ["em", "a"]], " ", ["strong", "b ", ["em", "c"]]]]);
});

test("a run of asterisks is text, however long", () => {
  for (const long of [4, 5, 6, 10, 16000]) assert.deepEqual(drawn(`Rated: ${"*".repeat(long)}`), [["p", `Rated: ${"*".repeat(long)}`]]);
  assert.deepEqual(drawn("**a** ***** **b**"), [["p", ["strong", "a"], " ***** ", ["strong", "b"]]]);
});

test("a list holds its items, their further lines, and a list inside one", () => {
  assert.deepEqual(drawn("- a **b**\n- c\n  goes on\n  1. d\n  2. e\n\n- f\n\nafter"), [
    ["ul", ["li", "a ", ["strong", "b"]], ["li", ["p", "c\ngoes on"], ["ol", ["li", "d"], ["li", "e"]]], ["li", "f"]],
    ["p", "after"],
  ]);
  assert.deepEqual(drawn("Before:\n* a\n+ b"), [["p", "Before:"], ["ul", ["li", "a"], ["li", "b"]]]);
  assert.deepEqual(drawn("- a\n  - b\n    - c\n- d\n\n  of its own"), [
    ["ul", ["li", ["p", "a"], ["ul", ["li", ["p", "b"], ["ul", ["li", "c"]]]]], ["li", ["p", "d"], ["p", "of its own"]]],
  ]);
});

test("an ordered list keeps the number it begins with, and is another list than a plain one", () => {
  const [first, second] = markdown("3. a\n4) b\n- c", String);
  assert.deepEqual([first.tag, first.start, first.children.length, second.tag], ["ol", 3, 2, "ul"]);
  assert.deepEqual(drawn("It opened in\n2019. A year on\n1. a"), [["p", "It opened in\n2019. A year on"], ["ol", ["li", "a"]]]);
});

test("a table has its head and its rows, a bar in a cell escaped, a short row filled", () => {
  assert.deepEqual(drawn("Before\n| a | **b** |\n|---|:-:|\n| 1 \\| 2 | [chunk:7] |\n| 3 |\nafter"), [
    ["p", "Before"],
    ["div", ["table",
      ["thead", ["tr", ["th", "a"], ["th", ["strong", "b"]]]],
      ["tbody", ["tr", ["td", "1 | 2"], ["td", "<chunk:7>"]], ["tr", ["td", "3"], ["td"]]],
    ]],
    ["p", "after"],
  ]);
  assert.deepEqual(drawn("a | b\nc | d"), [["p", "a | b\nc | d"]]); // no rule under a head: no table
  const cells = (row) => drawn(`| a | b |\n|---|---|\n${row}`)[0][1][2][1].slice(1).map(([, ...said]) => said);
  assert.deepEqual(drawn("| a | b | c |\n|---|---|---|\n| 1 |")[0][1][2][1], ["tr", ["td", "1"], ["td"], ["td"]]);
  assert.deepEqual(cells("| 1 | 2 | [chunk:7] |"), [["1"], ["2 | ", "<chunk:7>"]]); // more than its head has: none is lost
});

test("a block of code is as it is written, to its end or the text's", () => {
  assert.deepEqual(drawn("```py\n# a\n\n**b**\n```\nc"), [["pre", ["code", "# a\n\n**b**"]], ["p", "c"]]);
  assert.deepEqual(drawn("```\na"), [["pre", ["code", "a"]]]);
  assert.deepEqual(drawn("Here it is:\n```\na\n```"), [["p", "Here it is:"], ["pre", ["code", "a"]]]);
  assert.deepEqual(drawn("```a``` is\none line"), [["p", "``", ["code", "a"], "`` is\none line"]]); // no fence
});

test("a bracket of references gives each its own mark, and any other bracket is text", () => {
  assert.deepEqual(drawn(`a [chunk:12, ${DOCUMENT}] and **b [community:3]**`), [
    ["p", "a ", "<chunk:12>", `<${DOCUMENT}>`, " and ", ["strong", "b ", "<community:3>"]],
  ]);
  const text = "[3] [chunk:0] [chunk:1,chunk:2] [chunk:1 and more] [a](http://b) [^c1] [document:88]";
  assert.deepEqual(drawn(text), [["p", text]]);
});

test("a line that names what stands in its place is replaced by it, and one that names nothing is text", () => {
  const placed = (path) => (path === "a/b.md" ? element("section") : null);
  assert.deepEqual(drawn("Before\n[[a/b.md]]\nafter [[a/b.md]]\n\n[[c.md]]", String, placed), [
    ["p", "Before"], ["section"], ["p", "after [[a/b.md]]"], ["p", "[[c.md]]"],
  ]);
});

test("a text that repeats itself is drawn in the time of any other", () => {
  const long = 20000;
  const texts = [`# a${" ".repeat(long)}b`, "**a ".repeat(long / 4), `|--|--${" ".repeat(long)}x|`, `# a${" #".repeat(long / 2)} b`, "*a ".repeat(long / 3)];
  const from = performance.now();
  for (const text of texts) drawn(`a | b\n${text}`);
  assert.ok(performance.now() - from < 500, `${performance.now() - from} ms`);
});

test("markup of a corpus or a model is text", () => {
  assert.deepEqual(drawn("<b>a</b> <script>x</script> &amp;"), [["p", "<b>a</b> <script>x</script> &amp;"]]);
});
