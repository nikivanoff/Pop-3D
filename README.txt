POP 3D
======
Turn any 2D video into 3D. Drop it on a page, tune the 3D with your glasses on, convert.
Everything runs on your computer. Full guide with pictures: README.md
Free, as it is: no support, no warranty, no promise of updates.

Installed with the Windows installer? Open Pop 3D from the Start menu; the rest of this
section is for running from the source files.

You need: Python 3.9+ and ffmpeg (Windows: winget install Gyan.FFmpeg).

Windows: double-click "Pop 3D.bat". Pop 3D opens in its own window. Drop a video on it.
         The first start takes about a minute to set the window up.
         You can also drag video files straight onto the .bat icon.
Linux:   python3 pop3d_app.py   (or python3 pop3d.py for a browser tab)
Mac:     not ready yet. It will follow as time permits, with no date.

Each video gets three steps:
  1 TUNE THE 3D   Starts preparing 8 frames from across the video as soon as you drop it.
                  Put your glasses on (red-cyan or green-magenta) and move the sliders (3D strength, pop-out,
                  edge smoothing). The picture updates instantly; arrow keys step through frames.
                  "Whole video" changes the settings everywhere. Pick a frame that looks off and
                  switch to "This scene only" to give just that scene its own settings; the scene's
                  start and end are found from the video's cuts. Add more frames, or type a time
                  to add a particular moment. Click Done.
  2 PREVIEW A CLIP  Optional: a short clip with sound, using your tuned settings.
  3 CONVERT         Renders the whole video, scene by scene where you tuned scenes, and joins it.
Red-cyan is the default. Projector, 3D TV and VR are under "Other 3D screens".
Other glasses, or glasses that look washed out or doubled: "+ Calibrate new glasses" on a card
runs a two-minute test on the screen you watch on: pick your lens colours, make the 3D picture
as bright as the original next to it, then set the depth on a short film scene. It saves the
result for your pair. You judge it by eye; red-green glasses block blue, so with them expect a
clean picture, not full colour. The film scene is from Tears of Steel,
(CC) Blender Foundation | mango.blender.org, CC BY 3.0 (see NOTICE).
Finished files go to Videos\Pop 3D (Movies on a Mac).
Tuned settings and the sample frames are saved per video: reload the page, restart Pop 3D
or add the same video again later and they come back.
Each video's card shows what it is: picture size, frame rate, length, video format and audio tracks.

AUDIO
  By default the original audio tracks are copied untouched: 5.1/7.1, Atmos, DTS, TrueHD
  and all language tracks stay as they were. If the source has DTS, TrueHD, PCM or FLAC,
  the output is an .mkv (MP4 can't hold those without re-encoding) and subtitles come along.
  Pick "AAC stereo-safe" under Options if a player (some VR headsets) won't play the original.

The first job runs a one-time setup: PyTorch plus the depth model (1-3 GB download).
The 3D conversion is the open-source make-it-3d converter by Sarthak Kumar (MIT licence).
Pop 3D downloads a pinned copy from github.com/thesarthakkumar/make-it-3d, or reuses the
Claude Code plugin if you have it installed.

In the app window your videos are used where they are; nothing is copied. Only in browser-tab mode are
dropped files copied to Pop 3D's data folder (Windows: %LOCALAPPDATA%\pop3d\uploads); the X on a card
deletes that copy.
Only convert videos you have the right to use.
