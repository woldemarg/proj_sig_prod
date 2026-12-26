// The chat's two drawers (docs/plans/agent-service.md, decision 17), each filled as it is opened: the reader's
// conversations in the corpus, and the notes of the one that is shown, to read.

import { noted } from "./answer.mjs";
import { box, button, el } from "./panels.mjs";
import { refused } from "./talk.mjs";

const meta = (text) => el("p", text, { className: "meta" });
const when = (at) => new Date(at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });

// `sessions` and `notes` are popovers; `sure` asks the reader before a deletion, `failed` takes a token that is refused.
export function shelf({ sessions, notes }, { api, chat, go, failed, sure }) {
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

  function row({ session_id: id, title, created_at: opened, last_turn_at: last }) {
    const name = button(title ?? "Nothing asked yet", () => {
      sessions.hidePopover();
      chat.open(id);
    });
    if (id === chat.session()) name.ariaCurrent = "true";
    const gone = async () => {
      await api.forget(id);
      if (id === chat.session()) chat.fresh();
      return api.sessions();
    };
    const drop = button("Delete", () => sure("Delete this conversation with its notes?") && fill(sessions, gone, listed));
    drop.ariaLabel = `Delete “${name.textContent}”`;
    return box("li", [name, meta(when(last ?? opened)), drop]);
  }

  function listed({ items, next_cursor: more }) {
    if (!items.length) return [meta("No conversation yet.")];
    const about = meta("Everyone who signs in with the same token sees and shares this list.");
    return [about, box("ul", items.map(row)), ...(more ? [meta(`The latest ${items.length} are shown.`)] : [])];
  }

  const read = ({ notes: held }) =>
    held.length ? held.map((note) => noted(note, go)) : [meta("No notes yet: the agent writes them while it works on a longer question.")];
  return {
    sessions: () => fill(sessions, api.sessions, listed),
    notes: () => fill(notes, async () => (chat.session() ? api.notes(chat.session()) : { notes: [] }), read),
  };
}
