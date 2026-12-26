// A node's summary as its event stream gives it (06 §6.1, 07 §9): the events parsed from text as it comes, and the
// panel's state after each. A generation opens with the held `summary`, or `meta`; `progress` says how many texts are
// done while the node's parts are written first; its `delta`s are body text, which the closing `summary` replaces; an
// `error` drops them and leaves the summary the stream opened with.

// A parser of an event stream (the server-sent events format): fed text in any pieces, it returns the events each
// completes, as `{event, data}`; a line may end in CR, LF or both, even split between two pieces.
export function parser() {
  let rest = "";
  let name = "";
  let data = [];
  let cr = false; // the last piece ended a line with CR: an LF that starts the next one belongs to it
  return (text) => {
    if (!text) return [];
    rest += cr && text[0] === "\n" ? text.slice(1) : text;
    cr = text.endsWith("\r");
    const lines = rest.split(/\r\n|\r|\n/);
    rest = lines.pop();
    const found = [];
    for (const line of lines) {
      if (line === "") {
        if (data.length) found.push({ event: name || "message", data: data.join("\n") });
        [name, data] = ["", []];
        continue;
      }
      const at = line.indexOf(":");
      const [field, value] = at < 0 ? [line, ""] : [line.slice(0, at), line.slice(at + 1).replace(/^ /, "")];
      if (field === "event") name = value;
      else if (field === "data") data.push(value);
    }
    return found;
  };
}

// The panel's state before any event, holding the summary of the node's details when it has a text.
export const held = (summary) => ({
  summary: summary?.text ? summary : null,
  text: null,
  progress: null,
  error: null,
  ended: false,
});

export function summarised(state, event, data) {
  switch (event) {
    case "summary": // the held text a stream opens with, or the stored result that closes it
      return { ...state, summary: data, text: null, progress: null };
    case "progress":
      return { ...state, progress: data };
    case "delta":
      return { ...state, text: (state.text ?? "") + data.text };
    case "error":
      return { ...state, text: null, error: data.error, ended: true };
    case "done":
      return { ...state, ended: true };
    default: // `meta`, and any event this page does not know
      return state;
  }
}

// The events of `pieces`, a stream's text as it comes, their data read.
export async function* events(pieces) {
  const parse = parser();
  for await (const piece of pieces) for (const { event, data } of parse(piece)) yield { event, data: JSON.parse(data) };
}

// Reads `pieces` from `state`, calling `show` with the state after each event. A stream that fails, or ends before
// `done` or `error`, ends as an `error`, and its streamed text is dropped.
export async function read(pieces, state, show) {
  try {
    for await (const { event, data } of events(pieces)) {
      state = summarised(state, event, data);
      show(state);
      if (state.ended) return state;
    }
    const error = { code: "interrupted", message: "the stream ended before its summary" };
    state = summarised(state, "error", { error });
  } catch (error) {
    const { code = "unreadable", message, status } = error;
    state = summarised(state, "error", { error: { code, message, status } });
  }
  show(state);
  return state;
}
