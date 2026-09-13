"""Audio in -> reviewable transcript out.

    python src/pipeline.py --input data/samples/job.mp3
    python src/pipeline.py --input job.mp3 --verbatim --speakers 2

Writes <name>.json (word data, re-renderable) and <name>.html (review page)
into data/outputs/. Models load one at a time and are freed between stages —
docs/decisions.md D-06, the 6 GB card depends on it.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import asr  # noqa: E402
import diarize  # noqa: E402
import rules as rules_mod  # noqa: E402
import review  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "outputs"


def run(audio: Path, rules: dict, out_dir: Path = OUT_DIR) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = audio.stem
    clock = time.perf_counter()

    model = rules.get("diarization", {}).get("model", diarize.DEFAULT_MODEL)

    # One ffmpeg conversion, reused by both stages. Converting per stage meant
    # transcoding a 60-minute file twice.
    clean = rules["audio"]["clean_filter"] if rules["audio"].get("clean") else ""
    with tempfile.TemporaryDirectory() as tmp:
        if clean:
            print(f"      cleaning audio: {clean}")
        wav = asr.to_wav(audio, Path(tmp) / "audio.wav",
                         rules["audio"]["sample_rate"], clean)

        print(f"[1/4] transcribing {audio.name} ...")
        words = asr.transcribe(wav, chunk_minutes=rules["audio"]["chunk_minutes"])

        print(f"[2/4] diarizing with {model} ...")
        segments = diarize.diarize(wav, rules["speakers"]["expected_count"], model)

    speakers = len({s["speaker"] for s in segments})
    print(f"      {len(segments):,} segments, {speakers} speaker(s)")

    print("[3/4] applying style rules ...")
    style = "verbatim" if rules["verbatim"] else "non-verbatim (Rev default)"
    turns = rules_mod.apply(words, segments, rules)
    print(f"      {len(turns)} turns, style: {style}")

    print("[4/4] writing output ...")
    out_json = review.dump_json(turns, out_dir / f"{stem}.json")
    out_html = review.build(turns, audio, out_dir / f"{stem}.html", rules, title=stem)

    print(f"\ndone in {time.perf_counter() - clock:.0f}s")
    print(f"  review: {out_html}")
    print(f"  data:   {out_json}")
    return out_json, out_html


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--input", required=True, type=Path, help="audio file (anything ffmpeg reads)")
    p.add_argument("--rules", type=Path, default=rules_mod.RULES_PATH,
                   help="style rules YAML; copy the default for per-job overrides")
    p.add_argument("--verbatim", action="store_true",
                   help="VERBATIM job. Rev's default is non-verbatim; a verbatim "
                        "job delivered in default style scores 1/1.")
    p.add_argument("--speakers", type=int, default=None, help="known speaker count")
    p.add_argument("--clean", action="store_true",
                   help="pre-filter the audio (high-pass + loudness normalise) before "
                        "transcribing. For quiet, uneven or noisy recordings; leave off "
                        "for clean audio. Chain is audio.clean_filter in the rules file.")
    p.add_argument("--out", type=Path, default=OUT_DIR)
    args = p.parse_args()

    if not args.input.exists():
        p.error(f"no such file: {args.input}")

    rules = rules_mod.load_rules(args.rules)
    if args.verbatim:
        rules["verbatim"] = True
    if args.speakers:
        rules["speakers"]["expected_count"] = args.speakers
    rules["audio"]["clean"] = args.clean

    run(args.input, rules, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
