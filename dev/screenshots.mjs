#!/usr/bin/env node
// Retake the README screenshots from a running Pop 3D that has one video added and sampled.
//   node dev/screenshots.mjs [url] [outdir] [browser.exe]
// Needs Node 22+ and Chrome or Edge. Drives the browser headless over the DevTools protocol (no npm packages).
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const url = process.argv[2] || "http://127.0.0.1:8765/";
const out = process.argv[3] || "docs/screenshots";
const exe = process.argv[4] || [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium",
].find(existsSync);
if (!exe) throw new Error("Chrome or Edge not found; pass its path as the third argument.");
const PORT = 9333, W = 1280, H = 860, TUNER_H = 1010;
const label = process.env.SHOT_OUTDIR;  // optional: show this output folder instead of the real one
mkdirSync(out, { recursive: true });

const browser = spawn(exe, ["--headless=new", `--remote-debugging-port=${PORT}`, `--window-size=${W},${H}`,
  "--hide-scrollbars", "--no-first-run", `--user-data-dir=${mkdtempSync(join(tmpdir(), "pop3d-shots-"))}`, "about:blank"],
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
const waiting = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id); } };
const send = (method, params = {}) => new Promise(res => { const id = ++seq; waiting.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
const run = async js => {
  const r = await send("Runtime.evaluate", { expression: `(async()=>{${js}})()`, awaitPromise: true, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || "page script failed");
  return r.result.result.value;
};
const shot = async (name, fullPage = false) => {
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: fullPage });
  writeFileSync(join(out, name), Buffer.from(r.result.data, "base64"));
  console.log("wrote", join(out, name));
};

try {
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url });
  await sleep(2500);
  // 1 the main page: video cards with their details, and the activity list
  await run(`for(let i=0;i<200;i++){await refresh();if(state.files.length&&!state.jobs.some(j=>["queued","starting","running"].includes(j.status)))break;await new Promise(r=>setTimeout(r,2000))}`);
  const h = await run(`return document.documentElement.scrollHeight`);
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: Math.max(H, h), deviceScaleFactor: 1, mobile: false });
  const relabel = label ? `document.getElementById("outdir").textContent="Finished videos are saved to "+${JSON.stringify(label)};` : "";
  await run(relabel);
  await shot("main.png");
  // the start screen, as it looks before any video is added
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1, mobile: false });
  await run(`await refresh();document.body.classList.add("nofiles");${relabel}`);
  await shot("start.png");
  await run(`await refresh()`);
  await send("Emulation.setDeviceMetricsOverride", { width: W, height: TUNER_H, deviceScaleFactor: 1, mobile: false });

  // 2 the tuner in red-cyan, with one scene given its own settings
  await run(`const fid=state.files[0].id;openTuner(fid);
    for(let i=0;i<60&&T.samples.length<3;i++)await new Promise(r=>setTimeout(r,500));
    const set=(id,v)=>{const e=document.getElementById(id);e.value=v;e.dispatchEvent(new Event("input",{bubbles:true}))};
    const glasses=v=>{$("#gsel").value=v;$("#gsel").dispatchEvent(new Event("change"))};glasses("glasses");
    await pick(T.samples[0].ms);set("strength",2.6);set("pop",0.35);
    const mid=T.samples[Math.floor(T.samples.length/2)].ms;await pick(mid);
    if(owner(mid)==null)document.querySelector("#scope button[data-s=scene]").click();
    set("strength",3.4);set("edge",3);await new Promise(r=>setTimeout(r,800))`);
  await shot("tuner.png");
  // 3 the same frame for green-magenta glasses
  await run(`$("#gsel").value="glasses_gm";$("#gsel").dispatchEvent(new Event("change"));await new Promise(r=>setTimeout(r,800))`);
  await shot("tuner-green-magenta.png");
  // 4 the depth map the 3D is made from
  await run(`document.querySelector("#mode button[data-m=depth]").click();await new Promise(r=>setTimeout(r,600))`);
  await shot("tuner-depth.png");
} finally {
  ws.close();
  browser.kill();
}
