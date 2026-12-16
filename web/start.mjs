// The start view (07 §9, PL-101): the corpora's table, the demonstration's offer and a load's progress, from the
// corpora's listing, each corpus's newest submission and its status. Every string is set as text.

import { button, el } from "./panels.mjs";

export const DEMO = "demo"; // the demonstration's corpus

const MAP = {
  no_run: ["no map yet", "quiet"],
  no_layout: ["map in layout", "busy"],
  served: ["map served", "ok"],
  pruned: ["map pruned", "warn"],
};
const JOB = { queued: "busy", running: "busy", succeeded: "ok", failed: "warn", dead: "bad", cancelled: "quiet" };
export const WAITING = new Set(["registered", "processing"]); // a document's states before its processing has ended

export const count = (n, word, plural = `${word}s`) => `${n} ${n === 1 ? word : plural}`;

// The article titles of a titles file: one a line, blank lines left out.
export const titles = (text) =>
  text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

// A refusal as the page shows it: the service's code and reason.
export const refusal = (error) => `${error.code ?? "error"}: ${error.message}`;

// The demonstration is offered while no corpus exists, and on a corpus `demo` that has neither a load (its newest
// submission's job) nor a sealed batch: one created by a start that failed before its load, not one filled another way.
export const offered = (corpora, demo) =>
  corpora.length === 0 ||
  corpora.some((c) => c.corpus_id === DEMO && c.last_sealed_batch === null && !demo?.job);

// A load's progress: its documents whose processing has ended, against the titles it declared, and those that failed.
// A load whose job succeeded is whole: a title it skipped never holds a document, and the result counts it.
export function progress({ declared_documents: declared, documents, job }) {
  const ended = Object.entries(documents).reduce((sum, [state, n]) => sum + (WAITING.has(state) ? 0 : n), 0);
  const done = job.status === "succeeded";
  const failed = documents.failed ? `, ${documents.failed} failed` : "";
  const counts = done
    ? `${count(job.result.documents, "document")}${failed}, ${count(job.result.skipped, "title")} skipped`
    : `${ended} of ${count(declared, "document")}${failed}`;
  return {
    value: done ? declared : ended,
    max: declared,
    text: `load ${job.status} · ${counts}`,
    tone: JOB[job.status],
    retry: job.status === "dead" ? job.job_id : null,
  };
}

// A corpus's row: its newest sealed batch and epoch, its map's state and its newest load, if that is a load.
export function row(corpus, newest, status) {
  const [text, tone] = status ? MAP[status.map_state] : ["map unknown", "quiet"];
  return {
    id: corpus.corpus_id,
    title: corpus.title || corpus.corpus_id,
    batch: corpus.last_sealed_batch ?? "none",
    epoch: corpus.last_epoch ?? "none",
    map: { text, tone },
    load: newest?.job ? progress(newest) : null,
  };
}

const cell = (...children) => {
  const td = el("td");
  td.append(...children);
  return td;
};

// The table's rows: a title or `Map` opens its corpus's map, `Documents` its documents, and a dead load's retry
// calls `retry` with its job.
export function showCorpora(body, rows, open, retry, documents) {
  body.replaceChildren(
    ...rows.map((r) => {
      const tr = el("tr");
      const load = cell();
      if (r.load) {
        // `max` before `value`: a progress element holds a value no greater than its maximum
        load.append(el("progress", null, { max: r.load.max, value: r.load.value }));
        load.append(el("span", r.load.text, { className: `state ${r.load.tone}` }));
        if (r.load.retry) {
          const again = () => retry(r.load.retry);
          load.append(el("button", "Retry", { type: "button", className: "button small", onclick: again }));
        }
      }
      const map = el("span", r.map.text, { className: `state ${r.map.tone}` });
      const small = (text, onclick) => el("button", text, { type: "button", className: "button small outline", onclick });
      const title = Object.assign(button(r.title, () => open(r.id)), { title: "Open the map" });
      const id = el("code", r.id);
      const opens = cell(small("Map", () => open(r.id)), small("Documents", () => documents(r.id)));
      tr.append(cell(title), cell(id), cell(r.batch), cell(r.epoch), cell(map), load, opens);
      return tr;
    }),
  );
}
