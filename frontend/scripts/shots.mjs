// Screenshots of dashboard pages: light/dark at 1440 and 390 px, using headless Edge over the
// DevTools protocol (Node's built-in WebSocket, no npm dependency).
// Why not `msedge --screenshot --window-size=390,...`: headless Edge on Windows has a minimum
// window width (518 px), so a "390" shot was really a 518 px layout cropped to 390. Device
// emulation (Emulation.setDeviceMetricsOverride) gives a true 390 px layout.
//
// usage: node scripts/shots.mjs <out-dir> [base-url] [pages...]
// writes <page>-<theme>-<width>.png; "/" is named "today", "/a/b" becomes "a-b", and a hash is
// kept in the URL ("/#review" opens review mode) and named "today-review".
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [out, base = "http://localhost:3000", ...args] = process.argv.slice(2);
if (!out) {
  console.error("usage: node scripts/shots.mjs <out-dir> [base-url] [pages...]");
  process.exit(2);
}
const pages = args.length ? args : ["/", "/pipeline"];
const EDGE = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const SIZES = [
  { w: 1440, h: 900, max: 2200, mobile: false },
  { w: 390, h: 844, max: 2600, mobile: true },
];
const PORT = 9300 + Math.floor(Math.random() * 500);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(out, { recursive: true });

const profile = mkdtempSync(join(tmpdir(), "ia-shots-"));
const edge = spawn(EDGE, [
  "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "about:blank",
], { stdio: "ignore" });

async function wsUrl() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch {
      /* not up yet */
    }
    await sleep(200);
  }
  throw new Error("Edge DevTools endpoint did not come up");
}

// Minimal CDP client: send a command, wait for its reply; wait for one event.
function connect(url) {
  const ws = new WebSocket(url);
  let id = 0;
  const pending = new Map();
  const waiters = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const { ok, err } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) err(new Error(msg.error.message));
      else ok(msg.result);
    } else if (msg.method) {
      for (const w of waiters.filter((w) => w.method === msg.method)) {
        waiters.splice(waiters.indexOf(w), 1);
        w.ok(msg.params);
      }
    }
  };
  const send = (method, params = {}) =>
    new Promise((ok, err) => {
      const n = ++id;
      pending.set(n, { ok, err });
      ws.send(JSON.stringify({ id: n, method, params }));
    });
  const once = (method, ms = 20000) =>
    Promise.race([new Promise((ok) => waiters.push({ method, ok })), sleep(ms)]);
  return new Promise((ok) => (ws.onopen = () => ok({ send, once, close: () => ws.close() })));
}

try {
  const cdp = await connect(await wsUrl());
  await cdp.send("Page.enable");
  for (const p of pages) {
    const [path, hash = ""] = p.split("#");
    const base_ = path === "/" ? "today" : path.replace(/^\//, "").replaceAll("/", "-");
    const name = hash ? `${base_}-${hash}` : base_;
    for (const theme of ["light", "dark"]) {
      await cdp.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: theme }] });
      for (const s of SIZES) {
        await cdp.send("Emulation.setDeviceMetricsOverride", { width: s.w, height: s.h, deviceScaleFactor: 1, mobile: s.mobile });
        const loaded = cdp.once("Page.loadEventFired");
        await cdp.send("Page.navigate", { url: `${base}${path}?theme=${theme}&w=${s.w}${hash ? `#${hash}` : ""}` });
        await loaded;
        await sleep(3500); // let client data queries settle
        const { result } = await cdp.send("Runtime.evaluate", {
          expression: "JSON.stringify([innerWidth, document.documentElement.scrollWidth, document.documentElement.scrollHeight])",
          returnByValue: true,
        });
        const [iw, sw, sh] = JSON.parse(result.value);
        const height = Math.min(Math.max(sh, s.h), s.max);
        await cdp.send("Emulation.setDeviceMetricsOverride", { width: s.w, height, deviceScaleFactor: 1, mobile: s.mobile });
        await sleep(300);
        const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
        const file = `${name}-${theme}-${s.w}.png`;
        writeFileSync(join(out, file), Buffer.from(shot.data, "base64"));
        // A page wider than the viewport is a layout bug worth seeing in the log.
        console.log(`${file}  layout ${iw}px${sw > iw ? `  OVERFLOW scrollWidth ${sw}px` : ""}`);
      }
    }
  }
  cdp.close();
} finally {
  edge.kill();
  await sleep(500);
  rmSync(profile, { recursive: true, force: true });
}
