# Pop 3D: developer notes

How Pop 3D is put together, why, what has been verified and how to test a change.

## What it is

A local drag-and-drop web page for converting 2D videos to 3D, built around the open-source
**make-it-3d** converter (Sarthak Kumar, MIT, github.com/thesarthakkumar/make-it-3d, pinned at commit
`7dccb3a2ee97d7baf5315ead4e16da04306d0736`, v0.3.0). make-it-3d estimates depth per frame with Video Depth
Anything (VDA) and renders stereo (anaglyph or side-by-side). Pop 3D adds a browser UI, a job queue, a live
3D tuner on sample frames with per-scene settings, green-magenta anaglyph, original-audio passthrough and
saved tuning.

Main goal: **red-cyan and green-magenta anaglyph** videos (home movies, films) for ordinary TVs.
Projector / 3D TV / VR (half and full SBS) are kept but secondary. Most use so far is Windows with an NVIDIA GPU.

Until v6 the project was called the "Make It 3D Drop Box" and its files were `make3d_*.py`.

## Files

| File | Role |
|---|---|
| `pop3d.py` | Server (stdlib only, `ThreadingHTTPServer` on 127.0.0.1:8765), job queue + worker thread, render planning, audio mux, tuning store, embedded single-page UI (`PAGE`, HTML+CSS+JS incl. the tuner; the JS stereo renderer is copied in from `calibrate.html` by `stereo_scripts()`). |
| `pop3d_app.py` | The desktop app. Stage 1 (system Python, in the launcher's terminal) creates `app-env` with pywebview and re-launches itself with `--child` under `pythonw`, detached; stage 2 calls `pop3d.start()`, serves in a thread and shows the page in a pywebview window. Registers the `pop3d.APP` hooks (native file dialog, bring-to-front, quit, Start menu shortcut), adds dropped files by path, hides child console windows, confirms before closing during a render. Falls back to `pop3d.main()` (browser tab) if the window can't be set up. |
| `pop3d_sample.py` | Runs in the make-it-3d venv. Decodes a short window before each sample time, runs convert3d's own depth pipeline (model loaded once), saves `<ms>.jpg` + `<ms>_depth.png`, finds the scene cut either side with ffmpeg `select='gt(scene,0.3)'` (±180 s), writes `samples.json`. Accumulates across calls; existing frames are skipped. |
| `pop3d_run.py` | Runs convert3d.py with three runtime patches: (1) encoder gets `-an -sn`, no `-map 1:a?`, no `-shortest` → video-only output; (2) `--colors green-magenta` swaps in Dubois green/magenta matrices, or `--matrix-file <profile.json>` swaps in a glasses profile's (and its brightness lift, by wrapping `to_srgb`); (3) on Apple GPUs (MPS), `grid_sample` with border padding becomes a clamped grid with zero padding (same result with `align_corners=True`), since MPS has no border padding. |
| `pop3d_glasses.py` | Glasses profiles, stdlib only (the server and the converter's Python both import it): the calibration solver (`solve`, `suggest`), the two built-in profiles, `clean_profile`, the `profiles.json` store and the share code (`encode`/`decode`). |
| `calibrate.html` | The glasses calibration page, served at `/calibrate`. One self-contained file: the same solver in JavaScript (`<script id="solver">`, kept in step with `pop3d_glasses.py`), the stereo renderer shared with the tuner (`<script id="stereo">`), the four steps, and import/export of share codes. Calibrating needs no API; it saves through `/api/profiles` only when that answers, and the depth step needs `/calibrate-clip.mp4`. |
| `Pop 3D.bat` / `Pop 3D.command` | Windows / Mac launchers; they run `pop3d_app.py`. Dragging videos onto the .bat adds them without copying. |
| `assets/` | `pop3d.svg` and the icon built from it by `dev/make_icon.mjs` (16 to 256 px in one `.ico`); `calibrate-clip.mp4`, the calibration's depth scene (10 s of *Tears of Steel*, CC BY 3.0, (CC) Blender Foundation \| mango.blender.org, with its depth video below; see NOTICE). |
| `packaging/` | The Windows release: `build.ps1` (the whole build), `launcher.cs` (`Pop 3D.exe`), `pop3d.iss` (Inno Setup installer), `requirements.txt` (pinned window libraries). See "Windows release" below. |
| `README.md` / `README.txt` | User guide (GitHub) / short plain-text version that travels with the files. |
| `dev/` | `make_test_videos.sh`, `check_output.sh`, `parity_check.py`, `screenshots.mjs`, `make_icon.mjs`, `solver_test.py` (JS vs Python solver, share codes), `calibrate_shots.mjs` (walks the calibration flow at phone, 1080p and 4K sizes). |

Runtime data (not in the repo): `%LOCALAPPDATA%\pop3d\` (Windows) or `~/.cache/pop3d/`:
`uploads/` (copies of files dropped in browser mode), `samples/<filekey>_<model>/`, `tuning.json` (saved tuner settings),
`profiles.json` (calibrated glasses, `{"v":1,"profiles":{id: profile}}`),
`app-env/` (the app window's venv), `pop3d.log` (the windowless app's output),
`converter/` (downloaded pinned make-it-3d if the Claude Code plugin isn't installed). On first run after the
rename, `adopt_old_home` moves `make-it-3d\drop` to the new place. The converter's own venv/model live where
make-it-3d's `setup.py` puts them (`MAKE3D_ENV` overrides). Outputs go to `Videos\Pop 3D`.

Env overrides: `POP3D_HOME` (data folder; `MAKE3D_DROP_HOME` still works), `MAKE3D_SCRIPTS` (converter scripts dir), `MAKE3D_ENV`.

## Windows release

```powershell
pwsh packaging\build.ps1                      # unsigned, for testing
pwsh packaging\build.ps1 -SignScript <path>   # signed release
```

Needs Inno Setup 6 (`winget install JRSoftware.InnoSetup`) and internet on the first run. Output:
`dist\Pop 3D\` (the app folder) and `dist\Pop-3D-Setup-<version>.exe`. The version comes from `RELEASE` in
`pop3d.py`.

What gets installed (per user, `%LOCALAPPDATA%\Programs\Pop 3D`):

| | |
|---|---|
| `Pop 3D.exe` | `launcher.cs`, compiled with the C# compiler that ships with Windows. Runs `python\pythonw.exe app\pop3d_app.py --child <args>`. |
| `python\` | The official Python from nuget.org (version and SHA-256 pinned in `build.ps1`, signed by the Python Software Foundation) plus `requirements.txt`. |
| `app\` | `pop3d*.py` and the icon. |

It is not a frozen one-file exe on purpose: first-time setup has to create the converter's virtual
environment, and that needs a real Python. `pop3d_app.PACKAGED` is true in this layout: no `app-env` is made
and the Start menu button is hidden (the installer adds the shortcut). With no `make-it-3d` install present,
the converter's environment goes to `<data folder>\converter-env`.

Signing: `-SignScript` is any script that signs the files it is given; load its credentials in the same
shell first. It is called three times: `Pop 3D.exe`, then by Inno Setup for the uninstaller and the finished
installer. Python's own files keep their publisher's signature and are never re-signed. Sign release builds
only. Nothing about the signing identity belongs in this repository.

Test with a `-Test` build (`pwsh packaginguild.ps1 -Test`, never signed). It installs as "Pop 3D test"
with its own identity, so it can't disturb a real install. Do not test-install the real installer into a
scratch folder on a PC that has Pop 3D installed: both share one identity, and uninstalling the scratch copy
removes the real install's right-click entry and its *Installed apps* record. Then:
`Pop-3D-Setup-<version>-test.exe /VERYSILENT /DIR="<scratch folder>"`, run
`Pop 3D.exe --selftest --port 8766` with `POP3D_HOME` set to a scratch folder, then
`unins000.exe /VERYSILENT`. Bump `RELEASE` for every published build; keep the `AppId` in `pop3d.iss` forever
(it is how an update finds the old install).

## Architecture

**Server/API** (all local-only; requests with a non-localhost Host or Origin get 403):
- `GET /` page · `GET /api/state` (includes `profiles` and `glasses_default`) · `GET /api/version`
- `GET /calibrate` the calibration page · `GET /calibrate-clip.mp4` its depth scene · `GET /api/profiles` · `POST /api/profiles` (a profile, or `{"code": share code}`) · `POST /api/profiles/default {id}` · `POST /api/profiles/<id>/delete`
- `PUT /api/upload?name=` raw body upload → file + auto-queued sample job
- `POST /api/add-path` add a local file by path (used when a second launch hands files over)
- `POST /api/jobs` render job · `POST /api/jobs/<id>/cancel`
- `POST /api/files/<id>/samples {count|times, model}` · `GET /api/files/<id>/frames[/<ms>.jpg|_depth.png]`
- `POST /api/jobs` takes `profile` (a profile id) alongside `preset`
- `POST /api/files/<id>/tuning {preset, profile?, swap, base, scenes}` saves the tuner state; it comes back as `tuning` on the file in `/api/state`
- `POST /api/files/<id>/remove` · `POST /api/open-folder` · `POST /api/shutdown` (refused while rendering)
- `GET /api/download/<job>` · `POST /api/jobs/<id>/play` · `POST /api/jobs/<id>/reveal` (open in the default player / show in the file manager; when a Mac has no player for the file, the play reply carries a `note` and `then: "reveal"`: the page shows the note, then asks for the reveal, so Finder doesn't cover the message)
- `GET /api/files/<id>/thumb` a sample frame for the card
- `POST /api/pick` · `POST /api/focus` · `POST /api/shortcut`: only when running as the app (`APP` hooks; 404 otherwise). `/api/state` has `app: true` then, and the page uses the native file dialog and leaves drops to the app.

Each file in `/api/state` carries `info` from one ffprobe call (`media_info`): duration, bit rate, container,
video codec / size / fps / HDR / VFR flags, audio tracks (codec, profile, channels, language), subtitle count.

**Worker:** once the depth model is in the Hugging Face cache (`model_on_disk`), converter and sampler processes run with `HF_HUB_OFFLINE=1`, so a conversion makes no network request; `run_step` also drops a few harmless library lines (`NOISE`) from the job log. One job at a time (GPU). Sample jobs jump the queue. First job runs make-it-3d `setup.py`
(installs PyTorch + VDA; prints the venv python path).

**Render job plan** (`build_job` → `plan_sections`):
1. Window = whole video, or `[start, start+duration)` for a preview.
2. Base settings (strength/pop/edge from the card, blank = preset) + tuned scenes `[{start,end,strength,pop,edge}]`
   from the tuner. Overlaps resolved by order; same-settings neighbours and slivers merged.
3. Section boundaries snapped to **half a frame before a frame** `(round(t*fps)-0.5)/fps`, so adjacent
   ffmpeg `-ss/-t` reads partition the frames exactly (no dup/drop).
4. One `pop3d_run.py` call per section → video-only part files → `ffmpeg -f concat -c copy`.
5. Audio always added last (`remux_audio`): original tracks stream-copied (default) or AAC 384k.
   With a start time it's two steps: coarse input seek to `start-5s` + output-side `-ss` for the exact
   start into a temp `.audio.mkv`, then mux with the video cut to the video's exact duration (`-t`).
   Output is **.mkv** if any audio codec isn't MP4-safe (aac/ac3/eac3/mp3/alac); MKV also keeps
   subtitles and gets a `stereo_mode` tag for SBS. Copy failure falls back to AAC automatically.
6. Output names follow player conventions: `_3D_anaglyph`, `_3D_anaglyph_GM`, `.3D.HSBS`, `_3D_LRF_Full_SBS`; `_preview` for previews.
   A calibrated profile renders as preset `glasses` plus `--matrix-file` and is named `_3D_anaglyph_<profile id>`.
   The matrices go into a hidden `.<output>.glasses.json` next to the output when the job starts and are deleted when it ends;
   the job keeps the profile it was queued with, so deleting or re-saving glasses later doesn't change it.

**Tuner (browser):** loads sample jpg + depth png, renders anaglyph in JS (`renderStereo`), which mirrors
convert3d: square max-filter edge dilation, disparity = strength% × W × (depth − pop), z-ordered forward
splat at 2× horizontal supersampling, hole fill by backward warp of the horizontally eroded disparity,
Dubois matrices in linear light. Frames are downscaled to 1280 wide (edge px scaled to match).
Settings scope: "Whole video" vs "This scene only" (scene span from `samples.json`). Swap eyes is global.
The glasses list (every profile) sets the card's choice: `glasses` and `glasses_gm` for the built-ins,
`glasses:<id>` for a saved profile (sent to the server as `preset: "glasses", profile: id`). The renderer takes the
profile's `ML`/`MR` and `bright` directly, and a profile's `depth` fills strength/pop where a video has no saved tuning.
"Calibrate new glasses" puts the current frame and its two eye views in `sessionStorage`
(`pop3d.calib`, `{O,L,R}` JPEG data URLs) so the calibration page's match step shows the user's own video; when it saves it links back with
`#glasses=<id>&file=<fid>` and that card switches to the new glasses; if it was opened from the tuner (calibrate.html
sets `sessionStorage["pop3d.back"]="tuner"` on save), `pickFromHash` reopens the tuner. New cards start with
`state.glasses_default`: `profiles.json`'s `default`, set when a profile is saved or imported and by
`POST /api/profiles/default {id}` whenever glasses are picked on a card or in the tuner (red-cyan until then).
`gnote()` writes the "✓ Calibrated" / "Standard colours" line under the card's pills and in the tuner (`#tgnote`).
Tuning state lives in page memory (`TUNE`)
and is saved to the server 400 ms after each change (`saveTune`), restored by `restoreTuning` on load.

**File identity** (`file_key`): sha1 of path + size + mtime, or original name + size for dropped copies (their
path is random). It keys both `tuning.json` and the samples folder, so tuning and sample frames survive a
reload, a restart and re-adding the same video. A file with saved frames is not re-sampled on add.

**Glasses calibration** (`calibrate.html`, maths in `pop3d_glasses.py`). Four steps: (1) lens colour for both eyes on one
screen, with an optional lens check: per eye, the grey step (of 8, each ~2.5× the light of the last) matching a pure R, G and
B patch, giving relative transmissions t = (lin(grey) / luma weight of that colour) normalised to the brightest; without it,
typical values for the chosen colours; (2) match the picture: the original and its 3D version side by side (the tuner's
frame, else a frame of the clip at 5 s, else a procedural scene), with a Brightness slider (`bright`) and a balance slider
starting at `suggest()`'s value; ghost sliders (LEFT drawn only in the left picture, RIGHT only in the right, starting at
`suggest()`'s prediction) are an optional side step behind "Seeing double edges?"; (3) depth: `assets/calibrate-clip.mp4`
(served at `/calibrate-clip.mp4`, loaded as a blob) plays through the tuner's renderer with strength and pop-out sliders,
saved as the profile's `depth`; skipped if the clip can't load; (4) name and save. This replaced an earlier "pick one of four
versions" step, which users found hard to tell apart. Brightness: output = `clamp(M·x)^(1/(1+bright))` in linear light,
before sRGB, in the page (`outTable`) and in `pop3d_run.py` (wraps convert3d's `to_srgb`, used only by its anaglyph pack).
The renderer (`<script id="stereo">`) and solver (`<script id="solver">`) live only in `calibrate.html`; `pop3d.py`'s
`stereo_scripts()` copies both into `PAGE` at `/*STEREO*/`, so the tuner and calibration share one implementation.
The clip is 768×640: picture on top, its `--save-depth` video below (white = near), 240 frames at 24 fps, no audio.
Solver: `C_eye = X·diag(t_eye)`, `P = (C_LᵀC_L + C_RᵀC_R + λI)⁻¹`, `ML = P·C_Lᵀ·X`, `MR = P·C_Rᵀ·X` (λ = 1e-3, raised ×4 while
any entry exceeds 3, which happens only for lenses too alike to separate); each output row of [ML MR] scaled to sum to 1
(Dubois's matrices nearly do) or zeroed if neither lens passes that colour; ghost cancel `MR -= kL·(ML·1)·yᵀ`,
`ML -= kR·(MR·1)·yᵀ` (y = luminance row); balance b scales the brighter eye's matrix by 1−|b|. Values outside 0..1 are
clipped by the existing pack step. Profiles store `t`, `ghost`, `balance`, `bright`, `depth` and `ML`/`MR` (3 dp); renders
use `ML`/`MR` and `bright`. Share code = base64url of the compact profile JSON; a link `…/calibrate#profile=<code>` (or `/#profile=`)
opens the import step. Idealised red-cyan lenses give matrices with cosine 0.99 to Dubois's; red/green lenses give near-zero
blue rows, as they must. **Nothing here has been judged through real glasses.**

**Version handoff:** `VERSION` (currently "11") is served at `/api/version`. On start, if the port is busy:
same version → hand files over and open the page; older → `POST /api/shutdown`; if that's unsupported
(v1) → stop old processes (PowerShell `Get-CimInstance Win32_Process` match on `make3d_drop`, `pop3d.py` or `pop3d_app`,
sparing own pid and parent py.exe), asking first if it's rendering. **Bump VERSION whenever the page/API changes.**
The server binds the port exclusively on Windows; with address reuse on, a second copy could bind 8765 while
the old one kept answering, and none of this ran. A same-version second launch calls `/api/focus` so the
running app window comes forward; `/api/shutdown` closes the app window as well as the server.

## Key decisions (and why)

- **Wrap, don't fork, convert3d.py.** Runtime monkeypatching keeps upstream updatable. If upstream
  changes its encoder command or `DUBOIS_*` names, `pop3d_run.py` must be updated (it relies on the
  encoder cmd containing `-map 1:a?` and on `main()` reading module-level `DUBOIS_L/R`).
- **Video-only from the converter.** convert3d's `-shortest` dropped a frame per section when its AAC
  ran short (seen: 719/720 frames), which would drift audio across joined sections.
- **Stream-copy seeking is keyframe-bound** (MKV cues are video-keyed), so naive `-ss` before `-i`
  with `-c copy` copied audio from the wrong place. Hence the two-step precise cut.
- **Green-magenta matrices:** Eric Dubois least-squares, row-major (output R,G,B × input linear R,G,B):
  L = [[-0.062,-0.158,-0.039],[0.284,0.668,0.143],[-0.015,-0.027,0.021]],
  R = [[0.529,0.705,0.024],[-0.016,-0.015,-0.065],[0.009,0.075,0.937]] (source: Dubois via the Bino player).
  Assumes the green lens on the left eye (Rainbow Symphony convention); Swap eyes covers the reverse.
- **Samples always use the VDA model**, the render default.
- **One sample = 40 frames of lead-in** so VDA's temporal window and the stabiliser settle as in a render.

## Testing a change

```
cd dev && bash make_test_videos.sh        # writes dev/testvids/: scenes.mkv, click.mkv, click.mp4
python pop3d.py --no-browser --port 8766  # a second copy next to the one you use; set POP3D_HOME to keep its data apart
bash dev/check_output.sh <output files>   # frame count, streams, where the first audio click lands
python dev/solver_test.py                 # glasses solver: JavaScript vs Python, share codes (needs Node)
node dev/calibrate_shots.mjs http://127.0.0.1:8766/ <outdir>   # walk the calibration flow at 3 sizes, with pictures
node dev/screenshots.mjs http://127.0.0.1:8766/   # retake the README screenshots
```

## Verified

Windows 11, NVIDIA RTX 5060 laptop GPU, real VDA/convert3d (December 2026):

- 3-scene test: full render with one tuned scene → 3 sections, **720/720 frames**, DTS 5.1 copied, clicks at
  10.508 s and 25.008 s exactly as in the source. Preview across a boundary → 120/120 frames, click exact.
- DTS-in-MKV preview with a start time: click within 3 ms, subtitles carried.
- **E-AC3-in-MP4 previews with a start time land about 20 ms early** (19 ms and 23 ms measured). Under one
  video frame; cause not yet investigated. Full renders from 0 are exact.
- Scene detection found the 10 s / 20 s cuts.
- Tuning persistence: page reload, server restart, re-upload of the same file, bad input rejected.
- Desktop app: first-run environment setup, window opens and loads the page (`--selftest`), second launch hands
  its video over and exits, a green-magenta preview renders correctly from the windowless app, a shutdown
  request closes window and process.
- Version handoff on Windows: a v3 copy is replaced; a same-version copy is detected.

Glasses profiles (v10), same Windows machine, `dev/testvids/scenes.mkv` (December 2026):

- Built-ins unchanged: 2 s renders at a scene cut with `main`'s `pop3d_run.py` and this one, `--colors red-cyan` and
  `--colors green-magenta`: **all 48 decoded frames identical** (framemd5). `build_job` on `main` and here gives the same
  output names and converter arguments for every built-in preset, preview and full. `--matrix-file` holding the red-cyan
  matrices also gives frames identical to `--colors red-cyan`.
- A calibrated test profile renders a preview end to end: `scenes_preview_3D_anaglyph_red-green-test-tv.mkv`,
  72/72 frames, click in place, no matrix file left behind.
- `dev/parity_check.py`, tuner vs convert3d on one sample frame: red-cyan 0.197/255, green-magenta 0.218/255, the test
  profile 0.186/255 mean abs diff, 0% of pixels off by more than 10.
- After the match-and-depth flow (renderer moved into `calibrate.html`, brightness added): `build_job` plans still identical
  to `main` for every built-in preset; parity red-cyan 0.190/255, green-magenta 0.228/255, a profile with brightness 0.4
  0.245/255 (0.14% of pixels off by more than 10, in the darkest tones where the lift is steepest). The built-in render path
  in `pop3d_run.py` is unchanged, so the frame comparison was not re-run on the GPU. The main page and tuner load with no
  script errors; the tuner hands its frame to calibration and the match step shows it. The clip played at 12 fps in
  headless Chrome; a normal browser with a GPU should do better, but that hasn't been measured.
- `dev/solver_test.py`: JS and Python solvers agree to 3e-14 over 3,049 cases; share codes round-trip both ways.
- `dev/calibrate_shots.mjs`: the whole flow at 390×844 (phone, with the optional lens check), 1920×1080 and 3840×2160, every step fits with no
  scrolling and no button under 38 px; saved into the app at each size. Also driven inside the pywebview window:
  saves to the app, full screen on and off, Close returns to the main page.
- Old `tuning.json` entries (no `profile`) load unchanged.
- Not tested: how any of it looks through glasses (needs a person), touch input on a real phone, casting to a TV.

Mac Studio (M4 Max), macOS 26, Apple's own Python 3.9, PyTorch on the Apple GPU (December 2026):

- Same test videos, same results: **720/720 frames**, clicks at 10.508 s and 25.008 s, 5 s preview 120 frames,
  DTS-in-MKV click exact with subtitles. Green-magenta renders (colours not judged). About 14 frames per second
  at 1920x1080.
- E-AC3-in-MP4 preview with a start time: **32 ms early**, the same issue as on Windows.
- By hand in the app window: native file dialog, dragging a video in, Play (MP4), Show in folder, the close
  question during a render (both answers), closing when idle, second launch handing its video over, Play
  on an MKV with no player installed (message, then Finder), and a v7 copy being replaced by v8.
- Three Mac-only faults were found and fixed in that run: renders failing on the Apple GPU, the window
  library not installing on Python 3.9, and the window freezing when closed during a render.

Earlier, on Linux CPU: tuner renderer vs convert3d on the same frame/depth, mean abs diff ~0.07/255, 0% of
pixels off by more than 10 (both colour schemes); version handoff and stale-process stop.

Not tested: on Windows, dragging files onto the app window, the native file dialog, the Start menu shortcut
and closing the window mid-render (they need a person at the mouse); the Windows PowerShell
stop-old-processes branch; a clean Windows machine with no Python or ffmpeg. On a Mac: the first-launch
warning on a downloaded copy and a Mac without ffmpeg.
Anywhere: Linux with the app window, real green-magenta glasses, VFR phone footage.

## Known gaps

See [ROADMAP.md](../ROADMAP.md). The ones that affect correctness today: scene detection only looks ±180 s
either side of a sample; progress is coarse (convert3d logs every 480 frames); dropped files are copied into
`uploads/`; VFR sources are treated as constant frame rate; HDR isn't tone-mapped.
