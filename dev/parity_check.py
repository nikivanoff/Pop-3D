#!/usr/bin/env python3
"""Check the browser tuner's renderer against convert3d.py on one sample frame.

Run with the make-it-3d venv python while Pop 3D is running and a file has sample frames:
  <venv python> dev/parity_check.py SCRIPTS_DIR SAMPLES_DIR MS http://127.0.0.1:8765 FILE_ID [red-cyan|green-magenta]
SAMPLES_DIR is <Pop 3D data folder>/samples/<fileid>_vda/. Needs `pip install playwright && playwright install chromium`.
Last run (Nov 2026): mean abs diff 0.07/255, 0% of pixels off by more than 10, for both colour schemes.
"""
import base64, sys
import numpy as np, torch, torch.nn.functional as F
from PIL import Image

scripts, d, ms, url, fid = sys.argv[1:6]
colors = sys.argv[6] if len(sys.argv) > 6 else "red-cyan"
sys.path.insert(0, scripts)
import convert3d as c3  # noqa: E402

GM = ([[-0.062, -0.158, -0.039], [0.284, 0.668, 0.143], [-0.015, -0.027, 0.021]],
      [[0.529, 0.705, 0.024], [-0.016, -0.015, -0.065], [0.009, 0.075, 0.937]])
ML, MR = GM if colors == "green-magenta" else (c3.DUBOIS_L, c3.DUBOIS_R)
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

from playwright.sync_api import sync_playwright  # noqa: E402
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(); pg.goto(url); pg.wait_for_timeout(1000)
    data = pg.evaluate(f"""async()=>{{const im=await loadImg('/api/files/{fid}/frames/{ms}.jpg'),dm=await loadImg('/api/files/{fid}/frames/{ms}_depth.png');
      const W=im.width,H=im.height,c=document.createElement('canvas');c.width=W;c.height=H;const x=c.getContext('2d');
      x.drawImage(im,0,0);const a=x.getImageData(0,0,W,H).data;x.drawImage(dm,0,0);const dd=x.getImageData(0,0,W,H).data;const N=W*H;
      const S={{W,H,srcW:W,r:new Float32Array(N),g:new Float32Array(N),b:new Float32Array(N),depth:new Float32Array(N)}};
      for(let i=0;i<N;i++){{S.r[i]=a[4*i]/255;S.g[i]=a[4*i+1]/255;S.b[i]=a[4*i+2]/255;S.depth[i]=dd[4*i]/255}}
      const o=new ImageData(W,H);renderStereo(S,{{strength:{strength},pop:{pop},edge:{edge},swap:false,colors:'{colors}'}},o);x.putImageData(o,0,0);return c.toDataURL('image/png')}}""")
    b.close()
import io  # noqa: E402
js = np.asarray(Image.open(io.BytesIO(base64.b64decode(data.split(",")[1]))).convert("RGB")).astype(int)
diff = np.abs(py - js)
print(f"mean abs diff {diff.mean():.3f}/255, pixels off by >10: {(diff.max(2) > 10).mean() * 100:.3f}%")
