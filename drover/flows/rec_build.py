#!/usr/bin/env python3
"""Assemble a drover rec_start/rec_stop frame directory into a video.

    rec_build.py <rec-dir> <out.webm|out.mp4> [--size 1920x1080]

Frames are named <seq>_<cdp-timestamp>.jpg; each is held until the next
frame's timestamp (the last until end.txt), so a page that sat still for 8 s
stays on screen for 8 s. The viewport is letterboxed into --size. Runs the
host's ffmpeg, bounded by timeout.
"""
import os, subprocess, sys, tempfile

def main():
    a = sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    d, out = a[0], a[1]
    w, h = (a[a.index("--size") + 1] if "--size" in a else "1920x1080").split("x")
    fr = sorted(f for f in os.listdir(d) if f.endswith(".jpg"))
    if not fr:
        sys.exit("no frames in " + d)
    ts = [float(f.split("_", 1)[1][:-4]) for f in fr]
    st = os.path.join(d, "start.txt")
    if os.path.exists(st):
        ts[0] = min(ts[0], float(open(st).read()))     # hold frame 1 from the start, not from when it arrived
    end = float(open(os.path.join(d, "end.txt")).read()) if os.path.exists(os.path.join(d, "end.txt")) else ts[-1] + 1
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as lst:
        for i, f in enumerate(fr):
            dur = (ts[i + 1] if i + 1 < len(fr) else max(end, ts[i] + 0.04)) - ts[i]
            lst.write("file '%s'\nduration %.3f\n" % (os.path.abspath(os.path.join(d, f)), max(dur, 0.001)))
        lst.write("file '%s'\n" % os.path.abspath(os.path.join(d, fr[-1])))
    vf = "scale=%s:%s:force_original_aspect_ratio=decrease,pad=%s:%s:(ow-iw)/2:(oh-ih)/2:color=white,fps=30,format=yuv420p" % (w, h, w, h)
    codec = ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "32", "-row-mt", "1", "-deadline", "realtime", "-cpu-used", "8"] if out.endswith(".webm") else ["-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-tune", "stillimage", "-movflags", "+faststart"]
    r = subprocess.run(["timeout", "900", "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst.name, "-vf", vf] + codec + ["-an", out])
    os.unlink(lst.name)
    if r.returncode:
        sys.exit(r.returncode)
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out], capture_output=True, text=True)
    print("%s %d frames %.1fs" % (out, len(fr), float(p.stdout.strip() or 0)))

if __name__ == "__main__":
    main()
