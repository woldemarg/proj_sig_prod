// A corpus's epochs on the page (07 §9, plan demo-l4-l2 L2.3): the strip of its newest epochs, each with the batch it
// added and its run, and the epoch the map is on. Every string from the service is set as text.

import { el } from "./panels.mjs";
import { count } from "./start.mjs";

export const STRIP = 50; // the newest epochs the strip lists
const RUN = { running: "busy", failed: "warn" }; // a run's other states, `succeeded` and `superseded`, are quiet

// The epoch the map is on, of the newest, by the status's `map_state`; a pruned map draws nothing (07 §7.1).
export function onEpoch(items, state) {
  if (!items.length) return "no epoch yet";
  const newest = items[0].epoch;
  if (state === "pruned") return `map pruned · epoch ${newest}`;
  const on = items.find((e) => e.run?.served);
  if (on) return `map at epoch ${on.epoch} of ${newest}`;
  return state === "served" ? `map at an epoch before ${items.at(-1).epoch}, of ${newest}` : `no map yet · epoch ${newest}`;
}

// The sealed batches the newest epoch does not hold yet, said only when there are some.
export const lagging = (lag) => (lag ? ` · ${count(lag, "sealed batch", "sealed batches")} not yet in an epoch` : "");

// The corpus's line from its epochs and its status.
export const epochLine = (items, status) => onEpoch(items, status.map_state) + lagging(status.lag);

// An epoch as the strip shows it: the batch it added, or its cause, its time and its run, pruned as the status says.
export function stripped(e, state) {
  const b = e.batch;
  const retired = b?.chunks_retired ? `, −${b.chunks_retired}` : "";
  const run = !e.run
    ? { text: "no run", tone: "quiet" }
    : e.run.served
      ? state === "pruned"
        ? { text: "run pruned", tone: "warn" }
        : { text: "run on the map", tone: "ok" }
      : { text: `run ${e.run.status}`, tone: RUN[e.run.status] ?? "quiet" };
  return {
    epoch: `epoch ${e.epoch}`,
    when: e.published_at.slice(0, 16).replace("T", " "),
    batch: b ? `batch ${b.batch_seq} · +${count(b.chunks_added, "chunk")}${retired}` : e.cause,
    run,
  };
}

export function showEpochs(list, items, state) {
  list.replaceChildren(
    ...items.map((e) => {
      const s = stripped(e, state);
      const li = el("li");
      const head = el("div");
      head.append(el("span", s.epoch), el("span", s.when, { className: "meta" }));
      li.append(head, el("span", s.batch, { className: "meta" }), el("span", s.run.text, { className: `state ${s.run.tone}` }));
      return li;
    }),
  );
}

// The entity types the corpus's extractor looks for, as labels.
export const showTypes = (box, labels) => box.replaceChildren(...labels.map((l) => el("span", l, { className: "type" })));
