"""Render a vertical niche short (1080x1920, 30 fps) from AI clips + voiceover + generated music.

usage: python3 render_niche.py <niche_dir> <work_dir> <out.mp4> [preview]
  niche_dir: holds config.json (shots, titles, stickers)
  work_dir:  holds clips/<files>, vo/voice_meta.json + vo/<id>.wav, music.wav
"""
import json
import subprocess
import sys

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.signal import resample_poly

NICHE, WORK, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
PREVIEW = len(sys.argv) > 4 and sys.argv[4] == "preview"
import os
W, H, SR = 1080, 1920, 44100
FPS = int(os.environ.get("FPS", "60"))
PAD, VO_OFF, TAIL = 0.15, 0.25, 1.2
FONT_BLACK = "/usr/share/fonts/opentype/inter/Inter-Black.otf"
WHITE, BLACK = (255, 255, 255), (0, 0, 0)

cfg = json.load(open(f"{NICHE}/config.json"))
ACC = tuple(cfg["accent"])
meta = json.load(open(f"{WORK}/vo/voice_meta.json"))

# ---------------------------------------------------------------- sources
src, src_audio, audio_by_key = {}, [], {}
for key, name in cfg["clips"].items():
    path = f"{WORK}/clips/{name}"
    sw, sh = map(int, subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=width,height", "-of", "csv=p=0", path],
                                     capture_output=True, text=True).stdout.strip().split(","))
    rate = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=r_frame_rate", "-of", "csv=p=0", path], capture_output=True, text=True).stdout
    num, den = map(int, rate.strip().split("/"))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True).stdout
    fr = np.frombuffer(raw, np.uint8).reshape(-1, sh, sw, 3)
    src[key] = {"frames": fr, "fps": num / den, "w": sw, "h": sh, "dur": len(fr) / (num / den)}
    a = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
                                      "-f", "f32le", "-"], capture_output=True).stdout, np.float32)
    src_audio.append(a)
    audio_by_key[key] = a

# ---------------------------------------------------------------- timeline
segs, t = [], 0.0
for i, m in enumerate(meta):
    dur = m["dur"] + PAD + (TAIL if i == len(meta) - 1 else 0)
    sents = [{"start": t + VO_OFF + s["start"], "end": t + VO_OFF + s["end"], "text": s["text"]}
             for s in m["sentences"]]
    segs.append({**m, "t0": t, "t1": t + dur, "sents": sents})
    t += dur
TOTAL = t + VO_OFF
print(f"total {TOTAL:.2f}s", flush=True)

# karaoke chunks of up to 3 words
chunks = []
for s in segs:
    for se in s["sents"]:
        words = se["text"].split()
        wts = np.array([len(w.strip(".,¿?¡!:")) + 2.5 for w in words], float)
        edges = se["start"] + np.concatenate([[0], np.cumsum(wts)]) / wts.sum() * (se["end"] - se["start"])
        i = 0
        while i < len(words):
            j = min(len(words), i + 3)
            if len(words) - j == 1:
                j += 1
            chunks.append((edges[i], edges[j], words[i:j], [(edges[k], edges[k + 1]) for k in range(i, j)]))
            i = j

# ---------------------------------------------------------------- drawing helpers
_fc, _tc = {}, {}


def font(size):
    if size not in _fc:
        _fc[size] = ImageFont.truetype(FONT_BLACK, size)
    return _fc[size]


def text_img(text, size, fill=WHITE, stroke=9, max_w=1000):
    key = (text, size, fill, stroke, max_w)
    if key in _tc:
        return _tc[key]
    f = font(size)
    while f.getbbox(text, stroke_width=stroke)[2] > max_w and size > 30:
        size -= 4
        f = font(size)
    l, tp, r, b = f.getbbox(text, stroke_width=stroke)
    pad = 22
    im = Image.new("RGBA", (r - l + pad * 2, b - tp + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((pad - l + 5, pad - tp + 7), text, font=f, fill=(0, 0, 0, 170),
                            stroke_width=stroke, stroke_fill=(0, 0, 0, 170))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(6)))
    ImageDraw.Draw(im).text((pad - l, pad - tp), text, font=f, fill=fill, stroke_width=stroke, stroke_fill=BLACK)
    _tc[key] = im
    return im


def pill(text, size, bg, fg=BLACK):
    key = ("pill", text, size, bg, fg)
    if key in _tc:
        return _tc[key]
    f = font(size)
    l, tp, r, b = f.getbbox(text)
    px, py = int(size * 0.55), int(size * 0.38)
    im = Image.new("RGBA", (r - l + px * 2, b - tp + py * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=im.height // 2, fill=bg)
    d.text((px - l, py - tp), text, font=f, fill=fg)
    _tc[key] = im
    return im


def paste_center(canvas, im, cx, cy, scale=1.0):
    if abs(scale - 1.0) > 1e-3:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BICUBIC)
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))


def ease_out_back(x):
    x = min(max(x, 0), 1)
    return 1 + 2.70158 * (x - 1) ** 3 + 1.70158 * (x - 1) ** 2


def ease_out(x):
    x = min(max(x, 0), 1)
    return 1 - (1 - x) ** 3


def reflect(x, lo, hi):
    span = hi - lo
    y = (x - lo) % (2 * span)
    return lo + (y if y <= span else 2 * span - y)


# readability gradients (top for titles/stickers, bottom for subtitles)
yy = np.linspace(0, 1, H)[:, None]
grad = np.clip((yy - 0.55) / 0.45, 0, 1) ** 1.4 * 0.62 + np.clip((0.2 - yy) / 0.2, 0, 1) ** 1.6 * 0.45
DARK = (1 - grad)[..., None].astype(np.float32)


def frame_at(key, st, zoom, cx, cy):
    s = src[key]
    fr = s["frames"]
    pos = st * s["fps"]
    i0 = int(np.floor(pos))
    a = pos - i0
    i0 = min(max(i0, 0), len(fr) - 1)
    i1 = min(i0 + 1, len(fr) - 1)
    ch = s["h"] / zoom
    cw = ch * W / H
    if cw > s["w"]:
        cw = s["w"] / zoom
        ch = cw * H / W
    x0 = min(max(cx * s["w"] - cw / 2, 0), s["w"] - cw)
    y0 = min(max(cy * s["h"] - ch / 2, 0), s["h"] - ch)
    box = (x0, y0, x0 + cw, y0 + ch)
    f = np.asarray(Image.fromarray(fr[i0]).resize((W, H), Image.LANCZOS, box=box), np.float32)
    if a > 0.05 and i1 != i0:  # blend neighbours for smoother slow motion
        g = np.asarray(Image.fromarray(fr[i1]).resize((W, H), Image.LANCZOS, box=box), np.float32)
        f = f * (1 - a) + g * a
    m = f.mean(axis=2, keepdims=True)
    f = (f - m) * 1.15 + m  # a bit more saturation
    f = (f - 128) * 1.06 + 128
    return f * DARK


def seg_at(t):
    for s in segs:
        if s["t0"] <= t < s["t1"]:
            return s
    return segs[-1]


def render(t):
    s = seg_at(t)
    lt = t - s["t0"]
    sid = s["id"]
    key, st0, spd, z0, z1, cx, cy = cfg["shots"][sid]
    p = lt / max(0.1, s["t1"] - s["t0"])
    zoom = z0 + (z1 - z0) * ease_out(p) if z1 < z0 else z0 + (z1 - z0) * p
    if s is not segs[0]:
        zoom *= 1 + 0.08 * max(0, 1 - lt / 0.25)  # punch-in on each cut
    st = reflect(st0 + lt * spd, 0.0, src[key]["dur"] - 0.05)
    arr = frame_at(key, st, max(1.0, zoom), cx, cy)
    canvas = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")

    # ---- intro title
    if s is segs[0]:
        ys = [250, 395, 540]
        cols = [WHITE, ACC, WHITE]
        for i, line in enumerate(cfg["title"]):
            d = 0.12 + i * 0.22
            if lt > d:
                paste_center(canvas, text_img(line, 130 if i else 110, cols[i], 10), W / 2, ys[i],
                             scale=max(0.05, ease_out_back((lt - d) / 0.35)))
    elif s is segs[-1]:
        b = 1 + 0.04 * np.sin(lt * 7)
        paste_center(canvas, text_img(cfg["cta"][0], 100, WHITE, 9), W / 2, 260,
                     scale=max(0.05, ease_out_back(lt / 0.35)))
        if lt > 0.3:
            paste_center(canvas, text_img(cfg["cta"][1], 150, ACC, 11), W / 2, 420,
                         scale=max(0.05, ease_out_back((lt - 0.3) / 0.35)) * b)

    # ---- sticker
    if sid in cfg["stickers"] and lt > 0.35:
        a = ease_out((lt - 0.35) / 0.25)
        sp = pill(cfg["stickers"][sid], 46, ACC)
        canvas.alpha_composite(sp, (int(W / 2 - sp.width / 2 - (1 - a) * 900), 650 if s is segs[0] else 230))

    # ---- karaoke subtitles
    for c in chunks:
        if c[0] <= t < c[1] + 0.08:
            active = 0
            for i, (ws, _) in enumerate(c[3]):
                if t >= ws:
                    active = i
            ims = [text_img(w.upper(), 96, ACC if i == active else WHITE, 10) for i, w in enumerate(c[2])]
            gap = -24
            tw = sum(im.width for im in ims) + gap * (len(ims) - 1)
            sc = min(1.0, 1010 / tw) * (1 + 0.08 * max(0, 1 - (t - c[0]) / 0.12))
            x = W / 2 - tw * sc / 2
            for im in ims:
                paste_center(canvas, im, x + im.width * sc / 2, 1430, scale=sc)
                x += (im.width + gap) * sc
            break

    out = np.asarray(canvas.convert("RGB"), np.float32)
    if s is not segs[0] and lt < 0.1:  # short flash on cuts
        a = 0.35 * (1 - lt / 0.1)
        out = out * (1 - a) + 255 * a
    out[0:10, : int(W * t / TOTAL)] = ACC
    return np.clip(out, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- audio
def build_audio():
    n = int(TOTAL * SR) + SR // 2
    vo = np.zeros(n, np.float32)
    env = np.zeros(n, np.float32)
    for s in segs:
        a, sr = sf.read(f"{WORK}/vo/{s['id']}.wav", dtype="float32")
        a = resample_poly(a, SR, sr).astype(np.float32)
        a = a / (np.abs(a).max() + 1e-9) * 0.9
        st = int((s["t0"] + VO_OFF) * SR)
        a = a[: n - st]
        vo[st:st + len(a)] += a
        env[st:st + len(a)] = 1
    music, _ = sf.read(f"{WORK}/music.wav", dtype="float32")
    music = np.pad(music, (0, max(0, n - len(music))))[:n]
    k = int(0.3 * SR)
    c = np.concatenate([[0], np.cumsum(env)])
    idx = np.arange(n)
    duck = ((c[np.minimum(n, idx + k // 2)] - c[np.maximum(0, idx - k // 2)]) / k).astype(np.float32)
    # clips' own sound (impacts, crowd) synced to the picture on the listed segments
    native = np.zeros(n, np.float32)
    nat_env = np.zeros(n, np.float32)
    for s in segs:
        if s["id"] not in cfg.get("native_audio", []):
            continue
        key, st0, spd = cfg["shots"][s["id"]][:3]
        a = audio_by_key[key]
        ln = int((s["t1"] - s["t0"]) * SR)
        src_len = int(ln * spd)
        piece = a[int(st0 * SR): int(st0 * SR) + src_len]
        if len(piece) < 2:
            continue
        piece = np.interp(np.linspace(0, len(piece) - 1, ln), np.arange(len(piece)), piece).astype(np.float32)
        fade = np.minimum(1, np.minimum(np.arange(ln), ln - np.arange(ln)) / (0.05 * SR)).astype(np.float32)
        st = int(s["t0"] * SR)
        piece = (piece * fade)[: n - st]
        native[st:st + len(piece)] += piece
        nat_env[st:st + len(piece)] = 1
    native = native / (np.abs(native).max() + 1e-9)
    amb = np.concatenate(src_audio)
    amb = np.tile(amb, int(np.ceil(n / len(amb))))[:n]
    amb = amb / (np.abs(amb).max() + 1e-9)
    mix = vo + music * (0.32 - 0.17 * duck) + amb * (0.16 - 0.08 * duck) * (1 - nat_env) + native * (0.55 - 0.2 * duck)
    mix = mix / (np.abs(mix).max() + 1e-9) * 0.95
    sf.write(f"{WORK}/mix.wav", mix, SR)


if __name__ == "__main__":
    build_audio()
    if PREVIEW:
        for i, tt in enumerate([0.8, segs[3]["t0"] + 1, TOTAL / 2, TOTAL - 1.5]):
            Image.fromarray(render(tt)).save(f"{WORK}/preview_{i}.jpg", quality=85)
        sys.exit(0)
    nfr = int(TOTAL * FPS)
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", f"{WORK}/mix.wav",
                           "-vf", "unsharp=5:5:0.6:5:5:0.0", "-c:v", "libx264", "-preset", "slow", "-crf", "16",
                           "-profile:v", "high", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", OUT],
                          stdin=subprocess.PIPE)
    for i in range(nfr):
        ff.stdin.write(render(i / FPS).tobytes())
        if i % 600 == 0:
            print(f"frame {i}/{nfr}", flush=True)
    ff.stdin.close()
    ff.wait()
    print("done", OUT)
