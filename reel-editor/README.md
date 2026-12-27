# Instagram Reel Editor

One-command finishing pipeline for 9:16 Instagram Reels.

Output: **1080×1920, 30 fps, H.264 High 4.2 (yuv420p), AAC 48 kHz stereo, −14 LUFS**, faststart.

## Install

```bash
python3 -m venv .venv-editor && . .venv-editor/bin/activate
pip install -r reel-editor/requirements.txt
```

`imageio-ffmpeg` bundles a static ffmpeg, so no apt/system package is needed.
If you have a system ffmpeg on PATH, the script uses that instead.

## Use

```bash
python reel-editor/reel_edit.py raw.mp4 -o out/reel.mp4 \
  --preset cinematic --hook "Stop scrolling. Watch this." \
  --captions subs.srt --punch-in

# trim 1s in, keep 15s, 1.1x speed, background music ducked under voice
python reel-editor/reel_edit.py raw.mp4 -o out/reel2.mp4 \
  --start 1 --duration 15 --speed 1.1 --music bgm.mp3 --music-volume 0.3
```

| Option | What it does |
|---|---|
| `--preset` | `clean`, `warm`, `cinematic`, `vivid`, `bw`, `none` colour grades |
| `--hook` / `--hook-seconds` | Auto-wrapped hook card in the upper safe zone (first 2.5s) |
| `--captions` | SRT file, burned in as styled captions above Instagram's bottom UI |
| `--punch-in` | Slow 12% zoom over the clip |
| `--speed` | Playback speed (voice pitch preserved via atempo) |
| `--music` | Music bed, sidechain-ducked under the voice |
| `--start` / `--duration` | Trim |
| `--crf` | Quality (default 18) |

Landscape or square sources get a blurred-fill background with the original centred.

## Limits

- Captions are not auto-generated. Write an SRT by hand, or export one from your
  transcription tool. Automatic speech-to-text models need Hugging Face access,
  which this sandbox does not have.
- Instagram caps Reels at 15 minutes and 1080×1920 is the recommended size.
