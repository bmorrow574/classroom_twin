"""
reader.py — AI assignment reader.

A teacher gives it a BLANK assignment (PDF, screenshot, or .txt). AI proposes
each setting with an exact quote from the assignment as evidence. The program
checks every answer, and the teacher approves or corrects each one before the
twin uses it.

Run:
    python3 reader.py my_assignment.pdf
    python3 reader.py worksheet1.pdf worksheet2.png --ai-only   (record AI answers, no review)

Accuracy rules built in:
  1. Written rubric for every setting; AI must pick from the allowed values.
  2. Every answer needs an exact quote, or it becomes "unknown" (no guessing).
     Yes/no features may be answered "not on the page".
  3. The program checks that each quote really appears in the assignment.
  4. AI reads the assignment twice; disagreements are flagged.
  5. Reading load is computed by the program, not the AI.
  6. The teacher has the final say; AI answers and teacher answers are both logged
     in reader_log.csv (used by validate.py to measure AI accuracy).
  7. AI sees ONLY the assignment. This file never loads any student data.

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
import os
import re
import sys
import time
from pathlib import Path

import calibration as cal
from assignments import FEEDBACK, ITEM_TYPES, SUBJECTS, Assignment

MODEL = "claude-sonnet-5-5"                 # used with an Anthropic key
# Gemini models to try, newest first. If Google retires one, the next is used.
GEMINI_MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash",
                 "gemini-3.5-flash", "gemini-2.5-flash"]
RETRY_WAIT = [2, 5, 0]                       # seconds to wait before retrying a busy model
LAST_MODEL = ""                              # the model that actually answered (recorded in the log)
APPROVED_DIR = Path("assignments_approved")
LOG_FILE = Path("reader_log.csv")
LOG_COLUMNS = ["date", "file", "setting", "ai_read1", "ai_read2", "ai_answer",
               "evidence", "status", "teacher_final", "model"]

DIFFICULTY_RUBRIC = {
    1: "Below grade level: a skill from earlier grades, one step (e.g., add integers, evaluate 3x when x = 2).",
    2: "Basic grade-level procedure, one or two steps, modeled directly (e.g., solve x + 5 = 12 or 2x = 10).",
    3: "Standard grade-level, multi-step procedure (e.g., solve 3(x - 2) = 2x + 4; slope from two points).",
    4: "Application: non-routine or word problems that require setting up the model or combining two or more skills "
       "(e.g., write and solve a system from a word problem).",
    5: "Advanced/extension: proof or justification, open-ended modeling, or content beyond Algebra 1.",
}
STEPS_RUBRIC = {
    1: "Each problem is a single step.",
    2: "Two steps per problem.",
    3: "Three to four steps per problem.",
    4: "Five or more steps, or problems with several parts.",
    5: "An extended, multi-part task or project.",
}

# setting: (allowed values, may be answered "not on the page"?)
SETTINGS = {
    "subject":         (list(SUBJECTS), False),
    "skills":          (list(cal.SKILLS), False),           # list setting
    "difficulty":      ([1, 2, 3, 4, 5], False),
    "steps":           ([1, 2, 3, 4, 5], False),
    "scaffolded":      ([True, False], True),
    "worked_examples": ([True, False], True),
    "feedback":        (list(FEEDBACK), True),
    "group_work":      ([True, False], True),
    "item_type":       (list(ITEM_TYPES), False),
    "targets_misconceptions": (list(cal.MISCONCEPTIONS), True),  # list setting
}
LIST_SETTINGS = {"skills", "targets_misconceptions"}
ABSENT_VALUE = {"scaffolded": False, "worked_examples": False, "feedback": "none",
                "group_work": False, "targets_misconceptions": []}
NOT_ON_PAGE = "NOT_ON_PAGE"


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
    client = anthropic.Anthropic(api_key=key)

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
    client = genai.Client(api_key=key)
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
        for model in order:
            for attempt in range(3):                      # busy models get two retries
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
                except errors.ServerError as e:           # 500/503: Google's side is busy
                    problems.append(f"{model}: busy ({getattr(e, 'code', '')})")
                    time.sleep(RETRY_WAIT[attempt])
                    continue
                working["model"] = LAST_MODEL = model
                return reply.text or ""
        raise ReaderError("Gemini is busy or unavailable right now — please try again in a few minutes. "
                          "Details: " + "; ".join(problems[-4:]))
    return ask_ai


TRANSCRIBE_PROMPT = ("Transcribe all text in this assignment exactly as written, line by line. "
                     "Write math as plain text (e.g., 3(x - 2) = 2x + 4). Do not add, fix, or "
                     "summarize anything. Output only the transcription.")


def get_text(path: Path, ask_ai) -> tuple[str, str]:
    """Returns (text, how it was obtained)."""
    suffix = path.suffix.lower()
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
        return ask_ai([block, {"type": "text", "text": TRANSCRIBE_PROMPT}]), "AI transcription of scanned PDF"
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".gif": "image/gif", ".webp": "image/webp"}.get(suffix)
    if media:
        block = {"type": "image", "source": {"type": "base64", "media_type": media,
                                             "data": base64.b64encode(path.read_bytes()).decode()}}
        return ask_ai([block, {"type": "text", "text": TRANSCRIBE_PROMPT}]), "AI transcription of image"
    raise ReaderError(f"Can't read {path.name}. Use a PDF, PNG, JPG, or TXT file.")


# ---------------------------------------------------------------------------
# Reading load — computed by the program (exact and repeatable)
# ---------------------------------------------------------------------------

def _syllables(word: str) -> int:
    word = word.lower()
    groups = re.findall(r"[aeiouy]+", word)
    n = len(groups) - (1 if word.endswith("e") and len(groups) > 1 else 0)
    return max(1, n)


def reading_stats(text: str) -> dict:
    words = re.findall(r"[A-Za-z][A-Za-z']*", text)
    sentences = max(1, len(re.findall(r"[.!?]+(\s|$)", text)) or 1)
    n = max(1, len(words))
    fk = 0.39 * (n / sentences) + 11.8 * (sum(_syllables(w) for w in words) / n) - 15.59
    fk = round(max(0.0, fk), 1)
    load = 1 if fk <= 3 else 2 if fk <= 5 else 3 if fk <= 7 else 4 if fk <= 9 else 5
    if len(words) > 600:
        load = min(5, load + 1)
    if len(words) < 60:
        load = max(1, load - 1)
    return {"word_count": len(words), "grade_level": fk, "reading_load": load}


# ---------------------------------------------------------------------------
# Asking the AI and checking its answers
# ---------------------------------------------------------------------------

def build_prompt(text: str) -> str:
    skills = "\n".join(f"  {k}: {v[0]}" for k, v in cal.SKILLS.items())
    misc = "\n".join(f"  {k}: {v[1]} (skill: {v[0]})" for k, v in cal.MISCONCEPTIONS.items())
    diff = "\n".join(f"  {k}: {v}" for k, v in DIFFICULTY_RUBRIC.items())
    steps = "\n".join(f"  {k}: {v}" for k, v in STEPS_RUBRIC.items())
    return f"""You are rating a blank student assignment for a teacher. Use ONLY the assignment text below.

RULES
- Pick values only from the allowed lists.
- For every answer give "evidence": an EXACT quote copied character-for-character from the assignment (short, 3-25 words).
- If the assignment does not show the answer, set "value" to "unknown" and evidence to "".
- For scaffolded, worked_examples, feedback, group_work and targets_misconceptions only: if the feature is
  simply absent from the page, use evidence "{NOT_ON_PAGE}" with value false / "none" / [].
- "confidence" is "high", "medium", or "low".

SETTINGS
subject: one of {list(SUBJECTS)}. Quote text that shows the subject.
skills: one or more of these Algebra 1 skills, each with its own quote of a task that uses it:
{skills}
difficulty (1-5), judged from the hardest typical problem, quote that problem:
{diff}
steps (1-5), quote a representative problem:
{steps}
scaffolded: true only if the page gives hints, chunked sub-steps, guiding questions, or sentence starters.
worked_examples: true only if the page shows a fully solved example.
feedback: "immediate" if students are told answers are checked right away (e.g., online auto-check);
          "end" if an answer key or self-check is provided at the end; "none" if neither.
group_work: true only if the page says to work with a partner or group.
item_type: "mc" if the problems are multiple choice, otherwise "open".
targets_misconceptions: misconceptions the assignment explicitly works on (e.g., asks students to find
  the error in a worked example showing that mistake). Each needs its own quote. Allowed ids:
{misc}

Reply with JSON only, in exactly this shape:
{{"subject": {{"value": "...", "evidence": "...", "confidence": "..."}},
 "skills": [{{"value": "...", "evidence": "..."}}],
 "difficulty": {{"value": 3, "evidence": "...", "confidence": "..."}},
 "steps": {{"value": 2, "evidence": "...", "confidence": "..."}},
 "scaffolded": {{"value": false, "evidence": "...", "confidence": "..."}},
 "worked_examples": {{"value": false, "evidence": "...", "confidence": "..."}},
 "feedback": {{"value": "none", "evidence": "...", "confidence": "..."}},
 "group_work": {{"value": false, "evidence": "...", "confidence": "..."}},
 "item_type": {{"value": "open", "evidence": "...", "confidence": "..."}},
 "targets_misconceptions": [{{"value": "...", "evidence": "..."}}]}}

ASSIGNMENT
<<<
{text}
>>>"""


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
    allowed, _ = SETTINGS[setting]
    if isinstance(value, str) and allowed and isinstance(allowed[0], bool):
        value = {"true": True, "false": False, "yes": True, "no": False}.get(value.strip().lower(), value)
    if isinstance(value, str) and allowed and isinstance(allowed[0], int) and value.strip().isdigit():
        value = int(value)
    return value


def check_one(setting: str, item, text: str):
    """Returns (value or None, evidence, problem or "")."""
    if not isinstance(item, dict):
        return None, "", "no answer"
    allowed, absent_ok = SETTINGS[setting]
    value, evidence = _coerce(setting, item.get("value")), str(item.get("evidence") or "")
    if value == "unknown":
        return None, "", "AI said unknown"
    if evidence == NOT_ON_PAGE:
        if absent_ok and value == ABSENT_VALUE[setting]:
            return value, "(not on the page)", ""
        return None, "", "claimed 'not on page' for a setting that needs a quote"
    if value not in allowed:
        return None, evidence, f"value '{value}' not allowed"
    if not quote_found(evidence, text):
        return None, evidence, "quote NOT found in assignment (rejected)"
    return value, evidence, ""


def check_read(reply: dict, text: str) -> dict:
    """Check every setting in one AI read. Returns {setting: (value, evidence, problems)}."""
    out = {}
    for setting in SETTINGS:
        raw = reply.get(setting)
        if setting in LIST_SETTINGS:
            if raw in (None, []):
                ok_empty = SETTINGS[setting][1]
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
                problems.append("AI had low confidence")
            out[setting] = (v, ev, problems)
    return out


def combine_reads(r1: dict, r2: dict) -> dict:
    """Merge two checked reads. Returns {setting: dict(value, evidence, status, note, read1, read2)}."""
    result = {}
    for s in SETTINGS:
        (v1, e1, p1), (v2, e2, p2) = r1[s], r2[s]
        notes = []
        if v1 is not None and v2 is not None:
            value, ev = v1, e1
            if v1 != v2:
                notes.append(f"two AI reads disagreed: {_fmt(v1)} vs {_fmt(v2)}")
        elif v1 is not None or v2 is not None:
            value, ev = (v1, e1) if v1 is not None else (v2, e2)
            notes.append("one AI read failed the checks")
        else:
            value, ev = None, ""
            notes.append("AI could not answer with verified evidence")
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


def _parse_teacher(setting: str, typed: str):
    allowed, _ = SETTINGS[setting]
    typed = typed.strip()
    if setting in LIST_SETTINGS:
        if typed.lower() in ("none", "-", "0"):
            vals = []
        else:
            vals = [x.strip() for x in typed.split(",") if x.strip()]
        bad = [x for x in vals if x not in allowed]
        if bad or (setting == "skills" and not vals):
            raise ValueError(f"use names from: {', '.join(map(str, allowed))}")
        return sorted(set(vals))
    v = _coerce(setting, typed)
    if v not in allowed:
        raise ValueError(f"allowed: {', '.join(_fmt(a) for a in allowed)}")
    return v


def _ask_yes_no(question: str, ask) -> bool:
    while True:
        a = ask(f"{question} (y/n): ").strip().lower()
        if a in ("y", "yes", "n", "no"):
            return a.startswith("y")
        print("  Please type y or n.")


def teacher_review(name: str, combined: dict, stats: dict, ask=input) -> dict:
    """Show each setting; Enter accepts, typing replaces. Returns final values."""
    print(f"\n=== Review: {name} ===")
    print(f"Reading load (computed by the program): {stats['reading_load']}  "
          f"({stats['word_count']} words, reading grade ≈ {stats['grade_level']})")
    print("Press Enter to accept a setting, or type the correct value.\n")
    final = {}
    for s, r in combined.items():
        flag = "  ** CHECK **" if r["status"] == "CHECK" else ""
        print(f"[{s}] AI: {_fmt(r['value'])}{flag}")
        print(f"    evidence: {r['evidence'] or '-'}")
        if r["note"]:
            print(f"    note: {r['note']}")
        allowed = SETTINGS[s][0]
        print(f"    allowed: {', '.join(_fmt(a) for a in allowed)}"
              + ("  (comma-separated, or 'none')" if s in LIST_SETTINGS else ""))
        while True:
            typed = ask("    your answer: ")
            if not typed.strip():
                if r["value"] is None:
                    print("    The AI had no verified answer — please type one.")
                    continue
                final[s] = r["value"]
                break
            try:
                final[s] = _parse_teacher(s, typed)
                break
            except ValueError as e:
                print(f"    Not understood — {e}")
    final["homework"] = _ask_yes_no("Is this done as homework (outside class)?", ask)
    final["requires_internet"] = _ask_yes_no("Does it need internet access?", ask)
    return final


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "assignment"


def write_log(rows: list[dict]) -> None:
    new = not LOG_FILE.exists()
    with open(LOG_FILE, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if new:
            w.writeheader()
        w.writerows(rows)


def analyze(path: Path, ask_ai) -> dict:
    """Steps 1-5: get the text, compute reading load, two AI reads, check everything.
    Returns dict(text, how, stats, combined)."""
    text, how = get_text(path, ask_ai)
    if len(text.split()) < 5:
        raise ReaderError(f"{path.name}: almost no text found.")
    stats = reading_stats(text)
    prompt = build_prompt(text)
    reads = [check_read(parse_json(ask_ai([{"type": "text", "text": prompt}])), text) for _ in range(2)]
    return dict(text=text, how=how, stats=stats, combined=combine_reads(*reads))


def save_result(file_name: str, result: dict, name: str | None, final: dict | None) -> Assignment | None:
    """Log AI answers (and the teacher's final answers, if reviewed). If reviewed, save the
    approved assignment to assignments_approved/ and return it."""
    combined, stats, today = result["combined"], result["stats"], dt.date.today().isoformat()
    rows = [dict(date=today, file=file_name, setting=s, ai_read1=_fmt(r["read1"]),
                 ai_read2=_fmt(r["read2"]), ai_answer=_fmt(r["value"]), evidence=r["evidence"],
                 status=r["status"], teacher_final=_fmt(final[s]) if final else "", model=LAST_MODEL)
            for s, r in combined.items()]
    rows.append(dict(date=today, file=file_name, setting="reading_load", ai_read1="", ai_read2="",
                     ai_answer=str(stats["reading_load"]), evidence=f"computed: {stats['word_count']} words, "
                     f"grade {stats['grade_level']}", status="COMPUTED",
                     teacher_final=str(final.get("reading_load", stats["reading_load"])) if final else "",
                     model="(program)"))
    write_log(rows)
    if not final:
        return None
    values = {k: v for k, v in final.items() if k != "reading_load"}
    a = Assignment(name=name, reading_load=int(final.get("reading_load", stats["reading_load"])), **values)
    APPROVED_DIR.mkdir(exist_ok=True)
    a.to_json(APPROVED_DIR / f"{_slug(name)}.json")
    (APPROVED_DIR / f"{_slug(name)}.source.txt").write_text(result["text"])
    return a


def read_assignment(path: Path, ask_ai, review: bool = True, ask=input) -> Assignment | None:
    """Terminal version: analyze, then review question by question."""
    result = analyze(path, ask_ai)
    combined = result["combined"]
    print(f"\n{path.name}: read via {result['how']}. "
          f"{sum(r['status'] == 'CHECK' for r in combined.values())} setting(s) flagged for checking.")
    if not review:
        save_result(path.name, result, None, None)
        print(f"AI answers saved to {LOG_FILE} (no teacher review).")
        return None
    name = ask(f"Assignment name [{path.stem}]: ").strip() or path.stem
    final = teacher_review(name, combined, result["stats"], ask)
    a = save_result(path.name, result, name, final)
    print(f"\nApproved and saved: {APPROVED_DIR / (_slug(name) + '.json')}\n"
          f"Run  python3 main.py  to see predictions for it.")
    return a


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    ai_only = "--ai-only" in args
    files = [Path(a) for a in args if a != "--ai-only"]
    if not files:
        sys.exit("Usage: python3 reader.py ASSIGNMENT_FILE [more files] [--ai-only]")
    missing = [f for f in files if not f.exists()]
    if missing:
        sys.exit("File not found: " + ", ".join(map(str, missing)))
    try:
        ask_ai = make_ai_caller()
        for f in files:
            try:
                read_assignment(f, ask_ai, review=not ai_only)
            except ReaderError as e:
                print(f"Skipped: {e}")
    except ReaderError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
