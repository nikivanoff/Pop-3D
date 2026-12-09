#!/usr/bin/env bash
# Test sources for Pop 3D. Needs ffmpeg. Writes into ./testvids
#   scenes.mkv  3 scenes (cuts at 10s, 20s), DTS 5.1 with 440 Hz clicks at 10.5s and 25.0s, 720 frames @24
#   click.mkv   40s, DTS 5.1 click at 10.5s, plus an SRT subtitle track
#   click.mp4   same picture, E-AC3 5.1 (MP4-safe surround)
set -euo pipefail
mkdir -p testvids && cd testvids
printf '1\n00:00:01,000 --> 00:00:05,000\nHello\n' > s.srt
PAN="pan=5.1|FL=c0|FR=c0|FC=c0|LFE=c0|BL=c0|BR=c0"
ffmpeg -loglevel error -y -f lavfi -i "testsrc2=size=480x270:rate=24:duration=10" -f lavfi -i "mandelbrot=size=480x270:rate=24" \
  -f lavfi -i "smptebars=size=480x270:rate=24:duration=10" \
  -f lavfi -i "aevalsrc='if(between(t,10.5,10.7)+between(t,25.0,25.1),sin(2*PI*440*t),0)':s=48000:d=30" \
  -filter_complex "[1]trim=duration=10,setpts=PTS-STARTPTS[m];[0][m][2]concat=n=3:v=1:a=0[v];[3]$PAN[a]" \
  -map "[v]" -map "[a]" -c:v libx264 -preset veryfast -c:a dca -strict -2 scenes.mkv
ffmpeg -loglevel error -y -f lavfi -i "testsrc2=size=640x360:rate=24:duration=40" \
  -f lavfi -i "aevalsrc='if(between(t,10.5,10.7),sin(2*PI*440*t),0)':s=48000:d=40" -i s.srt \
  -filter_complex "[1]$PAN[a]" -map 0:v -map "[a]" -map 2 -c:v libx264 -preset veryfast -c:a dca -strict -2 -c:s srt click.mkv
ffmpeg -loglevel error -y -i click.mkv -map 0:v -map 0:a -c:v copy -c:a eac3 click.mp4
echo "made: $(ls)"
