// Where the reader is (web/place.mjs): the address read and written, and the session of each corpus's chat.

import assert from "node:assert/strict";
import { test } from "node:test";

import { address, kept, place } from "../../web/place.mjs";

test("the address names a corpus, its view and the session of its chat, and is written as it is read", () => {
  const places = [
    ["#a", { corpus: "a", view: "map", session: null }],
    ["#a/documents", { corpus: "a", view: "documents", session: null }],
    ["#a/chat", { corpus: "a", view: "chat", session: null }],
    ["#a/chat/s1", { corpus: "a", view: "chat", session: "s1" }],
  ];
  for (const [hash, parts] of places) {
    assert.deepEqual(place(hash), parts);
    assert.equal(address(parts), hash);
  }
  assert.deepEqual(place("#a/other/s1"), { corpus: "a", view: "map", session: null });
  assert.equal(place("").corpus, "");
  assert.equal(address({ corpus: "a", view: "map", session: "s1" }), "#a"); // the map has no session
});

test("a chat's session is kept under its corpus, so that another corpus never opens it", () => {
  const held = new Map();
  const store = { getItem: (key) => held.get(key) ?? null, setItem: (key, id) => held.set(key, id), removeItem: (key) => held.delete(key) };
  kept("a", store).set("s1");
  assert.deepEqual([kept("a", store).get(), kept("b", store).get()], ["s1", null]);
  kept("b", store).remove();
  assert.equal(kept("a", store).get(), "s1");
  kept("a", store).remove();
  assert.equal(kept("a", store).get(), null);
});
