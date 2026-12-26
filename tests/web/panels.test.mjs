// The panels (web/panels.mjs): a successor followed a bounded number of times, a node's name, a summary as it streams,
// and no string set as markup anywhere in the application (11 §6, PL-61).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  entity,
  FOLLOW,
  follow,
  named,
  percent,
  SEEDS,
  showEntity,
  showNode,
  showSummary,
  summarisable,
} from "../../web/panels.mjs";

const WEB = new URL("../../web/", import.meta.url);

function nodes(entries) {
  const asked = [];
  const get = async (ref) => {
    asked.push(ref);
    return { node_ref: ref, status: "active", redirect: null, ...entries[ref] };
  };
  return { asked, get };
}

test("a merged node is followed to its successor", async () => {
  const { asked, get } = nodes({ "concept:1": { status: "merged", redirect: ["concept:2"] } });
  assert.equal((await follow("concept:1", get)).node_ref, "concept:2");
  assert.deepEqual(asked, ["concept:1", "concept:2"]);
});

test("a chain of merges is followed at most FOLLOW times, a cycle included", async () => {
  const { asked, get } = nodes({
    "concept:1": { status: "merged", redirect: ["concept:2"] },
    "concept:2": { status: "merged", redirect: ["concept:1"] },
  });
  const detail = await follow("concept:1", get);
  assert.equal(asked.length, FOLLOW + 1);
  assert.equal(detail.status, "merged");
});

test("a split is not followed: its successors are the reader's choice", async () => {
  const { get } = nodes({ "community:1": { status: "split", redirect: ["community:2", "community:3"] } });
  assert.equal((await follow("community:1", get)).node_ref, "community:1");
});

// A client whose entity is mentioned by `mentioned` chunks, each of which activates two concepts.
function mentions(mentioned) {
  const calls = [];
  const api = {
    node: async (ref) => ({ node_ref: ref, status: "active", redirect: null }),
    neighbors: async (ref, relation, limit) => {
      calls.push(["neighbors", ref, relation, limit]);
      const count = Math.min(mentioned, limit);
      const nodes = Array.from({ length: count }, (_, i) => ({ node_ref: `chunk:${i + 1}`, label: "a document" }));
      return { nodes, truncated: mentioned > limit };
    },
    subgraph: async (seeds, hops, relations) => {
      calls.push(["subgraph", seeds, hops, relations]);
      const concepts = seeds.flatMap((seed) => [1, 2].map((k) => ({ node_ref: `concept:${seed.split(":")[1]}${k}` })));
      return { nodes: [...seeds.map((node_ref) => ({ node_ref })), ...concepts], truncated: false };
    },
  };
  return { api, calls };
}

test("an entity of many chunks lists the first SEEDS of them and their concepts, one hop away", async () => {
  const { api, calls } = mentions(250);
  const found = await entity("entity:9", api);
  assert.equal(SEEDS, 20);
  assert.equal(found.detail.node_ref, "entity:9");
  assert.equal(found.chunks.length, SEEDS);
  assert.equal(found.concepts.length, 2 * SEEDS);
  assert.ok(found.concepts.every((n) => n.node_ref.startsWith("concept:")));
  assert.deepEqual(found.cut, { chunks: true, concepts: false });
  assert.deepEqual(calls[0], ["neighbors", "entity:9", "MENTIONS", SEEDS]);
  assert.deepEqual(calls[1].slice(2), [1, ["ACTIVATES"]]);
  assert.deepEqual(calls[1][1], found.chunks.map((n) => n.node_ref));
});

test("an entity no chunk mentions asks for no subgraph", async () => {
  const { api, calls } = mentions(0);
  const found = await entity("entity:9", api);
  assert.deepEqual([found.chunks, found.concepts, found.cut], [[], [], { chunks: false, concepts: false }]);
  assert.equal(calls.length, 1);
});

test("a node's name is its title, else its first terms, else its label, else its reference", () => {
  const terms = [{ term: "alpha" }, { term: "beta" }, { term: "gamma" }, { term: "delta" }];
  const detail = { node_ref: "concept:1", label: "a label", passport: { top_terms: terms }, summary: { title: "T" } };
  assert.equal(named(detail), "T");
  assert.equal(named({ ...detail, summary: null }), "alpha, beta, gamma");
  assert.equal(named({ ...detail, summary: null, passport: null }), "a label");
  assert.equal(named({ node_ref: "entity:2", label: null, passport: null, summary: null }), "entity:2");
});

test("the application sets no string as markup and runs no string as code", () => {
  const sinks = /innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|setAttribute\(\s*["']on/;
  const files = readdirSync(WEB).filter((name) => /\.(mjs|html)$/.test(name));
  assert.ok(files.includes("app.mjs") && files.includes("index.html"));
  for (const name of files) assert.doesNotMatch(readFileSync(new URL(name, WEB), "utf8"), sinks, name);
  const page = readFileSync(new URL("index.html", WEB), "utf8");
  assert.doesNotMatch(page, /<script(?![^>]*\bsrc=)|\son\w+=|\sstyle=|<style/, "inline script or style in the page");
});

test("every element the application asks the page for by a name is there", () => {
  const page = readFileSync(new URL("index.html", WEB), "utf8");
  const asked = [...readFileSync(new URL("app.mjs", WEB), "utf8").matchAll(/\$\("([\w-]+)"\)/g)].map((m) => m[1]);
  assert.ok(asked.length > 20);
  assert.deepEqual(asked.filter((id) => !page.includes(` id="${id}"`)), []);
});

test("every module of the page parses, the one no test imports included", () => {
  for (const name of readdirSync(WEB).filter((name) => name.endsWith(".mjs"))) {
    const { status, stderr } = spawnSync(process.execPath, ["--check", fileURLToPath(new URL(name, WEB))]);
    assert.equal(status, 0, `${name}: ${stderr}`);
  }
});

// The least of an element the panels need, and its text with its children's, in order.
const element = (tag) => ({
  tag,
  children: [],
  append(...c) {
    this.children.push(...c);
  },
  replaceChildren(...c) {
    this.children = c;
  },
});
const said = (node) => [node.textContent, ...node.children.flatMap(said)].filter((text) => text !== undefined);

test("a node's entities are a table by type, a community's lower bounds marked, else the leading entities", () => {
  globalThis.document = { createElement: element };
  const name = (entity_id, form) => ({ entity_id, form, chunks: 2, of_item: 1 });
  const labels = [
    { label: "a", entities: 12, chunks: 30, density: 1.5, top: [name(7, "<b>x</b>"), name(8, "y")] },
    { label: "b", entities: 1, chunks: 1, density: 0.00213, top: [name(9, "z")] },
  ];
  const passport = { top_terms: [], medoid_chunks: [], top_entities: [name(1, "bridge")] };
  const asked = [];
  const go = { entity: (ref) => asked.push(ref) };
  const entities = (node_ref, entity_profile) => {
    const panel = element("aside");
    showNode(panel, { node_ref, status: "merged", counts: {}, passport: { ...passport, entity_profile } }, go);
    return panel.children.find((part) => part.children[0]?.textContent === "Entities");
  };
  const topic = entities("concept:1", { entities: 13, capped: true, labels });
  const rows = ["a", "12", "1.5", "<b>x</b> (2)", "y (2)", "b", "1", "0.0021", "z (2)"];
  assert.deepEqual(said(topic), ["Entities", "Type", "Entities", "Per chunk", ...rows]);
  const buttons = (node) => (node.tag === "button" ? [node] : node.children.flatMap(buttons));
  for (const button of buttons(topic)) button.onclick();
  assert.deepEqual(asked, ["entity:7", "entity:8", "entity:9"]);
  const least = said(entities("community:2", { entities: 13, capped: true, labels }));
  assert.deepEqual([least[5], least[6], least[10], least[11]], ["≥ 12", "≥ 1.5", "≥ 1", "≥ 0.0021"]);
  assert.match(least.at(-1), /^≥: at least/);
  assert.ok(!said(entities("community:2", { entities: 13, capped: false, labels })).join().includes("≥"));
  for (const none of [null, { entities: 0, capped: false, labels: [] }]) {
    assert.deepEqual(said(entities("concept:1", none)), ["Entities", "bridge (2)"]);
  }
  delete globalThis.document;
});

test("an entity's panel names each topic, and one without a name by its reference", () => {
  globalThis.document = { createElement: element };
  const concepts = [{ node_ref: "concept:3", label: "tides, moon, sea" }, { node_ref: "concept:4", label: null }];
  const panel = element("aside");
  showEntity(panel, { detail: { node_ref: "entity:1", status: "active" }, chunks: [], concepts, cut: {} }, {});
  assert.deepEqual(said(panel).slice(-3), ["Concepts of those chunks", "tides, moon, sea", "concept:4"]);
  delete globalThis.document;
});

test("a summary's part shows the streamed text, else the summary and its mark, the error, a refresh once ended", () => {
  globalThis.document = { createElement: element }; // the least of a document the panels need
  const part = element("section");
  const shown = () => part.children.slice(1).map((c) => c.textContent);
  const stale = { title: "T", text: "Old.", state: "stale" };
  const refresh = () => {};
  showSummary(part, { summary: null, text: null, error: null, ended: false }, refresh);
  assert.deepEqual(shown(), ["asking for it…"]);
  const progress = { done: 9, of: 13 };
  const first = "its parts are written first: 9 of 13 texts are done";
  showSummary(part, { summary: null, text: null, progress, error: null, ended: false }, refresh);
  assert.deepEqual(shown(), ["asking for it…", first]);
  showSummary(part, { summary: stale, text: null, progress, error: null, ended: false }, refresh);
  assert.equal(shown().at(-1), first);
  showSummary(part, { summary: stale, text: "New", progress, error: null, ended: false }, refresh);
  assert.deepEqual(shown(), ["being written…", "New"]);
  const error = { code: "upstream_error", message: "failed" };
  showSummary(part, { summary: stale, text: null, progress, error, ended: true }, refresh);
  const mark = "stale: the node has changed since it was written";
  assert.deepEqual(shown(), ["T", mark, "Old.", "No new summary: failed (upstream_error)", "Write it again"]);
  assert.equal(part.children.at(-1).onclick, refresh);
  const earlier = { ...stale, state: "generating" }; // a waiting stream's, or a failed row's kept text
  showSummary(part, { summary: earlier, text: null, error: null, ended: false }, refresh);
  assert.equal(shown()[1], "an earlier text, being written again");
  showSummary(part, { summary: earlier, text: null, error, ended: true }, refresh);
  assert.equal(shown()[1], "an earlier text");
  showSummary(part, { summary: null, text: null, error: { code: "conflict", message: "none" }, ended: true }, null);
  assert.deepEqual(shown(), ["No new summary: none (conflict)"]);
  delete globalThis.document;
});

test("a share under half a percent shows as less than one", () => {
  assert.deepEqual([0, 0.004, 0.005, 0.171].map(percent), ["0%", "<1%", "1%", "17%"]);
});

test("a description's marks open its sources, its line says how much of the node they hold, and it can gain more", () => {
  globalThis.document = { createElement: element };
  const part = element("section");
  const opened = [];
  const go = { node: (ref) => opened.push(ref), document: (id) => opened.push(id) };
  const shown = (sources, more = {}) => {
    const text = "What it is.\n\nOne [1]. Both [1]x1x[2], and [3].";
    const summary = { title: "T", text, state: "fresh", sources, ...more };
    showSummary(part, { summary, text: null, error: null, ended: true }, () => {}, go);
    return part.children.slice(2); // the mark's line, the text and the refresh
  };
  const parts = [
    { ref: "concept:1", title: "First", share: 0.25, as: "description" },
    { ref: "concept:2", title: "Second", share: 0.33, as: "passport" },
  ];
  const [line, page, again] = shown(parts, { upgradable: true });
  assert.equal(line.textContent, "current · from 2 of its parts, 58% of it");
  assert.equal(page.children.map((c) => c.textContent ?? c).join(""), "What it is.\n\nOne [1]. Both [1]x1x[2], and [3].");
  const marks = page.children.filter((c) => c.tag === "button"); // `[3]` names no source, `x1x` is no mark
  assert.deepEqual(marks.map((m) => [m.textContent, m.title]), [["[1]", "First"], ["[1]", "First"], ["[2]", "Second"]]);
  assert.equal(marks[2].ariaLabel, "Source [2]: Second");
  marks[2].onclick();
  assert.deepEqual(opened, ["concept:2"]);
  assert.equal(again.textContent, "Write it again from its parts' descriptions");
  const [documents, , plain] = shown([{ ref: "document:d", title: "Text", share: 0, chunk_id: 7 }]);
  assert.equal(documents.textContent, "current · from 1 of its documents"); // of representative chunks: no share
  assert.equal(plain.textContent, "Write it again");
  const panel = element("aside"); // a node's panel shows them too, a document at its chunk
  const summary = { title: "T", text: "One [1].", state: "fresh", sources: [{ ref: "document:d", chunk_id: 7, share: 0 }] };
  showNode(panel, { node_ref: "concept:3", status: "merged", counts: {}, passport: null, summary }, go);
  const buttons = (node) => (node.tag === "button" ? [node] : (node.children ?? []).flatMap(buttons));
  buttons(panel).find((mark) => mark.textContent === "[1]").onclick();
  assert.deepEqual(opened, ["concept:2", 7]);
  const [, closed] = shown([{ ref: "document:d", title: "Text", share: 0.5 }]); // written before a source had its chunk
  assert.deepEqual([closed.children.some((c) => c.tag === "button"), closed.children.includes("[1]")], [false, true]);
  assert.equal(shown([])[0].textContent, "current");
  const [earlier, whole] = shown(null); // an earlier version's text, without sources
  assert.equal(earlier.textContent, "current");
  assert.deepEqual([whole.textContent.includes("[1]"), whole.children.length], [true, 0]);
  delete globalThis.document;
});

test("only an active concept or community has a summary written", () => {
  assert.ok(summarisable({ node_ref: "community:4", status: "active" }));
  assert.ok(!summarisable({ node_ref: "concept:3", status: "merged" }));
  assert.ok(!summarisable({ node_ref: "entity:5", status: "active" }));
});
