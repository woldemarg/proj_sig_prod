// The datasets view: files of any format the datasets service reads, gathered into a dataset and parsed there, then a
// processed dataset sent to a corpus of its own, whose graph the stack builds. The service is an optional part of the
// stack: its tab is shown only while it answers. Every string is set as text.

import { open } from "./corpus.mjs";
import { button, el } from "./panels.mjs";
import { count, refusal, size } from "./start.mjs";

const FILE = {
  added: ["added", "quiet"],
  queued: ["waiting", "busy"],
  processing: ["being parsed", "busy"],
  ready: ["ready", "ok"],
  review_required: ["ready, worth a check", "warn"],
  failed: ["failed", "bad"],
};
const DATASET = { draft: ["not processed", "quiet"], processing: ["in processing", "busy"], processed: ["processed", "ok"] };
const BUILD = {
  queued: ["waiting to be sent", "busy"],
  sending: ["being sent", "busy"],
  sent: ["sent", "ok"],
  failed: ["not sent", "bad"],
};
const told = ([text, tone]) => ({ text, tone });

// How many of a dataset's files have a text, from their counts by state.
const usable = (files) => (files.ready ?? 0) + (files.review_required ?? 0);

// A dataset's row: its files by outcome once they have one, and where its graph is.
export function row({ dataset_id: id, title, state, files, build }) {
  const total = Object.values(files).reduce((sum, n) => sum + n, 0);
  const now = told(DATASET[state]);
  if (state !== "draft") now.text += ` · ${usable(files)} ready${files.failed ? `, ${files.failed} failed` : ""}`;
  if (state === "processed" && files.failed) now.tone = usable(files) ? "warn" : "bad";
  const graph = build ? { ...told(BUILD[build.state]), corpus: build.corpus_id } : { text: "none yet", tone: "quiet" };
  return { id, title, files: count(total, "file"), state: now, graph };
}

// What can be asked of a dataset: its files processed (a draft an earlier page left), those that failed processed
// again, or its graph built; nothing while it is busy, and nothing more once a corpus has it.
export function offers({ state, files, build }) {
  const settled = !build || build.state === "failed";
  const has = (...states) => files.some((file) => states.includes(file.state));
  return {
    process: state === "draft" && files.length > 0,
    again: state === "processed" && settled && has("failed"),
    build: state === "processed" && settled && has("ready", "review_required"),
  };
}

// The corpus ID a dataset's title suggests, or one of its own ID when the title has no Latin letter to start with.
export function suggested({ dataset_id: id, title }) {
  const name = title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^[^a-z]+/, "")
    .slice(0, 40)
    .replace(/-+$/, "");
  return name || `dataset-${id.slice(0, 8)}`;
}

// A new dataset of `files`, sent one by one, `report(at, outcome)` hearing each answer, then processed: a file that is
// refused leaves the others. The dataset's ID.
export async function gather(api, title, files, report) {
  const { dataset_id: id } = await api.gather(title);
  let added = 0;
  for (const [at, file] of files.entries()) {
    try {
      await api.addFile(id, file);
      added += 1;
      report(at, { text: "added", tone: "ok" });
    } catch (error) {
      report(at, { text: refusal(error), tone: "bad" });
    }
  }
  if (added) await api.process(id);
  return id;
}

// The dataset sent to `corpus`, created first when it does not exist; the service refuses one with other documents.
export async function build(api, one, { dataset_id: id, title }, corpus) {
  await open(one, title);
  return api.build(id, corpus);
}

const cell = (child) => {
  const td = el("td");
  td.append(child);
  return td;
};
const state = ({ text, tone }) => el("span", text, { className: `state ${tone}` });

// The table's rows: a title chooses its dataset, and a graph that was sent opens its corpus's map.
export function showDatasets(body, rows, chosen, choose, map) {
  body.replaceChildren(
    ...rows.map((r) => {
      const tr = el("tr", null, { className: r.id === chosen ? "chosen" : "" });
      const graph = cell(state(r.graph));
      if (r.graph.text === "sent") graph.replaceChildren(button(`Map of ${r.graph.corpus}`, () => map(r.graph.corpus)));
      tr.append(cell(button(r.title, () => choose(r.id))), cell(el("span", r.files)), cell(state(r.state)), graph);
      return tr;
    }),
  );
}

// The chosen dataset's files: each one's state, and why it failed or what to check.
export function showParsed(list, files) {
  list.replaceChildren(
    ...files.map((file) => {
      const li = el("li");
      const about = el("div");
      about.append(el("span", file.name), el("p", [size(file.size), file.reason].filter(Boolean).join(" · "), { className: "meta" }));
      li.append(about, state(told(FILE[file.state])));
      return li;
    }),
  );
}
