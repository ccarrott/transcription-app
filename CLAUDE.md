# Transcription Pipeline

Local, free, English-only ASR. Audio in → formatted transcript out.

A human reads and corrects **every word** before delivery. Delivered accuracy is
therefore ~100% regardless of model choice. The only thing this project can
actually optimise is **human correction minutes per audio hour**. Optimise that,
not WER.

## Hard constraints

- **GPU: GTX 1660 Super, 6 GB VRAM, Turing (sm_75).** No bf16, no tensor cores,
  fp16 is unreliable on the 16-series. Practical ceiling is ~4 GB of fp32
  weights resident. This rules out Canary-Qwen-2.5B — see `docs/decisions.md` D-01.
- **Free and local.** No cloud APIs, no paid services, no per-minute billing,
  ever. This is the point of the project, not a preference.
- **One model in VRAM at a time.** Load → transcribe → free → next. Intermediates
  go to JSON on disk. Never hold two ASR models resident.

## Stack

```
audio → Parakeet-TDT-0.6B-v2 (NeMo)     word timestamps come free with TDT
      → pyannote.audio 3.1              speaker turns
      → src/rules.py + config/style_rules.yaml
      → data/outputs/<name>.html        static review page, opened in a browser
```

No forced-alignment stage: TDT predicts token durations, so word timestamps are
native output. No Streamlit: see D-04.

## Commands

- `python src/pipeline.py --input <audio>` → writes `data/outputs/<name>.json` and `.html`
- `pytest tests/`
- Review: open the generated `.html`. It is a single file, no server.

## Style guide (read before touching rules.py)

`docs/rev_style_guide.md` holds the extracted rules. Three that bite:

- **Non-verbatim is Rev's DEFAULT.** A verbatim job delivered in default style
  scores 1/1. `verbatim: false` unless the job says otherwise.
- **The notation tag list is CLOSED** — `[inaudible hh:mm:ss]`,
  `[foreign language hh:mm:ss]`, `(singing)`, `(laughs)`, `(beep)`/`(censored)`.
  There is no crosstalk tag and no silence tag. Inventing one is a formatting error.
- **U.S. spelling.** en-ZA is the local default, so this is a standing
  systematic error class — flagged in the review page, never auto-corrected.

## Conventions

- Formatting rules live in `config/style_rules.yaml`. **Never hardcode a
  formatting rule in Python.** The rule engine reads config; that is what makes
  it deterministic and tunable without touching code.
- **The review page must show exactly what gets delivered.** Any text transform
  happens per word in `rules.apply`, never at render time — otherwise the
  reviewer proofs one string and ships another. Guarded by a test.
- Flat `src/`. Do not split a module until it is genuinely too big to hold in
  your head. Four 30-line files in a package is not modularity.
- Every deliberate shortcut gets a `ponytail:` comment naming its ceiling and
  the upgrade path.
- Non-trivial logic leaves one runnable check behind. `tests/test_rules.py` is
  the one that matters — formatting bugs are systematic and silent.

## Do not

- Do not build the 3-model ROVER ensemble without measured evidence that
  correction time drops. See D-02.
- Do not add a dependency for something `torchaudio`, `pathlib`, `json`, or
  `re` already does.
- Do not commit `data/`, audio files, or model weights.
- Do not let an LLM rewrite transcript text. LLMs silently "fix" verbatim
  speech. They are for the rule engine's logic, never for the words.
