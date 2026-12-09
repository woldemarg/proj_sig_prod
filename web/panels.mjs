// The side panel (07 §9): a node, a chunk, an entity, search results. Every string that comes from a corpus or a
// model is set as text, never as markup (11 §6, PL-61).

export const FOLLOW = 5; // the successors of a merged node followed at most

// The node `ref` names, through at most `hops` merges; a split names several successors and stops there.
export async function follow(ref, get, hops = FOLLOW) {
  let detail = await get(ref);
  for (let hop = 0; hop < hops && detail.status === "merged" && detail.redirect?.length; hop += 1) {
    detail = await get(detail.redirect[0]);
  }
  return detail;
}

// A node's name: its summary's title, else its passport's first terms, else its label, else its reference.
export function named(detail) {
  const terms = (detail.passport?.top_terms ?? []).slice(0, 3).map((t) => t.term).join(", ");
  return detail.summary?.title || terms || detail.label || detail.node_ref;
}

function el(tag, text, props = {}) {
  const node = Object.assign(document.createElement(tag), props);
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

const button = (text, onclick) => el("button", text, { type: "button", onclick });

function list(items, render) {
  const ul = el("ul");
  for (const item of items) {
    const li = el("li");
    li.append(render(item));
    ul.append(li);
  }
  return ul;
}

function section(title, ...children) {
  const part = el("section");
  part.append(el("h3", title), ...children);
  return part;
}

export function showNode(panel, detail, go) {
  const parts = [el("h2", named(detail)), el("p", `${detail.node_ref} · ${detail.status}`, { className: "meta" })];
  if (detail.redirect?.length) parts.push(section("Became", list(detail.redirect, (ref) => button(ref, () => go.node(ref)))));
  if (detail.parent) parts.push(section("Part of", button(detail.parent, () => go.node(detail.parent))));
  if (detail.summary) parts.push(section(`Summary (${detail.summary.state})`, el("p", detail.summary.text)));
  const passport = detail.passport;
  if (passport) {
    parts.push(section("Terms", el("p", passport.top_terms.map((t) => t.term).join(", "))));
    const entity = (e) => button(`${e.form} (${e.chunks})`, () => go.entity(`entity:${e.entity_id}`));
    if (passport.top_entities.length) parts.push(section("Entities", list(passport.top_entities, entity)));
    const chunk = (c) => button(`chunk ${c.chunk_id}`, () => go.chunk(c.chunk_id));
    if (passport.medoid_chunks.length) parts.push(section("Representative chunks", list(passport.medoid_chunks, chunk)));
  }
  parts.push(section("Counts", el("pre", JSON.stringify(detail.counts, null, 1))));
  panel.replaceChildren(...parts);
}

export function showChunk(panel, chunk, go) {
  const path = chunk.section?.heading_path?.join(" › ");
  const parts = [
    el("h2", chunk.document.title),
    el("p", `chunk ${chunk.chunk_id}${path ? ` · ${path}` : ""}${chunk.retired ? " · retired" : ""}`, { className: "meta" }),
    el("p", chunk.text, { className: "text" }),
  ];
  const concept = (c) => button(`${c.node_ref} (${c.weight.toFixed(2)})`, () => go.node(c.node_ref));
  if (chunk.concepts.length) parts.push(section("Concepts", list(chunk.concepts, concept)));
  const entity = (e) => button(`${e.label} (${e.link_type})`, () => go.entity(e.node_ref));
  if (chunk.entities.length) parts.push(section("Entities", list(chunk.entities, entity)));
  panel.replaceChildren(...parts);
}

// An entity, the chunks that mention it and the concepts of those chunks, each of which may lie in another branch.
export function showEntity(panel, detail, chunks, concepts, go) {
  const chunk = (n) => button(n.label || n.node_ref, () => go.chunk(n.node_ref.split(":")[1]));
  const concept = (n) => button(n.label || n.node_ref, () => go.node(n.node_ref));
  panel.replaceChildren(
    el("h2", named(detail)),
    el("p", `${detail.node_ref} · ${detail.status}`, { className: "meta" }),
    section("Chunks that mention it", list(chunks, chunk)),
    section("Concepts of those chunks", list(concepts, concept)),
  );
}

export function showResults(panel, found, go) {
  const result = (r) => button(`${r.rank}. ${r.snippet}`, () => go.chunk(r.chunk_id));
  panel.replaceChildren(el("h2", `Search: ${found.results.length} (${found.mode_used})`), list(found.results, result));
}
