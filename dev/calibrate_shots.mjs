#!/usr/bin/env node
// Walk the glasses calibration page from start to saved profile at three screen sizes, and take a picture of
// every step. It checks the flow works and fits the screen; it cannot tell how anything looks through glasses.
//   node dev/calibrate_shots.mjs [url] [outdir] [browser.exe]
// url is a running Pop 3D (use a test copy: a profile is saved at each size, then deleted again), or a
// file:// path to calibrate.html to try the page on its own. Needs Node 22+ and Chrome or Edge.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const base = process.argv[2] || "http://127.0.0.1:8766/";
const out = process.argv[3] || "calibrate-shots";
const exe = process.argv[4] || [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium",
].find(existsSync);
if (!exe) throw new Error("Chrome or Edge not found; pass its path as the third argument.");
const url = base.startsWith("file:") ? base : new URL("calibrate", base).href;
const SIZES = [
  { name: "phone", width: 390, height: 844, deviceScaleFactor: 2, mobile: true },
  { name: "1080p", width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false },
  { name: "4k", width: 3840, height: 2160, deviceScaleFactor: 1, mobile: false },
];
const PORT = 9334;
mkdirSync(out, { recursive: true });

const browser = spawn(exe, ["--headless=new", `--remote-debugging-port=${PORT}`, "--window-size=1280,800",
  "--hide-scrollbars", "--no-first-run", `--user-data-dir=${mkdtempSync(join(tmpdir(), "pop3d-cal-"))}`, "about:blank"],
  { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let target;
for (let i = 0; i < 50 && !target; i++) {
  await sleep(200);
  try { target = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === "page"); } catch {}
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let seq = 0;
const waiting = new Map(), errors = [];
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id); }
  if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
};
const send = (method, params = {}) => new Promise(res => { const id = ++seq; waiting.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
const run = async js => {
  const r = await send("Runtime.evaluate", { expression: `(async()=>{${js}})()`, awaitPromise: true, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || "page script failed");
  return r.result.result.value;
};
let problems = 0;
const made = [];

try {
  await send("Runtime.enable");
  for (const size of SIZES) {
    const { name, ...metrics } = size;
    await send("Emulation.setDeviceMetricsOverride", metrics);
    await send("Page.navigate", { url });
    await sleep(900);
    let n = 0;
    const shot = async label => {
      await sleep(250);
      // does the step fit without scrolling, and is every button big enough to tap?
      const fit = await run(`const m=document.getElementById("main");const small=[...document.querySelectorAll("main button,main a.btn,header button")].filter(b=>!b.hidden&&b.offsetParent&&(b.offsetHeight<38||b.offsetWidth<38)).map(b=>b.textContent.trim()||b.getAttribute("aria-label"));
        return {over:m.scrollHeight-m.clientHeight,wide:document.documentElement.scrollWidth-innerWidth,small,step:document.getElementById("where").textContent}`);
      const file = `${name}-${String(++n).padStart(2, "0")}-${label}.png`;
      const r = await send("Page.captureScreenshot", { format: "png" });
      writeFileSync(join(out, file), Buffer.from(r.result.data, "base64"));
      const bad = fit.over > 2 || fit.wide > 2 || fit.small.length;
      if (bad) problems++;
      console.log(`${bad ? "CHECK" : "ok   "} ${file}  [${fit.step}]` + (fit.over > 2 ? `  needs scrolling (${fit.over}px)` : "") +
        (fit.wide > 2 ? `  wider than the screen (${fit.wide}px)` : "") + (fit.small.length ? `  small buttons: ${fit.small.join(", ")}` : ""));
    };
    const click = sel => run(`const e=document.querySelector(${JSON.stringify(sel)});if(!e)throw new Error("nothing matches "+${JSON.stringify(sel)});e.click()`);
    const slide = (id, v) => run(`const e=document.getElementById("${id}");e.value=${v};e.dispatchEvent(new Event("input"))`);

    // the phone run also does the optional lens check; the others take the default route without it
    const measure = name === "phone";
    await shot("where");
    await click("#start"); await shot("lenses");
    await click('.sw button[data-e="L"][data-k="red"]'); await click('.sw button[data-e="R"][data-k="green"]');
    if (measure) await click("#meas");
    await shot("lenses-picked"); await click("#next");
    if (measure) {
      // red lens: red bright, green nearly gone, blue gone; green lens: a little red, green bright, a little blue
      const taps = [7, 1, 0, 1, 7, 1];
      for (let i = 0; i < 6; i++) {
        if (i === 0) await shot("lens-check");
        await click(`.field button[data-k="${taps[i]}"]`); await sleep(220);
      }
    }
    await sleep(1200); await shot("match"); await slide("br", 0.4); await slide("bal", 0.2);
    await click("#ghostb"); await slide("ghL", 0.06); await slide("ghR", 0.03); await shot("ghost"); await click("#gdone");
    await click("#next"); await sleep(3500);
    const fps = await run(`return document.getElementById("fps")?document.getElementById("fps").textContent:"(no clip)"`);
    await slide("ds", 2.6); await shot("depth"); console.log(`      ${name}: film clip plays at ${fps} in this headless browser`);
    await click("#next");
    await run(`const e=document.getElementById("pname");e.value="Red/green test (${name})";e.dispatchEvent(new Event("input"))`);
    await shot("name");
    await click("#psave"); await sleep(500); await shot("done");
    const res = await run(`const d=S.done;const back=P3G.decode(d.code);return {saved:!!d.id,id:d.id,err:d.err,app:S.app,
      same:JSON.stringify(back)==JSON.stringify(d.p),bright:d.p.bright,depth:d.p.depth}`);
    console.log(`      ${name}: ${res.app ? (res.saved ? "saved in Pop 3D as " + res.id : "NOT saved: " + res.err) : "standalone, code only"}; ` +
      `share code reads back ${res.same ? "identical" : "DIFFERENT"}; bright ${res.bright}, depth ${JSON.stringify(res.depth)}`);
    if (!res.same || (res.app && !res.saved)) problems++;
    if (res.id) made.push(res.id);
  }
  for (const id of made) await fetch(new URL("api/profiles/" + encodeURIComponent(id) + "/delete", base), { method: "POST" }).catch(() => {});
  if (errors.length) { problems += errors.length; console.log("page errors:\n" + errors.join("\n")); }
  console.log(problems ? `\n${problems} thing(s) to check` : "\nall steps fit and worked at every size");
} finally {
  ws.close();
  browser.kill();
}
process.exitCode = problems ? 1 : 0;
