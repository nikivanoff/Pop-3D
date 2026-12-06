#!/usr/bin/env python3
"""Run make-it-3d's convert3d.py with a video-only output.

Pop 3D adds the audio itself afterwards (original tracks stream-copied, or AAC), cut to the
exact length of the video. Leaving audio out here also stops ffmpeg's -shortest from trimming a
frame off a section when the audio comes out a hair shorter than the picture, which would let
the sound drift when sections are joined.

  python pop3d_run.py SCRIPTS_DIR [--colors red-cyan|green-magenta | --matrix-file PROFILE.json] <convert3d.py arguments...>

--colors green-magenta swaps in Eric Dubois's least-squares matrices for green/magenta
(TrioScopics / TriOviz-style) glasses, green lens on the left eye.
--matrix-file uses the matrices (and brightness lift) of a glasses profile made by Pop 3D's calibration page
(see pop3d_glasses.py).
"""
import subprocess as _sp
import sys
import types

sys.path.insert(0, sys.argv[1])
import convert3d as c3  # noqa: E402


def _popen(cmd, *a, **kw):
    if isinstance(cmd, list) and "-map" in cmd and "1:a?" in cmd:  # the encoder, not the decoders
        out = []
        i = 0
        while i < len(cmd):
            if cmd[i] == "-map" and i + 1 < len(cmd) and cmd[i + 1] == "1:a?":
                i += 2
                continue
            if cmd[i] == "-shortest":
                i += 1
                continue
            out.append(cmd[i])
            i += 1
        out[out.index("-map"):out.index("-map")] = ["-an", "-sn"]
        cmd = out
    return _sp.Popen(cmd, *a, **kw)


shim = types.ModuleType("subprocess")
shim.__dict__.update(_sp.__dict__)
shim.Popen = _popen
c3.subprocess = shim


# Apple GPUs (MPS) have no "border" padding in grid_sample. With align_corners=True, clamping the grid
# to [-1, 1] and padding with zeros gives the same picture, so use that there.
def _grid_sample(inp, grid, mode="bilinear", padding_mode="zeros", align_corners=None):
    if padding_mode == "border" and align_corners and inp.device.type == "mps":
        grid, padding_mode = grid.clamp(-1, 1), "zeros"
    return _F.grid_sample(inp, grid, mode=mode, padding_mode=padding_mode, align_corners=align_corners)


_F = c3.F
fshim = types.ModuleType("functional")
fshim.__dict__.update(_F.__dict__)
fshim.grid_sample = _grid_sample
c3.F = fshim
# Dubois green/magenta matrices (row = output R,G,B; columns = input R,G,B, linear light).
# Source: E. Dubois, flickr.com/photos/e_dubois/5132528166 (as used by the Bino player).
GREEN_MAGENTA_L = [[-0.062, -0.158, -0.039], [0.284, 0.668, 0.143], [-0.015, -0.027, 0.021]]
GREEN_MAGENTA_R = [[0.529, 0.705, 0.024], [-0.016, -0.015, -0.065], [0.009, 0.075, 0.937]]

args = sys.argv[2:]
if "--colors" in args:
    i = args.index("--colors")
    colors = args[i + 1] if i + 1 < len(args) else "red-cyan"
    del args[i:i + 2]
    if colors == "green-magenta":
        c3.DUBOIS_L, c3.DUBOIS_R = GREEN_MAGENTA_L, GREEN_MAGENTA_R
    elif colors != "red-cyan":
        sys.exit(f"unknown --colors {colors}")
if "--matrix-file" in args:
    i = args.index("--matrix-file")
    if i + 1 >= len(args):
        sys.exit("--matrix-file needs a file")
    import pop3d_glasses  # next to this file; standard library only
    try:
        profile = pop3d_glasses.load_profile_file(args[i + 1])
    except (OSError, ValueError) as e:
        sys.exit(f"couldn't read the glasses profile {args[i + 1]}: {e}")
    c3.DUBOIS_L, c3.DUBOIS_R = profile["ML"], profile["MR"]
    if profile["bright"] > 0:  # lift what reaches the eyes (anaglyph only: to_srgb is only used there)
        _to_srgb, _q = c3.to_srgb, 1.0 / (1.0 + profile["bright"])
        c3.to_srgb = lambda x: _to_srgb(x.clamp(0, 1) ** _q)
    del args[i:i + 2]
sys.argv = ["convert3d.py"] + args
c3.main()
