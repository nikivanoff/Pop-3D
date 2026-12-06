#!/usr/bin/env python3
"""Pop 3D

Turn any 2D video into 3D on your own computer. Run this file, a browser tab opens, drop a video
on it, tune the 3D live with your glasses on, and it renders the 3D version on your machine.

The 3D conversion itself is the open-source make-it-3d converter by Sarthak Kumar
(https://github.com/thesarthakkumar/make-it-3d, MIT), which Pop 3D downloads and drives.

  python pop3d.py                 # start and open the page
  python pop3d.py movie.mp4 ...   # also add these files without copying them
  python pop3d.py --port 8765 --no-browser

Needs Python 3.9+ and ffmpeg. Nothing leaves your computer: the page only listens on 127.0.0.1.
The first job runs the converter's one-time setup (PyTorch + a ~100 MB depth model).
"""
import argparse, hashlib, io, json, math, os, random, re, shutil, subprocess, sys, threading, time, uuid, urllib.error, urllib.request, zipfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import pop3d_glasses as glasses

RELEASE = "1.0.0"  # the version people see (installer, page footer)
VERSION = "10"  # bump when the page or API changes, so a stale running copy gets replaced
REPO_COMMIT = "7dccb3a2ee97d7baf5315ead4e16da04306d0736"  # make-it-3d v0.3.0
REPO_ZIP = f"https://github.com/thesarthakkumar/make-it-3d/archive/{REPO_COMMIT}.zip"
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".m4v", ".webm", ".wmv", ".mpg", ".mpeg", ".ts", ".m2ts", ".flv"}
PRESETS = {"glasses", "glasses_gm", "projector", "tv", "vr"}
COLORS = {"glasses_gm": "green-magenta"}  # Pop 3D presets that are a converter preset plus a colour scheme
MODELS = {"vda", "fast"}

_BASE = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) if os.name == "nt" else Path.home() / ".cache"
OLD_HOME = _BASE / "make-it-3d" / "drop"  # where this lived when it was the "Make It 3D Drop Box"
HOME = Path(os.environ.get("POP3D_HOME") or os.environ.get("MAKE3D_DROP_HOME") or _BASE / "pop3d")
UPLOADS = HOME / "uploads"
APP = {}  # set by pop3d_app.py when the page lives in its own window: {"pick": fn, "focus": fn, "shortcut": fn}
TUNING = HOME / "tuning.json"  # saved tuner settings, one entry per video (see file_key)
PROFILES = glasses.Store(HOME / "profiles.json")  # glasses profiles saved by the calibration page
CALIBRATE = Path(__file__).with_name("calibrate.html")  # the calibration page, served at /calibrate


def default_out_dir():
    vids = Path.home() / ("Videos" if os.name == "nt" else "Movies" if sys.platform == "darwin" else "Videos")
    return (vids if vids.exists() else Path.home()) / "Pop 3D"


def base_python():
    """A Python that can create environments: this one, as python.exe rather than the windowless pythonw.exe."""
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    return str(console if exe.name.lower() == "pythonw.exe" and console.exists() else exe)


def converter_env():
    """Where make-it-3d's own Python environment (PyTorch, the depth model) lives. One that an earlier
    version or the Claude Code plugin already made is reused; otherwise it goes in Pop 3D's data folder,
    so everything Pop 3D downloads sits in one place."""
    if os.environ.get("MAKE3D_ENV"):
        return os.environ["MAKE3D_ENV"]
    shared = _BASE / "make-it-3d" / "venv"
    return str(shared if shared.exists() else HOME / "converter-env")


def adopt_old_home():
    """First run after the rename: carry the saved tuning, sample frames and converter over."""
    if HOME.exists() or not OLD_HOME.exists() or os.environ.get("POP3D_HOME") or os.environ.get("MAKE3D_DROP_HOME"):
        return
    try:
        OLD_HOME.rename(HOME)
        log(f"Moved your earlier Make It 3D data to {HOME}")
    except OSError:
        pass  # in use by an older copy that is still running: start fresh, nothing is lost


def log(msg):
    print(f"[pop3d] {msg}", flush=True)


# ---------------------------------------------------------------- finding the converter

def find_scripts():
    """Use the converter scripts from MAKE3D_SCRIPTS, the installed Claude Code plugin,
    or a pinned copy downloaded from GitHub (no git needed)."""
    env = os.environ.get("MAKE3D_SCRIPTS")
    if env and (Path(env) / "convert3d.py").exists():
        return Path(env)
    plugins = Path.home() / ".claude" / "plugins"
    if plugins.exists():
        hits = sorted(plugins.rglob("make-3d/scripts/convert3d.py"), key=lambda p: p.stat().st_mtime, reverse=True)
        if hits:
            return hits[0].parent
    dest = HOME / "converter"
    scripts = dest / "skills" / "make-3d" / "scripts"
    stamp = dest / ".commit"
    if not (stamp.exists() and stamp.read_text().strip() == REPO_COMMIT and (scripts / "convert3d.py").exists()):
        log("Downloading the make-it-3d converter scripts ...")
        data = urllib.request.urlopen(REPO_ZIP, timeout=120).read()
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = z.namelist()[0].split("/")[0]
            z.extractall(dest.parent)
        (dest.parent / root).rename(dest)
        stamp.write_text(REPO_COMMIT)
    return scripts


# ---------------------------------------------------------------- state

class State:
    def __init__(self, out_dir):
        self.lock = threading.Lock()
        self.wake = threading.Condition(self.lock)
        self.files = {}   # id -> {id, name, path, size, owned}
        self.jobs = []    # list of job dicts, oldest first
        self.out_dir = Path(out_dir)
        self.scripts = None
        self.py = None
        self.setup = {"status": "pending", "message": "Runs before the first job."}

    def add_file(self, path, name=None, owned=False):
        fid = uuid.uuid4().hex[:10]
        name = name or Path(path).name
        key = file_key(path, name, owned)
        f = {"id": fid, "name": name, "path": str(path), "key": key,
             "size": Path(path).stat().st_size, "owned": owned, "info": (info := media_info(path)),
             "audio": [a["codec"] for a in info["audio"]],
             "tuning": saved_tuning(key), "sampled": len(saved_samples(sample_dir(f_key=key)))}
        with self.lock:
            self.files[fid] = f
        return f

    def add_and_sample(self, path, name=None, owned=False):
        """Add a file and queue its tuner frames right away, so tuning is ready before rendering."""
        f = self.add_file(path, name, owned)
        if f["sampled"]:  # frames from an earlier session are still on disk: reuse them
            return f
        try:
            with self.lock:
                self.jobs.append(build_sample_job(self, f["id"], {"count": 8}))
                self.wake.notify_all()
        except Exception as e:
            log(f"couldn't queue sample frames for {f['name']}: {e}")
        return f

    def snapshot(self):
        with self.lock:
            jobs = [{k: v for k, v in j.items() if k not in ("proc", "args", "path", "steps", "remux", "glasses")} for j in self.jobs]
            return {"files": list(self.files.values()), "jobs": jobs, "setup": dict(self.setup),
                    "out_dir": str(self.out_dir), "profiles": PROFILES.list(), "app": bool(APP), "can_shortcut": "shortcut" in APP, "release": RELEASE}


def file_key(path, name, owned):
    """Identity of a video across restarts: path + size + modified time. A dropped file is a fresh copy
    with a random name each time, so that one goes by its original name + size instead."""
    s = Path(path).stat()
    ident = f"upload|{name}|{s.st_size}" if owned else \
        f"{os.path.normcase(str(Path(path).resolve()))}|{s.st_size}|{s.st_mtime_ns}"
    return hashlib.sha1(ident.encode("utf-8")).hexdigest()[:16]


def sample_dir(f=None, model="vda", f_key=None):
    return HOME / "samples" / f"{f_key or f['key']}_{model}"


def saved_samples(d):
    try:
        return [s for s in json.loads((d / "samples.json").read_text()).get("samples", []) if (d / f"{s['ms']}.jpg").exists()]
    except Exception:
        return []


_tuning_lock = threading.Lock()


def _all_tuning():
    try:
        d = json.loads(TUNING.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def saved_tuning(key):
    t = _all_tuning().get(key)
    try:
        return clean_tuning(t) if t else None
    except Exception:
        return None


def clean_tuning(body):
    """Validate what the page sends: {preset, profile, swap, base: {strength, pop, edge} | null,
    scenes: {ms: {strength, pop, edge, start, end, time}}}. profile is the id of a saved glasses profile
    (only with the "glasses" preset); entries saved before profiles existed have none."""
    if not isinstance(body, dict):
        raise ValueError("Bad tuning.")
    preset = body.get("preset") or "glasses"
    if preset not in PRESETS:
        raise ValueError("Unknown preset.")
    base = body.get("base")
    if base is not None:
        base = read_settings(base)
        if None in base.values():
            raise ValueError("Tuning needs strength, pop and edge.")
    scenes = {}
    raw = body.get("scenes") or {}
    if not isinstance(raw, dict) or len(raw) > 500 or (raw and base is None):
        raise ValueError("Bad scene list.")
    for ms, sc in raw.items():
        cfg = read_settings(sc, f" (scene at {ms} ms)")
        a, b, t = float(sc["start"]), float(sc["end"]), float(sc.get("time", sc["start"]))
        if None in cfg.values() or not (math.isfinite(a) and math.isfinite(b) and math.isfinite(t) and b > a >= 0):
            raise ValueError("Bad scene.")
        scenes[str(int(ms))] = dict(cfg, start=a, end=b, time=t)
    out = {"preset": preset, "swap": bool(body.get("swap")), "base": base, "scenes": scenes}
    profile = body.get("profile")
    if preset == "glasses" and isinstance(profile, str) and profile and profile not in glasses.BUILTIN:
        out["profile"] = profile[:80]
    return out


def save_tuning(key, name, data):
    with _tuning_lock:
        d = _all_tuning()
        d[key] = dict(data, name=name, saved=time.time())
        if len(d) > 2000:  # keep the file small: forget the videos tuned longest ago
            for k in sorted(d, key=lambda k: d[k].get("saved", 0))[:len(d) - 2000]:
                del d[k]
        TUNING.parent.mkdir(parents=True, exist_ok=True)
        tmp = TUNING.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(TUNING)


def safe_stem(name):
    stem = Path(name).stem
    stem = re.sub(r"[^\w\-. ]+", "_", stem).strip(" .") or "video"
    return stem[:120]


def secs(v):
    v = str(v).strip()
    if not re.fullmatch(r"\d{1,2}(:\d{1,2}){0,2}(\.\d+)?|\d+(\.\d+)?", v):
        raise ValueError("Times should look like 90 or 00:10:00.")
    return float(sum(float(x) * 60 ** i for i, x in enumerate(reversed(v.split(":")))))


def read_settings(d, where=""):
    """Validated strength / pop / edge from a dict; None means 'use the preset'."""
    out = {}
    for key, lo, hi, cast in (("strength", 0.2, 6.0, float), ("pop", 0.0, 1.0, float), ("edge", 0, 8, int)):
        v = d.get(key)
        if v in (None, ""):
            out[key] = None
            continue
        v = cast(float(v))
        if not lo <= v <= hi:
            raise ValueError(f"{key}{where} must be between {lo} and {hi}.")
        out[key] = v
    return out


def setting_args(cfg):
    args = []
    if cfg["strength"] is not None:
        args += ["--strength", f"{cfg['strength']:g}"]
    if cfg["pop"] is not None:
        args += ["--pop", f"{cfg['pop']:g}"]
    if cfg["edge"] is not None:
        args += ["--edge-dilation", str(cfg["edge"])]
    return args


def video_fps(path):
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=avg_frame_rate,r_frame_rate", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=60)
        for fr in p.stdout.strip().split(","):
            n, _, d = fr.partition("/")
            if float(n or 0) > 0 and float(d or 1) > 0:
                return float(n) / float(d or 1)
    except Exception:
        pass
    return 24.0


def plan_sections(base, scenes, start, end, fps):
    """Split [start, end) into sections: each tuned scene gets its own settings, the rest uses base.
    Boundaries sit half a frame before a frame, so consecutive sections share no frame and drop none."""
    pieces, cursor = [], start
    for sc in sorted(scenes, key=lambda x: x["start"]):
        a, b = max(sc["start"], cursor), min(sc["end"], end)
        if b - a < 2 / fps:
            continue
        if a > cursor:
            pieces.append([cursor, a, base])
        pieces.append([a, b, sc["cfg"]])
        cursor = b
    if end - cursor > 0:
        pieces.append([cursor, end, base])
    merged = []
    for p in pieces:
        if merged and (merged[-1][2] == p[2] or p[1] - p[0] < 2 / fps):
            merged[-1][1] = p[1]  # same settings, or a sliver: fold into the previous section
        else:
            merged.append(p)
    snap = lambda t: t if t <= 0 else max(0.0, (round(t * fps) - 0.5) / fps)
    for i in range(1, len(merged)):
        merged[i][0] = merged[i - 1][1] = snap(merged[i][0])
    return merged


def build_job(st, body):
    f = st.files.get(body.get("file"))
    if not f:
        raise ValueError("That file is no longer here. Drop it again.")
    preset = body.get("preset", "glasses")
    if preset not in PRESETS:
        raise ValueError("Unknown preset.")
    # glasses: the two built-in pairs are presets of their own; any other profile rides on "glasses"
    profile, pid = None, str(body.get("profile") or "")
    if pid and preset in ("glasses", "glasses_gm"):
        if pid in glasses.BUILTIN:
            preset = "glasses_gm" if pid == "green-magenta" else "glasses"
        else:
            profile = PROFILES.get(pid)
            if not profile:
                raise ValueError("Those glasses are no longer saved. Pick another pair.")
            preset = "glasses"
    model = body.get("model", "vda")
    if model not in MODELS:
        raise ValueError("Unknown model.")
    preview = bool(body.get("preview"))
    total = media_duration(f["path"])
    start_s = str(body.get("start") or "").strip()
    start = secs(start_s) if start_s else 0.0
    if total and start >= total:
        raise ValueError("The start time is past the end of the video.")
    length = max(2, min(int(float(body.get("duration") or 20)), 300)) if preview else None
    end = min(total, start + length) if (length and total) else (start + length if length else total)

    base = read_settings(body)
    scenes = []
    for i, sc in enumerate(body.get("scenes") or []):
        a, b = float(sc["start"]), float(sc["end"])
        if b > a:
            scenes.append({"start": a, "end": b, "cfg": read_settings(sc, f" (scene {i + 1})")})
    fps = video_fps(f["path"])
    sections = plan_sections(base, scenes, start, end, fps) if total else [[start, end, base]]

    # audio: copy the original tracks untouched (keeps 5.1/7.1, Atmos, DTS) unless asked for AAC
    audio = body.get("audio", "original")
    codecs = f.get("audio") or []
    ext = ".mp4"
    if audio == "original" and any(c not in MP4_AUDIO for c in codecs):
        ext = ".mkv"  # DTS, TrueHD, PCM, FLAC... can't go in an MP4 without re-encoding
    st.out_dir.mkdir(parents=True, exist_ok=True)
    stem = safe_stem(f["name"]) + ("_preview" if preview else "")
    suffix = NAME_SUFFIX[preset] + (f"_{pid}" if profile else "")  # names Kodi / Skybox / DeoVR recognise
    out = st.out_dir / f"{stem}{suffix}{ext}"
    n = 2
    while out.exists() or any(j.get("path") == str(out) for j in st.jobs):
        out = st.out_dir / f"{stem}_{n}{suffix}{ext}"
        n += 1

    multi = len(sections) > 1
    finish = True  # the converter writes picture only; audio is always added at the end, cut to the video
    video_out = out.with_name("." + out.stem + ".video.mp4") if finish else out
    mfile = out.with_name("." + out.stem + ".glasses.json") if profile else None  # written when the job starts
    common = (["--matrix-file", str(mfile)] if profile else ["--colors", COLORS[preset]] if preset in COLORS else []) + \
             ["--preset", "glasses" if preset in COLORS else preset, "--model", model] + \
             (["--swap-eyes"] if body.get("swap") else [])
    steps = []
    for k, (a, b, cfg) in enumerate(sections):
        part = video_out if not multi else out.with_name(f".{out.stem}.part{k:03d}.mp4")
        rng = (["--start", f"{a:.4f}"] if a > 0 else []) + \
              (["--duration", f"{b - a:.4f}"] if (preview or k < len(sections) - 1) else [])
        steps.append({"args": [f["path"], "-o", str(part)] + common + rng + setting_args(cfg),
                      "dur": max(b - a, 0.001), "out": str(part), "range": [round(a, 3), round(b, 3)], "cfg": cfg})
    return {"id": uuid.uuid4().hex[:10], "file": f["id"], "name": f["name"], "preset": preset,
            "profile": pid if profile else "", "profile_name": profile["name"] if profile else "",
            "glasses": {"path": str(mfile), "profile": profile} if profile else None,
            "preview": preview, "model": model, "status": "queued", "progress": None, "eta": "",
            "log": [], "created": time.time(), "started": None, "ended": None, "kind": "render",
            "audio": audio, "audio_codecs": codecs, "sections": len(sections),
            "tuned_scenes": sum(1 for x in sections if x[2] != base),
            "steps": steps, "concat": str(video_out) if multi else None,
            "remux": {"video": str(video_out), "src": f["path"], "start": f"{start:.4f}" if start else "",
                      "duration": f"{end - start:.4f}" if preview else None, "preset": preset,
                      "acodec": "copy" if audio == "original" else "aac"} if finish else None,
            "output": out.name, "path": str(out), "proc": None}


def build_sample_job(st, fid, body):
    f = st.files.get(fid)
    if not f:
        raise ValueError("That file is no longer here. Drop it again.")
    model = body.get("model", "vda")
    if model not in MODELS:
        raise ValueError("Unknown model.")
    dur = media_duration(f["path"])
    if dur <= 0:
        raise ValueError("Couldn't read the video's length.")
    times = []
    for t in body.get("times") or []:
        t = float(t)
        if 0 <= t < dur:
            times.append(round(t, 2))
    if not times:
        n = max(1, min(int(body.get("count") or 8), 16))
        lo, hi = dur * 0.04, dur * 0.96
        span = (hi - lo) / n
        times = sorted(round(lo + span * (i + random.uniform(0.15, 0.85)), 2) for i in range(n))
    jid = uuid.uuid4().hex[:10]
    out = sample_dir(f, model)
    return {"id": jid, "kind": "sample", "file": f["id"], "name": f["name"], "preset": "", "preview": False,
            "model": model, "status": "queued", "progress": None, "eta": "", "log": [], "created": time.time(),
            "started": None, "ended": None, "output": f"{len(times)} sample frames", "path": str(out),
            "times": times, "args": [f["path"], str(out), "--times", ",".join(map(str, times)), "--model", model],
            "proc": None, "remux": None}


def media_duration(path):
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=60)
        return float(p.stdout.strip() or 0)
    except Exception:
        return 0.0


MP4_AUDIO = {"aac", "ac3", "eac3", "mp3", "alac"}
NAME_SUFFIX = {"glasses": "_3D_anaglyph", "glasses_gm": "_3D_anaglyph_GM", "vr": "_3D_LRF_Full_SBS", "tv": ".3D.HSBS", "projector": ".3D.HSBS"}
STEREO_MODE = {"vr": "left_right", "tv": "left_right", "projector": "left_right"}


def media_info(path):
    """What the source is, for the file card: picture size, frame rate, length, codecs, audio tracks."""
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration,bit_rate,format_name:stream=codec_type,codec_name,profile,width,height,"
                            "avg_frame_rate,r_frame_rate,color_transfer,channels:stream_tags=language",
                            "-of", "json", str(path)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        d = json.loads(p.stdout or "{}")
    except Exception:
        d = {}

    def rate(v):
        n, _, den = str(v or "0").partition("/")
        try:
            return float(n) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            return 0.0

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    streams = d.get("streams") or []
    fmt = d.get("format") or {}
    pics = [s for s in streams if s.get("codec_type") == "video"]
    v = next((s for s in pics if s.get("codec_name") not in ("mjpeg", "png", "bmp")), pics[0] if pics else None)
    video = None
    if v:
        avg, real = rate(v.get("avg_frame_rate")), rate(v.get("r_frame_rate"))
        video = {"codec": v.get("codec_name") or "?", "width": v.get("width") or 0, "height": v.get("height") or 0,
                 "fps": round(avg or real, 3), "hdr": v.get("color_transfer") in ("smpte2084", "arib-std-b67"),
                 "vfr": bool(avg and real and abs(avg - real) / real > 0.01)}
    audio = [{"codec": s.get("codec_name") or "?", "profile": s.get("profile") or "", "channels": s.get("channels") or 0,
              "lang": (s.get("tags") or {}).get("language") or ""} for s in streams if s.get("codec_type") == "audio"]
    return {"duration": num(fmt.get("duration")), "bitrate": int(num(fmt.get("bit_rate"))),
            "container": (fmt.get("format_name") or "").split(",")[0], "video": video, "audio": audio,
            "subs": sum(1 for s in streams if s.get("codec_type") == "subtitle")}


def remux_audio(job):
    """Put the source's original audio tracks (and subtitles, for MKV) next to the 3D video,
    stream-copied so nothing is re-encoded (or as AAC when asked, or when copying fails)."""
    r = job["remux"]
    out = Path(job["path"])
    mkv = out.suffix == ".mkv"
    vd = media_duration(r["video"])
    cut = ["-t", f"{vd:.3f}"] if vd > 0 else ["-shortest"]  # stream copy needs an explicit length
    src, seg = r["src"], None

    def run(cmd):
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return p.returncode == 0, ((p.stderr or "").strip().splitlines() or ["ffmpeg failed"])[-1]

    err, subs_ok = "", mkv
    try:
        if r["start"]:
            # Seeking a stream copy only lands on keyframes, so: jump to a few seconds before the start,
            # then trim to the exact start on the output side (audio packets are all keyframes).
            t0 = float(sum(float(x) * 60 ** i for i, x in enumerate(reversed(str(r["start"]).split(":")))))
            coarse = max(0.0, t0 - 5)
            seg = out.with_name("." + out.stem + ".audio.mkv")
            base = ["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{coarse:.3f}", "-i", src, "-map", "0:a?"]
            tail = ["-c", "copy", "-ss", f"{t0 - coarse:.3f}"] + cut + ["-map_chapters", "-1", str(seg)]
            ok, err = run(base + (["-map", "0:s?"] if mkv else []) + tail)
            if not ok and mkv:
                subs_ok = False
                ok, err = run(base + tail)
            if not ok:
                raise RuntimeError(err)
            src = str(seg)
        base = ["ffmpeg", "-loglevel", "error", "-y", "-i", r["video"], "-i", src, "-map", "0:v:0", "-map", "1:a?"]
        acodec = ["-c:a", "copy"] if r.get("acodec", "copy") == "copy" else ["-c:a", "aac", "-b:a", "384k"]
        tail = ["-c:v", "copy"] + acodec + (["-c:s", "copy"] if mkv else []) + cut + \
               ["-map_chapters", "-1" if r["start"] or r["duration"] else "1"]
        if mkv and r["preset"] in STEREO_MODE:
            tail += ["-metadata:s:v:0", "stereo_mode=" + STEREO_MODE[r["preset"]]]
        if not mkv:
            tail += ["-movflags", "+faststart"]
        ok = False
        if mkv and subs_ok:
            ok, err = run(base + ["-map", "1:s?"] + tail + [str(out)])
            subs_ok = ok
        if not ok:
            ok, err = run(base + tail + [str(out)])
        if not ok:
            raise RuntimeError(err)
        Path(r["video"]).unlink(missing_ok=True)
        if r.get("acodec", "copy") != "copy":
            return "Audio converted to AAC."
        subs_ok = subs_ok and bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                                                   "stream=index", "-of", "csv=p=0", str(out)],
                                                  capture_output=True, text=True).stdout.strip())
        return "Original audio copied unchanged" + (" (subtitles too)" if subs_ok else "") + "."
    except Exception as e:
        out.unlink(missing_ok=True)
        if r.get("acodec", "copy") == "copy":  # some odd track ffmpeg can't copy: fall back to AAC
            r["acodec"] = "aac"
            if mkv:
                job["path"] = str(out.with_suffix(".mp4"))
                job["output"] = Path(job["path"]).name
            if seg:
                Path(seg).unlink(missing_ok=True)
            return f"Couldn't copy the original audio ({e}). " + remux_audio(job)
        if Path(r["video"]).exists():
            os.replace(r["video"], out)
        return f"Couldn't add the audio ({e}); the video was kept without sound."
    finally:
        if seg:
            Path(seg).unlink(missing_ok=True)


# ---------------------------------------------------------------- worker

FRAMES = re.compile(r"\] (\d+)/(\d+) frames, ([\d.]+) fps(?:, ~(\d+) min left)?")


def run_setup(st):
    with st.lock:
        st.setup = {"status": "running", "started": time.time(), "detail": "",
                    "message": "One-time setup: downloading PyTorch and the depth model (1-3 GB). This can take a while."}

    def note(line):
        with st.lock:
            st.setup["detail"] = line

    try:
        note("Getting the 3D converter ...")
        st.scripts = find_scripts()
        p = subprocess.Popen([base_python(), "-u", str(st.scripts / "setup.py")], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                             env=dict(os.environ, MAKE3D_ENV=converter_env()))
        err = []

        def pump():
            for line in p.stderr:
                line = line.strip()
                if line:
                    err.append(line)
                    note(re.sub(r"^\[[\w-]+\]\s*", "", line)[:200])
        t = threading.Thread(target=pump, daemon=True)
        t.start()
        out = p.stdout.read()
        p.wait()
        t.join(timeout=5)
        if p.returncode != 0:
            raise RuntimeError(err[-1] if err else (out.strip().splitlines() or ["setup failed"])[-1])
        st.py = out.strip().splitlines()[-1]
        with st.lock:
            st.setup = {"status": "ready", "message": "3D converter ready."}
        return True
    except Exception as e:
        with st.lock:
            st.setup = {"status": "error", "message": str(e)}
        return False


# Lines the converter's libraries print that look like problems and aren't.
NOISE = re.compile(r"unauthenticated requests to the HF Hub|xFormers not available|^\s*warnings\.warn\(|NotOpenSSLWarning")


def model_on_disk(model):
    """True when the depth model's file is already in the Hugging Face cache, so no download is needed."""
    if model != "vda":
        return False
    hub = os.environ.get("HF_HUB_CACHE") or os.path.join(
        os.environ.get("HF_HOME") or os.path.join(str(Path.home()), ".cache", "huggingface"), "hub")
    snaps = Path(hub) / "models--depth-anything--Video-Depth-Anything-Small" / "snapshots"
    try:
        return any(snaps.glob("*/video_depth_anything_vits.pth"))
    except OSError:
        return False


def run_step(st, job, cmd, base, weight):
    """Run one converter/sampler process, streaming its log into the job. Returns True on success."""
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    if model_on_disk(job.get("model", "vda")):
        env["HF_HUB_OFFLINE"] = "1"  # the model is here already: don't contact Hugging Face at all
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1, creationflags=flags, env=env)
    with st.lock:
        if job["status"] == "cancelled":
            proc.kill()
        job["proc"] = proc
    for line in proc.stdout:
        line = line.rstrip()
        if not line or "%|" in line or NOISE.search(line):  # skip tqdm download bars and harmless library notes
            continue
        with st.lock:
            job["log"] = (job["log"] + [line])[-60:]
            m = FRAMES.search(line)
            if m:
                frac = int(m.group(1)) / max(1, int(m.group(2)))
                job["progress"] = min(0.99, base + weight * frac)
                job["fps"] = m.group(3)
            m = SAMPLES.search(line)
            if m:
                job["progress"] = int(m.group(1)) / max(1, int(m.group(2)))
    proc.wait()
    with st.lock:
        job["proc"] = None
    return proc.returncode == 0 and job["status"] != "cancelled"


def concat_parts(job):
    parts = [s["out"] for s in job["steps"]]
    lst = Path(job["concat"]).with_suffix(".txt")
    lst.write_text("".join("file '" + Path(p).as_posix().replace("'", "'\\''") + "'\n" for p in parts), encoding="utf-8")
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-map", "0:v:0", "-c", "copy", job["concat"]], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    lst.unlink(missing_ok=True)
    if p.returncode != 0:
        raise RuntimeError("joining the sections failed: " + ((p.stderr or "").strip().splitlines() or ["?"])[-1])
    for x in parts:
        Path(x).unlink(missing_ok=True)


def worker(st):
    while True:
        with st.lock:
            queued = [j for j in st.jobs if j["status"] == "queued"]
            # tuner samples jump the queue: they take a minute, renders take hours
            job = next((j for j in queued if j["kind"] == "sample"), None) or (queued[0] if queued else None)
            if not job:
                st.wake.wait(timeout=2)
                continue
            job["status"] = "starting"
        if st.py is None and not run_setup(st):
            with st.lock:
                job.update(status="error", ended=time.time())
                job["log"].append("Setup failed: " + st.setup["message"])
            continue
        with st.lock:
            if job["status"] != "cancelled":
                job["status"] = "running"
            job["started"] = time.time()
        ok = True
        try:
            if job["kind"] == "sample":
                ok = run_step(st, job, [st.py, "-u", str(Path(__file__).with_name("pop3d_sample.py")),
                                        str(st.scripts)] + job["args"], 0, 1)
            else:
                if job.get("glasses"):  # the matrices for these glasses, for pop3d_run.py --matrix-file
                    Path(job["glasses"]["path"]).write_text(json.dumps(job["glasses"]["profile"]), encoding="utf-8")
                total = sum(s["dur"] for s in job["steps"])
                done = 0.0
                for k, step in enumerate(job["steps"]):
                    with st.lock:
                        job["stage"] = f"section {k + 1} of {len(job['steps'])}" if len(job["steps"]) > 1 else ""
                    ok = run_step(st, job, [st.py, "-u", str(Path(__file__).with_name("pop3d_run.py")),
                                            str(st.scripts)] + step["args"],
                                  done / total, step["dur"] / total)
                    if not ok:
                        break
                    done += step["dur"]
                if ok and job["concat"]:
                    with st.lock:
                        job["stage"] = "joining sections"
                    concat_parts(job)
                if ok and job["remux"]:
                    with st.lock:
                        job["stage"] = "adding the audio"
                    note = remux_audio(job)
                    with st.lock:
                        job["log"].append(note)
                        job["note"] = note
        except Exception as e:
            ok = False
            with st.lock:
                job["log"].append(f"Error: {e}")
        if job.get("glasses"):
            Path(job["glasses"]["path"]).unlink(missing_ok=True)
        with st.lock:
            job["ended"] = time.time()
            job["stage"] = ""
            if job["status"] == "cancelled" or not ok:
                if job["kind"] == "render":
                    for step in job["steps"]:
                        Path(step["out"]).unlink(missing_ok=True)
                    for extra in (job["concat"], job["remux"] and job["remux"]["video"]):
                        if extra and extra != job["path"]:
                            Path(extra).unlink(missing_ok=True)
                    if job["status"] == "cancelled":
                        Path(job["path"]).unlink(missing_ok=True)
                if job["status"] != "cancelled":
                    job["status"] = "error"
            elif job["kind"] == "sample" or Path(job["path"]).exists():
                job.update(status="done", progress=1.0)
            else:
                job["status"] = "error"


SAMPLES = re.compile(r"\[sample\] (\d+)/(\d+)")


# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    st: State = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def local_only(self):
        # refuse requests from other sites (DNS rebinding / cross-site posts)
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        if host not in ("127.0.0.1", "localhost") or (origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost")):
            self.send(403, {"error": "local only"})
            return False
        return True

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1 << 20:
            self.close_connection = True
            raise ValueError("Request too large.")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if not self.local_only():
            return
        u = urlparse(self.path)
        if u.path == "/":
            return self.send(200, PAGE.encode(), "text/html; charset=utf-8")
        if u.path == "/calibrate":
            return self.send(200, CALIBRATE.read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/profiles":
            return self.send(200, {"profiles": PROFILES.list()})
        if u.path == "/api/version":
            return self.send(200, {"version": VERSION})
        if u.path == "/api/state":
            return self.send(200, self.st.snapshot())
        m = re.fullmatch(r"/api/files/(\w+)/frames(?:/(\d+)(_depth\.png|\.jpg))?", u.path)
        if m:
            with self.st.lock:
                jobs = [j for j in self.st.jobs if j["kind"] == "sample" and j["file"] == m.group(1)]
                last = jobs[-1] if jobs else None
                info = {"status": last["status"] if last else "none", "pending": last["times"] if last else [],
                        "progress": last["progress"] if last else None,
                        "log": last["log"][-4:] if last else []}
                f = self.st.files.get(m.group(1))
            # no sample job this session: frames saved by an earlier one (same video) are still good
            d = Path(last["path"]) if last else sample_dir(f) if f else None
            if m.group(2) is None:
                meta = json.loads((d / "samples.json").read_text()) if d and (d / "samples.json").exists() else {}
                info.update(samples=meta.get("samples", []), duration=meta.get("duration"))
                if not last and info["samples"]:
                    info["status"] = "done"
                return self.send(200, info)
            p = d / f"{m.group(2)}{m.group(3)}" if d else None
            if not p or not p.exists():
                return self.send(404, {"error": "not found"})
            return self.send(200, p.read_bytes(), "image/png" if p.suffix == ".png" else "image/jpeg")
        m = re.fullmatch(r"/api/files/(\w+)/thumb", u.path)
        if m:
            f = self.st.files.get(m.group(1))
            got = saved_samples(sample_dir(f)) if f else []
            if not got:
                return self.send(404, {"error": "not found"})
            d = sample_dir(f)
            return self.send(200, (d / f"{got[len(got) // 2]['ms']}.jpg").read_bytes(), "image/jpeg")
        m = re.fullmatch(r"/api/download/(\w+)", u.path)
        if m:
            with self.st.lock:
                job = next((j for j in self.st.jobs if j["id"] == m.group(1) and j["status"] == "done" and j["kind"] == "render"), None)
            if not job:
                return self.send(404, {"error": "not found"})
            p = Path(job["path"])
            self.send_response(200)
            self.send_header("Content-Type", "video/x-matroska" if p.suffix == ".mkv" else "video/mp4")
            self.send_header("Content-Length", str(p.stat().st_size))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(p.name)}")
            self.end_headers()
            with open(p, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile, 1 << 20)
            return
        self.send(404, {"error": "not found"})

    def do_PUT(self):
        if not self.local_only():
            return
        u = urlparse(self.path)
        if u.path != "/api/upload":
            return self.send(404, {"error": "not found"})
        name = unquote(parse_qs(u.query).get("name", ["video.mp4"])[0])
        ext = Path(name).suffix.lower()
        if ext not in VIDEO_EXT:
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            return self.send(400, {"error": f"{ext or 'That file'} isn't a video type I know."})
        n = int(self.headers.get("Content-Length") or 0)
        UPLOADS.mkdir(parents=True, exist_ok=True)
        dest = UPLOADS / f"{uuid.uuid4().hex[:8]}_{safe_stem(name)}{ext}"
        try:
            with open(dest, "wb") as fh:
                left = n
                while left > 0:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        raise IOError("upload cut short")
                    fh.write(chunk)
                    left -= len(chunk)
        except Exception as e:
            dest.unlink(missing_ok=True)
            return self.send(400, {"error": str(e)})
        self.send(200, self.st.add_and_sample(dest, name, owned=True))

    def do_POST(self):
        if not self.local_only():
            return
        u = urlparse(self.path)
        st = self.st
        try:
            if u.path == "/api/jobs":
                b = self.body()
                with st.lock:
                    job = build_job(st, b)
                    st.jobs.append(job)
                    st.wake.notify_all()
                return self.send(200, {"id": job["id"]})
            m = re.fullmatch(r"/api/jobs/(\w+)/cancel", u.path)
            if m:
                with st.lock:
                    job = next((j for j in st.jobs if j["id"] == m.group(1)), None)
                    if job and job["status"] in ("queued", "starting", "running"):
                        job["status"] = "cancelled"
                        job["ended"] = time.time()
                        if job["proc"]:
                            job["proc"].kill()
                return self.send(200, {"ok": True})
            m = re.fullmatch(r"/api/files/(\w+)/samples", u.path)
            if m:
                b = self.body()
                with st.lock:
                    job = build_sample_job(st, m.group(1), b)
                    st.jobs.append(job)
                    st.wake.notify_all()
                return self.send(200, {"id": job["id"]})
            m = re.fullmatch(r"/api/files/(\w+)/tuning", u.path)
            if m:
                data = clean_tuning(self.body())
                with st.lock:
                    f = st.files.get(m.group(1))
                    if not f:
                        raise ValueError("That file is no longer here. Drop it again.")
                    f["tuning"] = data
                save_tuning(f["key"], f["name"], data)
                return self.send(200, {"ok": True})
            m = re.fullmatch(r"/api/files/(\w+)/remove", u.path)
            if m:
                with st.lock:
                    busy = any(j["file"] == m.group(1) and j["status"] in ("queued", "starting", "running") for j in st.jobs)
                    if busy:
                        raise ValueError("That file still has a job running.")
                    f = st.files.pop(m.group(1), None)
                if f and f["owned"]:
                    Path(f["path"]).unlink(missing_ok=True)
                return self.send(200, {"ok": True})
            if u.path == "/api/profiles":  # a profile from the calibration page, or {"code": a share code}
                b = self.body()
                return self.send(200, {"profile": PROFILES.add(glasses.decode(b["code"]) if "code" in b else b)})
            m = re.fullmatch(r"/api/profiles/([^/]+)/delete", unquote(u.path))
            if m:
                PROFILES.delete(m.group(1))
                return self.send(200, {"ok": True})
            if u.path == "/api/shutdown":
                with st.lock:
                    busy = any(j["kind"] == "render" and j["status"] in ("starting", "running") for j in st.jobs)
                if busy:
                    return self.send(409, {"error": "a render is running"})
                self.send(200, {"ok": True})
                threading.Thread(target=APP.get("quit") or self.server.shutdown, daemon=True).start()  # the app closes its window too
                return
            if u.path == "/api/add-path":
                p = Path(str(self.body().get("path", "")))
                if not p.is_file() or p.suffix.lower() not in VIDEO_EXT:
                    raise ValueError("Not a video file.")
                return self.send(200, st.add_and_sample(p.resolve()))
            if u.path == "/api/open-folder":
                st.out_dir.mkdir(parents=True, exist_ok=True)
                open_path(st.out_dir)
                return self.send(200, {"ok": True})
            m = re.fullmatch(r"/api/jobs/(\w+)/(play|reveal)", u.path)
            if m:
                with st.lock:
                    job = next((j for j in st.jobs if j["id"] == m.group(1) and j["status"] == "done" and j["kind"] == "render"), None)
                if not job or not Path(job["path"]).exists():
                    raise ValueError("That file isn't there any more.")
                note = open_path(job["path"], reveal=m.group(2) == "reveal")
                return self.send(200, {"ok": True, "note": note, "then": "reveal"} if note else {"ok": True})
            if u.path in ("/api/pick", "/api/focus", "/api/shortcut"):
                hook = APP.get(u.path.rsplit("/", 1)[1])
                if not hook:
                    return self.send(404, {"error": "not running as an app"})
                return self.send(200, {"ok": True, "result": hook()})
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            return self.send(400, {"error": str(e)})
        self.send(404, {"error": "not found"})


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pop 3D</title>
<style>
:root{--bg:#0f0e0c;--panel:#191713;--panel2:#221f1a;--line:#322d25;--ink:#f3ecdc;--muted:#a59b8a;--gold:#f5c518;--red:#ff4d3d;--cyan:#19d3ff;--ok:#74d394;--bad:#ff8a6b}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink);min-height:100vh}
a{color:inherit}
/* top bar */
.bar-top{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:14px;padding:12px 22px;background:rgba(15,14,12,.92);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.brand{font-weight:900;font-size:19px;letter-spacing:.16em;color:#fff;text-shadow:-2px 0 var(--red),2px 0 var(--cyan);white-space:nowrap}
.bar-top .tag-line{color:var(--muted);font-size:13px}
.chip{display:inline-flex;align-items:center;gap:7px;font-size:13px;padding:4px 11px;border-radius:20px;background:var(--panel2);border:1px solid var(--line);color:var(--muted);white-space:nowrap}
.chip i{width:8px;height:8px;border-radius:50%;background:var(--muted)}
.chip.ready i{background:var(--ok)}.chip.running i{background:var(--gold);animation:pulse 1.2s infinite}.chip.error i{background:var(--bad)}
@keyframes pulse{50%{opacity:.3}}
main{max-width:1060px;margin:0 auto;padding:26px 22px 40px}
/* buttons */
button{font:inherit;font-weight:650;border-radius:10px;padding:9px 16px;border:1px solid var(--line);background:var(--panel2);cursor:pointer;color:var(--ink);transition:background .12s,border-color .12s,transform .05s}
button:hover{border-color:#5a5245;background:#2b2721}button:active{transform:translateY(1px)}
button:focus-visible,[tabindex]:focus-visible,summary:focus-visible,.pills label:focus-within{outline:2px solid var(--cyan);outline-offset:2px}
button.go{background:var(--gold);color:#16130f;border-color:var(--gold)}button.go:hover{background:#ffd640}
button.dark{background:var(--ink);color:#16130f;border-color:var(--ink)}button.dark:hover{background:#fff}
button:disabled{opacity:.5;cursor:default}
button.link{border:0;background:none;color:var(--muted);text-decoration:underline;padding:4px}button.link:hover{color:var(--ink);background:none}
button.ghost{background:none}
button.x{border:0;background:none;color:var(--muted);padding:2px 8px;font-size:16px;line-height:1}button.x:hover{color:var(--bad);background:none}
/* hero (nothing added yet) */
#hero{display:none}
body.nofiles #hero{display:block}body.nofiles #addbar,body.nofiles #lib{display:none}
.dropzone{position:relative;border:2px dashed #5a5245;border-radius:22px;padding:54px 24px 46px;text-align:center;cursor:pointer;background:radial-gradient(ellipse at 50% 0,#2a251d 0,var(--panel) 70%);transition:border-color .15s,transform .15s}
.dropzone:hover{border-color:var(--gold)}
.glasses{width:132px;height:auto;margin-bottom:14px}
h1{margin:0;font-size:clamp(30px,5vw,48px);letter-spacing:-.02em;line-height:1.08}
h1 b{color:#fff;text-shadow:-3px 0 var(--red),3px 0 var(--cyan)}
.dropzone p{margin:12px auto 22px;max-width:560px;color:var(--muted);font-size:16px}
.dropzone button{font-size:17px;padding:12px 26px}
.dropzone small{display:block;margin-top:12px;color:var(--muted)}
.how{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:16px}
.how div{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px}
.how b{display:flex;align-items:center;gap:9px;font-size:16px;margin-bottom:4px}
.how span{color:var(--muted);font-size:14px}
.num{font-style:normal;font-size:12px;font-weight:800;width:22px;height:22px;border-radius:50%;background:var(--gold);color:#16130f;display:inline-grid;place-items:center;flex:none}
.go .num{background:#16130f;color:var(--gold)}.dark .num{background:#16130f;color:var(--ink)}
.fine{margin-top:16px;color:var(--muted);font-size:13px;text-align:center}
/* add bar (once there are videos) */
#addbar{display:flex;align-items:center;gap:12px;border:1px dashed #5a5245;border-radius:14px;padding:10px 14px;color:var(--muted);cursor:pointer;margin-bottom:6px}
#addbar:hover{border-color:var(--gold);color:var(--ink)}#addbar b{color:var(--ink)}
/* dragging a file over the window */
#veil{position:fixed;inset:0;z-index:20;display:none;place-items:center;background:rgba(15,14,12,.86);border:4px dashed var(--gold);font-size:28px;font-weight:800;pointer-events:none}
body.dragging #veil{display:grid}
/* progress bars */
.bar{height:8px;border-radius:9px;background:#2d2922;overflow:hidden;margin-top:10px}.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--red),var(--gold),var(--cyan));width:0;transition:width .3s}
.bar.ind i{width:35%;animation:ind 1.3s infinite ease-in-out}@keyframes ind{0%{margin-left:-35%}100%{margin-left:100%}}
/* sections and cards */
section{margin-top:26px}h2{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:0 0 10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:12px}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.grow{flex:1;min-width:180px}
.name{font-weight:700;font-size:16px;word-break:break-word}.sub{color:var(--muted);font-size:13px}
.file{display:grid;grid-template-columns:210px 1fr;gap:16px}
@media(max-width:760px){.file{grid-template-columns:1fr}}
.thumb{position:relative;aspect-ratio:16/9;border-radius:10px;overflow:hidden;background:linear-gradient(135deg,#3a1512,#0e2a33);display:grid;place-items:center;align-self:start}
.thumb .ph{font-weight:900;font-size:26px;letter-spacing:.1em;color:#fff;opacity:.55;text-shadow:-2px 0 var(--red),2px 0 var(--cyan)}
.thumb img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:none}.thumb.has img{display:block}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.tag{font-size:12px;padding:2px 9px;border-radius:20px;background:var(--panel2);border:1px solid var(--line);color:#cfc5b2;white-space:nowrap}
.tag.warn{background:#3b1d14;border-color:#6b3322;color:var(--bad);white-space:normal}
.lbl{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:14px 0 6px}
.pills{display:flex;flex-wrap:wrap;gap:6px}
.pills label{border:1px solid var(--line);border-radius:20px;padding:6px 13px;cursor:pointer;background:var(--panel2);font-size:14px;font-weight:600;color:#cfc5b2}
.pills label:hover{border-color:#5a5245}
.pills input{position:absolute;opacity:0;pointer-events:none}.pills label:has(input:checked){border-color:var(--gold);background:var(--gold);color:#16130f}
.pills a.cal{border:1px dashed #5a5245;border-radius:20px;padding:6px 13px;font-size:14px;font-weight:600;color:var(--muted);text-decoration:none}
.pills a.cal:hover{border-color:var(--gold);color:var(--ink)}
.actions{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:14px}
@media(max-width:560px){.actions{grid-template-columns:1fr}}
.act{display:flex;flex-direction:column;gap:5px}.act button{width:100%;display:flex;align-items:center;justify-content:center;gap:8px}
.act small{color:var(--muted);font-size:12px;min-height:18px}
details{margin:12px 0 0}summary{cursor:pointer;color:var(--muted);font-size:14px}summary:hover{color:var(--ink)}
.opts{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-top:10px}
.opts label{font-size:13px;color:var(--muted)}.opts input,.opts select{display:block;width:100%;margin-top:3px;padding:7px 9px;border:1px solid var(--line);border-radius:8px;font:inherit;background:#0f0e0c;color:var(--ink)}
.pill{font-size:12px;font-weight:700;padding:3px 10px;border-radius:20px;background:var(--panel2);color:var(--muted);white-space:nowrap}
.pill.running,.pill.starting{background:var(--gold);color:#16130f}.pill.done{background:#173524;color:var(--ok)}.pill.error{background:#3b1d14;color:var(--bad)}
pre{background:#0a0908;color:#d9d0be;border:1px solid var(--line);border-radius:10px;padding:10px;font-size:12px;max-height:160px;overflow:auto;white-space:pre-wrap;margin:10px 0 0}
#setup{display:none}#setup.running,#setup.error{display:block}#setup.error{border-color:#6b3322}
.empty{color:var(--muted);font-size:14px}.err{color:var(--bad);font-size:14px;margin-top:8px}.err:empty{display:none}
.note{font-size:13px;color:var(--ok);margin-top:6px}.last{font-size:12px;color:var(--muted);margin-top:6px;font-family:ui-monospace,Consolas,monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
footer{margin:34px 0 0;color:var(--muted);font-size:13px;line-height:1.7}
#strip .th em{font-style:normal;color:var(--gold);margin-left:4px}
body.boot main{visibility:hidden}#setup.error .bar{display:none}
/* tuner */
#tuner{position:fixed;inset:0;background:#0b0a09;color:#eee6d4;display:none;z-index:10;overflow:auto}
#tuner.on{display:block}
#tuner .top{display:flex;gap:12px;align-items:center;padding:12px 18px;border-bottom:1px solid #2b2722;flex-wrap:wrap}
#tuner .top b{font-size:17px}#tuner .top .sub{color:#a99f8c}
#tuner .body{display:grid;grid-template-columns:1fr 300px;gap:18px;padding:18px}
@media(max-width:900px){#tuner .body{grid-template-columns:1fr}}
#stage{position:relative;background:#000;border-radius:10px;display:flex;align-items:center;justify-content:center;min-height:300px}
#view{max-width:100%;max-height:72vh;display:block}
#stage .msg{position:absolute;color:#a99f8c;text-align:center;padding:20px}
#stage #tfx{display:none;position:absolute;top:18px;right:18px;z-index:2;background:rgba(15,14,12,.82);color:#f3ecdc;border:1px solid rgba(243,236,220,.35);border-radius:999px;padding:9px 16px;font-size:14px;cursor:pointer}
#stage:fullscreen #tfx{display:block;animation:tfxfade .8s 4s forwards}
#stage:fullscreen #tfx:hover,#stage:fullscreen #tfx:focus-visible{animation:none;opacity:1}
@keyframes tfxfade{to{opacity:.3}}
.panel{background:#171512;border:1px solid #2b2722;border-radius:12px;padding:14px}
.panel h3{margin:0 0 8px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#a99f8c}
.slider{margin:12px 0}.slider label{display:flex;justify-content:space-between;font-size:14px}
.slider output{font-variant-numeric:tabular-nums;color:var(--gold);font-weight:700}
.slider input{width:100%;accent-color:var(--gold)}
.slider small{color:#8f8676;font-size:12px}
.seg{display:flex;border:1px solid #3a352e;border-radius:9px;overflow:hidden;margin:8px 0}
.seg button{flex:1;border:0;border-radius:0;background:#1f1c18;color:#cfc5b2;padding:7px 4px;font-size:13px}
.seg button.on{background:var(--gold);color:#111}
#tuner button{border-color:#3a352e;background:#1f1c18;color:#eee6d4}
#tuner button.go,#tuner .seg button.on{background:var(--gold);color:#111;border-color:var(--gold)}
#strip{display:flex;gap:8px;overflow-x:auto;padding:0 18px 18px}
#strip .th{flex:0 0 auto;width:150px;cursor:pointer;border:2px solid transparent;border-radius:8px;overflow:hidden;background:#171512}
#strip .th.on{border-color:var(--gold)}#strip .th img{width:100%;display:block;aspect-ratio:16/9;object-fit:cover}
#strip .th span{display:block;font-size:12px;padding:3px 6px;color:#a99f8c}
#strip .th.wait{display:flex;align-items:center;justify-content:center;height:100px;color:#6d655a;font-size:12px}
.hint{font-size:12px;color:#8f8676;margin-top:8px;line-height:1.45}
#tuner select{width:100%;margin:8px 0;padding:8px 9px;border-radius:9px;border:1px solid #3a352e;background:#1f1c18;color:#eee6d4;font:inherit}
#tuner input[type=text]{width:100%;padding:7px 9px;border-radius:8px;border:1px solid #3a352e;background:#0f0e0c;color:#eee6d4;font:inherit}
</style></head><body class="boot">
<div class="bar-top"><span class="brand">POP 3D</span><span class="tag-line grow">Turn any video into 3D, on this computer</span>
<span class="chip" id="chip"><i></i><span></span></span><button class="ghost" id="open" title="">Open output folder</button></div>
<div id="veil">Drop to add your videos</div>
<main>
<div id="hero">
  <div class="dropzone choose" tabindex="0" role="button" aria-label="Choose videos to convert">
    <svg class="glasses" viewBox="0 0 132 54" aria-hidden="true"><path d="M4 12h124v6l-6 2v18a10 10 0 0 1-10 10H82a12 12 0 0 1-11-8l-3-9h-4l-3 9a12 12 0 0 1-11 8H20a10 10 0 0 1-10-10V20l-6-2z" fill="#f3ecdc"/><rect x="17" y="18" width="38" height="24" rx="6" fill="#ff4d3d"/><rect x="77" y="18" width="38" height="24" rx="6" fill="#19d3ff"/></svg>
    <h1>Drop a video. Get it in <b>3D.</b></h1>
    <p>Home movies, films, phone clips. Tune the depth live with your glasses on, then convert. Everything stays on this computer.</p>
    <button class="go" tabindex="-1">Choose videos</button>
    <small>or drop them anywhere in this window · mp4, mkv, mov, avi, webm…</small>
  </div>
  <div class="how">
    <div><b><i class="num">1</i>Tune</b><span>Put your glasses on and move three sliders until it looks right. The picture updates instantly.</span></div>
    <div><b><i class="num">2</i>Preview</b><span>Render a short clip with sound and check it on the real screen.</span></div>
    <div><b><i class="num">3</i>Convert</b><span>Render the whole video. Your original sound is kept, untouched.</span></div>
  </div>
  <div class="fine" id="firstrun">The first video sets up the 3D converter: a one-time download of 1 to 3 GB.</div>
</div>
<div id="addbar" class="choose" tabindex="0" role="button" aria-label="Add more videos"><i class="num">+</i><span><b>Add videos</b> · drop them anywhere in this window, or click to choose</span></div>
<input id="pick" type="file" accept="video/*,.mkv,.m2ts,.ts" multiple hidden>
<div id="uploads"></div>
<div id="setup" class="card"><div class="name">Setting up the 3D converter</div><div class="sub" id="setupmsg"></div><div class="bar ind"><i></i></div><div class="last" id="setupdetail"></div></div>
<section id="lib"><h2>Your videos</h2><div id="files"></div></section>
<section id="jobsec"><h2>Activity</h2><div id="jobs"></div></section>
<footer><div id="outdir"></div>
<div><span id="rel">Pop 3D</span> is free and open source. The 3D conversion is <a href="https://github.com/thesarthakkumar/make-it-3d" target="_blank" rel="noopener">make-it-3d</a> by Sarthak Kumar (MIT), with depth from Video Depth Anything. <button class="link" id="shortcut" hidden>Add Pop 3D to the Start menu</button></div></footer>
</main>

<div id="tuner" role="dialog" aria-label="3D tuner">
  <div class="top"><b>Tune the 3D</b><span class="sub grow" id="tname"></span>
    <button id="tfull">Full screen</button><button class="go" id="tuse">Done</button></div>
  <div class="body">
    <div>
      <div id="stage"><canvas id="view"></canvas><div class="msg" id="tmsg"></div><button id="tfx" title="Leave full screen">Exit full screen &middot; Esc</button></div>
      <div class="hint" id="thint"></div>
    </div>
    <div class="panel">
      <h3>Glasses</h3>
      <select id="gsel" aria-label="Glasses"></select>
      <button id="tcal" style="width:100%;margin-bottom:8px">Calibrate new glasses</button>
      <div class="seg" id="mode"><button data-m="ana" class="on">3D glasses</button><button data-m="depth">Depth</button><button data-m="orig">Original</button></div>
      <h3 style="margin-top:16px">These settings apply to</h3>
      <div class="seg" id="scope"><button data-s="all" class="on">Whole video</button><button data-s="scene">This scene only</button></div>
      <div class="hint" id="sceneinfo" style="margin-top:0"></div>
      <div class="slider"><label>3D strength <output id="o-strength"></output></label><input id="strength" type="range" min="0.5" max="5" step="0.1"><small>Eye separation, % of width. Lower on a big screen.</small></div>
      <div class="slider"><label>Pop-out <output id="o-pop"></output></label><input id="pop" type="range" min="0" max="0.8" step="0.05"><small>0 = everything behind the screen, higher = more in front.</small></div>
      <div class="slider"><label>Edge smoothing <output id="o-edge"></output></label><input id="edge" type="range" min="0" max="6" step="1"><small>Hides halos round people. 0 = sharpest.</small></div>
      <label style="display:flex;gap:8px;align-items:center;font-size:14px;margin:6px 0 10px"><input type="checkbox" id="swap"> Swap eyes (whole video)</label>
      <div class="row"><button id="treset">Reset to preset</button></div>
      <h3 style="margin-top:20px">Frames</h3>
      <div class="row"><button id="tmore">Add 8 more frames</button></div>
      <div style="margin-top:10px"><input type="text" id="tat" placeholder="Add a frame at… e.g. 01:12:30"></div>
      <div class="hint" id="tsummary"></div>
      <div class="err" id="terr"></div>
    </div>
  </div>
  <div id="strip"></div>
</div>

<script>
const $=s=>document.querySelector(s), esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const PRESETS=[["glasses","Red-cyan glasses","Red lens on the left eye"],["glasses_gm","Green-magenta glasses","Truer colour · green lens on the left eye"],["projector","3D projector","Half SBS 1080p, gentler"],["tv","3D TV","Half SBS 1080p"],["vr","VR headset","Full side-by-side"]];
const PRESET_VALS={glasses:{strength:2,pop:.3},glasses_gm:{strength:2,pop:.3},vr:{strength:2,pop:.3},tv:{strength:2,pop:.3},projector:{strength:1.5,pop:.2}};
const MP4_AUDIO=["aac","ac3","eac3","mp3","alac"];
/* Glasses profiles come from the server (state.profiles, built-ins first). On the page a glasses choice is one
   string: "glasses" and "glasses_gm" for the two built-in pairs, "glasses:<id>" for a saved profile. */
const GL=()=>state.profiles||[];
const glassVal=p=>p.id=="red-cyan"?"glasses":p.id=="green-magenta"?"glasses_gm":"glasses:"+p.id;
const glassOf=v=>GL().find(p=>glassVal(p)==v);
const psplit=v=>{v=v||"glasses";return v.startsWith("glasses:")?{preset:"glasses",profile:v.slice(8)}:{preset:v}};
const pvals=v=>PRESET_VALS[v]||PRESET_VALS.glasses;
const watchWith=()=>[...GL().map(p=>[glassVal(p),p.name,p.builtin?(PRESETS.find(x=>x[0]==glassVal(p))||[])[2]:`${p.lens.L} lens on the left eye, ${p.lens.R} on the right`+(p.screen?" · "+p.screen:"")]),...PRESETS.slice(2)];
const radio=(fid,v)=>[...document.querySelectorAll(`#f-${fid} input[name="p-${fid}"]`)].find(r=>r.value==v);
let state={files:[],jobs:[]}, forms={};
const mb=n=>n>1e9?(n/1e9).toFixed(2)+" GB":(n/1e6).toFixed(1)+" MB";
const hms=t=>{t=Math.round(t);const h=Math.floor(t/3600),m=Math.floor(t%3600/60),s=t%60;return (h?h+":"+String(m).padStart(2,"0"):m)+":"+String(s).padStart(2,"0")};
function parseT(v){v=String(v).trim();if(!v)return NaN;return v.split(":").reverse().reduce((a,p,i)=>a+parseFloat(p)*60**i,0)}

/* ---------- adding videos ---------- */
function upload(file){
  const box=document.createElement("div");box.className="card";
  box.innerHTML=`<div class="name">${esc(file.name)}</div><div class="sub">Adding… ${mb(file.size)}</div><div class="bar"><i></i></div>`;
  $("#uploads").append(box);document.body.classList.remove("nofiles");
  const x=new XMLHttpRequest();x.open("PUT","/api/upload?name="+encodeURIComponent(file.name));
  x.upload.onprogress=e=>{if(e.lengthComputable)box.querySelector("i").style.width=(100*e.loaded/e.total)+"%"};
  x.onload=()=>{if(x.status==200){box.remove();refresh()}else{box.querySelector(".sub").outerHTML=`<div class="err">${esc((JSON.parse(x.responseText||"{}").error)||"Couldn't add that file")}</div>`;setTimeout(()=>{box.remove();refresh()},6000)}};
  x.onerror=()=>{box.querySelector(".sub").textContent="Couldn't add that file. Is Pop 3D still running?"};
  x.send(file);
}
// In the desktop app the system's own file dialog adds videos by path (no copy); in a browser the files are uploaded.
function choose(){if(state.app)fetch("/api/pick",{method:"POST"}).then(refresh).catch(()=>{});else $("#pick").click()}
document.querySelectorAll(".choose").forEach(el=>{el.onclick=choose;el.onkeydown=e=>{if(e.key=="Enter"||e.key==" "){e.preventDefault();choose()}}});
$("#pick").onchange=e=>{[...e.target.files].forEach(upload);e.target.value=""};
const hasFiles=e=>e.dataTransfer&&[...e.dataTransfer.types].includes("Files");
let dragN=0;
window.addEventListener("dragenter",e=>{if(!hasFiles(e))return;e.preventDefault();dragN++;document.body.classList.add("dragging")});
window.addEventListener("dragleave",e=>{if(!hasFiles(e))return;if(--dragN<=0){dragN=0;document.body.classList.remove("dragging")}});
window.addEventListener("dragover",e=>{if(hasFiles(e))e.preventDefault()});
window.addEventListener("drop",e=>{if(!hasFiles(e))return;e.preventDefault();dragN=0;document.body.classList.remove("dragging");
  if(state.app)setTimeout(refresh,700);else [...e.dataTransfer.files].forEach(upload)});  // the app adds dropped files itself, by path
$("#open").onclick=()=>fetch("/api/open-folder",{method:"POST"});
$("#shortcut").onclick=async()=>{const r=await fetch("/api/shortcut",{method:"POST"});const j=await r.json().catch(()=>({}));$("#shortcut").textContent=j.result||"Couldn't add it"};

/* ---------- video cards ---------- */
function readForm(id){const c=document.getElementById("f-"+id);if(!c)return null;const g=n=>c.querySelector(`[name="${n}"]`);
  return{preset:(c.querySelector('input[name="p-'+id+'"]:checked')||{}).value,start:g("start").value,duration:g("duration").value,strength:g("strength").value,pop:g("pop").value,edge:g("edge").value,model:g("model").value,audio:g("audio").value,swap:g("swap").checked,open:c.querySelector("details.opt").open}}
async function go(id,preview){
  const f=readForm(id);const r=await fetch("/api/jobs",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({file:id,...f,...psplit(f.preset),preview,scenes:scenesFor(id)})});
  const j=await r.json();const c=document.getElementById("f-"+id);c.querySelector(".err").textContent=r.ok?"":j.error;await refresh();
  if(r.ok)$("#jobsec").scrollIntoView({behavior:"smooth",block:"nearest"});
}
async function post(u){const r=await fetch(u,{method:"POST"});const j=await r.json().catch(()=>({}));if(j.error||j.note)alert(j.error||j.note);if(j.then=="reveal")await fetch(u.replace(/play$/,"reveal"),{method:"POST"});refresh()}
const CH={1:"mono",2:"stereo",6:"5.1",8:"7.1"};
const audioName=x=>(["dts","truehd","eac3"].includes(x.codec)&&x.profile?x.profile:x.codec.toUpperCase())+" "+(CH[x.channels]||x.channels+"ch")+(x.lang&&x.lang!="und"?" ("+x.lang+")":"");
function chips(f){const i=f.info||{},v=i.video,a=i.audio||[],out=[];
  if(v){out.push(v.width+"×"+v.height);if(v.fps)out.push((+v.fps.toFixed(2))+" fps")}
  if(i.duration)out.push(hms(i.duration));if(v)out.push(v.codec.toUpperCase());
  a.forEach(x=>out.push(audioName(x)));if(!a.length)out.push("no sound");
  if(i.subs)out.push(i.subs+" subtitle track"+(i.subs>1?"s":""));
  out.push(mb(f.size));
  let h=out.map(t=>`<span class="tag">${esc(t)}</span>`).join("");
  if(a.some(x=>!MP4_AUDIO.includes(x.codec)))h+='<span class="tag" title="MP4 can\'t hold this audio without re-encoding it, so the 3D video is saved as MKV with the sound untouched">saves as MKV</span>';
  if(v&&v.hdr)h+='<span class="tag warn">HDR source: colours may look washed out</span>';
  if(v&&v.vfr)h+='<span class="tag warn">Variable frame rate: sound may drift on long videos</span>';
  return h}
function renderFiles(){
  document.querySelectorAll("#files .card").forEach(c=>forms[c.id.slice(2)]=readForm(c.id.slice(2)));
  const el=$("#files"),opts=watchWith(),ng=GL().length;
  el.innerHTML=state.files.map(f=>{const v=forms[f.id]||{preset:"glasses",start:"",duration:"20",strength:"",pop:"",edge:"",model:"vda",audio:"original",swap:false,open:false};
  if(!opts.some(o=>o[0]==v.preset))v.preset="glasses";  // glasses that have since been deleted
  return `<div class="card file" id="f-${f.id}"><div class="thumb"><span class="ph">3D</span><img alt=""></div><div>
  <div class="row" style="align-items:flex-start"><div class="grow"><div class="name">${esc(f.name)}</div><div class="chips">${chips(f)}</div></div><button class="x" title="Remove from this list" aria-label="Remove ${esc(f.name)}" onclick="post('/api/files/${f.id}/remove')">✕</button></div>
  <div class="lbl">Watch it with</div>
  <div class="pills">${opts.map(([k,t,s],i)=>`<label title="${esc(s)}"><input type="radio" name="p-${f.id}" value="${esc(k)}" ${v.preset==k?"checked":""}>${esc(t)}</label>`+(i==ng-1?`<a class="cal" href="/calibrate?file=${f.id}" title="Tune Pop 3D to your own glasses and screen" onclick="try{sessionStorage.removeItem('pop3d.calib')}catch(e){}">+ Calibrate new glasses</a>`:"")).join("")}</div>
  <div class="actions"><div class="act"><button class="go" onclick="openTuner('${f.id}')"><i class="num">1</i>Tune the 3D</button><small id="fs-${f.id}">${sampleStatus(f.id)}</small></div>
  <div class="act"><button onclick="go('${f.id}',true)"><i class="num">2</i>Preview a clip</button><small>optional, a short clip with sound</small></div>
  <div class="act"><button class="dark" onclick="go('${f.id}',false)"><i class="num">3</i>Convert whole video</button><small id="ft-${f.id}">${tunedLine(v,f.id)}</small></div></div>
  <details class="opt" ${v.open?"open":""}><summary>More options</summary><div class="opts">
  <label>Start at (preview or full)<input name="start" placeholder="e.g. 00:10:00" value="${esc(v.start)}"></label>
  <label>Preview length (sec)<input name="duration" type="number" min="2" max="300" value="${esc(v.duration)}"></label>
  <label>3D strength (blank = preset)<input name="strength" type="number" step="0.1" min="0.2" max="6" placeholder="2.0" value="${esc(v.strength)}"></label>
  <label>Pop-out (blank = preset)<input name="pop" type="number" step="0.05" min="0" max="1" placeholder="0.3" value="${esc(v.pop)}"></label>
  <label>Edge smoothing (blank = 2)<input name="edge" type="number" step="1" min="0" max="8" placeholder="2" value="${esc(v.edge)}"></label>
  <label>Depth model<select name="model"><option value="vda" ${v.model=="vda"?"selected":""}>Steady (default)</option><option value="fast" ${v.model=="fast"?"selected":""}>Fast (~3x, more shimmer)</option></select></label>
  <label>Audio<select name="audio"><option value="original" ${v.audio!="aac"?"selected":""}>Original, untouched (keeps surround)</option><option value="aac" ${v.audio=="aac"?"selected":""}>AAC stereo-safe (plays anywhere)</option></select></label>
  <label style="display:flex;gap:8px;align-items:center;margin-top:22px"><input name="swap" type="checkbox" style="width:auto;display:inline" ${v.swap?"checked":""}> Swap eyes</label>
  </div></details><div class="err"></div></div></div>`}).join("");
}
function sampleJob(fid){return [...state.jobs].reverse().find(j=>j.kind=="sample"&&j.file==fid&&!["error","cancelled"].includes(j.status))}
function sampleStatus(fid){const j=sampleJob(fid);if(!j)return (state.files.find(f=>f.id==fid)||{}).sampled?"frames ready (saved from last time)":"picks frames from across the video";
  if(j.status=="done")return "frames ready";if(j.status=="running")return `preparing frames… ${Math.round((j.progress||0)*100)}%`;
  return state.setup.status!="ready"?"preparing (first run sets up the converter)":"queued"}
function tunedLine(v,fid){const n=fid&&TUNE[fid]?Object.keys(TUNE[fid].scenes).length:0;
  const base=v&&(v.strength||v.pop||v.edge||v.swap)?`your settings: ${v.strength||"preset"} strength, ${v.pop||"preset"} pop`:"preset settings";
  return "uses "+base+(n?` + ${n} tuned scene${n>1?"s":""}`:"")}

/* ---------- activity ---------- */
function etaLine(j,now){let o=j.stage?" · "+esc(j.stage):"";if(j.fps)o+=" · "+esc(j.fps)+" fps";
  if(j.progress>0.02&&j.started){const el=now-j.started;o+=" · about "+dur(el*(1-j.progress)/j.progress)+" left"}return o}
function dur(s){s=Math.round(s);if(s<60)return s+"s";if(s<3600)return Math.floor(s/60)+"m "+(s%60)+"s";return Math.floor(s/3600)+"h "+Math.floor(s%3600/60)+"m"}
const STATUS={queued:"Waiting",starting:"Starting",running:"Converting",done:"Done",error:"Failed",cancelled:"Cancelled"};
function renderJobs(){
  const jobs=state.jobs.filter(j=>j.kind!="sample");
  $("#jobsec").style.display=jobs.length?"":"none";
  const now=Date.now()/1000;
  $("#jobs").innerHTML=[...jobs].reverse().map(j=>{const live=["queued","starting","running"].includes(j.status);
  const t=j.started?dur((j.ended||now)-j.started):"";
  const pct=j.status=="running"&&j.progress!=null?" "+Math.round(j.progress*100)+"%":"";
  const bar=live?`<div class="bar ${j.progress==null&&j.status!="queued"?"ind":""}"><i style="width:${(j.progress||0)*100}%"></i></div>`:"";
  return `<div class="card"><div class="row"><div class="grow"><div class="name">${esc(j.output)}</div>
  <div class="sub">${esc(j.name)} · ${esc(j.profile_name||(PRESETS.find(x=>x[0]==j.preset)||[0,j.preset])[1])}${j.preview?" · preview":""}${j.model=="fast"?" · fast":""} · ${j.audio=="aac"?"AAC audio":"original audio"}${j.sections>1?" · "+j.sections+" sections ("+j.tuned_scenes+" tuned)":""}${t?" · "+t:""}${live?etaLine(j,now):""}</div></div>
  <span class="pill ${j.status}">${STATUS[j.status]||j.status}${pct}</span>
  ${live?`<button class="link" onclick="post('/api/jobs/${j.id}/cancel')">Cancel</button>`:""}
  ${j.status=="done"?`<button class="go" onclick="post('/api/jobs/${j.id}/play')">Play</button><button onclick="post('/api/jobs/${j.id}/reveal')">Show in folder</button>`:""}</div>${bar}
  ${j.status=="done"&&j.note?`<div class="note">${esc(j.note)}</div>`:""}
  ${live&&j.log.length?`<div class="last">${esc(j.log[j.log.length-1])}</div>`:""}
  ${j.status=="error"&&j.log.length?`<pre>${esc(j.log.slice(-12).join("\n"))}</pre>`:""}</div>`}).join("");
}
const CHIP={pending:"Sets up with your first video",running:"Setting up…",ready:"Ready",error:"Setup failed"};
function setChip(cls,text){$("#chip").className="chip "+cls;$("#chip span").textContent=text}
async function refresh(){
  try{state=await (await fetch("/api/state")).json()}catch(e){document.body.classList.remove("boot");setChip("error","Not running");
    $("#setup").className="card error";$("#setupmsg").textContent="Can't reach Pop 3D. Start it again, then reload this page.";$("#setupdetail").textContent="";return}
  document.body.classList.remove("boot");
  const s=state.setup;setChip(s.status,CHIP[s.status]||s.status);
  $("#setup").className="card "+s.status;$("#setupmsg").textContent=s.message||"";
  $("#setupdetail").textContent=(s.detail||"")+(s.started?"  ·  "+dur(Date.now()/1000-s.started):"");
  $("#firstrun").style.display=s.status=="ready"?"none":"";
  $("#open").title=state.out_dir;$("#outdir").textContent="Finished videos are saved to "+state.out_dir;
  $("#shortcut").hidden=!state.can_shortcut;if(state.release)$("#rel").textContent="Pop 3D "+state.release;
  restoreTuning();
  if(location.hash.startsWith("#profile=")){location.replace("/calibrate"+location.hash);return}  // a shared glasses link
  const ids=state.files.map(f=>f.id).join()+"|"+GL().map(p=>p.id).join();if(ids!==renderFiles.last){renderFiles.last=ids;renderFiles();if($("#tuner").classList.contains("on"))showGlasses()}
  pickFromHash();
  document.body.classList.toggle("nofiles",!state.files.length&&!$("#uploads").children.length);
  renderJobs();
  for(const f of state.files){const e=document.getElementById("fs-"+f.id);if(e)e.textContent=sampleStatus(f.id);const t=document.getElementById("ft-"+f.id);if(t)t.textContent=tunedLine(readForm(f.id),f.id);
    const th=document.querySelector(`#f-${f.id} .thumb`),j=sampleJob(f.id);  // show a real frame once there is one
    if(th&&!th.dataset.asked&&(f.sampled||(j&&(j.status=="done"||j.progress>0)))){th.dataset.asked=1;const im=th.querySelector("img");
      im.onload=()=>th.classList.add("has");im.onerror=()=>{delete th.dataset.asked};im.src=`/api/files/${f.id}/thumb?t=${Date.now()}`}}
}
refresh();setInterval(refresh,1500);

/* ---------- stereo renderer (mirrors convert3d.py: dilation, z-ordered splat at 2x, background fill, Dubois) ---------- */
// Dubois least-squares matrices, same values the converter uses (rows = output R,G,B)
const COLOR_MATS={
  "red-cyan":[[[0.456,0.500,0.176],[-0.040,-0.038,-0.016],[-0.015,-0.021,-0.005]],
              [[-0.043,-0.088,-0.002],[0.378,0.734,-0.018],[-0.072,-0.113,1.226]]],
  "green-magenta":[[[-0.062,-0.158,-0.039],[0.284,0.668,0.143],[-0.015,-0.027,0.021]],
                   [[0.529,0.705,0.024],[-0.016,-0.015,-0.065],[0.009,0.075,0.937]]]};
const LIN=new Float32Array(4097);for(let i=0;i<=4096;i++){const x=i/4096;LIN[i]=x<=0.04045?x/12.92:Math.pow((x+0.055)/1.055,2.4)}
const SRGB=new Uint8ClampedArray(4097);for(let i=0;i<=4096;i++){const x=i/4096;SRGB[i]=Math.round(255*(x<=0.0031308?x*12.92:1.055*Math.pow(x,1/2.4)-0.055))}
const lin=v=>LIN[(v<0?0:v>1?1:v)*4096|0], srgb=v=>SRGB[(v<0?0:v>1?1:v)*4096|0];

function maxFilter(src,W,H,r){ if(r<=0)return src; const tmp=new Float32Array(W*H), out=new Float32Array(W*H);
  for(let y=0;y<H;y++){const o=y*W;for(let x=0;x<W;x++){let m=0;const a=Math.max(0,x-r),b=Math.min(W-1,x+r);for(let k=a;k<=b;k++){const v=src[o+k];if(v>m)m=v}tmp[o+x]=m}}
  for(let x=0;x<W;x++){for(let y=0;y<H;y++){let m=0;const a=Math.max(0,y-r),b=Math.min(H-1,y+r);for(let k=a;k<=b;k++){const v=tmp[k*W+x];if(v>m)m=v}out[y*W+x]=m}}
  return out}
function eyeView(S,disp,bg,sign,out){ // out: Float32Array 3*W*H (planar)
  const {W,H,r,g,b}=S, W2=W*2, N=W*H;
  const zb=new Float32Array(W2), cr=new Float32Array(W2), cg=new Float32Array(W2), cb=new Float32Array(W2);
  for(let y=0;y<H;y++){const o=y*W;
    zb.fill(-1e9);
    for(let x2=0;x2<W2;x2++){ // bilinear upsample (align_corners=False) of colour and disparity
      let sx=(x2+0.5)/2-0.5; if(sx<0)sx=0; let x0=sx|0; if(x0>W-1)x0=W-1; const x1=x0<W-1?x0+1:x0, f=sx-x0;
      const i0=o+x0,i1=o+x1, d=disp[i0]+(disp[i1]-disp[i0])*f;
      const tx=Math.round(x2+sign*d); if(tx<0||tx>=W2)continue;
      if(d>=zb[tx]-1e-4){ if(d>zb[tx])zb[tx]=d;
        cr[tx]=r[i0]+(r[i1]-r[i0])*f; cg[tx]=g[i0]+(g[i1]-g[i0])*f; cb[tx]=b[i0]+(b[i1]-b[i0])*f; }
    }
    for(let x=0;x<W;x++){const a=2*x,c=a+1, ha=zb[a]<=-1e8, hc=zb[c]<=-1e8, holes=(ha+hc)/2;
      let R=((ha?0:cr[a])+(hc?0:cr[c]))/2, G=((ha?0:cg[a])+(hc?0:cg[c]))/2, B=((ha?0:cb[a])+(hc?0:cb[c]))/2;
      if(holes>0){ // fill from the background side with a backward warp
        let px=x-sign*bg[o+x]*(W-1)/(2*W); if(px<0)px=0; if(px>W-1)px=W-1; const p0=px|0, p1=p0<W-1?p0+1:p0, f=px-p0, j0=o+p0, j1=o+p1;
        const fr=r[j0]+(r[j1]-r[j0])*f, fg=g[j0]+(g[j1]-g[j0])*f, fb=b[j0]+(b[j1]-b[j0])*f;
        if(holes>0.99){R=fr;G=fg;B=fb}else{R+=fr*holes;G+=fg*holes;B+=fb*holes}
      }
      const i=o+x; out[i]=R; out[N+i]=G; out[2*N+i]=B;
    }
  }
}
function stereoViews(S,p){ // the left-eye and right-eye pictures, each a Float32Array 3*W*H (planar)
  const {W,H}=S, N=W*H;
  const edge=Math.round(p.edge*W/S.srcW);
  const d=maxFilter(S.depth,W,H,edge);
  const maxd=p.strength/100*W, disp=new Float32Array(N), bg=new Float32Array(N);
  for(let i=0;i<N;i++)disp[i]=maxd*(d[i]-p.pop);
  const bk=Math.max(3,(maxd|0)|1)>>1; // horizontal min filter = eroded disparity for hole fill
  for(let y=0;y<H;y++){const o=y*W;for(let x=0;x<W;x++){let m=1e9;const a=Math.max(0,x-bk),b=Math.min(W-1,x+bk);for(let k=a;k<=b;k++){const v=disp[o+k];if(v<m)m=v}bg[o+x]=m}}
  let L=new Float32Array(3*N), R=new Float32Array(3*N);
  eyeView(S,disp,bg,+1,L); eyeView(S,disp,bg,-1,R);
  if(p.swap)[L,R]=[R,L];
  return [L,R];
}
function renderStereo(S,p,img){ // p.mats = [ML,MR] of a glasses profile, or p.colors = a built-in pair
  const [DL,DR]=p.mats||COLOR_MATS[p.colors||"red-cyan"];
  const N=S.W*S.H, [L,R]=stereoViews(S,p);
  const o=img.data;
  for(let i=0;i<N;i++){
    const l0=lin(L[i]),l1=lin(L[N+i]),l2=lin(L[2*N+i]),r0=lin(R[i]),r1=lin(R[N+i]),r2=lin(R[2*N+i]);
    o[4*i]=srgb(DL[0][0]*l0+DL[0][1]*l1+DL[0][2]*l2+DR[0][0]*r0+DR[0][1]*r1+DR[0][2]*r2);
    o[4*i+1]=srgb(DL[1][0]*l0+DL[1][1]*l1+DL[1][2]*l2+DR[1][0]*r0+DR[1][1]*r1+DR[1][2]*r2);
    o[4*i+2]=srgb(DL[2][0]*l0+DL[2][1]*l1+DL[2][2]*l2+DR[2][0]*r0+DR[2][1]*r1+DR[2][2]*r2);
    o[4*i+3]=255;
  }
}

/* ---------- tuner ---------- */
function tunerMats(){const g=glassOf((readForm(T.file)||{}).preset||"glasses");return g?[g.ML,g.MR]:COLOR_MATS["red-cyan"]}
function showGlasses(){const pr=(readForm(T.file)||{}).preset||"glasses",g=glassOf(pr);
  $("#gsel").innerHTML=GL().map(p=>`<option value="${esc(glassVal(p))}">${esc(p.name)}</option>`).join("")+(g?"":`<option value="" disabled>${esc((PRESETS.find(x=>x[0]==pr)||[0,pr])[1])} (not glasses)</option>`);
  $("#gsel").value=g?pr:"";
  $("#thint").textContent=(pr=="glasses_gm"?"Put the green-magenta glasses on (green on the left eye).":pr=="glasses"?"Put the red-cyan glasses on (red on the left eye).":g?`Put your "${g.name}" glasses on (${g.lens.L} on the left eye).`:"Shown as red-cyan here so you can judge the depth; the file will be "+pr+" format.")+
    " Changes show instantly. ← → steps through frames. If depth looks inside-out, tick Swap eyes."}
const MAXW=1280;
const TUNE={};   // fid -> {base:{strength,pop,edge}, swap, scenes:{ms:{strength,pop,edge,start,end,time}}}
/* Tuning is saved on the server per video (f.tuning in /api/state) so it survives a reload or restart. */
const SEEN={}, SAVE={};
function restoreTuning(){for(const f of state.files){if(SEEN[f.id])continue;SEEN[f.id]=1;const t=f.tuning;if(!t)continue;const b=t.base;
  forms[f.id]={preset:t.profile?"glasses:"+t.profile:t.preset||"glasses",start:"",duration:"20",strength:b?String(b.strength):"",pop:b?String(b.pop):"",edge:b?String(b.edge):"",model:"vda",audio:"original",swap:!!t.swap,open:false};
  if(b)TUNE[f.id]={base:{strength:b.strength,pop:b.pop,edge:b.edge},swap:!!t.swap,scenes:t.scenes||{}}}}
function sendTune(fid,unloading){const f=readForm(fid);if(!f)return;const t=TUNE[fid];
  fetch(`/api/files/${fid}/tuning`,{method:"POST",keepalive:!!unloading,headers:{"Content-Type":"application/json"},
    body:JSON.stringify({...psplit(f.preset),swap:t?!!t.swap:!!f.swap,base:t?t.base:null,scenes:t?t.scenes:{}})}).catch(()=>{})}
function saveTune(fid){if(!fid)return;clearTimeout(SAVE[fid]);SAVE[fid]=setTimeout(()=>{delete SAVE[fid];sendTune(fid)},400)}
window.addEventListener("pagehide",()=>{for(const fid in SAVE){clearTimeout(SAVE[fid]);delete SAVE[fid];sendTune(fid,true)}});
// edits made on the card itself (glasses choice, the Options fields) count as tuning too
$("#files").addEventListener("change",e=>{const c=e.target.closest(".card"),n=e.target.name||"";if(!c||["start","duration","model","audio"].includes(n))return;
  const fid=c.id.slice(2),f=readForm(fid);
  if(["strength","pop","edge","swap"].includes(n)){if(!TUNE[fid]&&n!="swap")TUNE[fid]={base:presetBase(fid),swap:f.swap,scenes:{}};
    if(TUNE[fid]){TUNE[fid].base=presetBase(fid);TUNE[fid].swap=f.swap}}
  saveTune(fid)});
const T={file:null,samples:[],pending:[],cur:null,cache:{},mode:"ana",poll:null,status:""};
const sl=["strength","pop","edge"];
const tune=()=>TUNE[T.file];
function presetBase(fid){const f=readForm(fid)||{};const pv=pvals(f.preset);
  return{strength:f.strength!==""&&f.strength!=null?+f.strength:pv.strength,pop:f.pop!==""&&f.pop!=null?+f.pop:pv.pop,edge:f.edge!==""&&f.edge!=null?+f.edge:2}}
function sampleAt(ms){return T.samples.find(s=>s.ms==ms)}
function owner(ms){ // which tuned scene (if any) a frame falls in: its own first, else one whose span covers it
  const sc=tune().scenes; if(sc[ms])return ms; const s=sampleAt(ms); if(!s)return null;
  for(const k in sc){const x=sc[k];if(s.time>=x.start&&s.time<x.end)return +k} return null}
function cfgFor(ms){const o=owner(ms);const c=o!=null?tune().scenes[o]:tune().base;return{strength:c.strength,pop:c.pop,edge:c.edge,swap:tune().swap}}
function showVals(){$("#o-strength").textContent=(+$("#strength").value).toFixed(1)+"%";$("#o-pop").textContent=(+$("#pop").value).toFixed(2);$("#o-edge").textContent=$("#edge").value+" px"}
function loadSliders(){if(T.cur==null)return;const c=cfgFor(T.cur);for(const k of sl)$("#"+k).value=c[k];$("#swap").checked=!!tune().swap;showVals();showScope()}
function showScope(){
  const o=T.cur==null?null:owner(T.cur), s=sampleAt(T.cur);
  document.querySelectorAll("#scope button").forEach(b=>b.classList.toggle("on",(b.dataset.s=="scene")==(o!=null)));
  let t="";
  if(s&&s.scene){const [a,b]=s.scene;t=`This frame's scene: ${hms(a)} – ${hms(b)}`+(b-a<2?" (very short)":"")}
  if(o!=null&&o!=T.cur){t+=` · uses the settings tuned on the frame at ${hms(o/1000)}`}
  $("#sceneinfo").textContent=t;
  const n=Object.keys(tune().scenes).length;
  $("#tsummary").textContent=n?`${n} scene${n>1?"s have their":" has its"} own settings; everything else uses the whole-video settings.`:"Tune the whole video first, then pick a frame where it looks off and switch to \"This scene only\".";
  document.querySelectorAll("#strip .th").forEach(e=>{const ms=+e.dataset.ms;const ow=owner(ms);e.classList.toggle("on",ms==T.cur);
    const b=e.querySelector("em");if(b)b.textContent=ow==null?"":ow==ms?"scene tuned":"in tuned scene"});
}
function onSlider(){showVals();if(T.cur==null)return;const o=owner(T.cur);const tgt=o!=null?tune().scenes[o]:tune().base;
  for(const k of sl)tgt[k]=+$("#"+k).value;draw();syncCard()}
function openTuner(fid){
  T.file=fid;T.samples=[];T.pending=[];T.cur=null;const f=state.files.find(x=>x.id==fid);
  if(!TUNE[fid])TUNE[fid]={base:presetBase(fid),swap:!!(readForm(fid)||{}).swap,scenes:{}};
  $("#tname").textContent=f?f.name:"";$("#terr").textContent="";$("#strip").innerHTML="";
  $("#tuner").classList.add("on");document.body.style.overflow="hidden";showGlasses();
  msg("Finding frames and working out their depth…");
  const has=sampleJob(fid)||(f&&f.sampled);
  if(!has)requestSamples({count:8});
  clearInterval(T.poll);T.poll=setInterval(pollSamples,1200);pollSamples();
}
function closeTuner(){$("#tuner").classList.remove("on");document.body.style.overflow="";clearInterval(T.poll);if(document.fullscreenElement)document.exitFullscreen();syncCard()}
async function requestSamples(body){
  $("#terr").textContent="";
  const r=await fetch(`/api/files/${T.file}/samples`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({model:"vda",...body})});
  const j=await r.json();if(!r.ok){$("#terr").textContent=j.error;return}
  clearInterval(T.poll);T.poll=setInterval(pollSamples,1200);pollSamples();
}
function msg(t){$("#tmsg").textContent=t;$("#tmsg").style.display=t?"block":"none"}
async function pollSamples(){
  const fid=T.file;const r=await fetch(`/api/files/${fid}/frames`);if(!r.ok||fid!=T.file)return;const s=await r.json();
  const before=T.samples.length;T.samples=s.samples||[];T.status=s.status;
  const have=new Set(T.samples.map(x=>x.ms));
  const live=["queued","starting","running"].includes(s.status);
  T.pending=live?s.pending.filter(t=>!have.has(Math.round(t*1000))):[];
  const items=[...T.samples.map(x=>({ms:x.ms,t:x.time,ok:1})),...T.pending.map(t=>({ms:Math.round(t*1000),t,ok:0}))].sort((a,b)=>a.t-b.t);
  if(before!=T.samples.length||$("#strip").children.length!=items.length)
    $("#strip").innerHTML=items.map(x=>x.ok?`<div class="th" data-ms="${x.ms}" onclick="pick(${x.ms})"><img src="/api/files/${fid}/frames/${x.ms}.jpg" alt="Frame at ${hms(x.t)}"><span>${hms(x.t)} <em></em></span></div>`
      :`<div class="th wait" data-ms="${x.ms}">${hms(x.t)} · working…</div>`).join("");
  if(T.cur==null&&T.samples.length)pick(T.samples[0].ms);
  if(!T.samples.length)msg(s.status=="error"?"":(state.jobs.some(j=>j.kind=="render"&&j.status=="running")?"Waiting for the GPU (a render is running)…":state.setup.status!="ready"?"Running one-time setup first, this can take a while…":"Finding frames and working out their depth…"));
  if(s.status=="error")$("#terr").textContent="Couldn't sample frames: "+(s.log.slice(-1)[0]||"unknown error");
  if(!live)clearInterval(T.poll);
  showScope();
}
function loadImg(src){return new Promise((res,rej)=>{const i=new Image();i.onload=()=>res(i);i.onerror=rej;i.src=src})}
async function pick(ms){
  if(!sampleAt(ms))return;
  T.cur=ms;loadSliders();
  const key=T.file+":"+ms;
  if(!T.cache[key]){
    msg("Loading frame…");
    const [im,dm]=await Promise.all([loadImg(`/api/files/${T.file}/frames/${ms}.jpg`),loadImg(`/api/files/${T.file}/frames/${ms}_depth.png`)]);
    const s=Math.min(1,MAXW/im.width), W=Math.round(im.width*s), H=Math.round(im.height*s);
    const c=document.createElement("canvas");c.width=W;c.height=H;const x=c.getContext("2d",{willReadFrequently:true});
    x.drawImage(im,0,0,W,H);const a=x.getImageData(0,0,W,H).data;x.drawImage(dm,0,0,W,H);const dd=x.getImageData(0,0,W,H).data;
    const N=W*H,S={W,H,srcW:im.width,r:new Float32Array(N),g:new Float32Array(N),b:new Float32Array(N),depth:new Float32Array(N),orig:new ImageData(new Uint8ClampedArray(a),W,H),dimg:null};
    for(let i=0;i<N;i++){S.r[i]=a[4*i]/255;S.g[i]=a[4*i+1]/255;S.b[i]=a[4*i+2]/255;S.depth[i]=dd[4*i]/255}
    S.dimg=new ImageData(new Uint8ClampedArray(dd),W,H);
    T.cache[key]=S;
  }
  if(T.cur==ms){msg("");draw()}
}
let pending=false;
function draw(){if(pending)return;pending=true;requestAnimationFrame(()=>{pending=false;
  const S=T.cache[T.file+":"+T.cur];if(!S)return;const cv=$("#view");cv.width=S.W;cv.height=S.H;const ctx=cv.getContext("2d");
  if(T.mode=="orig")ctx.putImageData(S.orig,0,0);else if(T.mode=="depth")ctx.putImageData(S.dimg,0,0);
  else{const img=ctx.createImageData(S.W,S.H);renderStereo(S,{...cfgFor(T.cur),mats:tunerMats()},img);ctx.putImageData(img,0,0)}})}
function syncCard(){ // whole-video settings go into the card's options; scene settings ride along with the job
  const c=document.getElementById("f-"+T.file);if(!c||!tune())return;const b=tune().base;
  c.querySelector('[name=strength]').value=b.strength;c.querySelector('[name=pop]').value=b.pop;c.querySelector('[name=edge]').value=b.edge;c.querySelector('[name=swap]').checked=!!tune().swap;
  const t=document.getElementById("ft-"+T.file);if(t)t.textContent=tunedLine(readForm(T.file),T.file);
  saveTune(T.file);
}
function scenesFor(fid){const t=TUNE[fid];if(!t)return[];
  return Object.values(t.scenes).map(x=>({start:x.start,end:x.end,strength:x.strength,pop:x.pop,edge:x.edge}))}
for(const k of sl)$("#"+k).addEventListener("input",onSlider);
$("#swap").onchange=()=>{tune().swap=$("#swap").checked;draw();syncCard()};
$("#mode").onclick=e=>{const b=e.target.closest("button");if(!b)return;T.mode=b.dataset.m;document.querySelectorAll("#mode button").forEach(x=>x.classList.toggle("on",x==b));draw()};
$("#scope").onclick=e=>{const b=e.target.closest("button");if(!b||T.cur==null)return;const s=sampleAt(T.cur);const sc=tune().scenes;
  if(b.dataset.s=="scene"){const o=owner(T.cur);if(o!=null&&o==T.cur)return;
    const span=s.scene||[Math.max(0,s.time-5),s.time+5];const c=cfgFor(T.cur);
    sc[T.cur]={strength:c.strength,pop:c.pop,edge:c.edge,start:span[0],end:span[1],time:s.time}}
  else{const o=owner(T.cur);if(o!=null)delete sc[o]}
  loadSliders();draw();syncCard()};
$("#tuse").onclick=closeTuner;
$("#gsel").onchange=()=>{const r=radio(T.file,$("#gsel").value);if(r)r.checked=true;showGlasses();draw();saveTune(T.file)};
$("#tfx").onclick=()=>{if(document.fullscreenElement)document.exitFullscreen()};
// Calibrate new glasses: hand the frame on screen to the calibration page (one picture per eye) so its last step shows this video
$("#tcal").onclick=()=>{try{sessionStorage.removeItem("pop3d.calib");const S=T.cache[T.file+":"+T.cur];
    if(S){const url=V=>{const c=document.createElement("canvas");c.width=S.W;c.height=S.H;const x=c.getContext("2d"),im=x.createImageData(S.W,S.H),o=im.data,N=S.W*S.H;
        for(let i=0;i<N;i++){o[4*i]=V[i]*255+.5;o[4*i+1]=V[N+i]*255+.5;o[4*i+2]=V[2*N+i]*255+.5;o[4*i+3]=255}x.putImageData(im,0,0);return c.toDataURL("image/jpeg",.92)};
      const [L,R]=stereoViews(S,{...cfgFor(T.cur),swap:false});sessionStorage.setItem("pop3d.calib",JSON.stringify({L:url(L),R:url(R)}))}}catch(e){}
  location.href="/calibrate?file="+T.file};
// back from the calibration page: use the new glasses for the video it was opened from
function pickFromHash(){const m=location.hash.match(/^#glasses=([^&]+)&file=(\w+)$/);if(!m)return;
  const r=radio(m[2],glassVal({id:decodeURIComponent(m[1])}));if(!r)return;r.checked=true;history.replaceState(null,"",location.pathname);saveTune(m[2])}
$("#tfull").onclick=()=>{const s=$("#stage");document.fullscreenElement?document.exitFullscreen():s.requestFullscreen&&s.requestFullscreen()};
$("#treset").onclick=()=>{if(T.cur==null)return;const pv=pvals((readForm(T.file)||{}).preset);const o=owner(T.cur);
  const tgt=o!=null?tune().scenes[o]:tune().base;tgt.strength=pv.strength;tgt.pop=pv.pop;tgt.edge=2;loadSliders();draw();syncCard()};
$("#tmore").onclick=()=>requestSamples({count:8});
$("#tat").onkeydown=e=>{if(e.key!="Enter")return;const t=parseT(e.target.value);if(isNaN(t)){$("#terr").textContent="Type a time like 1:12:30.";return}
  e.target.value="";requestSamples({times:[t]})};
document.addEventListener("keydown",e=>{if(!$("#tuner").classList.contains("on")||e.target.tagName=="INPUT")return;
  const ns=T.samples.map(s=>s.ms),i=ns.indexOf(T.cur);
  if(e.key=="ArrowRight"&&i<ns.length-1)pick(ns[i+1]);if(e.key=="ArrowLeft"&&i>0)pick(ns[i-1]);if(e.key=="Escape"&&!document.fullscreenElement)closeTuner()});
</script></body></html>"""


class Server(ThreadingHTTPServer):
    # Windows lets a second program bind a port that is already in use when address reuse is on, so a new
    # copy would start "successfully" while the old one kept answering. Bind exclusively there.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a closed tab or window isn't worth a traceback
            super().handle_error(request, client_address)


def open_path(path, reveal=False):
    """Open a file or folder with the system's default program, or show a file in its folder.
    Returns a message for the user when no program can open the file; the caller shows the message and then
    reveals the file (revealing first would put Finder in front of the message)."""
    path = str(path)
    if os.name == "nt":
        if reveal:
            subprocess.Popen(["explorer", "/select,", path])
        else:
            os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        if reveal:
            subprocess.Popen(["open", "-R", path])
        else:
            # a Mac has no player for some formats (MKV): "open" then fails, and without this nothing happens
            try:
                failed = subprocess.run(["open", path], capture_output=True, timeout=15).returncode != 0
            except subprocess.TimeoutExpired:
                failed = False
            if failed:
                kind = Path(path).suffix.lstrip(".").upper() or "this kind of"
                return (f"No app on this Mac plays {kind} files, so Pop 3D will show the file in Finder instead. "
                        "A free player such as IINA or VLC will play it.")
    else:
        subprocess.Popen(["xdg-open", str(Path(path).parent) if reveal else path])


def bind(port):
    try:
        return Server(("127.0.0.1", port), Handler)
    except OSError:
        return None


def running_version(url):
    try:
        return json.loads(urllib.request.urlopen(url + "api/version", timeout=5).read()).get("version")
    except Exception:
        return None


def post_json(url, body):
    try:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def running_renders(url):
    """Names of videos an already-running copy is rendering ('' if none, or if it can't be asked)."""
    try:
        st = json.loads(urllib.request.urlopen(url + "api/state", timeout=5).read())
        names = [j.get("name", "?") for j in st.get("jobs", [])
                 if j.get("kind", "render") == "render" and j.get("status") in ("starting", "running")]
        return ", ".join(names)
    except Exception:
        return ""


def stop_old_copies(include_workers=False):
    """Stop other running Pop 3D servers (under this name or the earlier make3d_drop one) (and, if asked, their converter processes)."""
    pat = "make3d_drop|pop3d\\.py|pop3d_app" + ("|convert3d|make3d_run|make3d_sample|pop3d_run|pop3d_sample" if include_workers else "")
    me, parent = os.getpid(), os.getppid()  # spare ourselves and the py.exe launcher / shell that started us
    if os.name == "nt":
        ps = ("$n=0; Get-CimInstance Win32_Process -Filter \"Name like 'py%'\" | "
              f"? {{ $_.CommandLine -match '{pat}' -and $_.ProcessId -ne {me} -and $_.ProcessId -ne {parent} }} | "
              "% { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $n++ }; $n")
        p = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        try:
            return int((p.stdout.strip().splitlines() or ["0"])[-1])
        except ValueError:
            return 0
    p = subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True)
    pids = [int(x) for x in p.stdout.split() if int(x) not in (me, parent)]
    for pid in pids:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    return len(pids)


def parse_args(argv=None, extra=None):
    ap = argparse.ArgumentParser(description="Pop 3D: turn 2D videos into 3D on this computer.")
    ap.add_argument("videos", nargs="*", help="videos to add without copying them")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--out", default=str(default_out_dir()), help="where finished 3D files go")
    ap.add_argument("--no-browser", action="store_true")
    if extra:
        extra(ap)
    return ap.parse_args(argv)


def need_ffmpeg():
    if os.name == "nt" and not shutil.which("ffmpeg"):
        # just installed with winget: its folder is on PATH for new programs, but not yet for this one
        links = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links"
        if (links / "ffmpeg.exe").exists():
            os.environ["PATH"] = str(links) + os.pathsep + os.environ.get("PATH", "")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        hint = {"nt": "winget install Gyan.FFmpeg  (then start Pop 3D again)"}.get(os.name,
                "brew install ffmpeg" if sys.platform == "darwin" else "sudo apt install ffmpeg")
        sys.exit(f"ffmpeg isn't installed. Install it with:  {hint}")


def ask_in_terminal(question):
    return input(question + " [y/N] ").strip().lower() in ("y", "yes")


def start(a, ask=ask_in_terminal):
    """Get the server ready on a.port. Returns (server, state, url), or None when a copy that is already
    running took the videos instead. Replaces an older copy (asking first if it is rendering)."""
    need_ffmpeg()
    adopt_old_home()
    st = State(a.out)
    for v in a.videos:
        p = Path(v.strip('"'))
        if p.is_file():
            st.add_file(p.resolve())
        else:
            log(f"skipped (not a file): {v}")
    Handler.st = st
    url = f"http://127.0.0.1:{a.port}/"
    srv = bind(a.port)
    if srv is None:
        other = running_version(url)
        if other != VERSION:
            # an older copy is still running: ask it to step aside so the new page is what opens
            log(f"An older copy (version {other or '1'}) is running; replacing it ...")
            if post_json(url + "api/shutdown", {}) == 200:
                for _ in range(40):
                    time.sleep(0.25)
                    srv = bind(a.port)
                    if srv:
                        break
            if srv is None:
                # too old to step aside on request (or busy): stop it directly, asking first if it's rendering
                busy = running_renders(url)
                if busy and not ask(f"The older copy is still rendering {busy}. Stop that render and replace it?"):
                    sys.exit("Left the older copy running. Start Pop 3D again when its render is done.")
                n = stop_old_copies(include_workers=bool(busy))
                log(f"Stopped {n} old process(es).")
                for _ in range(40):
                    time.sleep(0.25)
                    srv = bind(a.port)
                    if srv:
                        break
            if srv is None:
                sys.exit(f"Port {a.port} is still in use by another program. Close it, or start with --port 8766.")
        else:
            log(f"Pop 3D is already running. Opening {url}")
            for f in st.files.values():  # hand dropped-on files to the running copy
                if post_json(url + "api/add-path", {"path": f["path"]}) != 200:
                    log(f"couldn't add {f['name']}")
            if post_json(url + "api/focus", {}) != 200:  # it has no window of its own: show its page
                webbrowser.open(url)
            return None
    for f in list(st.files.values()):  # only now that this copy is the one running: queue the tuner frames
        if not f["sampled"]:
            try:
                with st.lock:
                    st.jobs.append(build_sample_job(st, f["id"], {"count": 8}))
            except Exception as e:
                log(f"couldn't queue sample frames for {f['name']}: {e}")
    threading.Thread(target=worker, args=(st,), daemon=True).start()
    return srv, st, url


def stop(st):
    with st.lock:
        for j in st.jobs:
            if j.get("proc"):
                j["proc"].kill()


def main():
    a = parse_args()
    got = start(a)
    if not got:
        return
    srv, st, url = got
    log(f"Pop 3D running at {url}  (outputs: {st.out_dir})  Ctrl+C to stop.")
    if not a.no_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log("Stopping.")
        stop(st)


if __name__ == "__main__":
    main()
