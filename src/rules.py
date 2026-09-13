"""Turn ASR word output into a Rev-style transcript.

Every tunable rule lives in config/style_rules.yaml; nothing formatting-related
is hardcoded here. See docs/decisions.md D-07 and docs/rev_style_guide.md.

The intermediate format throughout the pipeline is a flat list of word dicts:

    {"word": "hello", "start": 1.23, "end": 1.45, "conf": 0.98, "speaker": "SPEAKER_00"}

conf may be None (the model did not report one). Everything downstream must
degrade gracefully when it is.
"""
from __future__ import annotations

import bisect
import re
from pathlib import Path

import yaml

RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "style_rules.yaml"

# Review-flag reasons. review.py maps these to CSS classes, so they are shared
# constants rather than loose strings - renaming one here used to silently break
# the highlighting over there.
FLAG_CONFIDENCE = "low confidence"
FLAG_SPEAKER = "speaker boundary"
FLAG_SPELLING = "US spelling"  # emitted as "US spelling: <suggestion>"


def load_rules(path: str | Path = RULES_PATH) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def hhmmss(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _bare(word: str) -> str:
    """Lowercased word with surrounding punctuation stripped, for comparisons."""
    return word.strip().strip(".,?!;:\"'’“”").lower()


# --------------------------------------------------------------------------
# speaker assignment
# --------------------------------------------------------------------------

def assign_speakers(words: list[dict], segments: list[dict]) -> list[dict]:
    """Give each word the speaker of the diarization segment it overlaps most.

    Words overlapping nothing keep speaker None; to_turns folds them into the
    surrounding turn rather than inventing a speaker.
    """
    # ponytail: O(words x segments) scan — ~5s on a 60-min file, which is noise
    # next to ASR runtime. Bisect on sorted segment starts if that changes.
    for w in words:
        best, most = None, 0.0
        for seg in segments:
            overlap = min(w["end"], seg["end"]) - max(w["start"], seg["start"])
            if overlap > most:
                best, most = seg["speaker"], overlap
        w["speaker"] = best
    return words


# --------------------------------------------------------------------------
# non-verbatim cleanup
# --------------------------------------------------------------------------

def strip_disfluencies(words: list[dict], rules: dict) -> list[dict]:
    """Drop filler words, false-start fragments and stutters. Non-verbatim only.

    Mostly a light touch in practice: Parakeet already normalises away many
    disfluencies rather than transcribing them. The reviewer is the real filter
    for anything semantic (see docs/rev_style_guide.md §7).
    """
    cfg = rules["non_verbatim"]
    # str() because YAML 1.1 reads bare no/yes/on/off as booleans — quoting them
    # in the config is the real fix, this keeps a future unquoted edit harmless.
    fillers = {str(f).lower() for f in cfg["filler_words"]}
    repeatable = {str(r).lower() for r in cfg["repeatable"]}

    out: list[dict] = []
    for w in words:
        tok = _bare(w["word"])
        if not tok:
            continue
        if tok in fillers:
            continue
        if w["word"].strip().endswith("-"):  # false-start fragment: "m-"
            continue
        if out and tok not in repeatable and _bare(out[-1]["word"]) == tok:
            out[-1]["end"] = w["end"]  # collapse "the, the" into one word
            continue
        out.append(w)
    return out


def expand_contractions(text: str, rules: dict) -> str:
    """'cause -> because, gonna -> going to, ... Non-verbatim only."""
    for informal, formal in rules["non_verbatim"]["expand_contractions"].items():
        # (?<!\w) rather than \b so leading-apostrophe forms ('cause, 'em) match.
        text = re.sub(rf"(?<!\w){re.escape(informal)}\b", formal, text, flags=re.IGNORECASE)
    return text


def expand_contractions_words(words: list[dict], rules: dict) -> list[dict]:
    """Expand in place, per word, so the review page and the exported text agree.

    Doing this at join time instead would leave the HTML showing "gonna" while
    the delivered transcript said "going to" — the reviewer would be proofing
    text that is not what ships.
    """
    for w in words:
        if not w.get("inaudible"):
            w["word"] = expand_contractions(w["word"], rules)
    return words


# --------------------------------------------------------------------------
# confidence -> tags and flags
# --------------------------------------------------------------------------

def mark_inaudible(words: list[dict], rules: dict) -> list[dict]:
    """Replace words below the confidence floor with the inaudible tag.

    Conservative by design. Under Rev's rubric a wrongly placed inaudible is an
    ACCURACY error, while a missed one costs the reviewer one correction. So
    inaudible_threshold ships as null and this is a no-op until calibrated.
    """
    threshold = rules["confidence"]["inaudible_threshold"]
    if threshold is None:
        return words

    template = rules["tags"]["inaudible"]
    out: list[dict] = []
    merge = rules["confidence"]["merge_adjacent_inaudible"]
    for w in words:
        if w.get("conf") is not None and w["conf"] < threshold:
            if merge and out and out[-1].get("inaudible"):
                out[-1]["end"] = w["end"]  # one tag for a run, not one per word
                continue
            out.append({**w, "word": template.format(t=hhmmss(w["start"])), "inaudible": True})
        else:
            out.append(w)
    return out


def flag_for_review(words: list[dict], rules: dict) -> list[dict]:
    """Mark words the reviewer's eye should land on. Cosmetic — changes no text.

    Three signals: low model confidence, proximity to a speaker change (a known
    diarization error cluster), and non-U.S. spelling (style guide §5).
    """
    cfg = rules["confidence"]
    near = cfg["flag_near_speaker_change_seconds"]
    us_flags = {k.lower(): v for k, v in (rules.get("spelling", {}).get("us_flags") or {}).items()}

    # Sorted, because words arrive in time order - so bisect finds the nearest
    # boundary instead of scanning every one per word.
    changes = [
        w["start"] for i, w in enumerate(words)
        if i and w.get("speaker") != words[i - 1].get("speaker")
    ]

    def near_boundary(t: float) -> bool:
        i = bisect.bisect_left(changes, t)
        return any(abs(t - changes[j]) <= near
                   for j in (i - 1, i) if 0 <= j < len(changes))

    for w in words:
        reasons = []
        if w.get("conf") is not None and w["conf"] < cfg["highlight_threshold"]:
            reasons.append(FLAG_CONFIDENCE)
        if near_boundary(w["start"]):
            reasons.append(FLAG_SPEAKER)
        suggestion = us_flags.get(_bare(w["word"]))
        if suggestion:
            reasons.append(f"{FLAG_SPELLING}: {suggestion}")
        w["flags"] = reasons
    return words


# --------------------------------------------------------------------------
# assembly
# --------------------------------------------------------------------------

def to_turns(words: list[dict], rules: dict) -> list[dict]:
    """Group consecutive words into speaker turns with Rev-style labels.

    Labels are numbered by order of first appearance, not by pyannote's
    arbitrary SPEAKER_xx ordering.
    """
    fmt = rules["speakers"]["label_format"]
    start_index = rules["speakers"]["start_index"]
    names: dict[str | None, str] = {}
    turns: list[dict] = []

    for w in words:
        spk = w.get("speaker")
        if spk is None and turns:
            turns[-1]["words"].append(w)  # unassigned word joins the current turn
            continue
        if spk not in names:
            names[spk] = fmt.format(n=len(names) + start_index)
        label = names[spk]
        if not turns or turns[-1]["speaker"] != label:
            turns.append({"speaker": label, "start": w["start"], "words": []})
        turns[-1]["words"].append(w)

    return turns  # a turn is only created immediately before a word joins it


def _join(words: list[dict], rules: dict) -> str:
    # Contractions are already expanded per word (expand_contractions_words), so
    # this only tidies spacing. Keep it that way — the HTML spans are built from
    # the same word list and must match this output exactly.
    text = " ".join(w["word"] for w in words)
    text = re.sub(r"\s+([.,?!;:])", r"\1", text)  # no space before punctuation
    return re.sub(r"\s+", " ", text).strip()


def render(turns: list[dict], rules: dict) -> str:
    """Final plain-text transcript."""
    stamp_mode = rules["timestamps"]["mode"]
    stamp_fmt = rules["timestamps"]["format"]

    lines = []
    for t in turns:
        stamp = f"{stamp_fmt.format(t=hhmmss(t['start']))} " if stamp_mode == "every_turn" else ""
        lines.append(f"{t['speaker']} {stamp}{_join(t['words'], rules)}")

    joiner = "\n\n" if rules["speakers"]["blank_line_between_turns"] else "\n"
    return joiner.join(lines)


def apply(words: list[dict], segments: list[dict], rules: dict) -> list[dict]:
    """Full word list + diarization segments -> labelled, formatted turns."""
    words = assign_speakers(words, segments)
    if not rules["verbatim"]:
        words = strip_disfluencies(words, rules)
        words = expand_contractions_words(words, rules)
    words = mark_inaudible(words, rules)
    words = flag_for_review(words, rules)
    return to_turns(words, rules)
