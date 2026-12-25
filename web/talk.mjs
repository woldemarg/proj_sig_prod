// The Chat tab of one corpus (docs/plans/agent-service.md, decision 17): its session read and shown, a question asked,
// its turn followed by its stream or, where that is gone, read again every POLL ms, and stopped. A turn runs in the
// service: leaving the tab, the corpus or the page stops nothing.

import { asked, canvas, paint, stepped, stored } from "./chat.mjs";
import { events } from "./sse.mjs";
import { refusal } from "./start.mjs";

export const POLL = 2000;
const NEAR = 40; // px from the canvas's end within which it follows it

// Why the service did not take a question, or has no session to show, in words of the page's own where it has them.
export function refused(error) {
  if (error.code === "conflict" && error.details.kind) return "This corpus has no agent: an administrator binds an agent profile to it.";
  if (error.code === "conflict" && error.details.turn_id) return "The question before this one is still being answered.";
  if (error.code === "dependency_unavailable" && error.details.route) return "This deployment has no chat model for the agent.";
  if (error.code === "rate_limited") return "The agent is answering as many questions as it may at once: send it again in a while.";
  if (error.status === 404) return "This conversation is no longer kept: the next question starts another.";
  return error.status ? refusal(error) : "The service cannot be reached: send it again.";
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
  let behind = false; // something was drawn while another tab was in front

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
    if (id) kept.set(id);
    else kept.remove();
    told.session(id);
  }

  const last = () => (log.scrollTop = log.scrollHeight);

  // Draws a turn; the canvas follows its end unless the reader has scrolled up from it.
  function drawn(part, turn) {
    const near = log.scrollHeight - log.scrollTop - log.clientHeight < NEAR;
    paint(part, turn, go);
    if (near) last();
    behind ||= !log.clientHeight;
  }

  // The tab has come to the front: a place in a hidden canvas cannot be moved.
  function front() {
    if (behind) last();
    behind = false;
  }

  function added(question) {
    const part = canvas(question);
    log.append(part.box);
    return part;
  }

  // Reads a turn again until it has ended.
  async function followed(mine, part, id) {
    for (let turn = null; !turn?.ended; ) {
      try {
        turn = stored(await api.turn(session, id));
        if (mine !== shown) return;
        drawn(part, turn);
        say();
      } catch (error) {
        if (mine !== shown) return;
        if (error.status === 401) return failed(error);
        say(refused(error));
        if (error.status === 404) break; // the session was deleted, its turn with it
      }
      if (!turn?.ended) await wait(POLL);
      if (mine !== shown) return;
    }
    busy(null);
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
    try {
      const { turns } = await api.session(id);
      const read = await Promise.all(turns.map((turn) => api.turn(id, turn.turn_id)));
      if (mine !== shown) return;
      const parts = read.map((turn) => added(turn.question));
      read.forEach((turn, n) => drawn(parts[n], stored(turn)));
      form.send.disabled = false;
      const newest = read.at(-1);
      if (newest?.state !== "running") return;
      busy({ id: newest.turn_id });
      await followed(mine, parts.at(-1), newest.turn_id);
    } catch (error) {
      if (mine !== shown) return;
      if (error.status === 401) return failed(error);
      form.send.disabled = false;
      if ([400, 404].includes(error.status)) named(null); // deleted, or another user's: a new one begins
      say(refused(error));
    }
  }

  // Sends the question in the box and shows its turn as it goes.
  async function ask() {
    const question = form.question.value.trim();
    if (!question || running || form.send.disabled) return;
    const mine = shown;
    const part = added(question);
    let turn = asked(question);
    form.question.value = "";
    say();
    busy({ id: null });
    drawn(part, turn);
    last();
    if (sent.question !== question) sent = { question, key: crypto.randomUUID() };
    reading = new AbortController();
    try {
      if (!session) {
        const { session_id: id } = await api.openSession();
        if (mine !== shown) return;
        named(id);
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
      if (mine !== shown) return;
      if (error.status === 401) return failed(error);
      if (!turn.turn_id) {
        // not taken: the question goes back to its box, and is sent again under the same key
        part.box.remove();
        form.question.value ||= question;
        if (error.status === 404) named(null);
        say(refused(error));
        return busy(null);
      }
    }
    await followed(mine, part, turn.turn_id); // the stream broke; the turn goes on
  }

  async function stop() {
    const mine = shown;
    form.stop.disabled = true;
    say("It stops before its next step.");
    try {
      await api.cancel(session, running.id);
    } catch (error) {
      if (mine !== shown || !running) return;
      form.stop.disabled = false;
      say(refused(error));
    }
  }

  // Leaves what is shown: its stream is closed, and its turn goes on in the service.
  function close() {
    shown = {};
    reading?.abort();
    session = null;
    behind = false;
    form.send.disabled = false;
    log.replaceChildren();
    say();
    busy(null);
  }

  close(); // nothing of the corpus before
  return { open, ask, stop, close, front, session: () => session };
}
