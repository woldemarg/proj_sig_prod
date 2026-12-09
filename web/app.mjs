// The Mind Map (07 §9, PL-61): asks once for a corpus and a role token, keeps them for the browser session only, and
// draws the served map, asking for a community's children as its circle grows; polls the corpus's status.

import { client } from "./api.mjs";
import { bounds, draw, fitted, hit, opened, panned, stale, world, zoomed } from "./map.mjs";
import { entity, follow, showChunk, showEntity, showNode, showResults } from "./panels.mjs";

const $ = (id) => document.getElementById(id);
const canvas = $("map");
const ctx = canvas.getContext("2d");
const panel = $("panel");
const tree = new Map(); // "top" or a community's reference → its answer of `GET /map`, with the window it was for
const asked = new Set();
let api = null;
let view = null;
let drawn = [];
let selected = null;
let served; // the served run, layout profile and map state the last status named: another drops the map
let generation = 0; // moves when the map is dropped, so that an answer asked before is dropped too
let shown = 0; // the panel's latest request: an earlier one's answer, arriving later, is dropped
let timer;

function failed(error) {
  if (error.status === 401) {
    sessionStorage.removeItem("token");
    api = null;
    signIn("The token was refused.");
    return;
  }
  $("status").textContent = `${error.code ?? "error"}: ${error.message}`;
}

function render() {
  drawn = draw(ctx, view, tree, selected);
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
        if (born === generation) tree.set(key, { ...answer, window: now });
        render();
      })
      .catch(failed)
      .finally(() => asked.delete(key));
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

// Shows `request`'s answer in the panel, unless another request was made since.
async function showing(request, show) {
  const ticket = ++shown;
  try {
    const answer = await request();
    if (ticket === shown) show(answer);
  } catch (error) {
    failed(error);
  }
}

// A node's details in the panel; with `move`, the view goes to its circle, in whatever branch it lies.
const openNode = (ref, move) =>
  showing(
    () => follow(ref, api.node),
    (detail) => {
      selected = detail.node_ref;
      showNode(panel, detail, go);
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
      if (served !== undefined) {
        tree.clear();
        generation += 1;
      }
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
  tree.clear();
  generation += 1;
  served = undefined;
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

start();
