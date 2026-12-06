# Pop 3D roadmap

Ideas for where Pop 3D could go. **Nothing here is a promise or a schedule.** Pop 3D is a spare-time project
with no support (see "What to expect" in the README), and any of this may never be built.

The aim: fun and obvious for someone who has never converted a video, with real depth for people who want
control, and an install that is one double-click.

Sizes are rough: **S** is a day or less, **M** a few days, **L** a week or more.

## 0. Known gaps

| Item | Size | Notes |
|---|---|---|
| Green-magenta check with real glasses | S | The glasses calibration can now tune any pair, but the built-in green-magenta matrices have still never been looked at through real green-magenta glasses. |
| Calibration tried by people | S | The calibration flow has only been checked by script and on screenshots. Someone needs to run it with a few real pairs (red-green, red-cyan, green-magenta) on a TV and a phone, and see whether the steps make sense and the result looks better. |
| Clean-machine test on Windows | S | No Python, no ffmpeg, no GPU: every failure should say what to install. |
| E-AC3 preview offset | S | Previews into MP4 start their audio about 20 ms early. Find the cause or document it. |
| Mac | S | Not offered yet. Early trial runs on Apple Silicon worked; it needs hands-on testing before the README can offer it. |

## 1. Install in one double-click

Windows has a signed installer. On Mac and Linux you still install Python and ffmpeg yourself.

| Item | Size | Notes |
|---|---|---|
| Windows installer | done | Inno Setup, built by `packaging/build.ps1`: a real `Pop 3D.exe`, its own Python, an offer to fetch ffmpeg, Start menu entry, right-click "Convert to 3D with Pop 3D", uninstaller. No admin rights needed. |
| Code signing (Windows) | done | `Pop 3D.exe`, the uninstaller and the installer are signed and timestamped. SmartScreen can still warn on a new release until it has built up downloads. |
| Clean-machine test of the installer | S | Install on a PC with no Python, no ffmpeg and no WebView2 and run the whole first-time setup. Not done yet. |
| Mac app | M | A real `.app` in a `.dmg`, signed and notarised. Needs an Apple Developer membership (yearly fee). |
| Package managers | S | `winget install Pop3D`, a Homebrew cask, `pipx install pop3d`. |
| "Convert to 3D" in the right-click menu | Windows done | The Windows installer adds it. Still to do: a Finder Quick Action on Mac. |
| App window instead of a browser tab and terminal | done | Own window and icon, native file dialog, videos added by path with no copy, Start menu shortcut. |
| Tray icon | S | Keep rendering with the window closed; show progress; reopen from the tray. |
| Guided first run | M | Setup now shows its current step and elapsed time. Still to do: real download progress, a GPU check and a 10-second test render. |
| Self-update | M | Check GitHub releases, offer the new version, keep tuning data. |

ffmpeg note: most Windows builds are GPL. Downloading it at install time (as PyTorch is today) is simpler than
shipping it inside the installer.

## 2. Faster, and never redo work

| Item | Size | Notes |
|---|---|---|
| Depth cache | M | make-it-3d can save the depth video (`--save-depth`) and reuse it (`--depth-in`). Run the model once per video; after that, changing strength, glasses type or output format re-renders about twice as fast and makes a second format nearly free. The biggest single win. |
| Resume | M | A cancelled or crashed film render restarts from the last finished section instead of from zero. |
| Finer progress | S | Frame-level progress and a steadier time-left estimate. |
| Hardware encoding | M | NVENC / VideoToolbox / QuickSync option, plus a quality slider and HEVC. |
| No more copies | done | The app adds videos by path. Only browser-tab mode still copies. |
| Whole-video scene map | M | One low-resolution background pass finds every cut, replacing the ±180 s search. |
| Batch | S | Select several videos, apply one template, queue them all. |

## 3. The journey: easy first, deep when you want it

**Finding and adding videos**

| Item | Size | Notes |
|---|---|---|
| File browser | M | A selectable folder tree inside the page, reading the disk directly. Multi-select, thumbnails, sort by date or size. |
| Favourites and recents | S | Pin folders (Home movies, Films), jump back to recent videos. |
| Watch folder | M | Anything dropped into a chosen folder is converted with a chosen template. |
| Library view | M | Every video you have tuned or converted, with its status and outputs. |

**Tuning**

| Item | Size | Notes |
|---|---|---|
| Templates | S | Save a tuning as a named template ("Cartoons", "Home video on the big TV", "Gentle for kids"), apply it to any video, share it as a small file. A few good ones built in. |
| Glasses calibration wizard | built | `/calibrate`, four steps: lens colours (with an optional lens check), match the 3D picture's brightness to the original next to it (optional ghost sliders), set depth on a 10-second film scene, name; saved as a named profile with a share code. Not yet tried with real glasses (see Known gaps). |
| Calibration page on the web | S | `calibrate.html` needs no server to calibrate (only the depth step's clip is served by Pop 3D) and ends with a code, so it could be hosted as a static page and opened on any TV browser or phone. |
| Scene timeline | L | A strip of the whole video with cuts marked: drag scene edges, click to sample, see which scenes are tuned. |
| Before / after and wiggle | S | Flip between 2D and 3D, or wobble the two eyes to judge depth without glasses. |
| Play the preview in the window | S | Play now opens your video player. Next: watch the preview right there, full screen. |
| Smooth changes between scenes | M | Ease settings across a cut instead of switching instantly. |

**Knowing your file**

| Item | Size | Notes |
|---|---|---|
| Input details | done | Thumbnail, picture size, frame rate, length, video format, audio tracks, subtitles, HDR and VFR warnings on each card. |
| Deeper inspector | S | A details panel: every stream, channel layout, bit depth, colour space, chapters. |
| Track picker | M | Choose which audio and subtitle tracks to keep, and the default one. |
| Tag and metadata editor | M | Title, year, description, cover image and the 3D flags players read, written into the output. |
| HDR tone mapping | M | Convert HDR to SDR properly before the 3D step. |
| Variable frame rate | M | Normalise phone footage first so sound stays in sync. |

**Finishing**

| Item | Size | Notes |
|---|---|---|
| Done notifications | S | A desktop notification and sound when a long render finishes. |
| Queue control | S | Reorder, pause, "shut down the computer when finished". |
| Output choices | S | Folder, naming pattern, quality, container. |

## 4. For pros

| Item | Size | Notes |
|---|---|---|
| Command line | M | `pop3d render film.mkv --template big-tv` with the same per-scene engine, for scripts. |
| Project files | S | Tuning saved next to the video as `film.pop3d.json`: portable, shareable, versionable. |
| More formats | M | Top-bottom, 4K full side-by-side, spatial video for Apple Vision Pro. (Amber-blue glasses can be calibrated now; there is no built-in amber-blue profile.) |
| Depth export | S | Save the depth video for use in editing or VFX tools. |
| Keyframed settings | L | Strength and pop-out curves over time, not just per scene. |
| Documented API | S | The local API written up so other tools can drive Pop 3D. |

## 5. Beyond one computer

A hosted "upload your film" service is the obvious idea and the one to be careful with: GPU time costs real
money per film, uploads are tens of gigabytes, and hosting other people's films invites copyright trouble.
These get most of the benefit without those problems:

| Item | Size | Notes |
|---|---|---|
| Try-it-in-your-browser demo | S | The tuner already renders 3D in JavaScript. A static page with a few sample frames lets anyone play with the sliders before installing anything. Free to host. |
| Home network mode | M | Run Pop 3D on the PC with the GPU, drive it from a laptop, tablet or phone on the same network, with a pairing code. |
| Bring your own cloud GPU | L | A container image and a guide for renting a GPU by the hour, for people with no suitable computer. Their account, their files. |
| Project site | S | A landing page with the demo, downloads, a glasses buying guide and a gallery. |

## 6. Keeping it healthy

| Item | Size | Notes |
|---|---|---|
| Automated tests | M | The frame-count and audio-timing checks run on every change with a stub converter, on Windows, Mac and Linux. |
| Split the page out of `pop3d.py` | M | The embedded page is now about 400 lines of HTML, CSS and JavaScript; separate files, still shipped as one. |
| Follow upstream | S | A check that warns when make-it-3d releases a new version, and a test that the two runtime patches still apply. |
| Translations | M | The page text in other languages. |
| Accessibility pass | S | Keyboard use and screen-reader labels throughout. |

## If there is time, roughly in this order

1. The known gaps in section 0.
2. Depth cache and templates. These change the most for the most people.
3. File browser with favourites, resume, the browser demo.
4. Scene timeline, metadata editor, home network mode, command line.
