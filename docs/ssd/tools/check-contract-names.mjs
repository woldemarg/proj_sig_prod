#!/usr/bin/env node
// Consistency check for docs/ssd. No dependencies: `node docs/ssd/tools/check-contract-names.mjs`.
// Checks: relative links and heading anchors; event types, job types and read contracts used in the
// documents against the catalogues of document 10 and the JSON Schema files; $ref targets in the
// contract files; no machine paths in the documents. Exits 1 when anything is wrong.
import { readFileSync, readdirSync, existsSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const rel = (p) => relative(root, p).replaceAll('\\', '/');
const problems = [];
const fail = (file, msg) => problems.push(`${rel(file)}: ${msg}`);

const walk = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? walk(join(dir, e.name)) : [join(dir, e.name)]);
const files = walk(root);
const mdFiles = files.filter((f) => f.endsWith('.md'));

// Markdown with fenced code blocks blanked out (line numbers preserved).
const prose = (text) => {
  let fenced = false;
  return text.split('\n').map((line) => {
    if (/^\s*```/.test(line)) { fenced = !fenced; return ''; }
    return fenced ? '' : line;
  });
};

// Heading anchors as GitHub renders them.
const anchors = new Map();
for (const file of mdFiles) {
  const seen = new Map();
  const set = new Set();
  for (const line of prose(readFileSync(file, 'utf8'))) {
    const m = /^#{1,6}\s+(.*?)\s*$/.exec(line);
    if (!m) continue;
    const text = m[1].replace(/\[([^\]]*)\]\([^)]*\)/g, '$1');
    const slug = text.toLowerCase().replace(/[^\p{L}\p{N} _-]/gu, '').replace(/ /g, '-');
    const n = seen.get(slug) ?? 0;
    seen.set(slug, n + 1);
    set.add(n ? `${slug}-${n}` : slug);
  }
  anchors.set(file, set);
}

// 1. Links and anchors; 2. machine paths.
for (const file of mdFiles) {
  prose(readFileSync(file, 'utf8')).forEach((line, i) => {
    for (const m of line.matchAll(/\]\(([^)\s]+)\)/g)) {
      const target = m[1];
      if (/^[a-z][a-z0-9+.-]*:/i.test(target)) continue; // absolute URL
      const [path, anchor] = target.split('#');
      const dest = path ? resolve(dirname(file), decodeURIComponent(path)) : file;
      if (!existsSync(dest)) { fail(file, `line ${i + 1}: link target not found: ${target}`); continue; }
      if (anchor !== undefined && statSync(dest).isFile() && dest.endsWith('.md') && !anchors.get(dest)?.has(anchor)) {
        fail(file, `line ${i + 1}: anchor not found: ${target}`);
      }
    }
    if (/(?<![A-Za-z])[A-Za-z]:[\\/]/.test(line)) fail(file, `line ${i + 1}: machine path in a document`);
  });
}

// 3. Contract files parse and their $ref targets resolve.
const contracts = join(root, 'contracts');
const json = {};
for (const name of ['common.schema.json', 'jobs.schema.json', 'events.schema.json']) {
  try { json[name] = JSON.parse(readFileSync(join(contracts, name), 'utf8')); }
  catch (e) { fail(join(contracts, name), `does not parse: ${e.message}`); }
}
const pointer = (doc, ptr) => ptr.split('/').slice(1)
  .reduce((node, key) => node?.[key.replaceAll('~1', '/').replaceAll('~0', '~')], doc);
const refs = (node, out = []) => {
  if (node && typeof node === 'object') {
    for (const [k, v] of Object.entries(node)) (k === '$ref' && typeof v === 'string') ? out.push(v) : refs(v, out);
  }
  return out;
};
for (const [name, doc] of Object.entries(json)) {
  for (const ref of refs(doc)) {
    const [file, ptr = ''] = ref.split('#');
    const target = file ? json[file] : doc;
    if (target === undefined || pointer(target, ptr) === undefined) fail(join(contracts, name), `unresolved $ref ${ref}`);
  }
}
// The OpenAPI file: structural check without a YAML parser (key paths by indentation, local $ref targets).
{
  const file = join(contracts, 'llm-gateway.openapi.yaml');
  const paths = new Set();
  const stack = [];
  const lines = readFileSync(file, 'utf8').split('\n');
  lines.forEach((line, i) => {
    if (line.includes('\t')) fail(file, `line ${i + 1}: tab character`);
    const m = /^(\s*(?:- )?)(['"]?)([^\s'":#][^'":]*)\2:(?:\s|$)/.exec(line);
    if (!m) return;
    const indent = m[1].length;
    while (stack.length && stack.at(-1).indent >= indent) stack.pop();
    stack.push({ indent, key: m[3] });
    paths.add('#/' + stack.map((s) => s.key).join('/'));
  });
  lines.forEach((line, i) => {
    const m = /\$ref:\s*'(#[^']+)'/.exec(line);
    if (m && !paths.has(m[1])) fail(file, `line ${i + 1}: unresolved $ref ${m[1]}`);
  });
  if (!paths.has('#/openapi') || !paths.has('#/paths') || !paths.has('#/components/schemas')) fail(file, 'not an OpenAPI document');
}

// 4. Names. Document 10 is the catalogue; the schema files must agree with it; every use must be in it.
const doc10 = join(root, 'infrastructure', '10-contracts-and-data-models.md');
const doc10Text = readFileSync(doc10, 'utf8');
const SERVICE = '(?:ingestion|entity|graph|analytics|description|navigation|agent|pipeline)';
const EVENT = new RegExp(`\\b${SERVICE}\\.[a-z_]+\\.[a-z_]+\\.v\\d+\\b`, 'g');
const READ = new RegExp(`\\b${SERVICE}_api\\.[a-z_]+_v\\d+\\b`, 'g');
const WORKER = '(?:ingestion|entity|graph|analytics|description|navigation)'; // `pipeline.x` names are tables, not jobs
const JOB_USE = new RegExp(`\\bjobs?\\b[^\`\\n]{0,40}\`(${WORKER}\\.[a-z_]+)\``, 'g');
const JOB_ROW = new RegExp(`^\\| \`(${WORKER}\\.[a-z_]+)\` \\| \`[a-z-]+\` \\| \`?(?:document_version|batch|epoch|run|corpus)`, 'gm');

const catalogue = {
  events: new Set(doc10Text.match(EVENT) ?? []),
  jobs: new Set([...doc10Text.matchAll(JOB_ROW)].map((m) => m[1])),
  reads: new Set(doc10Text.match(READ) ?? []),
};
const sameSet = (a, b) => a.size === b.size && [...a].every((x) => b.has(x));
const diff = (a, b) => [...a].filter((x) => !b.has(x)).join(', ') || '-';
const schemaEvents = new Set(json['events.schema.json']?.properties?.event_type?.enum ?? []);
const schemaJobs = new Set(json['jobs.schema.json']?.$defs?.job_type?.enum ?? []);
if (!sameSet(catalogue.events, schemaEvents)) {
  fail(doc10, `event catalogue and events.schema.json differ (only in document: ${diff(catalogue.events, schemaEvents)}; only in schema: ${diff(schemaEvents, catalogue.events)})`);
}
if (!sameSet(catalogue.jobs, schemaJobs)) {
  fail(doc10, `job catalogue and jobs.schema.json differ (only in document: ${diff(catalogue.jobs, schemaJobs)}; only in schema: ${diff(schemaJobs, catalogue.jobs)})`);
}
const used = { events: new Set(), jobs: new Set(), reads: new Set() };
for (const file of mdFiles) {
  const text = readFileSync(file, 'utf8');
  const check = (kind, name) => {
    used[kind].add(name);
    if (!catalogue[kind].has(name)) fail(file, `${kind.slice(0, -1)} not in the catalogue of document 10: ${name}`);
  };
  for (const name of text.match(EVENT) ?? []) check('events', name);
  for (const name of text.match(READ) ?? []) check('reads', name);
  for (const m of text.matchAll(JOB_USE)) check('jobs', m[1]);
}

console.log(`${mdFiles.length} documents; ${catalogue.events.size} event types, ${catalogue.jobs.size} job types, ` +
  `${catalogue.reads.size} read contracts in the catalogue; ${used.events.size}/${used.jobs.size}/${used.reads.size} referenced.`);
if (problems.length) {
  console.error(`\n${problems.length} problem(s):\n` + [...new Set(problems)].map((p) => '  ' + p).join('\n'));
  process.exit(1);
}
console.log('No problems found.');
