"""Background music generated in code (no copyrighted audio).

usage: python3 music_niche.py <out.wav> <seconds> <epic|playful>
"""
import sys

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

SR = 44100
rng = np.random.default_rng(11)


def lp(x, f):
    return sosfilt(butter(2, f, "low", fs=SR, output="sos"), x)


def hp(x, f):
    return sosfilt(butter(2, f, "high", fs=SR, output="sos"), x)


def note(f):  # midi -> Hz
    return 440.0 * 2 ** ((f - 69) / 12)


def add(buf, x, at):
    i = int(at * SR)
    if i >= len(buf):
        return
    x = x[: len(buf) - i]
    buf[i:i + len(x)] += x


def decay(n, tau):
    return np.exp(-np.arange(n) / SR / tau)


def epic(total):
    """Low drone + taiko-style war drums, D minor, 84 bpm."""
    n = int(total * SR)
    out = np.zeros(n, np.float32)
    t = np.arange(n) / SR
    beat = 60 / 84
    # drone: D2 + A2, slow swell
    chords = [(38, 45, 50), (34, 41, 46), (36, 43, 48), (33, 40, 45)]  # Dm Bb C Am
    bar = beat * 4
    for k in range(int(total / bar) + 1):
        ch = chords[(k // 2) % len(chords)]
        seg = int(bar * SR)
        st = np.arange(seg) / SR
        w = np.zeros(seg)
        for m in ch:
            f = note(m)
            w += np.sin(2 * np.pi * f * st) + 0.35 * np.sin(2 * np.pi * 2 * f * st + 0.3) \
                + 0.15 * np.sin(2 * np.pi * 3 * f * st)
        env = np.minimum(1, st / 0.6) * np.minimum(1, (bar - st) / 0.6)
        add(out, (w * env * 0.06).astype(np.float32), k * bar)
    # strings-like pad an octave up, filtered noise breath
    out += lp(rng.standard_normal(n), 300).astype(np.float32) * 0.015
    # drums
    hit_len = int(0.9 * SR)
    ht = np.arange(hit_len) / SR

    def taiko(f0, amp):
        f = f0 * (1 + 0.8 * np.exp(-ht / 0.03))
        ph = 2 * np.pi * np.cumsum(f) / SR
        body = np.sin(ph) * decay(hit_len, 0.28)
        click = lp(rng.standard_normal(hit_len), 1500) * decay(hit_len, 0.02)
        return ((body + 0.4 * click) * amp).astype(np.float32)

    pattern = [(0, 1.0), (1.5, 0.6), (2, 0.85), (3, 0.5), (3.5, 0.55)]
    start = 2 * bar  # drums enter after the intro
    k = 0
    while start + k * bar < total:
        for pos, amp in pattern:
            add(out, taiko(58, 0.45 * amp), start + k * bar + pos * beat)
        if k % 4 == 3:  # fill
            for j in range(4):
                add(out, taiko(80, 0.25 + 0.06 * j), start + k * bar + 3 * beat + j * beat / 4)
        k += 1
    # fade in / out
    fade = np.minimum(1, t / 2.0) * np.minimum(1, (total - t) / 2.5)
    return out * fade.astype(np.float32)


def playful(total):
    """Pizzicato-style plucks + soft kick and shaker, C major, 112 bpm."""
    n = int(total * SR)
    out = np.zeros(n, np.float32)
    t = np.arange(n) / SR
    beat = 60 / 112
    bar = beat * 4
    prog = [(48, [60, 64, 67, 72]), (53, [60, 65, 69, 72]), (55, [59, 62, 67, 71]), (48, [60, 64, 67, 64])]
    melody = [0, 2, 1, 3, 2, 1, 0, 2]

    def pluck(m, dur=0.35, amp=0.18):
        ln = int(dur * SR)
        st = np.arange(ln) / SR
        f = note(m)
        w = np.sin(2 * np.pi * f * st) + 0.3 * np.sin(2 * np.pi * 2 * f * st) + 0.1 * np.sin(2 * np.pi * 3 * f * st)
        return (w * decay(ln, 0.09) * amp).astype(np.float32)

    def kick(amp=0.35):
        ln = int(0.3 * SR)
        st = np.arange(ln) / SR
        f = 55 * (1 + 2.5 * np.exp(-st / 0.02))
        return (np.sin(2 * np.pi * np.cumsum(f) / SR) * decay(ln, 0.08) * amp).astype(np.float32)

    def shaker(amp=0.05):
        ln = int(0.08 * SR)
        return (hp(rng.standard_normal(ln), 6000) * decay(ln, 0.015) * amp).astype(np.float32)

    k = 0
    while k * bar < total:
        root, notes = prog[k % len(prog)]
        b0 = k * bar
        add(out, pluck(root - 12, 0.6, 0.22), b0)
        add(out, pluck(root - 12, 0.6, 0.18), b0 + 2 * beat)
        for i, idx in enumerate(melody):
            add(out, pluck(notes[idx] + (12 if (k % 4 == 3 and i > 4) else 0)), b0 + i * beat / 2)
        if k >= 1:
            for i in range(4):
                add(out, kick(), b0 + i * beat)
            for i in range(8):
                add(out, shaker(0.05 if i % 2 else 0.03), b0 + i * beat / 2)
        k += 1
    fade = np.minimum(1, t / 1.0) * np.minimum(1, (total - t) / 2.0)
    return out * fade.astype(np.float32)


if __name__ == "__main__":
    path, total, style = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    x = {"epic": epic, "playful": playful}[style](total)
    x = x / (np.abs(x).max() + 1e-9) * 0.8
    sf.write(path, x, SR)
    print("music", path, round(total, 1), style)
