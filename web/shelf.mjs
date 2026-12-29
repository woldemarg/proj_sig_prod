// The chat's two drawers (docs/plans/agent-service.md, decision 17), each filled as it is opened: the reader's
// conversations in the corpus, and the notes of the one that is shown, to read.

import { noted } from "./answer.mjs";
import { box, button, el } from "./panels.mjs";
import { GONE, refused } from "./talk.mjs";

const meta = (text) => el("p", text, { className: "meta" });
const when = (at) => new Date(at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

// `sessions` and `notes` are popovers, the page's own: what fills one takes the `api` and the `chat` of the corpus that is
// open. `sure` asks the reader before a deletion, `failed` takes a token that is refused.
export function shelf({ sessions, notes }, { go, failed, sure }) {
  const asking = new Map(); // a drawer → its latest request: an earlier one's answer, arriving later, is dropped

  async function fill(drawer, request, drawn) {
    const mine = {};
    asking.set(drawer, mine);
    drawer.replaceChildren(meta("asking for them…"));
    let shown;
    try {
      shown = drawn(await request());
    } catch (error) {
      if (error.status === 401) return failed(error);
      shown = [meta(refused(error))];
    }
    if (asking.get(drawer) === mine) drawer.replaceChildren(...shown);
  }

  function row({ session_id: id, title, created_at: opened, last_turn_at: last }, { api, chat }) {
    const name = button(title ?? "Nothing asked yet", () => {
      sessions.hidePopover();
      chat.open(id);
    });
    if (id === chat.session()) name.ariaCurrent = "true";
    const gone = async () => {
      await api.forget(id).catch((error) => {
        if (!GONE.includes(error.status)) throw error; // someone else with this token was the first
      });
      if (id === chat.session()) chat.fresh();
      return api.sessions();
    };
    const drop = button("Delete", async () => {
      if (!sure("Delete this conversation with its notes?")) return;
      await fill(sessions, gone, listed({ api, chat }));
      sessions.focus(); // the button that was pressed is gone
    });
    drop.ariaLabel = `Delete “${name.textContent}”`;
    return box("li", [name, meta(when(last ?? opened)), drop]);
  }

  const listed = (corpus) => ({ items, next_cursor: more }) => {
    if (!items.length) return [meta("No conversation yet.")];
    const about = meta("Everyone who signs in with the same token sees and shares this list.");
    const rows = items.map((one) => row(one, corpus));
    return [about, box("ul", rows), ...(more ? [meta(`The latest ${items.length} are shown.`)] : [])];
  };

  // The plan is there from the first question, a heading for each of its parts: it is shown once a line stands under one.
  const said = ({ type, body }) => type !== "plan" || /^(?!#{1,6}\s).*\S/m.test(body);
  const read = ({ notes: every }, held = every.filter(said)) =>
    held.length ? held.map((note) => noted(note, go)) : [meta("No notes yet: the agent writes them while it works on a longer question.")];
  return {
    sessions: (corpus) => fill(sessions, corpus.api.sessions, listed(corpus)),
    notes: ({ api, chat }) => fill(notes, async () => (chat.session() ? api.notes(chat.session()) : { notes: [] }), read),
  };
}
