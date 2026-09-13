# Decisions

Running log. Newest at the bottom. One entry per decision that would otherwise
get re-litigated. Record the *reason*, not just the choice — a decision without
its reason gets reversed by the next person who forgets it, including you.

Format: `D-nn · date · decision · because · reverse when`

---

## D-01 · 2026-09-13 · Canary-Qwen-2.5B is out; Parakeet-TDT-0.6B-v2 is primary

**Because:** GTX 1660 Super is 6 GB, Turing sm_75 — no bf16 (needs Ampere+), no
tensor cores (TU116), and fp16 is unreliable on the 16-series. Canary-Qwen at
fp16 is 5.0 GB of weights before CUDA context (~0.5 GB), activations, or KV
cache. Published deployment configs start at 8 GB. It does not fit.

Parakeet-TDT-0.6B-v2: ~2.4 GB fp32, 6.05% WER on Open ASR, native word
timestamps, T4 (same sm_75) on its tested-hardware list.

**Cost of the swap:** ~0.4 WER points against Canary-Qwen's ~5.63%. At 150
wpm that is under one extra correction per minute of audio, for a human who is
reading every line anyway.

**Reverse when:** a GPU with ≥ 8 GB and bf16 support (Ampere or newer) exists.

---

## D-02 · 2026-09-13 · No ROVER ensemble. One model.

**Because:** the human corrects every word, so delivered accuracy is ~100%
regardless. The ensemble's ~3.9% vs ~6.05% WER is ≈3 extra corrections per
minute of audio — keystrokes for someone already reading the line. It costs 3×
runtime, a voting subsystem, three model downloads, and (see D-03) a forced
alignment stage that otherwise would not exist.

**Reverse when:** the correction log from PLAN.md step 6 shows *word* errors —
not speaker or formatting errors — dominating correction time. Measure first.

**Note:** if it is ever revived, ROVER's real value is the **disagreement
signal** for highlighting, not the voted transcript. Model disagreement is a
better confidence estimate than any single model's logprobs. Two models give
most of that; three is not required.

---

## D-03 · 2026-09-13 · No forced-alignment stage

**Because:** two reasons.

1. **It is not needed.** Parakeet-TDT predicts a duration per token, so word
   timestamps are native output (NeMo exposes word/segment/char level).
   faster-whisper gives them with `word_timestamps=True`.
2. **The draft plan had it in the wrong place anyway.** The diagram ran
   `ROVER → alignment`, but ROVER builds its word transition network *from*
   time-aligned hypotheses. Alignment is an input to voting, not an output.
   Done properly it would be three alignment passes before voting, not one after.

Deletes `src/align/`, wav2vec2, and the WhisperX dependency.

**Reverse when:** an ensemble returns and needs a common time axis. Use
`torchaudio.functional.forced_align` — already in torch, no new dependency.

---

## D-04 · 2026-09-13 · Static HTML review page, not Streamlit

**Because:** Streamlit reruns the whole script on every widget interaction, so
every keystroke in a transcript editor re-executes the page, and there is no
clean binding between audio position and document position. It fights both
things the UI exists to do.

Native HTML does it with no dependency: `<audio>.currentTime` for click-to-seek,
`contenteditable` for editing, `<mark>` + one CSS class for confidence
highlighting. Output is a self-contained file — no server, no port, archivable
with the job.

**Reverse when:** the static page measurably falls short of something needed.

---

## D-05 · 2026-09-13 · Flat `src/`, five files

**Because:** `src/asr/{canary,parakeet,whisper_backend,ensemble}.py` is four
files for two ~30-line wrappers once D-01 and D-02 land. The token-efficiency
argument for splitting is real, but the split that carries it — rules separate
from ASR — survives in a flat layout.

`asr.py · diarize.py · rules.py · review.py · pipeline.py`

**Reverse when:** one file genuinely stops fitting in your head. Split that one.

---

## D-06 · 2026-09-13 · One model resident at a time

**Because:** 6 GB. Parakeet (2.4 GB) + pyannote + faster-whisper together do not
fit; sequentially they fit easily. Load → run → free → next, with JSON on disk
between stages.

This is also what keeps a future ensemble physically possible on this card, so
it is worth holding to even when only one model is in play.

**Reverse when:** never, on this hardware.

---

## D-07 · 2026-09-13 · Style rules live in YAML, never in Python

**Because:** formatting errors are systematic — one wrong rule is wrong on every
line of every file, and a human pays for it by hand each time. Fixing a rule in
config fixes it permanently and is testable without a GPU. A rule hardcoded in
Python is a rule that needs a code change and a code review to tune.

This is the highest-leverage part of the project. See PLAN.md §1.

**Reverse when:** never.

---

## D-08 · 2026-09-13 · Style guide encoded; three of the draft's rules were wrong

Rev's actual guide was read and extracted into `docs/rev_style_guide.md`. It
contradicted the draft plan in three places, all of them scoring-relevant:

1. **Non-verbatim is the DEFAULT style**, not verbatim. The draft had
   `verbatim: true`. A verbatim job delivered in default style is an automatic
   **1/1** on the formatting rubric. This was the most expensive available
   mistake and it was sitting in the config as the default.
2. **The notation tag list is closed** — "Do not create a notation tag not
   listed below." The draft specified `[crosstalk]` and `[silence]`; **neither
   exists** in the transcription guide. Emitting them is a formatting error on
   every occurrence. Both deleted, along with the overlap-detection logic that
   would have produced them.
3. **`[inaudible hh:mm:ss]`** — full hours-minutes-seconds in square brackets.
   The guessed `[inaudible {mm}:{ss}]` was malformed, which the guide counts as
   a formatting error.

Also encoded: U.S. spelling flags (en-ZA is the local default, so this is a
standing systematic error class), never censoring profanity, and speaker labels
numbered by first appearance with descriptive/gender labels forbidden
(another automatic 1/1).

**Deliberately NOT automated** (guide §7): `(laughs)`, `(singing)`, `(beep)`,
`(censored)`, `[foreign language]`, false-start clause removal, and name/role
speaker labels. Each needs human ears or judgement, and a classifier's false
positive is a formatting error — the exact cost this project exists to avoid.

**Reverse when:** Rev updates the guide. Re-extract, re-check every value.

---

## D-09 · 2026-09-13 · Text transforms happen per word, never at render time

**Because:** contraction expansion originally ran in `_join()`, on the assembled
string. The HTML review page builds its spans from the *word list*, so it showed
"gonna" while the exported transcript said "going to" — the reviewer would proof
one text and deliver another. Caught by screenshotting the page rather than
trusting the plain-text output.

Any transform that changes what ships now runs in `rules.apply` at word level.
`tests/test_rules.py::test_review_page_shows_exactly_what_gets_delivered` asserts
the page and the export are byte-identical.

**Reverse when:** never. This is the failure mode that makes a review tool worse
than useless — it launders errors past the reviewer.

---

## D-10 · 2026-09-13 · Torch comes from the cu126 index, and the build tag is checked

Two things bit during setup, both worth not rediscovering:

1. **`pip install torch --index-url <cuda>` is a no-op if any torch is already
   installed.** pip checks that the *package* is present, not which build. A
   CPU-only wheel already in the venv produces "Requirement already satisfied",
   nothing is replaced, and the whole pipeline silently runs on the CPU ~50×
   slower. `setup.ps1` now reads `torch.__version__` + `torch.version.cuda`,
   uninstalls a `+cpu` build, and reinstalls with `--force-reinstall`.
2. **cu124 stops at torch 2.6.0.** Current torch (2.14) is on **cu126**. The
   original cu124 URL would have resolved nothing even on a clean venv.

On sm_75: Turing is fine. The "PyTorch doesn't support cu126 sm_75" threads are
about **ARM/aarch64** builds, where official binaries only carry Hopper and
Blackwell. Windows x86_64 wheels include sm_75, and CUDA 13.0 makes Turing the
*minimum* supported arch rather than a dropped one.

**Reverse when:** torch moves past what cu126 serves. Check
`https://download.pytorch.org/whl/cu<N>/torch/` for a wheel matching your Python
(`cp312`) and platform (`win_amd64`), and update `$CudaIndex` in `setup.ps1`.

---

## D-11 · 2026-09-13 · pyannote gets samples in memory, not a file path

**Because:** pyannote 4.x decodes audio paths through torchcodec, which needs
FFmpeg **shared** DLLs on Windows. The common Gyan `full_build` is static and
ships none, so every run died with `Could not load libtorchcodec_core9.dll`.

The obvious fix is installing the `full-shared` build. The better one: we already
convert to 16 kHz mono PCM with ffmpeg one step earlier, so passing a path made a
native codec library re-decode a file we had just written. `pyannote/audio/core/io.py`
returns at `if "waveform" in file:` before torchcodec is touched — which the
library's own error message recommends — and reading raw PCM is stdlib `wave`.

Removes a fragile native-DLL dependency from the pipeline permanently.

Also in 4.x: `use_auth_token` → `token`, and the return is an object carrying
`.speaker_diarization` rather than a bare `Annotation`. `exclusive_speaker_diarization`
(non-overlapping turns) is preferred where present — pyannote documents it for
exactly this, reconciling diarization against imprecise transcription timestamps.

**Reverse when:** never. Feeding samples directly is strictly less machinery.

---

## D-12 · 2026-09-13 · `--clean` is opt-in audio preprocessing, and that is all

**Because:** asked for a "bad audio mode". The evidence-free version of that is a
denoise/enhancement stack. The cheap version is two ffmpeg filters — `highpass=f=80`
and `loudnorm` — which address the two things that measurably hurt ASR on real
recordings: sub-voice-band rumble, and levels that are too quiet, clipped or uneven.
No new dependency; ffmpeg is already in the pipeline.

**Off by default** because on clean audio it is at best a no-op. `afftdn` denoise is
deliberately excluded: it smears consonants, usually costing more than the hiss it
removes.

**Reverse when:** the correction log shows word errors concentrated in poor-audio
files *and* `--clean` measurably fails to help. Then it is worth looking at a real
speech enhancement model — not before.

---

## Correction log (fill this in from PLAN.md step 6)

The table that decides what to build next. Log real files.

| Date | File | Audio min | Review min | Word fixes | Speaker fixes | Format fixes |
|---|---|---|---|---|---|---|
| | | | | | | |

If **format** dominates → tune `style_rules.yaml`.
If **speaker** dominates → tune pyannote (clustering threshold, `num_speakers` hint).
If **word** dominates → D-02 is reversible; a second model earns its place.
