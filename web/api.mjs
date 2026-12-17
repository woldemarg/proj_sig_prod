// The API on the page's own origin (07 §6.1, §9): navigation's reads of a corpus, and the start view's calls to the
// coordinator and to ingestion; a role token from the session, and the error body of 10 §7 as an `ApiError`.

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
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
    throw new ApiError(answer.status, error.code ?? "unknown", error.message ?? answer.statusText);
  };
  const call = async (path, init) => (await send(path, init)).json().catch(() => null);
  const node = (ref) => `${base}/nodes/${encodeURIComponent(ref)}`;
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
    // A node's summary as its event stream (06 §6.1): the text as it comes; a refusal before it is an ApiError.
    summary: async function* (ref, refresh, signal) {
      const asked = { method: "POST", body: JSON.stringify({ refresh }), headers: { Accept: "text/event-stream" } };
      const answer = await send(`${node(ref)}/summary`, { ...asked, signal });
      const reader = answer.body.pipeThrough(new TextDecoderStream()).getReader();
      for (let piece = await reader.read(); !piece.done; piece = await reader.read()) yield piece.value;
    },
    // the start view (PL-101): the corpora (a reader), a corpus created with the deployment's defaults (the
    // administrator), its newest submissions, a load of article titles and a dead job's retry (an operator)
    corpora: () => call("/v1/corpora"),
    corpus: () => call(base),
    create: (title) => call(base, { method: "PUT", body: JSON.stringify({ title }) }),
    submissions: (limit) => call(`${base}/submissions${query({ limit })}`),
    load: (label, titles) =>
      call(`${base}/submissions:load`, { method: "POST", body: JSON.stringify({ label, titles }) }),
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
    // the datasets service, where the stack has it: its datasets and one's files (a reader), a new one, filled and
    // processed (a curator), and sent to a corpus (an operator)
    datasets: () => call("/v1/datasets"),
    dataset: (id) => call(`/v1/datasets/${encodeURIComponent(id)}`),
    gather: (title) => call("/v1/datasets", { method: "POST", body: JSON.stringify({ title }) }),
    addFile: (id, file) => {
      const form = new FormData();
      form.append("file", file, file.name);
      return call(`/v1/datasets/${encodeURIComponent(id)}/files`, { method: "POST", body: form });
    },
    process: (id) => call(`/v1/datasets/${encodeURIComponent(id)}:process`, { method: "POST" }),
    build: (id, corpus) =>
      call(`/v1/datasets/${encodeURIComponent(id)}:build`, { method: "POST", body: JSON.stringify({ corpus_id: corpus }) }),
  };
}
