// The chat's canvas (docs/plans/agent-service.md, decisions 5 and 17): a turn of the agent as its stream or its stored
// rows give it, one model for both, and the nodes that show it: the question, what the model thought and wrote, each
// tool it called with a short account of what it was asked and what came back, what the loop did, and the answer.
// Every string of a corpus or a model is set as text (11 §6).

import { button, el } from "./panels.mjs";

// The turn.

export const asked = (question) => ({ question, rows: [], answer: null, error: null, state: "running", ended: false });

export const stored = ({ steps, ...turn }) => ({ ...turn, rows: steps, ended: turn.state !== "running" });

// Ended: a call that was still running then has no row, and none is stored.
const over = (turn, end) => ({ ...turn, ...end, rows: turn.rows.filter((row) => row.outcome !== "started"), ended: true });

// A turn after an event of its stream. A call's row comes twice, `started` and whole, under one `seq`.
export function stepped(turn, event, data) {
  switch (event) {
    case "turn":
      return { ...stored(data), ended: false }; // its rows and its end come, though it may have ended before
    case "think":
    case "say":
    case "step":
    case "mark":
      return { ...turn, rows: [...turn.rows.filter((row) => row.seq !== data.seq), data].sort((a, b) => a.seq - b.seq) };
    case "answer":
      return { ...turn, answer: data };
    case "done":
      return over(turn, data);
    case "error":
      return over(turn, { state: "failed", error: data.error });
    default: // an event this page does not know
      return turn;
  }
}

// What is said of it.

const cut = (text, most) => (text.length > most ? `${text.slice(0, most).trimEnd()}…` : text);
const plain = (value) => (typeof value === "object" ? JSON.stringify(value) : String(value));
const some = (value) => {
  const all = [value].flat().map(plain);
  return cut(all.slice(0, 3).join(", "), 90) + (all.length > 3 ? ` and ${all.length - 3} more` : "");
};
const quoted = (value) => `“${cut(plain(value), 90)}”`;

// A clause of a scope in words (07 §7.5). The model writes it, so any part of it may be missing or of another shape.
function clause(given) {
  const wide = given?.within ? " (whole documents)" : "";
  if (given?.in) return `in ${some(given.in)}`;
  if (given?.mentions) return `mentions ${some(given.mentions)}${wide}`;
  if (given?.text) return `with ${some([given.text].flat().map(quoted))}${wide}`;
  if (given?.dated) return `dated ${given.dated.from ?? "…"} to ${given.dated.to ?? "…"}`;
  if (given?.kind) return `of kind ${some(given.kind)}`;
  if (given?.any) return [given.any].flat().map(clause).filter(Boolean).join(" or ");
  const not = given?.not ? clause(given.not) : "";
  return not && `not ${not}`;
}

// A call's input in a line: its words first, then what says itself, then the rest by name; a note's text is left out.
export function account({ tool, input }) {
  const words = [];
  const rest = [];
  for (const [key, value] of Object.entries(input)) {
    if (value === null) continue;
    if (key === "scope") rest.push(...[value.all ?? value].flat().map(clause).filter(Boolean)); // or a clause by itself
    else if (tool === "notes" && !["command", "path", "query"].includes(key)) continue;
    else if (["query", "name"].includes(key)) words.push(quoted(value));
    else if (["command", "path", "refs", "node_ref", "mode"].includes(key)) rest.push(some(value));
    else if (key === "by") rest.unshift(`by ${some(value).replaceAll("_", " ")}`);
    else rest.push(`${key.replaceAll("_", " ")} ${some(value)}`);
  }
  return [...words, ...rest].join(" · ");
}

export const seconds = (ms) => (ms < 50 ? "<0.1 s" : `${(ms / 1000).toFixed(ms < 9950 ? 1 : 0)} s`);
export const thousands = (n) => (n < 1000 ? String(n) : `${Math.round(n / 1000)}k`);

// What came back of a call.
export function came({ outcome, error, counts, duration_ms: took }) {
  if (outcome === "started") return "running";
  if (outcome === "error") return `${error.message} (${error.code}) · ${seconds(took)}`;
  const one = (name) => name.replace(/ies$/, "y").replace(/s$/, "");
  const sizes = Object.entries(counts).map(
    ([name, n]) => `${n.toLocaleString("en")} ${(n === 1 ? one(name) : name).replaceAll("_", " ")}`,
  );
  return [...sizes, seconds(took)].join(" · ");
}

// What the loop did, by its code.
const DID = {
  notice: (left) => {
    const said = Object.entries(left).map(([name, n]) => `${thousands(n)} ${name.replace("_left", "")}`);
    return `close to the end of its budget: ${said.join(", ")} left`;
  },
  budget: ({ budget }) => `its budget of ${budget} has ended: the answer is written from the notes`,
  handoff: () => "a fresh context, started again from the notes",
  again: () => "that reply was no answer: asked for once more",
  repair: ({ failed }) => `${failed} of its sources did not hold: the answer is written once more`,
  basis: ({ before, epoch }) => `the graph moved on while it worked: epoch ${before} to ${epoch}`,
};

// How it is shown.

// Opens a reference in the details: a document at a chunk of it that was read, and null where there is none yet.
export function opener(ref, go, chunks = new Map()) {
  const [kind, id] = ref.split(":");
  if (kind === "document") return chunks.has(ref) ? () => go.document(chunks.get(ref)) : null;
  if (kind === "chunk") return () => go.chunk(id);
  return () => (kind === "entity" ? go.entity(ref) : go.node(ref));
}

// A thought is its first lines until it is opened (style.css).
function thought({ text }) {
  const box = el("details", null, { className: "row think" });
  box.append(el("summary", text.trim()));
  return box;
}

function called(row, go) {
  const box = el("details", null, { className: `row tool ${row.outcome}` });
  const head = el("summary");
  head.append(el("b", row.tool), ` ${account(row)}`, el("span", came(row), { className: "came" }));
  const chunks = new Map(row.refs.filter((r) => r.document && r.read).map((r) => [r.document, r.ref.split(":")[1]]));
  const list = el("ul", null, { className: "refs" });
  for (const { ref, title, read } of row.refs) {
    const open = opener(ref, go, chunks);
    const name = title ? `${title} · ${ref}` : ref;
    const item = el("li");
    item.append(open ? button(name, open) : el("span", name), ...(read ? [el("span", "read", { className: "meta" })] : []));
    list.append(item);
  }
  box.append(head, el("pre", JSON.stringify(row.input, null, 1)), ...(row.refs.length ? [list] : []));
  return box;
}

export function rowed(row, go) {
  if (row.kind === "tool") return called(row, go);
  if (row.kind === "mark") return el("p", DID[row.code]?.(row.details) ?? row.code, { className: "row did" });
  return row.kind === "think" ? thought(row) : el("p", row.text.trim(), { className: "row say" });
}

// What stands under a turn's rows: its answer, why it has none, or how far it is.
function ending(turn) {
  if (turn.answer) return [el("p", turn.answer.text, { className: "answer text" })];
  if (turn.state === "failed") return [el("p", `No answer: ${turn.error.message} (${turn.error.code})`, { className: "row failed" })];
  if (turn.state === "cancelled") return [el("p", "stopped", { className: "row did" })];
  const step = Math.max(0, ...turn.rows.map((row) => row.call));
  return [el("p", turn.budget && step ? `working · step ${step} of ${turn.budget.steps}` : "working", { className: "row busy" })];
}

// A turn's part of the canvas, empty; `paint` fills it.
export function canvas(question) {
  const box = el("article", null, { className: "turn" });
  box.append(el("p", question, { className: "asked" }), el("div"), el("div"));
  return { box, kept: new Map(), last: null };
}

// Draws `turn`. A row is written once, a call's when it starts and when it ends: until its outcome is another it keeps
// its node, so that what the reader opened, chose or reads stays. A row the turn no longer has goes.
export function paint(part, turn, go) {
  const [, rows, end] = part.box.children;
  const now = new Set(turn.rows.map((row) => row.seq));
  for (const [seq, { node }] of part.kept) {
    if (now.has(seq)) continue;
    node.remove();
    part.kept.delete(seq);
  }
  for (const [at, row] of turn.rows.entries()) {
    const had = part.kept.get(row.seq);
    if (had && had.outcome === row.outcome) continue;
    const node = rowed(row, go);
    if (!had) rows.insertBefore(node, rows.children[at] ?? null);
    else {
      if (had.node.open) node.open = true;
      had.node.replaceWith(node);
    }
    part.kept.set(row.seq, { outcome: row.outcome, node });
  }
  const shown = ending(turn);
  const said = shown.map((one) => one.textContent).join();
  if (said !== part.last) end.replaceChildren(...shown);
  part.last = said;
}
