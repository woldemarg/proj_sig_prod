// The navigation API on the page's own origin (07 §6.1, §9): a role token from the session, and the error body of
// 10 §7 as an `ApiError`.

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
    const json = init.body ? { "Content-Type": "application/json" } : {};
    const headers = { Authorization: `Bearer ${token}`, ...json, ...init.headers };
    const answer = await fetching(base + path, { ...init, headers });
    if (answer.ok) return answer;
    const error = (await answer.json().catch(() => null))?.error ?? {};
    throw new ApiError(answer.status, error.code ?? "unknown", error.message ?? answer.statusText);
  };
  const call = async (path, init) => (await send(path, init)).json().catch(() => null);
  const node = (ref) => `/nodes/${encodeURIComponent(ref)}`;
  return {
    map: ({ parent, bbox }) =>
      call(`/map${query({ parent, bbox: bbox && [bbox.x0, bbox.y0, bbox.x1, bbox.y1].join(",") })}`),
    node: (ref) => call(node(ref)),
    neighbors: (ref, relation, limit) => call(`${node(ref)}/neighbors${query({ relation, limit })}`),
    subgraph: (seeds, hops, relations) => call(`/subgraph${query({ seeds, hops, relations })}`),
    chunk: (id) => call(`/chunks/${encodeURIComponent(id)}`),
    search: (text, mode) => call("/search", { method: "POST", body: JSON.stringify({ query: text, mode }) }),
    status: () => call("/status"),
    // A node's summary as its event stream (06 §6.1): the text as it comes; a refusal before it is an ApiError.
    summary: async function* (ref, refresh, signal) {
      const asked = { method: "POST", body: JSON.stringify({ refresh }), headers: { Accept: "text/event-stream" } };
      const answer = await send(`${node(ref)}/summary`, { ...asked, signal });
      const reader = answer.body.pipeThrough(new TextDecoderStream()).getReader();
      for (let piece = await reader.read(); !piece.done; piece = await reader.read()) yield piece.value;
    },
  };
}
