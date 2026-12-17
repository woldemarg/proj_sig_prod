// The map's arithmetic (web/map.mjs): the window, zooming, the communities a view opens, hit testing, labels.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  bounds, caption, draw, faint, fitted, hit, LABEL, lends, meets, mixed, OPEN, opened, PALETTE, panned, screen, SMALL,
  stale, world, zoomed,
} from "../../web/map.mjs";

const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

test("a fitted view shows the circle whole, centred", () => {
  const view = fitted(800, 600, { x: 0.25, y: -0.5, r: 0.1 });
  const { x0, y0, x1, y1 } = bounds(view);
  close((x0 + x1) / 2, 0.25);
  close((y0 + y1) / 2, -0.5);
  assert.ok(y1 - y0 >= 0.2 && x1 - x0 >= 0.2);
  close(view.scale, 600 / 0.22);
});

test("screen and world invert each other", () => {
  const view = { x: 0.1, y: 0.2, scale: 300, width: 640, height: 480 };
  const [px, py] = screen(view, -0.3, 0.7);
  const [x, y] = world(view, px, py);
  close(x, -0.3);
  close(y, 0.7);
});

test("zooming keeps the point under the cursor, within the scale's bounds", () => {
  const view = fitted(800, 600);
  const before = world(view, 100, 50);
  const nearer = zoomed(view, 100, 50, 3);
  close(nearer.scale, view.scale * 3);
  const after = world(nearer, 100, 50);
  close(after[0], before[0]);
  close(after[1], before[1]);
  assert.ok(zoomed(view, 0, 0, 1e-9).scale >= view.scale / 4 - 1e-9);
  assert.ok(zoomed(view, 0, 0, 1e30).scale <= 1e7);
});

test("panning moves the frame with the pointer", () => {
  const view = fitted(800, 600);
  const moved = panned(view, 30, -20);
  const [x, y] = world(moved, 430, 280);
  const [x0, y0] = world(view, 400, 300);
  close(x, x0);
  close(y, y0);
});

test("a circle meets the window when its centre is no farther from it than its radius", () => {
  const view = { x: 0, y: 0, scale: 100, width: 200, height: 200 }; // the window is [-1, 1] squared
  assert.ok(meets(view, { x: 1.5, y: 0, r: 0.5 }));
  assert.ok(!meets(view, { x: 1.5, y: 0, r: 0.49 }));
  assert.ok(meets(view, { x: 0, y: 0, r: 0.01 }));
  assert.ok(!meets(view, { x: 1.3, y: 1.3, r: 0.4 })); // past the corner by more than its radius
});

test("only a community drawn large enough and in the window is opened", () => {
  const view = { x: 0, y: 0, scale: 100, width: 200, height: 200 };
  const big = OPEN / 200 + 0.01;
  const nodes = [
    { node_ref: "community:1", x: 0, y: 0, r: big },
    { node_ref: "community:2", x: 0, y: 0, r: big / 2 },
    { node_ref: "concept:3", x: 0, y: 0, r: big },
    { node_ref: "community:4", x: 5, y: 5, r: big },
  ];
  assert.deepEqual(opened(view, nodes).map((n) => n.node_ref), ["community:1"]);
});

test("a hit is the innermost circle under the point", () => {
  const circles = [
    { node_ref: "community:1", x: 0, y: 0, r: 1 },
    { node_ref: "community:2", x: 0.5, y: 0, r: 0.4 },
    { node_ref: "concept:3", x: 0.6, y: 0, r: 0.05 },
  ];
  assert.equal(hit(circles, 0.6, 0.01).node_ref, "concept:3");
  assert.equal(hit(circles, 0.3, 0).node_ref, "community:2");
  assert.equal(hit(circles, -0.5, 0).node_ref, "community:1");
  assert.equal(hit(circles, 2, 0), null);
  const sole = [circles[0], { node_ref: "community:5", x: 0, y: 0, r: 1 }, { node_ref: "concept:6", x: 0, y: 0, r: 1 }];
  assert.equal(hit(sole, 0, 0).node_ref, "concept:6"); // a sole child on its parent's circle, drawn after it
});

test("a community leaves its label to a sole child on its circle, and only then", () => {
  const node = { node_ref: "community:1", x: 0, y: 0, r: 0.5 };
  assert.equal(lends(node, undefined), false); // its children not asked for yet
  assert.equal(lends(node, { nodes: [{ node_ref: "community:2", x: 0, y: 0, r: 0.5 }] }), true);
  const two = [
    { node_ref: "community:2", x: -0.25, y: 0, r: 0.25 },
    { node_ref: "community:3", x: 0.25, y: 0, r: 0.25 },
  ];
  assert.equal(lends(node, { nodes: two }), false);
  assert.equal(lends(node, { nodes: two.slice(0, 1) }), false); // one child of several in a window
});

test("an answer of another run than the map holds mixes runs", () => {
  const tree = new Map();
  const of = (run_id) => ({ basis: { epoch: 8, run_id } });
  assert.equal(mixed(tree, of("r1")), false); // an empty map holds no run
  tree.set("top", of("r1"));
  assert.equal(mixed(tree, of("r1")), false);
  assert.equal(mixed(tree, of("r2")), true);
  assert.equal(mixed(tree, of(null)), true); // the map is no longer served
});

test("a caption is the title, else the first terms, else the reference, cut to the circle", () => {
  const node = { node_ref: "concept:7", title: null, top_terms: ["alpha", "beta", "gamma", "delta"] };
  assert.equal(caption(node, LABEL - 1), "");
  assert.equal(caption(node, 200), "alpha, beta, gamma");
  assert.equal(caption({ ...node, title: "A title" }, 200), "A title");
  assert.equal(caption({ ...node, top_terms: [] }, 200), "concept:7");
  const cut = caption(node, 30);
  assert.ok(cut.endsWith("…") && cut.length === Math.floor(60 / 7));
  assert.equal(caption({ ...node, title: "<b>x</b>" }, 200), "<b>x</b>"); // characters, which the canvas draws as such
});

test("a whole answer is asked again for a window it does not contain, a cut one for any other window", () => {
  const window = { x0: -1, y0: -1, x1: 1, y1: 1 };
  assert.ok(stale(undefined, window));
  assert.ok(!stale({ truncated: false, window }, { ...window }));
  assert.ok(!stale({ truncated: false, window }, { x0: 0, y0: 0, x1: 0.5, y1: 0.5 }));
  for (const side of [{ x0: -1.1 }, { y0: -1.1 }, { x1: 1.1 }, { y1: 1.1 }]) {
    assert.ok(stale({ truncated: false, window }, { ...window, ...side }), JSON.stringify(side)); // zoomed out or panned
  }
  assert.ok(!stale({ truncated: true, window }, { ...window }));
  assert.ok(stale({ truncated: true, window }, { ...window, x1: 0.9 }));
});

test("the drawing takes every colour and its labels' typeface from the palette, and reads every key of it", () => {
  const set = [];
  const ctx = new Proxy({}, {
    get: (held, key) => (key in held ? held[key] : () => {}),
    set: (held, key, value) => (set.push([key, value]), (held[key] = value), true),
  });
  const colours = Object.fromEntries(Object.keys(PALETTE).map((key) => [key, `<${key}>`]));
  const circle = (node_ref, level, x, r) => ({ node_ref, level, x, y: 0, r, title: node_ref, top_terms: [] });
  const tree = new Map([
    ["top", { nodes: [circle("community:2", 2, 0, 0.5), { ...circle("community:3", 2, 0.9, 0.05), size: 1 }], edges: [] }],
    ["community:2", {
      nodes: [circle("community:1", 1, -0.1, 0.3), circle("concept:1", 0, 0.32, 0.1)],
      edges: [{ source: "community:1", target: "concept:1" }],
    }],
  ]);
  const drawn = draw(ctx, fitted(800, 800), tree, "concept:1", colours);
  assert.deepEqual(drawn.map((n) => n.node_ref), ["community:2", "community:1", "concept:1", "community:3"]);
  const styles = set.filter(([key]) => key === "fillStyle" || key === "strokeStyle").map(([, value]) => value);
  assert.deepEqual(styles.filter((value) => !/^<\w+>$/.test(value)), []); // no colour of its own
  const fills = set.filter(([key, value]) => key === "fillStyle" && value !== "<label>").map(([, value]) => value);
  assert.deepEqual(fills, ["<top>", "<community>", "<concept>"]); // each level its own fill, in the drawing's order
  const fonts = set.filter(([key]) => key === "font").map(([, value]) => value);
  assert.ok(fonts.length && fonts.every((font) => font.endsWith("<font>")));
  const read = new Set([...styles, ...fonts.map(() => "<font>")]);
  assert.deepEqual(Object.values(colours).filter((value) => !read.has(value)), []);
});

// A context that records each call with the state set before it; the palette's keys as colours; a sized circle.
const recorder = () => {
  const calls = [];
  const ctx = new Proxy({}, {
    get: (held, key) => (key in held ? held[key] : (...args) => calls.push([key, args, { ...held }])),
    set: (held, key, value) => ((held[key] = value), true),
  });
  return { ctx, calls };
};
const colours = Object.fromEntries(Object.keys(PALETTE).map((key) => [key, `<${key}>`]));
const circle = (node_ref, level, x, r, size) => ({
  node_ref, level, x, y: 0, r, size, title: node_ref.slice(-1), top_terms: [],
});

test("a community with fewer memberships than the threshold is faint", () => {
  assert.equal(faint({ size: SMALL - 1 }), true);
  assert.equal(faint({ size: SMALL }), false);
  assert.equal(faint({ size: 0 }), true);
});

test("a faint top-level community is drawn as a faint ring without a label, and can still be clicked", () => {
  const { ctx, calls } = recorder();
  const tree = new Map([
    ["top", {
      nodes: [circle("community:2", 2, -0.5, 0.05, SMALL), circle("community:3", 2, 0.5, 0.05, SMALL - 1)],
      edges: [],
    }],
  ]);
  const drawn = draw(ctx, fitted(800, 800), tree, null, colours);
  assert.deepEqual(drawn.map((n) => n.node_ref), ["community:2", "community:3"]); // both answer a click
  const fills = calls.filter(([key]) => key === "fill").map(([, , held]) => held.fillStyle);
  assert.deepEqual(fills, ["<top>"]); // the faint one is not filled
  const strokes = calls.filter(([key]) => key === "stroke").map(([, , held]) => held.strokeStyle);
  assert.deepEqual(strokes, ["<line>", "<edge>"]);
  const labels = calls.filter(([key]) => key === "fillText").map(([, [text]]) => text);
  assert.deepEqual(labels, ["2"]); // both are wide enough to carry one
  calls.length = 0;
  const near = draw(ctx, { ...fitted(800, 800), x: 0.5, scale: 2000 }, tree, null, colours);
  assert.deepEqual(near.map((n) => n.node_ref), ["community:3"]);
  assert.deepEqual(calls.filter(([key]) => key === "fill").map(([, , held]) => held.fillStyle), ["<top>"]); // opened
  const selected = draw(ctx, fitted(800, 800), tree, "community:3", colours);
  assert.equal(selected.length, 2);
  assert.equal(calls.filter(([key]) => key === "stroke").at(-1)[2].strokeStyle, "<selected>"); // a chosen one shows
});

test("a top level of small communities only is drawn as any other", () => {
  const { ctx, calls } = recorder();
  const tree = new Map([
    ["top", {
      nodes: [circle("community:2", 2, -0.5, 0.05, SMALL - 1), circle("community:3", 2, 0.5, 0.05, 1)],
      edges: [],
    }],
  ]);
  draw(ctx, fitted(800, 800), tree, null, colours);
  assert.deepEqual(calls.filter(([key]) => key === "fill").map(([, , held]) => held.fillStyle), ["<top>", "<top>"]);
  assert.deepEqual(calls.filter(([key]) => key === "fillText").map(([, [text]]) => text), ["2", "3"]);
});

test("a small community below the top level is drawn as any other", () => {
  const { ctx, calls } = recorder();
  const tree = new Map([
    ["top", { nodes: [circle("community:2", 2, 0, 0.5, 100)], edges: [] }],
    ["community:2", { nodes: [circle("community:1", 1, 0, 0.1, 1)], edges: [] }], // drawn, not opened
  ]);
  draw(ctx, fitted(800, 800), tree, null, colours);
  const fills = calls.filter(([key]) => key === "fill").map(([, , held]) => held.fillStyle);
  assert.deepEqual(fills, ["<top>", "<community>"]);
  assert.ok(calls.some(([key, [text]]) => key === "fillText" && text === "1"));
});

test("only the selected circle's edges are drawn, faintly, and the circles they reach are outlined faintly", () => {
  const { ctx, calls } = recorder();
  const tree = new Map([
    ["top", {
      nodes: [circle("concept:1", 0, -0.5, 0.05, 1), circle("concept:2", 0, 0, 0.05, 1), circle("concept:3", 0, 0.5, 0.05, 1)],
      edges: [{ source: "concept:1", target: "concept:2" }, { source: "concept:2", target: "concept:3" }],
    }],
  ]);
  draw(ctx, fitted(800, 800), tree, null, colours);
  assert.equal(calls.filter(([key]) => key === "lineTo").length, 0); // nothing selected, no edge
  calls.length = 0;
  draw(ctx, fitted(800, 800), tree, "concept:1", colours);
  assert.equal(calls.filter(([key]) => key === "lineTo").length, 1);
  const strokes = calls.filter(([key]) => key === "stroke").map(([, , held]) => [held.strokeStyle, held.globalAlpha]);
  const faintly = ["<selected>", 0.35];
  assert.deepEqual(strokes, [faintly, ["<selected>", 1], faintly, ["<line>", 1]]); // edge, chosen, linked, other
});

test("a selected community draws no edges", () => {
  const { ctx, calls } = recorder();
  const tree = new Map([
    ["top", {
      nodes: [circle("community:1", 2, -0.5, 0.05, SMALL), circle("community:2", 2, 0.5, 0.05, SMALL)],
      edges: [{ source: "community:1", target: "community:2" }],
    }],
  ]);
  draw(ctx, fitted(800, 800), tree, "community:1", colours);
  assert.equal(calls.filter(([key]) => key === "lineTo").length, 0);
  const strokes = calls.filter(([key]) => key === "stroke").map(([, , held]) => held.strokeStyle);
  assert.deepEqual(strokes, ["<selected>", "<line>"]);
});
