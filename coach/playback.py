"""Hear the difference: your word, then the standard one (and last attempt's).

Each utterance's audio is kept locally (~/.pronunciation-coach/audio/<id>.wav,
16-bit, about 32 KB per second) so that a word can be replayed later and a
retry can be compared with the attempt before it. Nothing leaves the machine.
"""
import hashlib
import os
import subprocess

import numpy as np

from .db import DB_PATH

SR = 16000
HOME = os.path.dirname(DB_PATH)
AUDIO_DIR = os.path.join(HOME, "audio")
TTS_DIR = os.path.join(HOME, "tts")
VOICES = {"en-us": "Samantha", "en-gb": "Daniel"}
EDGE_PAD = 0.12      # seconds added before the first / after the last word
GAP = 0.45           # silence between the clips of one comparison


# ---------------------------------------------------------------- storage

def clip_path(utt_id: int) -> str:
    return os.path.join(AUDIO_DIR, f"{utt_id}.wav")


def save_clip(utt_id: int, audio: np.ndarray):
    import soundfile as sf
    os.makedirs(AUDIO_DIR, exist_ok=True)
    sf.write(clip_path(utt_id), audio.astype(np.float32), SR, subtype="PCM_16")


def load_clip(utt_id: int) -> np.ndarray | None:
    import soundfile as sf
    p = clip_path(utt_id)
    if not os.path.exists(p):
        return None
    a, sr = sf.read(p, dtype="float32")
    return a


# ---------------------------------------------------------------- word spans

def word_spans(spans: list[tuple[float, float]], total: float) -> list[tuple[float, float]]:
    """CTC alignments are 'peaky': a phone owns only a frame or two, so the raw
    span of a word is shorter than the word really sounds. Widen each word to
    the midpoints of the gaps to its neighbours."""
    out = []
    for k, (s, e) in enumerate(spans):
        if s != s:   # NaN: word was not scored
            out.append((float("nan"), float("nan")))
            continue
        prev_e = next((spans[j][1] for j in range(k - 1, -1, -1) if spans[j][1] == spans[j][1]), None)
        next_s = next((spans[j][0] for j in range(k + 1, len(spans)) if spans[j][0] == spans[j][0]), None)
        a = (prev_e + s) / 2 if prev_e is not None else s - EDGE_PAD
        b = (e + next_s) / 2 if next_s is not None else e + EDGE_PAD
        out.append((max(0.0, a), min(total, b)))
    return out


def cut(audio: np.ndarray, start: float, end: float) -> np.ndarray:
    a = audio[int(start * SR): int(end * SR)].copy()
    # 10 ms fades so the cut doesn't click
    f = min(160, len(a) // 4)
    if f:
        ramp = np.linspace(0, 1, f, dtype=np.float32)
        a[:f] *= ramp
        a[-f:] *= ramp[::-1]
    return a


def word_audio_from_db(con, utt_id: int, word_idx: int) -> np.ndarray | None:
    audio = load_clip(utt_id)
    if audio is None:
        return None
    rows = con.execute(
        "SELECT word_idx, MIN(start), MAX(end) FROM phone_score WHERE utterance_id=? GROUP BY word_idx",
        (utt_id,)).fetchall()
    if not rows:
        return None
    n = max(r[0] for r in rows) + 1
    raw = [(float("nan"), float("nan"))] * n
    for wi, s, e in rows:
        raw[wi] = (s, e)
    spans = word_spans(raw, len(audio) / SR)
    if word_idx >= len(spans) or spans[word_idx][0] != spans[word_idx][0]:
        return None
    return cut(audio, *spans[word_idx])


# ---------------------------------------------------------------- standard voice

def stretch(x: np.ndarray, factor: float) -> np.ndarray:
    """Make speech `factor` times longer without changing pitch (WSOLA:
    overlap-add of short windows, each shifted to line up with the last)."""
    win = int(0.03 * SR)
    hop_out = win // 2
    hop_in = hop_out / factor
    tol = int(0.008 * SR)
    w = np.hanning(win).astype(np.float32)
    x = np.concatenate([np.zeros(tol, np.float32), x.astype(np.float32), np.zeros(win + 2 * tol, np.float32)])
    n = int((len(x) - win - 2 * tol) / hop_in)
    y = np.zeros(n * hop_out + win, np.float32)
    norm = np.zeros_like(y)
    prev = None
    for k in range(n):
        pos = int(tol + k * hop_in)
        if prev is None:
            start = pos
        else:
            target = x[prev + hop_out: prev + hop_out + win]
            seg = x[pos - tol: pos + tol + win]
            c = np.correlate(seg, target, mode="valid")
            start = pos - tol + int(np.argmax(c))
        o = k * hop_out
        y[o:o + win] += x[start:start + win] * w
        norm[o:o + win] += w
        prev = start
    return y / np.maximum(norm, 1e-3)


def tts(text: str, voice: str = "en-us", slow: bool = False) -> np.ndarray:
    """The standard pronunciation, from macOS's built-in voices (cached).
    slow: stretched to ~1.6x length without changing pitch (the voices barely
    slow down for single words when asked to speak slower)."""
    import soundfile as sf
    os.makedirs(TTS_DIR, exist_ok=True)
    name = VOICES.get(voice, "Samantha")
    key = hashlib.sha1(f"{name}|{text}".encode()).hexdigest()[:16]
    path = os.path.join(TTS_DIR, f"{key}.wav")
    if not os.path.exists(path):
        subprocess.run(["say", "-v", name, "-o", path, "--file-format=WAVE",
                        f"--data-format=LEF32@{SR}", text], check=True)
    a, _ = sf.read(path, dtype="float32")
    return stretch(a, 1.6) if slow else a


# ---------------------------------------------------------------- play

def play_sequence(clips: list[np.ndarray], gap: float = GAP):
    import sounddevice as sd
    silence = np.zeros(int(gap * SR), dtype=np.float32)
    parts = []
    for c in clips:
        if c is not None and len(c):
            parts += [c.astype(np.float32), silence]
    if parts:
        sd.play(np.concatenate(parts), SR)
        sd.wait()
