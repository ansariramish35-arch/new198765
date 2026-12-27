#!/usr/bin/env python3
"""
reel_edit.py - one-command Instagram Reel finishing pipeline.

Takes a raw clip and produces a 1080x1920 (9:16), 30 fps, H.264/AAC MP4 with:
  * smart 9:16 fill/crop (or letterbox blur for landscape sources)
  * optional trim, speed ramp, and slow-zoom "punch-in"
  * colour grade presets (clean / warm / cinematic / bw / vivid)
  * sharpening + gentle denoise
  * hook text card in the first seconds (safe-zone aware)
  * burned-in SRT captions placed above Instagram's bottom UI
  * audio: optional music bed with ducking, EBU R128 loudness at -14 LUFS
  * fade in/out, faststart for instant playback

Usage:
  python reel_edit.py input.mp4 -o out/reel.mp4 --preset cinematic \
      --hook "Stop scrolling. Watch this." --captions subs.srt --speed 1.0
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

W, H, FPS = 1080, 1920, 30
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
FONT_BOLD = f"{FONT_DIR}/DejaVuSans-Bold.ttf"

GRADES = {
    # eq: contrast, saturation, brightness, gamma ; extra: colorbalance / hue
    "clean":     "eq=contrast=1.04:saturation=1.05:brightness=0.01",
    "warm":      "eq=contrast=1.06:saturation=1.12:brightness=0.015,colorbalance=rs=0.06:gs=0.02:bs=-0.06",
    "cinematic": "eq=contrast=1.12:saturation=0.9:gamma=0.97,colorbalance=rs=-0.04:bs=0.05:rh=0.02:bh=-0.03",
    "vivid":     "eq=contrast=1.08:saturation=1.3:brightness=0.02",
    "bw":        "hue=s=0,eq=contrast=1.15:brightness=0.01",
    "none":      "null",
}


def find_ffmpeg() -> str:
    """Prefer system ffmpeg, then the bundled imageio-ffmpeg binary."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        sys.exit("ffmpeg not found. pip install imageio-ffmpeg or install ffmpeg.")


def run(cmd: list[str], cwd: str | None = None) -> None:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(res.stderr[-4000:])
        sys.exit(f"ffmpeg failed (exit {res.returncode})")


def probe(ffmpeg: str, path: str) -> tuple[int, int, float]:
    """Return (width, height, duration) using ffmpeg's own -i output."""
    res = subprocess.run([ffmpeg, "-hide_banner", "-i", path], capture_output=True, text=True)
    import re
    text = res.stderr
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    if not m or not d:
        sys.exit(f"Could not read video info from {path}")
    dur = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3))
    return int(m.group(1)), int(m.group(2)), dur


def _ass_time(t: str) -> str:
    """SRT 00:00:01,500 -> ASS 0:00:01.50"""
    h, m, rest = t.strip().split(":")
    sec, ms = rest.split(",")
    return f"{int(h)}:{m}:{sec}.{int(ms) // 10:02d}"


def srt_to_ass(srt_file: str) -> str:
    """Convert an SRT into a styled ASS file sized for 1080x1920 reels.
    (Styling via ASS avoids libass font-lookup problems seen with force_style.)"""
    import re
    text = Path(srt_file).read_text(encoding="utf-8-sig")
    style = ("Style: Cap,DejaVu Sans,54,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
             "-1,0,0,0,100,100,0,0,1,4,0,2,60,60,470,1")
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        style, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    for b in blocks:
        rows = [r for r in b.splitlines() if r.strip()]
        for i, r in enumerate(rows):
            if "-->" in r:
                start, end = [x.strip() for x in r.split("-->")]
                body = "\\N".join(rows[i + 1:])
                lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Cap,,0,0,0,,{body}")
                break
    return "\n".join(lines) + "\n"


def wrap_text(text: str, width: int) -> str:
    """Greedy word-wrap so drawtext lines stay inside the 1080px frame."""
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(cur); cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines)


def atempo_chain(speed: float) -> list[str]:
    """atempo only accepts 0.5..2.0 per stage, so chain stages as needed."""
    stages, s = [], speed
    while s > 2.0:
        stages.append("atempo=2.0"); s /= 2.0
    while s < 0.5:
        stages.append("atempo=0.5"); s /= 0.5
    stages.append(f"atempo={s:.4f}")
    return stages


def build(args: argparse.Namespace) -> None:
    ffmpeg = find_ffmpeg()
    src = os.path.abspath(args.input)
    out = os.path.abspath(args.output)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    sw, sh, sdur = probe(ffmpeg, src)

    # Effective length of the finished reel (after trim, speed and optional cap)
    length = max(0.1, sdur - args.start) / args.speed
    if args.duration:
        length = min(length, args.duration)
    fade_out_start = max(0.0, length - args.fade_out)

    tmp = tempfile.mkdtemp(prefix="reel_")
    try:
        grade = GRADES[args.preset]
        polish = "hqdn3d=1.5:1.5:6:6,unsharp=5:5:0.7:5:5:0.0"
        punch = (f",zoompan=z='min(zoom+0.0008,1.12)':d=1:s={W}x{H}:fps={FPS}"
                 if args.punch_in else "")
        speed = f",setpts=PTS/{args.speed}" if args.speed != 1.0 else ""

        # ---- 9:16 framing -------------------------------------------------
        if sw / sh >= 1.0:
            # landscape / square source: blurred fill background + centred foreground
            framing = (
                "[0:v]split[bg][fg];"
                f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},boxblur=20:2[bgb];"
                f"[fg]scale={W}:-2:force_original_aspect_ratio=decrease[fgs];"
                "[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1"
            )
            chain = framing + speed + f",{grade},{polish}{punch}"
        else:
            # portrait source: fill and centre-crop to 1080x1920
            chain = (
                f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},setsar=1{speed}{punch},{grade},{polish}"
            )

        # ---- hook card (first N seconds, upper safe zone) -----------------
        if args.hook:
            hook_file = os.path.join(tmp, "hook.txt")
            Path(hook_file).write_text(wrap_text(args.hook, 20), encoding="utf-8")
            d = args.hook_seconds
            chain += (
                f",drawtext=fontfile={FONT_BOLD}:textfile={hook_file}:fontsize=72"
                f":fontcolor=white:box=1:boxcolor=black@0.45:boxborderw=28"
                f":line_spacing=10:x=(w-text_w)/2:y=h*0.13:enable='between(t,0,{d})'"
                f":alpha='if(lt(t,0.3),t/0.3,if(gt(t,{d}-0.3),({d}-t)/0.3,1))'"
            )

        # ---- captions (burned in, above Instagram's bottom UI) ------------
        if args.captions:
            ass_path = os.path.join(tmp, "captions.ass")
            Path(ass_path).write_text(srt_to_ass(args.captions), encoding="utf-8")
            chain += f",subtitles=captions.ass:fontsdir={FONT_DIR}"

        # ---- global fades --------------------------------------------------
        chain += f",fade=t=in:st=0:d=0.3,fade=t=out:st={fade_out_start:.3f}:d={args.fade_out}[vout]"

        # ---- audio ----------------------------------------------------------
        voice = []
        if args.speed != 1.0:
            voice += atempo_chain(args.speed)
        voice += [f"afade=t=in:st=0:d=0.3",
                  f"afade=t=out:st={fade_out_start:.3f}:d={args.fade_out}"]
        voice_graph = "[0:a]" + ",".join(voice)

        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        if args.start:
            cmd += ["-ss", str(args.start)]
        cmd += ["-i", src]
        if args.music:
            cmd += ["-stream_loop", "-1", "-i", os.path.abspath(args.music)]

        if args.music:
            # music bed ducked under the voice, then loudness-normalised
            afilter = (
                f"{voice_graph}[voice];"
                f"[1:a]volume={args.music_volume}[music];"
                "[music][voice]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
                "[voice][duck]amix=inputs=2:duration=first:normalize=0,"
                "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
        else:
            afilter = f"{voice_graph},loudnorm=I=-14:TP=-1.5:LRA=11[aout]"

        fc = f"{chain};{afilter}"
        cmd += ["-filter_complex", fc, "-map", "[vout]", "-map", "[aout]"]
        if args.duration:
            cmd += ["-t", str(args.duration)]
        cmd += [
            "-c:v", "libx264", "-preset", "slow", "-crf", str(args.crf),
            "-profile:v", "high", "-level", "4.2", "-pix_fmt", "yuv420p",
            "-r", str(FPS), "-g", str(FPS * 2), "-bf", "2",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", out,
        ]
        run(cmd, cwd=tmp)
        print(f"Wrote {out}  ({length:.1f}s, {W}x{H}, {FPS} fps)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Instagram Reel finishing pipeline")
    p.add_argument("input", help="source video")
    p.add_argument("-o", "--output", default="out/reel.mp4")
    p.add_argument("--preset", choices=list(GRADES), default="clean", help="colour grade")
    p.add_argument("--start", type=float, default=0.0, help="trim start (seconds)")
    p.add_argument("--duration", type=float, default=0.0, help="max output length (seconds, 0 = full)")
    p.add_argument("--speed", type=float, default=1.0, help="playback speed, e.g. 1.1 or 0.9")
    p.add_argument("--punch-in", action="store_true", help="slow zoom-in over the clip")
    p.add_argument("--hook", default="", help="hook text shown in the first seconds")
    p.add_argument("--hook-seconds", type=float, default=2.5)
    p.add_argument("--captions", default="", help="SRT file to burn in")
    p.add_argument("--music", default="", help="optional background music file")
    p.add_argument("--music-volume", type=float, default=0.35)
    p.add_argument("--fade-out", type=float, default=0.5)
    p.add_argument("--crf", type=int, default=18, help="quality (lower = better, 16-20 typical)")
    args = p.parse_args()
    if not os.path.exists(args.input):
        sys.exit(f"input not found: {args.input}")
    build(args)


if __name__ == "__main__":
    main()
