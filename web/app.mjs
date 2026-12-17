// The Mind Map (07 §9, PL-61, PL-101): asks once for a role token and keeps it for the browser session only; opens on
// the corpora and the demonstration's offer, `#<corpus>` on its served map, asking for a community's children as its
// circle grows, `#<corpus>/documents` on its documents and files added, and `#/datasets` on the datasets, where the
// stack has their service; polls the list, the documents, the datasets or the corpus's status.

import { client } from "./api.mjs";
import { once, open, settle, showDocuments, showFiles, upload } from "./corpus.mjs";
import { build, gather, offers, row as datasetRow, showDatasets, showParsed, suggested } from "./datasets.mjs";
import { bounds, draw, fitted, hit, mixed, opened, palette, panned, stale, world, zoomed } from "./map.mjs";
import {
  button,
  entity,
  follow,
  showChunk,
  showEntity,
  showNode,
  showResults,
  showSummary,
  summarisable,
} from "./panels.mjs";
import { held, read } from "./sse.mjs";
import { epochLine, showEpochs, showTypes, STRIP } from "./epochs.mjs";
import { around, kind, showAround, showDocument } from "./sources.mjs";
import { count, DEMO, offered, refusal, row, showCorpora, size, titles } from "./start.mjs";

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
const visited = []; // the panels shown before this one, each a way to show it again, the latest last
let current = null; // the way to show the panel again
let reading = null; // the panel's summary stream: another panel, a refresh or a new session aborts it
let listing = null; // the start view's session
let filing = null; // the documents view's session
let gathering = null; // the datasets view's session; `end` ends every view's at once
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
  if (!api && !listing && !filing && !gathering) return; // the session was ended already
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
    showSummary(part, now, now.ended ? () => summarise(part, ref, held(now.summary), true) : null);
  };
  read(api.summary(ref, refresh, mine.signal), state, show);
}

// No panel to go back to: a list or a map starts afresh.
function forget() {
  visited.length = 0;
  current = null;
}

// Shows `request`'s answer in the panel, unless another request was made since; the panel it replaces is kept for
// `Back`, unless it is `returning` to one.
async function showing(request, show, returning = false) {
  const ticket = ++shown;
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

// The list, polled as the status is: each corpus's row from its record, its newest submission and its status, and
// the demonstration's offer while no corpus exists, or `demo` has neither a load nor a sealed batch (07 §9).
async function refresh(mine) {
  if (mine !== listing) return;
  try {
    const { items } = await mine.list.corpora();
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
    $("offer").hidden = !offered(items, answers.find(([corpus]) => corpus.corpus_id === DEMO)?.[1]);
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

// One of the views: `start`, `datasets`, `files` or `mapped`; the first two are places beside each other, the others
// a corpus's.
function views(shown) {
  const place = shown === "start" || shown === "datasets";
  $("sign-in").hidden = true;
  $("app").hidden = false;
  for (const id of ["start", "datasets", "files", "mapped"]) $(id).hidden = id !== shown;
  for (const id of ["corpus", "where", "typebar", "tabs"]) $(id).hidden = place;
  for (const id of ["start", "datasets"]) {
    if (id === shown) $(`place-${id}`).setAttribute("aria-current", "page");
    else $(`place-${id}`).removeAttribute("aria-current");
  }
  if (!place) $("places").hidden = true;
}

// The top bar of a corpus's view: its title, ID and entity types, and the view shown among the map and the documents.
function header(token, corpus, shown) {
  $("corpus-id").textContent = corpus;
  $("corpus-title").textContent = "";
  $("types").replaceChildren();
  for (const [id, hash] of [["tab-map", corpus], ["tab-files", `${corpus}/documents`]]) {
    $(id).href = `#${hash}`;
    if (id === shown) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  const here = () => location.hash.slice(1).split("/")[0] === corpus;
  const one = client(token, corpus);
  one.corpus().then(({ title }) => here() && ($("corpus-title").textContent = title), () => {}); // the view's to show
  one.types().then(({ labels }) => here() && showTypes($("types"), labels), () => {});
}

// Ends the view's session, whichever it is: its poll stops, and its answers and requests in flight are dropped.
function end() {
  api = listing = filing = gathering = null;
  drop();
  shown += 1;
  forget();
  unread();
}

function openList(token, note = "") {
  end();
  const mine = (listing = { token, note, list: client(token, "") });
  $("status").textContent = note;
  views("start");
  refresh(mine);
  // the datasets' tab only where their service answers: a stack without it has no such route to answer for
  mine.list.datasets().then(
    () => mine === listing && ($("places").hidden = false),
    () => mine === listing && ($("places").hidden = true),
  );
}

function openMap(token, corpus) {
  end(); // and nothing of a map before: its panel, selection and view, and its answers still in flight
  api = client(token, corpus);
  selected = null;
  view = null;
  panel.replaceChildren(...blank.cloneNode(true).childNodes);
  header(token, corpus, "tab-map");
  $("status").textContent = "";
  views("mapped");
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
  const [corpus, part] = location.hash.slice(1).split("/"); // as typed: one that is not a corpus's id is refused
  if (!corpus && part === "datasets") openDatasets(token);
  else if (corpus && part === "documents") openFiles(token, corpus);
  else if (corpus) openMap(token, corpus);
  else openList(token);
}

$("sign-in").addEventListener("submit", (event) => {
  event.preventDefault();
  sessionStorage.setItem("token", event.target.token.value);
  event.target.token.value = "";
  route();
});
$("sign-out").addEventListener("click", () => {
  sessionStorage.clear();
  location.reload();
});
$("corpus").addEventListener("click", () => (location.hash = ""));
window.addEventListener("hashchange", route);
// The demonstration (07 §9): corpus `demo` created with the deployment's defaults (the administrator), then a load of
// the page's titles file; a refusal is shown beside the button.
$("demo").addEventListener("click", async () => {
  const mine = listing;
  if (!mine) return;
  $("offered").textContent = "";
  try {
    const file = await fetch("demo/titles.txt");
    if (!file.ok) throw new Error(`the titles file answered ${file.status}`);
    const demo = client(mine.token, DEMO);
    await demo.create("Demonstration");
    await demo.load("demonstration", titles(await file.text()));
    if (mine === listing) openList(mine.token);
  } catch (error) {
    if (mine !== listing) return;
    if (error.status === 401) failed(error);
    else $("offered").textContent = refusal(error);
  }
});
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
  const files = [...form.files.files];
  const answers = [];
  const names = files.map((f) => f.name);
  const say = (text) => mine === filing && ($("selection-state").textContent = text);
  const draw = () => mine === filing && showFiles($("selected"), names, answers);
  const told = (n) => say(n ? `${n} in processing` : "sealing");
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  $("selection").hidden = false;
  draw();
  say("registering");
  button.disabled = true; // while the choice is sent; its seal waits on its own
  try {
    const key = mine.key ?? (mine.key = crypto.randomUUID());
    const { submission, whole } = await upload(mine.list, files, key, (at, answer) => ((answers[at] = answer), draw()));
    button.disabled = false;
    if (whole) mine.key = null; // answered whole: the next choice is another
    if (mine === filing) {
      documents(mine);
      if (whole) form.reset();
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

// A corpus created with the deployment's defaults (the administrator), then its documents view; an id that exists
// opens that corpus's documents, rather than renaming it.
$("create").addEventListener("submit", async (event) => {
  event.preventDefault();
  const mine = listing;
  if (!mine) return;
  const { id, title } = event.target;
  $("created").textContent = "";
  try {
    await open(client(mine.token, id.value), title.value.trim() || id.value);
    const opened = `${id.value}/documents`;
    event.target.reset();
    location.hash = opened;
  } catch (error) {
    if (mine !== listing) return;
    if (error.status === 401) failed(error);
    else $("created").textContent = refusal(error);
  }
});

// The datasets view: the datasets, the newest first, and the chosen one's files, polled. The newest is chosen first.
function openDatasets(token) {
  end();
  const mine = (gathering = { token, list: client(token, ""), chosen: null, detail: null });
  $("status").textContent = "";
  $("gather").reset();
  $("gather").querySelector("button").disabled = false;
  $("gathering").hidden = $("dataset").hidden = true;
  $("dataset-list").tBodies[0].replaceChildren();
  views("datasets");
  $("places").hidden = false;
  datasets(mine);
}

async function datasets(mine) {
  if (mine !== gathering) return;
  clearTimeout(mine.timer); // one poll, however often it is asked again
  const asked = (mine.asked = {}); // an answer an action has overtaken is dropped
  try {
    const { items } = await mine.list.datasets();
    const chosen = mine.chosen ?? items[0]?.dataset_id ?? null;
    const detail = chosen && (await mine.list.dataset(chosen));
    if (mine !== gathering || asked !== mine.asked) return;
    const choose = (id) => ((mine.chosen = id), datasets(mine));
    showDatasets($("dataset-list").tBodies[0], items.map(datasetRow), chosen, choose, (id) => (location.hash = id));
    $("status").textContent = count(items.length, "dataset");
    if (detail) chooseDataset(mine, detail);
  } catch (error) {
    if (mine !== gathering || asked !== mine.asked) return;
    failed(error);
  }
  mine.timer = setTimeout(() => datasets(mine), 2000);
}

// The chosen dataset's pane: what can be asked of it, and its files; the corpus's ID typed there outlives a poll.
function chooseDataset(mine, detail) {
  const another = mine.detail?.dataset_id !== detail.dataset_id;
  const offer = offers(detail);
  mine.detail = detail;
  $("dataset").hidden = false;
  $("dataset-title").textContent = detail.title;
  $("build").hidden = !offer.build;
  $("process").hidden = !offer.process && !offer.again;
  $("process").textContent = offer.process ? "Process" : "Process the failed files again";
  if (another) $("build").corpus.value = detail.build?.corpus_id ?? suggested(detail);
  if (another) mine.note = "";
  $("dataset-note").textContent = mine.note || detail.build?.reason || "";
  showParsed($("parsed"), detail.files);
}

// An action on the chosen dataset, its button held while it is asked; a refusal is shown in the dataset's pane.
async function act(mine, button, action) {
  button.disabled = true;
  mine.note = "";
  try {
    await action();
  } catch (error) {
    if (error.status === 401) return mine === gathering && failed(error);
    mine.note = refusal(error);
  } finally {
    button.disabled = false;
  }
  datasets(mine);
}

// A choice of files: a new dataset of them, each answer beside its file, processed as soon as all are sent.
$("gather").addEventListener("submit", async (event) => {
  event.preventDefault();
  const mine = gathering;
  if (!mine) return;
  const form = event.target;
  const files = [...form.files.files];
  const answers = [];
  const names = files.map((f) => f.name);
  const say = (text) => mine === gathering && ($("gathering-state").textContent = text);
  const draw = () => mine === gathering && showFiles($("gathered"), names, answers);
  $("gathering").hidden = false;
  draw();
  say("sending the files: keep the page open");
  event.submitter.disabled = true;
  try {
    const title = form.title.value.trim();
    mine.chosen = await gather(mine.list, title, files, (at, answer) => ((answers[at] = answer), draw()));
    if (mine !== gathering) return;
    const refused = answers.filter((answer) => answer.tone === "bad").length;
    say(refused ? `${count(refused, "file")} not taken` : "");
    $("gathering").hidden = !refused; // the dataset's pane shows the files from here on
    form.reset();
    datasets(mine);
  } catch (error) {
    if (mine !== gathering) return;
    if (error.status === 401) failed(error);
    else say(refusal(error));
  } finally {
    event.submitter.disabled = false;
  }
});
$("process").addEventListener("click", (event) => {
  const mine = gathering;
  if (mine?.detail) act(mine, event.currentTarget, () => mine.list.process(mine.detail.dataset_id));
});
$("build").addEventListener("submit", (event) => {
  event.preventDefault();
  const mine = gathering;
  if (!mine?.detail) return;
  const { detail } = mine;
  const corpus = event.target.corpus.value;
  act(mine, event.submitter, () => build(mine.list, client(mine.token, corpus), detail, corpus));
});

route();
