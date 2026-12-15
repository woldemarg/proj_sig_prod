// A node's place and sources (07 §9, PL-108): the path from its domain down to it, a community's children, the
// documents a node is made of by share, and a document's text with a chunk marked. Every string is set as text.

import { button, el, list, named, section } from "./panels.mjs";

export const PATH = 2; // the parents a path asks for at most: a topic's community and that community's domain
export const SOURCES = 10; // the documents a panel lists (07 §6.1)
export const FRAGMENTS = 3; // the representative chunks shown with their text

// The name of a node's level, or null for a chunk or an entity.
export function kind(detail) {
  if (detail.node_ref.startsWith("concept:")) return "Topic";
  if (detail.node_ref.startsWith("community:")) return (detail.counts?.level ?? 1) >= 2 ? "Domain" : "Community";
  return null;
}

// The node and at most PATH parents, from the top down.
export async function lineage(detail, get) {
  const path = [detail];
  for (let hop = 0; hop < PATH && path[0].parent; hop += 1) path.unshift(await get(path[0].parent));
  return path;
}

// `text` cut at the code points `start` and `end` (the API's offsets) into before, the chunk and after.
export function cut(text, start, end) {
  const points = Array.from(text);
  const from = Math.min(start, points.length);
  const to = Math.min(Math.max(end, from), points.length);
  return [points.slice(0, from), points.slice(from, to), points.slice(to)].map((part) => part.join(""));
}

export const more = (answer) => answer.total - answer.items.length;

// What a node's panel shows besides its details, each part asked at once; a part that fails is left out.
export async function around(detail, api) {
  const maybe = (promise) => promise.catch(() => null);
  const community = detail.node_ref.startsWith("community:");
  const medoids = (detail.passport?.medoid_chunks ?? []).slice(0, FRAGMENTS);
  const [path, children, documents, fragments] = await Promise.all([
    maybe(lineage(detail, api.node)),
    community ? maybe(api.map({ parent: detail.node_ref }).then((answer) => answer.nodes)) : null,
    maybe(api.documents(detail.node_ref, SOURCES)),
    medoids.length ? maybe(Promise.all(medoids.map((m) => api.chunk(m.chunk_id)))) : null,
  ]);
  return { path, children, documents, fragments: fragments?.filter(Boolean) ?? null };
}

export const percent = (share) => (share > 0 && share < 0.005 ? "<1%" : `${Math.round(share * 100)}%`);
const snippet = (text) => (Array.from(text).length > 240 ? `${cut(text, 0, 240)[1]}…` : text);
const left = (count) => el("p", `and ${count} more`, { className: "meta" });

// The parts `around` found, for showNode: `top` above the node's name (its level, and the path to it), `body` after
// its summary; `path` says that the path names the parent, `chunks` that the representative chunks have their text.
export function showAround({ path, children, documents, fragments }, detail, go) {
  const back = () => go.node(detail.node_ref, false);
  const trail = el("nav", undefined, { className: "path", ariaLabel: "Path" });
  for (const node of path?.slice(0, -1) ?? []) {
    trail.append(button(`${kind(node)}: ${named(node)}`, () => go.node(node.node_ref)));
  }
  trail.append(el("span", kind(detail), { ariaCurrent: "page" }));
  const body = [];
  if (children?.length) {
    const name = (n) => n.title || n.top_terms.slice(0, 3).join(", ") || n.node_ref;
    const title = kind(detail) === "Domain" ? "Communities" : "Topics";
    const child = (n) => button(name(n), () => go.node(n.node_ref));
    const parts = [list(children.slice(0, SOURCES), child)];
    if (children.length > SOURCES) parts.push(left(children.length - SOURCES));
    body.push(section(`${title} (${children.length})`, ...parts));
  }
  if (documents?.items.length) {
    const most = documents.items[0].share; // the bars are drawn against the largest share, the text says each one
    const source = (item) => {
      const row = button(undefined, () => go.document(item.chunk_id, back));
      row.className = "source";
      const of = `${percent(item.share)} of this ${kind(detail).toLowerCase()}`;
      const line = `${of} · ${percent(item.document_share)} of the document · ${item.chunks} chunks`;
      row.append(
        el("span", item.document.title),
        el("progress", undefined, { max: most, value: item.share }),
        el("span", line, { className: "meta" }),
      );
      return row;
    };
    const parts = [list(documents.items, source)];
    if (more(documents) > 0) parts.push(left(more(documents)));
    body.push(section("Sources", ...parts));
  }
  if (fragments?.length) {
    const fragment = (chunk) => button(snippet(chunk.text), () => go.document(chunk.chunk_id, back));
    body.push(section("Representative chunks", list(fragments, fragment)));
  }
  return { top: [trail], body, path: path?.length > 1, chunks: Boolean(fragments?.length) };
}

// A chunk in its document's text, marked and scrolled to; `back`, kept in view, returns to the panel it came from.
export function showDocument(panel, chunk, back) {
  const text = chunk.section?.text ?? chunk.text;
  const [before, inside, after] = chunk.section ? cut(text, chunk.char_start, chunk.char_end) : ["", text, ""];
  const mark = el("mark", inside);
  const page = el("p", undefined, { className: "text document" });
  page.append(before, mark, after);
  const parts = [];
  const step = back && button("← Back", back);
  if (step) parts.push(step);
  const where = `chunk ${chunk.chunk_id} · part ${chunk.ordinal + 1}`;
  parts.push(el("h2", chunk.document.title), el("p", where, { className: "meta" }));
  const uri = chunk.document.source_uri;
  if (uri && /^https?:\/\//i.test(uri)) parts.push(el("a", uri, { href: uri, target: "_blank", rel: "noopener" }));
  parts.push(page);
  panel.replaceChildren(...parts);
  mark.scrollIntoView({ block: "center" });
  step?.focus({ preventScroll: true });
}
