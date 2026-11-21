#!/bin/sh
# Record a sidecar's screen with ffmpeg x11grab, as an OS-level alternative to
# browser_start_video_recording. The extension's tabCapture needs an activeTab
# grant that a debugger-driven sidecar never has.
# Usage: sidecar-screencast.sh <display e.g. :93> <seconds> <out.mp4 on host> [WxH+X,Y]
# The default crop is the page viewport of the sidecar's Chrome window
# (offset 10,153), which leaves out the tab strip and the "debugging this browser" bar.
# Pass 1920x1080+0,0 to record the whole screen.
set -e
D=$1; S=$2; OUT=$3; G=${4:-944x912+10,153}
C=${SIDECAR:-unibrowse-chromium-host}
SIZE=${G%%+*}; OFF=${G#*+}
docker exec "$C" sh -c 'command -v ffmpeg >/dev/null || apk add --no-cache ffmpeg >/dev/null'
T=/tmp/cast-$$.mp4
docker exec "$C" timeout $((S + 30)) ffmpeg -loglevel error -y -f x11grab -draw_mouse 1 -framerate 30 \
  -video_size "$SIZE" -i "$D+$OFF" -t "$S" -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p "$T"
docker cp "$C:$T" "$OUT" && docker exec "$C" rm -f "$T"
ls -l "$OUT"
