// What the agent wrote for a reader (docs/plans/agent-service.md, decisions 14 and 17): a text with its references as
// buttons, an answer with its included notes, its sources and what it took, and a note.

import { markdown } from "./markdown.mjs";
import { box, button, el, list, mark, seconds, thousands } from "./panels.mjs";
import { count } from "./start.mjs";

// What opens a reference in the details; a document opens at `chunk`, one of its own that was read, and without one
// it has nothing to open.
export function opener(ref, go, chunk) {
  const [kind, id] = ref.split(":");
  if (kind === "document") return chunk ? () => go.document(chunk) : null;
  if (kind === "chunk") return () => go.chunk(id);
  return () => (kind === "entity" ? go.entity(ref) : go.node(ref));
}

// `text` for a reference: a button where it opens, a text where it does not.
export function link(text, ref, go, chunk) {
  const open = opener(ref, go, chunk);
  return open ? button(text, open) : el("span", text);
}

// A reference by its title; a document's own id says nothing to a reader.
export const titled = ({ ref, title }) => (!title ? ref : ref.startsWith("document:") ? title : `${title} · ${ref}`);

// A text's nodes, each reference of it a mark: by its number where `citations` give one, else as it is written.
export function written(text, go, citations = [], placed) {
  const known = new Map(citations.map((one) => [one.ref, one]));
  const cite = (ref) => {
    const { n = ref, title = null, chunk_id: chunk } = known.get(ref) ?? {};
    return mark(n, titled({ ref, title }), opener(ref, go, chunk));
  };
  return markdown(text, cite, placed);
}

function sources(citations, go) {
  if (!citations.length) return [];
  const source = (one) => link(`${one.n}. ${titled(one)}`, one.ref, go, one.chunk_id);
  return [box("details", [el("summary", `Sources: ${citations.length}`), list(citations, source)], { className: "sources" })];
}

// What a turn took, once it has ended.
function took({ usage, basis, started_at: from, finished_at: to }) {
  if (!to) return [];
  const tokens = `${thousands(usage.prompt_tokens + usage.completion_tokens)} tokens, ${thousands(usage.cached_prompt_tokens)} of them from the cache`;
  const parts = [count(usage.calls, "step"), seconds(Date.parse(to) - Date.parse(from)), tokens];
  if (basis && basis.epoch !== null) parts.push(`epoch ${basis.epoch}`);
  return [el("p", parts.join(" · "), { className: "meta" })];
}

// A turn's answer. A line that names a note is replaced by the copies the answer holds of it (13 §6).
export function answered(turn, go) {
  const { text, citations, inclusions, grounded, removed, partial } = turn.answer;
  const placed = (path) => {
    const copies = inclusions.filter((one) => one.under === path);
    const shown = copies.flatMap((one) => [el("h4", one.title), ...written(one.body, go, citations)]);
    return copies.length ? box("section", shown, { className: "included" }) : null;
  };
  const warned = [];
  if (partial) warned.push("The look ended early: it is written from what was found by then.");
  if (!grounded) warned.push(`Marks that did not hold were taken out of it: ${removed}.`);
  return [
    box("div", written(text, go, citations, placed), { className: "answer md" }),
    ...(warned.length ? [el("p", warned.join(" "), { className: "warned" })] : []),
    ...sources(citations, go),
    ...took(turn),
  ];
}

// A note of the workspace, closed: its title and its kind; opened, its text, its own sources numbered.
export function noted({ path, type, title, description, status, body, sources: held }, go) {
  const each = [...new Map(held.map((one) => [one.resource, one])).values()]; // one may stand under two footnotes
  const citations = each.map((one, at) => ({ n: at + 1, ref: one.resource, title: one.title }));
  return box("details", [
    box("summary", [el("b", title), el("span", `${type} · ${status}`, { className: "meta" })]),
    el("p", `${path} · ${description}`, { className: "meta" }),
    box("div", written(body, go, citations), { className: "md" }),
    ...sources(citations, go),
  ]);
}
