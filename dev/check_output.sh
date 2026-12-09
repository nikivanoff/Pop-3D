#!/usr/bin/env bash
# Inspect a Pop 3D output: frame count, duration, streams (codec/channels, stereo_mode tag)
# and where the first audio click lands (compare with the source's click time minus the start).
#   dev/check_output.sh "Videos/Pop 3D/scenes_preview_3D_anaglyph_GM.mkv"
for f in "$@"; do
  echo "== $f"
  echo -n "frames: "; ffprobe -v error -count_frames -select_streams v -show_entries stream=nb_read_frames -of csv=p=0 "$f"
  ffprobe -v error -show_entries format=duration:stream=codec_type,codec_name,channels:stream_tags=stereo_mode -of compact "$f"
  echo -n "first click ends at: "
  ffmpeg -nostats -i "$f" -map 0:a:0 -af silencedetect=n=-30dB:d=0.05 -f null - 2>&1 | grep -oE "silence_end: [0-9.]+" | head -1
done
