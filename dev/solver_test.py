#!/usr/bin/env python3
"""Check the glasses solver: Python (pop3d_glasses.py) against JavaScript (the solver script in calibrate.html).

  python dev/solver_test.py

Needs Node on the PATH; nothing else. It checks that
  1. solve() and suggest() agree between the two languages to 1e-6, on fixed and random lens values
  2. idealised red-cyan and green-magenta lenses give matrices shaped like Eric Dubois's
  3. the built-in matrices are the same in both files
  4. a share code made in one language reads back in the other with identical matrices
It says nothing about how any glasses look: only a person wearing them can judge that.
"""
import json
import math
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pop3d_glasses as g  # noqa: E402

DRIVER = r"""
const P3G = require(process.argv[2]);
const inp = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = {
  solve: inp.cases.map(c => P3G.solve(c.tL, c.tR, c.ghost, c.balance)),
  suggest: inp.cases.map(c => P3G.suggest(c.tL, c.tR)),
  builtin: P3G.BUILTIN, lensT: P3G.LENS_T,
  encoded: inp.profiles.map(p => P3G.encode(p)),
  decoded: inp.codes.map(c => P3G.decode(c)),
};
process.stdout.write(JSON.stringify(out));
"""


def flat(m):
    return [v for row in m for v in row]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))


def main():
    html = (ROOT / "calibrate.html").read_text(encoding="utf-8")
    js = re.search(r'<script id="solver">(.*?)</script>', html, re.S).group(1)

    rnd = random.Random(7)
    steps = [0, 0.018, 0.067, 0.153, 0.287, 0.468, 0.708, 1]
    cases = [{"tL": g.LENS_T[a], "tR": g.LENS_T[b], "ghost": [0.0, 0.0], "balance": 0.0}
             for a in g.LENSES for b in g.LENSES]
    for _ in range(3000):
        pick = lambda: rnd.choice(steps) if rnd.random() < 0.5 else rnd.random()  # noqa: E731
        cases.append({"tL": [pick(), pick(), pick()], "tR": [pick(), pick(), pick()],
                      "ghost": [rnd.random() * 0.5, rnd.random() * 0.5], "balance": rnd.uniform(-0.9, 0.9)})

    profiles = []
    for i, c in enumerate(cases[49:69]):
        ml, mr = g.solve(c["tL"], c["tR"], c["ghost"], c["balance"])
        profiles.append({"v": 1, "name": f"Test glasses {i} é", "lens": {"L": "red", "R": "green"},
                         "t": {"L": c["tL"], "R": c["tR"]}, "ghost": c["ghost"], "balance": c["balance"],
                         "ML": ml, "MR": mr, "screen": "test screen", "created": "2026-01-02"})
    py_codes = [g.encode(p) for p in profiles]

    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "solver.cjs").write_text(js, encoding="utf-8")
        (Path(tmp) / "driver.cjs").write_text(DRIVER, encoding="utf-8")
        r = subprocess.run(["node", str(Path(tmp) / "driver.cjs"), str(Path(tmp) / "solver.cjs")],
                           input=json.dumps({"cases": cases, "profiles": profiles, "codes": py_codes}),
                           capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        sys.exit("node failed:\n" + r.stderr)
    out = json.loads(r.stdout)
    fails = []

    def check(ok, what):
        print(("ok    " if ok else "FAIL  ") + what)
        if not ok:
            fails.append(what)

    # 1. the two solvers agree
    worst = worst_s = 0.0
    for c, js_m, js_s in zip(cases, out["solve"], out["suggest"]):
        ml, mr = g.solve(c["tL"], c["tR"], c["ghost"], c["balance"])
        worst = max(worst, max(abs(a - b) for a, b in zip(flat(ml) + flat(mr), flat(js_m[0]) + flat(js_m[1]))))
        s = g.suggest(c["tL"], c["tR"])
        worst_s = max(worst_s, max(abs(a - b) for a, b in zip(s["ghost"] + [s["balance"]], js_s["ghost"] + [js_s["balance"]])))
    check(worst < 1e-6, f"solve(): JavaScript and Python agree on {len(cases)} cases (largest difference {worst:.2e})")
    check(worst_s < 1e-6, f"suggest(): JavaScript and Python agree (largest difference {worst_s:.2e})")

    # 2. idealised lenses give Dubois-like matrices
    for name, tl, tr, big in (("red-cyan", [0.9, 0.05, 0.02], [0.05, 0.8, 0.85], ("L0", "R1", "R2")),
                              ("green-magenta", [0.05, 0.8, 0.05], [0.85, 0.05, 0.8], ("R0", "L1", "R2"))):
        ml, mr = g.solve(tl, tr)
        ref = g.BUILTIN[name]
        cs = cosine(flat(ml) + flat(mr), flat(ref["ML"]) + flat(ref["MR"]))
        rows = {"L": ml, "R": mr}
        # each output colour is fed mainly by the eye whose lens passes it, as in Dubois's matrices
        owner = all(sum(rows[b[0]][int(b[1])]) > 0.75 for b in big)
        sums = all(abs(sum(ml[i]) + sum(mr[i]) - 1) < 1e-9 for i in range(3))
        check(cs > 0.97 and owner and sums,
              f"idealised {name} lenses: like Dubois (cosine {cs:.3f}), each colour fed by the right eye, rows sum to 1")

    # 3. built-ins and lens table identical in both files
    same = all(out["builtin"][k]["ML"] == v["ML"] and out["builtin"][k]["MR"] == v["MR"] for k, v in g.BUILTIN.items())
    check(same and set(out["builtin"]) == set(g.BUILTIN), "built-in matrices are the same in calibrate.html and pop3d_glasses.py")
    check(out["lensT"] == g.LENS_T, "typical lens values are the same in both files")

    # 4. share codes round-trip, both ways, with identical matrices
    ok_js = all(g.decode(code)["ML"] == g.clean_profile(p)["ML"] and g.decode(code)["MR"] == g.clean_profile(p)["MR"]
                and g.decode(code) == g.clean_profile(p) for code, p in zip(out["encoded"], profiles))
    check(ok_js, f"{len(profiles)} share codes written by JavaScript read back in Python with identical profiles")
    ok_py = all(d["ML"] == g.clean_profile(p)["ML"] and d["MR"] == g.clean_profile(p)["MR"] and d["name"] == p["name"]
                for d, p in zip(out["decoded"], profiles))
    check(ok_py, f"{len(profiles)} share codes written by Python read back in JavaScript with identical matrices")
    again = all(g.encode(g.decode(c)) == c for c in py_codes)
    check(again, "decoding a code and encoding it again gives the same code")

    print("\n" + ("ALL PASSED" if not fails else f"{len(fails)} FAILED"))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
