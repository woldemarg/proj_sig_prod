// The panels (web/panels.mjs): a successor followed a bounded number of times, a node's name, and no string set as
// markup anywhere in the application (11 §6, PL-61).

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { FOLLOW, follow, named } from "../../web/panels.mjs";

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
