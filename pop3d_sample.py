#!/usr/bin/env python3
"""Grab sample frames from across a video, their depth maps and the scene each one sits in,
for Pop 3D's live 3D tuner.

Runs inside the make-it-3d Python env and reuses convert3d.py's own depth pipeline (same model,
same stabiliser), so the depth you tune against matches what the full render will use.

  python pop3d_sample.py SCRIPTS_DIR INPUT OUTDIR --times 120,840,1600 [--model vda|fast]

OUTDIR accumulates frames across calls (frames already there are skipped):
  <ms>.jpg          colour frame
  <ms>_depth.png    8-bit depth, white = near
  samples.json      {"duration": s, "samples": [{"ms", "time", "w", "h", "scene": [start, end]}]}
Prints "[sample] k/N" lines for progress.
"""
import argparse, json, re, subprocess, sys
from fractions import Fraction
from pathlib import Path

LEAD = 40          # frames decoded before the sample frame: one full depth window plus overlap
SCENE_SPAN = 180   # seconds searched either side of a frame for the cuts that bound its scene
SCENE_THRESH = 0.3


def find_scene(src, t, duration):
    """Nearest scene cut before and after t (within SCENE_SPAN), from ffmpeg's scene-change score."""
    a, b = max(0.0, t - SCENE_SPAN), min(duration or t + SCENE_SPAN, t + SCENE_SPAN)
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", src,
                        "-map", "0:v:0", "-an", "-sn", "-vf", f"scale=192:-2,select='gt(scene,{SCENE_THRESH})',showinfo",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    cuts = [a + float(x) for x in re.findall(r"pts_time:([\d.]+)", p.stderr)]
    before = [c for c in cuts if c <= t]
    after = [c for c in cuts if c > t]
    start = max(before) if before else (0.0 if a == 0 else a)
    end = min(after) if after else (duration if b >= (duration or 0) else b)
    return [round(start, 3), round(end, 3)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scripts")
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--times", required=True)
    ap.add_argument("--model", default="vda")
    ap.add_argument("--max-width", type=int, default=1920)
    ap.add_argument("--device", default="auto")
    a = ap.parse_args()

    sys.path.insert(0, a.scripts)
    import torch
    import convert3d as c3
    import vda_stream
    from PIL import Image

    out = Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    W0, H0, fps, total = c3.probe(a.input)
    W, H = W0 - W0 % 2, H0 - H0 % 2
    if W > a.max_width:
        W, H = a.max_width - a.max_width % 2, int(round(H0 * a.max_width / W0 / 2) * 2)
    fps_f = float(Fraction(fps))
    dev = c3.pick_device(a.device)
    times = [float(t) for t in a.times.split(",") if t.strip()]

    meta_path = out / "samples.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"samples": []}
    meta["duration"] = total
    have = {s["ms"] for s in meta["samples"]}

    def save():
        meta["samples"].sort(key=lambda s: s["ms"])
        tmp = meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta))
        tmp.replace(meta_path)

    # load the model once and hand the same instance to every sample
    shared = {}
    if a.model.startswith("vda"):
        real = vda_stream.VDAStream
        def make(*args, **kw):
            if "m" not in shared:
                shared["m"] = real(*args, **kw)
            shared["m"]._reset()
            return shared["m"]
        vda_stream.VDAStream = make
    else:
        real_depth = c3.Depth
        def make_depth(*args, **kw):
            if "m" not in shared:
                shared["m"] = real_depth(*args, **kw)
            return shared["m"]
        c3.Depth = make_depth

    class A:  # the attributes frames_vda / frames_fast read
        model = a.model
        depth_res = None
        batch = 8

    for k, t in enumerate(times):
        ms = int(round(t * 1000))
        if ms in have and (out / f"{ms}.jpg").exists():
            print(f"[sample] {k + 1}/{len(times)} at {t:.1f}s (cached)", flush=True)
            continue
        lead = LEAD if a.model.startswith("vda") else 4
        start = max(0.0, t - lead / fps_f)
        want = int(round((t - start) * fps_f))
        rd = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", a.input,
                               "-frames:v", str(want + 1), "-map", "0:v:0", "-vf", f"scale={W}:{H}:flags=lanczos",
                               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        frames = c3.read_frames(rd, W, H)
        gen = (c3.frames_vda if a.model.startswith("vda") else c3.frames_fast)(frames, A, dev, H, W, c3.CutDetector())
        last = None
        with torch.no_grad():
            for i, (img, d) in enumerate(gen):
                last = (img, d)
                if i >= want:
                    break
        rd.kill()
        rd.wait()
        if last is None:
            print(f"[sample] {k + 1}/{len(times)} skipped (no frame at {t:.1f}s)", flush=True)
            continue
        img, d = last
        rgb = (img * 255 + 0.5).byte().permute(1, 2, 0).contiguous().cpu().numpy()
        dep = (d * 255 + 0.5).byte().cpu().numpy()
        Image.fromarray(rgb).save(out / f"{ms}.jpg", quality=93)
        Image.fromarray(dep).save(out / f"{ms}_depth.png")
        scene = find_scene(a.input, t, total)
        meta["samples"] = [s for s in meta["samples"] if s["ms"] != ms] + [
            {"ms": ms, "time": t, "w": W, "h": H, "scene": scene}]
        have.add(ms)
        save()
        print(f"[sample] {k + 1}/{len(times)} at {t:.1f}s", flush=True)
    save()


if __name__ == "__main__":
    main()
