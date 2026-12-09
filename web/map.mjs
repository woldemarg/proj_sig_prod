// The map (07 §9, PL-61): the served layout's circles, drawn on a canvas. A view is the point of the layout's frame
// at the canvas's centre and a scale in pixels per unit of that frame; every circle lies in the unit circle.

export const OPEN = 120; // a community at least this many pixels across shows its children
export const LABEL = 16; // the smallest radius, in pixels, that carries a label
const CHAR = 7; // the width of a label's character, in pixels, near enough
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

const FILL = ["#ffffff", "#d3e0f0", "#bcd0ea"]; // by level: a concept, then the two levels of communities

// Draws the top level and every opened community's children; returns the circles drawn, for `hit`.
export function draw(ctx, view, tree, selected) {
  ctx.clearRect(0, 0, view.width, view.height);
  const drawn = [];
  const layer = (key) => {
    const entry = tree.get(key);
    if (!entry) return;
    const at = new Map(entry.nodes.map((n) => [n.node_ref, n]));
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(60, 80, 120, 0.25)";
    for (const edge of entry.edges) {
      const [a, b] = [at.get(edge.source), at.get(edge.target)];
      if (!a || !b) continue;
      ctx.beginPath();
      ctx.moveTo(...screen(view, a.x, a.y));
      ctx.lineTo(...screen(view, b.x, b.y));
      ctx.stroke();
    }
    for (const node of entry.nodes) {
      if (!meets(view, node)) continue;
      const [px, py] = screen(view, node.x, node.y);
      const pr = node.r * view.scale;
      const open = node.node_ref.startsWith("community:") && 2 * pr >= OPEN;
      ctx.beginPath();
      ctx.arc(px, py, pr, 0, 2 * Math.PI);
      ctx.fillStyle = FILL[node.level];
      ctx.fill();
      ctx.lineWidth = node.node_ref === selected ? 3 : 1;
      ctx.strokeStyle = node.node_ref === selected ? "#c0392b" : "#6b7f99";
      ctx.stroke();
      drawn.push(node);
      if (open) layer(node.node_ref);
      const text = open && lends(node, tree.get(node.node_ref)) ? "" : caption(node, pr);
      if (text) {
        ctx.fillStyle = "#1d2733";
        ctx.font = "12px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(text, px, open ? py - pr + 16 : py + 4);
      }
    }
  };
  layer("top");
  return drawn;
}
