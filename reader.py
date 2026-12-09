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
import time
from pathlib import Path

import calibration as cal
import subjects
from assignments import FEEDBACK, ITEM_TYPES, SUBJECTS, Assignment

# pypdf prints a warning for every small flaw it repairs in a PDF ("Ignoring wrong pointing object").
# Hide those warnings; real errors still show.
logging.getLogger("pypdf").setLevel(logging.ERROR)

MODEL = "claude-sonnet-5-5"                 # used with an Anthropic key
# Gemini models to try, newest first. If Google retires one, the next is used.
# Order matters: the first model that answers is used for the rest of the session.
# Dec 5, 2026 test with a new key: 3.6 and 3.5 answered at once; 3.8 timed out (504); 3.7 was busy (503);
# 2.5 is no longer available to new projects.
GEMINI_MODELS = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.7-flash",
                 "gemini-3.5-flash-lite"]
RETRY_WAIT = [2, 5, 0]                       # seconds to wait before retrying a rate-limited model
AI_TIMEOUT_S = 120                           # one AI request may take at most this long, then the next model is tried
AI_TOTAL_S = 300                             # give up (with a message) after this long in total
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
FALLBACK = {"difficulty": 3, "steps": 2, "item_type": "open", "skills": []}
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
        # Try the model that worked last time first, then the others, newest first.
        order = ([working["model"]] if working["model"] else []) + \
                [m for m in GEMINI_MODELS if m != working["model"]]
        problems = []
        start = time.monotonic()
        for model in order:
            for attempt in range(3):                      # rate-limited models get two retries
                if time.monotonic() - start > AI_TOTAL_S:
                    raise ReaderError(f"Gemini did not answer within {AI_TOTAL_S // 60} minutes — please try again "
                                      "later. Details: " + "; ".join(problems[-4:]))
                try:
                    reply = client.models.generate_content(model=model, contents=parts)
                except errors.ClientError as e:
                    code = getattr(e, "code", None)
                    if code == 404:                       # model retired / not available to this key
                        problems.append(f"{model}: not available")
                        break
                    if code == 429:                       # too many requests right now
                        problems.append(f"{model}: rate limit")
                        time.sleep(RETRY_WAIT[attempt])
                        continue
                    raise ReaderError(f"Gemini refused the key or request: {e}") from None
                except errors.ServerError as e:           # 500/503/504: this model is busy → try the next model
                    problems.append(f"{model}: busy ({getattr(e, 'code', '')})")
                    break
                except Exception as e:                    # timeout or network problem → try the next model
                    problems.append(f"{model}: no answer ({type(e).__name__})")
                    break
                working["model"] = LAST_MODEL = model
                return reply.text or ""
        raise ReaderError("Gemini is busy or unavailable right now — please try again in a few minutes. "
                          "Details: " + "; ".join(problems[-4:]))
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


def strip_decorative(text: str) -> str:
    """Remove emoji and decorative symbols so the SI doesn't treat them as part of the task.
    Answer boxes (☐) become [ ]; everything else in the text is kept exactly."""
    text = _BOXES.sub("[ ]", text)
    text = _DECORATIVE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text)


def get_text(path: Path, ask_ai) -> tuple[str, str]:
    """Returns (text, how it was obtained), with emoji and decorative symbols removed."""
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
    moves every cut-off by one grade. [ASSUMPTION: the cut-offs are ours.]"""
    words = re.findall(r"[A-Za-z][A-Za-z']*", text)
    sentences = max(1, len(re.findall(r"[.!?]+(\s|$)", text)) or 1)
    n = max(1, len(words))
    fk = 0.39 * (n / sentences) + 11.8 * (sum(_syllables(w) for w in words) / n) - 15.59
    fk = round(max(0.0, fk), 1)
    sh = grade - 9
    load = 1 if fk <= 3 + sh else 2 if fk <= 5 + sh else 3 if fk <= 7 + sh else 4 if fk <= 9 + sh else 5
    if len(words) > 600:
        load = min(5, load + 1)
    if len(words) < 60:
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
    s = s.lower()
    for a, b in (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"'),
                 ("–", "-"), ("—", "-"), ("−", "-"), (" ", " ")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def quote_found(quote: str, text: str) -> bool:
    q = _norm(quote or "")
    return len(q) >= 3 and q in _norm(text)


def parse_json(reply: str) -> dict:
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < 0:
        return {}
    try:
        return json.loads(reply[start:end + 1])
    except json.JSONDecodeError:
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
    reads = [check_read(parse_json(ask_ai([{"type": "text", "text": prompt}])), text, subject)
             for _ in range(2)]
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


SCHOOL_PROFILE_PROMPT = """This is a school profile, the document a school sends to colleges. Find the school's
test results. Copy numbers exactly as printed; never calculate, round or guess. Use null for anything not shown.
For each number give "quote": the exact words from the document that show it (copy them character for character).

What to find:
- school_name, ceeb_code (the 6-digit College Board / CEEB code), class_year (the graduating class the scores
  describe, e.g. 2025).
- SAT: "reading_writing" (Evidence-Based Reading and Writing, or Reading and Writing) and "math". For each,
  "mean" (average), "p25" and "p75" (the middle 50%: the 25th and 75th percentile), when shown.
- ACT: "english", "reading", "math", "composite", with "mean", "p25", "p75" when shown.
- ERB (CTP): "reading" and "math" national-norm percentiles ("mean" = the school's average or median
  percentile). Ignore independent-school or suburban norms.
A range like "1350-1490" for the TOTAL SAT is not a section score: leave it out.

Reply with JSON only:
{"school_name": {"value": "...", "quote": "..."}, "ceeb_code": {"value": "...", "quote": "..."},
 "class_year": {"value": 2025, "quote": "..."},
 "SAT": {"reading_writing": {"mean": null, "p25": 650, "p75": 730, "quote": "..."}, "math": {...}},
 "ACT": {"english": {...}, "reading": {...}, "math": {...}, "composite": {...}},
 "ERB": {"reading": {...}, "math": {...}}}

SCHOOL PROFILE
<<<
{text}
>>>"""


def read_school_profile(path: Path, ask_ai) -> dict:
    """The SI reads a school profile PDF. Every number must appear in its quote, and every quote in the
    document; anything that fails is dropped and listed in 'dropped'. The teacher confirms before use.
    Returns dict(name, code, class_year, tests={test: {part: {mean,p25,p75,quote}}}, dropped=[...])."""
    import school_scores as ss
    text, _ = get_text(path, ask_ai)
    reply = parse_json(ask_ai([{"type": "text", "text": SCHOOL_PROFILE_PROMPT.replace("{text}", text)}]))
    dropped: list[str] = []

    def ok(value, quote) -> bool:
        if value in (None, ""):
            return False
        if not quote_found(str(quote or ""), text):
            dropped.append(f"{value}: its quote was not found in the profile")
            return False
        if re.sub(r"[^0-9]", "", str(value)) not in re.sub(r"[^0-9]", "", str(quote)):
            dropped.append(f"{value}: the number is not in its quote")
            return False
        return True

    def field(key):
        v = reply.get(key) or {}
        return v.get("value") if isinstance(v, dict) and ok(v.get("value"), v.get("quote")) else None

    tests: dict = {}
    for test, parts in ss.PARTS.items():
        for part in parts:
            v = ((reply.get(test) or {}).get(part)) or {}
            if not isinstance(v, dict):
                continue
            kept = {k: v.get(k) for k in ("mean", "p25", "p75") if ok(v.get(k), v.get("quote"))}
            if kept:
                tests.setdefault(test, {})[part] = {**kept, "quote": v.get("quote", "")}
    year = field("class_year")
    try:
        year = int(re.sub(r"[^0-9]", "", str(year))[:4]) if year else None
    except ValueError:
        year = None
    return dict(name=field("school_name") or "", code=ss.clean_code(field("ceeb_code") or ""), class_year=year,
                tests=tests, dropped=dropped)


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
        for ext in (".source.txt", ".key.txt", ".notes.txt"):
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
