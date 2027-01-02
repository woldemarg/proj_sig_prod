// The chat's canvas (docs/plans/agent-service.md, decisions 5, 16 and 17): a turn of the agent as its stream or its
// stored rows give it, one model for both, and the nodes that show it: the question, what the model thought and wrote,
// each tool it called with a short account of what it was asked and what came back, what the loop did, the draft of the
// reply that is being written, and the answer.
// Every string of a corpus or a model is set as text (11 §6).

import { answered, link, titled, written } from "./answer.mjs";
import { box, el, seconds, thousands } from "./panels.mjs";

// The turn.

export const asked = (question) => ({ question, rows: [], draft: null, answer: null, error: null, state: "running", ended: false });

export const stored = ({ steps, ...turn }) => ({ ...turn, rows: steps, draft: null, ended: turn.state !== "running" });

// Ended: a call that was still running then has no row, and none is stored.
const over = (turn, end) => ({ ...turn, ...end, draft: null, rows: turn.rows.filter((row) => row.outcome !== "started"), ended: true });

// A turn after an event of its stream. A call's row comes twice, `started` and whole, under one `seq`. The pieces of a
// reply are a draft, which what comes next replaces; the row of its reasoning, that part of it alone.
export function stepped(turn, event, data) {
  switch (event) {
    case "turn":
      return { ...stored(data), ended: false }; // its rows and its end come, though it may have ended before
    case "delta": {
      const { call, kind, text } = data;
      const draft = turn.draft?.call === call ? turn.draft : { call, think: "", say: "" };
      return { ...turn, draft: { ...draft, [kind]: draft[kind] + text } };
    }
    case "think":
      return { ...stepped(turn, "say", data), draft: turn.draft && { ...turn.draft, think: "" } };
    case "say":
    case "step":
    case "mark":
      return { ...turn, draft: null, rows: [...turn.rows.filter((row) => row.seq !== data.seq), data].sort((a, b) => a.seq - b.seq) };
    case "answer":
      return { ...turn, draft: null, answer: data };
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

const NONE = {
  cut: "was cut short",
  empty: "was empty",
  crowded: "made too many calls",
  broken: "broke off",
  written: "wrote a call as text",
};

// What the loop did, by its code.
const MORE = {
  draft: "the answer is written once more, from the passages that were read",
  unfinished: "that is not all yet: it looks for what is left",
  nothing: "nothing came of it: it answers with what it has",
};
const DID = {
  notice: (left) => {
    const said = Object.entries(left).map(([name, n]) => `${thousands(n)} ${name.replace("_left", "")}`);
    return `close to the end of its budget: ${said.join(", ")} left`;
  },
  budget: ({ budget }) => `its budget of ${budget} has ended: the answer is written from the notes and what was read`,
  handoff: () => "a fresh context, started again from the notes",
  again: ({ reason }) => MORE[reason] ?? `that reply ${NONE[reason] ?? "was no answer"}: asked for once more`,
  repair: ({ failed }) => `${failed} of its sources did not hold: the answer is written once more`,
  basis: ({ before, epoch }) => `the graph moved on while it worked: epoch ${before} to ${epoch}`,
};

// How it is shown.

// A thought is its first lines until it is opened (style.css).
const thought = (text) => box("details", [el("summary", text)], { className: "row think" });

function called(row, go) {
  const head = el("summary");
  head.append(el("b", row.tool), ` ${account(row)}`, el("span", came(row), { className: "came" }));
  const chunks = new Map(row.refs.filter((r) => r.document && r.read).map((r) => [r.document, r.ref.split(":")[1]]));
  const list = el("ul", null, { className: "refs" });
  for (const one of row.refs) {
    const item = el("li");
    item.append(link(titled(one), one.ref, go, chunks.get(one.ref)), ...(one.read ? [el("span", "read", { className: "meta" })] : []));
    list.append(item);
  }
  const parts = [head, el("pre", JSON.stringify(row.input, null, 1)), ...(row.refs.length ? [list] : [])];
  return box("details", parts, { className: `row tool ${row.outcome}` });
}

export function rowed(row, go) {
  if (row.kind === "tool") return called(row, go);
  if (row.kind === "mark") return el("p", DID[row.code]?.(row.details) ?? row.code, { className: "row did" });
  return wrote(row.kind, row.text.trim(), go);
}

const wrote = (kind, text, go) => (kind === "think" ? thought(text) : box("div", written(text, go), { className: "row say md" }));

// The draft of a reply, a row for each part of it; busy, so that a reader who listens hears it once it is whole.
function drafted(draft, go) {
  const parts = ["think", "say"].map((kind) => [kind, draft?.[kind].trim()]).filter(([, text]) => text);
  return parts.map(([kind, text]) => Object.assign(wrote(kind, text, go), { ariaBusy: "true" }));
}

// What stands under a turn's rows and its draft: its answer, why it has none, or how far it is.
function ending(turn, go) {
  if (turn.answer) return answered(turn, go);
  if (turn.state === "failed") return [el("p", `No answer: ${turn.error.message} (${turn.error.code})`, { className: "row failed" })];
  if (turn.state === "cancelled") return [el("p", "stopped", { className: "row did" })];
  const step = Math.max(0, ...turn.rows.map((row) => row.call));
  return [el("p", turn.budget && step ? `working · step ${step} of ${turn.budget.steps}` : "working", { className: "row busy" })];
}

// A turn's part of the canvas, empty; `paint` fills it.
export function canvas(question) {
  const box = el("article", null, { className: "turn" });
  box.append(el("p", question, { className: "asked" }), el("div"), el("div"), el("div"));
  return { box, kept: new Map(), said: new Map() };
}

// Draws `turn`. A row is written once, a call's when it starts and when it ends: until its outcome is another it keeps
// its node, so that what the reader opened, chose or reads stays. A row the turn no longer has goes.
export function paint(part, turn, go) {
  const [, rows, draft, end] = part.box.children;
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
  for (const [place, shown] of [[draft, drafted(turn.draft, go)], [end, ending(turn, go)]]) {
    const said = shown.map((one) => one.textContent).join();
    if (said !== part.said.get(place)) place.replaceChildren(...shown); // what is unchanged is not announced again
    part.said.set(place, said);
  }
}
