#!/usr/bin/env node
// Rebuild assets/pop3d.ico (and pop3d.png) from assets/pop3d.svg.   node dev/make_icon.mjs [browser.exe]
// Renders the SVG at each icon size in headless Chrome or Edge and packs the PNGs into an .ico container.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const exe = process.argv[2] || ["C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium"].find(existsSync);
const svg = readFileSync("assets/pop3d.svg", "utf8");
const browser = spawn(exe, ["--headless=new", "--remote-debugging-port=9335", "--window-size=256,256", "--hide-scrollbars",
  "--no-first-run", `--user-data-dir=${mkdtempSync(join(tmpdir(), "pop3d-icon-"))}`, "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let target;
for (let i = 0; i < 50 && !target; i++) {
  await sleep(200);
  try { target = (await (await fetch("http://127.0.0.1:9335/json")).json()).find(t => t.type === "page"); } catch {}
}
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(r => (ws.onopen = r));
let seq = 0; const waiting = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data); if (waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id); } };
const send = (method, params = {}) => new Promise(res => { waiting.set(++seq, res); ws.send(JSON.stringify({ id: seq, method, params })); });
await send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } });
const sizes = [16, 24, 32, 48, 64, 256], pngs = [];
for (const n of sizes) {  // one image per size, so small icons are drawn sharp rather than scaled down
  await send("Emulation.setDeviceMetricsOverride", { width: n, height: n, deviceScaleFactor: 1, mobile: false });
  await send("Page.navigate", { url: "data:text/html," + encodeURIComponent(`<body style="margin:0;overflow:hidden">${svg.replace("<svg ", `<svg width="${n}" height="${n}" style="display:block" `)}</body>`) });
  await sleep(500);
  pngs.push(Buffer.from((await send("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
}
ws.close(); browser.kill();
const head = Buffer.alloc(6 + 16 * sizes.length);
head.writeUInt16LE(1, 2); head.writeUInt16LE(sizes.length, 4);   // type icon, image count
let offset = head.length;
sizes.forEach((n, i) => {
  const e = 6 + 16 * i;
  head.writeUInt8(n % 256, e); head.writeUInt8(n % 256, e + 1);  // 0 means 256
  head.writeUInt16LE(1, e + 4); head.writeUInt16LE(32, e + 6);   // planes, bits per pixel
  head.writeUInt32LE(pngs[i].length, e + 8); head.writeUInt32LE(offset, e + 12);
  offset += pngs[i].length;
});
const png = pngs[pngs.length - 1];
writeFileSync("assets/pop3d.png", png);
writeFileSync("assets/pop3d.ico", Buffer.concat([head, ...pngs]));
console.log("wrote assets/pop3d.png and assets/pop3d.ico with sizes", sizes.join(", "));
