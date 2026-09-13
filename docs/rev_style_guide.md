# Rev style guide — extracted rules

Source: [Style Guide References, Rev Help Center](https://support.rev.com/hc/en-us/articles/39516207669517-Style-Guide-References)
(retrieved 2026-09-13). The page also covers Captions, Premium Captions and
Subtitles — **out of scope**, this pipeline produces transcripts. Only the
Transcription Style Guide sections are summarised below, in my own words —
see the link for Rev's actual text.

If Rev updates the page, re-extract and re-check every rule in
`config/style_rules.yaml` against it.

---

## 1. Non-verbatim is the DEFAULT style

The guide's own heading: *"Non-Verbatim (default style)"*. And from the
formatting rubric: **verbatim files captured in the default style score 1/1.**
Getting this backwards is the single most expensive mistake available.

| Element | Verbatim | Non-Verbatim (default) |
|---|---|---|
| Filler words (um, uh) | Include | Remove |
| Stutters | Include | Remove |
| False starts | Include | Remove (unless contextual) |
| Interjections interrupting speech | Include | Remove |
| Laughter | `(laughs)` only | Omit |
| All other sounds | Omit | Omit |

The guide gives a worked example along these lines (my own wording, not theirs):

- **Verbatim:** "So, uh, I was gonna… we should, we should t- try the new place 'cause it's cheap (laughs)."
- **Non-Verbatim:** "We should try the new place because it's cheap."

**Contractions** — non-verbatim corrects informal forms:
`'cause → because`, `gonna → going to`, `wanna → want to`.

Note what the example also does: it drops the whole abandoned opening clause
("So, I was gonna…"). That is a semantic judgement, not a pattern match —
`rules.py` does not attempt it. See §7.

## 2. The notation tag list is CLOSED

The guide is explicit that no tag outside this list may be invented.

| Tag | Usage |
|---|---|
| `[inaudible hh:mm:ss]` | unintelligible or inaudible words |
| `[foreign language hh:mm:ss]` | non-English portions of audio |
| `(singing)` | if lyrics cannot be clearly discerned |
| `(laughs)` / `(laughing)` | **verbatim files only** |
| `(beep)` / `(censored)` | intentionally censored words |

That is the whole list. **There is no `[crosstalk]` tag and no `[silence]` tag**
in the transcription guide — inventing either is a formatting error. The draft
plan specified both.

Square brackets for the two timestamped tags, parentheses for the three
non-timestamped ones. Timestamps are full `hh:mm:ss`.

## 3. Inaudibles

Use only when words are *truly* unintelligible — never as a substitute for
research, and never because a term is unfamiliar.

- Incorrect use counts as an **accuracy** error; malformed tags count as a
  **formatting** error.
- Excessive inaudibles → unclaim the project as "difficult audio".

This asymmetry drives the pipeline's conservative default: a missing tag costs
one correction, a wrong tag costs an accuracy mark. `inaudible_threshold` ships
as `null` (never auto-tag) until calibrated on real files.

## 4. Speaker labels

**Provided labels** — use them when the speaker self-identifies, is introduced,
only one speaker and one name is given, or can be pinned by elimination.

**Inferred labels**, in order of preference:

1. Speaker + Number (default) — `Speaker 1`, `Speaker 2`
2. Speaker's name, if reasonably identifiable
3. Professional role or title (optional)
4. Group label — only when there are too many speakers to track

**Never** use descriptive labels ("Old man") or gender-based identifiers.
The guide states this results in a formatting score of **1/1**.

Lyrics use the speaker label `MUSIC`.

## 5. Accuracy, spelling, profanity

- **Precision:** transcribe exactly what was said, as it was said.
- **Wrong words:** use context clues; research proper nouns and terminology.
- **Spelling & grammar:** **U.S. standard spelling** and English grammar
  conventions, while preserving speech integrity.
- **Profanity:** never censor spoken expletives. Only if the *audio itself* is
  censored do you write `(beep)` or `(censored)`.

> ⚠ **U.S. spelling is a standing trap here.** South African / UK spelling is
> the default instinct: organise, colour, centre, analyse, travelled, realise.
> Rev wants organize, color, center, analyze, traveled, realize. This is a
> systematic error class — every instance in a file is the same mistake. The
> review page flags these; see `config/style_rules.yaml → spelling.us_flags`.

## 6. Dictation, lyrics, timestamps

- **Dictation:** follow spoken formatting instructions ("new paragraph",
  "comma") without transcribing the words themselves. Ignore requests for bold,
  italics or underline.
- **Lyrics:** speaker label `MUSIC`, one line per lyric line ending in a period,
  capitalised line starts, background vocals without parentheses, all repeats
  transcribed in full (no "repeat x2"), ellipses for fadeout.
- **Timestamps:** the transcription style guide specifies **no interval rule**.
  Timestamps are a per-order customer preference, not a core style rule, so
  `timestamps.mode` defaults to `none`. Set it per job.

## 7. Rules that need a human, not code

The pipeline deliberately does not attempt these. Each would produce
*formatting* errors if guessed wrong, and formatting errors are the expensive
kind (PLAN.md §1).

| Rule | Why not automated |
|---|---|
| `(laughs)`, `(singing)`, `(beep)`, `(censored)` | need ears; a classifier's false positive is a formatting error |
| `[foreign language hh:mm:ss]` | Parakeet is English-only and will hallucinate English over other languages rather than flag it — the review page marks low-confidence runs instead |
| False-start clause removal | semantic judgement ("unless contextual") |
| Provided / name / role speaker labels | requires listening to who introduces whom |
| Proper-noun and terminology research | the guide explicitly requires research, not guessing |
| Unclaiming (difficult audio, no English, ToS) | a decision, not a transform |

## 8. Rubrics

Files are scored 1–5 on two axes (summarised):

**Accuracy** — top marks allow the odd mistake; a middle score means mistakes are
common and need several fixes; the bottom score is an unfinished or unusable file.

**Formatting** — the same scale, applied to tag and speaker-label mistakes and to
how closely the guidelines were followed.

**Automatic 1s:** verbatim project delivered in default style; descriptive or
gender-based speaker labels.

## 9. Project-specific instructions

Customer requests only override the style guide when they arrive through the
job's official special-instructions field; anything else that contradicts the
guide is ignored.

So per-job overrides go in a copy of `style_rules.yaml`, not into the defaults.
