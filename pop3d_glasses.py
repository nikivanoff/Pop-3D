#!/usr/bin/env python3
"""Glasses profiles for Pop 3D: the colour matrices for a pair of anaglyph glasses.

A profile says how to mix the left-eye and right-eye pictures into one anaglyph picture for one pair of
glasses on one screen:  anaglyph = ML . left + MR . right  (linear light, rows = output R,G,B).

This file holds, for Python, the one copy of
  - the solver that turns what the calibration page measured into ML / MR  (solve)
  - the two built-in profiles (Eric Dubois's red-cyan and green-magenta matrices, unchanged)
  - profile checking, the profiles.json store and the share code

The calibration page (calibrate.html) has the same solver in JavaScript; dev/solver_test.py checks that the
two agree. Standard library only: the server and the converter's Python both import this.

The solver follows Eric Dubois's least-squares projection, with the lens transmissions measured on the
user's own screen in place of laboratory spectra:

  C_eye = X . diag(t_eye)             what an eye sees (XYZ) of an anaglyph pixel; X is sRGB -> XYZ (D65)
  P     = inverse(C_L^T C_L + C_R^T C_R + lambda I)      lambda starts at 1e-3 and is raised (x4 a time)
                                      while any matrix entry is larger than 3
  ML    = P . C_L^T . X               MR = P . C_R^T . X
  rows of [ML MR] scaled to sum to 1  (white in both eyes gives white, as Dubois's matrices do);
                                      a row neither lens lets through is left at zero
  ghost   MR -= kL . (ML.1) y^T       cancels the right picture's leak into the left eye (y = luminance row)
          ML -= kR . (MR.1) y^T       and the other way round
  balance b > 0 dims the right eye's picture by (1 - b), b < 0 the left one by (1 + b)

A profile can also carry
  bright  0..1, a lift that makes up for the light the lenses take away: what reaches the eyes becomes
          clamp(ML.l + MR.r) ^ (1 / (1 + bright)) in linear light, before sRGB (pop3d_run.py, renderStereo)
  depth   {"strength", "pop"}: the 3D strength and pop-out the person chose for this screen, used as the
          starting point for videos rendered with these glasses
"""
import base64
import datetime
import json
import math
import re
import threading

X = [[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]  # linear sRGB -> XYZ, D65
LUMA = X[1]
LAMBDA = 1e-3   # keeps the inverse steady when neither lens passes a colour (red/green glasses and blue)
ENTRY_MAX = 3.0  # no matrix entry may be larger than this: lambda is raised until that holds
ROW_MIN = 0.02  # a channel whose row sums to less than this is treated as invisible through both lenses

LENSES = ("red", "green", "magenta", "cyan", "blue", "amber", "other")
# Typical transmissions (R, G, B) for each lens colour: only a starting guess for the calibration page.
LENS_T = {"red": [0.9, 0.05, 0.02], "green": [0.05, 0.8, 0.05], "magenta": [0.85, 0.05, 0.8],
          "cyan": [0.05, 0.8, 0.85], "blue": [0.02, 0.08, 0.85], "amber": [0.9, 0.75, 0.03],
          "other": [0.6, 0.6, 0.6]}

# Eric Dubois's least-squares matrices. Red-cyan is what the converter itself uses; green-magenta is from
# flickr.com/photos/e_dubois/5132528166 (as used by the Bino player), green lens on the left eye.
BUILTIN = {
    "red-cyan": {"v": 1, "name": "Red-cyan glasses", "lens": {"L": "red", "R": "cyan"},
                 "ML": [[0.456, 0.500, 0.176], [-0.040, -0.038, -0.016], [-0.015, -0.021, -0.005]],
                 "MR": [[-0.043, -0.088, -0.002], [0.378, 0.734, -0.018], [-0.072, -0.113, 1.226]]},
    "green-magenta": {"v": 1, "name": "Green-magenta glasses", "lens": {"L": "green", "R": "magenta"},
                      "ML": [[-0.062, -0.158, -0.039], [0.284, 0.668, 0.143], [-0.015, -0.027, 0.021]],
                      "MR": [[0.529, 0.705, 0.024], [-0.016, -0.015, -0.065], [0.009, 0.075, 0.937]]},
}


# ---------------------------------------------------------------- 3x3 helpers

def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _tr(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def _inv(m):
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    co = [[e * i - f * h, c * h - b * i, b * f - c * e],
          [f * g - d * i, a * i - c * g, c * d - a * f],
          [d * h - e * g, b * g - a * h, a * e - b * d]]
    det = a * co[0][0] + b * co[1][0] + c * co[2][0]
    return [[v / det for v in row] for row in co]


def _lens(t):
    return [[X[i][j] * t[j] for j in range(3)] for i in range(3)]  # X . diag(t)


def _white(m):
    return [sum(row) for row in m]  # M . (1,1,1)


def _luma_seen(c, w):
    return sum(LUMA[j] * sum(c[j][k] * w[k] for k in range(3)) for j in range(3)) / sum(LUMA)


# ---------------------------------------------------------------- the solver

def _base(tL, tR):
    cl, cr = _lens(tL), _lens(tR)
    clt, crt = _tr(cl), _tr(cr)
    a, b = _mul(clt, cl), _mul(crt, cr)
    lam = LAMBDA
    for _ in range(12):
        p = _inv([[a[i][j] + b[i][j] + (lam if i == j else 0.0) for j in range(3)] for i in range(3)])
        ml, mr = _mul(_mul(p, clt), X), _mul(_mul(p, crt), X)
        for i in range(3):
            s = sum(ml[i]) + sum(mr[i])
            k = 1.0 / s if s >= ROW_MIN else 0.0
            ml[i] = [v * k for v in ml[i]]
            mr[i] = [v * k for v in mr[i]]
        if max(abs(v) for row in ml + mr for v in row) <= ENTRY_MAX:
            break
        lam *= 4.0  # lenses too alike to separate cleanly: steady the answer rather than return huge numbers
    return cl, cr, ml, mr


def solve(tL, tR, ghost=(0.0, 0.0), balance=0.0):
    """ML, MR for lens transmissions tL, tR (each R,G,B in 0..1), ghost cancel (kL, kR) and balance b."""
    _, _, ml, mr = _base(tL, tR)
    wl, wr = _white(ml), _white(mr)
    kl, kr = ghost
    out_l = [[ml[i][j] - kr * wr[i] * LUMA[j] for j in range(3)] for i in range(3)]
    out_r = [[mr[i][j] - kl * wl[i] * LUMA[j] for j in range(3)] for i in range(3)]
    gl = 1.0 + balance if balance < 0 else 1.0
    gr = 1.0 - balance if balance > 0 else 1.0
    return [[v * gl for v in row] for row in out_l], [[v * gr for v in row] for row in out_r]


def suggest(tL, tR):
    """What the measured transmissions predict: {"ghost": [kL, kR], "balance": b}. Only a starting point for
    the calibration page's sliders; the person's own eyes decide."""
    cl, cr, ml, mr = _base(tL, tR)
    wl, wr = _white(ml), _white(mr)
    yl, yr = _luma_seen(cl, wl), _luma_seen(cr, wr)
    kl = min(0.5, max(0.0, _luma_seen(cl, wr) / yl)) if yl > 1e-6 else 0.0
    kr = min(0.5, max(0.0, _luma_seen(cr, wl) / yr)) if yr > 1e-6 else 0.0
    b = 0.0
    if yl > 1e-6 and yr > 1e-6:  # go half way (in stops) to equal brightness: the full amount costs too much light
        b = 1.0 - math.sqrt(yl / yr) if yr > yl else -(1.0 - math.sqrt(yr / yl))
    return {"ghost": [kl, kr], "balance": b}


# ---------------------------------------------------------------- profiles

def _r3(v):
    return round(float(v), 3) + 0.0  # + 0.0 turns -0.0 into 0.0


def _vec(v, n, lo, hi, what):
    if not isinstance(v, (list, tuple)) or len(v) != n:
        raise ValueError(f"Bad glasses profile: {what}.")
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
            raise ValueError(f"Bad glasses profile: {what}.")
        out.append(_r3(x))
    return out


def _mat(m, what):
    if not isinstance(m, (list, tuple)) or len(m) != 3:
        raise ValueError(f"Bad glasses profile: {what}.")
    return [_vec(row, 3, -8.0, 8.0, what) for row in m]


def _text(v, limit):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", " ", str(v or ""))).strip()[:limit]


def clean_profile(p):
    """Check a profile from the page, a share code or a file, and return it in the stored shape.
    Matrices are kept as given (rounded to 3 places); if they are missing they are worked out from t."""
    if not isinstance(p, dict) or p.get("v", 1) != 1:
        raise ValueError("That isn't a Pop 3D glasses profile.")
    name = _text(p.get("name"), 60)
    if not name:
        raise ValueError("Give the glasses a name.")
    lens = p.get("lens") if isinstance(p.get("lens"), dict) else {}
    lens = {e: lens.get(e) if lens.get(e) in LENSES else "other" for e in ("L", "R")}
    t = p.get("t") if isinstance(p.get("t"), dict) else None
    if t is not None:
        t = {e: _vec(t.get(e), 3, 0.0, 1.0, "lens measurements") for e in ("L", "R")}
    ghost = _vec(p.get("ghost", [0, 0]), 2, 0.0, 1.0, "ghost values")
    balance = _vec([p.get("balance", 0)], 1, -1.0, 1.0, "balance")[0]
    bright = _vec([p.get("bright", 0)], 1, 0.0, 1.0, "brightness")[0]
    depth = None
    if p.get("depth") is not None:
        d = p["depth"] if isinstance(p["depth"], dict) else {}
        depth = {"strength": _vec([d.get("strength")], 1, 0.2, 6.0, "depth")[0],
                 "pop": _vec([d.get("pop")], 1, 0.0, 1.0, "depth")[0]}
    if p.get("ML") is not None or p.get("MR") is not None:
        ml, mr = _mat(p.get("ML"), "left matrix"), _mat(p.get("MR"), "right matrix")
    elif t is not None:
        ml, mr = solve(t["L"], t["R"], ghost, balance)
        ml, mr = _mat(ml, "left matrix"), _mat(mr, "right matrix")
    else:
        raise ValueError("Bad glasses profile: no matrices.")
    created = str(p.get("created") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", created):
        created = datetime.date.today().isoformat()
    out = {"v": 1, "name": name, "lens": lens}
    if t is not None:
        out["t"] = t
    out.update(ghost=ghost, balance=balance, bright=bright)
    if depth:
        out["depth"] = depth
    out.update(ML=ml, MR=mr, screen=_text(p.get("screen"), 60), created=created)
    return out


def matrices(p):
    """(ML, MR) of a profile dict, worked out from its measurements if it carries no matrices."""
    p = clean_profile(dict(p, name=p.get("name") or "glasses"))
    return p["ML"], p["MR"]


def load_profile_file(path):
    """A profile from a .json file, checked; it may have no name (pop3d_run.py --matrix-file)."""
    with open(path, encoding="utf-8") as fh:
        p = json.load(fh)
    if not isinstance(p, dict):
        raise ValueError("That isn't a Pop 3D glasses profile.")
    return clean_profile(dict(p, name=p.get("name") or "glasses"))


def load_matrix_file(path):
    p = load_profile_file(path)
    return p["ML"], p["MR"]


def encode(p):
    """Share code: base64url of the compact JSON."""
    raw = json.dumps(clean_profile(p), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode(code):
    code = re.sub(r"\s+", "", str(code or ""))
    code = code.split("#profile=")[-1]  # a whole share link works too
    if not code or len(code) > 6000 or not re.fullmatch(r"[A-Za-z0-9_\-]+=*", code):
        raise ValueError("That doesn't look like a Pop 3D glasses code.")
    try:
        p = json.loads(base64.urlsafe_b64decode(code + "=" * (-len(code) % 4)).decode("utf-8"))
    except Exception:
        raise ValueError("That doesn't look like a Pop 3D glasses code.")
    return clean_profile(p)


def slug(name):
    """A profile's id, also used in output file names: letters, digits and dashes."""
    s = re.sub(r"[^\w]+", "-", str(name).lower(), flags=re.UNICODE).strip("-_")[:40].strip("-_")
    return s or "glasses"


# ---------------------------------------------------------------- the store (profiles.json in Pop 3D's data folder)

class Store:
    LIMIT = 200

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self._saved = None
        self._default = None  # the glasses new videos start with: the last ones chosen or calibrated

    def _load(self):
        if self._saved is None:
            saved = {}
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                d = raw.get("profiles", {})
                self._default = raw.get("default") if isinstance(raw.get("default"), str) else None
                for pid, p in d.items():
                    try:
                        if pid not in BUILTIN and pid == slug(pid):
                            saved[pid] = clean_profile(p)
                    except Exception:
                        pass  # one damaged entry shouldn't hide the rest
            except Exception:
                pass
            self._saved = saved
        return self._saved

    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        d = {"v": 1, "profiles": self._saved}
        if self._default:
            d["default"] = self._default
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def default(self):
        """Id of the glasses new videos start with ("red-cyan" until someone picks or calibrates others)."""
        with self.lock:
            saved, d = self._load(), self._default
            return d if d in BUILTIN or d in saved else "red-cyan"

    def set_default(self, pid):
        with self.lock:
            if pid not in BUILTIN and pid not in self._load():
                raise ValueError("Unknown glasses.")
            if self._default != pid:
                self._default = pid
                self._write()

    def get(self, pid):
        with self.lock:
            p = BUILTIN.get(pid) or self._load().get(pid)
            return dict(p) if p else None

    def list(self):
        """Every profile for the page: built-ins first, each with its id and share code."""
        with self.lock:
            out = [dict(p, id=pid, builtin=True) for pid, p in BUILTIN.items()]
            out += [dict(p, id=pid, builtin=False, code=encode(p)) for pid, p in self._load().items()]
            return out

    def add(self, p):
        p = clean_profile(p)
        with self.lock:
            saved = self._load()
            if len(saved) >= self.LIMIT:
                raise ValueError("Too many saved glasses. Delete one first.")
            base = slug(p["name"])
            pid, n = base, 2
            while pid in saved or pid in BUILTIN:
                pid = f"{base}-{n}"
                n += 1
            saved[pid] = p
            self._default = pid  # just calibrated: these are the glasses at hand
            self._write()
        return dict(p, id=pid, builtin=False, code=encode(p))

    def delete(self, pid):
        with self.lock:
            if pid in BUILTIN:
                raise ValueError("The built-in glasses can't be deleted.")
            if self._load().pop(pid, None) is not None:
                self._write()
