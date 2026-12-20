// One epoch's frame of the map (docs/plans/lifelong-demo.md §5): the page opened as a user opens it, in the
// Chromium-family browser `IG_BROWSER` names, headless at a fixed size, and saved once it is ready. No dependency:
// Node's WebSocket speaks the DevTools protocol.
//
//   IG_API_TOKEN=<token> IG_BROWSER=<browser> node tools/compose/frame.mjs <page URL> <corpus_id> <epoch> <out.png>

import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { pathToFileURL } from "node:url";

export const QUIET = 2000; // ms without a request in flight
const SIZE = { width: 1600, height: 1000, deviceScaleFactor: 1, mobile: false };
const GAP = 1000; // ms between a look's two captures
const WAIT = 120_000; // ms the page has to get ready

// A look at the page: its status line, its fonts' state, the ms since its last request ended (0 while one is in
// flight) and, when those hold, its capture. Settled: the line names `epoch` as the map's and the newest.
const settled = ({ status, fonts, quiet }, epoch) =>
  new RegExp(`^map at epoch ${epoch} of ${epoch}(?: ·|$)`).test(status) && fonts === "loaded" && quiet >= QUIET;

// Ready: two looks a second apart, both settled, with equal captures.
export const ready = (first, second, epoch) =>
  settled(first, epoch) && settled(second, epoch) && first.png === second.png;

// The DevTools protocol over one socket: `send` a command (to a session when named), `listen` to the events.
async function devtools(url) {
  const socket = new WebSocket(url);
  await new Promise((open, fail) => {
    socket.onopen = open;
    socket.onerror = () => fail(new Error(`no DevTools at ${url}`));
  });
  const waiting = new Map();
  const listeners = [];
  let last = 0;
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    const asked = waiting.get(message.id);
    if (!asked) return listeners.forEach((listen) => listen(message));
    waiting.delete(message.id);
    if (message.error) asked.reject(new Error(`${asked.method}: ${message.error.message}`));
    else asked.resolve(message.result);
  };
  return {
    send: (method, params = {}, sessionId) =>
      new Promise((resolve, reject) => {
        waiting.set(++last, { method, resolve, reject });
        socket.send(JSON.stringify({ id: last, method, params, sessionId }));
      }),
    listen: (listener) => listeners.push(listener),
    close: () => socket.close(),
  };
}

// The browser, headless with its own profile folder; its DevTools address from the port file it writes there.
async function browser(binary, profile) {
  const flags = ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run"];
  const child = spawn(binary, [...flags, "--no-default-browser-check", "--hide-scrollbars", "about:blank"], {
    stdio: "ignore",
  });
  const written = () => {
    try {
      return readFileSync(join(profile, "DevToolsActivePort"), "utf8");
    } catch {
      return ""; // not yet
    }
  };
  for (const end = Date.now() + 30_000; Date.now() < end; await sleep(200)) {
    const [port, path] = written().split("\n");
    if (path?.trim()) return { child, url: `ws://127.0.0.1:${port}${path.trim()}` };
  }
  child.kill();
  throw new Error(`the browser wrote no DevTools port in 30 s: ${binary}`);
}

async function frame(page, corpus, epoch, out, token) {
  const profile = mkdtempSync(join(tmpdir(), "frame-"));
  const { child, url } = await browser(process.env.IG_BROWSER, profile);
  const cdp = await devtools(url);
  try {
    const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
    const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
    const send = (method, params) => cdp.send(method, params, sessionId);
    const flight = new Set();
    let since = Date.now();
    cdp.listen(({ method, params, sessionId: from }) => {
      if (from !== sessionId) return;
      if (method === "Network.requestWillBeSent") flight.add(params.requestId);
      else if (["Network.loadingFinished", "Network.loadingFailed"].includes(method)) flight.delete(params.requestId);
      else return;
      since = Date.now();
    });
    await send("Network.enable");
    await send("Page.enable"); // which the script below needs
    await send("Emulation.setDeviceMetricsOverride", SIZE);
    const source = `sessionStorage.setItem("token", ${JSON.stringify(token)})`; // before the page's script reads it
    await send("Page.addScriptToEvaluateOnNewDocument", { source });
    await send("Page.navigate", { url: `${page.replace(/\/+$/, "")}/#${corpus}` });
    const expression = `({ status: document.getElementById("status")?.textContent ?? "",
                           fonts: document.fonts.status })`;
    const look = async () => {
      const seen = await send("Runtime.evaluate", { expression, returnByValue: true }).then(
        ({ result }) => result.value,
        (error) => ({ status: error.message }), // a document not there yet is not settled
      );
      seen.quiet = flight.size ? 0 : Date.now() - since;
      if (settled(seen, epoch)) seen.png = (await send("Page.captureScreenshot", { format: "png" })).data;
      return seen;
    };
    let second = {};
    for (const end = Date.now() + WAIT; Date.now() < end; ) {
      const first = await look();
      await sleep(GAP);
      second = await look();
      if (ready(first, second, epoch)) return writeFileSync(out, Buffer.from(second.png, "base64"));
    }
    throw new Error(`not ready in ${WAIT / 1000} s; the page's line: "${second.status}"`);
  } finally {
    await cdp.send("Browser.close").catch(() => {});
    cdp.close();
    if (child.exitCode === null) await Promise.race([new Promise((gone) => child.once("exit", gone)), sleep(10_000)]);
    child.kill();
    rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  }
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  const [page, corpus, epoch, out] = process.argv.slice(2);
  const token = process.env.IG_API_TOKEN;
  if (!out || !/^\d+$/.test(epoch) || !token || !process.env.IG_BROWSER) {
    console.error("usage: IG_API_TOKEN=… IG_BROWSER=… node frame.mjs <page URL> <corpus_id> <epoch> <out.png>");
    process.exit(2);
  }
  await frame(page, corpus, epoch, out, token);
}
