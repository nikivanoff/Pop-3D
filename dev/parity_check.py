#!/usr/bin/env python3
"""Check the browser tuner's renderer against convert3d.py on one sample frame.

Run with the make-it-3d venv python while Pop 3D is running and a file has sample frames:
  <venv python> dev/parity_check.py SCRIPTS_DIR SAMPLES_DIR MS http://127.0.0.1:8765 FILE_ID [GLASSES]
SAMPLES_DIR is <Pop 3D data folder>/samples/<filekey>_vda/. GLASSES is red-cyan (default), green-magenta, or the
path of a glasses profile (.json, as saved by the calibration page or GET /api/profiles).
The browser side uses Playwright if the venv has it (`pip install playwright && playwright install chromium`);
otherwise it drives an installed Chrome or Edge headless through Node 22+, the way dev/screenshots.mjs does.
Last runs (Dec 2026): mean abs diff 0.07/255, 0% of pixels off by more than 10, for both built-in colour schemes;
see docs/DEVELOPMENT.md for the custom-profile run.
"""
import base64, io, json, os, subprocess, sys, tempfile
from pathlib import Path
import numpy as np, torch, torch.nn.functional as F
from PIL import Image

scripts, d, ms, url, fid = sys.argv[1:6]
glasses = sys.argv[6] if len(sys.argv) > 6 else "red-cyan"
sys.path.insert(0, scripts)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import convert3d as c3  # noqa: E402
import pop3d_glasses  # noqa: E402

if glasses in pop3d_glasses.BUILTIN:
    ML, MR = pop3d_glasses.BUILTIN[glasses]["ML"], pop3d_glasses.BUILTIN[glasses]["MR"]
    if glasses == "red-cyan":
        assert (ML, MR) == (c3.DUBOIS_L, c3.DUBOIS_R), "the converter's red-cyan matrices have changed"
    bright = 0.0
else:
    prof = pop3d_glasses.load_profile_file(glasses)  # what pop3d_run.py --matrix-file does
    ML, MR, bright = prof["ML"], prof["MR"], prof["bright"]
    if bright > 0:
        _to_srgb, _q = c3.to_srgb, 1.0 / (1.0 + bright)
        c3.to_srgb = lambda x: _to_srgb(x.clamp(0, 1) ** _q)
strength, pop, edge = 3.0, 0.3, 2

img = torch.from_numpy(np.array(Image.open(f"{d}/{ms}.jpg").convert("RGB"))).permute(2, 0, 1).float() / 255
dep = torch.from_numpy(np.array(Image.open(f"{d}/{ms}_depth.png"))).float() / 255
_, H, W = img.shape
st = c3.Stereo(H, W, "cpu")
disp = strength / 100 * W * (c3.dilate_foreground(dep, edge) - pop)
bk = max(3, int(strength / 100 * W) | 1)
bg = -F.max_pool2d(-disp[None, None], (1, bk), stride=1, padding=(0, bk // 2))[0, 0]
out = c3.pack(st.view(img, disp, +1, bg), st.view(img, disp, -1, bg), "anaglyph", torch.tensor(ML), torch.tensor(MR))
py = (out * 255 + .5).byte().permute(1, 2, 0).numpy().astype(int)

PAGE_JS = f"""async()=>{{const im=await loadImg('/api/files/{fid}/frames/{ms}.jpg'),dm=await loadImg('/api/files/{fid}/frames/{ms}_depth.png');
  const W=im.width,H=im.height,c=document.createElement('canvas');c.width=W;c.height=H;const x=c.getContext('2d');
  x.drawImage(im,0,0);const a=x.getImageData(0,0,W,H).data;x.drawImage(dm,0,0);const dd=x.getImageData(0,0,W,H).data;const N=W*H;
  const S={{W,H,srcW:W,r:new Float32Array(N),g:new Float32Array(N),b:new Float32Array(N),depth:new Float32Array(N)}};
  for(let i=0;i<N;i++){{S.r[i]=a[4*i]/255;S.g[i]=a[4*i+1]/255;S.b[i]=a[4*i+2]/255;S.depth[i]=dd[4*i]/255}}
  const o=new ImageData(W,H);renderStereo(S,{{strength:{strength},pop:{pop},edge:{edge},swap:false,mats:{json.dumps([ML, MR])},bright:{bright}}},o);
  x.putImageData(o,0,0);return c.toDataURL('image/png')}}"""

CHROME_DRIVER = r"""
import { spawn } from "node:child_process"; import { mkdtempSync, existsSync } from "node:fs"; import { tmpdir } from "node:os"; import { join } from "node:path";
const [url, fn] = [process.argv[2], process.argv[3]];
const exe = ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium"].find(existsSync);
const PORT = 9335, b = spawn(exe, ["--headless=new", `--remote-debugging-port=${PORT}`, "--no-first-run",
  `--user-data-dir=${mkdtempSync(join(tmpdir(), "pop3d-parity-"))}`, "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms)); let t;
for (let i = 0; i < 50 && !t; i++) { await sleep(200); try { t = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(x => x.type === "page"); } catch {} }
const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r => (ws.onopen = r)); let n = 0; const w = new Map();
ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && w.has(m.id)) { w.get(m.id)(m); w.delete(m.id); } };
const send = (method, params = {}) => new Promise(r => { const id = ++n; w.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
try {
  await send("Page.navigate", { url }); await sleep(1500);
  const r = await send("Runtime.evaluate", { expression: `(${fn})()`, awaitPromise: true, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || "page script failed");
  process.stdout.write(r.result.result.value);
} finally { ws.close(); b.kill(); }
"""


def browser_render():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        with tempfile.TemporaryDirectory() as tmp:
            drv = Path(tmp) / "drive.mjs"
            drv.write_text(CHROME_DRIVER, encoding="utf-8")
            r = subprocess.run(["node", str(drv), url, PAGE_JS], capture_output=True, text=True, encoding="utf-8")
            if r.returncode != 0:
                sys.exit("browser side failed:\n" + r.stderr)
            return r.stdout
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(); pg.goto(url); pg.wait_for_timeout(1000)
        data = pg.evaluate(PAGE_JS)
        b.close()
        return data


data = browser_render()
js = np.asarray(Image.open(io.BytesIO(base64.b64decode(data.split(",")[1]))).convert("RGB")).astype(int)
diff = np.abs(py - js)
print(f"{os.path.basename(glasses)}: mean abs diff {diff.mean():.3f}/255, pixels off by >10: {(diff.max(2) > 10).mean() * 100:.3f}%")
