# Pop 3D

**Turn any 2D video into 3D, on your own computer.** Drop a video on the app, put your glasses on, move
three sliders until it looks right, and convert. Home movies, films, phone clips: anything ffmpeg can read.

Free and open source. Nothing is uploaded anywhere. It is given away as it is, with no support: see
[what to expect](#what-to-expect).

![The Pop 3D tuner: a frame in red-cyan 3D with strength, pop-out and edge sliders, and a strip of sample frames](docs/screenshots/tuner.png)

Pop 3D is a complete desktop app built around the open-source
[make-it-3d](https://github.com/thesarthakkumar/make-it-3d) converter by Sarthak Kumar. make-it-3d turns each
frame into a left and a right view; Pop 3D adds everything around that: the live tuner, per-scene settings,
green-magenta glasses, original-audio and subtitle handling, a queue, and a signed installer. See
[what Pop 3D adds](#what-pop-3d-adds) and [Credits](#credits).

## What you can watch it on

| You have | Choose | You get |
|---|---|---|
| Red-cyan paper glasses and any TV, monitor or projector | **Red-cyan glasses** (default) | Anaglyph video, red lens on the left eye |
| Green-magenta glasses and any screen | **Green-magenta glasses** | Anaglyph video with truer colour, green lens on the left eye |
| Any other two-colour glasses (red-green, amber-blue, an odd pair), or glasses that look washed out or doubled | **+ Calibrate new glasses** | Anaglyph video mixed for your own glasses on your own screen (see [Your own glasses](#your-own-glasses)) |
| A 3D projector | **3D projector** | Half side-by-side 1080p, gentler depth for big screens |
| A 3D TV | **3D TV** | Half side-by-side 1080p |
| A VR headset (Quest, Vision Pro player apps, Pico) | **VR headset** | Full side-by-side |

## Install

Pop 3D is for **Windows** today. **Mac: not ready yet**, see below.

You need about **3 GB of free disk** for the one-time setup, and ideally an NVIDIA GPU. It works on a plain
CPU, but slowly.

### Windows: the installer

Download **`Pop-3D-Setup-<version>.exe`** from the [latest release](../../releases/latest) and run it.

- No Python needed: Pop 3D brings its own. No admin rights needed: it installs for you only.
- It offers to install ffmpeg if you don't have it, and to add **Convert to 3D with Pop 3D** to the
  right-click menu of videos.
- Pop 3D appears in the Start menu and under *Installed apps*, where you can uninstall it.
- The installer and `Pop 3D.exe` are signed: Windows shows **Publisher: Nik Ivanoff**. For a new release
  Windows SmartScreen may still show a blue "Windows protected your PC" page until enough people have
  downloaded it; choose **More info**, check the publisher, then **Run anyway**.

### Windows or Linux from the source

You need:

- **Python 3.9 or newer.** Windows: `winget install Python.Python.3.12`
- **ffmpeg.** Windows: `winget install Gyan.FFmpeg` · Linux: `sudo apt install ffmpeg`

Then [download this repository](../../archive/refs/heads/main.zip), unzip it anywhere, and:

| | |
|---|---|
| **Windows** | Double-click **`Pop 3D.bat`** |
| **Linux** | `python3 pop3d.py` |

Pop 3D opens in its own window. From the source, the very first start takes about a minute while it sets
that window up; a small terminal shows the progress. On Windows it then closes by itself, and the installed
Windows app skips this step.

### Mac: not ready yet

The Mac version isn't offered yet. The code and a launcher are in this repository and early trial runs on
Apple Silicon worked, but it hasn't had the hands-on testing the Windows version has, and there is no Mac
installer. It will follow as time permits, with no date. If you try it from the source anyway, you are on
your own.

![The Pop 3D start screen: a large drop area with 3D glasses, and the three steps Tune, Preview, Convert](docs/screenshots/start.png)

The first video you add triggers a second one-time setup: it downloads the converter, PyTorch and the depth
model (1 to 3 GB in total), and shows what it is doing. After that everything starts straight away.

Running from the source on Windows, click **Add Pop 3D to the Start menu** at the bottom of the window to
get a normal app shortcut that starts with no terminal at all. The installer does this for you.

Prefer a browser tab? Run `python pop3d_app.py --browser` (or `python pop3d.py`) and use
`http://127.0.0.1:8765/`. If the app window can't be set up on your system, Pop 3D does this by itself.

## How to use it

![The Pop 3D main window: a video card with a thumbnail, its details, the glasses choice and three numbered steps, and the activity list](docs/screenshots/main.png)

**Add a video.** Drop it anywhere on the window or click **Choose videos**. Videos are used where they are:
nothing is copied, even for a 40 GB film. The card shows a frame from the video and what the file is: picture
size, frame rate, length, video format, audio tracks and subtitles. You can also drag videos onto the
`Pop 3D.bat` icon. (In browser-tab mode, dropped files are copied into Pop 3D's data folder, because a
browser can't tell Pop 3D where a file lives.)

**1. Tune the 3D.** Pop 3D picks 8 frames from across the video and works out their depth. Put your glasses
on and move the sliders; the picture updates instantly.

- **3D strength**: how far apart the two eyes' pictures are. Lower it for a big screen.
- **Pop-out**: how much of the scene sits in front of the screen rather than behind it.
- **Edge smoothing**: hides halos around people. 0 is sharpest.
- **Swap eyes**: tick it if the depth looks inside-out.
- **Whole video / This scene only**: tune the whole video first. If one scene looks off, pick a frame from it
  and switch to "This scene only" to give just that scene its own settings. The scene's start and end are
  found from the video's cuts.
- **Add 8 more frames**, or type a time such as `1:12:30` to add a particular moment.
- **← →** step through frames, **Full screen** fills the display, **Depth** shows what the converter sees.

| Green-magenta | The depth map |
|---|---|
| ![The same frame rendered for green-magenta glasses](docs/screenshots/tuner-green-magenta.png) | ![The depth map for the frame: near is white, far is black](docs/screenshots/tuner-depth.png) |

**2. Preview a clip** (optional). Renders a short clip with sound using your tuned settings, from the start
time and length under Options. Check it on the real screen before committing to a long render.

**3. Convert whole video.** Renders everything, scene by scene where you tuned scenes, and joins the parts
with no dropped or repeated frames. Jobs queue up under **Activity**, show progress and time left, and can be
cancelled. When one finishes, **Play** opens it in your video player and **Show in folder** finds the file.

Finished files go to `Videos\Pop 3D` (`Movies/Pop 3D` on a Mac). File names follow what players expect:
`name_3D_anaglyph`, `name_3D_anaglyph_GM`, `name.3D.HSBS` (Kodi) and `name_3D_LRF_Full_SBS` (Skybox, DeoVR).
Glasses you calibrated add their name: `name_3D_anaglyph_red-green-on-living-room-tv`.

**Your tuning is remembered.** Settings, per-scene overrides, the glasses choice and the sample frames are
saved per video. Reload the page, restart Pop 3D or add the same video again next week and they come back.

## Your own glasses

The two built-in choices use Eric Dubois's colour matrices, made for typical red-cyan and green-magenta
lenses. Real glasses vary from brand to brand, and the screen's colours matter as much as the lenses, so a
pair can look washed out, doubled (ghosting) or brighter in one eye. **+ Calibrate new glasses** on a video's
card (or **Calibrate new glasses** in the tuner) tunes the colour mixing to your pair on your screen:

Open it on the screen you'll watch on, set up the way you watch films, then:

1. **Your glasses.** Pick the colour over each eye. For unusual or off-brand lenses you can tick a short extra
   check: one eye at a time, tap the grey square that looks as bright as a red, a green and a blue patch.
2. **Match the picture.** The original picture sits next to its 3D version. Look at the original without
   glasses, then at the 3D one with them, and move **Brightness** until they feel about as bright. Then wink
   each eye and move the balance slider toward the eye that sees it darker. If you see double edges, an
   optional extra step fixes them: one eye at a time, slide until the word meant for the other eye fades.
3. **Depth.** A ten-second film scene plays in 3D with your settings. Raise **3D strength** until the depth
   feels good, lower it if your eyes strain, and use **Pop-out** to bring things in front of the screen.
   These become the starting depth for videos you watch with these glasses.
4. **Name and save.**

When you open it from the tuner, step 2 uses a frame of your own video. It takes about two minutes; you judge
everything by eye with the glasses on, and the result is only as good as those judgements. Render a short preview and check it on the real screen. Some lenses can't show full colour
whatever the settings: **red-green glasses block blue in both eyes**, so with them calibration aims for a
clean, evenly bright picture close to black-and-white. Red-cyan and green-magenta pairs can keep more colour.

Your glasses then appear under "Watch it with" on every video and in the tuner, and become the starting choice
for videos you haven't tuned yet (Pop 3D remembers the glasses you last chose). Wherever they're in use, the card
and the tuner say **✓ Calibrated** with your brightness and starting depth; the built-in pairs say they're
standard colours. If you started calibrating from the tuner, **Back to tuning the 3D** takes you straight back
into it with the new glasses on. A video you had already tuned keeps its own depth until you press
**Reset to calibrated depth**. Each one also has a
**glasses code**, a line of text holding the whole profile, which you can copy, keep, or give to someone with
the same glasses. Paste one under **I have a glasses code** on the calibration page. Nothing is stored online.

| Your glasses | Match the picture | Depth |
|---|---|---|
| ![Choosing the lens colour for each eye on a phone, with a note that red and green lenses block blue](docs/screenshots/calibrate-lenses.png) | ![A film frame next to its 3D version, with Brightness and balance sliders](docs/screenshots/calibrate-match.png) | ![A short film scene playing in 3D on a phone, with 3D strength and pop-out sliders](docs/screenshots/calibrate-depth.png) |

The scene in the depth step is from *Tears of Steel* (see [Credits](#credits)).

## Sound and subtitles

- The **original audio is copied untouched** by default: 5.1 and 7.1, Dolby Atmos, DTS, TrueHD and every
  language track stay exactly as they were.
- If the source has DTS, TrueHD, PCM or FLAC, the output is an **.mkv** (an MP4 can't hold those without
  re-encoding) and **subtitles come along** too.
- Choose **AAC stereo-safe** under Options if a player won't play the original (some VR headsets).
- If a track can't be copied, Pop 3D falls back to AAC by itself and tells you.

## Options

Under **More options** on each card: start time, preview length, exact strength / pop-out / edge values, the depth
model (**Steady**, the default, or **Fast**, about 3x quicker with more shimmer), audio handling and swap eyes.

From a terminal:

```
python pop3d_app.py [videos ...] [--port 8765] [--out FOLDER] [--browser] [--shortcut]
python pop3d.py     [videos ...] [--port 8765] [--out FOLDER] [--no-browser]     (browser tab only)
```

| Environment variable | What it changes |
|---|---|
| `POP3D_HOME` | Where Pop 3D keeps its data (default `%LOCALAPPDATA%\pop3d`, or `~/.cache/pop3d`) |
| `MAKE3D_SCRIPTS` | Use a make-it-3d `scripts` folder you already have instead of downloading one |
| `MAKE3D_ENV` | Where make-it-3d puts its Python environment and model |

## Privacy and what's stored

- The page only listens on `127.0.0.1` and refuses requests from other sites. Your videos never leave the computer.
- The only downloads are the one-time setup: the converter from GitHub, PyTorch, and the depth model. Once the depth model is on
  your disk, conversions run without contacting the internet at all.
- The data folder holds sample frames (`samples`), saved tuning (`tuning.json`), your calibrated glasses
  (`profiles.json`), the app window's own small
  Python environment (`app-env`), a log (`pop3d.log`) and, in browser-tab mode only, copies of dropped files
  (`uploads`). The ✕ on a card removes the video from the list and deletes its copy if there is one.

## Good to know

- Depth is estimated, so this is a conversion, not native 3D. People and faces convert best; hair, branches
  and fences can shimmer.
- Anaglyph mutes colours, especially red with red-cyan glasses. That is the glasses, not the file.
- **HDR** sources aren't tone-mapped yet and can look washed out. The card warns you.
- **Variable frame rate** footage (some phones) is converted at a constant rate, so sound may drift on long
  clips. The card warns you.
- A full film is a long render: expect hours, depending on your GPU.
- Windows is the tested platform. Linux runs the same code but has had little use. The Mac version is not
  ready yet (see [Install](#install)).
- Only convert videos you have the right to use.

**If something goes wrong**

| Problem | Fix |
|---|---|
| "ffmpeg isn't installed" | Install it (see Install), then open a new terminal or double-click the launcher again |
| "Python was not found" | Install Python and tick "Add python.exe to PATH" |
| The app window doesn't appear | Look at `pop3d.log` in the data folder, or run `python pop3d_app.py --browser` |
| Closing the window asks about a conversion | A video is still converting; closing stops it |
| Port 8765 is used by another program | Start with `python pop3d_app.py --port 8766` |
| Setup failed | The error is shown on the page. It is usually a dropped download; add the video again to retry |

## What Pop 3D adds

make-it-3d is a converter you drive by asking Claude Code or typing a command. Pop 3D downloads a pinned,
unedited copy of it and builds an app around it:

| | make-it-3d | Pop 3D |
|---|---|---|
| How you use it | Claude Code plugin or command line | A desktop app: double-click, drag and drop |
| Choosing settings | Set flags, render, look, repeat | Live tuner on real frames, instant feedback |
| Per-scene settings | One setting for the whole video | Any scene can have its own; joined frame-exactly |
| Glasses | Red-cyan | Red-cyan, green-magenta, and any pair you calibrate |
| Audio | Re-encoded | Original tracks copied untouched, AAC as an option or fallback |
| Subtitles | Not carried over | Carried over in MKV |
| Several videos | One command each | A queue with progress, time left, cancel, play and show in folder |
| Previews | Start and duration flags | One click, with sound, using the tuned settings |
| Remembering your work | No | Tuning and sample frames saved per video |
| File details | No | Thumbnail, picture size, frame rate, length, formats, audio tracks, HDR and VFR warnings |

What is Pop 3D's own work, for the curious:

- **The live tuner.** A second stereo renderer written in JavaScript, so sliders update a real frame instantly
  in the app. It follows the converter's method and is checked against it pixel by pixel
  (`dev/parity_check.py`).
- **The frame sampler** (`pop3d_sample.py`). Picks frames across the video, runs the depth model once for all
  of them, and finds the scene cuts around each one.
- **Per-scene rendering.** The video is planned as sections with their own settings, rendered separately and
  joined with no dropped or repeated frames.
- **Green-magenta 3D.** make-it-3d renders red-cyan only. Pop 3D supplies the green-magenta colour matrices
  to it when it runs (`pop3d_run.py`), without editing its files.
- **Glasses calibration** (`calibrate.html`, `pop3d_glasses.py`). A short test on your own screen and a
  least-squares solver, after Dubois's method, that turns what you saw into colour matrices for your glasses,
  plus a brightness lift and a default depth for them.
- **Audio and subtitles.** The converter's own audio step is switched off; Pop 3D copies the original tracks
  and subtitles into the result itself, and picks MP4 or MKV to suit them.
- **The app.** Local server, job queue, saved tuning per video, file details, desktop window, and the Windows
  launcher and installer.

About 2,000 lines of Python and of the page's HTML, CSS and JavaScript, all in this repository.

## Credits

- **[make-it-3d](https://github.com/thesarthakkumar/make-it-3d)** by Sarthak Kumar (MIT): the 2D-to-3D
  converter. Pop 3D downloads a pinned copy (v0.3.0) and leaves its files unedited.
- **[Video Depth Anything](https://github.com/DepthAnything/Video-Depth-Anything)** and
  **[Depth Anything V2](https://github.com/DepthAnything/Depth-Anything-V2)** (Apache-2.0, Small models): the depth estimation.
- **Eric Dubois**: the least-squares anaglyph colour matrices, red-cyan and green-magenta, and the
  least-squares method the glasses calibration follows.
- **[Tears of Steel](https://mango.blender.org)**, (CC) Blender Foundation | mango.blender.org, licensed
  [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/): a ten-second excerpt, without sound, is the
  scene in the calibration's depth step (`assets/calibrate-clip.mp4`, the picture with its depth video below
  it, made by the converter's depth model).
- **[ffmpeg](https://ffmpeg.org)**: reading, encoding and muxing.
- **[pywebview](https://pywebview.flowrl.com)** (BSD-3-Clause): the app window.

See [NOTICE](NOTICE) for the licence texts.

## What to expect

Pop 3D is a free gift, shared as it is. Please read this before you rely on it.

- **No support.** There is no help desk and no promise of an answer to questions, issues or messages. This
  page and [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) are the documentation.
- **No promises.** It worked on the machines it was tried on. It may not work on yours, and a bug may stay
  unfixed. There is no schedule for fixes, updates or new features.
- **Spare-time project.** Development is not a priority and happens only when there is spare time for it.
  That can mean long quiet periods.
- **No warranty.** As the [licence](LICENSE) says, you use it at your own risk. Keep your original videos;
  Pop 3D never changes them, but your results are yours to check.

## Contributing

Contributions may be considered, with the same caveat: reviews happen in spare time, so a pull request can
wait a long while, and it may be declined or left unanswered. To give one its best chance:

- Keep it small and about one thing.
- Say what you tested and on which system. [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) has the test steps.
- For anything large, open an issue first to ask whether it fits, before you spend your time on it.

The licence lets you fork Pop 3D and take it wherever you like. That is the quickest way to get a change
you need.

## More

- [ROADMAP.md](ROADMAP.md): ideas, not commitments.
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): how it works inside, and how to test changes.

## Licence

[MIT](LICENSE). Use it, change it, share it.
