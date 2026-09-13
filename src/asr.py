"""Parakeet-TDT-0.6B-v2 transcription with word-level timestamps.

Why this model and not Canary-Qwen: docs/decisions.md D-01 (6 GB Turing card).
Why no forced-alignment stage: D-03 — TDT predicts a duration per token, so
word timestamps are native output.

Returns the pipeline's standard word list:
    [{"word": str, "start": float, "end": float, "conf": float | None}, ...]
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

MODEL = "nvidia/parakeet-tdt-0.6b-v2"


def to_wav(src: Path, dest: Path, sample_rate: int = 16000, filters: str = "") -> Path:
    """Convert anything ffmpeg reads to mono PCM wav at the model's rate.

    filters: optional ffmpeg -af chain, used by --clean (audio.clean_filter).
    """
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src)]
    if filters:
        cmd += ["-af", filters]
    cmd += ["-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(dest)]
    subprocess.run(cmd, check=True)
    return dest


def duration_seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(json.loads(out.stdout)["format"]["duration"])


def _split(wav: Path, chunk_seconds: int, workdir: Path, total: float) -> list[tuple[Path, float]]:
    """Cut into chunks, returning (path, offset_seconds) pairs."""
    if total <= chunk_seconds:
        return [(wav, 0.0)]

    # ponytail: fixed-length cuts, so a word straddling a boundary can be
    # damaged (~1 word per boundary, 2 in a 60-min file) — the review page
    # flags it as low confidence. Cut on ffmpeg silencedetect points instead if
    # that ever proves annoying.
    chunks = []
    offset = 0.0
    while offset < total:
        part = workdir / f"chunk_{int(offset)}.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav),
             "-ss", str(offset), "-t", str(chunk_seconds), "-c", "copy", str(part)],
            check=True,
        )
        chunks.append((part, offset))
        offset += chunk_seconds
    return chunks


def _enable_word_confidence(model) -> bool:
    """Ask NeMo for per-word confidence. Returns whether it took.

    Without this every word comes back with conf=None: no orange highlighting
    and no inaudible threshold. The other two review flags (speaker boundaries,
    US spelling) are unaffected, so the pipeline is still useful without it.
    """
    # ponytail: best-effort, not version-pinned. Assigning
    # cfg.confidence_cfg.preserve_word_confidence directly raises
    # ConfigAttributeError when the confidence_cfg node does not exist -
    # open_dict permits adding keys but the parent still has to resolve first.
    # OmegaConf.update(..., force_add=True) creates the whole path instead.
    try:
        from omegaconf import OmegaConf, open_dict

        cfg = model.cfg.decoding
        with open_dict(cfg):
            # Word confidence only. preserve_frame_confidence retains a score
            # per acoustic frame - thousands per utterance, none of which this
            # pipeline reads. NeMo still computes whatever it needs internally
            # to aggregate up to words (confidence_cfg.aggregation).
            for key in ("preserve_word_confidence", "preserve_token_confidence"):
                OmegaConf.update(cfg, f"confidence_cfg.{key}", True, force_add=True)
        model.change_decoding_strategy(cfg)
        return True
    except Exception as exc:  # noqa: BLE001 - degrade, never fail the run
        print(f"  ! per-word confidence unavailable ({exc.__class__.__name__}); "
              f"continuing without it - highlighting falls back to speaker "
              f"boundaries and spelling")
        return False


def transcribe(wav: Path, chunk_minutes: int = 20) -> list[dict]:
    """Transcribe an already-converted 16 kHz mono wav (see to_wav).

    Takes the wav rather than the original audio so the pipeline converts once
    and hands the same file to both this and diarization.
    """
    import nemo.collections.asr as nemo_asr
    import torch

    # NeMo does not reliably place the model on the GPU for you, and a CPU run
    # looks identical apart from being ~100x slower - so be explicit and say so.
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    total = duration_seconds(wav)

    with tempfile.TemporaryDirectory() as tmp:
        chunks = _split(wav, chunk_minutes * 60, Path(tmp), total)

        model = nemo_asr.models.ASRModel.from_pretrained(MODEL, map_location=device)
        model = model.to(device)
        model.eval()

        if device.type == "cuda":
            print(f"      device: {torch.cuda.get_device_name(0)}")
        else:
            print("      device: CPU  <-- expect ~100x slower. torch has no CUDA:")
            print(f"      torch {torch.__version__}, cuda {torch.version.cuda}")
            print("      fix: powershell -File scripts\\setup.ps1")

        have_conf = _enable_word_confidence(model)
        clock = time.perf_counter()

        words: list[dict] = []
        for part, offset in chunks:
            result = model.transcribe([str(part)], timestamps=True)[0]
            stamps = result.timestamp["word"]

            confs = list(getattr(result, "word_confidence", None) or []) if have_conf else []
            if confs and len(confs) != len(stamps):
                # Misaligned confidence is WORSE than none: it would tint the
                # wrong words and quietly point the reviewer at the wrong places.
                print(f"      ! {len(confs)} confidence scores for {len(stamps)} "
                      f"words - dropping them rather than misaligning")
                confs = []

            for i, w in enumerate(stamps):
                words.append({
                    "word": w["word"],
                    "start": float(w["start"]) + offset,
                    "end": float(w["end"]) + offset,
                    "conf": float(confs[i]) if confs else None,
                })

        elapsed = max(time.perf_counter() - clock, 1e-6)
        print(f"      {len(words):,} words from {total / 60:.1f} min audio "
              f"in {elapsed:.0f}s (RTFx {total / elapsed:.1f})")

    del model  # D-06: one model resident at a time
    if device.type == "cuda":
        torch.cuda.empty_cache()

    return words
