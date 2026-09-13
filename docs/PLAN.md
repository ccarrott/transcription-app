# PLAN — Free, local, English-only transcription

Supersedes `transcription-workflow-plan.md`, the original draft — kept locally
but gitignored, since a known-wrong plan at the repo root only confuses readers.
Where the two disagree, this file wins. The reasoning behind each change is in
`decisions.md`.

---

## 1. The essence

Strip the draft plan down and one sentence is left:

> **A human reads and corrects every word before delivery.**

Everything follows from that, and the draft plan half-noticed it — its own §5
admits "final delivered accuracy is effectively 100% either way" — then went on
to design around WER anyway. Taking the sentence seriously changes the target:

| | Draft plan | This plan |
|---|---|---|
| Optimises | word error rate | human correction minutes per audio hour |
| Best config | 3-model ROVER ensemble, ~3.9% WER | one model, ~6% WER |
| Why | lowest published WER | the other 2 points of WER are corrected by a human who was reading that line regardless |

At 150 words/minute, 6.05% WER vs 3.9% WER is about **3 extra corrections per
minute of audio**. Each is a keystroke or two for someone already reading the
line. That is the entire prize the ensemble buys, and it costs 3× runtime, a
voting subsystem, and three model downloads.

Meanwhile the draft plan's own §5 names where the time actually goes:

> "Diarization and formatting-rule errors (speaker labels, timestamp placement,
> verbatim conventions) are usually a bigger time cost during full review than
> raw word errors."

That is correct, and it is the finding the plan should have been built on.
**Formatting and speaker errors are systematic** — one wrong rule produces the
same wrong output on every line of every file, and a human fixes it by hand
every time. Word errors are scattered and cheap; rule errors are repetitive and
expensive. Fixing a rule once in `style_rules.yaml` fixes it forever, on every
future file. That is where the leverage is.

**So the project is not an ASR project.** It is a formatting and review-ergonomics
project that happens to need an ASR model at the front. Budget effort
accordingly: the rule engine and the review page deserve the care, the ASR stage
deserves one good model and no further thought.

---

## 2. The hardware reality check

The draft plan is built around Canary-Qwen-2.5B. That model does not fit this
machine.

**GTX 1660 Super — 6 GB VRAM, Turing (sm_75), TU116 die:**

- **No bf16.** bf16 needs Ampere (sm_80) or newer. Canary-Qwen's published
  inference path is bf16.
- **No tensor cores.** TU116 is the cut-down Turing die — the RTX 20-series has
  them, the GTX 16-series does not.
- **fp16 is unreliable on the 16-series.** The well-known NaN/black-output class
  of bugs (the reason Stable Diffusion users on 16-series cards run `--no-half`)
  is this exact hardware.
- **The arithmetic.** 2.5B params × 2 bytes (fp16) = 5.0 GB of weights. CUDA
  context alone takes ~0.4–0.5 GB. That leaves nothing for activations or the
  decoder's KV cache. Published deployment configs for Canary-Qwen start at 8 GB.

Conclusion: Canary-Qwen-2.5B is out. Not "slow" — out. Any plan that keeps it is
aspirational rather than real.

**What does fit comfortably:**

| Component | Size resident | Fits 6 GB? |
|---|---|---|
| Parakeet-TDT-0.6B-v2, fp32 | ~2.4 GB | yes, with headroom |
| faster-whisper large-v3, int8 | ~1.6 GB | yes |
| pyannote.audio 3.1 | < 1 GB | yes |

Turing is well-supported for all three — Parakeet's own tested-hardware list
includes the T4, which is the same sm_75 architecture as this card.

Note the models fit **sequentially, not concurrently**. Load one, transcribe,
free the VRAM, load the next, passing JSON between stages on disk. That is a
hard rule in `CLAUDE.md`, and it is what keeps even a future ensemble possible
on 6 GB.

---

## 3. Three structural problems in the draft plan

Independent of hardware, the draft pipeline has three things that do not work as
drawn.

### 3a. The alignment stage is in the wrong place — and is not needed

The draft diagram runs `ROVER voting → forced alignment`. ROVER cannot work in
that order: the algorithm builds a **word transition network from time-aligned
hypotheses**, so it needs word timestamps as *input*. Aligning after voting is
backwards. Doing it properly would mean three alignment passes before voting,
not one after.

Which is moot, because the alignment stage should not exist at all:

- **Parakeet-TDT emits word-level timestamps natively.** TDT ("token and
  duration transducer") predicts a duration alongside each token — timestamps
  are a direct output, not something recovered afterwards. NeMo exposes word,
  segment and char level.
- **faster-whisper** produces word timestamps with `word_timestamps=True`.

So `src/align/forced_align.py`, `wav2vec2`, and the WhisperX dependency all
disappear. A whole pipeline stage, deleted, by reading the model card.

*(If a future ensemble does happen, that is when forced alignment comes back —
to put three hypotheses on a common time axis. `torchaudio.functional.forced_align`
is already in torch; no new dependency then either.)*

### 3b. Streamlit is the wrong tool for this UI

Streamlit reruns the entire script top-to-bottom on every widget interaction.
For a transcript editor that means: every keystroke in a text field re-executes
the page, and there is no clean binding between audio playback position and
document position. It fights the two things this UI exists to do.

A single static HTML file does it better and with zero dependencies:

- `<audio>` is a native element with `currentTime` — click a word, seek to it.
- `contenteditable` is native editing.
- `<mark>` and one CSS class handle confidence highlighting.
- No server to start, no port, no `streamlit run`. Double-click the file.

Roughly 150 lines, no `pip install`, and the output file is self-contained — it
can be opened on any machine, archived with the job, or emailed.

### 3c. The `src/` tree is a package built for four functions

`src/asr/{canary,parakeet,whisper_backend,ensemble}.py` is four files for what is
two ~30-line model wrappers once Canary and the ensemble are cut. Same for
`postprocess/{rules_engine,formatters}.py`.

Flat `src/` instead — and the token-efficiency argument for splitting still
holds, because the split that matters (rules separate from ASR) is present
either way:

```
src/
├── asr.py          parakeet + faster-whisper wrappers
├── diarize.py      pyannote
├── rules.py        applies config/style_rules.yaml
├── review.py       renders the static HTML review page
└── pipeline.py     audio in → transcript out
tests/
└── test_rules.py
```

Five files instead of eleven. Split one later if it genuinely gets too big.

---

## 4. The pipeline

```
audio file
    │
    ▼
[1] Parakeet-TDT-0.6B-v2 (NeMo)
      → text + word-level timestamps + per-word confidence
      → chunk at ~20 min; the model does 24 min single-pass with full attention
    │  (free VRAM before the next stage)
    ▼
[2] pyannote.audio 3.1
      → speaker turns (needs a free HF account + model terms click-through)
    │
    ▼
[3] merge: assign each word a speaker by timestamp overlap
    │
    ▼
[4] src/rules.py + config/style_rules.yaml
      non-verbatim cleanup (fillers, stutters, contractions) ·
      [inaudible hh:mm:ss] below the confidence floor ·
      speaker labels numbered by first appearance ·
      review flags: low confidence, speaker boundaries, non-US spelling
      (no [crosstalk] and no [silence] — the guide's tag list is closed,
       see docs/rev_style_guide.md §2)
    │
    ▼
[5] data/outputs/<name>.html   static review page
      audio player · click-to-seek · inline edit · low-confidence words marked
    │
    ▼
[6] human read-through → export
```

Everything local, everything free, no account except the free Hugging Face one
pyannote's gated models require.

---

## 5. Build order

1. **Environment.** venv, torch with a CUDA build supporting sm_75, `nemo_toolkit[asr]`,
   `pyannote.audio`, `pyyaml`, `pytest`. Confirm `torch.cuda.is_available()` and that
   Parakeet loads inside 6 GB before writing anything else.
2. **`asr.py`, Parakeet only.** Run it on 2–3 real files. Check the word timestamps
   are sane — this is the assumption the whole plan rests on.
3. **`rules.py` + `style_rules.yaml` + `test_rules.py`.** Before diarization,
   because this is where the time savings live and it is testable without a GPU.
4. **`diarize.py` + the word/speaker merge.** Check it on your actual speaker
   counts and crosstalk patterns.
5. **`review.py`.** The static HTML page.
6. **Calibrate.** Run real files. Time yourself. Log corrections by category in
   `decisions.md` — word errors vs speaker errors vs formatting errors. That
   table decides everything from here: if formatting dominates, tune the rules;
   if speakers dominate, tune pyannote; if word errors dominate, *then* a second
   model earns its place.

Step 6 is the point of the whole document. Everything before it is a guess.

---

## 6. What was deliberately left out

| Left out | Add it when |
|---|---|
| Canary-Qwen-2.5B | there is a GPU with ≥ 8 GB and bf16 (Ampere or newer) |
| 3-model ROVER ensemble | step 6's log shows word errors dominating correction time |
| wav2vec2 forced alignment | an ensemble needs a common time axis |
| Streamlit review app | the static page measurably falls short |
| `scripts/run_pipeline.sh` | `python src/pipeline.py --input <file>` stops being one line |
| README.md | someone other than you reads this repo |

---

## 7. One thing to settle before building

The draft plan raised it and it is still unresolved: **Rev's contributor terms
generally restrict using ASR to produce work submitted as human transcription.**
Worth reading the current agreement, because the downside is account
termination, and it is sharper if any audio is confidential (legal, medical).

The pipeline is identical whatever the answer — it is a good local transcription
tool regardless of where the audio comes from — so this is a decision about
where you point it, not about what to build.

---

## Sources

- [nvidia/parakeet-tdt-0.6b-v2 — Hugging Face](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) — 6.05% WER, native word/segment/char timestamps, 24-min single pass, T4 among tested hardware
- [nvidia/canary-qwen-2.5b — Hugging Face](https://huggingface.co/nvidia/canary-qwen-2.5b)
- [Canary-Qwen 2.5B hardware compatibility](https://www.madebyagents.com/models/nvidia-canary-qwen-2-5b) — practical deployment configs start at 8 GB VRAM
- [Canary-1B-v2 & Parakeet-TDT-0.6B-v3 (arXiv 2509.14128)](https://arxiv.org/html/2509.14128v1)
