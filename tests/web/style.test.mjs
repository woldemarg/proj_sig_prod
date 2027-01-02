// The page's design (web/style.css, web/index.html; 07 §9, PL-101): every custom property read is defined, every text
// colour reads on every surface, every file the sheet names exists, and nothing is drawn by an image or inline style.

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

const WEB = new URL("../../web/", import.meta.url);
const file = (name) => readFileSync(new URL(name, WEB), "utf8");
const SHEET = file("style.css");
const MODULES = readdirSync(WEB).filter((name) => name.endsWith(".mjs"));
const ROOT = Object.fromEntries(
  [...SHEET.match(/:root\s*\{([^}]*)\}/)[1].matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]),
);

// A colour `#rrggbb` or `#rrggbbaa`, as red, green, blue and alpha.
function rgba(hex) {
  assert.match(hex, /^#([0-9a-f]{6}|[0-9a-f]{8})$/i, hex);
  const byte = (at) => parseInt(hex.slice(at, at + 2), 16);
  return [byte(1), byte(3), byte(5), hex.length === 9 ? byte(7) / 255 : 1];
}

const over = (top, ground) => rgba(top).slice(0, 3).map((c, i) => c * rgba(top)[3] + rgba(ground)[i] * (1 - rgba(top)[3]));

function luminance(rgb) {
  const [r, g, b] = rgb.map((c) => (c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

// WCAG's contrast ratio of two opaque colours.
function contrast(a, b) {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

const names = (prefix) => Object.keys(ROOT).filter((name) => name.startsWith(prefix));

test("every custom property the sheet and the modules read is defined", () => {
  const read = [...SHEET.matchAll(/var\((--[\w-]+)/g)].map((m) => m[1]);
  for (const name of MODULES) read.push(...[...file(name).matchAll(/["'`](--[\w-]+)["'`]/g)].map((m) => m[1]));
  assert.ok(read.length > 20);
  assert.deepEqual(read.filter((name) => !(name in ROOT)), []);
});

test("every text colour has a contrast of at least 4.5 on every surface, the inverse on its own fills", () => {
  const pane = ROOT["--surface-pane"];
  const surfaces = names("--surface-").map((name) => [name, over(ROOT[name], pane)]);
  const texts = names("--text-").filter((name) => name !== "--text-inverse");
  assert.ok(surfaces.length >= 4 && texts.length >= 4);
  const low = [];
  for (const text of texts) {
    for (const [surface, ground] of surfaces) {
      const ratio = contrast(over(ROOT[text], pane), ground);
      if (ratio < 4.5) low.push(`${text} on ${surface}: ${ratio.toFixed(2)}`);
    }
  }
  // a control's text on its fills: the primary button's on white, the others' on the pane's tints, and an input's
  // placeholder under the pointer
  const controls = [
    ["--text-inverse", "--control-primary"],
    ["--text-inverse", "--control-primary-pressed"],
    ["--text-primary", "--control"],
    ["--text-primary", "--control-pressed"],
    ["--text-tertiary", "--control"],
  ];
  for (const [text, fill] of controls) {
    const ratio = contrast(over(ROOT[text], pane), over(ROOT[fill], pane));
    if (ratio < 4.5) low.push(`${text} on ${fill}: ${ratio.toFixed(2)}`);
  }
  assert.deepEqual(low, []);
});

test("every file the sheet names is a file of the page, and each typeface has its Latin and Cyrillic files", () => {
  const urls = [...SHEET.matchAll(/url\("([^"]+)"\)/g)].map((m) => m[1]);
  assert.deepEqual(urls.filter((url) => !existsSync(new URL(url, WEB))), []);
  for (const face of ["Sans-Regular", "Sans-Medium", "Sans-SemiBold", "Mono-Regular"]) {
    for (const script of ["Latin1", "Cyrillic"]) assert.ok(urls.includes(`fonts/IBMPlex${face}-${script}.woff2`), face);
  }
  assert.match(file("fonts/OFL.txt"), /SIL OPEN FONT LICENSE Version 1\.1/);
});

test("the table of a node's entities is laid out as a table: no rule outside the panel names its class", () => {
  const [, name] = file("panels.mjs").match(/el\("table", null, \{ className: "(\w+)" \}/);
  const rules = [...SHEET.matchAll(/([^{}]+)\{/g)].map((m) => m[1].replace(/\/\*.*?\*\//gs, "").trim());
  const naming = rules.filter((rule) => new RegExp(`\\.${name}\\b`).test(rule));
  assert.ok(naming.length);
  assert.deepEqual(naming.filter((rule) => !rule.startsWith(`#panel .${name}`)), []);
});

// A module may set a custom property the sheet defines, as the details' width; no other style.
test("the markup and the modules hold no image, no icon element and no inline style", () => {
  assert.doesNotMatch(file("index.html"), /<(svg|img|style)\b|\sstyle\s*=/i);
  for (const name of MODULES) {
    // a tag or attribute named by a string reaches the page through any helper, so the strings are what is checked
    const code = file(name);
    assert.doesNotMatch(code, /["'`](svg|img)["'`]|createElementNS|\.style\b(?!\.setProperty\(["'`]--)|\bstyle\s*:|["'`]style["'`]|innerHTML/, name);
  }
});
