"""Speaker diarization with pyannote.audio.

Needs a free Hugging Face account with the model's terms accepted and the token
in HF_TOKEN. Accept terms here for whichever model config/style_rules.yaml names:

    https://huggingface.co/pyannote/speaker-diarization-community-1   (default)
    https://huggingface.co/pyannote/speaker-diarization-3.1           (legacy)

Returns segments in the pipeline's standard shape:
    [{"start": float, "end": float, "speaker": "SPEAKER_00"}, ...]

API note: pyannote 4.x renamed `use_auth_token` to `token` AND changed the
return type - a pipeline now returns an object carrying `.speaker_diarization`
rather than a bare Annotation. Both are handled below; see docs/decisions.md D-11.
"""
from __future__ import annotations

import os
import wave
from pathlib import Path

DEFAULT_MODEL = "pyannote/speaker-diarization-community-1"


def _waveform(wav: Path):
    """Read our own 16-bit PCM wav into pyannote's in-memory audio dict.

    Handing pyannote a PATH makes it decode via torchcodec, which needs FFmpeg
    *shared* DLLs on Windows (Gyan's "full_build" is static and does not ship
    them) - so it dies with "Could not load libtorchcodec". Passing the samples
    directly returns from pyannote/audio/core/io.py before torchcodec is ever
    touched, which the library's own error message recommends.

    stdlib `wave` is enough because to_wav always writes mono pcm_s16le.
    """
    import numpy as np
    import torch

    with wave.open(str(wav), "rb") as w:
        assert w.getsampwidth() == 2, "to_wav must write 16-bit PCM"
        rate = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")

    # (channel, time) float32 in [-1, 1]
    samples = torch.from_numpy(pcm.astype(np.float32) / 32768.0).unsqueeze(0)
    return {"waveform": samples, "sample_rate": rate}


def _segments(output) -> list[dict]:
    """Normalise pyannote 4.x and 3.x return shapes to one list of segments."""
    # 4.x: exclusive_speaker_diarization has no overlapping turns, which is
    # exactly what word->speaker assignment by overlap wants. pyannote's own
    # docs pitch it for "reconciliation between fine-grained diarization
    # timestamps and (sometimes not so precise) transcription timestamps".
    ann = getattr(output, "exclusive_speaker_diarization", None)
    if ann is None:
        ann = getattr(output, "speaker_diarization", None)
    if ann is None:
        ann = output  # 3.x returned the Annotation directly

    if hasattr(ann, "itertracks"):
        pairs = ((turn, label) for turn, _, label in ann.itertracks(yield_label=True))
    else:
        pairs = ann  # 4.x iterates as (turn, speaker)

    return [
        {"start": float(t.start), "end": float(t.end), "speaker": str(s)}
        for t, s in pairs
    ]


def diarize(wav: Path, expected_count: int | None = None, model: str = DEFAULT_MODEL) -> list[dict]:
    import torch
    from pyannote.audio import Pipeline

    token = os.environ.get("HF_TOKEN")
    if not token:
        raise RuntimeError(
            "HF_TOKEN is not set. Create a free Hugging Face token, accept the "
            f"terms at https://huggingface.co/{model}, then set HF_TOKEN and open "
            "a new terminal."
        )

    try:
        pipeline = Pipeline.from_pretrained(model, token=token)
    except TypeError:
        # pyannote < 4.0 spelling
        pipeline = Pipeline.from_pretrained(model, use_auth_token=token)

    if pipeline is None:
        raise RuntimeError(
            f"pyannote returned None for {model}. That almost always means the "
            f"terms have not been accepted on https://huggingface.co/{model} "
            "with the same account the token belongs to."
        )

    if torch.cuda.is_available():
        pipeline.to(torch.device("cuda"))

    audio = _waveform(wav)
    output = pipeline(audio, num_speakers=expected_count) if expected_count \
        else pipeline(audio)
    segments = _segments(output)

    del pipeline  # D-06: one model resident at a time
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return segments
