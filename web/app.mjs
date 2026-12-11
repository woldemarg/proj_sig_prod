// The Mind Map (07 §9, PL-61): asks once for a corpus and a role token, keeps them for the browser session only, and
// draws the served map, asking for a community's children as its circle grows; polls the corpus's status.

import { client } from "./api.mjs";
import { bounds, draw, fitted, hit, mixed, opened, palette, panned, stale, world, zoomed } from "./map.mjs";
import { entity, follow, showChunk, showEntity, showNode, showResults, showSummary, summarisable } from "./panels.mjs";
import { held, read } from "./sse.mjs";

const $ = (id) => document.getElementById(id);
const canvas = $("map");
const ctx = canvas.getContext("2d");
const panel = $("panel");
const blank = panel.cloneNode(true); // the panel before a node is opened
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
let reading = null; // the panel's summary stream: another panel, a refresh or a new session aborts it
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
  if (!api) return; // the session was refused already
  if (error.status === 401) {
    sessionStorage.removeItem("token");
    api = null;
    signIn("The token was refused.");
    return;
  }
  $("status").textContent = `${error.code ?? "error"}: ${error.message}`;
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

// Shows `request`'s answer in the panel, unless another request was made since.
async function showing(request, show) {
  const ticket = ++shown;
  try {
    const answer = await request();
    if (ticket !== shown) return;
    unread(); // the panel's stream ends only when another panel takes its place, not when the request for it fails
    show(answer);
  } catch (error) {
    if (ticket === shown) failed(error);
  }
}

// A node's details in the panel; with `move`, the view goes to its circle, in whatever branch it lies.
const openNode = (ref, move) =>
  showing(
    () => follow(ref, api.node),
    (detail) => {
      if (mixed(tree, detail)) drop(); // its position is in another run's layout
      selected = detail.node_ref;
      const summary = showNode(panel, detail, go);
      if (summarisable(detail)) summarise(summary, detail.node_ref, held(detail.summary));
      const circle = detail.position;
      if (move && circle) view = fitted(view.width, view.height, { ...circle, r: circle.level ? circle.r : 4 * circle.r });
      render();
    },
  );

const go = {
  node: (ref) => openNode(ref, true),
  entity: (ref) => showing(() => entity(ref, api), (found) => showEntity(panel, found, go)),
  chunk: (id) => showing(() => api.chunk(id), (chunk) => showChunk(panel, chunk, go)),
};

// Polls the status while `asking` is the page's client; a sign-in since has its own loop.
async function poll(asking) {
  if (asking !== api) return;
  try {
    const status = await asking.status();
    if (asking !== api) return;
    const epoch = status.epoch ?? "none";
    $("status").textContent = `${status.corpus_id} · epoch ${epoch} · lag ${status.lag ?? "none"} · map ${status.map_state}`;
    const now = [status.run_id, status.layout, status.map_state].join(" ");
    if (now !== served) {
      if (served !== undefined) drop();
      served = now;
      render();
    }
  } catch (error) {
    if (asking === api) failed(error);
  }
  setTimeout(() => poll(asking), 5000);
}

function signIn(message) {
  $("app").hidden = true;
  $("sign-in").hidden = false;
  $("refused").textContent = message;
  const form = $("sign-in");
  form.corpus.value = sessionStorage.getItem("corpus") || location.hash.slice(1);
}

function start() {
  const [token, corpus] = [sessionStorage.getItem("token"), sessionStorage.getItem("corpus")];
  if (!token || !corpus) return signIn("");
  api = client(token, corpus);
  drop(); // and nothing of a session before: its panel, selection and view, and its answers still in flight
  shown += 1;
  unread();
  selected = null;
  view = null;
  panel.replaceChildren(...blank.cloneNode(true).childNodes);
  $("sign-in").hidden = true;
  $("app").hidden = false;
  resize();
  render();
  poll(api);
}

$("sign-in").addEventListener("submit", (event) => {
  event.preventDefault();
  sessionStorage.setItem("corpus", event.target.corpus.value.trim());
  sessionStorage.setItem("token", event.target.token.value);
  event.target.token.value = "";
  start();
});
$("sign-out").addEventListener("click", () => {
  sessionStorage.clear();
  location.reload();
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
window.addEventListener("resize", () => {
  if (!api) return;
  resize();
  render();
});
// Labels drawn before the page's typefaces arrived are in a fallback face until the canvas is drawn again.
document.fonts.addEventListener("loadingdone", () => api && view && render());

start();
