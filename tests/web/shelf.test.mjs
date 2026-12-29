// The chat's two drawers (web/shelf.mjs): the reader's conversations, opened and deleted, and the notes of the one shown.

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { ApiError } from "../../web/api.mjs";
import { shelf } from "../../web/shelf.mjs";
import { all, element, page } from "./dom.mjs";

beforeEach(page);

const session = (id, title, at = "2026-12-25T10:00:00Z") => ({ session_id: id, title, created_at: "2026-12-24T10:00:00Z", last_turn_at: at });
const note = (path, title) => ({ path, title, type: "finding", description: "", status: "draft", body: "It is.", sources: [] });

// The drawers over `api`; what was asked and done, and the lines of a drawer.
function drawers(api, { on = "s1", sure = true } = {}) {
  const done = [];
  const held = { on };
  const part = (name) => element("div", { hidePopover: () => done.push(`${name} closed`), focus: () => done.push(`${name} in focus`) });
  const parts = Object.fromEntries(["sessions", "notes"].map((name) => [name, part(name)]));
  const calls = Object.fromEntries(
    Object.entries(api).map(([name, answer]) => [name, async (...given) => (done.push([name, ...given]), answer(...given))]),
  );
  const chat = { session: () => held.on, open: (id) => done.push(["open", id]), fresh: () => done.push(["fresh"]) };
  const both = shelf(parts, { go: {}, failed: (error) => done.push(error.status), sure: () => sure });
  const one = Object.fromEntries(Object.entries(both).map(([name, fill]) => [name, () => fill({ api: calls, chat })]));
  const buttons = () => all(parts.sessions, (node) => node.tag === "button");
  return { ...parts, one, both, chat, done, held, buttons, lines: (name) => parts[name].children.map((node) => node.textContent) };
}

test("the conversations are listed as they come, the one shown marked, one without a question named", async () => {
  const it = drawers({ sessions: async () => ({ items: [session("s2", "What is beta?"), session("s1", null, null)], next_cursor: null }) });
  const asking = it.one.sessions();
  assert.deepEqual(it.lines("sessions"), ["asking for them…"]);
  await asking;
  const [about, list] = it.sessions.children;
  assert.match(about.textContent, /same token/); // who else sees them (O-5)
  assert.equal(it.sessions.children.length, 2);
  assert.deepEqual(it.buttons().map((one) => one.textContent), ["What is beta?", "Delete", "Nothing asked yet", "Delete"]);
  assert.deepEqual(it.buttons().map((one) => one.ariaCurrent), [undefined, undefined, "true", undefined]);
  assert.match(list.children[0].textContent, /25 Dec 2026/);
  assert.match(list.children[1].textContent, /24 Dec 2026/); // one that was never asked, by when it was opened
  assert.equal(it.buttons()[1].ariaLabel, "Delete “What is beta?”");
});

test("a conversation is opened by its name, and the drawer closes", async () => {
  const it = drawers({ sessions: async () => ({ items: [session("s2", "Beta?")], next_cursor: null }) });
  await it.one.sessions();
  it.buttons()[0].onclick();
  assert.deepEqual(it.done.slice(1), ["sessions closed", ["open", "s2"]]);
});

test("a conversation is deleted once the reader is sure, and the one shown makes room for a new one", async () => {
  const items = [session("s1", "Alpha?"), session("s2", "Beta?")];
  const api = { sessions: async () => ({ items: [...items], next_cursor: null }), forget: async (id) => void items.splice(items.findIndex((one) => one.session_id === id), 1) };
  const unsure = drawers(api, { sure: false });
  await unsure.one.sessions();
  await unsure.buttons()[1].onclick();
  assert.equal(unsure.done.length, 1);
  const it = drawers(api);
  await it.one.sessions();
  await it.buttons()[3].onclick(); // another than the one shown
  assert.deepEqual(it.done.slice(1), [["forget", "s2"], ["sessions"], "sessions in focus"]); // the button pressed is gone
  await it.buttons()[1].onclick();
  assert.deepEqual(it.done.slice(4), [["forget", "s1"], ["fresh"], ["sessions"], "sessions in focus"]);
  assert.deepEqual(it.lines("sessions").at(-1), "No conversation yet.");
});

test("a conversation that someone else has deleted goes as one deleted here", async () => {
  const items = [session("s1", "Alpha?"), session("s2", "Beta?")];
  const errors = [new ApiError(404, "not_found", "no such session"), new ApiError(503, "dependency_unavailable", "later")];
  const forget = async () => { throw items.shift() && errors.shift(); };
  const it = drawers({ sessions: async () => ({ items: [...items], next_cursor: null }), forget });
  await it.one.sessions();
  await it.buttons()[1].onclick();
  assert.deepEqual(it.done.slice(1, 4), [["forget", "s1"], ["fresh"], ["sessions"]]);
  assert.equal(it.buttons()[0].textContent, "Beta?");
  await it.buttons()[1].onclick(); // any other failure is told
  assert.match(it.lines("sessions")[0], /later/);
});

test("more conversations than one answer holds are said to be more", async () => {
  const it = drawers({ sessions: async () => ({ items: [session("s1", "Alpha?")], next_cursor: "1.a" }) });
  await it.one.sessions();
  assert.equal(it.lines("sessions").at(-1), "The latest 1 are shown.");
});

test("the notes are those of the conversation shown, and one without any says when they come", async () => {
  const it = drawers({ notes: async () => ({ notes: [note("plan.md", "The plan"), note("findings/a.md", "A list")] }) });
  await it.one.notes();
  assert.deepEqual(it.done, [["notes", "s1"]]);
  assert.deepEqual(it.notes.children.map((node) => [node.tag, node.children[0].children[0].textContent]), [["details", "The plan"], ["details", "A list"]]);
  const none = drawers({ notes: async () => ({ notes: [] }) });
  await none.one.notes();
  assert.match(none.lines("notes")[0], /^No notes yet/);
  none.held.on = null;
  await none.one.notes();
  assert.equal(none.done.length, 1); // nothing to ask for
  assert.match(none.lines("notes")[0], /^No notes yet/);
});

test("a plan that holds no line yet is not among the notes", async () => {
  const plan = (body) => ({ ...note("plan.md", "The plan"), type: "plan", body });
  const bare = "## Found\n\n## Looked, and found nothing\n\n## Left to look at";
  const shown = async (...held) => {
    const it = drawers({ notes: async () => ({ notes: held }) });
    await it.one.notes();
    return it.notes.children.map((node) => (node.tag === "details" ? node.children[0].children[0].textContent : node.textContent));
  };
  assert.deepEqual(await shown(plan(bare), note("findings/a.md", "A list")), ["A list"]);
  assert.match((await shown(plan(bare)))[0], /^No notes yet/);
  for (const line of ["- `search` gave none", "Some.", "#5 is read"]) {
    assert.deepEqual(await shown(plan(bare.replace("nothing\n", `nothing\n\n${line}\n`))), ["The plan"], line);
  }
  assert.deepEqual(await shown({ ...note("findings/b.md", "Begun"), body: "## Found" }), ["Begun"]); // of the plan alone
});

test("a drawer that cannot be filled says why, a refused token ends the page's session", async () => {
  const errors = [new TypeError("no network"), new ApiError(404, "not_found", "no such session"), new ApiError(401, "unauthenticated", "no")];
  const it = drawers({ notes: async () => { throw errors.shift(); } });
  await it.one.notes();
  assert.deepEqual(it.lines("notes"), ["The service cannot be reached."]);
  await it.one.notes();
  assert.match(it.lines("notes")[0], /no longer kept/);
  await it.one.notes();
  assert.equal(it.done.at(-1), 401);
});

test("an answer that comes after a later asking is not shown", async () => {
  const slow = [];
  const it = drawers({ notes: () => new Promise((done) => slow.push(done)) });
  const [first, second] = [it.one.notes(), it.one.notes()];
  slow[1]({ notes: [note("a.md", "The later")] });
  await second;
  slow[0]({ notes: [note("b.md", "The earlier")] });
  await first;
  assert.equal(it.notes.children.length, 1);
  assert.match(it.notes.textContent, /^The later/);
  const late = it.one.notes();
  await it.both.notes({ api: { notes: async () => ({ notes: [note("c.md", "Another corpus's")] }) }, chat: it.chat });
  slow[2]({ notes: [note("d.md", "The earlier")] });
  await late;
  assert.match(it.notes.textContent, /^Another corpus's/); // the drawers are the page's, whatever map is open
});
