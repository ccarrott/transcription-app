"""Tests for the deterministic half of the pipeline.

This is the file that matters. Formatting errors are systematic — one wrong
rule is wrong on every line of every file, and a human pays for it by hand each
time (PLAN.md §1). ASR quality you judge by ear; this you judge here.

    pytest tests/

No GPU, no models, no audio — runs in under a second.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import rules as R  # noqa: E402

RULES = R.load_rules()


def words(text: str, start: float = 0.0, conf: float | None = 0.99) -> list[dict]:
    """Build a word list from a string, half a second per word."""
    return [
        {"word": w, "start": start + i * 0.5, "end": start + i * 0.5 + 0.4, "conf": conf}
        for i, w in enumerate(text.split())
    ]


def seg(start: float, end: float, speaker: str) -> dict:
    return {"start": start, "end": end, "speaker": speaker}


def text_of(turns: list[dict], rules: dict = RULES) -> str:
    return R.render(turns, rules)


# ---------------------------------------------------------------------------
# the style guide's own worked example
# ---------------------------------------------------------------------------

GUIDE_VERBATIM = "And so, um, I guess I think we should go to the, the m- m- movies tonight 'cause of the discount"


def test_non_verbatim_removes_fillers_stutters_and_expands_contractions():
    """docs/rev_style_guide.md §1. Non-verbatim is Rev's DEFAULT style."""
    ws = words(GUIDE_VERBATIM)
    turns = R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES)
    out = text_of(turns)

    assert "um" not in out.split(), f"filler survived: {out}"
    assert "m-" not in out, f"false-start fragment survived: {out}"
    assert "the, the" not in out and "the the" not in out, f"stutter survived: {out}"
    assert "because" in out, f"'cause not expanded: {out}"
    assert "'cause" not in out
    assert "movies tonight" in out


def test_verbatim_keeps_everything():
    ws = words(GUIDE_VERBATIM)
    verbatim = {**RULES, "verbatim": True}
    out = text_of(R.apply(ws, [seg(0, 60, "SPEAKER_00")], verbatim), verbatim)

    tokens = [R._bare(t) for t in out.split()]  # "um," -> "um"
    assert "um" in tokens, f"verbatim must keep fillers: {out}"
    assert "m-" in out, f"verbatim must keep false starts: {out}"
    assert out.count("the, the") == 1, f"verbatim must keep stutters: {out}"
    assert "'cause" in out, "verbatim must not expand contractions"


# ---------------------------------------------------------------------------
# speaker labels — descriptive or gender labels are an automatic 1/1
# ---------------------------------------------------------------------------

def test_speakers_numbered_by_first_appearance_not_pyannote_order():
    """pyannote's SPEAKER_xx numbering is arbitrary; ours must follow the audio."""
    ws = words("one two three four")
    segments = [seg(0, 1.0, "SPEAKER_07"), seg(1.0, 3.0, "SPEAKER_02")]
    turns = R.apply(ws, segments, RULES)

    assert turns[0]["speaker"] == "Speaker 1:"
    assert turns[1]["speaker"] == "Speaker 2:"


def test_consecutive_same_speaker_words_form_one_turn():
    ws = words("a b c d e f")
    turns = R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES)
    assert len(turns) == 1


def test_unassigned_words_join_the_current_turn_not_a_new_speaker():
    """A word overlapping no segment must not invent Speaker 2."""
    ws = words("one two three")
    turns = R.apply(ws, [seg(0, 0.6, "SPEAKER_00")], RULES)
    labels = {t["speaker"] for t in turns}
    assert labels == {"Speaker 1:"}, labels


# ---------------------------------------------------------------------------
# notation tags — the list is CLOSED (style guide §2)
# ---------------------------------------------------------------------------

def test_inaudible_is_off_by_default():
    """A wrongly placed inaudible is an ACCURACY error. Default must be null."""
    assert RULES["confidence"]["inaudible_threshold"] is None
    ws = words("barely audible words", conf=0.01)
    out = text_of(R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES))
    assert "inaudible" not in out


def test_inaudible_tag_format_and_merging_when_enabled():
    tuned = {**RULES, "confidence": {**RULES["confidence"], "inaudible_threshold": 0.4}}
    ws = words("clear mumble mumble clear", conf=0.9)
    ws[1]["conf"] = ws[2]["conf"] = 0.1

    out = text_of(R.apply(ws, [seg(0, 60, "SPEAKER_00")], tuned), tuned)
    assert out.count("[inaudible") == 1, f"adjacent runs must merge: {out}"
    assert "[inaudible 00:00:00]" in out, f"format must be hh:mm:ss: {out}"


def test_no_invented_tags_in_config():
    """The guide forbids tags outside its list. crosstalk/silence are not in it."""
    emitted = {k for k in RULES["tags"] if k != "manual_only"}
    assert emitted == {"inaudible", "foreign_language"}, emitted
    assert "crosstalk" not in str(RULES["tags"]).lower()
    assert "silence" not in str(RULES["tags"]).lower()


# ---------------------------------------------------------------------------
# review flags — cosmetic, must never alter text
# ---------------------------------------------------------------------------

def test_us_spelling_flagged_but_not_rewritten():
    """British spelling is correct in proper nouns; flag, never auto-correct."""
    ws = words("we organise the colour centre")
    turns = R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES)
    out = text_of(turns)

    assert "organise" in out and "colour" in out, "must not rewrite the text"
    flagged = {w["word"] for t in turns for w in t["words"]
               if any(f.startswith("US") for f in w.get("flags", []))}
    assert flagged == {"organise", "colour", "centre"}, flagged


def test_speaker_boundary_words_are_flagged():
    ws = words("one two three four")
    segments = [seg(0, 1.0, "SPEAKER_00"), seg(1.0, 3.0, "SPEAKER_01")]
    turns = R.apply(ws, segments, RULES)
    flags = [f for t in turns for w in t["words"] for f in w.get("flags", [])]
    assert any(f == "speaker boundary" for f in flags)


def test_low_confidence_flagged_without_changing_the_word():
    ws = words("sure unsure", conf=0.9)
    ws[1]["conf"] = 0.2
    turns = R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES)
    flagged = [w for t in turns for w in t["words"] if "low confidence" in w.get("flags", [])]
    assert [w["word"] for w in flagged] == ["unsure"]


def test_missing_confidence_never_crashes():
    """conf=None is the normal case if NeMo's confidence config doesn't take."""
    ws = words("no confidence scores here", conf=None)
    out = text_of(R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES))
    assert "no confidence scores here" in out


# ---------------------------------------------------------------------------
# formatting details
# ---------------------------------------------------------------------------

def test_hhmmss_format():
    assert R.hhmmss(0) == "00:00:00"
    assert R.hhmmss(61) == "00:01:01"
    assert R.hhmmss(3725) == "01:02:05"


def test_no_space_before_punctuation():
    ws = words("hello world . next")
    out = text_of(R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES))
    assert " ." not in out


def test_timestamps_off_by_default_and_formatted_when_on():
    """The transcription guide gives no interval rule — default is none."""
    assert RULES["timestamps"]["mode"] == "none"
    ws = words("hello there", start=65.0)
    stamped = {**RULES, "timestamps": {**RULES["timestamps"], "mode": "every_turn"}}
    out = text_of(R.apply(ws, [seg(0, 600, "SPEAKER_00")], stamped), stamped)
    assert "[00:01:05]" in out, out


def test_empty_input_does_not_crash():
    assert text_of(R.apply([], [], RULES)) == ""


def test_review_page_shows_exactly_what_gets_delivered(tmp_path):
    """Regression: contractions were expanded at join time only, so the HTML
    showed "gonna" while the exported transcript said "going to". The reviewer
    must proof the text that actually ships.
    """
    import re

    import review  # noqa: PLC0415 - only this test needs it

    ws = words("I gonna check it cause of the deadline")
    turns = R.apply(ws, [seg(0, 60, "SPEAKER_00")], RULES)

    page = review.build(turns, tmp_path / "a.wav", tmp_path / "a.html", RULES)
    html_words = re.findall(r"<w[^>]*>([^<]+)</w>", page.read_text(encoding="utf-8"))
    from_html = re.sub(r"\s+([.,?!;:])", r"\1", " ".join(html_words))

    delivered = text_of(turns).split(": ", 1)[1]
    assert from_html == delivered, f"page shows {from_html!r}, delivers {delivered!r}"
    assert "gonna" not in from_html and "going to" in from_html
