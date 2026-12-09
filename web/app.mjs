// The Mind Map (07 §9, PL-61): asks once for a corpus and a role token, keeps them for the browser session only, and
// draws the served map, asking for a community's children as its circle grows; polls the corpus's status.

import { client } from "./api.mjs";
import { bounds, draw, fitted, hit, opened, panned, stale, world, zoomed } from "./map.mjs";
import { follow, showChunk, showEntity, showNode, showResults } from "./panels.mjs";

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
let layout;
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
  const now = bounds(view);
  for (const [key, parent] of [["top", null], ...opened(view, drawn).map((n) => [n.node_ref, n.node_ref])]) {
    if (asked.has(key) || !stale(tree.get(key), now)) continue;
    asked.add(key);
    api
      .map({ parent, bbox: now })
      .then((answer) => {
        tree.set(key, { ...answer, window: now });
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

// A node's details in the panel; with `move`, the view goes to its circle, in whatever branch it lies.
async function openNode(ref, move) {
  try {
    const detail = await follow(ref, api.node);
    selected = detail.node_ref;
    showNode(panel, detail, go);
    const circle = detail.position;
    if (move && circle) view = fitted(view.width, view.height, { ...circle, r: circle.level ? circle.r : 4 * circle.r });
    render();
  } catch (error) {
    failed(error);
  }
}

async function openEntity(ref) {
  try {
    const [detail, mentions, around] = await Promise.all([
      follow(ref, api.node),
      api.neighbors(ref, "MENTIONS", 50),
      api.subgraph([ref], 2, ["MENTIONS", "ACTIVATES"]),
    ]);
    const concepts = around.nodes.filter((n) => n.node_ref.startsWith("concept:"));
    showEntity(panel, detail, mentions.nodes, concepts, go);
  } catch (error) {
    failed(error);
  }
}

const go = {
  node: (ref) => openNode(ref, true),
  entity: openEntity,
  chunk: (id) =>
    api
      .chunk(id)
      .then((chunk) => showChunk(panel, chunk, go))
      .catch(failed),
};

async function poll() {
  if (!api) return;
  try {
    const status = await api.status();
    const epoch = status.epoch ?? "none";
    $("status").textContent = `${status.corpus_id} · epoch ${epoch} · lag ${status.lag ?? "none"} · map ${status.map_state}`;
    if (layout !== undefined && status.layout !== layout) tree.clear();
    if (status.layout !== layout) render();
    layout = status.layout;
  } catch (error) {
    failed(error);
  }
  setTimeout(poll, 5000);
}

function signIn(message) {
  $("app").hidden = true;
  $("sign-in").hidden = false;
  $("refused").textContent = message;
  const form = $("sign-in");
  form.corpus.value = sessionStorage.getItem("corpus") || decodeURIComponent(location.hash.slice(1));
}

function start() {
  const [token, corpus] = [sessionStorage.getItem("token"), sessionStorage.getItem("corpus")];
  if (!token || !corpus) return signIn("");
  api = client(token, corpus);
  tree.clear();
  layout = undefined;
  $("sign-in").hidden = true;
  $("app").hidden = false;
  resize();
  render();
  poll();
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
  api
    .search(form.get("query"), form.get("mode"))
    .then((found) => showResults(panel, found, go))
    .catch(failed);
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
window.addEventListener("resize", () => {
  if (!api) return;
  resize();
  render();
});

start();
