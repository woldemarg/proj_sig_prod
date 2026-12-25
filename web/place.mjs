// Where the reader is: what the page's address says, and the session a corpus's chat was last on (docs/plans/
// agent-service.md, decision 17).

// The parts of the page's hash: a corpus, its view, and the session of its chat.
export function place(hash) {
  const [corpus, part, session] = hash.replace(/^#/, "").split("/");
  return { corpus, view: ["documents", "chat"].includes(part) ? part : "map", session: (part === "chat" && session) || null };
}

// The hash that says so.
export function address({ corpus, view, session }) {
  return `#${corpus}${view === "map" ? "" : `/${view}`}${view === "chat" && session ? `/${session}` : ""}`;
}

// The chat's session of a corpus, in the store that holds the token: signing out clears both.
export const kept = (corpus, store, key = `chat ${corpus}`) => ({
  get: () => store.getItem(key),
  set: (id) => store.setItem(key, id),
  remove: () => store.removeItem(key),
});
