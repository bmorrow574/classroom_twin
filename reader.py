"""
reader.py — AI assignment reader.

A teacher picks their subject and gives it a BLANK assignment (PDF, screenshot,
or .txt). The AI reads it twice and proposes every setting with an exact quote
from the assignment as evidence. The program checks every answer and fills in
the settings AUTOMATICALLY. The teacher sees a one-line summary ("AI read this
as ...") and may fix anything, but never has to rate the assignment.

Run:
    python3 reader.py my_assignment.pdf
    python3 reader.py design_brief.pdf --subject engineering --grade 10
    python3 reader.py worksheet1.pdf worksheet2.png --ai-only   (record AI answers only)

Accuracy rules built in:
  1. Written rubric for every setting (from the subject pack); AI must pick from the allowed values.
  2. Every answer needs an exact quote, or it becomes "unknown" (no guessing).
     Yes/no features may be answered "not on the page".
  3. The program checks that each quote really appears in the assignment.
  4. AI reads the assignment twice; disagreements are flagged in the summary.
  5. Reading load is computed by the program, not the AI.
  6. Settings the AI could not support with a quote get a stated default and are flagged.
  7. AI answers and any teacher fixes are logged in reader_log.csv.
  8. AI sees ONLY the assignment. This file never loads any student data.

Version 3: no approval form. Subject comes from the teacher, not the AI.
New settings: technical vocabulary (vocab_load) and, outside math, math demand.

Works with either AI service — whichever key you have:
  Google Gemini:  put the key in gemini_api_key.txt  (or set GEMINI_API_KEY)
  Anthropic:      put the key in api_key.txt         (or set ANTHROPIC_API_KEY)
If both are present, Gemini is used. Key files are never uploaded to GitHub.
"""

from __future__ import annotations

import base64
import csv
import datetime as dt
import json
import logging
import os
import re
import sys
import threading
import time
import unicodedata
from pathlib import Path

import calibration as cal
import mathtext as mt
import subjects
from assignments import FEEDBACK, ITEM_TYPES, SUBJECTS, Assignment

# pypdf prints a warning for every small flaw it repairs in a PDF ("Ignoring wrong pointing object").
# Hide those warnings; real errors still show.
logging.getLogger("pypdf").setLevel(logging.ERROR)

MODEL = "claude-sonnet-5-5"                 # used with an Anthropic key
# Gemini: one main model and one backup. To change the main model without changing code, set GEMINI_MODEL (on Render:
# Environment), for example  gemini-2.5-pro ; to change the backup too, list both:  gemini-2.5-pro, gemini-3.6-flash
# Dec 29, 2026: the list used to have five names, but Google now sends 3.5-flash to 3.6-flash and 3.7-flash to
# 3.8-flash, so "trying the next model" often meant asking the same busy model again.
GEMINI_DEFAULTS = ["gemini-3.6-flash", "gemini-3.5-flash-lite"]


def _gemini_models(setting: str) -> list[str]:
    """[main, backup] from the GEMINI_MODEL setting; the defaults fill whatever it leaves out."""
    names = [m.strip().removeprefix("models/") for m in setting.replace(";", ",").split(",") if m.strip()]
    return list(dict.fromkeys(names + GEMINI_DEFAULTS))[:2]


GEMINI_MODELS = _gemini_models(os.environ.get("GEMINI_MODEL", ""))
RETRY_WAIT = 5                               # seconds to wait before trying both models a second (last) time
QUICK_BUSY_S = 20                            # "busy" within this many seconds: a short wait and one more try is worth it
BUSY_WAIT_S = 3                              # that short wait, before turning to the slower backup
AI_TIMEOUT_S = 90                            # one AI request may take at most this long, then the other model is tried
AI_TOTAL_S = 150                             # one SI call never takes longer than this in total, whatever happens
LAST_MODEL = ""                              # the model that actually answered (recorded in the log)
APPROVED_DIR = Path("assignments_approved")
LOG_FILE = Path("reader_log.csv")
LOG_COLUMNS = ["date", "file", "subject", "setting", "ai_read1", "ai_read2", "ai_answer",
               "evidence", "status", "teacher_final", "teacher_changed", "model"]

DIFFICULTY_RUBRIC = {int(k): v for k, v in subjects.pack("math")["difficulty_rubric"].items()}  # Algebra 1


def difficulty_rubric(subject: str) -> dict[int, str]:
    return {int(k): v for k, v in subjects.pack(subject)["difficulty_rubric"].items()}


STEPS_RUBRIC = {
    1: "Each problem is a single step.",
    2: "Two steps per problem.",
    3: "Three to four steps per problem.",
    4: "Five or more steps, or problems with several parts.",
    5: "An extended, multi-part task or project.",
}

VOCAB_RUBRIC = {
    1: "Everyday words only.",
    2: "A few subject terms, each explained or very common.",
    3: "Several technical terms used without explanation.",
    4: "Many technical terms; understanding the task depends on them.",
    5: "Dense technical language throughout.",
}
MATH_DEMAND_RUBRIC = {
    1: "No math.",
    2: "Simple arithmetic or reading one number from a table.",
    3: "Several calculations, a formula, or reading a graph.",
    4: "Algebra, unit conversions, or multi-step calculations are central to the task.",
    5: "The task is mostly mathematical (heavy calculation, modeling, or analysis).",
}

# setting: (allowed values, may be answered "not on the page"?)
ALL_SETTINGS = {
    "skills":          (list(cal.SKILLS), False),           # list setting, math only
    "difficulty":      ([1, 2, 3, 4, 5], False),
    "steps":           ([1, 2, 3, 4, 5], False),
    "vocab_load":      ([1, 2, 3, 4, 5], True),             # "not on the page" = everyday words (1)
    "math_demand":     ([1, 2, 3, 4, 5], True),             # non-math only; absent = 1
    "scaffolded":      ([True, False], True),
    "worked_examples": ([True, False], True),
    "feedback":        (list(FEEDBACK), True),
    "group_work":      ([True, False], True),
    "item_type":       (list(ITEM_TYPES), False),
    "targets_misconceptions": (list(cal.MISCONCEPTIONS), True),  # list setting, math only
}
SETTINGS = ALL_SETTINGS     # name used before version 3
LIST_SETTINGS = {"skills", "targets_misconceptions"}
ABSENT_VALUE = {"scaffolded": False, "worked_examples": False, "feedback": "none",
                "group_work": False, "targets_misconceptions": [], "vocab_load": 1, "math_demand": 1}
# Used only when the AI gave no verified answer; always flagged so the teacher sees it.
FALLBACK = {"difficulty": int(cal.assume("fallback_difficulty")), "steps": int(cal.assume("fallback_steps")),
            "item_type": "open", "skills": []}       # difficulty and steps: the team's values in assumptions.json
NOT_ON_PAGE = "NOT_ON_PAGE"
LABELS = {
    "subject": "Subject", "skills": "Skills practiced", "difficulty": "Difficulty",
    "steps": "Steps per problem", "vocab_load": "Technical vocabulary", "math_demand": "Math demand",
    "scaffolded": "Scaffolding (hints, chunked steps)", "worked_examples": "Worked examples",
    "feedback": "Feedback to students", "group_work": "Group or partner work", "item_type": "Question type",
    "targets_misconceptions": "Misconceptions it addresses", "reading_load": "Reading load",
    "homework": "Homework", "requires_internet": "Needs internet",
}


def settings_for(subject: str) -> list[str]:
    """The settings the AI rates for this subject."""
    pk = subjects.pack(subject)
    out = []
    for s in ALL_SETTINGS:
        if s in LIST_SETTINGS and not pk["skill_layer"]:
            continue
        if s == "math_demand" and pk["math_is_the_subject"]:
            continue
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# Reading the file
# ---------------------------------------------------------------------------

class ReaderError(RuntimeError):
    """A problem the teacher can fix (missing key, unreadable file, ...)."""


def load_api_key() -> str:
    """Anthropic key, or "" if none is set up."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key and Path("api_key.txt").exists():
        key = Path("api_key.txt").read_text().strip()
    return key


def load_gemini_key() -> str:
    """Google Gemini key, or "" if none is set up."""
    key = (os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")).strip()
    if not key and Path("gemini_api_key.txt").exists():
        key = Path("gemini_api_key.txt").read_text().strip()
    return key


def which_ai() -> str:
    """'gemini', 'anthropic', or '' if no key is set up."""
    if load_gemini_key():
        return "gemini"
    if load_api_key():
        return "anthropic"
    return ""


def make_ai_caller():
    """Returns ask_ai(content_blocks) -> text. Kept separate so tests can swap in a fake AI.
    content_blocks use one format for both services:
      {"type": "text", "text": ...}  or  {"type": "image"/"document", "source": {"media_type", "data" (base64)}}"""
    ai = which_ai()
    if ai == "gemini":
        return _gemini_caller(load_gemini_key())
    if ai == "anthropic":
        return _anthropic_caller(load_api_key())
    raise ReaderError("No API key found. Paste your Gemini (or Anthropic) key in the app's sidebar, "
                      "or put it in gemini_api_key.txt in the classroom_twin folder.")


def _anthropic_caller(key: str):
    try:
        import anthropic
    except ImportError:
        raise ReaderError("The anthropic library is missing. Run:  pip install -r requirements.txt") from None
    client = anthropic.Anthropic(api_key=key, timeout=AI_TIMEOUT_S, max_retries=1)

    def ask_ai(content) -> str:
        global LAST_MODEL
        msg = client.messages.create(model=MODEL, max_tokens=3000,
                                     messages=[{"role": "user", "content": content}])
        LAST_MODEL = MODEL
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    return ask_ai


def _si_log(message: str) -> None:
    """One line per SI call, shown in Render → Logs (search for [SI]). Never contains the key or a document."""
    print(f"[SI] {message}", flush=True)


def _within(seconds: float, func):
    """Run func() but stop waiting after `seconds` (raises TimeoutError). Google's own time limit restarts every
    time a little data arrives, so a stuck connection could otherwise keep a teacher waiting far longer."""
    box = {}

    def run():
        try:
            box["value"] = func()
        except BaseException as e:                        # noqa: BLE001 — handed to the caller below
            box["error"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError
    if "error" in box:
        raise box["error"]
    return box["value"]


def _gemini_caller(key: str):
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError:
        raise ReaderError("The Gemini library is missing. Run:  pip install -r requirements.txt") from None
    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=AI_TIMEOUT_S * 1000))
    working = {"model": None}

    def to_parts(content):
        parts = []
        for block in content:
            if block["type"] == "text":
                parts.append(block["text"])
            else:
                src = block["source"]
                parts.append(types.Part.from_bytes(data=base64.b64decode(src["data"]),
                                                   mime_type=src["media_type"]))
        return parts

    def ask_ai(content) -> str:
        global LAST_MODEL
        parts = to_parts(content)
        # The main model first. If it is briefly busy, wait a moment and try it once more; then the backup. If both
        # fail, wait and try both once more. The whole call stops at AI_TOTAL_S.
        first = working["model"] or GEMINI_MODELS[0]
        order = [first] + [m for m in GEMINI_MODELS if m != first]
        problems, codes = [], []
        failed_slowly = False                        # the first model hung, hit its limit or doesn't exist
        start = time.monotonic()

        def left() -> float:
            return AI_TOTAL_S - (time.monotonic() - start)

        for round_no in (1, 2):
            if round_no == 2:
                if not order or left() <= RETRY_WAIT + 5:
                    break
                time.sleep(RETRY_WAIT)
            queue = list(order)
            retried = round_no == 2
            while queue:
                model = queue.pop(0)
                limit = min(AI_TIMEOUT_S, left())
                if limit <= 1:
                    break
                t0 = time.monotonic()
                try:
                    reply = _within(limit, lambda: client.models.generate_content(model=model, contents=parts))
                except errors.APIError as e:
                    code, took = getattr(e, "code", None), time.monotonic() - t0
                    free = " — FREE-TIER limit: this key's project has no billing" \
                        if code == 429 and re.search(r"free.?tier", str(e), re.I) else ""
                    _si_log(f"{model} error {code} after {took:.1f} s{free}")
                    codes.append(code)
                    if code == 404:                       # model retired / not available to this key
                        problems.append(f"{model}: not available")
                        order.remove(model)
                    elif code == 429:                     # too many requests: the other model has its own limit
                        problems.append(f"{model}: rate limit")
                    elif code in (408, 499) or (code or 0) >= 500:      # busy
                        problems.append(f"{model}: busy ({code})")
                        if model == first and took < QUICK_BUSY_S:
                            if not retried and left() > BUSY_WAIT_S + 5:
                                retried = True
                                time.sleep(BUSY_WAIT_S)
                                queue.insert(0, model)
                            continue
                    else:
                        raise ReaderError(f"Gemini refused the key or request: {e}") from None
                    failed_slowly = failed_slowly or model == first
                    continue
                except Exception as e:                    # timeout or network problem
                    _si_log(f"{model} no answer after {time.monotonic() - t0:.1f} s ({type(e).__name__})")
                    codes.append(None)
                    problems.append(f"{model}: no answer ({type(e).__name__})")
                    failed_slowly = failed_slowly or model == first
                    continue
                _si_log(f"{model} answered in {time.monotonic() - t0:.1f} s")
                LAST_MODEL = model
                # Next request: start with the same first model again if it was only briefly busy; start with this
                # one if the first model hung or hit its limit (it would waste the teacher's time again).
                if model != first and failed_slowly:
                    working["model"] = model
                return reply.text or ""
        _si_log(f"gave up after {time.monotonic() - start:.0f} s: " + "; ".join(problems))
        why = ("The SI has reached its use limit for now" if codes and all(c == 429 for c in codes)
               else "The SI is busy or unavailable right now")
        raise ReaderError(f"{why} — please try again in a few minutes. Details: " + "; ".join(problems[-4:]))
    return ask_ai


TRANSCRIBE_PROMPT = ("Transcribe all text in this assignment exactly as written, line by line. "
                     "Write math as plain text (e.g., 3(x - 2) = 2x + 4). Where the page shows a coordinate "
                     "grid or blank graph for students, write [GRID x -6 to 6, y -6 to 6] on its own line, using "
                     "the numbers on its axes. Skip decorative pictures, clip art, icons and emoji: they are not "
                     "part of the assignment, so don't transcribe or describe them. If students need a picture to "
                     "answer (a map, chart, graph, diagram or source image), write one short line like "
                     "[Picture: map of the 13 colonies]. Do not add, fix, or summarize anything. Output only the "
                     "transcription.")

# Emoji, pictographs, dingbats and icon-font characters. Math symbols (≤ ≥ √ π ° × ÷ → ∞) are not in these ranges.
_DECORATIVE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uE000-\uF8FF"
                         "\uFE00-\uFE0F\u200D\u20E3\U000E0020-\U000E007F]")
_BOXES = re.compile("[\u2610\u2611\u2612\u25A1\u25A2]")          # ☐ ☑ ☒ □ ▢ — answer boxes, kept as [ ]


# Letters from the math fonts Word uses in equations (𝑥, 𝐱, 𝑦 ...). They look like x and y but are different characters,
# so the SI's quote "3x + 5 = 20" was not "found" in a page that says "3𝑥 + 5 = 20" (fixed Dec 30, 2026).
_MATH_FONT = re.compile("[\U0001D400-\U0001D7FF\u210E]")


def plain_letters(text: str) -> str:
    return _MATH_FONT.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text)


def strip_decorative(text: str) -> str:
    """Remove emoji and decorative symbols so the SI doesn't treat them as part of the task.
    Answer boxes (☐) become [ ]; everything else in the text is kept exactly."""
    text = _BOXES.sub("[ ]", plain_letters(text))
    text = _DECORATIVE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text)


HANDWRITING_PROMPT = ("Transcribe EVERYTHING on these pages, both printed text and handwriting, in reading order. "
                      "This is a teacher's answer key or lesson notes, so handwritten answers, worked steps and notes "
                      "matter most: put each handwritten answer on the same line as the problem it belongs to (for "
                      "example: 1. 3x + 5 = 20    x = 5). Keep problem numbers and letters exactly as printed. Write math "
                      "as plain text (for example 3(x - 2) = 2x + 4, x^2, 3/4). If a handwritten mark cannot be read, "
                      "write [unreadable]. Skip decorative pictures and emoji. Do not solve, correct, add or summarize "
                      "anything. Output only the transcription.")
MAX_HANDWRITING_PAGES = 12


_PDFIUM_LOCK = __import__("threading").Lock()   # the PDF drawing library must not draw two files at once


def page_images(path: Path, scale: float = 2.0) -> list[bytes]:
    """Each PDF page drawn as a PNG, INCLUDING pen and highlighter marks added on a tablet (annotations).
    The typed text layer of a PDF leaves out handwriting, so keys and notes are read from these pictures."""
    with _PDFIUM_LOCK:
        return _page_images(path, scale)


def _page_images(path: Path, scale: float) -> list[bytes]:
    import io
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    out = []
    for i in range(min(len(pdf), MAX_HANDWRITING_PAGES)):
        img = pdf[i].render(scale=scale, may_draw_forms=True, draw_annots=True).to_pil()
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG")
        out.append(buf.getvalue())
    return out


def _has_marks_or_pictures(path: Path) -> bool:
    """True if any page has pen/markup annotations or pictures (handwriting, scans, photos); then the typed text
    layer may be missing something and the pages are read as pictures. A fully typed PDF returns False."""
    try:
        from pypdf import PdfReader
        for page in PdfReader(str(path)).pages[:MAX_HANDWRITING_PAGES]:
            annots = page.get("/Annots")
            annots = annots.get_object() if annots is not None else []
            if len(annots) > 0:
                return True
            res = page.get("/Resources")
            res = res.get_object() if res is not None else {}
            xobj = res.get("/XObject")
            if xobj:
                xobj = xobj.get_object()
                if any(xobj[k].get_object().get("/Subtype") == "/Image" for k in xobj):
                    return True
        return False
    except Exception:                           # noqa: BLE001 — if unsure, read the pictures
        return True


def get_text(path: Path, ask_ai, handwriting: bool = False) -> tuple[str, str]:
    """Returns (text, how it was obtained), with emoji and decorative symbols removed.
    handwriting=True (answer keys and teacher notes): PDFs and pictures are read from the page images by the SI,
    printed AND handwritten parts, instead of from the PDF's typed text layer (which has no handwriting)."""
    if handwriting and path.suffix.lower() == ".pdf" and not _has_marks_or_pictures(path):
        handwriting = False                     # a fully typed PDF: its text is complete, no SI call needed
    if handwriting and path.suffix.lower() == ".pdf":
        try:
            pages = page_images(path)
            blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                   "data": base64.b64encode(b).decode()}} for b in pages]
        except Exception:                       # noqa: BLE001 — fall back to sending the PDF itself
            pages, blocks = [], [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                                 "data": base64.b64encode(path.read_bytes()).decode()}}]
        text = ask_ai(blocks + [{"type": "text", "text": HANDWRITING_PROMPT}])
        how = "SI transcription of the pages, printed and handwritten" + (
            f" (first {MAX_HANDWRITING_PAGES} pages)" if len(pages) == MAX_HANDWRITING_PAGES else "")
        return strip_decorative(text), how
    if handwriting and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
        media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                 ".webp": "image/webp"}[path.suffix.lower()]
        block = {"type": "image", "source": {"type": "base64", "media_type": media,
                                             "data": base64.b64encode(path.read_bytes()).decode()}}
        return strip_decorative(ask_ai([block, {"type": "text", "text": HANDWRITING_PROMPT}])), \
            "SI transcription of image, printed and handwritten"
    text, how = _get_text(path, ask_ai)
    return strip_decorative(text), how


def _get_text(path: Path, ask_ai) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        doc = Document(str(path))
        parts = []
        for el in doc.element.body.iterchildren():          # paragraphs and tables in page order
            if el.tag.endswith("}p"):
                parts.append(Paragraph(el, doc).text)
            elif el.tag.endswith("}tbl"):
                for row in Table(el, doc).rows:
                    cells = []
                    for c in row.cells:
                        if c.text.strip() and (not cells or cells[-1] != c.text.strip()):   # merged cells repeat
                            cells.append(c.text.strip())
                    parts.append(" | ".join(cells))
        text = "\n".join(x for x in parts if x.strip())
        if len(text.split()) >= 20:
            pictures = len(doc.inline_shapes)
            return text, ("Word file" + (f" ({pictures} picture(s) not read)" if pictures else ""))
        raise ReaderError(f"{path.name}: almost no text in this Word file. Save it as a PDF and upload that.")
    if suffix == ".txt":
        return path.read_text(errors="ignore"), "text file"
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            text = "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
        except Exception:
            text = ""
        if len(text.split()) >= 15:
            return text, "PDF text"
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.b64encode(path.read_bytes()).decode()}}
        return ask_ai([block, {"type": "text", "text": TRANSCRIBE_PROMPT}]), "SI transcription of scanned PDF"
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".gif": "image/gif", ".webp": "image/webp"}.get(suffix)
    if media:
        block = {"type": "image", "source": {"type": "base64", "media_type": media,
                                             "data": base64.b64encode(path.read_bytes()).decode()}}
        return ask_ai([block, {"type": "text", "text": TRANSCRIBE_PROMPT}]), "SI transcription of image"
    raise ReaderError(f"Can't read {path.name}. Use a PDF, PNG, JPG, or TXT file.")


# ---------------------------------------------------------------------------
# Reading load — computed by the program (exact and repeatable)
# ---------------------------------------------------------------------------

def _syllables(word: str) -> int:
    word = word.lower()
    groups = re.findall(r"[aeiouy]+", word)
    n = len(groups) - (1 if word.endswith("e") and len(groups) > 1 else 0)
    return max(1, n)


def reading_stats(text: str, grade: int = 9) -> dict:
    """Reading load 1-5 from the Flesch-Kincaid grade of the text, RELATIVE to the class grade.
    For Grade 9: up to grade 3 text = 1, 5 = 2, 7 = 3, 9 = 4, above 9 = 5. Each grade higher or lower
    moves every cut-off by one grade. The cut-offs and word counts are the team's values in assumptions.json."""
    words = re.findall(r"[A-Za-z][A-Za-z']*", text)
    sentences = max(1, len(re.findall(r"[.!?]+(\s|$)", text)) or 1)
    n = max(1, len(words))
    fk = 0.39 * (n / sentences) + 11.8 * (sum(_syllables(w) for w in words) / n) - 15.59
    fk = round(max(0.0, fk), 1)
    sh = grade - 9
    c1, c2, c3, c4 = (cal.assume(f"reading_cut_{i}") + sh for i in (1, 2, 3, 4))
    load = 1 if fk <= c1 else 2 if fk <= c2 else 3 if fk <= c3 else 4 if fk <= c4 else 5
    if len(words) > cal.assume("reading_long_words"):
        load = min(5, load + 1)
    if len(words) < cal.assume("reading_short_words"):
        load = max(1, load - 1)
    return {"word_count": len(words), "grade_level": fk, "reading_load": load}


# ---------------------------------------------------------------------------
# Asking the AI and checking its answers
# ---------------------------------------------------------------------------

def build_prompt(text: str, subject: str = "math", grade: int = 9, language: str = "",
                 answer_key: str | None = None, lesson_notes: str | None = None) -> str:
    pk = subjects.pack(subject)
    wanted = settings_for(subject)
    diff = "\n".join(f"  {k}: {v}" for k, v in difficulty_rubric(subject).items())
    steps = "\n".join(f"  {k}: {v}" for k, v in STEPS_RUBRIC.items())
    vocab = "\n".join(f"  {k}: {v}" for k, v in VOCAB_RUBRIC.items())
    parts = [f"""You are rating a blank student assignment for a teacher. Subject: {pk['label']}. Class: Grade {grade}.
"Grade level" in the rubric means Grade {grade}.{f" Target language: {language}. Rate difficulty and vocabulary for a {language} learner at this grade." if language else ""} Use ONLY the assignment text below.

RULES
- Pick values only from the allowed lists.
- For every answer give "evidence": an EXACT quote copied character-for-character from the assignment (short, 3-25 words).
- If the assignment does not show the answer, set "value" to "unknown" and evidence to "".
- For vocab_load, math_demand, scaffolded, worked_examples, feedback, group_work and targets_misconceptions only:
  if the feature is simply absent from the page, use evidence "{NOT_ON_PAGE}" with value 1 / false / "none" / [].
- "confidence" is "high", "medium", or "low".

SETTINGS"""]
    shape = {}
    if "skills" in wanted:
        skills = "\n".join(f"  {k}: {v[0]}" for k, v in cal.SKILLS.items())
        parts.append(f"skills: one or more of these Algebra 1 skills, each with its own quote of a task that uses it:\n{skills}")
        shape["skills"] = '[{"value": "...", "evidence": "..."}]'
    parts.append(f"difficulty (1-5), judged from the hardest typical problem, quote that problem:\n{diff}")  # see README "How difficulty is decided"
    parts.append(f"steps (1-5), quote a representative problem:\n{steps}")
    parts.append(f"vocab_load (1-5): technical vocabulary a student must know (examples for this subject: "
                 f"{pk['vocab_examples']}). Quote the hardest technical phrase:\n{vocab}")
    shape.update(difficulty='{"value": 3, "evidence": "...", "confidence": "..."}',
                 steps='{"value": 2, "evidence": "...", "confidence": "..."}',
                 vocab_load='{"value": 2, "evidence": "...", "confidence": "..."}')
    if "math_demand" in wanted:
        md = "\n".join(f"  {k}: {v}" for k, v in MATH_DEMAND_RUBRIC.items())
        parts.append(f"math_demand (1-5): how much math the task needs. Quote the most mathematical part:\n{md}")
        shape["math_demand"] = '{"value": 1, "evidence": "...", "confidence": "..."}'
    parts.append("""scaffolded: true only if the page gives hints, chunked sub-steps, guiding questions, or sentence starters.
worked_examples: true only if the page shows a fully solved example.
feedback: "immediate" if students are told answers are checked right away (e.g., online auto-check);
          "end" if an answer key or self-check is provided at the end; "none" if neither.
group_work: true only if the page says to work with a partner or group.
item_type: "mc" if the problems are multiple choice, otherwise "open".""")
    shape.update(scaffolded='{"value": false, "evidence": "...", "confidence": "..."}',
                 worked_examples='{"value": false, "evidence": "...", "confidence": "..."}',
                 feedback='{"value": "none", "evidence": "...", "confidence": "..."}',
                 group_work='{"value": false, "evidence": "...", "confidence": "..."}',
                 item_type='{"value": "open", "evidence": "...", "confidence": "..."}')
    if "targets_misconceptions" in wanted:
        misc = "\n".join(f"  {k}: {v[1]} (skill: {v[0]})" for k, v in cal.MISCONCEPTIONS.items())
        parts.append(f"targets_misconceptions: misconceptions the assignment explicitly works on (e.g., asks students "
                     f"to find the error in a worked example showing that mistake). Each needs its own quote. "
                     f"Allowed ids:\n{misc}")
        shape["targets_misconceptions"] = '[{"value": "...", "evidence": "..."}]'
    body = ",\n ".join(f'"{k}": {shape[k]}' for k in wanted)
    parts.append("Reply with JSON only, in exactly this shape:\n{" + body + "}")
    parts.append(f"ASSIGNMENT\n<<<\n{text}\n>>>")
    if answer_key or lesson_notes:
        # Background only. Quotes are still checked against the ASSIGNMENT text alone (check_read),
        # so nothing in the key or the notes can be used as evidence.
        parts.append("BACKGROUND FROM THE TEACHER (use it to understand what the problems ask and what the lesson "
                     "covers. Rate only the assignment students will see. Every quote must come from ASSIGNMENT "
                     "above, never from this background. The teacher's answer key is not given to students, so it "
                     "does not count as feedback.)")
        if answer_key:
            parts.append(f"TEACHER'S ANSWER KEY\n<<<\n{answer_key}\n>>>")
        if lesson_notes:
            parts.append(f"TEACHER'S NOTES FOR THIS LESSON\n<<<\n{lesson_notes}\n>>>")
    return "\n\n".join(parts)


def _norm(s: str) -> str:
    s = plain_letters(s).lower()
    for a, b in (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'),
                 ("–", "-"), ("—", "-"), ("−", "-"), (" ", " ")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def quote_found(quote: str, text: str) -> bool:
    q = _norm(quote or "")
    return len(q) >= 3 and q in _norm(text)


def parse_json(reply: str):
    """The JSON in an SI reply. A reply with math codes such as \\in or \\mathbb{R} isn't valid JSON as written; it used to
    be thrown away whole, every answer in it included (fixed Dec 30, 2026)."""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < 0:
        return {}
    first = reply.find("[")
    spans = [(start, end)] if not 0 <= first < start else [(first, reply.rfind("]")), (start, end)]
    for a, b in spans:
        asis, repaired = reply[a:b + 1], mt.fix_latex_escapes(reply[a:b + 1])
        # JSON would read \frac or \times (one backslash) as a control character plus "rac": repair those first
        coded = re.search(r"(?<!\\)\\(?:[dt]?frac|times|theta|text|tau|beta|right|rho|neq?|nu)(?![A-Za-z])", asis)
        for text in ((repaired, asis) if coded else (asis, repaired)):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                continue
    return {}


def _coerce(setting: str, value):
    allowed, _ = ALL_SETTINGS[setting]
    if isinstance(value, str) and allowed and isinstance(allowed[0], bool):
        value = {"true": True, "false": False, "yes": True, "no": False}.get(value.strip().lower(), value)
    if isinstance(value, str) and allowed and isinstance(allowed[0], int) and value.strip().isdigit():
        value = int(value)
    return value


def check_one(setting: str, item, text: str):
    """Returns (value or None, evidence, problem or "")."""
    if not isinstance(item, dict):
        return None, "", "no answer"
    allowed, absent_ok = ALL_SETTINGS[setting]
    value, evidence = _coerce(setting, item.get("value")), str(item.get("evidence") or "")
    if value == "unknown":
        return None, "", "SI said unknown"
    if evidence == NOT_ON_PAGE:
        if absent_ok and value == ABSENT_VALUE[setting]:
            return value, "(not on the page)", ""
        return None, "", "claimed 'not on page' for a setting that needs a quote"
    if value not in allowed:
        return None, evidence, f"value '{value}' not allowed"
    if not quote_found(evidence, text):
        return None, evidence, "quote NOT found in assignment (rejected)"
    return value, evidence, ""


def check_read(reply: dict, text: str, subject: str = "math") -> dict:
    """Check every setting in one AI read. Returns {setting: (value, evidence, problems)}."""
    out = {}
    for setting in settings_for(subject):
        raw = reply.get(setting)
        if setting in LIST_SETTINGS:
            if raw in (None, []):
                ok_empty = ALL_SETTINGS[setting][1]
                out[setting] = ([] if ok_empty else None, "(not on the page)" if ok_empty else "",
                                [] if ok_empty else ["no answer"])
                continue
            items = raw if isinstance(raw, list) else [raw]
            values, quotes, problems = [], [], []
            for it in items:
                v, ev, prob = check_one(setting, it, text)
                if prob:
                    problems.append(f"{(it or {}).get('value', '?') if isinstance(it, dict) else '?'}: {prob}")
                elif v != []:
                    values.append(v)
                    quotes.append(ev)
            if not values and setting == "skills":
                out[setting] = (None, "", problems or ["no verified skill"])
            else:
                out[setting] = (sorted(set(values)), " | ".join(quotes) or "(not on the page)", problems)
        else:
            v, ev, prob = check_one(setting, raw, text)
            conf = raw.get("confidence", "") if isinstance(raw, dict) else ""
            problems = [prob] if prob else []
            if v is not None and conf == "low":
                problems.append("SI had low confidence")
            out[setting] = (v, ev, problems)
    return out


def combine_reads(r1: dict, r2: dict) -> dict:
    """Merge two checked reads. Returns {setting: dict(value, evidence, status, note, read1, read2)}."""
    result = {}
    for s in r1:
        (v1, e1, p1), (v2, e2, p2) = r1[s], r2[s]
        notes = []
        if v1 is not None and v2 is not None:
            value, ev = v1, e1
            if v1 != v2:
                notes.append(f"two SI reads disagreed: {_fmt(v1)} vs {_fmt(v2)}")
        elif v1 is not None or v2 is not None:
            value, ev = (v1, e1) if v1 is not None else (v2, e2)
            notes.append("one SI read failed the checks")
        else:
            value, ev = None, ""
            notes.append("SI could not answer with verified evidence")
        notes += [f"read 1: {p}" for p in p1] + [f"read 2: {p}" for p in p2 if p not in p1]
        status = "OK" if not notes else "CHECK"
        result[s] = dict(value=value, evidence=ev, status=status, note="; ".join(notes),
                         read1=v1, read2=v2)
    return result


def _fmt(v) -> str:
    if v is None:
        return "unknown"
    if isinstance(v, list):
        return ", ".join(map(str, v)) or "none"
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "assignment"


def write_log(rows: list[dict]) -> None:
    """Append rows. If the log was made by an older version (different columns),
    rewrite it once with the new columns so old rows are kept."""
    if LOG_FILE.exists():
        with open(LOG_FILE, newline="") as f:
            reader_ = csv.DictReader(f)
            old_cols = reader_.fieldnames or []
            old_rows = list(reader_) if old_cols != LOG_COLUMNS else None
        if old_rows is not None:
            with open(LOG_FILE, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=LOG_COLUMNS, extrasaction="ignore")
                w.writeheader()
                w.writerows(old_rows)
    new = not LOG_FILE.exists()
    with open(LOG_FILE, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(rows)


# How many SI calls may run at the same time. 1 = one after another (the default: on Dec 17 running 5-6 at once
# made reading about twice as SLOW, most likely because Gemini throttles requests sent together). To try more,
# set the environment variable SI_PARALLEL (on Render: Environment) to 2 or 3 and compare the [SI] times in the logs.
MAX_PARALLEL = max(1, int(os.environ.get("SI_PARALLEL", "1") or 1))


def parallel(funcs: list, labels: list[str] | None = None, report=None) -> list:
    """Run independent SI calls at the same time (they spend their time waiting for Gemini) and return their
    results in order. The functions must not touch the Streamlit page (they run in other threads); report(label)
    is called back HERE, in the caller's thread, as each one finishes, so the page can show progress.
    An error in any of them is raised as soon as it happens; the others are abandoned, not waited for."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    if len(funcs) <= 1 or MAX_PARALLEL == 1:
        # One after another, with nothing left running: if one fails, the rest never start and use no SI allowance.
        out = []
        for i, f in enumerate(funcs):
            out.append(f())
            if report and labels:
                report(labels[i])
        return out
    pool = ThreadPoolExecutor(max_workers=max(1, min(len(funcs), MAX_PARALLEL)))
    try:
        futures = [pool.submit(f) for f in funcs]
        pending = set(futures)
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for f in done:
                f.result()                                   # raises the error now, if there was one
                if report and labels:
                    report(labels[futures.index(f)])
        return [f.result() for f in futures]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def analyze(path: Path, ask_ai, subject: str = "math", grade: int = 9, language: str = "",
            answer_key: str | None = None, lesson_notes: str | None = None) -> dict:
    """Get the text, compute reading load, read twice with AI, check everything.
    Returns dict(text, how, stats, subject, combined)."""
    subject = subjects.canonical(subject)
    text, how = get_text(path, ask_ai)
    if len(text.split()) < 5:
        raise ReaderError(f"{path.name}: almost no text found.")
    return analyze_text(text, how, ask_ai, subject, grade, language, answer_key, lesson_notes)


def analyze_text(text: str, how: str, ask_ai, subject: str = "math", grade: int = 9, language: str = "",
                 answer_key: str | None = None, lesson_notes: str | None = None) -> dict:
    stats = reading_stats(text, grade)
    if subject == "world_language":
        # The reading-level formula only works for English, so it isn't used on target-language text.
        stats = dict(stats, reading_load=2, grade_level=None,
                     note="not computed for world-language text (set to 2; fix it in tab 1 if needed)")
    prompt = build_prompt(text, subject, grade, language, answer_key, lesson_notes)
    raws = parallel([lambda: ask_ai([{"type": "text", "text": prompt}])] * 2)   # the two reads at the same time
    reads = [check_read(parse_json(r), text, subject) for r in raws]
    return dict(text=text, how=how, stats=stats, subject=subject, grade=grade, language=language,
                used_key=bool(answer_key), used_notes=bool(lesson_notes), combined=combine_reads(*reads))


def auto_settings(result: dict) -> tuple[dict, list[str]]:
    """Fill every setting automatically. Returns (settings, flags).
    A setting without a verified answer gets a stated default and a flag."""
    final, flags = {"subject": result["subject"]}, []
    for s, r in result["combined"].items():
        v = r["value"]
        if v is None:
            v = ABSENT_VALUE.get(s, FALLBACK.get(s))
            what = "no skills" if s == "skills" else _nice(s, v)
            flags.append(f"{LABELS[s]}: the SI could not back an answer with a quote, so it is set to "
                         f"{what}. Please check.")
        elif r["status"] == "CHECK":
            flags.append(f"{LABELS[s]}: {_nice(s, v)} ({_nice_note(r['note'])}).")
        final[s] = v
    if subjects.pack(result["subject"])["skill_layer"] and not final.get("skills"):
        if not any(f.startswith(LABELS["skills"]) for f in flags):
            flags.append(f"{LABELS['skills']}: none found. Please pick at least one.")
    final["reading_load"] = result["stats"]["reading_load"]
    final["grade"] = result.get("grade", 9)
    final["language"] = result.get("language", "")
    if result["stats"].get("note"):
        flags.append(f"Reading load: {result['stats']['note']}.")
    final.setdefault("homework", False)
    final.setdefault("requires_internet", False)
    return final, flags


def _nice(setting: str, v) -> str:
    if setting == "skills" and isinstance(v, list):
        return ", ".join(cal.SKILLS[k][0] for k in v) or "none"
    if setting == "targets_misconceptions" and isinstance(v, list):
        return ", ".join(cal.MISCONCEPTIONS[k][1] for k in v) or "none"
    return _fmt(v)


def _nice_note(note: str) -> str:
    for k, (name, _) in cal.SKILLS.items():
        note = note.replace(k + ":", name + ":")
    return note.replace("quote NOT found in assignment (rejected)", "its quote is not in the assignment, so it was dropped")


def draft_criteria(description: str, subject: str, grade: int, ask_ai) -> str:
    """AI drafts 3-6 success criteria for a custom assignment type. The teacher edits and approves
    them; they are saved with the assignment as labels and never change a prediction."""
    prompt = (f"A Grade {grade} {subjects.label(subject)} teacher describes a custom assignment type: "
              f"\"{description}\".\nWrite 3 to 6 short, observable success criteria a teacher could grade, "
              "one per line, starting each with '- '. No preamble, no student information.")
    return ask_ai([{"type": "text", "text": prompt}]).strip()


def summary_line(final: dict) -> str:
    """One line: 'Algebra 1 · Solving linear equations · difficulty 3 of 5 · ...'"""
    parts = [f"Grade {final.get('grade', 9)}", subjects.label(final["subject"])
             + (f" ({final['language']})" if final.get("language") else "")]
    if final.get("skills"):
        parts.append(", ".join(cal.SKILLS[k][0] for k in final["skills"]))
    parts += [f"difficulty {final['difficulty']} of 5", f"{final['steps']} step(s) per problem",
              f"reading load {final['reading_load']}", f"technical vocabulary {final.get('vocab_load', 1)}"]
    if "math_demand" in final and not subjects.pack(final["subject"])["math_is_the_subject"]:
        parts.append(f"math demand {final['math_demand']}")
    parts.append("multiple choice" if final.get("item_type") == "mc" else "open response")
    for k, word in (("scaffolded", "scaffolded"), ("worked_examples", "worked examples"),
                    ("group_work", "group work"), ("homework", "homework"), ("requires_internet", "needs internet"),
                    ("glossary", "word bank"), ("graded", "graded test/quiz")):
        if final.get(k):
            parts.append(word)
    if final.get("feedback", "none") != "none":
        parts.append(f"feedback: {final['feedback']}")
    if final.get("targets_misconceptions"):
        parts.append(f"targets {len(final['targets_misconceptions'])} misconception(s)")
    if final.get("taught") and final["taught"] != "taught":
        parts.append({"not_yet": "not yet taught", "being_taught": "being taught now",
                      "review": "review"}.get(final["taught"], final["taught"]))
    return " · ".join(parts)


def save_result(file_name: str, result: dict, name: str | None, final: dict | None,
                ai_final: dict | None = None) -> Assignment | None:
    """Log the AI's answers and the final settings. final=None logs only (--ai-only).
    ai_final: the automatic settings before any teacher fix (to record what the teacher changed)."""
    combined, stats, today = result["combined"], result["stats"], dt.date.today().isoformat()
    ai_final = ai_final or final or {}
    rows = []
    for s, r in combined.items():
        changed = bool(final) and _fmt(final.get(s)) != _fmt(ai_final.get(s))
        rows.append(dict(date=today, file=file_name, subject=result["subject"], setting=s,
                         ai_read1=_fmt(r["read1"]), ai_read2=_fmt(r["read2"]), ai_answer=_fmt(r["value"]),
                         evidence=r["evidence"], status=r["status"],
                         teacher_final=_fmt(final[s]) if final else "",
                         teacher_changed=("yes" if changed else "no") if final else "", model=LAST_MODEL))
    rl_final = str(final.get("reading_load", stats["reading_load"])) if final else ""
    rows.append(dict(date=today, file=file_name, subject=result["subject"], setting="reading_load",
                     ai_read1="", ai_read2="", ai_answer=str(stats["reading_load"]),
                     evidence=stats.get("note") or f"computed: {stats['word_count']} words, grade {stats['grade_level']}",
                     status="COMPUTED", teacher_final=rl_final,
                     teacher_changed=("yes" if final and rl_final != str(stats["reading_load"]) else "no")
                     if final else "", model="(program)"))
    write_log(rows)
    if not final:
        return None
    a = Assignment(name=name, **{k: v for k, v in final.items()})
    APPROVED_DIR.mkdir(exist_ok=True)
    a.to_json(APPROVED_DIR / f"{_slug(name)}.json")
    (APPROVED_DIR / f"{_slug(name)}.source.txt").write_text(result["text"])
    return a


def unique_name(name: str) -> str:
    """'Worksheet' → 'Worksheet (2)' if a saved assignment already uses that name."""
    base, n = name, 2
    while (APPROVED_DIR / f"{_slug(name)}.json").exists():
        name, n = f"{base} ({n})", n + 1
    return name


def apply_fix(old_name: str, new_name: str, file_name: str, result: dict, ai_final: dict,
              new_final: dict) -> Assignment:
    """Save the teacher's optional fix: rewrite the saved assignment and log what changed."""
    old_slug, new_slug = _slug(old_name), _slug(new_name)
    old_path = APPROVED_DIR / f"{old_slug}.json"
    if old_path.exists():                                    # keep whose assignment it is (and its lesson details)
        prev = Assignment.from_json(old_path)
        new_final = {**{k: getattr(prev, k) for k in ("teacher", "criteria", "assignment_type")}, **new_final}
    a = Assignment(name=new_name, **new_final)               # raises ValueError if a value is not allowed
    if new_slug != old_slug:
        if (APPROVED_DIR / f"{new_slug}.json").exists():
            raise ValueError(f"An assignment named “{new_name}” already exists.")
        for ext in (".source.txt", ".key.txt", ".notes.txt", ".compare.txt", ".topics.txt"):
            src = APPROVED_DIR / f"{old_slug}{ext}"
            if src.exists():
                src.rename(APPROVED_DIR / f"{new_slug}{ext}")
        (APPROVED_DIR / f"{old_slug}.json").unlink(missing_ok=True)
    a.to_json(APPROVED_DIR / f"{new_slug}.json")
    today = dt.date.today().isoformat()
    rows = [dict(date=today, file=file_name, subject=result["subject"], setting=k, ai_read1="", ai_read2="",
                 ai_answer=_fmt(ai_final.get(k)), evidence="", status="FIXED", teacher_final=_fmt(v),
                 teacher_changed="yes", model="(teacher)")
            for k, v in new_final.items() if _fmt(v) != _fmt(ai_final.get(k))]
    if rows:
        write_log(rows)
    return a


def save_key_text(a_name: str, text: str) -> None:
    APPROVED_DIR.mkdir(exist_ok=True)
    (APPROVED_DIR / f"{_slug(a_name)}.key.txt").write_text(text)


def key_text(a_name: str) -> str | None:
    p = APPROVED_DIR / f"{_slug(a_name)}.key.txt"
    return p.read_text() if p.exists() else None


def save_notes_text(a_name: str, text: str) -> None:
    """The teacher's notes for this lesson, saved next to the assignment."""
    APPROVED_DIR.mkdir(exist_ok=True)
    (APPROVED_DIR / f"{_slug(a_name)}.notes.txt").write_text(text)


def notes_text(a_name: str) -> str | None:
    p = APPROVED_DIR / f"{_slug(a_name)}.notes.txt"
    return p.read_text() if p.exists() else None


def source_text(a_name: str) -> str | None:
    """The text the AI read for a saved assignment (None for built-in samples)."""
    p = APPROVED_DIR / f"{_slug(a_name)}.source.txt"
    return p.read_text() if p.exists() else None


def read_assignment(path: Path, ask_ai, subject: str = "math", save: bool = True,
                    grade: int = 9) -> Assignment | None:
    """Terminal version: read, fill settings automatically, print the summary."""
    result = analyze(path, ask_ai, subject, grade)
    final, flags = auto_settings(result)
    print(f"\n{path.name}: read via {result['how']}.")
    print("SI read this as: " + summary_line(final))
    for f in flags:
        print("  check: " + f)
    if not save:
        save_result(path.name, result, None, None)
        print(f"SI answers saved to {LOG_FILE} (not added to the assignment list).")
        return None
    a = save_result(path.name, result, path.stem, final)
    print(f"Saved: {APPROVED_DIR / (_slug(path.stem) + '.json')}. To fix a setting, use tab 1 in the app.")
    return a


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    ai_only = "--ai-only" in args
    subject = "math"
    if "--subject" in args:
        i = args.index("--subject")
        subject = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
        if subjects.canonical(subject) not in SUBJECTS:
            sys.exit(f"--subject must be one of: {', '.join(SUBJECTS)}")
    grade = cal.DEFAULT_GRADE
    if "--grade" in args:
        i = args.index("--grade")
        try:
            grade = int(args[i + 1])
        except (IndexError, ValueError):
            grade = 0
        del args[i:i + 2]
        if grade not in cal.GRADES:
            sys.exit(f"--grade must be one of: {', '.join(map(str, cal.GRADES))}")
    files = [Path(a) for a in args if a != "--ai-only"]
    if not files:
        sys.exit("Usage: python3 reader.py ASSIGNMENT_FILE [more files] [--subject NAME] [--grade N] [--ai-only]")
    missing = [f for f in files if not f.exists()]
    if missing:
        sys.exit("File not found: " + ", ".join(map(str, missing)))
    try:
        ask_ai = make_ai_caller()
        for f in files:
            try:
                read_assignment(f, ask_ai, subject, save=not ai_only, grade=grade)
            except ReaderError as e:
                print(f"Skipped: {e}")
    except ReaderError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# Comparing the assignment, the answer key and the teacher's notes  (new Dec 17)
# Every claim the SI makes needs a quote from each document it names, and the program checks
# each quote against that document. Claims with a missing or wrong quote are dropped.
# "Not there" claims are checked by the program where it can (a term missing from the notes)
# and otherwise must be made by BOTH reads. Results are flags for the teacher only: no
# published study gives a size for how much they change success, so predictions don't change.
# ---------------------------------------------------------------------------

def compare_prompt(text: str, answer_key: str | None, lesson_notes: str | None, subject: str,
                   grade: int, skills: list[str]) -> str:
    pk = subjects.pack(subject)
    vocab = "\n".join(f"  {k}: {v}" for k, v in VOCAB_RUBRIC.items())
    parts = [f"""You are comparing a teacher's documents for one lesson. Subject: {pk['label']}. Class: Grade {grade}.
Use ONLY the documents below. Every quote must be copied character-for-character (3-25 words) from the document named.
Never put a quote from one document where another document is asked for. If something is not there, say so; do not guess.
Reply with JSON only, in exactly the shape at the end."""]
    shape = {}
    if lesson_notes:
        parts.append(f"""TASK A — TERMS. List every technical term or phrase a student must understand to do the ASSIGNMENT
({pk['vocab_examples']} are examples of the kind of term meant; at most 15). For each, find how the NOTES refer to the same
idea: the same word, a different word for the same idea (for example "slope" vs "rate of change"), or not at all.
  "assignment_term", "assignment_quote" (from ASSIGNMENT, containing the term),
  "notes_term" (the word the NOTES use for it, or "" if the notes never mention the idea),
  "notes_quote" (from NOTES, containing notes_term, or "").""")
        parts.append(f"""TASK B — HOW HARD THE NOTES ARE TO UNDERSTAND. Rate the technical vocabulary of the NOTES 1-5 for a
Grade {grade} student, and quote the hardest technical phrase from the NOTES:\n{vocab}""")
        shape["terms"] = ('[{"assignment_term": "...", "assignment_quote": "...", "notes_term": "...", '
                          '"notes_quote": "..."}]')
        shape["notes_vocab"] = '{"value": 3, "notes_quote": "..."}'
        if skills:
            names = "\n".join(f"  {k}: {cal.SKILLS[k][0]}" for k in skills if k in cal.SKILLS)
            parts.append(f"""TASK C — DO THE NOTES TEACH WHAT THE ASSIGNMENT USES? For each skill below, quote where the
NOTES teach or show it, or give "" if they don't:\n{names}""")
            shape["skills_in_notes"] = '[{"skill": "...", "notes_quote": "..."}]'
    if answer_key:
        parts.append("""TASK D — DOES THE KEY MATCH THE ASSIGNMENT? List every question or problem in the ASSIGNMENT in order.
For each: "label" (its number or letter as printed, or its position), "assignment_quote" (from ASSIGNMENT),
"key_quote" (the answer for it, from KEY, or "" if the key has no answer for it).
Then list answers in the KEY that match no question in the assignment ("key_extra", each with "key_quote").""")
        shape["problems"] = '[{"label": "1", "assignment_quote": "...", "key_quote": "..."}]'
        shape["key_extra"] = '[{"key_quote": "..."}]'
    body = ",\n ".join(f'"{k}": {v}' for k, v in shape.items())
    parts.append("Reply with JSON only, in exactly this shape:\n{" + body + "}")
    parts.append(f"ASSIGNMENT\n<<<\n{text}\n>>>")
    if lesson_notes:
        parts.append(f"NOTES (the teacher's notes for this lesson)\n<<<\n{lesson_notes}\n>>>")
    if answer_key:
        parts.append(f"KEY (the teacher's answer key; students don't see it)\n<<<\n{answer_key}\n>>>")
    return "\n\n".join(parts)


def _has_term(term: str, text: str) -> bool:
    t = _norm(term or "")
    return len(t) >= 2 and re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", _norm(text)) is not None


def _check_compare(raw: dict, text: str, key: str | None, notes: str | None) -> dict:
    """Keep only claims whose quotes are found in the right document."""
    out = {"terms": [], "notes_vocab": None, "skills_in_notes": {}, "problems": [], "key_extra": [], "dropped": 0}
    for t in raw.get("terms") or []:
        if not isinstance(t, dict):
            continue
        at, aq = str(t.get("assignment_term", "")).strip(), str(t.get("assignment_quote", ""))
        nt, nq = str(t.get("notes_term", "")).strip(), str(t.get("notes_quote", ""))
        if not at or not quote_found(aq, text) or not _has_term(at, aq) or not notes:
            out["dropped"] += 1
            continue
        if _has_term(at, notes):                        # program check: the notes use the very same term
            out["terms"].append(dict(term=at, kind="same", assignment_quote=aq, notes_term=at, notes_quote=""))
        elif nt and quote_found(nq, notes) and _has_term(nt, nq):
            out["terms"].append(dict(term=at, kind="different", assignment_quote=aq, notes_term=nt, notes_quote=nq))
        elif not nt:
            out["terms"].append(dict(term=at, kind="missing", assignment_quote=aq, notes_term="", notes_quote=""))
        else:
            out["dropped"] += 1
    nv = raw.get("notes_vocab")
    if notes and isinstance(nv, dict):
        try:
            v = int(nv.get("value"))
        except (TypeError, ValueError):
            v = None
        if v in VOCAB_RUBRIC and quote_found(str(nv.get("notes_quote", "")), notes):
            out["notes_vocab"] = dict(value=v, quote=str(nv["notes_quote"]))
        else:
            out["dropped"] += 1
    for s in raw.get("skills_in_notes") or []:
        if not isinstance(s, dict) or s.get("skill") not in cal.SKILLS or not notes:
            continue
        q = str(s.get("notes_quote", ""))
        if q and quote_found(q, notes):
            out["skills_in_notes"][s["skill"]] = q
        elif not q:
            out["skills_in_notes"].setdefault(s["skill"], "")
        else:
            out["dropped"] += 1
    for p in raw.get("problems") or []:
        if not isinstance(p, dict) or not key:
            continue
        aq, kq = str(p.get("assignment_quote", "")), str(p.get("key_quote", ""))
        if not quote_found(aq, text):
            out["dropped"] += 1
            continue
        if kq and not quote_found(kq, key):
            out["dropped"] += 1
            continue
        out["problems"].append(dict(label=str(p.get("label", "")).strip(), assignment_quote=aq, key_quote=kq))
    for k in raw.get("key_extra") or []:
        kq = str(k.get("key_quote", "")) if isinstance(k, dict) else ""
        if key and quote_found(kq, key):
            out["key_extra"].append(kq)
        else:
            out["dropped"] += 1
    return out


def _agree(a: dict, b: dict) -> dict:
    """Combine two checked reads. A positive claim (backed by verified quotes) is kept from either read.
    A 'not there' claim the program can't check itself is kept only if BOTH reads make it."""
    out = {"terms": [], "notes_vocab": None, "skills_in_notes": {}, "problems": [], "key_extra": [],
           "dropped": a["dropped"] + b["dropped"]}
    seen = {}
    for t in a["terms"] + b["terms"]:
        k = _norm(t["term"])
        if k not in seen or seen[k]["kind"] == "missing":   # a verified match beats "missing"
            seen[k] = t
    out["terms"] = list(seen.values())                      # "missing" was confirmed by the program (term not in notes)
    va, vb = a["notes_vocab"], b["notes_vocab"]
    if va and vb:
        out["notes_vocab"] = dict(value=int((va["value"] + vb["value"]) / 2 + 0.5), quote=va["quote"],
                                  agree=va["value"] == vb["value"], values=(va["value"], vb["value"]))
    else:
        out["notes_vocab"] = va or vb
    for sk in set(a["skills_in_notes"]) | set(b["skills_in_notes"]):
        qa, qb = a["skills_in_notes"].get(sk), b["skills_in_notes"].get(sk)
        if qa or qb:
            out["skills_in_notes"][sk] = qa or qb
        elif qa == "" and qb == "":
            out["skills_in_notes"][sk] = ""                 # both reads: not in the notes
    probs = {}
    for p in a["problems"] + b["problems"]:
        k = _norm(p["assignment_quote"])
        probs.setdefault(k, []).append(p)
    for k, ps in probs.items():
        with_ans = [p for p in ps if p["key_quote"]]
        if with_ans:
            out["problems"].append(with_ans[0])
        elif len(ps) >= 2:                                  # both reads: no answer in the key
            out["problems"].append(ps[0])
    answered = {_norm(p["label"]) for p in out["problems"] if p["key_quote"] and p["label"]}
    out["problems"] = [p for p in out["problems"] if p["key_quote"] or not p["label"] or _norm(p["label"]) not in answered]
    extra = {_norm(q): q for q in a["key_extra"]}
    out["key_extra"] = [q for q in b["key_extra"] if _norm(q) in extra]
    return out


def compare_documents(text: str, ask_ai, subject: str = "math", grade: int = 9, answer_key: str | None = None,
                      lesson_notes: str | None = None, skills: list[str] | None = None) -> dict | None:
    """Two SI reads comparing the three documents, each checked against the documents. None if nothing to compare."""
    if not answer_key and not lesson_notes:
        return None
    prompt = compare_prompt(text, answer_key, lesson_notes, subject, grade, skills or [])
    raws = parallel([lambda: ask_ai([{"type": "text", "text": prompt}])] * 2)   # the two reads at the same time
    reads = [_check_compare(parse_json(r), text, answer_key, lesson_notes) for r in raws]
    out = _agree(*reads)
    if lesson_notes:
        out["notes_reading"] = reading_stats(lesson_notes, grade)
        out["assignment_reading"] = reading_stats(text, grade)
    out["has_key"], out["has_notes"] = bool(answer_key), bool(lesson_notes)
    return out


def keep_skills(cmp: dict | None, skills: list[str]) -> dict | None:
    """The comparison runs at the same time as the reading, so it checks every math skill; keep only the
    assignment's own skills once the reading has found them."""
    if cmp:
        cmp["skills_in_notes"] = {k: v for k, v in cmp.get("skills_in_notes", {}).items() if k in skills}
    return cmp


def _mathy(s: str) -> bool:
    return len(s) <= 40 and not re.search(r"[A-Za-z]{2,}", s) and re.search(r"[0-9a-z]", s) is not None


def lost_fractions(text: str) -> list[tuple[str, int, int]]:
    """[(problem number, first line, last line + 1)] where a PDF's text probably lost a stacked fraction. The typed text
    of a fraction comes out as separate short lines, for example "12." / "x + 3" / "2 + 4 = 10"."""
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        m = re.match(r"\s*(\d{1,2})[.)]\s*(.*)$", line)
        if not m or (m.group(2).strip() and not _mathy(m.group(2).strip())):
            continue
        j, parts = i + 1, [m.group(2).strip()] if m.group(2).strip() else []
        while j < len(lines) and len(parts) < 7 and not re.match(r"\s*\d{1,2}[.)](?!\d)", lines[j]):
            s = lines[j].strip()
            if s and not _mathy(s):
                break
            if s:
                parts.append(s)
            j += 1
        # 2-6 short pieces; more is a graph's axis numbers. Without any digit piece it isn't a fraction.
        if 2 <= len(parts) <= 6 and any(re.match(r"\d", x) for x in parts[1:]):
            out.append((m.group(1), i, j))
    return out


FRACTION_PROMPT = """The typed text of this page lost its stacked fractions. Look at the picture and copy ONLY the math of these
problems exactly as printed: {labels}. Write each on one line in plain text, with every stacked fraction as
(top)/(bottom), for example (x - 1)/3 + 2 = 8 or y = (2/3)x - 5. Don't solve, simplify or correct anything.
Reply with JSON only: {{"problems": [{{"id": "1", "math": "..."}}]}}"""


def _same_symbols(a: str, b: str) -> bool:
    """The same letters, digits and signs, in any order; only parentheses, slashes and spaces may differ."""
    f = lambda s: sorted(re.sub(r"[\s()/{}]|\[|\]", "", _norm(s)))
    return f(a) == f(b)


def _tops_match(new: str, pieces: list[str]) -> bool:
    """Every fraction's top must be a whole line of the PDF's text ("x + 3"), so the bar can't end up under only part
    of it: x + 3/2 is refused when the page shows (x + 3)/2."""
    f = lambda t: re.sub(r"[\s()]", "", _norm(t))
    tops = re.findall(r"(\([^()]*\)|[\w.]+)\s*/", new)
    return bool(tops) and all(f(t) in {f(x) for x in pieces} for t in tops)


def restore_fractions(path: Path, text: str, ask_ai) -> tuple[str, list[str]]:
    """Reads lost fractions from the picture of the page (one SI call, only when some seem lost). A line is replaced only
    if it has exactly the letters, digits and signs the PDF's own text has, so the SI can add the fraction bar but can't
    change the problem. Returns (text, flags for the teacher)."""
    lost = lost_fractions(text)
    if not lost:
        return text, []
    labels = [n for n, _, _ in lost]
    fixed = {}
    try:
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                               "data": base64.b64encode(b).decode()}} for b in page_images(path)]
        raw = parse_json(ask_ai(blocks + [{"type": "text", "text": FRACTION_PROMPT.format(labels=", ".join(labels))}]))
        items = raw.get("problems") if isinstance(raw, dict) else raw
        fixed = {str(x.get("id", "")).strip().rstrip(".)"): " ".join(str(x.get("math", "")).split())
                 for x in items or [] if isinstance(x, dict)}
    except Exception as e:                      # noqa: BLE001 — the reading goes on with the text as it is
        _si_log(f"stacked fractions not read ({type(e).__name__})")
    lines, flags = text.splitlines(), []
    for n, i, j in reversed(lost):
        pieces = [re.sub(r"^\s*\d{1,2}[.)]", "", lines[i]).strip()] + [x.strip() for x in lines[i + 1:j]]
        pieces = [x for x in pieces if x]
        old = " / ".join(pieces)
        new = re.sub(rf"^\s*{n}[.)]\s*", "", plain_letters(mt.to_plain(fixed.get(n, "")))).strip()
        if new and labels.count(n) == 1 and _same_symbols(old, new) and _tops_match(new, pieces):
            lines[i:j] = [f"{n}. {new}"]
        elif re.search(r"=", old):
            flags.insert(0, f"Problem {n} may have a stacked fraction that the PDF's text lost: it came through as "
                            f"“{mt.pretty(old)}”. The SI may misread it, so check that problem, or upload a "
                            "screenshot of the page instead.")
    return "\n".join(lines), flags


def key_check_flags(rows: list[dict]) -> list[str]:
    """Plain-language flags from math_check.check_teacher_key."""
    f = []
    wrong, right = [r for r in rows if r["status"] == "differs"], [r for r in rows if r["status"] == "match"]
    if len(wrong) >= 4 and len(wrong) > len(right):        # more likely a mix-up than a key full of mistakes
        return [f"{len(wrong)} answers don't match MIRROR's own solutions (problems "
                + ", ".join(r["label"] for r in wrong) + "). The key may belong to another assignment, or its "
                "handwriting or layout was misread. The table below shows each one."]
    for r in wrong:
        say = " and ".join(r["found"])
        f.append(f"Problem {r['label']} ({mt.pretty(r['equation'])}): your key says {mt.pretty(say)}"
                 + (", two different answers" if len(r["found"]) > 1 else "")
                 + f". Solving it gives {mt.pretty(r['solution'])}.")
    return f


def compare_flags(cmp: dict | None, assignment_vocab: int | None = None) -> list[str]:
    """Plain-language flags for the teacher."""
    if not cmp:
        return []
    f = []
    if cmp.get("has_notes"):
        nr, ar = cmp.get("notes_reading") or {}, cmp.get("assignment_reading") or {}
        if nr.get("grade_level") is not None and ar.get("grade_level") is not None and \
                nr["grade_level"] - ar["grade_level"] >= 2:
            f.append(f"Your notes read at about grade {nr['grade_level']:g}; the assignment at about grade "
                     f"{ar['grade_level']:g}. Students may need time to get used to the notes' language.")
        nv = cmp.get("notes_vocab")
        if nv and assignment_vocab and nv["value"] > assignment_vocab:
            f.append(f"Technical vocabulary: your notes {nv['value']}/5 (hardest: “{nv['quote']}”), the assignment "
                     f"{assignment_vocab}/5.")
        for t in cmp["terms"]:
            if t["kind"] == "different":
                f.append(f"The assignment says “{t['term']}”; your notes say “{t['notes_term']}” for the same idea. "
                         f"Students may not connect the two.")
            elif t["kind"] == "missing":
                f.append(f"The assignment uses “{t['term']}”, which doesn't appear in your notes.")
        for sk, q in cmp["skills_in_notes"].items():
            if q == "":
                f.append(f"Skill not found in your notes: {cal.SKILLS[sk][0]}.")
    if cmp.get("has_key"):
        missing = [p for p in cmp["problems"] if not p["key_quote"]]
        for p in missing:
            f.append(f"No answer in your key for {('problem ' + p['label']) if p['label'] else 'a problem'}: "
                     f"“{p['assignment_quote']}”.")
        for q in cmp["key_extra"]:
            f.append(f"Your key has an answer that matches no problem in the assignment: “{q}”.")
    return f


def save_compare(a_name: str, cmp: dict) -> None:
    """Saved as .compare.txt (JSON inside): every .json in assignments_approved is loaded as an assignment."""
    APPROVED_DIR.mkdir(exist_ok=True)
    (APPROVED_DIR / f"{_slug(a_name)}.compare.txt").write_text(json.dumps(cmp, indent=2))


def compare_result(a_name: str) -> dict | None:
    p = APPROVED_DIR / f"{_slug(a_name)}.compare.txt"
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------
# Topics in an assignment  (new Dec 17)
# The SI lists the topics a student must know to do the assignment, each with a quote from the
# assignment that the program checks. The teacher confirms them; only confirmed topics are saved
# under the teacher's name and offered in the "Already taught" list next time.
# ---------------------------------------------------------------------------

def topics_prompt(text: str, subject: str = "math", grade: int = 9) -> str:
    pk = subjects.pack(subject)
    return f"""You are listing the topics in a blank student assignment for a teacher. Subject: {pk['label']}. Class: Grade {grade}.
Use ONLY the assignment text below.

List the topics a student must know to do this assignment (at most {int(cal.assume("max_topics"))}). Name each the way a teacher would write it in a
unit plan, in 2-8 words (for example "finding slope from two points", "causes of the French Revolution").
Include topics the assignment builds on if a task clearly needs them. For each topic give "quote": an EXACT quote copied
character-for-character from the assignment (3-25 words) of a task that needs it. No quote, no topic. Do not guess.

Reply with JSON only, in exactly this shape:
{{"topics": [{{"topic": "...", "quote": "..."}}]}}

ASSIGNMENT
<<<
{text}
>>>"""


def extract_topics(text: str, ask_ai, subject: str = "math", grade: int = 9) -> dict:
    """One SI read. Keeps only topics whose quote is found in the assignment."""
    raw = parse_json(ask_ai([{"type": "text", "text": topics_prompt(text, subject, grade)}]))
    kept, seen, dropped = [], set(), 0
    for t in raw.get("topics") or []:
        if not isinstance(t, dict):
            continue
        name = re.sub(r"\s+", " ", str(t.get("topic", ""))).strip().strip(".")
        q = str(t.get("quote", ""))
        if not name or len(name) > 80 or not quote_found(q, text):
            dropped += 1
            continue
        if _norm(name) in seen:
            continue
        seen.add(_norm(name))
        kept.append(dict(topic=name, quote=q))
    return dict(suggested=kept[:int(cal.assume("max_topics"))], dropped=dropped, confirmed=[], confirmed_on="")


def save_topics(a_name: str, topics: dict) -> None:
    APPROVED_DIR.mkdir(exist_ok=True)
    (APPROVED_DIR / f"{_slug(a_name)}.topics.txt").write_text(json.dumps(topics, indent=2))


def topics_result(a_name: str) -> dict | None:
    p = APPROVED_DIR / f"{_slug(a_name)}.topics.txt"
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except json.JSONDecodeError:
        return None
