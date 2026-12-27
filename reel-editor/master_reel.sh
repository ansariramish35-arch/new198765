#!/usr/bin/env bash
# Final master for the reel: grade + denoise + sharpen, music bed ducked under the
# original audio, two-pass EBU R128 loudness to -14 LUFS, Instagram-ready H.264/AAC.
# Usage: master_reel.sh stab.mp4 source.mp4 music.wav out.mp4 [trim_start] [length]
set -euo pipefail
FF="${FFMPEG:-ffmpeg}"
VID="$1"; SRC="$2"; MUSIC="$3"; OUT="$4"
START="${5:-0.4}"; LEN="${6:-25.6}"
FADE_OUT_ST=$(python3 -c "print(max(0, $LEN - 0.7))")
TMP=$(mktemp -d)
VCHAIN="fps=30,hqdn3d=2:1.5:5:5,eq=gamma=1.18:brightness=0.03:contrast=1.06:saturation=1.08,colorbalance=rs=0.02:gs=0.0:bs=-0.03:rm=0.02,cas=0.35,fade=t=in:st=0:d=0.25,fade=t=out:st=${FADE_OUT_ST}:d=0.7,format=yuv420p[v]"
AVOICE="[1:a]atrim=start=0:duration=${LEN},asetpts=N/SR/TB,highpass=f=30,aformat=channel_layouts=stereo,asplit=2[voice_key][voice_mix]"
AMUSIC="[2:a]volume=0.6,atrim=duration=${LEN},asetpts=N/SR/TB,aformat=channel_layouts=stereo[m]"
DUCK="[m][voice_key]sidechaincompress=threshold=0.05:ratio=6:attack=15:release=350[md]"
MIX="[voice_mix][md]amix=inputs=2:duration=first:normalize=0:weights=1 0.8[mix]"
AFILT_BASE="${AVOICE};${AMUSIC};${DUCK};${MIX}"

# pass 1: measure loudness
$FF -hide_banner -nostats -i "$VID" -ss "$START" -i "$SRC" -i "$MUSIC" \
  -filter_complex "${AFILT_BASE};[mix]loudnorm=I=-14:TP=-1.5:LRA=9:print_format=json[aout]" \
  -map "[aout]" -vn -f null - 2> "$TMP/pass1.log"
JSON=$(sed -n '/{/,/}/p' "$TMP/pass1.log" | tail -n +1)
read -r MI MTP MLRA MTH TOFF < <(python3 - "$JSON" <<'PY'
import json,sys
d=json.loads(sys.argv[1])
print(d["input_i"], d["input_tp"], d["input_lra"], d["input_thresh"], d["target_offset"])
PY
)
# pass 2: apply measured values, encode final
$FF -y -hide_banner -loglevel error -i "$VID" -ss "$START" -i "$SRC" -i "$MUSIC" \
  -filter_complex "${VCHAIN};${AFILT_BASE};[mix]loudnorm=I=-14:TP=-1.5:LRA=9:measured_I=${MI}:measured_TP=${MTP}:measured_LRA=${MLRA}:measured_thresh=${MTH}:offset=${TOFF}:linear=true[aout]" \
  -map "[v]" -map "[aout]" -t "$LEN" \
  -c:v libx264 -preset slow -crf 17 -profile:v high -level 4.2 -pix_fmt yuv420p -r 30 -g 60 -bf 2 \
  -c:a aac -b:a 256k -ar 48000 -ac 2 -movflags +faststart "$OUT"
rm -rf "$TMP"
echo "wrote $OUT (measured input ${MI} LUFS -> target -14)"
