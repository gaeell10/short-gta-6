"""Narration with Chatterbox multilingual (open source, runs on CPU), voice "Alex alegre A".

usage: python3 tts_chatterbox.py <out_dir> <script.json> <voice_ref.wav> [id,id,...]
  With a list of ids, only those segments are regenerated and merged into the existing voice_meta.json.
Writes <out_dir>/<id>.wav per segment and <out_dir>/voice_meta.json (same format as build/tts.py).
"""
import json
import re
import subprocess
import sys

import numpy as np
import soundfile as sf
import torch
from chatterbox.mtl_tts import ChatterboxMultilingualTTS

OUT, SCRIPT, REF = sys.argv[1], sys.argv[2], sys.argv[3]
ONLY = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else None
EXAG, CFG, TEMP = 1.3, 0.35, 0.95
PAUSE_DOTS, PAUSE = 0.42, 0.22
LIGHT = ("highpass=f=70,equalizer=f=3000:t=q:w=1.5:g=2,"
         "acompressor=threshold=-18dB:ratio=2:attack=10:release=120:makeup=3,alimiter=limit=0.95")

torch.set_num_threads(4)
m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
SR = m.sr


def say(text, seed):
    torch.manual_seed(seed)
    t = text if text[-1] in ".?!" else text + "."
    if not t.startswith(("¡", "¿")) and t.endswith("!"):
        t = "¡" + t
    w = m.generate(t, language_id="es", audio_prompt_path=REF, exaggeration=EXAG, cfg_weight=CFG,
                   temperature=TEMP).squeeze(0).numpy()
    idx = np.where(np.abs(w) > 0.012)[0]
    if not len(idx):
        return w
    w = w[max(0, idx[0] - 400):]
    return cut_tail(w, text)


def cut_tail(w, text):
    """Drop hallucinated extra syllables after the sentence: cut at the first long silence
    that comes once most of the expected speech is already said."""
    hop = int(SR * 0.05)
    env = np.array([np.sqrt((w[i:i + hop] ** 2).mean()) for i in range(0, len(w) - hop, hop)])
    if not len(env):
        return w
    loud = env > max(0.012, env.max() * 0.08)
    letters = len(re.sub(r"[^a-záéíóúñü]", "", text.lower()))
    min_frames = int(0.05 * letters / 0.05)  # ~50 ms per letter of real speech before a cut is allowed
    last, run = 0, 0
    for i, v in enumerate(loud):
        if v:
            if run >= 6 and last >= min_frames:  # 0.3 s gap, then more sound = tail
                break
            last, run = i, 0
        else:
            run += 1
    return w[: min(len(w), (last + 1) * hop + int(SR * 0.08))]


def good(w, text):
    letters = len(re.sub(r"[^a-záéíóúñü]", "", text.lower()))
    secs = len(w) / SR
    return 0.045 * letters < secs < 0.13 * letters + 0.6  # not cut off, not rambling


old = {x["id"]: x for x in json.load(open(f"{OUT}/voice_meta.json"))} if ONLY else {}
meta = []
for seg in json.load(open(SCRIPT)):
    if ONLY and seg["id"] not in ONLY:
        meta.append(old[seg["id"]])
        continue
    sents = [x.strip() for x in re.split(r"(?<=[.?!])\s+", seg["text"]) if x.strip()]
    parts, st, t = [], [], 0.0
    for i, x in enumerate(sents):
        for seed in (7, 11, 23, 42, 99):
            w = say(x, seed)
            if good(w, x):
                break
            print("  retry", seg["id"], repr(x), round(len(w) / SR, 2), flush=True)
        st.append({"text": x, "start": t, "end": t + len(w) / SR})
        parts.append(w.astype(np.float32))
        t += len(w) / SR
        if i < len(sents) - 1:
            gap = PAUSE_DOTS if x.endswith("...") else PAUSE
            parts.append(np.zeros(int(SR * gap), np.float32))
            t += gap
    raw = f"{OUT}/{seg['id']}_raw.wav"
    sf.write(raw, np.concatenate(parts), SR)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", LIGHT, "-ar", str(SR),
                    f"{OUT}/{seg['id']}.wav"], check=True)
    dur = sf.info(f"{OUT}/{seg['id']}.wav").duration
    meta.append({**seg, "dur": dur, "sentences": st})
    print(seg["id"], round(dur, 2), flush=True)
json.dump(meta, open(f"{OUT}/voice_meta.json", "w"), ensure_ascii=False, indent=1)
print("total", round(sum(x["dur"] for x in meta), 2))
