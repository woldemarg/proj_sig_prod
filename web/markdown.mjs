// The Markdown of an answer and of a note as nodes: headings, lists, tables, bold, italic and code, and the marks that
// cite. Anything else stays as it is written. Every string is set as text (11 §6).

import { box, el } from "./panels.mjs";

const REF = "(?:(?:chunk|entity|concept|community):[1-9]\\d*|document:[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})";
const CODE = "`[^`\\n]+`";
const BOLD = "\\*\\*(?=\\*?[^\\s*])(?:(?!\\*\\*(?!\\*)).)+(?<=\\S)\\*\\*"; // to the next sign, the last two of three; a longer run is text
const ITALIC = "(?<![\\p{L}\\p{N}_*])\\*[^\\s*](?:[^*\\n]*[^\\s*])?\\*(?![\\p{L}\\p{N}_*])";
const INLINE = new RegExp(`(${CODE}|${BOLD}|${ITALIC}|\\[${REF}(?:, ${REF})*\\])`, "u");

const FENCE = /^\s*```[^`]*$/;
const HEADING = /^(#{1,6})\s+(\S.*)$/;
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(\S.*)$/;
const RULE = /^\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?$/; // of a line without the spaces around it
const PLACE = /^\s*\[\[([^\]]+)\]\]\s*$/;

const indent = (line) => line.length - line.trimStart().length;

// `text` as Markdown. `cite` gives what stands for a reference; `placed`, what stands in the place of a line that holds
// only `[[path]]`, or null.
export function markdown(text, cite, placed = () => null) {
  return blocks(text.split("\n"), cite, placed);
}

function inline(text, cite) {
  return text.split(INLINE).flatMap((piece, n) => {
    if (n % 2 === 0) return piece ? [piece] : [];
    if (piece[0] === "`") return [el("code", piece.slice(1, -1))];
    if (piece[0] === "[") return piece.slice(1, -1).split(", ").map((ref) => cite(ref));
    const [tag, wide] = piece.startsWith("**") ? ["strong", 2] : ["em", 1];
    return [box(tag, inline(piece.slice(wide, -wide), cite))];
  });
}

const tabled = (lines, at) => lines[at].includes("|") && lines[at + 1]?.includes("|") && RULE.test(lines[at + 1].trim());

// Whether a block of its own begins at a line that follows a paragraph's; a sentence may begin with a number.
function begins(lines, at) {
  const [, , sign] = ITEM.exec(lines[at]) ?? [];
  return [FENCE, HEADING, PLACE].some((one) => one.test(lines[at])) || /^([-*+]|1[.)])$/.test(sign) || tabled(lines, at);
}

function blocks(lines, cite, placed) {
  const nodes = [];
  let at = 0;
  const taken = (holds) => {
    const from = at;
    while (at < lines.length && holds(lines[at])) at += 1;
    return lines.slice(from, at);
  };
  while (at < lines.length) {
    const line = lines[at];
    const place = PLACE.test(line) && placed(PLACE.exec(line)[1]);
    if (!line.trim()) at += 1;
    else if (place) {
      nodes.push(place);
      at += 1;
    } else if (FENCE.test(line)) {
      at += 1;
      nodes.push(box("pre", [el("code", taken((one) => !FENCE.test(one)).join("\n"))]));
      at += 1;
    } else if (HEADING.test(line)) {
      const [, signs, said] = HEADING.exec(line);
      nodes.push(box(`h${Math.min(6, signs.length + 2)}`, inline(said.trimEnd().replace(/(?<=\s)#+$/, "").trimEnd(), cite))); // under the page's own
      at += 1;
    } else if (tabled(lines, at)) {
      at += 2;
      nodes.push(table(line, taken((one) => one.includes("|")), cite));
    } else if (ITEM.test(line)) {
      const [node, end] = list(lines, at, cite, placed);
      nodes.push(node);
      at = end;
    } else {
      at += 1;
      const more = taken((one) => one.trim() && !begins(lines, at));
      nodes.push(box("p", inline([line, ...more].join("\n"), cite)));
    }
  }
  return nodes;
}

function table(head, rows, cite) {
  const cells = (line) => line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map((one) => one.trim().replaceAll("\\|", "|"));
  const names = cells(head);
  const last = names.length - 1; // holds what a row has beyond the head's cells
  const row = (tag, held) => box("tr", names.map((_, n) => box(tag, inline((n < last ? held[n] : held.slice(n).join(" | ")) ?? "", cite))));
  const body = box("tbody", rows.map((line) => row("td", cells(line))));
  return box("div", [box("table", [box("thead", [row("th", names)]), body])], { className: "wide" });
}

// The list that begins at a line, and the line after it. An item holds the lines set further in than its sign, among
// which may be a list; a blank line ends the list unless more of it follows.
function list(lines, at, cite, placed) {
  const ordered = (sign) => /\d/.test(sign);
  const [, before, sign] = ITEM.exec(lines[at]);
  const items = [];
  for (let blank = false; at < lines.length; at += 1) {
    const line = lines[at];
    const item = ITEM.exec(line);
    if (!line.trim()) blank = true;
    else if (item && item[1].length <= before.length && ordered(item[2]) === ordered(sign)) items.push([item[3]]);
    else if (indent(line) > before.length) items.at(-1).push(...(blank ? [""] : []), line);
    else break;
    if (line.trim()) blank = false;
  }
  const held = ([first, ...rest]) => {
    if (!rest.length) return inline(first, cite);
    const inner = Math.min(...rest.filter(Boolean).map(indent));
    return blocks([first, ...rest.map((line) => line.slice(inner))], cite, placed);
  };
  const props = ordered(sign) ? { start: parseInt(sign, 10) } : {};
  return [box(ordered(sign) ? "ol" : "ul", items.map((item) => box("li", held(item))), props), at];
}
