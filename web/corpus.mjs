// A corpus's documents and files added from the page (07 §9, plan demo-l4-l2 L2.2): a selection registered under one
// submission, each file with its own idempotency key, then sealed once none of it is in processing. Every string from
// the service or a file is set as text.

import { el } from "./panels.mjs";
import { count, refusal, size, WAITING } from "./start.mjs";

const MEDIA = { txt: "text/plain", md: "text/markdown", markdown: "text/markdown" }; // the service's defaults
const MOST_TYPES = 25; // the entity types of a corpus, as the service bounds them
const NAP = 3000; // milliseconds between two counts of a selection in processing
const COUNTS = 400; // the counts a selection waits through, 20 minutes, before it is left to the next seal

// A file's name in the choice: its path from the chosen folder, the folder's name first, or the file's own name.
export const path = (file) => file.webkitRelativePath || file.name;

// A file's extension in lower case, or nothing; a leading dot begins a name, not an extension.
const extension = (name) => (name.lastIndexOf(".") > 0 ? name.slice(name.lastIndexOf(".") + 1).toLowerCase() : "");

// The files of a chosen folder that the service takes, at any depth, by their extension.
export const supported = (files) => files.filter((f) => Object.hasOwn(MEDIA, extension(f.name)));

// A file as a document: its path is its `external_id`, so a changed file added again is the document's next version.
export function entry(file) {
  const ext = extension(file.name);
  return {
    name: file.name,
    external_id: path(file),
    title: ext ? file.name.slice(0, -ext.length - 1) : file.name,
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

// The entity types of a chosen file's text (03 §3.1), or an error that says what is wrong with it; the service checks
// the same rules.
export function entityTypes(text) {
  let given;
  try {
    given = JSON.parse(text);
  } catch (error) {
    throw new Error(`not valid JSON: ${error.message}`);
  }
  const known = (value, keys, where) => {
    if (value === null || typeof value !== "object" || Array.isArray(value)) throw new Error(`${where} is not an object`);
    const other = Object.keys(value).find((k) => !keys.includes(k));
    if (other) throw new Error(`${where} has an unknown key "${other}"; it may hold ${keys.join(", ")}`);
  };
  known(given, ["threshold", "entities"], "the file");
  const { threshold, entities } = given;
  if (threshold != null && !(typeof threshold === "number" && threshold > 0 && threshold < 1)) {
    throw new Error("threshold is a number between 0 and 1");
  }
  if (!Array.isArray(entities) || !entities.length || entities.length > MOST_TYPES) {
    throw new Error(`entities is a list of 1 to ${MOST_TYPES} entity types`);
  }
  const seen = { label: new Set(), description: new Set() };
  for (const [at, one] of entities.entries()) {
    const where = `entity ${at + 1}`;
    known(one, ["label", "description"], where);
    const read = (key, most) => {
      const value = typeof one[key] === "string" ? one[key].trim() : "";
      if (!value || value.length > most) throw new Error(`${where} needs a ${key} of 1 to ${most} characters`);
      return value;
    };
    const label = read("label", 100);
    const prompt = one.description == null ? label : read("description", 300); // what the model reads
    if (seen.label.has(label) || seen.description.has(prompt)) throw new Error(`${where} repeats an earlier one`);
    seen.label.add(label);
    seen.description.add(prompt);
  }
  return given;
}

// A corpus's entity types in the file's own format, for its read-only preview.
export function typesFile({ labels, descriptions, threshold }) {
  const entities = labels.map((label) => ({ label, description: descriptions[label] })); // an absent one is left out
  return JSON.stringify({ threshold, entities }, null, 2);
}

// The corpus opened, and created with `title` first only when it does not exist: an existing one is never renamed.
// With entity types it is only created: the service refuses them for a corpus that exists.
export async function open(api, title, types) {
  if (types) return void (await api.create(title, types));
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
