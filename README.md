# Transcription Pipeline

Local, free, English-only speech-to-text that produces a **reviewable** transcript:
word-level timestamps, speaker labels, style-guide formatting, and a self-contained
HTML page where you read the transcript with the audio synced to it.

No cloud APIs, no per-minute billing, no account beyond a free Hugging Face one.
Everything runs on your own GPU.

```
audio → Parakeet-TDT-0.6B-v2 → pyannote diarization → rule engine → review page
```

## The idea

A human reads and corrects **every word** before the transcript ships. Delivered
accuracy is therefore ~100% whichever model you use — so the thing worth
optimising is not word error rate, it's **human correction minutes per audio hour**.

That reframing drives most of the design decisions here:

- **One good model, not an ensemble.** A 3-model ROVER ensemble buys ~2 WER points
  — roughly 3 extra keystrokes per audio minute — for 3× the runtime and a voting
  subsystem. Not worth it when a human is reading the line anyway.
- **Formatting is where the time goes.** Word errors are scattered and cheap to fix.
  Formatting and speaker-label errors are *systematic* — one wrong rule is wrong on
  every line of every file, forever, and you fix it by hand each time. So the rule
  engine is config-driven and tested, and it gets the care.
- **Conservative tagging.** The pipeline never guesses a notation tag. A wrongly
  placed `[inaudible]` costs more than a missing one.

Full reasoning in [`docs/PLAN.md`](docs/PLAN.md); every decision and its "reverse
when" is logged in [`docs/decisions.md`](docs/decisions.md).

## Requirements

- **NVIDIA GPU, ~4 GB VRAM free.** Developed on a GTX 1660 Super (6 GB, Turing).
  Models load one at a time, so 6 GB is comfortable.
- **Python 3.10–3.12** (NeMo's supported range).
- **ffmpeg + ffprobe** on PATH.
- **Free Hugging Face account** with a read token, for pyannote's gated models.

CPU-only works but runs roughly 100× slower — fine for a 2-minute file, not for real work.

## Install

```bash
git clone https://github.com/ccarrott/transcription-app.git
cd transcription-app

# Windows
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

The script is idempotent and tells you what's still broken rather than failing
silently. `-VerifyOnly` checks without installing; `-Force` rebuilds the venv.

Manual equivalent:

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu126
pip install -r requirements.txt
```

**Install torch first, from a CUDA index.** If any CPU-only torch is already
present, `pip install torch --index-url <cuda>` silently does nothing
("Requirement already satisfied") and the whole pipeline runs on the CPU while
looking healthy. Check the build tag, not just that it imports:

```bash
python -c "import torch; print(torch.__version__, torch.version.cuda)"
# want: 2.14.0+cu126 12.6      not: 2.14.0+cpu None
```

Then accept the model terms (same account as your token) and set it:

- https://huggingface.co/pyannote/speaker-diarization-community-1
- `setx HF_TOKEN "hf_..."` on Windows, `export HF_TOKEN=...` elsewhere — then open a **new** terminal.

## Usage

```bash
python src/pipeline.py --input data/samples/interview.mp3
```

Writes `data/outputs/interview.json` (word data) and `interview.html` (review page).
Open the HTML — no server needed.

`data/` is gitignored local scratch and isn't in a fresh clone. The output directory
is created for you; `--input` accepts any path, so put audio wherever you like.

| Flag | What it does |
|---|---|
| `--input <path>` | Any format ffmpeg reads. |
| `--verbatim` | **Verbatim job.** Keeps fillers, stutters, contractions. Default is non-verbatim. |
| `--speakers <n>` | Tell diarization the real speaker count. Helps a lot when you know it. |
| `--clean` | Pre-filter poor audio: high-pass + loudness normalise. See below. |
| `--rules <path>` | A per-job copy of the rules file, for job-specific overrides. |
| `--out <dir>` | Output directory. |

### The review page

Click any word to seek there. Playback highlights the current word and scrolls to
follow. The transcript is directly editable; **Copy transcript** puts the plain text
on your clipboard. Words are tinted where your attention is most likely needed:

| Tint | Meaning |
|---|---|
| orange | model confidence below threshold |
| blue underline | near a speaker-change boundary — a known diarization error cluster |
| pink | non-US spelling, with the US form in the tooltip |

Highlighting is an attention aid, not a filter — the design assumes you read the whole thing.

### Bad audio

```bash
python src/pipeline.py --input noisy.m4a --clean --speakers 2
```

`--clean` runs `highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=11` before transcription:
drops rumble and handling noise below the voice band, then levels the audio to EBU
R128. It's aimed at quiet, clipped or wildly uneven recordings — phone calls,
far-field mics, a laptop on a table.

Leave it **off** for clean audio; it's at best a no-op there. It's any ffmpeg filter
chain, so tune `audio.clean_filter` in the rules file. Denoise (`afftdn`) is
deliberately not a default — it smears consonants, which usually costs more than the
hiss it removes.

## Configuration

`config/style_rules.yaml` is the single source of truth for formatting. **No
formatting rule is hardcoded in Python**, which is what makes the output
deterministic and tunable without touching code.

Things worth knowing before you change it:

- `verbatim: false` is the default, deliberately. Delivering a verbatim job in
  default style is the most expensive single mistake available.
- The notation tag list is **closed**. Only what the style guide lists may be
  emitted — there is no crosstalk tag and no silence tag. A test enforces this.
- `confidence.inaudible_threshold` ships as `null`, so nothing is auto-tagged
  `[inaudible]`. Set a number only after calibrating on real files.
- `spelling.us_flags` is an exact-word map, not suffix regexes — `our$ → or` would
  flag *four, hour, your, flour*. Append as you hit new words; that's the intended use.

Per-job overrides belong in a copy passed with `--rules`, not edited into the defaults.

## How it works

1. **ffmpeg** converts to 16 kHz mono PCM once, reused by both model stages.
2. **Parakeet-TDT-0.6B-v2** (NeMo) transcribes. TDT predicts a duration per token, so
   word-level timestamps are native output — there is no separate forced-alignment stage.
3. **pyannote community-1** produces speaker turns. It's handed the samples in memory
   rather than a path, which avoids torchcodec's FFmpeg-shared-DLL requirement entirely.
4. **`rules.py`** assigns each word a speaker by overlap, applies the style config, and
   marks words for review.
5. **`review.py`** renders the static HTML page.

Models load one at a time and VRAM is freed between stages — that's what keeps a 6 GB
card viable.

### What is deliberately *not* automated

Each of these would produce *formatting* errors if guessed wrong, and formatting errors
are the expensive kind:

`(laughs)` · `(singing)` · `(beep)` / `(censored)` · `[foreign language]` ·
false-start clause removal · speaker labels from names or roles · proper-noun research

The review page surfaces them; you place them.

## Project layout

```
CLAUDE.md              project steering for AI coding agents
config/style_rules.yaml  all formatting rules
docs/PLAN.md           design reasoning and trade-offs
docs/decisions.md      decision log, each with a "reverse when"
docs/rev_style_guide.md  the style rules this encodes
src/asr.py             Parakeet transcription
src/diarize.py         pyannote speaker turns
src/rules.py           style rules → formatted turns
src/review.py          static HTML review page
src/pipeline.py        orchestration / CLI
tests/test_rules.py    the deterministic half — no GPU, <1s
scripts/setup.ps1      install + health check
```

`pytest tests/` runs without a GPU, models, or audio. That's the half where bugs are
silent, so it's the half that's tested.

## Known limits

- **~3.6× real time** on a GTX 1660 Super at batch 1 — about 17 minutes per hour of
  audio. Parakeet's headline throughput figures are an A100 at batch 128.
- **Diarization error rate is real**, especially with crosstalk, 4+ speakers, or similar
  voices. `--speakers` helps when you know the count.
- **Files over 20 minutes are split** at fixed boundaries, so roughly one word per cut
  can be damaged. Low-confidence highlighting usually catches it.
- **Per-word confidence is best-effort** — it depends on a NeMo decoding config that has
  moved between releases. If it's unavailable the run says so and continues; you lose
  only the orange tinting.

## License

Unlicensed / all rights reserved by default. Add a LICENSE file before making this
public if you want others to use it. Note the models carry their own licenses
(Parakeet: CC-BY-4.0; pyannote: MIT, gated).
