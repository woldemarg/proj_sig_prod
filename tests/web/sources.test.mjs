// A node's place and sources (web/sources.mjs): its level's name, the path down to it, its children's names, its
// documents by share with how many more there are, and a chunk cut out of its document's text by code points; the
// panel's parts and the document's view on the least of a document they need.

import assert from "node:assert/strict";
import { test } from "node:test";

import { showNode } from "../../web/panels.mjs";
import {
  around,
  cut,
  kind,
  lineage,
  more,
  PATH,
  showAround,
  showDocument,
  SOURCES,
} from "../../web/sources.mjs";

const nodes = (entries) => {
  const asked = [];
  const get = async (ref) => {
    asked.push(ref);
    return { node_ref: ref, status: "active", redirect: null, parent: null, counts: {}, ...entries[ref] };
  };
  return { asked, get };
};

test("a level is named by the node's type and a community's level", () => {
  assert.equal(kind({ node_ref: "concept:1", counts: {} }), "Topic");
  assert.equal(kind({ node_ref: "community:1", counts: { level: 1 } }), "Community");
  assert.equal(kind({ node_ref: "community:2", counts: { level: 2 } }), "Domain");
  assert.equal(kind({ node_ref: "chunk:3", counts: {} }), null);
});

test("the path runs from the top down to the node through its parents", async () => {
  const { asked, get } = nodes({
    "concept:7": { parent: "community:5" },
    "community:5": { parent: "community:9", counts: { level: 1 } },
    "community:9": { counts: { level: 2 } },
  });
  const path = await lineage(await get("concept:7"), get);
  assert.deepEqual(
    path.map((n) => n.node_ref),
    ["community:9", "community:5", "concept:7"],
  );
  assert.deepEqual(asked, ["concept:7", "community:5", "community:9"]);
});

test("the path asks for at most PATH parents, a cycle included", async () => {
  const { asked, get } = nodes({
    "community:1": { parent: "community:2" },
    "community:2": { parent: "community:1" },
  });
  const path = await lineage(await get("community:1"), get);
  assert.equal(path.length, PATH + 1);
  assert.equal(asked.length, PATH + 1);
});

test("a chunk is cut out by code points: a character outside the basic plane counts once", () => {
  const text = "a\u{1F600} b\u{1F600}c d";
  // code points: a 😀 ␠ b 😀 c ␠ d → the chunk is "b😀c", points 3 to 6
  assert.deepEqual(cut(text, 3, 6), ["a\u{1F600} ", "b\u{1F600}c", " d"]);
  assert.deepEqual(cut(text, 0, 0), ["", "", text]);
  assert.deepEqual(cut("abc", 1, 99), ["a", "bc", ""]); // past the end: to the end
  assert.deepEqual(cut("abc", 2, 1), ["ab", "", "c"]); // an end before its start: nothing inside
});

test("how many documents are left is the total less those listed", () => {
  assert.equal(more({ items: [{}, {}], total: 7 }), 5);
  assert.equal(more({ items: [], total: 0 }), 0);
});

test("a node's context asks for its path, a community's children and its documents at once", async () => {
  const { get } = nodes({
    "community:5": { parent: "community:9", counts: { level: 1 } },
    "community:9": { counts: { level: 2 } },
  });
  const asked = [];
  const api = {
    node: get,
    map: async ({ parent }) => (asked.push(`map ${parent}`), { nodes: [{ node_ref: "concept:1", title: "t" }] }),
    documents: async (ref, limit) => (asked.push(`documents ${ref} ${limit}`), { items: [], total: 0 }),
    chunk: async (id) => (asked.push(`chunk ${id}`), { chunk_id: id, text: "x" }),
  };
  const found = await around(await get("community:5"), api);
  assert.deepEqual(
    found.path.map((n) => n.node_ref),
    ["community:9", "community:5"],
  );
  assert.deepEqual(
    found.children.map((n) => n.node_ref),
    ["concept:1"],
  );
  assert.deepEqual(asked.sort(), ["documents community:5 10", "map community:5"]);
  assert.equal(SOURCES, 10);
});

test("a topic has no children to list, and its representative chunks come with their text", async () => {
  const detail = { node_ref: "concept:1", parent: null, counts: {}, passport: { medoid_chunks: [{ chunk_id: 4 }] } };
  const asked = [];
  const api = {
    node: async (ref) => (asked.push(ref), {}), // a node without a parent asks for none
    map: async () => (asked.push("map"), { nodes: [] }), // a topic's children are chunks, not listed
    documents: async () => ({ items: [], total: 0 }),
    chunk: async (id) => ({ chunk_id: id, text: "the chunk" }),
  };
  const found = await around(detail, api);
  assert.deepEqual(asked, []);
  assert.equal(found.children, null);
  assert.deepEqual(found.fragments, [{ chunk_id: 4, text: "the chunk" }]);
});

test("a part that fails leaves the rest of the context", async () => {
  const api = {
    node: async () => ({}),
    map: async () => {
      throw new Error("refused");
    },
    documents: async () => ({ items: [], total: 0 }),
    chunk: async () => ({}),
  };
  const found = await around({ node_ref: "community:1", parent: null, counts: { level: 2 } }, api);
  assert.equal(found.children, null);
  assert.deepEqual(found.documents, { items: [], total: 0 });
});

// The least of a document the panels build on: an element's tag, properties, text and children.
function dom() {
  const element = (tag) => ({
    tag,
    children: [],
    append(...c) {
      this.children.push(...c);
    },
    replaceChildren(...c) {
      this.children = c;
    },
    scrollIntoView() {
      this.scrolled = true;
    },
    focus() {
      this.focused = true;
    },
  });
  globalThis.document = { createElement: element };
  return element;
}
const texts = (node) =>
  typeof node === "string" ? [node] : [node.textContent ?? "", ...node.children.flatMap(texts)].filter(Boolean);
const find = (node, tag) =>
  typeof node === "string" ? [] : [...(node.tag === tag ? [node] : []), ...node.children.flatMap((c) => find(c, tag))];

test("a node says its level beside its reference; a path names each parent and leaves out `Part of`", () => {
  const element = dom();
  const opened = [];
  const go = { node: (ref) => opened.push(ref), document: () => {} };
  const domain = { node_ref: "community:9", counts: { level: 2 }, parent: null, status: "active" };
  const alone = showAround({ path: [domain] }, domain, go);
  assert.deepEqual([alone.top, alone.path, alone.level], [[], false, "Domain"]);
  const panel = element("aside");
  showNode(panel, domain, go, alone);
  assert.ok(texts(panel).includes("Domain · community:9 · active"));
  const topic = { node_ref: "concept:7", parent: "community:5", status: "active", counts: {} };
  const path = [domain, { node_ref: "community:5", counts: { level: 1 }, label: "c" }, topic];
  const place = showAround({ path }, topic, go);
  const steps = find(place.top[0], "button");
  assert.deepEqual(steps.map(texts), [["Domain", "community:9"], ["Community", "c"]]);
  steps[1].onclick();
  assert.deepEqual(opened, ["community:5"]);
  showNode(panel, topic, go, place);
  assert.ok(!texts(panel).includes("Part of"));
  showNode(panel, topic, go, {});
  assert.ok(texts(panel).includes("Part of"));
  delete globalThis.document;
});

test("a domain lists its first communities and how many more, and its sources with how many are left", () => {
  dom();
  const opened = [];
  const go = { node: (ref) => opened.push(ref), document: (id) => opened.push(`document ${id}`) };
  const domain = { node_ref: "community:9", counts: { level: 2 } };
  const children = Array.from({ length: SOURCES + 2 }, (_, i) => ({ node_ref: `community:${i}`, title: `c${i}` }));
  const item = (share, document_share, id) => ({ document: { title: `d${id}` }, share, document_share, chunks: 1, chunk_id: id });
  const documents = { items: [item(0.4, 0.2, 1), item(0.1, 0.9, 2)], total: 5 };
  const { body } = showAround({ children, documents }, domain, go);
  const [communities, sources] = body;
  assert.deepEqual(texts(communities).slice(0, 2), [`Communities (${SOURCES + 2})`, "c0"]);
  assert.equal(find(communities, "button").length, SOURCES);
  assert.equal(texts(communities).at(-1), "and 2 more");
  assert.deepEqual(texts(sources).at(-1), "and 3 more");
  assert.match(texts(sources)[1], /^How much of each document is about the domain/);
  assert.equal(texts(sources)[2], "d2"); // by the share of the document, highest first
  assert.equal(texts(sources)[3], "90% of the document · 10% of the domain · 1 chunks");
  const bars = find(sources, "progress").map((bar) => [bar.max, bar.value]);
  assert.deepEqual(bars, [[1, 0.9], [1, 0.2]]);
  find(sources, "button")[1].onclick();
  find(communities, "button")[0].onclick();
  assert.deepEqual(opened, ["document 1", "community:0"]);
  delete globalThis.document;
});

test("the document's view marks the chunk, scrolls to it, and links only an http source", () => {
  const element = dom();
  const panel = element("aside");
  const chunk = (uri, section) => ({
    chunk_id: 4,
    ordinal: 0,
    text: "b\u{1F600}c",
    char_start: 3,
    char_end: 6,
    section,
    document: { title: "t", source_uri: uri },
  });
  const section = { text: "a\u{1F600} b\u{1F600}c d" };
  showDocument(panel, chunk("https://example.org/a", section));
  const [mark] = find(panel, "mark");
  assert.equal(mark.textContent, "b\u{1F600}c");
  assert.ok(mark.scrolled);
  assert.equal(find(panel, "a")[0].href, "https://example.org/a");
  for (const uri of ["javascript:alert(1)", "data:text/html,x", " https://x", null]) {
    showDocument(panel, chunk(uri, section));
    assert.equal(find(panel, "a").length, 0, String(uri));
  }
  const told = () => find(panel, "p")[0].textContent;
  assert.equal(told(), "chunk 4 · part 1");
  showDocument(panel, { ...chunk(null, section), retired: true }); // of a version the document has left
  assert.equal(told(), "chunk 4 · part 1 · retired");
  showDocument(panel, chunk(null, null)); // no section: the chunk's own text, all of it marked
  assert.equal(find(panel, "mark")[0].textContent, "b\u{1F600}c");
  delete globalThis.document;
});

test("a representative chunk that came back empty or failed is left out, and the others keep their text", async () => {
  const passport = { medoid_chunks: [{ chunk_id: 4 }, { chunk_id: 5 }] };
  const detail = { node_ref: "concept:1", parent: null, counts: {}, passport };
  const api = {
    node: async () => ({}),
    map: async () => ({ nodes: [] }),
    documents: async () => ({ items: [], total: 0 }),
    chunk: async (id) => (id === 4 ? null : { chunk_id: id, text: "x" }),
  };
  assert.deepEqual((await around(detail, api)).fragments, [{ chunk_id: 5, text: "x" }]);
  api.chunk = async (id) => {
    if (id === 4) throw new Error("refused");
    return { chunk_id: id, text: "x" };
  };
  assert.deepEqual((await around(detail, api)).fragments, [{ chunk_id: 5, text: "x" }]);
});
