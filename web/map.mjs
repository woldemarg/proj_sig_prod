// The map (07 §9, PL-61): the served layout's circles, drawn on a canvas. A view is the point of the layout's frame
// at the canvas's centre and a scale in pixels per unit of that frame; every circle lies in the unit circle.

export const OPEN = 120; // a community at least this many pixels across shows its children
export const LABEL = 16; // the smallest radius, in pixels, that carries a label
export const SMALL = 10; // a top-level community with fewer memberships is drawn faint and unlabelled
const CHAR = 7; // the width of a label's character, in pixels, near enough
const LINKED = 0.35; // the opacity of a selected circle's links and of the circles they reach
const LEAST = 0.25; // the smallest scale, as a share of the one that fits the unit circle
const MOST = 1e7; // the largest scale

export function fitted(width, height, circle = { x: 0, y: 0, r: 1 }) {
  const scale = Math.min(width, height) / (2.2 * circle.r);
  return { x: circle.x, y: circle.y, scale: Math.min(scale, MOST), width, height };
}

export function screen(view, x, y) {
  return [(x - view.x) * view.scale + view.width / 2, (y - view.y) * view.scale + view.height / 2];
}

export function world(view, px, py) {
  return [(px - view.width / 2) / view.scale + view.x, (py - view.height / 2) / view.scale + view.y];
}

// The part of the layout's frame the canvas shows, as `bbox` takes it.
export function bounds(view) {
  const [x0, y0] = world(view, 0, 0);
  const [x1, y1] = world(view, view.width, view.height);
  return { x0, y0, x1, y1 };
}

// The view zoomed by `factor` about the canvas point (px, py), which stays over the same point of the frame.
export function zoomed(view, px, py, factor) {
  const least = (LEAST * Math.min(view.width, view.height)) / 2.2;
  const scale = Math.min(Math.max(view.scale * factor, least), MOST);
  const [x, y] = world(view, px, py);
  return { ...view, scale, x: x - (px - view.width / 2) / scale, y: y - (py - view.height / 2) / scale };
}

export function panned(view, dx, dy) {
  return { ...view, x: view.x - dx / view.scale, y: view.y - dy / view.scale };
}

export function meets(view, circle) {
  const { x0, y0, x1, y1 } = bounds(view);
  return Math.hypot(Math.max(x0 - circle.x, 0, circle.x - x1), Math.max(y0 - circle.y, 0, circle.y - y1)) <= circle.r;
}

// The communities whose children the view shows: drawn large enough, and meeting the window.
export function opened(view, nodes) {
  return nodes.filter((n) => n.node_ref.startsWith("community:") && 2 * n.r * view.scale >= OPEN && meets(view, n));
}

export const faint = (node) => node.size < SMALL;

// The innermost circle under the frame's point (x, y), or null. A sole child lies on its parent's circle and is drawn
// after it: of equal circles the later one is innermost.
export function hit(circles, x, y) {
  let found = null;
  for (const c of circles) if (Math.hypot(x - c.x, y - c.y) <= c.r && (!found || c.r <= found.r)) found = c;
  return found;
}

// Whether a community leaves its label to a sole child, which the packing lays on its circle; `entry` is the answer
// that holds its children.
export function lends(node, entry) {
  return Boolean(entry?.nodes.some((child) => child.r === node.r));
}

// Whether `answer` names another run than the map's answers in `tree` hold: the map then starts again, since it never
// shows positions of one run with communities of another (07 §4).
export function mixed(tree, answer) {
  const [held] = tree.values();
  return held !== undefined && held.basis.run_id !== answer.basis.run_id;
}

// What a circle of `radius` pixels says: its summary's title, else its top terms, else its reference; cut to fit.
export function caption(node, radius) {
  if (radius < LABEL) return "";
  const text = node.title || node.top_terms.slice(0, 3).join(", ") || node.node_ref;
  const room = Math.max(Math.floor((2 * radius) / CHAR), 4);
  return text.length <= room ? text : `${text.slice(0, room - 1)}…`;
}

// Whether `entry`, an answer for its `window`, must be asked again for the window `now`. An answer holds the circles
// that meet its window, all of them unless its limit cut it: a whole one is asked again for a window it does not
// contain, a cut one for any other window.
export function stale(entry, now) {
  if (!entry) return true;
  const { x0, y0, x1, y1 } = entry.window;
  if (entry.truncated) return x0 !== now.x0 || y0 !== now.y0 || x1 !== now.x1 || y1 !== now.y1;
  return now.x0 < x0 || now.y0 < y0 || now.x1 > x1 || now.y1 > y1;
}

// The drawing's colours and its labels' typeface: custom properties of the page's style sheet (07 §9, PL-101). A
// community's fill is a tint, so a level-1 community lies lighter on its level-2 one; a concept is a dark disc.
export const PALETTE = {
  concept: "--surface-page",
  community: "--surface-selected",
  top: "--surface-input",
  line: "--line-strong",
  edge: "--line",
  selected: "--accent",
  label: "--text-primary",
  font: "--font-sans",
};
const FILL = ["concept", "community", "top"]; // the palette's keys by level: a concept, then the two levels

// The palette's values, each read once by `read` from its custom property.
export function palette(read) {
  return Object.fromEntries(Object.entries(PALETTE).map(([key, name]) => [key, read(name)]));
}

// Draws the top level and every opened community's children in `colours` (as `palette` gives them); returns the
// circles drawn, for `hit`. Only a selected topic's edges are drawn, faintly, and the topics they reach outlined.
export function draw(ctx, view, tree, selected, colours) {
  ctx.clearRect(0, 0, view.width, view.height);
  const drawn = [];
  const mute = !tree.get("top")?.nodes.every(faint); // a top level of small ones only is drawn whole
  const topic = selected?.startsWith("concept:");
  const touches = (edge) => topic && (edge.source === selected || edge.target === selected);
  const linked = new Set([...tree.values()].flatMap((e) => e.edges.filter(touches)).flatMap((e) => [e.source, e.target]));
  linked.delete(selected);
  const layer = (key) => {
    const entry = tree.get(key);
    if (!entry) return;
    const at = new Map(entry.nodes.map((n) => [n.node_ref, n]));
    ctx.lineWidth = 1;
    ctx.strokeStyle = colours.selected;
    ctx.globalAlpha = LINKED;
    for (const edge of entry.edges.filter(touches)) {
      const [a, b] = [at.get(edge.source), at.get(edge.target)];
      if (!a || !b) continue;
      ctx.beginPath();
      ctx.moveTo(...screen(view, a.x, a.y));
      ctx.lineTo(...screen(view, b.x, b.y));
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
    for (const node of entry.nodes) {
      if (!meets(view, node)) continue;
      const [px, py] = screen(view, node.x, node.y);
      const pr = node.r * view.scale;
      const open = node.node_ref.startsWith("community:") && 2 * pr >= OPEN;
      const quiet = key === "top" && mute && !open && faint(node);
      ctx.beginPath();
      ctx.arc(px, py, pr, 0, 2 * Math.PI);
      if (!quiet) {
        ctx.fillStyle = colours[FILL[node.level]];
        ctx.fill();
      }
      const near = linked.has(node.node_ref);
      ctx.lineWidth = node.node_ref === selected ? 2 : 1;
      ctx.strokeStyle = node.node_ref === selected || near ? colours.selected : quiet ? colours.edge : colours.line;
      if (near) ctx.globalAlpha = LINKED;
      ctx.stroke();
      ctx.globalAlpha = 1;
      drawn.push(node);
      if (open) layer(node.node_ref);
      const text = quiet || (open && lends(node, tree.get(node.node_ref))) ? "" : caption(node, pr);
      if (text) {
        ctx.fillStyle = colours.label;
        ctx.font = `12px ${colours.font}`;
        ctx.textAlign = "center";
        ctx.fillText(text, px, open ? py - pr + 16 : py + 4);
      }
    }
  };
  layer("top");
  return drawn;
}
