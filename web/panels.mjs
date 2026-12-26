// The side panel (07 §9): a node, a chunk, an entity, search results. Every string that comes from a corpus or a
// model is set as text, never as markup (11 §6, PL-61).

import { held } from "./sse.mjs";

export const FOLLOW = 5; // the successors of a merged node followed at most
export const SEEDS = 20; // the most seeds a subgraph takes (navigation's contract): the chunks an entity's panel lists

// The node `ref` names, through at most FOLLOW merges; a split names several successors and stops there.
export async function follow(ref, get) {
  let detail = await get(ref);
  for (let hop = 0; hop < FOLLOW && detail.status === "merged" && detail.redirect?.length; hop += 1) {
    detail = await get(detail.redirect[0]);
  }
  return detail;
}

// An entity, at most SEEDS chunks that mention it, and the concepts those chunks activate, one hop from them; each
// list says whether its answer's limit cut it.
export async function entity(ref, api) {
  const [detail, mentions] = await Promise.all([follow(ref, api.node), api.neighbors(ref, "MENTIONS", SEEDS)]);
  const seeds = mentions.nodes.map((n) => n.node_ref);
  const around = seeds.length ? await api.subgraph(seeds, 1, ["ACTIVATES"]) : { nodes: [], truncated: false };
  const concepts = around.nodes.filter((n) => n.node_ref.startsWith("concept:"));
  return { detail, chunks: mentions.nodes, concepts, cut: { chunks: mentions.truncated, concepts: around.truncated } };
}

// A node's name: its summary's title, else its passport's first terms, else its label, else its reference.
export function named(detail) {
  const terms = (detail.passport?.top_terms ?? []).slice(0, 3).map((t) => t.term).join(", ");
  return detail.summary?.title || terms || detail.label || detail.node_ref;
}

export function el(tag, text, props = {}) {
  const node = Object.assign(document.createElement(tag), props);
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

export function box(tag, nodes, props) {
  const node = el(tag, null, props);
  node.append(...nodes);
  return node;
}

export const percent = (share) => (share > 0 && share < 0.005 ? "<1%" : `${Math.round(share * 100)}%`);

export const seconds = (ms) => (ms < 50 ? "<0.1 s" : `${(ms / 1000).toFixed(ms < 9950 ? 1 : 0)} s`);
export const thousands = (n) => (n < 1000 ? String(n) : `${Math.round(n / 1000)}k`);

export const button = (text, onclick) => el("button", text, { type: "button", onclick });

export function list(items, render) {
  const ul = el("ul");
  for (const item of items) {
    const li = el("li");
    li.append(render(item));
    ul.append(li);
  }
  return ul;
}

export function section(title, ...children) {
  const part = el("section");
  part.append(el("h3", title), ...children);
  return part;
}

// A node the description service writes a summary for (06 §6.1).
export const summarisable = (detail) => detail.status === "active" && /^(concept|community):/.test(detail.node_ref);

// What a summary's state says beside its text.
const MARKS = {
  fresh: "current",
  stale: "stale: the node has changed since it was written",
  generating: "an earlier text, being written again",
  failed: "an earlier text: writing it again failed",
};

// A mark that cites source `n`, called `name`: a button, or text where nothing is there to `open`.
export const mark = (n, name, open) =>
  Object.assign(open ? button(`[${n}]`, open) : el("span", `[${n}]`), { className: "mark", title: name, ariaLabel: `Source ${n}: ${name}` });

// A description's text, each mark `[n]` in it a button that opens the n-th of its sources (06 §7.5), a document at its
// heaviest chunk in the node or a part's own panel; a mark that names no source, or a document without its chunk, stays
// text. A summary of an earlier version of the prompt has no sources, and its text is shown as it is.
function written({ text, sources }, go) {
  if (!sources) return el("p", text, { className: "text" });
  const page = el("p", undefined, { className: "text" });
  for (const piece of text.split(/(\[\d+\])/)) {
    const source = /^\[\d+\]$/.test(piece) && sources[piece.slice(1, -1) - 1];
    if (!source || (source.ref.startsWith("document:") && !source.chunk_id)) page.append(piece);
    else page.append(mark(piece.slice(1, -1), source.title, () => (source.chunk_id ? go.document(source.chunk_id) : go.node(source.ref))));
  }
  return page;
}

// How much of the node a description's sources hold, by membership.
function coverage(sources) {
  const kind = sources[0].ref.startsWith("document:") ? "documents" : "parts";
  const share = sources.reduce((sum, source) => sum + source.share, 0);
  return `from ${sources.length} of its ${kind}${share ? `, ${percent(share)} of it` : ""}`;
}

// A summary's part of the panel in a state of sse.mjs: the text as it streams, else the summary held with its mark and
// what it was written from, the error a stream ended with, and `refresh` offered once it has ended, which writes an
// `upgradable` one from what its parts have gained; `go` opens a source.
export function showSummary(part, { summary, text, progress, error, ended }, refresh, go) {
  const shown = [el("h3", "Summary")];
  const meta = (line) => el("p", line, { className: "meta" });
  if (text !== null) shown.push(meta("being written…"), el("p", text, { className: "text" }));
  else if (summary) {
    const mark = ended && summary.state === "generating" ? "an earlier text" : MARKS[summary.state] ?? summary.state;
    shown.push(el("h4", summary.title), meta(summary.sources?.length ? `${mark} · ${coverage(summary.sources)}` : mark));
    shown.push(written(summary, go));
  } else if (!ended) shown.push(meta("asking for it…"));
  if (progress && text === null && !ended)
    shown.push(meta(`its parts are written first: ${progress.done} of ${progress.of} texts are done`));
  if (error) shown.push(meta(`No new summary: ${error.message} (${error.code})`));
  const again = summary?.upgradable ? "Write it again from its parts' descriptions" : "Write it again";
  if (ended && refresh) shown.push(button(again, refresh));
  part.replaceChildren(...shown);
}

// A passport's entities by type (06 §5): each type's distinct entities, its mentions per chunk of the node, and its
// leading names as buttons; `least` marks figures that are lower bounds.
function kinds(profile, least, entity) {
  const at = least ? "≥ " : "";
  const table = el("table", null, { className: "kinds" });
  const head = el("tr");
  head.append(...["Type", "Entities", "Per chunk"].map((text) => el("th", text, { scope: "col" })));
  table.append(head);
  for (const kind of profile.labels) {
    const row = el("tr");
    const density = Number(kind.density.toPrecision(2)); // a rare type of a large node is not 0
    row.append(el("th", kind.label, { scope: "row" }), el("td", `${at}${kind.entities}`), el("td", `${at}${density}`));
    const names = el("tr");
    const cell = el("td", null, { colSpan: 3 });
    cell.append(...kind.top.map(entity));
    names.append(cell);
    table.append(row, names);
  }
  return table;
}

// A node's details with the parts of sources.mjs's `showAround` (its `level`, `top` above its name, `body` after its
// summary, the parent left to its `path`); the summary's part, which a stream fills, is returned (empty without one).
export function showNode(panel, detail, go, place = {}) {
  const parts = [...(place.top ?? []), el("h2", named(detail))];
  const said = [place.level, detail.node_ref, detail.status].filter(Boolean).join(" · ");
  parts.push(el("p", said, { className: "meta" }));
  if (detail.redirect?.length) parts.push(section("Became", list(detail.redirect, (ref) => button(ref, () => go.node(ref)))));
  if (detail.parent && !place.path) {
    parts.push(section("Part of", button(detail.parent, () => go.node(detail.parent))));
  }
  const summary = el("section");
  if (detail.summary?.text || summarisable(detail)) {
    showSummary(summary, held(detail.summary), null, go);
    parts.push(summary);
  }
  parts.push(...(place.body ?? []));
  const passport = detail.passport;
  if (passport) {
    parts.push(section("Terms", el("p", passport.top_terms.map((t) => t.term).join(", "))));
    const entity = (e) => button(`${e.form} (${e.chunks})`, () => go.entity(`entity:${e.entity_id}`));
    const profile = passport.entity_profile;
    if (profile?.labels.length) {
      const least = profile.capped && detail.node_ref.startsWith("community:"); // a topic's are counted whole
      parts.push(section("Entities", kinds(profile, least, entity)));
      const why = "≥: at least, since not every topic below gives all its entities";
      if (least) parts.at(-1).append(el("p", why, { className: "meta" }));
    } else if (passport.top_entities.length) {
      parts.push(section("Entities", list(passport.top_entities, entity)));
    }
    const chunk = (c) => button(`chunk ${c.chunk_id}`, () => go.chunk(c.chunk_id));
    if (passport.medoid_chunks.length && !place.chunks) {
      parts.push(section("Representative chunks", list(passport.medoid_chunks, chunk)));
    }
  }
  parts.push(section("Counts", el("pre", JSON.stringify(detail.counts, null, 1))));
  panel.replaceChildren(...parts);
  return summary;
}

export function showChunk(panel, chunk, go) {
  const path = chunk.section?.heading_path?.join(" › ");
  const parts = [
    el("h2", chunk.document.title),
    el("p", `chunk ${chunk.chunk_id}${path ? ` · ${path}` : ""}${chunk.retired ? " · retired" : ""}`, { className: "meta" }),
    el("p", chunk.text, { className: "text" }),
    button("Open in its document", () => go.document(chunk.chunk_id)),
  ];
  const concept = (c) => button(`${c.node_ref} (${c.weight.toFixed(2)})`, () => go.node(c.node_ref));
  if (chunk.concepts.length) parts.push(section("Concepts", list(chunk.concepts, concept)));
  const entity = (e) => button(`${e.label} (${e.link_type})`, () => go.entity(e.node_ref));
  if (chunk.entities.length) parts.push(section("Entities", list(chunk.entities, entity)));
  panel.replaceChildren(...parts);
}

// An entity as `entity` finds it: the chunks that mention it and the concepts of those chunks, each of which may lie
// in another branch.
export function showEntity(panel, { detail, chunks, concepts, cut }, go) {
  const titled = (title, items, more) => (more ? `${title} (the first ${items.length})` : title);
  const chunk = (n) => {
    const id = n.node_ref.split(":")[1];
    return button(n.label ? `chunk ${id} · ${n.label}` : `chunk ${id}`, () => go.chunk(id));
  };
  const concept = (n) => button(n.label || n.node_ref, () => go.node(n.node_ref));
  panel.replaceChildren(
    el("h2", named(detail)),
    el("p", `${detail.node_ref} · ${detail.status}`, { className: "meta" }),
    section(titled("Chunks that mention it", chunks, cut.chunks), list(chunks, chunk)),
    section(titled("Concepts of those chunks", concepts, cut.concepts), list(concepts, concept)),
  );
}

export function showResults(panel, found, go) {
  const result = (r) => button(`${r.rank}. ${r.snippet}`, () => go.chunk(r.chunk_id));
  panel.replaceChildren(el("h2", `Search: ${found.results.length} (${found.mode_used})`), list(found.results, result));
}
