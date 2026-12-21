"""Cinematic fight short: speed ramps, impact shakes/flashes, synced SFX, crowd bed, sparse narration.

usage: python3 render_pelea.py <niche_dir> <work_dir> <out.mp4> [preview]
  work_dir: clips/<files> (72 fps recommended), vo/<id>.wav + vo/voice_meta.json, sfx/*.mp3, music.wav
"""
import json
import os
import subprocess
import sys

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.signal import butter, resample_poly, sosfilt

NICHE, WORK, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
PREVIEW = len(sys.argv) > 4 and sys.argv[4] == "preview"
W, H, SR = 1080, 1920, 44100
FPS = int(os.environ.get("FPS", "60"))
FONT_BLACK = "/usr/share/fonts/opentype/inter/Inter-Black.otf"
WHITE, BLACK = (255, 255, 255), (0, 0, 0)

cfg = json.load(open(f"{NICHE}/config.json"))
ACC = tuple(cfg["accent"])


def load_audio(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, np.float32).copy()


# ---------------------------------------------------------------- sources
src = {}
for key, name in cfg["clips"].items():
    path = f"{WORK}/clips/{name}"
    sw, sh = map(int, subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=width,height", "-of", "csv=p=0", path],
                                     capture_output=True, text=True).stdout.strip().split(","))
    num, den = map(int, subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                        "stream=r_frame_rate", "-of", "csv=p=0", path],
                                       capture_output=True, text=True).stdout.strip().split("/"))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True).stdout
    src[key] = {"frames": np.frombuffer(raw, np.uint8).reshape(-1, sh, sw, 3), "fps": num / den,
                "w": sw, "h": sh, "audio": load_audio(path)}

# ---------------------------------------------------------------- timeline
shots, t = [], 0.0
for k, (key, a, b, dur, z0, z1, cx, cy) in enumerate(cfg["shots"]):
    shots.append({"i": k, "key": key, "a": a, "b": b, "t0": t, "t1": t + dur, "z0": z0, "z1": z1, "cx": cx, "cy": cy})
    t += dur
TOTAL = t


def out_time(shot_i, src_t):
    s = shots[shot_i]
    return s["t0"] + (src_t - s["a"]) / (s["b"] - s["a"]) * (s["t1"] - s["t0"])


impacts = [(out_time(si, st), name, strength) for si, st, name, strength in cfg["impacts"]]
HITS = [(tt, s) for tt, _, s in impacts if s > 0]
print(f"total {TOTAL:.2f}s, impacts at {[round(x[0], 2) for x in impacts]}", flush=True)

meta = {m["id"]: m for m in json.load(open(f"{WORK}/vo/voice_meta.json"))}
voice = []
for si, off, vid, _ in cfg["voice"]:
    t0 = shots[si]["t0"] + off
    voice.append({"id": vid, "t0": t0, "sents": [{"start": t0 + s["start"], "end": t0 + s["end"], "text": s["text"]}
                                                  for s in meta[vid]["sentences"]]})

chunks = []
for v in voice:
    for se in v["sents"]:
        words = se["text"].split()
        wts = np.array([len(w.strip(".,¿?¡!:")) + 2.5 for w in words], float)
        edges = se["start"] + np.concatenate([[0], np.cumsum(wts)]) / wts.sum() * (se["end"] - se["start"])
        i = 0
        while i < len(words):
            j = min(len(words), i + 3)
            if len(words) - j == 1:
                j += 1
            chunks.append((edges[i], edges[j], words[i:j], [(edges[q], edges[q + 1]) for q in range(i, j)]))
            i = j

# ---------------------------------------------------------------- drawing helpers
_fc, _tc = {}, {}


def font(size):
    if size not in _fc:
        _fc[size] = ImageFont.truetype(FONT_BLACK, size)
    return _fc[size]


def text_img(text, size, fill=WHITE, stroke=10, max_w=1000):
    key = (text, size, fill, stroke, max_w)
    if key in _tc:
        return _tc[key]
    f = font(size)
    while f.getbbox(text, stroke_width=stroke)[2] > max_w and size > 30:
        size -= 4
        f = font(size)
    l, tp, r, b = f.getbbox(text, stroke_width=stroke)
    pad = 24
    im = Image.new("RGBA", (r - l + pad * 2, b - tp + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((pad - l + 5, pad - tp + 8), text, font=f, fill=(0, 0, 0, 190),
                            stroke_width=stroke, stroke_fill=(0, 0, 0, 190))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(7)))
    ImageDraw.Draw(im).text((pad - l, pad - tp), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=BLACK)
    _tc[key] = im
    return im


def paste_center(canvas, im, cx, cy, scale=1.0):
    if abs(scale - 1.0) > 1e-3:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BICUBIC)
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))


def ease_out_back(x):
    x = min(max(x, 0), 1)
    return 1 + 2.70158 * (x - 1) ** 3 + 1.70158 * (x - 1) ** 2


# cinematic grade: vignette + gradients for text
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
r2 = ((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H / 2) / (H * 0.75)) ** 2
VIG = np.clip(1 - 0.55 * r2, 0.25, 1)[..., None]
grad = np.clip((yy[:, :1] / H - 0.6) / 0.4, 0, 1) ** 1.4 * 0.5
VIG = (VIG * (1 - grad)[..., None]).astype(np.float32)
del yy, xx, r2


def frame_at(key, st, zoom, cx, cy):
    s = src[key]
    fr = s["frames"]
    pos = min(max(st * s["fps"], 0), len(fr) - 1)
    i0 = int(pos)
    a = pos - i0
    i1 = min(i0 + 1, len(fr) - 1)
    ch = s["h"] / zoom
    cw = ch * W / H
    x0 = min(max(cx * s["w"] - cw / 2, 0), s["w"] - cw)
    y0 = min(max(cy * s["h"] - ch / 2, 0), s["h"] - ch)
    box = (x0, y0, x0 + cw, y0 + ch)
    f = np.asarray(Image.fromarray(fr[i0]).resize((W, H), Image.LANCZOS, box=box), np.float32)
    if a > 0.05 and i1 != i0:
        g = np.asarray(Image.fromarray(fr[i1]).resize((W, H), Image.LANCZOS, box=box), np.float32)
        f = f * (1 - a) + g * a
    # teal/orange film grade + contrast
    lum = f.mean(axis=2, keepdims=True)
    f = (f - lum) * 1.18 + lum
    f = (f - 128) * 1.12 + 128
    shadow = np.clip(1 - lum / 140, 0, 1)
    f = f + shadow * np.array([-6, 4, 12], np.float32) + (1 - shadow) * np.array([10, 3, -8], np.float32)
    return f * VIG


def shot_at(t):
    for s in shots:
        if s["t0"] <= t < s["t1"]:
            return s
    return shots[-1]


rng = np.random.default_rng(3)
SHAKE = rng.standard_normal((4096, 2))


def render(t):
    s = shot_at(t)
    p = (t - s["t0"]) / (s["t1"] - s["t0"])
    st = s["a"] + (s["b"] - s["a"]) * p
    zoom = s["z0"] + (s["z1"] - s["z0"]) * p
    cx, cy = s["cx"], s["cy"]
    flash = 0.0
    for ht, strength in HITS:
        d = t - ht
        if 0 <= d < 0.6:
            k = strength * np.exp(-d / 0.12)
            idx = int(t * 90) % 4096
            cx += SHAKE[idx, 0] * 0.018 * k
            cy += SHAKE[idx, 1] * 0.018 * k
            zoom *= 1 + 0.07 * k
            flash = max(flash, 0.55 * strength * max(0, 1 - d / 0.12))
    arr = frame_at(s["key"], st, max(1.0, zoom), cx, cy)
    if s["i"] in cfg["suspense"]:  # desaturate + darken for suspense
        lum = arr.mean(axis=2, keepdims=True)
        arr = (arr * 0.45 + lum * 0.55) * 0.85
    canvas = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")

    for si, a, b, lines in cfg["texts"]:
        t0 = shots[si]["t0"] + a
        if t0 <= t < shots[si]["t0"] + b:
            lt = t - t0
            for j, line in enumerate(lines):
                d = j * 0.25
                if lt > d:
                    col = ACC if j == len(lines) - 1 else WHITE
                    paste_center(canvas, text_img(line, 150, col, 11), W / 2, 330 + j * 175,
                                 scale=max(0.05, ease_out_back((lt - d) / 0.3)))

    for c in chunks:
        if c[0] <= t < c[1] + 0.08:
            active = 0
            for i, (ws, _) in enumerate(c[3]):
                if t >= ws:
                    active = i
            ims = [text_img(w.upper(), 92, ACC if i == active else WHITE, 10) for i, w in enumerate(c[2])]
            gap = -24
            tw = sum(im.width for im in ims) + gap * (len(ims) - 1)
            sc = min(1.0, 1010 / tw) * (1 + 0.08 * max(0, 1 - (t - c[0]) / 0.12))
            x = W / 2 - tw * sc / 2
            for im in ims:
                paste_center(canvas, im, x + im.width * sc / 2, 1450, scale=sc)
                x += (im.width + gap) * sc
            break

    out = np.asarray(canvas.convert("RGB"), np.float32)
    if flash > 0:
        out = out * (1 - flash) + 255 * flash
    # film grain
    g = rng.standard_normal((H // 4, W // 4)).astype(np.float32)
    out += np.repeat(np.repeat(g, 4, 0), 4, 1)[..., None] * 5
    # fade in / out
    fade = min(1, t / 0.5, (TOTAL - t) / 0.6)
    out *= max(0, fade)
    return np.clip(out, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- audio
def lp(x, f):
    return sosfilt(butter(2, f, "low", fs=SR, output="sos"), x).astype(np.float32)


def place(buf, x, at, gain):
    i = int(at * SR)
    if i >= len(buf) or i + len(x) <= 0:
        return
    if i < 0:
        x, i = x[-i:], 0
    x = x[: len(buf) - i]
    buf[i:i + len(x)] += x * gain


def norm(x):
    return x / (np.abs(x).max() + 1e-9)


def ramp(n, pts):  # piecewise-linear gain envelope from (time, gain) points
    ts = np.array([p[0] for p in pts]) * SR
    return np.interp(np.arange(n), ts, [p[1] for p in pts]).astype(np.float32)


def build_audio():
    n = int(TOTAL * SR) + SR // 2
    sfx = {f[:-4]: norm(load_audio(f"{WORK}/sfx/{f}")) for f in os.listdir(f"{WORK}/sfx") if f.endswith(".mp3")}
    mix = np.zeros(n, np.float32)

    # native clip sound, time-stretched with the picture (slow motion = deeper sound)
    nat = np.zeros(n, np.float32)
    for s in shots:
        a = src[s["key"]]["audio"]
        ln = int((s["t1"] - s["t0"]) * SR)
        piece = a[int(s["a"] * SR): int(s["b"] * SR)]
        if len(piece) < 2:
            continue
        piece = np.interp(np.linspace(0, len(piece) - 1, ln), np.arange(len(piece)), piece).astype(np.float32)
        fade = np.minimum(1, np.minimum(np.arange(ln), ln - np.arange(ln)) / (0.02 * SR)).astype(np.float32)
        place(nat, piece * fade, s["t0"], 1.0)
    mix += norm(nat) * 0.35

    # crowd bed: muffled in the cell, opens in the arena, muffled again in the suspense moment, explodes after
    crowd = sfx["crowd"]
    crowd = np.tile(crowd, int(np.ceil(n / len(crowd))))[:n]
    crowd_lp = lp(crowd, 450)
    sus = shots[cfg["suspense"][0]]
    stab_t = impacts[5][0]
    clear = ramp(n, [(0, 0), (3.5, 0.05), (5.5, 0.5), (sus["t0"] - 0.3, 0.5), (sus["t0"], 0.05),
                     (stab_t - 0.05, 0.05), (stab_t + 0.3, 0.75), (TOTAL - 4, 0.6), (TOTAL, 0)])
    muff = ramp(n, [(0, 0.0), (1.0, 0.45), (4.5, 0.4), (6.0, 0.0), (sus["t0"] - 0.3, 0.0), (sus["t0"], 0.45),
                    (stab_t, 0.45), (stab_t + 0.3, 0.0)])
    mix += crowd * clear * 0.55 + crowd_lp * muff

    # heartbeat in the quiet parts
    hb = sfx["heart"]
    for si, a, ln in cfg["heart"]:
        t0 = shots[si]["t0"] + a
        seg = hb[: int(ln * SR)]
        env = np.minimum(1, np.minimum(np.arange(len(seg)), len(seg) - np.arange(len(seg))) / (0.3 * SR))
        place(mix, (seg * env).astype(np.float32), t0, 0.7)

    # music: epic drums, dropped out in the suspense moment
    music, _ = sf.read(f"{WORK}/music.wav", dtype="float32")
    music = np.pad(music, (0, max(0, n - len(music))))[:n]
    mg = ramp(n, [(0, 0.3), (sus["t0"] - 0.4, 0.3), (sus["t0"], 0.0), (stab_t, 0.0), (stab_t + 0.2, 0.38),
                  (TOTAL, 0.3)])
    mix += music * mg

    # hits
    gains = {"boom": 0.9, "clash": 0.8, "shield": 0.9, "swords": 0.55, "stab": 1.0, "stab2": 1.0}
    for tt, name, _ in impacts:
        x = sfx[name]
        if name == "swords":
            x = x[: int(4.0 * SR)] * np.linspace(1, 0.3, int(4.0 * SR), dtype=np.float32)
        lead = 0.02 if name != "boom" else 0.0
        place(mix, x, tt - lead, gains[name])

    # narration on top, with ducking of everything else
    vo = np.zeros(n, np.float32)
    for v in voice:
        a, sr = sf.read(f"{WORK}/vo/{v['id']}.wav", dtype="float32")
        a = norm(resample_poly(a, SR, sr).astype(np.float32)) * 0.95
        place(vo, a, v["t0"], 1.0)
    env = (np.abs(vo) > 0.02).astype(np.float32)
    k = int(0.25 * SR)
    c = np.concatenate([[0], np.cumsum(env)])
    idx = np.arange(n)
    duck = ((c[np.minimum(n, idx + k)] - c[np.maximum(0, idx - k)]) / (2 * k)).clip(0, 1).astype(np.float32)
    mix = mix * (1 - 0.45 * duck) + vo
    # soft limiter
    mix = np.tanh(mix * 1.2) / np.tanh(1.2)
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.97
    sf.write(f"{WORK}/mix.wav", mix, SR)


if __name__ == "__main__":
    build_audio()
    if PREVIEW:
        for i, tt in enumerate([1.5, 9.0, impacts[2][0] + 0.03, shots[9]["t0"] + 1.5, impacts[5][0] + 0.2, TOTAL - 2]):
            Image.fromarray(render(tt)).save(f"{WORK}/preview_{i}.jpg", quality=85)
        sys.exit(0)
    nfr = int(TOTAL * FPS)
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", f"{WORK}/mix.wav",
                           "-vf", "unsharp=5:5:0.6:5:5:0.0", "-c:v", "libx264", "-preset", "slow", "-crf", "16",
                           "-profile:v", "high", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", OUT],
                          stdin=subprocess.PIPE)
    for i in range(nfr):
        ff.stdin.write(render(i / FPS).tobytes())
        if i % 600 == 0:
            print(f"frame {i}/{nfr}", flush=True)
    ff.stdin.close()
    ff.wait()
    print("done", OUT)
