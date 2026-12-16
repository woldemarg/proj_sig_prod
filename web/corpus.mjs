// A corpus's documents and files added from the page (07 §9, plan demo-l4-l2 L2.2): a selection registered under one
// submission, each file with its own idempotency key, then sealed once none of it is in processing. Every string from
// the service or a file is set as text.

import { el } from "./panels.mjs";
import { count, refusal, size, WAITING } from "./start.mjs";

const MEDIA = { txt: "text/plain", md: "text/markdown", markdown: "text/markdown" }; // the service's defaults
const NAP = 3000; // milliseconds between two counts of a selection in processing
const COUNTS = 400; // the counts a selection waits through, 20 minutes, before it is left to the next seal

// A file as a document: its name is its `external_id`, so a changed file added again is the document's next version.
export function entry(file) {
  const dot = file.name.lastIndexOf(".");
  const ext = dot > 0 ? file.name.slice(dot + 1).toLowerCase() : "";
  return {
    name: file.name,
    external_id: file.name,
    title: dot > 0 ? file.name.slice(0, dot) : file.name,
    media_type: MEDIA[ext] ?? (file.type || null),
  };
}

// What a file's answer shows: registered, the same content already there, a duplicate, or the refusal.
export function outcome(answer) {
  if (answer instanceof Error) return { text: refusal(answer), tone: "bad" };
  if (answer.state === "registered") return { text: "registered", tone: "busy" };
  if (answer.state === "duplicate") return { text: "duplicate of another document", tone: "quiet" };
  return { text: `unchanged · ${answer.state}`, tone: "ok" };
}

// A submission's documents not yet processed, from its counts by state.
export const pending = (documents) =>
  Object.entries(documents).reduce((sum, [state, n]) => sum + (WAITING.has(state) ? n : 0), 0);

// The selection's submission, declaring its files, and each file registered under it in turn, `report(at, outcome)`
// hearing each answer. Each request's key is `key` and the file's place: the same choice sent again repeats them.
// The submission, and whether every file was answered without a refusal.
export async function upload(api, files, key, report) {
  const label = `${count(files.length, "file")} from the page`;
  const { submission_id: submission } = await api.submit(label, files.length, key);
  let whole = true;
  for (const [at, file] of files.entries()) {
    const answer = await api.register(entry(file), file, submission, `${key}:${at}`).catch((error) => error);
    whole &&= !(answer instanceof Error);
    report(at, outcome(answer));
  }
  return { submission, whole };
}

// Seals the corpus's pending changes until nothing is pending (`204`); how many batches it sealed.
export async function seal(api) {
  let sealed = 0;
  while (await api.seal()) sealed += 1;
  return sealed;
}

// Waits until none of the submission's documents is registered or processing, telling `told` how many still are,
// then seals: how many batches it sealed, or null when they were still in processing after `most` counts.
export async function settle(api, submission, sleep, told, most = COUNTS) {
  for (let asked = 1; ; asked += 1) {
    const left = pending((await api.submission(submission)).documents);
    told(left);
    if (!left) return seal(api);
    if (asked === most) return null;
    await sleep(NAP);
  }
}

// `run` while no run of `key` is under way, `key` held in `running` until it ends, however it ends; else nothing.
export async function once(running, key, run) {
  if (running.has(key)) return undefined;
  running.add(key);
  try {
    return await run();
  } finally {
    running.delete(key);
  }
}

// The corpus opened, and created with `title` first only when it does not exist: an existing one is never renamed.
export async function open(api, title) {
  try {
    await api.corpus();
  } catch (error) {
    if (error.status !== 404) throw error;
    await api.create(title);
  }
}

// The corpus's documents, as the service lists them, the newest first: a title, a state and a size a row.
export function showDocuments(body, items) {
  body.replaceChildren(
    ...items.map((d) => {
      const tr = el("tr");
      for (const [text, className] of [
        [d.title, ""],
        [d.state, `state ${d.state === "ready" ? "ok" : d.state === "failed" ? "bad" : "busy"}`],
        [size(d.byte_size), "meta"],
        [d.registered_at.slice(0, 16).replace("T", " "), "meta"],
      ]) {
        const td = el("td");
        td.append(el("span", text, { className }));
        tr.append(td);
      }
      return tr;
    }),
  );
}

// The selection's files, each with its answer so far.
export function showFiles(list, names, answers) {
  list.replaceChildren(
    ...names.map((name, at) => {
      const li = el("li");
      const answer = answers[at] ?? { text: "waiting", tone: "quiet" };
      li.append(el("span", name), el("span", answer.text, { className: `state ${answer.tone}` }));
      return li;
    }),
  );
}
