"""Rough transcript, only used to locate which on-screen sentence was read."""
import numpy as np

from . import models


def transcribe(audio: np.ndarray) -> str:
    import mlx_whisper
    out = mlx_whisper.transcribe(
        audio.astype(np.float32),
        path_or_hf_repo=models.path("whisper-small.en-mlx"),
        condition_on_previous_text=False,
        fp16=True,
    )
    return out["text"].strip()
