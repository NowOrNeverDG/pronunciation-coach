"""Microphone capture, cut into utterances at pauses (simple energy VAD)."""
import queue
import time

import numpy as np

SR = 16000
BLOCK = 480  # 30 ms


def load_wav(path: str) -> np.ndarray:
    """Any audio file macOS can read (wav, aiff, m4a, mp3…) -> 16 kHz mono float32.
    Uses afconvert, which ships with macOS."""
    import os
    import subprocess
    import tempfile

    import soundfile as sf
    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEF32@{SR}", "-c", "1", path, tmp],
                       check=True, capture_output=True)
        a, _ = sf.read(tmp, dtype="float32")
    finally:
        os.unlink(tmp)
    return a.reshape(-1) if a.ndim == 1 else a.mean(axis=1)


def utterances(silence_s: float = 0.8, min_s: float = 0.6, max_s: float = 20.0, muted=None):
    """Yield one numpy array per spoken sentence/phrase. While muted() is true
    (we are playing audio back), input is discarded so we don't hear ourselves."""
    import sounddevice as sd

    q: queue.Queue = queue.Queue()

    def cb(indata, frames, t, status):
        q.put(indata[:, 0].copy())

    with sd.InputStream(samplerate=SR, channels=1, blocksize=BLOCK, dtype="float32", callback=cb):
        # Calibrate background noise for ~1 s.
        noise = []
        t0 = time.time()
        while time.time() - t0 < 1.0:
            noise.append(np.sqrt(np.mean(q.get() ** 2)))
        thr = max(float(np.median(noise)) * 3.0, 0.008)

        buf: list[np.ndarray] = []
        pre: list[np.ndarray] = []   # keep a little audio before speech starts
        silent = 0
        speaking = False
        while True:
            block = q.get()
            if muted is not None and muted():
                speaking, buf, pre, silent = False, [], [], 0
                continue
            loud = np.sqrt(np.mean(block ** 2)) > thr
            if not speaking:
                pre = (pre + [block])[-10:]
                if loud:
                    speaking, buf, silent = True, list(pre), 0
                continue
            buf.append(block)
            silent = 0 if loud else silent + 1
            dur = len(buf) * BLOCK / SR
            if silent * BLOCK / SR >= silence_s or dur >= max_s:
                speaking = False
                if dur - silent * BLOCK / SR >= min_s:
                    yield np.concatenate(buf)
