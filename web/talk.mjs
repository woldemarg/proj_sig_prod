// The Chat tab of one corpus (docs/plans/agent-service.md, decision 17): its session read and shown, a question asked,
// its turn followed by its stream or, where that is gone, read again every POLL ms, and stopped. A turn runs in the
// service: leaving the tab, the corpus or the page stops nothing.

import { asked, canvas, paint, stepped, stored } from "./chat.mjs";
import { events } from "./sse.mjs";
import { refusal } from "./start.mjs";

export const POLL = 2000;
const NEAR = 40; // px from the canvas's end within which it follows it
export const GONE = [400, 404]; // a session that was deleted, is another user's, or never was one

// Why the service did not take a question, or has no session to show, in words of the page's own where it has them.
export function refused(error) {
  if (error.code === "conflict" && error.details.kind) return "This corpus has no agent: an administrator binds an agent profile to it.";
  if (error.code === "conflict" && error.details.turn_id) return "The question before this one is still being answered.";
  if (error.code === "dependency_unavailable" && error.details.route) return "This deployment has no chat model for the agent.";
  if (error.code === "rate_limited") return "The agent is answering as many questions as it may at once: send it again in a while.";
  if (GONE.includes(error.status)) return "This conversation is no longer kept: the next question starts another.";
  return error.status ? refusal(error) : "The service cannot be reached.";
}

// `on` holds the parts of the page: the `log` the turns are shown in, and the `form` with its `question`, `send`,
// `stop` and `note`. `kept` keeps the corpus's session between two loads of the page; `told` hears `session` when it
// changes and `busy` when a turn begins or ends; `failed` takes a token that is refused.
export function talk({ log, form }, { api, go, kept, told, failed, wait = (ms) => new Promise((done) => setTimeout(done, ms)) }) {
  let session = null;
  let shown = {}; // what the canvas shows: another one in its place, and the work begun for it is dropped
  let running = null; // the turn that runs, by its id once the service has named it
  let sent = {}; // the question last sent and its key, which it keeps until the service has taken it
  let reading = null; // its stream
  let following = true; // the canvas follows its end: the reader had not scrolled up from it when it was last seen

  const say = (text = "") => (form.note.textContent = text);
  function busy(turn) {
    running = turn;
    form.send.hidden = Boolean(turn);
    form.stop.hidden = !turn;
    form.stop.disabled = !turn?.id;
    told.busy(Boolean(turn));
  }
  function named(id) {
    session = id;
    told.session(id);
  }
  // The service does not know the session: it is left, and forgotten where it was the one last on.
  function gone() {
    if (kept.get() === session) kept.remove();
    named(null);
  }

  // Notes where the reader is, before anything is drawn or the tab goes behind another: a hidden canvas has no place.
  function seen() {
    if (log.clientHeight) following = log.scrollHeight - log.scrollTop - log.clientHeight < NEAR;
  }
  // Goes to the canvas's end, unless the reader has scrolled up from it.
  function follow() {
    if (following) log.scrollTop = log.scrollHeight;
  }
  function drawn(part, turn) {
    seen();
    paint(part, turn, go);
    follow();
  }

  // Whether a failure has nothing more to say here: another chat is shown by now, or the token is refused.
  function over(mine, error) {
    if (mine !== shown) return true;
    if (error.status !== 401) return false;
    close();
    failed(error);
    return true;
  }

  // `request`'s answer, asked for again every POLL ms until it comes; null where the session is gone, or this chat.
  async function read(mine, request) {
    while (mine === shown) {
      try {
        const answer = await request();
        if (mine !== shown) return null;
        say();
        return answer;
      } catch (error) {
        if (over(mine, error)) return null;
        say(refused(error));
        if (GONE.includes(error.status)) {
          gone();
          return null;
        }
      }
      await wait(POLL);
    }
    return null;
  }

  function added(question) {
    const part = canvas(question);
    log.append(part.box);
    return part;
  }

  // Reads a turn again until it has ended, or is gone with its session.
  async function followed(mine, part, id) {
    for (let answer; (answer = await read(mine, () => api.turn(session, id))); await wait(POLL)) {
      const turn = stored(answer);
      drawn(part, turn);
      if (turn.ended) break;
    }
    if (mine === shown) busy(null);
  }

  // Shows a session, the one last on without a name: its turns, the last followed where it still runs.
  async function open(id) {
    id ??= kept.get();
    if (id === session && log.children.length) return;
    close();
    if (!id) return;
    const mine = shown;
    named(id);
    form.send.disabled = true; // until its turns are shown: a question goes under them
    const come = {}; // the turns that came as they ended, by id: a second try asks for the others alone
    const turns = await read(mine, async () => {
      const held = await api.session(id);
      return Promise.all(held.turns.map(async ({ turn_id: turn }) => {
        const one = come[turn] ?? (await api.turn(id, turn));
        if (one.state !== "running") come[turn] = one;
        return one;
      }));
    });
    if (mine !== shown) return;
    form.send.disabled = false;
    if (!turns) return;
    kept.set(id);
    const parts = turns.map((turn) => added(turn.question));
    turns.forEach((turn, n) => drawn(parts[n], stored(turn)));
    const newest = turns.at(-1);
    if (newest?.state !== "running") return;
    busy({ id: newest.turn_id });
    await followed(mine, parts.at(-1), newest.turn_id);
  }

  // Sends the question in the box and shows its turn as it goes.
  async function ask() {
    const question = form.question.value.trim();
    if (!question || running || form.send.disabled) return;
    const mine = shown;
    const part = added(question);
    let turn = asked(question);
    form.question.value = "";
    form.question.focus(); // the button that was pressed goes
    say();
    busy({ id: null });
    drawn(part, turn);
    following = true;
    follow();
    if (sent.question !== question) sent = { question, key: crypto.randomUUID() };
    reading = new AbortController();
    try {
      if (!session) {
        const { session_id: id } = await api.openSession();
        if (mine !== shown) return;
        named(id);
        kept.set(id);
      }
      for await (const { event, data } of events(api.ask(session, question, sent.key, reading.signal))) {
        if (mine !== shown) return;
        turn = stepped(turn, event, data);
        if (turn.turn_id && !running.id) {
          busy({ id: turn.turn_id });
          sent = {};
        }
        drawn(part, turn);
        if (turn.ended) {
          say();
          return busy(null);
        }
      }
      if (!turn.turn_id) throw new Error("the stream ended before its turn");
    } catch (error) {
      if (over(mine, error)) return;
      if (!turn.turn_id) {
        // not taken: the question goes back to its box, and is sent again under the same key
        part.box.remove();
        form.question.value ||= question;
        if (GONE.includes(error.status)) gone();
        say(refused(error));
        busy(null);
        if (error.code !== "conflict" || !error.details.turn_id) return;
        const id = session; // another turn of it runs, asked elsewhere: the session is shown again, with that turn
        close();
        return open(id);
      }
    }
    await followed(mine, part, turn.turn_id); // the stream broke; the turn goes on
  }

  async function stop() {
    const mine = shown;
    form.stop.disabled = true;
    form.question.focus();
    say("It stops before its next step.");
    try {
      await api.cancel(session, running.id);
    } catch (error) {
      if (over(mine, error) || !running) return;
      form.stop.disabled = false;
      say(refused(error));
    }
  }

  // Leaves what is shown: its stream is closed, and its turn goes on in the service.
  function close() {
    shown = {};
    reading?.abort();
    session = null;
    sent = {}; // a key belongs to a question in its session
    following = true;
    form.send.disabled = false;
    log.replaceChildren();
    say();
    busy(null);
  }

  // Leaves the session for a new one, which the next question opens.
  function fresh() {
    close();
    kept.remove();
    named(null);
    form.question.focus();
  }

  close(); // nothing of the corpus before
  return { open, ask, fresh, stop, close, seen, follow, session: () => session };
}
