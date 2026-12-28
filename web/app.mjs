// The Mind Map (07 §9, PL-61, PL-101): asks once for a role token and keeps it for the browser session only; opens on
// the corpora, `#<corpus>` on its served map, asking for a community's children as its
// circle grows, `#<corpus>/chat` on the same map with the agent's chat beside it, a session named after it, and
// `#<corpus>/documents` on its documents and files added; polls the list, the documents or the corpus's status.

import { client } from "./api.mjs";
import {
  demonstrate,
  entityTypes,
  once,
  open,
  path,
  settle,
  showAnswer,
  showDocuments,
  showFiles,
  supported,
  upload,
} from "./corpus.mjs";
import { bounds, draw, fitted, hit, mixed, opened, palette, panned, stale, world, zoomed } from "./map.mjs";
import {
  button,
  el,
  entity,
  follow,
  showChunk,
  showEntity,
  showNode,
  showResults,
  showSummary,
  summarisable,
} from "./panels.mjs";
import { address, kept, place } from "./place.mjs";
import { held, read } from "./sse.mjs";
import { epochLine, showEpochs, showTypes, STRIP } from "./epochs.mjs";
import { around, kind, showAround, showDocument } from "./sources.mjs";
import { shelf } from "./shelf.mjs";
import { count, demoId, refusal, row, showCorpora, showDemos, size } from "./start.mjs";
import { talk } from "./talk.mjs";

const $ = (id) => document.getElementById(id);
const canvas = $("map");
const ctx = canvas.getContext("2d");
const panel = $("panel");
const blank = panel.cloneNode(true); // the panel before a node is opened
const HISTORY = 20; // the panels `Back` returns through at most
const style = getComputedStyle(document.documentElement); // the style sheet has loaded before a module runs
const colours = palette((name) => style.getPropertyValue(name).trim()); // read once (07 §9)
const tree = new Map(); // "top" or a community's reference → its answer of `GET /map`, with the window it was for
const asked = new Set(); // the keys of the map requests in flight since the map was last dropped
let api = null;
let view = null;
let drawn = [];
let selected = null;
let served; // the served run, layout profile and map state the last status named: another drops the map
let generation = 0; // moves when the map is dropped or a session starts: an answer or failure asked before is dropped
let shown = 0; // the panel's latest request: an earlier one's answer or failure, arriving later, is dropped
const drawers = { sessions: $("sessions"), notes: $("notes") }; // the chat's
const visited = []; // the panels shown before this one, each a way to show it again, the latest last
let current = null; // the way to show the panel again
let chat = null; // the chat of the corpus whose map is open
let reading = null; // the panel's summary stream: another panel, a refresh or a new session aborts it
let listing = null; // the start view's session
let filing = null; // the documents view's session; `end` ends every view's at once
let timer;

// Drops the map; the requests in flight no longer count, so the next `load` asks again, and the next status names
// the served run without dropping the map again.
function drop() {
  tree.clear();
  asked.clear();
  generation += 1;
  served = undefined;
}

function failed(error) {
  if (!api && !listing && !filing) return; // the session was ended already
  if (error.status === 401) return signIn("The token was refused.");
  $("status").textContent = refusal(error);
}

function render() {
  drawn = draw(ctx, view, tree, selected, colours);
  clearTimeout(timer);
  timer = setTimeout(load, 150);
}

function load() {
  if (!api) return;
  const now = bounds(view);
  const born = generation;
  for (const [key, parent] of [["top", null], ...opened(view, drawn).map((n) => [n.node_ref, n.node_ref])]) {
    if (asked.has(key) || !stale(tree.get(key), now)) continue;
    asked.add(key);
    api
      .map({ parent, bbox: now })
      .then((answer) => {
        if (born !== generation) return;
        if (mixed(tree, answer)) drop(); // another run is served: the map starts again from this answer
        tree.set(key, { ...answer, window: now });
        render();
      })
      .catch((error) => born === generation && failed(error))
      .finally(() => born === generation && asked.delete(key));
  }
}

function resize() {
  const ratio = window.devicePixelRatio || 1;
  const { clientWidth: width, clientHeight: height } = canvas;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  view = view ? { ...view, width, height } : fitted(width, height);
}

// Aborts the panel's summary stream: the generation it started goes on and is stored (06 §6.1).
function unread() {
  reading?.abort();
  reading = null;
}

// Streams `ref`'s summary into the panel's `part` from `state`, a refresh offered once it has ended.
function summarise(part, ref, state, refresh) {
  unread();
  const mine = (reading = new AbortController());
  const show = (now) => {
    if (mine !== reading) return; // aborted: another stream or panel took its place
    if (now.error?.status === 401) return failed(now.error);
    const again = now.ended ? () => summarise(part, ref, held(now.summary), true) : null;
    showSummary(part, now, again, go);
  };
  read(api.summary(ref, refresh, mine.signal), state, show);
}

// No panel to go back to: a list or a map starts afresh.
function forget() {
  visited.length = 0;
  current = null;
}

// Shows `request`'s answer in the panel, unless another request was made since; the panel it replaces is kept for
// `Back`, unless it is `returning` to one. The panel comes to the front at once, not when the answer does: the reader
// may be back in the chat by then.
async function showing(request, show, returning = false) {
  const ticket = ++shown;
  const beside = $("chat").contains(document.activeElement); // asked from the chat, which the panel now covers
  side("panel");
  if (beside) $("tab-panel").focus();
  try {
    const answer = await request();
    if (ticket !== shown) return;
    unread(); // the panel's stream ends only when another panel takes its place, not when the request for it fails
    const inside = panel.contains(document.activeElement); // asked from the panel, not from the map
    if (!returning && current && visited.push(current) > HISTORY) visited.shift();
    current = () => showing(request, show, true);
    show(answer);
    if (visited.length) {
      const back = Object.assign(button("← Back", () => visited.pop()()), { className: "back" });
      panel.prepend(back);
      if (inside) back.focus({ preventScroll: true }); // the button clicked is gone with the panel it was on
    }
  } catch (error) {
    if (ticket === shown) failed(error);
  }
}

// A node's details, its path and sources in the panel; with `move`, the view goes to its circle, in whatever branch
// it lies.
const openNode = (ref, move) =>
  showing(
    async () => {
      const detail = await follow(ref, api.node);
      return { detail, found: kind(detail) ? await around(detail, api) : {} };
    },
    ({ detail, found }) => {
      if (mixed(tree, detail)) drop(); // its position is in another run's layout
      selected = detail.node_ref;
      const summary = showNode(panel, detail, go, showAround(found, detail, go));
      if (summarisable(detail)) summarise(summary, detail.node_ref, held(detail.summary));
      const circle = detail.position;
      if (move && circle) view = fitted(view.width, view.height, { ...circle, r: circle.level ? circle.r : 4 * circle.r });
      render();
    },
  );

const go = {
  node: (ref) => openNode(ref, true),
  document: (id) => showing(() => api.chunk(id, "section"), (chunk) => showDocument(panel, chunk)),
  entity: (ref) => showing(() => entity(ref, api), (found) => showEntity(panel, found, go)),
  chunk: (id) => showing(() => api.chunk(id), (chunk) => showChunk(panel, chunk, go)),
};

// Polls the status while `asking` is the page's client; a sign-in since has its own loop.
async function poll(asking) {
  if (asking !== api) return;
  try {
    const [status, epochs] = await Promise.all([asking.status(), asking.epochs({ limit: STRIP }).catch(() => null)]);
    if (asking !== api) return;
    if (epochs) $("status").textContent = epochLine(epochs.items, status); // a failed strip read keeps the last line
    const now = [status.run_id, status.layout, status.map_state].join(" ");
    if (now !== served) {
      if (served !== undefined) drop();
      served = now;
      render();
    }
  } catch (error) {
    if (asking !== api) return;
    if (![400, 404].includes(error.status)) failed(error);
    else {
      // no such corpus, as after the volumes were removed, or no corpus's name: back to the list, saying why
      history.replaceState(null, "", location.pathname);
      return openList(sessionStorage.getItem("token"), refusal(error));
    }
  }
  setTimeout(() => poll(asking), 5000);
}

// The list, polled as the status is: each corpus's row from its record, its newest submission and its status (07 §9).
async function refresh(mine) {
  if (mine !== listing) return;
  try {
    const { items } = await mine.list.corpora();
    mine.ids = items.map((corpus) => corpus.corpus_id);
    const answers = await Promise.all(
      items.map(async (corpus) => {
        const one = client(mine.token, corpus.corpus_id);
        const [newest, status, files] = await Promise.all([
          one.submissions(1),
          one.status().catch(() => null),
          one.files({ limit: 1 }).catch(() => null), // its totals
        ]);
        return [corpus, newest.items[0], status, files];
      }),
    );
    if (mine !== listing) return;
    $("status").textContent = mine.note; // an error of an earlier poll is over
    const open = (id) => (location.hash = id); // a corpus's id needs no escaping
    const documents = (id) => (location.hash = `${id}/documents`);
    showCorpora($("corpora").tBodies[0], answers.map((a) => row(...a)), open, (job) => retry(mine, job), documents);
    $("corpora").hidden = !items.length;
  } catch (error) {
    if (mine === listing) failed(error);
  }
  setTimeout(() => refresh(mine), 5000);
}

// A dead load's job queued again (an operator); the list then starts again, to show it at once.
function retry(mine, job) {
  const again = () => mine === listing && openList(mine.token);
  mine.list.retry(job).then(again, (error) => mine === listing && failed(error));
}

// One of the views: `start`, `files` or `mapped`.
function views(shown) {
  $("sign-in").hidden = true;
  $("app").hidden = false;
  for (const id of ["start", "files", "mapped"]) $(id).hidden = id !== shown;
  for (const id of ["corpus", "where", "typebar", "tabs"]) $(id).hidden = shown === "start";
}

// The top bar of a corpus's view: its title, ID and entity types, and the view shown among the map and the documents.
function header(token, corpus, shown) {
  $("corpus-id").textContent = corpus;
  $("corpus-title").textContent = "";
  $("types").replaceChildren();
  $("chatless").hidden = true;
  for (const [id, hash] of [["tab-map", corpus], ["tab-files", `${corpus}/documents`]]) {
    $(id).href = `#${hash}`;
    if (id === shown) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  const here = () => place(location.hash).corpus === corpus;
  const one = client(token, corpus);
  const record = ({ title, profiles }) => {
    if (!here()) return;
    $("corpus-title").textContent = title;
    if (profiles.agent) $("tab-chat").hidden = false;
    $("chatless").hidden = Boolean(profiles.agent);
  };
  one.corpus().then(record, () => {}); // the view's to show
  one.types().then(({ labels }) => here() && showTypes($("types"), labels), () => {});
}

// Ends the view's session, whichever it is: its poll stops, and its answers and requests in flight are dropped.
function end() {
  for (const dialog of document.querySelectorAll("dialog")) dialog.close();
  chat?.close();
  api = listing = filing = chat = null;
  drop();
  shown += 1;
  forget();
  unread();
}

function openList(token, note = "") {
  end();
  const mine = (listing = { token, note, ids: [], tried: new Set(), list: client(token, "") });
  $("status").textContent = note;
  views("start");
  refresh(mine);
  offer(mine);
}

// The deployment's demonstrations, whether or not there is a corpus; the first with entity types is the example of
// them that the dialog of a new corpus shows.
async function offer(mine) {
  const cards = $("demos").querySelector("ul");
  try {
    const { items } = await mine.list.demonstrations();
    if (mine !== listing) return;
    showDemos(cards, items, creating);
    $("demos").hidden = !items.length;
    const types = items.find(({ card }) => card?.entity_types)?.card.entity_types;
    $("example").hidden = !types;
    if (types) $("example").querySelector("pre").textContent = JSON.stringify(types, null, 2);
  } catch (error) {
    if (mine !== listing) return;
    if (error.status === 401) return failed(error);
    cards.replaceChildren(el("li", refusal(error))); // the status line is the poll's
    $("demos").hidden = false;
    setTimeout(() => mine === listing && offer(mine), 5000);
  }
}

function openMap(token, corpus, front) {
  end(); // and nothing of a map before: its panel, selection and view, and its answers still in flight
  api = client(token, corpus);
  selected = null;
  view = null;
  panel.replaceChildren(...blank.cloneNode(true).childNodes);
  $("tab-chat").hidden = true; // until the corpus's record names an agent, or its chat is asked for
  $("ask").reset();
  chat = Object.assign(talk({ log: $("turns"), form: $("ask") }, { api, go, kept: kept(corpus, sessionStorage), told, failed }), { corpus });
  for (const drawer of Object.values(drawers)) drawer.hidePopover(); // one that was open is another corpus's
  header(token, corpus, "tab-map");
  $("status").textContent = "";
  views("mapped");
  side(front); // before the map is fitted: the pane is as wide as the side in front needs
  resize();
  render();
  poll(api);
}

function signIn(message) {
  sessionStorage.removeItem("token");
  end();
  $("app").hidden = true;
  $("sign-in").hidden = false;
  $("refused").textContent = message;
}

// The token from the session, then `#<corpus>`'s map, or the list.
function route() {
  const token = sessionStorage.getItem("token");
  if (!token) return signIn("");
  const { corpus, view: part, session } = place(location.hash); // as typed: what is not a corpus's id is refused
  if (!corpus) return openList(token);
  if (part === "documents") return openFiles(token, corpus);
  const front = part === "chat" ? "chat" : "panel";
  if (chat?.corpus !== corpus) openMap(token, corpus, front); // the map stays as it is when its chat is asked for
  chat.open(session);
  side(front);
}

// The address says which side is in front, and names the chat's session.
function addressed() {
  if (!chat) return;
  const now = { corpus: chat.corpus, view: $("chat").hidden ? "map" : "chat", session: chat.session() };
  history.replaceState(null, "", address(now));
}

const told = {
  busy: (on) => ($("tab-chat").textContent = on ? "Chat · answering" : "Chat"),
  session: addressed,
};

// Brings one of the pane's two sides to the front, `panel` or `chat`.
function side(front) {
  chat?.seen();
  for (const id of ["panel", "chat"]) {
    $(id).hidden = id !== front;
    $(`tab-${id}`).ariaSelected = String(id === front);
    $(`tab-${id}`).tabIndex = id === front ? 0 : -1;
  }
  addressed();
  if (front !== "chat") return;
  $("tab-chat").hidden = false;
  chat.follow();
}
for (const id of ["panel", "chat"]) $(`tab-${id}`).addEventListener("click", () => side(id));
$("sides").addEventListener("keydown", (event) => {
  if (!["ArrowLeft", "ArrowRight"].includes(event.key) || $("tab-chat").hidden) return;
  const other = $("panel").hidden ? "panel" : "chat";
  side(other);
  $(`tab-${other}`).focus();
});
$("ask").addEventListener("submit", (event) => {
  event.preventDefault();
  chat?.ask();
});
$("ask").stop.addEventListener("click", () => chat?.stop());
$("fresh").addEventListener("click", () => chat?.fresh());
const filled = shelf(drawers, { go, failed, sure: (question) => confirm(question) });
for (const [name, drawer] of Object.entries(drawers)) {
  drawer.addEventListener("toggle", ({ newState }) => newState === "open" && chat && filled[name]({ api, chat }));
}
$("ask").question.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
  event.preventDefault();
  chat?.ask();
});

$("sign-in").addEventListener("submit", (event) => {
  event.preventDefault();
  sessionStorage.setItem("token", event.target.token.value);
  event.target.token.value = "";
  route();
});
$("sign-out").addEventListener("click", () => {
  sessionStorage.clear();
  history.replaceState(null, "", address({ ...place(location.hash), session: null })); // the chat's session goes too
  location.reload();
});
$("corpus").addEventListener("click", () => (location.hash = ""));
window.addEventListener("hashchange", route);
$("search").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  showing(() => api.search(form.get("query"), form.get("mode")), (found) => showResults(panel, found, go));
});
$("top").addEventListener("click", () => {
  view = fitted(view.width, view.height);
  render();
});

let drag = null;
canvas.addEventListener("pointerdown", (event) => {
  drag = { x: event.offsetX, y: event.offsetY, moved: false };
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (!drag) return;
  const [dx, dy] = [event.offsetX - drag.x, event.offsetY - drag.y];
  drag.moved ||= Math.abs(dx) + Math.abs(dy) > 3;
  if (!drag.moved) return;
  view = panned(view, dx, dy);
  Object.assign(drag, { x: event.offsetX, y: event.offsetY });
  render();
});
canvas.addEventListener("pointerup", (event) => {
  const clicked = drag && !drag.moved;
  drag = null;
  if (!clicked) return;
  const node = hit(drawn, ...world(view, event.offsetX, event.offsetY));
  if (node) openNode(node.node_ref, node.node_ref.startsWith("community:"));
});
canvas.addEventListener(
  "wheel",
  (event) => {
    event.preventDefault();
    view = zoomed(view, event.offsetX, event.offsetY, Math.exp(-event.deltaY * 0.0015));
    render();
  },
  { passive: false },
);
// The keyboard: + and - zoom about the centre, the arrows pan, Enter opens the circle at the centre.
canvas.addEventListener("keydown", (event) => {
  const step = Math.min(view.width, view.height) / 10;
  const pan = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[event.key];
  const factor = { "+": 1.25, "=": 1.25, "-": 0.8 }[event.key];
  if (event.key === "Enter") {
    const node = hit(drawn, view.x, view.y);
    if (node) openNode(node.node_ref, node.node_ref.startsWith("community:"));
  } else if (pan || factor) {
    view = pan ? panned(view, ...pan) : zoomed(view, view.width / 2, view.height / 2, factor);
    render();
  } else return;
  event.preventDefault();
});
// The details' width: their left edge dragged, or the arrows on it; the map follows through its observer.
const grip = $("grip");
const widen = (px) => grip.parentElement.style.setProperty("--details-width", `${Math.round(px)}px`);
grip.addEventListener("pointerdown", (event) => grip.setPointerCapture(event.pointerId));
grip.addEventListener("pointermove", (event) => {
  if (grip.hasPointerCapture(event.pointerId)) widen(grip.parentElement.getBoundingClientRect().right - event.clientX);
});
grip.addEventListener("keydown", (event) => {
  const step = { ArrowLeft: 20, ArrowRight: -20 }[event.key];
  if (step) widen(grip.parentElement.offsetWidth + step);
});
// The window, or the details pane dragged wider or narrower, resizes the map.
new ResizeObserver(() => {
  if (!api || !canvas.clientWidth) return;
  resize();
  render();
}).observe(canvas);
// Labels drawn before the page's typefaces arrived are in a fallback face until the canvas is drawn again.
document.fonts.addEventListener("loadingdone", () => api && view && render());

// The documents view (07 §9, plan demo-l4-l2 L2.2, L2.3): the corpus's documents, newest first, and its epoch strip,
// polled.
function openFiles(token, corpus) {
  end();
  const mine = (filing = { list: client(token, corpus), corpus, key: null, settling: new Set() });
  header(token, corpus, "tab-files");
  $("status").textContent = "";
  $("selection").hidden = true;
  $("documents").tBodies[0].replaceChildren(); // nothing of another corpus
  $("epochs").replaceChildren();
  $("on-epoch").textContent = "";
  $("add").reset();
  choosing();
  $("add").querySelector("button").disabled = false;
  views("files");
  documents(mine);
}

async function documents(mine) {
  if (mine !== filing) return;
  try {
    const [{ items, total, total_bytes: bytes }, status, epochs] = await Promise.all([
      mine.list.files({ limit: 500 }), // the service's largest page
      mine.list.status().catch(() => null), // the strip's reads: their failure keeps the last strip, not the documents
      mine.list.epochs({ limit: STRIP }).catch(() => null),
    ]);
    if (mine !== filing) return;
    showDocuments($("documents").tBodies[0], items);
    if (epochs && status) {
      showEpochs($("epochs"), epochs.items, status.map_state);
      $("on-epoch").textContent = epochLine(epochs.items, status);
    }
    const shown = total > items.length ? `, the newest ${items.length} shown` : "";
    $("status").textContent = `${count(total, "document")} · ${size(bytes)}${shown}`;
  } catch (error) {
    if (mine !== filing) return;
    if ([400, 404].includes(error.status)) {
      history.replaceState(null, "", location.pathname); // as the map does: a corpus made later opens by its hash
      return openList(sessionStorage.getItem("token"), refusal(error));
    }
    failed(error);
  }
  clearTimeout(mine.timer); // one poll, however often it is asked again
  mine.timer = setTimeout(() => documents(mine), 5000);
}

// A choice of files: registered under one submission, each answer beside its file; then sealed once none is in
// processing, while the page goes on. A choice with a refusal keeps its keys, so sending it again repeats them, and
// a submission's wait runs once at a time.
$("add").addEventListener("submit", async (event) => {
  event.preventDefault();
  const mine = filing;
  if (!mine) return;
  const form = event.target;
  const button = event.submitter;
  const chosen = [...form.files.files];
  const files = form.from.value === "folder" ? supported(chosen) : chosen;
  const skipped = chosen.length - files.length;
  const left = skipped ? ` · ${count(skipped, "file")} of another type skipped` : "";
  const say = (text) => mine === filing && ($("selection-state").textContent = text + left);
  const answered = (at, answer) => mine === filing && showAnswer($("selected"), at, answer);
  const told = (n) => say(n ? `${n} in processing` : "sealing");
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  $("selection").hidden = false;
  showFiles($("selected"), files.map(path));
  if (!files.length) return say("no .txt or .md file in the folder");
  say("registering");
  button.disabled = true; // while the choice is sent; its seal waits on its own
  try {
    const key = mine.key ?? (mine.key = crypto.randomUUID());
    const { submission, whole } = await upload(mine.list, files, key, answered);
    button.disabled = false;
    if (whole) mine.key = null; // answered whole: the next choice is another
    if (mine === filing) {
      documents(mine);
      if (whole) choosing(); // the choice is empty again, of the same kind
    }
    const sealed = await once(mine.settling, submission, () => settle(mine.list, submission, wait, told));
    if (sealed === null) say("still in processing: the next seal takes them");
    else if (sealed !== undefined) {
      say(sealed ? `sealed ${count(sealed, "batch", "batches")}: the map grows with its epochs` : "nothing to seal");
    }
  } catch (error) {
    if (mine !== filing) return;
    if (error.status === 401) failed(error);
    else say(refusal(error));
  } finally {
    button.disabled = false;
  }
});
$("add").files.addEventListener("change", () => filing && (filing.key = null)); // another choice

// Files or a whole folder: the same input, its choice dropped when the kind changes.
function choosing() {
  const { files, from } = $("add");
  files.webkitdirectory = from.value === "folder";
  files.value = "";
  if (filing) filing.key = null;
}
for (const radio of $("add").from) radio.addEventListener("change", choosing);

for (const button of document.querySelectorAll("[data-close]")) {
  button.addEventListener("click", () => button.closest("dialog").close());
}
// The dialog of a new corpus, or of a demonstration's with its fields filled in, each of which the user may change.
function creating(demo) {
  const mine = listing;
  if (!mine) return;
  const form = $("create");
  form.reset();
  mine.demo = demo;
  $("new-title").textContent = demo ? "Load a demonstration" : "New corpus";
  $("create-go").textContent = demo ? "Load" : "Create";
  $("about-demo").hidden = !demo;
  $("about-demo").textContent = demo ? `${demo.card.about} The fields below are filled in and can be changed.` : "";
  $("example").open = false;
  $("created").textContent = "";
  if (demo) {
    const { corpus_id: own, title, entity_types: types } = demo.card;
    form.id.value = demoId(mine.ids, own);
    form.title.value = title;
    if (types) {
      const filled = new DataTransfer(); // the only way a page fills a file input
      filled.items.add(new File([JSON.stringify(types, null, 2)], "entities.json", { type: "application/json" }));
      form.types.files = filled.files;
    }
  }
  removable();
  $("new").showModal();
}
$("new-open").addEventListener("click", () => creating(null));

const removable = () => ($("types-clear").hidden = !$("create").types.files.length);
$("create").types.addEventListener("change", removable);
$("types-clear").addEventListener("click", () => {
  $("create").types.value = "";
  removable();
});

// A corpus created with the deployment's defaults, or with the entity types of a chosen file (the administrator), then
// its documents view; an id that exists opens that corpus's documents, rather than renaming it, unless a file is given.
// A demonstration's is always a new one: its own profiles are bound to it, its load follows, and the list shows how far
// that has come. The dialog may be closed while this runs, and opened for another: what it was sent for stays its own,
// and what is said of it goes to the status line then.
$("create").addEventListener("submit", async (event) => {
  event.preventDefault();
  const mine = listing;
  if (!mine) return;
  const { demo } = mine;
  const { id, title, types } = event.target;
  const go = $("create-go");
  const shown = () => $("new").open && mine.demo === demo;
  $("created").textContent = "";
  go.disabled = true;
  try {
    const [file] = types.files;
    const corpus = id.value;
    const name = title.value.trim() || corpus;
    const one = client(mine.token, corpus);
    const text = file ? await file.text() : "";
    const given = file && entityTypes(text);
    if (!demo) {
      await open(one, name, given);
      if (mine === listing && shown()) location.hash = `${corpus}/documents`;
      return;
    }
    await demonstrate(one, demo, name, given, mine.tried, JSON.stringify([demo.name, corpus, text]));
    if (mine === listing && shown()) openList(mine.token);
  } catch (error) {
    if (mine !== listing) return;
    if (error.status === 401) failed(error);
    else {
      const said = error.code ? refusal(error) : error.message;
      if (shown()) $("created").textContent = said;
      else mine.note = `${demo?.card.title ?? "New corpus"}: ${said}`; // as the next poll shows it
    }
  } finally {
    go.disabled = false;
  }
});

route();
