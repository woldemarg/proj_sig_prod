// The API on the page's own origin (07 §6.1, §9): navigation's reads of a corpus, and the start view's calls to the
// coordinator and to ingestion; a role token from the session, and the error body of 10 §7 as an `ApiError`.

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details ?? {};
  }
}

// A query string; an array is the parameter repeated, and a null or missing value is left out.
export function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    for (const one of value === null || value === undefined ? [] : [value].flat()) search.append(key, one);
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function client(token, corpus, fetching = fetch) {
  const base = `/v1/corpora/${encodeURIComponent(corpus)}`;
  const send = async (path, init = {}) => {
    const json = typeof init.body === "string" ? { "Content-Type": "application/json" } : {}; // a form sets its own
    const headers = { Authorization: `Bearer ${token}`, ...json, ...init.headers };
    const answer = await fetching(path, { ...init, headers });
    if (answer.ok) return answer;
    const error = (await answer.json().catch(() => null))?.error ?? {};
    throw new ApiError(answer.status, error.code ?? "unknown", error.message ?? answer.statusText, error.details);
  };
  const call = async (path, init) => (await send(path, init)).json().catch(() => null);
  // An answer's event stream, its text as it comes; a refusal before it is an ApiError.
  const streamed = async function* (path, { body, headers, signal }) {
    const init = { method: "POST", body: JSON.stringify(body), headers: { Accept: "text/event-stream", ...headers }, signal };
    const reader = (await send(path, init)).body.pipeThrough(new TextDecoderStream()).getReader();
    for (let piece = await reader.read(); !piece.done; piece = await reader.read()) yield piece.value;
  };
  const node = (ref) => `${base}/nodes/${encodeURIComponent(ref)}`;
  const sessions = `${base}/agent/sessions`;
  const session = (id) => `${sessions}/${encodeURIComponent(id)}`;
  const turns = (id) => `${session(id)}/turns`;
  return {
    map: ({ parent, bbox }) =>
      call(`${base}/map${query({ parent, bbox: bbox && [bbox.x0, bbox.y0, bbox.x1, bbox.y1].join(",") })}`),
    node: (ref) => call(node(ref)),
    neighbors: (ref, relation, limit) => call(`${node(ref)}/neighbors${query({ relation, limit })}`),
    subgraph: (seeds, hops, relations) => call(`${base}/subgraph${query({ seeds, hops, relations })}`),
    chunk: (id, context) => call(`${base}/chunks/${encodeURIComponent(id)}${query({ context })}`),
    documents: (ref, limit) => call(`${node(ref)}/documents${query({ limit })}`),
    search: (text, mode) => call(`${base}/search`, { method: "POST", body: JSON.stringify({ query: text, mode }) }),
    status: () => call(`${base}/status`),
    epochs: (params) => call(`${base}/status/epochs${query(params)}`),
    types: () => call(`${base}/status/entity-types`),
    summary: (ref, refresh, signal) => streamed(`${node(ref)}/summary`, { body: { refresh }, signal }), // 06 §6.1
    // the agent (13 §6): the reader's sessions, one opened, read or deleted, its notes, and a question asked in it,
    // whose turn is streamed, read again or stopped
    sessions: () => call(`${sessions}${query({ limit: 100 })}`), // the most one answer holds; the page asks for no more
    openSession: () => call(sessions, { method: "POST" }),
    session: (id) => call(session(id)),
    forget: (id) => call(session(id), { method: "DELETE" }),
    notes: (id) => call(`${session(id)}/workspace`, { headers: { Accept: "application/json" } }),
    ask: (id, question, key, signal) =>
      streamed(turns(id), { body: { question }, headers: { "Idempotency-Key": key }, signal }),
    turn: (id, turn) => call(`${turns(id)}/${turn}`),
    cancel: (id, turn) => call(`${turns(id)}/${turn}:cancel`, { method: "POST" }),
    // the start view (PL-101): the corpora (a reader), a corpus created with the deployment's defaults (the
    // administrator), its newest submissions, a dead job's retry (an operator); the demonstrations (a reader), a
    // profile registered and a corpus's set of them bound (the administrator), a demonstration loaded (an operator)
    corpora: () => call("/v1/corpora"),
    demonstrations: () => call("/v1/demonstrations"),
    profile: (profile) => call("/v1/profiles", { method: "POST", body: JSON.stringify(profile) }),
    corpus: () => call(base),
    create: (title, types) => call(base, { method: "PUT", body: JSON.stringify({ title, entity_types: types }) }),
    bind: (title, profiles) => call(base, { method: "PUT", body: JSON.stringify({ title, profiles }) }),
    submissions: (limit) => call(`${base}/submissions${query({ limit })}`),
    load: (demonstration) =>
      call(`${base}/submissions:load`, {
        method: "POST",
        body: JSON.stringify({ label: demonstration, demonstration }),
      }),
    retry: (job) => call(`/v1/jobs/${encodeURIComponent(job)}:retry`, { method: "POST" }),
    // a corpus's documents and a submission's counts (a reader), files added under a submission (a curator), and
    // their seal (an operator)
    files: (params) => call(`${base}/documents${query(params)}`),
    submission: (id) => call(`${base}/submissions/${encodeURIComponent(id)}`),
    submit: (label, declared, key) =>
      call(`${base}/submissions`, {
        method: "POST",
        body: JSON.stringify({ label, declared_documents: declared }),
        headers: { "Idempotency-Key": key },
      }),
    register: (entry, file, submission, key) => {
      const form = new FormData();
      for (const name of ["external_id", "title", "media_type"]) if (entry[name]) form.append(name, entry[name]);
      form.append("submission_id", submission);
      form.append("file", file, entry.name);
      return call(`${base}/documents`, { method: "POST", body: form, headers: { "Idempotency-Key": key } });
    },
    seal: () => call(`${base}/batches:seal`, { method: "POST" }), // null once nothing is pending (`204`)
  };
}
