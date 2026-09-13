"""Render the review page: one self-contained HTML file, no server, no deps.

Why not Streamlit: docs/decisions.md D-04. <audio>.currentTime gives
click-to-seek and follow-along highlighting natively; contenteditable gives
editing; everything Streamlit would rerun the whole script for.

The page references the audio by relative path rather than embedding it — a
60-minute mp3 as a data: URI is ~67 MB of base64. If the browser refuses the
relative file:// reference, serve the folder instead:
    python -m http.server 8000 --directory data
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

from rules import FLAG_CONFIDENCE, FLAG_SPEAKER, FLAG_SPELLING

# Flag reason -> CSS class. Keyed on rules.py's constants so renaming a reason
# there cannot silently stop the highlighting here.
FLAG_CLASS = {FLAG_CONFIDENCE: "lo", FLAG_SPEAKER: "edge"}

TEMPLATE = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #fbfaf8; --fg: #1b1a18; --muted: #6c6862; --rule: #e2ded7;
    --lo: #fde9c8; --edge: #dbe9f6; --spell: #f8d9d9; --accent: #7a5cc6;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #16161a; --fg: #e8e6e3; --muted: #9a958d; --rule: #2e2e35;
      --lo: #4a3a1a; --edge: #1f3247; --spell: #4a2226; --accent: #a58cf0;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg);
         font: 16px/1.75 ui-serif, Georgia, "Times New Roman", serif; }
  header { position: sticky; top: 0; z-index: 2; background: var(--bg);
           border-bottom: 1px solid var(--rule); padding: 12px 16px; }
  .bar { max-width: 820px; margin: 0 auto; display: flex; gap: 12px;
         align-items: center; flex-wrap: wrap; }
  audio { flex: 1 1 320px; min-width: 240px; height: 36px; }
  h1 { font: 600 15px/1.3 ui-sans-serif, system-ui, sans-serif; margin: 0 0 8px;
       max-width: 820px; margin-inline: auto; }
  .meta { font: 12px/1.5 ui-sans-serif, system-ui, sans-serif; color: var(--muted);
          max-width: 820px; margin: 6px auto 0; display: flex; gap: 14px; flex-wrap: wrap; }
  button { font: 12px ui-sans-serif, system-ui, sans-serif; cursor: pointer;
           background: transparent; color: var(--fg); border: 1px solid var(--rule);
           border-radius: 6px; padding: 5px 10px; }
  button:hover { border-color: var(--accent); color: var(--accent); }
  main { max-width: 820px; margin: 0 auto; padding: 28px 16px 60vh; }
  .turn { margin: 0 0 1.5em; }
  .who { font: 600 13px ui-sans-serif, system-ui, sans-serif; color: var(--muted);
         letter-spacing: .02em; display: block; margin-bottom: .2em; }
  w { cursor: pointer; border-radius: 3px; padding: 0 1px; }
  w:hover { text-decoration: underline; text-underline-offset: 3px; }
  w.lo { background: var(--lo); }
  w.edge { box-shadow: inset 0 -2px 0 var(--edge); }
  w.spell { background: var(--spell); }
  w.now { background: var(--accent); color: #fff; }
  .key { display: inline-flex; align-items: center; gap: 5px; }
  .sw { width: 11px; height: 11px; border-radius: 2px; display: inline-block; }
  [contenteditable]:focus { outline: 2px solid var(--accent); outline-offset: 6px; }
  @media (max-width: 520px) { body { font-size: 15px; } main { padding: 20px 14px 60vh; } }
</style>

<header>
  <h1>__TITLE__</h1>
  <div class="bar">
    <audio id="a" controls preload="metadata" src="__AUDIO__"></audio>
    <button onclick="nudge(-3)">&#8592; 3s</button>
    <button onclick="nudge(3)">3s &#8594;</button>
    <button id="followBtn" onclick="toggleFollow()">Follow: on</button>
    <button onclick="copyOut()">Copy transcript</button>
  </div>
  <div class="meta">
    <span class="key"><i class="sw" style="background:var(--lo)"></i>low confidence</span>
    <span class="key"><i class="sw" style="background:var(--edge)"></i>speaker boundary</span>
    <span class="key"><i class="sw" style="background:var(--spell)"></i>non-US spelling</span>
    <span>__STATS__</span>
    <span>tags: __TAGS__</span>
  </div>
</header>

<main id="doc" contenteditable spellcheck="true">__BODY__</main>

<script>
const a = document.getElementById("a");
const doc = document.getElementById("doc");
const words = [...doc.querySelectorAll("w")];
let follow = true, current = null;

doc.addEventListener("click", e => {
  const w = e.target.closest("w");
  if (w && w.dataset.t) { a.currentTime = parseFloat(w.dataset.t); a.play(); }
});

a.addEventListener("timeupdate", () => {
  if (!follow) return;
  const t = a.currentTime;
  // ponytail: linear scan from the last match, not a binary search. Playback
  // is monotonic so this is O(1) amortised; fix only if a transcript is huge.
  let hit = null;
  for (const w of words) { if (parseFloat(w.dataset.t) <= t) hit = w; else break; }
  if (hit === current) return;
  if (current) current.classList.remove("now");
  current = hit;
  if (current) {
    current.classList.add("now");
    const r = current.getBoundingClientRect();
    if (r.top < 120 || r.bottom > innerHeight - 80)
      current.scrollIntoView({ block: "center", behavior: "smooth" });
  }
});

function nudge(d) { a.currentTime = Math.max(0, a.currentTime + d); }
function toggleFollow() {
  follow = !follow;
  document.getElementById("followBtn").textContent = "Follow: " + (follow ? "on" : "off");
  if (!follow && current) { current.classList.remove("now"); current = null; }
}
function copyOut() {
  const text = [...doc.querySelectorAll(".turn")].map(t => {
    const who = t.querySelector(".who").textContent.trim();
    const body = [...t.querySelectorAll("w")].map(w => w.textContent).join(" ")
      .replace(/\\s+([.,?!;:])/g, "$1").replace(/\\s+/g, " ").trim();
    return who + " " + body;
  }).join("\\n\\n");
  navigator.clipboard.writeText(text).then(
    () => flash("Copied"), () => flash("Copy failed - select and copy manually"));
}
function flash(msg) {
  const b = event.target; const old = b.textContent;
  b.textContent = msg; setTimeout(() => b.textContent = old, 1400);
}
// Ctrl/Cmd + Space toggles playback without stealing the space bar from editing.
addEventListener("keydown", e => {
  if (e.code === "Space" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault(); a.paused ? a.play() : a.pause();
  }
});
</script>
"""


def _word_html(w: dict) -> str:
    classes = []
    for flag in w.get("flags", []):
        # Spelling flags carry their suggestion after a colon, so prefix-match
        # that one; the rest are exact.
        cls = FLAG_CLASS.get(flag) or ("spell" if flag.startswith(FLAG_SPELLING) else None)
        if cls:
            classes.append(cls)

    attrs = f' data-t="{w["start"]:.2f}"'
    if classes:
        attrs += f' class="{" ".join(classes)}"'
    if w.get("flags"):
        attrs += f' title="{html.escape("; ".join(w["flags"]))}"'
    return f"<w{attrs}>{html.escape(w['word'])}</w>"


def build(turns: list[dict], audio: Path, out_html: Path, rules: dict, title: str = "") -> Path:
    body = []
    for t in turns:
        spans = " ".join(_word_html(w) for w in t["words"])
        body.append(
            f'<p class="turn"><span class="who">{html.escape(t["speaker"])}</span>{spans}</p>'
        )

    total = sum(len(t["words"]) for t in turns)
    flagged = sum(1 for t in turns for w in t["words"] if w.get("flags"))
    stats = (
        f"{total:,} words &middot; {len(turns)} turns &middot; "
        f"{flagged:,} flagged ({flagged / total:.0%})" if total else "empty transcript"
    )

    try:
        audio_src = os.path.relpath(Path(audio).resolve(), out_html.resolve().parent)
    except ValueError:  # different drive on Windows
        audio_src = Path(audio).resolve().as_uri()

    page = (
        TEMPLATE
        .replace("__TITLE__", html.escape(title or Path(audio).stem))
        .replace("__AUDIO__", html.escape(audio_src.replace("\\", "/")))
        .replace("__STATS__", stats)
        .replace("__TAGS__", html.escape(" ".join(rules["tags"]["manual_only"])))
        .replace("__BODY__", "\n".join(body))
    )
    out_html.write_text(page, encoding="utf-8")
    return out_html


def dump_json(turns: list[dict], out_json: Path) -> Path:
    out_json.write_text(json.dumps(turns, indent=1, ensure_ascii=False), encoding="utf-8")
    return out_json
