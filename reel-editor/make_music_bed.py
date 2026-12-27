#!/usr/bin/env python3
"""Generate an original, royalty-free ambient-electronic music bed (no samples).
Usage: python make_music_bed.py out.wav --seconds 26 --bpm 96
Pad chords (Am-F-C-G) + soft sub kick + filtered noise shimmer, stereo 48 kHz."""
import argparse
import numpy as np
import wave

p = argparse.ArgumentParser()
p.add_argument("out")
p.add_argument("--seconds", type=float, default=26.0)
p.add_argument("--bpm", type=float, default=96.0)
a = p.parse_args()

SR = 48000
n = int(a.seconds * SR)
t = np.arange(n) / SR
beat = 60.0 / a.bpm
rng = np.random.default_rng(7)

def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12)

# chord progression: Am, F, C, G (2 bars each at this bpm)
chords = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]
bar = beat * 4
pad = np.zeros((n, 2))
for i in range(int(np.ceil(a.seconds / (bar * 2))) + 1):
    notes = chords[i % 4]
    start = int(i * bar * 2 * SR)
    length = min(int(bar * 2 * SR * 1.1), n - start)
    if length <= 0:
        break
    tt = np.arange(length) / SR
    env = np.minimum(1, tt / 0.8) * np.exp(-np.maximum(0, tt - bar * 2) * 0.8)
    for k, m in enumerate(notes):
        f = midi(m)
        detune = 1 + (k - 1) * 0.002
        sig = (np.sin(2 * np.pi * f * tt) + 0.5 * np.sin(2 * np.pi * f * detune * 2 * tt)) * 0.12
        pan = [-0.3, 0.0, 0.3][k]
        pad[start:start + length, 0] += sig * env * (1 - pan) / 2
        pad[start:start + length, 1] += sig * env * (1 + pan) / 2

# soft sub kick on every beat, 60 Hz decaying sine
kick = np.zeros(n)
kl = int(0.35 * SR)
kt = np.arange(kl) / SR
kick_shape = np.sin(2 * np.pi * (60 * np.exp(-kt * 10) + 40) * kt) * np.exp(-kt * 9) * 0.5
for i in range(int(a.seconds / beat) + 1):
    s = int(i * beat * SR)
    if s + kl <= n:
        kick[s:s + kl] += kick_shape

# shimmer: high-passed noise swelling on each bar
noise = rng.standard_normal(n) * 0.02
k2 = np.ones(int(0.05 * SR)) / int(0.05 * SR)
noise = np.convolve(noise, k2, mode="same") - np.convolve(noise, np.ones(int(0.5 * SR)) / int(0.5 * SR), mode="same")
swell = 0.5 + 0.5 * np.sin(2 * np.pi * t / bar)
shimmer = noise * swell

mix = pad * 0.9 + kick[:, None] * 0.9 + shimmer[:, None] * np.array([[1, 1]]) * 0.6
# fades
fi, fo = int(1.0 * SR), int(1.2 * SR)
mix[:fi] *= np.linspace(0, 1, fi)[:, None]
mix[-fo:] *= np.linspace(1, 0, fo)[:, None]
peak = np.max(np.abs(mix))
mix = mix / peak * 0.8
pcm = (mix * 32767).astype("<i2")
with wave.open(a.out, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes(pcm.tobytes())
print("wrote", a.out, f"{a.seconds:.1f}s")
