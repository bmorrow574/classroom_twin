"""
rewriter.py — The AI rewrites an assignment with the changes the TEACHER chose,
then every problem is checked before the teacher can download it.  (New in version 3.)

Steps:
  1. Rewrite. The AI gets the original text, the changes the teacher ticked, and
     (optional) the teacher's answer key. It returns the new assignment and an
     answer key. For each math problem it also writes a "check" the program can
     verify with exact algebra (see math_check.py).
  2. Solve three times. Three separate AI calls solve every problem WITHOUT
     seeing the answer key.
  3. The program's own check. math_check.py verifies each answer with algebra
     (for example, substitutes the solution back into the equation).
  4. Flags. A problem is flagged if any of the three solutions disagrees with the
     key, the program's check fails, or the answer differs from the teacher's own
     key. Open-ended problems the program can't check are listed for the teacher.
  5. Word file. build_docx() makes the student copy plus an answer key with the
     checks. The app keeps the download locked until the teacher ticks
     "I checked the new assignment", and logs that in rewrite_log.csv.

This reduces errors. It cannot guarantee there are none: three AI solutions can
share the same mistake, and open-ended problems are not checked by the program.
The teacher's check is required for that reason.

The AI sees only the assignment text and the list of changes — never student data.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
from pathlib import Path

import re

import math_check as mc
import mathtext as mt
import reader
import subjects

N_SOLVES = 3
LOG_FILE = Path("rewrite_log.csv")
LOG_COLUMNS = ["date", "assignment", "version", "subject", "changes", "problems", "flagged",
               "teacher_checks", "teacher_confirmed", "model"]


class RewriteError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 1. Rewrite
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Graph grids in the original
# ---------------------------------------------------------------------------

def detect_grids(text: str) -> dict:
    """How many coordinate grids the original shows, and their range.
    Finds the axis labels a PDF's text keeps (x y -6 -6 -4 -4 ... 6 6 0) and the [GRID ...] marks
    the AI writes when it transcribes a picture."""
    found = []
    for m in re.finditer(r"\[GRID\s+x\s+(-?\d+)\s+to\s+(-?\d+),\s*y\s+(-?\d+)\s+to\s+(-?\d+)\]", text):
        found.append(tuple(int(v) for v in m.groups()))
    for m in re.finditer(r"(?m)^\s*x\s*\n\s*y\s*\n((?:\s*[-−]?\d+\s*\n){6,})", text):
        nums = [int(v.replace("−", "-")) for v in re.findall(r"[-−]?\d+", m.group(1))]
        found.append((min(nums), max(nums), min(nums), max(nums)))
    if not found:
        return {"count": 0}
    x0, x1, y0, y1 = found[0]
    return {"count": len(found), "xmin": x0, "xmax": x1, "ymin": y0, "ymax": y1}


def _clean_grid(g, default: dict) -> dict | None:
    if not g:
        return None
    try:
        out = {k: int(g.get(k, default.get(k, d))) for k, d in
               (("xmin", -6), ("xmax", 6), ("ymin", -6), ("ymax", 6))}
    except (TypeError, ValueError, AttributeError):
        out = {"xmin": -6, "xmax": 6, "ymin": -6, "ymax": 6}
    for lo, hi in (("xmin", "xmax"), ("ymin", "ymax")):
        out[lo], out[hi] = max(-20, min(out[lo], 19)), min(20, max(out[hi], out[lo] + 1))
    return out


GRAPH_WORDS = re.compile(r"\b(graph|plot|sketch|draw)\b", re.I)


fix_latex_escapes = mt.fix_latex_escapes


def build_rewrite_prompt(original_text: str, subject: str, changes: list[str], answer_key: str | None = None,
                         teacher_notes: list[str] | None = None, version_note: str = "", grade: int = 9,
                         language: str = "", lesson_notes: str | None = None) -> str:
    pk = subjects.pack(subject)
    if pk.get("math_notation", True):
        format_part = (
            "MATH FORMATTING\n"
            "- Write every math expression in problems, hints, directions, the worked example and the word bank in LaTeX\n"
            "  between dollar signs: $y = -\\frac{1}{2}x + 4$, $m = \\frac{y_2 - y_1}{x_2 - x_1}$, $x^2$, $\\sqrt{x}$,\n"
            "  $(-4, -1)$. Science: $\\mathrm{H_2O}$, $9.8\\ \\mathrm{m/s^2}$. Write money as \\$8 (not math).\n"
            "- \"answer\" and \"check\" stay in PLAIN text with no dollar signs or backslashes "
            "(like -1/2, y = 2x - 6, (5, 0) and (0, 2)).\n"
            "- In the JSON, write every backslash twice, as JSON requires.")
    else:
        format_part = (
            "TEXT FORMATTING\n"
            "- Write plain text. Use real accented letters (é, ñ, ü, ç) and real quotation marks (“ ”).\n"
            "  Never write LaTeX or codes such as \\'{e}, \\textit{...} or \\u201c. No dollar signs except for money.\n"
            "- For multiple-choice problems, \"answer\" is ONLY the letter (A, B, C...).\n"
            "- Don't use backslashes anywhere in the JSON.")
    lang_rule = (f"\n- This is a {language} class. Keep {language} text in {language}, spelled correctly with every "
                 f"accent. Keep directions in the same language the original uses." if language else "")
    change_list = "\n".join(f"- {c}" for c in changes) or "- (no changes: keep the assignment as it is)"
    key_part = (f"\nTEACHER'S ANSWER KEY FOR THE ORIGINAL (it may contain mistakes. For every problem you keep, copy what "
                f"the key says into \"original_key_answer\", even if it is wrong. For \"answer\", work the problem out "
                f"yourself; if your result differs from the key, give YOUR result):\n<<<\n{answer_key}\n>>>\n" if answer_key else "")
    notes_part = ("\nTHIS TEACHER'S PREFERENCES (from their past choices; follow them unless they conflict with "
                  "the changes):\n" + "\n".join(f"- {n}" for n in teacher_notes[-8:]) + "\n") if teacher_notes else ""
    lesson_part = (f"\nTEACHER'S NOTES FOR THIS LESSON (what the lesson covers and what the teacher wants; keep "
                   f"the revision consistent with them unless they conflict with the changes):\n<<<\n{lesson_notes}"
                   f"\n>>>\n" if lesson_notes else "")
    grids = detect_grids(original_text)
    grid_part = (f"\nGRAPH GRIDS: the original gives students {grids['count']} coordinate grid(s) "
                 f"(x from {grids['xmin']} to {grids['xmax']}, y from {grids['ymin']} to {grids['ymax']}). Every problem "
                 f"that asks students to graph or plot must have \"grid\" with the same range, so the revision has at "
                 f"least as many grids. Never draw or describe the answer on a grid.\n"
                 if grids["count"] else "")
    version_part = (f"\nVERSION: {version_note}\nAll versions of this assignment must LOOK ALIKE: same title, "
                    f"same sections, same number of problems where possible, no labels like 'easy' or "
                    f"'support'.\n" if version_note else "")
    w = subjects.words(subject)
    item, items, ex = w["item"], w["items"], w["example"]
    how_part = (f"How to carry out common changes in {pk['label']}:\n"
                + "\n".join(f"- {line}" for line in pk["rewrite_guide"]))
    guide = "\n".join(f"- {line}" for line in pk["answer_guide"])
    if w["algebra"]:
        answer_part = f"""FOR EVERY {item.upper()} give "answer" for the teacher's key:
{guide}
Also give a "check" the program can verify with algebra, when the answer is a calculation.
Check kinds: {", ".join(mc.CHECK_KINDS)}.
  solve:        {{"kind": "solve", "equations": ["3(x - 2) = 2x + 4"]}}   (answer like "x = 10")
  same_line:    {{"kind": "same_line", "equation": "4x - 2y = 12"}}      (answer is the rewritten equation)
  slope:        {{"kind": "slope", "points": [[-4, -1], [2, 8]]}}        (answer like "3/2" or "undefined")
  line_through: {{"kind": "line_through", "points": [[2, 5]], "slope": "-3"}}  (answer like "y = -3x + 11")
  intercepts:   {{"kind": "intercepts", "equation": "2x + 5y = 10"}}     (answer like "(5, 0) and (0, 2)")
  equivalent:   {{"kind": "equivalent", "expression": "3(x + 2) - x"}}   (answer like "2x + 6")
  value:        {{"kind": "value", "expression": "8 + 4*3"}}             (answer like "20")
  none:         {{"kind": "none"}} for open-ended, graphing, or explanation {items}.
The numbers in a check must be the numbers printed in that {item}."""
    else:
        answer_part = f"""FOR EVERY {item.upper()} give "answer" for the teacher's key:
{guide}
Use "check": {{"kind": "none"}} for every {item}."""
    return f"""You are helping a {pk['label']} teacher revise a student assignment.
Make ONLY the changes listed below. Keep the same topic, the same learning goal, and the same skills.
Keep {items} that the changes don't affect. Write for Grade {grade} students.

CHANGES THE TEACHER CHOSE (instructions to YOU, not text for students)
{change_list}

WHAT GOES WHERE
- "{items}" are ONLY the tasks students must answer or do. Every {item} gets an answer in the key.
- Directions, tips, reminders, sentence starters, checklists, the word bank and the {ex} SUPPORT students.
  Put them in "instructions", "directions", "hint", "word_bank" or "worked_example". They are never {items} and
  never get an answer.
- Never copy the wording of the changes onto the student page. For example, don't write "Review the {ex}",
  "Make the {items} easier" or "Scaffolding" as a {item}, heading or direction.
- Keep each {item} of the original as a {item}, with the same meaning, unless a change says otherwise. Don't turn
  the original's directions or tips into {items}.
- Ignore decorative pictures, clip art, icons and emoji in the original. They are not part of the task: don't
  answer them, describe them, or add any. Keep a picture only if students need it to answer (a map, chart, graph,
  diagram or source image), as a short note like [Picture: map of the 13 colonies].

{how_part}

{format_part}

SPELLING AND LANGUAGE
- Check spelling, grammar and punctuation carefully. Keep names, places and accented letters exactly right.{lang_rule}
{grid_part}{version_part}{notes_part}{lesson_part}{key_part}
{answer_part}

Reply with JSON only (the key "problems" holds the {items}):
{{"title": "...",
 "instructions": "...",
 "word_bank": [{{"term": "...", "meaning": "..."}}],
 "worked_example": {{"problem": "...", "steps": ["...", "..."], "answer": "..."}} or null,
 "sections": [{{"heading": "...", "directions": "...",
               "problems": [{{"id": "1", "text": "...", "hint": "", "answer": "...",
                             "original_key_answer": "", "check": {{"kind": "..."}},
                             "grid": null or {{"xmin": -6, "xmax": 6, "ymin": -6, "ymax": 6}}}}]}}],
 "change_notes": ["one line per change: what you did"]}}

ORIGINAL ASSIGNMENT
<<<
{original_text}
>>>"""


def _clean_fields(rw: dict) -> None:
    """Turn codes like R\\'{e}gime or \\u201c into real characters in every text field."""
    for k in ("title", "instructions"):
        if isinstance(rw.get(k), str):
            rw[k] = mt.clean_text(rw[k])
    rw["change_notes"] = [mt.clean_text(str(x)) for x in rw.get("change_notes", []) or []]
    for w in rw.get("word_bank", []) or []:
        for k in ("term", "meaning"):
            w[k] = mt.clean_text(str(w.get(k, "")))
    we = rw.get("worked_example")
    if isinstance(we, dict):
        we["problem"] = mt.clean_text(str(we.get("problem", "")))
        we["steps"] = [mt.clean_text(str(x)) for x in we.get("steps", [])]
        we["answer"] = mt.clean_text(str(we.get("answer", "")))
    for sec in rw.get("sections", []):
        for k in ("heading", "directions"):
            sec[k] = mt.clean_text(str(sec.get(k, "") or ""))
        for p in sec.get("problems", []):
            for k in ("text", "hint"):
                p[k] = mt.clean_text(str(p.get(k, "") or ""))


def _as_list(x) -> list:
    return x if isinstance(x, list) else []


def normalize(rw) -> dict:
    """The AI sometimes writes null (or a single object) where a list belongs. Make every list a list."""
    if not isinstance(rw, dict):
        return {}
    rw["sections"] = [s for s in _as_list(rw.get("sections")) if isinstance(s, dict)]
    for sec in rw["sections"]:
        sec["problems"] = [p for p in _as_list(sec.get("problems")) if isinstance(p, dict)]
    rw["word_bank"] = [w for w in _as_list(rw.get("word_bank")) if isinstance(w, dict)]
    rw["change_notes"] = [str(x) for x in _as_list(rw.get("change_notes"))]
    we = rw.get("worked_example")
    if isinstance(we, dict):
        we["steps"] = [str(x) for x in _as_list(we.get("steps"))]
    elif we is not None:
        rw["worked_example"] = None
    for k in ("title", "instructions"):
        if rw.get(k) is None:
            rw[k] = ""
    return rw


def _problems(rw: dict) -> list[dict]:
    return [p for sec in rw.get("sections", []) for p in sec.get("problems", [])]


def rewrite(original_text: str, subject: str, changes: list[str], ask_ai, answer_key: str | None = None,
            teacher_notes: list[str] | None = None, version_note: str = "", grade: int = 9,
            language: str = "", lesson_notes: str | None = None) -> dict:
    prompt = build_rewrite_prompt(original_text, subject, changes, answer_key, teacher_notes, version_note, grade,
                                  language, lesson_notes)
    for attempt in range(2):
        rw = normalize(reader.parse_json(fix_latex_escapes(ask_ai([{"type": "text", "text": prompt}]))))
        if _problems(rw):
            break
    else:
        raise RewriteError("The SI did not return a usable rewritten assignment. Please try again.")
    # keep the AI's problem numbers (usually the original's) if they are unique; otherwise number 1, 2, 3...
    ids = [str(p.get("id", "")).strip().rstrip(".") for p in _problems(rw)]
    keep_ids = all(ids) and len(set(ids)) == len(ids)
    n = 0
    for sec in rw["sections"]:
        sec.setdefault("heading", "")
        sec.setdefault("directions", "")
        for p in sec["problems"]:
            n += 1
            p["id"] = ids[n - 1] if keep_ids else str(n)
            p.setdefault("hint", "")
            p["answer"] = str(p.get("answer", "") or "")
            p["original_key_answer"] = str(p.get("original_key_answer", "") or "")
            if not isinstance(p.get("check"), dict):
                p["check"] = {"kind": "none"}
            p["answer"] = p["answer"].replace("$", "").replace("\\", "")
    # graph grids: the revision keeps at least as many as the original
    grids = detect_grids(original_text)
    default = {k: grids[k] for k in ("xmin", "xmax", "ymin", "ymax")} if grids["count"] else {}
    for sec in rw["sections"]:
        for p in sec["problems"]:
            p["grid"] = _clean_grid(p.get("grid"), default)
    have = sum(p["grid"] is not None for p in _problems(rw))
    if grids["count"] and have < grids["count"]:
        for sec in rw["sections"]:                       # add grids to graphing problems the AI missed
            asks_graph = GRAPH_WORDS.search(sec.get("heading", "") + " " + sec.get("directions", ""))
            for p in sec["problems"]:
                if p["grid"] is None and (asks_graph or GRAPH_WORDS.search(p["text"])):
                    p["grid"] = _clean_grid(default, default)
                    have += 1
    rw["grids_original"], rw["grids_revised"] = grids["count"], have
    _clean_fields(rw)
    rw.setdefault("title", "Revised assignment")
    rw.setdefault("instructions", "")
    rw.setdefault("word_bank", [])
    rw.setdefault("change_notes", [])
    rw["changes"] = list(changes)
    rw["subject"] = subjects.canonical(subject)
    rw["version_note"] = version_note
    rw["used_teacher_key"] = bool(answer_key)
    rw["used_lesson_notes"] = bool(lesson_notes)
    rw["grade"] = grade
    return rw


# ---------------------------------------------------------------------------
# 2. Three independent solutions
# ---------------------------------------------------------------------------

def build_solve_prompt(rw: dict) -> str:
    w = subjects.words(rw.get("subject", "math"))
    lines = []
    if rw.get("worked_example"):
        lines.append(f"(A {w['example']} is printed on the page; it is not a {w['item']} to answer.)")
    for sec in rw["sections"]:
        if sec.get("directions"):
            lines.append(f"[{sec.get('heading', '')}] {sec['directions']}")
        for p in sec["problems"]:
            lines.append(f"{w['Item']} {p['id']}: {mt.to_plain(p['text'])}")
    body = "\n".join(lines)
    if w["item"] != "problem" or not w["algebra"]:
        code_line = ("For a question that asks what code prints or returns, give the EXACT output. For a question "
                     "that asks you to write or fix code, give one sentence saying what the code must do.\n"
                     if rw.get("subject") == "computer_science" else "")
        return f"""Answer every {w['item']} below on your own. Do not assume any answer is given.
For multiple-choice {w['items']} give ONLY the letter (for example "B"). For a {w['item']} with one short answer (a name,
date, term, value or fact) give it in a few words, with units if it has them. {code_line}For a {w['item']} that asks
for an explanation, argument, design or writing, give one sentence with the main point.

Reply with JSON only: {{"answers": [{{"id": "1", "answer": "..."}}]}}

{w['Items'].upper()}
<<<
{body}
>>>"""
    return f"""Solve every problem below on your own. Work carefully; do not assume any answer is given.
Give only the final answer for each problem, short (for example "x = 10", "3/2", "y = 2x - 6",
"(5, 0) and (0, 2)", "undefined"). For multiple-choice problems give ONLY the letter (for example "B").
For problems that ask for an explanation or a graph, give a one-sentence answer.
Do the steps in "work" first (short, plain text), check the result by substituting it back, then give "answer".
Write everything in plain text: no LaTeX, no backslashes, no dollar signs. If every number is a solution, answer
"all real numbers"; if none is, answer "no solution".

Reply with JSON only: {{"answers": [{{"id": "1", "work": "...", "answer": "..."}}]}}

PROBLEMS
<<<
{body}
>>>"""


def _id(x) -> str:
    """'Problem 13(a)', '13 a.' and '13a' are the same problem."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^\s*(problem|question|task|item)\b", "", str(x).lower()))


def read_answers(reply: str, ids: list[str]) -> dict:
    """The SI's answers by problem id, whichever way it laid out its JSON: {"answers": [...]}, {"answers": {"1": ...}},
    a bare list, or {"1": "x = 5"}."""
    raw = reader.parse_json(reply)
    body = raw.get("answers", raw) if isinstance(raw, dict) else raw
    if isinstance(body, dict) and "answer" in body and "id" in body:
        body = [body]
    pairs = []
    if isinstance(body, dict):
        pairs = [(k, v.get("answer", "") if isinstance(v, dict) else v) for k, v in body.items()]
    elif isinstance(body, list):
        pairs = [(x["id"], x.get("answer", "")) for x in body if isinstance(x, dict) and "id" in x]
    by_id = {_id(i): i for i in ids}
    return {by_id[_id(k)]: mt.to_plain(f"${v}$" if "\\" in str(v) and "$" not in str(v) else str(v)).strip()
            for k, v in pairs if _id(k) in by_id and v is not None}


def solve_three_times(rw: dict, ask_ai, n: int = N_SOLVES) -> list[dict]:
    """n independent solutions: [{problem_id: answer}, ...]. Each call starts fresh. If a reply can't be read or
    leaves out more than half the problems, that solution is asked for once more."""
    prompt = build_solve_prompt(rw)
    ids = [p["id"] for p in _problems(rw)]
    out = []
    for _ in range(n):
        ans: dict = {}
        for _try in range(2):
            got = read_answers(ask_ai([{"type": "text", "text": prompt}]), ids)
            ans = max(ans, got, key=lambda d: sum(bool(v) for v in d.values()))
            if sum(bool(v) for v in ans.values()) * 2 >= len(ids):
                break
        out.append(ans)
    return out


def _context(rw: dict, p: dict) -> str:
    """The problem as students see it. Part (b) of a word problem is read together with part (a)."""
    m = re.match(r"(\d+)\W?[a-zA-Z]\W?$", p["id"])
    if not m:
        return mt.to_plain(p["text"])
    same = [q for q in _problems(rw) if re.match(rf"{m.group(1)}\W?[a-zA-Z]\W?$", q["id"])]
    return "  ".join(mt.to_plain(q["text"]) for q in same)


def correct_answers(rw: dict) -> None:
    """Before checking: if the SI's answer to a printed equation is wrong and algebra gives exactly one solution, put
    the right answer in the key and remember what it replaced. The teacher still sees it flagged."""
    for p in _problems(rw):
        text = _context(rw, p)
        if mc.verify(p.get("check"), p["answer"], text)[0] != "fail" or not mc.printed_in(p.get("check"), text):
            continue
        right = mc.solution(p.get("check"))
        if right and mc.verify(p.get("check"), right, text)[0] == "pass":
            p["corrected_from"], p["answer"] = p["answer"], right


# ---------------------------------------------------------------------------
# 3-4. Checks and flags
# ---------------------------------------------------------------------------

def hint_gives_answer(hint: str, answer: str) -> bool:
    """True if the hint already contains the answer (e.g. the intercepts the problem asks for)."""
    h, a = mt.to_plain(hint or ""), (answer or "").strip()
    if not h.strip() or not a:
        return False
    pts = mc.points(a)
    if pts:
        hint_pts = {str(x) for x in mc.points(h)}
        return all(str(x) in hint_pts for x in pts)
    kind, val = mc._kind_of_answer(a)
    if kind == "undefined":
        return "undefined" in h.lower()
    if kind == "equation":
        for seg in re.findall(r"[a-zA-Z]\s*=\s*[^,;:]+?(?=$|[,;:]|\s(?:and|then|to)\b|\.\s)", h):
            try:
                if mc.lines_equal(mc.equation(seg), val):
                    return True
            except mc.MathParseError:
                continue
        return False
    if kind in ("expr", "assign"):
        target = next(iter(val.values())) if kind == "assign" and len(val) == 1 else val
        if kind == "assign" and len(val) != 1:
            return False
        try:
            if target.free_symbols or target in (0, 1, -1):
                return False                              # too common in hints to judge
        except AttributeError:
            return False
        for num in re.findall(r"=\s*(-?\d+(?:\.\d+)?(?:\s*/\s*\d+)?)", h):
            try:
                if mc._is_zero(mc.expr(num) - target):
                    return True
            except mc.MathParseError:
                continue
    return False


_LETTER = re.compile(r"^\s*\(?([A-Ha-h])\)?\s*[.):]?\s*$")


def mc_letter(answer: str, problem_text: str) -> str | None:
    """'B', '(b)', 'B. the US Declaration' or the text of choice B → 'B'. None if it can't tell."""
    a = (answer or "").strip()
    m = _LETTER.match(a) or re.match(r"^\s*\(?([A-Ha-h])[.)]\s+\S", a)
    if m:
        return m.group(1).upper()
    norm = lambda t: re.sub(r"[^a-z0-9]+", " ", mt.to_plain(t).lower()).strip()
    na = norm(a)
    if not na:
        return None
    opts = re.findall(r"(?:^|\s)\(?([A-H])[.)]\s+(.+?)(?=\s+\(?[A-H][.)]\s|$)", mt.to_plain(problem_text), re.S)
    hits = [L for L, t in opts if norm(t) and (norm(t) == na or norm(t) in na or na in norm(t))]
    return hits[0] if len(hits) == 1 else None


_STOP = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "by", "it", "is", "was", "were", "they",
         "he", "she", "his", "her", "their", "le", "la", "les", "el", "los", "las", "de", "du", "des", "der", "die",
         "das", "und", "et", "y"}


def _words_match(key: str, ans: str) -> bool | None:
    """Text subjects. True: one answer contains the other ("Jefferson" / "Thomas Jefferson").
    False: both are short (key 3 words or fewer, answer 5 or fewer) and share no real word ("George Washington" /
    "Benedict Arnold"). None: anything else; wording varies too much, so the teacher reads it."""
    norm = lambda t: re.findall(r"[0-9a-zà-ÿ]+", t.lower())
    k, a = norm(key), norm(ans)
    if not k or not a:
        return None
    ks, as_ = " ".join(k), " ".join(a)
    if ks == as_ or f" {ks} " in f" {as_} " or f" {as_} " in f" {ks} ":
        return True
    if len(k) <= 3 and len(a) <= 5 and not (set(k) - _STOP) & (set(a) - _STOP):
        return False
    return None


def _same_number(key: str, ans: str) -> bool:
    """True if both start with the same number ("12 m/s" and "12"); units are left for the teacher."""
    num = lambda t: re.match(r"\s*[-+]?\d+(?:\.\d+)?", t.replace(",", ""))
    k, a = num(key), num(ans)
    return bool(k and a and float(k.group()) == float(a.group()))


def check_all(rw: dict, solves: list[dict]) -> list[dict]:
    """One row per problem: id, text, answer, solves, program check, status, reasons.
    status: 'ok' (all checks agree), 'flag' (a disagreement or failed check),
            'teacher' (open-ended: the program can't check it, the teacher must)."""
    w = subjects.words(rw.get("subject", "math"))
    rows = []
    for p in _problems(rw):
        pid, key = p["id"], p["answer"]
        reasons = []
        context = _context(rw, p) if w["algebra"] else mt.to_plain(p["text"])
        prog, prog_detail = mc.verify(p.get("check"), key, context)
        # Proof: the answer satisfies the very equation printed in the problem. The SI can't overrule that.
        proven = prog == "pass" and mc.printed_in(p.get("check"), context)
        notes = []
        if prog == "fail" and w["item"] != "problem" and (p.get("check") or {}).get("kind") == "value":
            # science, engineering: check the number and leave the units ("12 m/s") to the teacher
            m = re.match(r"\s*[-+]?\d+(?:\.\d+)?", key.replace(",", ""))
            if m:
                prog, prog_detail = mc.verify(p.get("check"), m.group(), mt.to_plain(p["text"]))
        if prog == "fail":
            reasons.append("Program check failed: " + prog_detail)
        sol = [s.get(pid, "") for s in solves]
        asks_graph = bool(p.get("grid")) or bool(re.match(r"\W*(graph|sketch|plot)\b", mt.to_plain(p["text"]), re.I))
        drawn = asks_graph and (p.get("check") or {}).get("kind", "none") == "none"
        # a graph is drawn, not written: written answers can't be compared, so the teacher checks it
        key_letter = _LETTER.match(key)
        if drawn:
            agreements = [None] * len(sol)
        elif key_letter:                                  # multiple choice: compare the letters
            letters = [mc_letter(a, p["text"]) for a in sol]
            agreements = [None if L is None else L == key_letter.group(1).upper() for L in letters]
        elif not w["algebra"] or key.lower().startswith(("key points", "sample solution")):
            # words or code output: compare as text; open-ended answers are for the teacher to read
            agreements = [None if key.lower().startswith(("key points", "sample solution")) else _words_match(key, a)
                          for a in sol]
        else:
            agreements = [mc.same_answer(key, a) for a in sol]
            if w["item"] != "problem":                    # science, engineering: "12 m/s" and "12" agree
                agreements = [True if x is False and _same_number(key, a) else x for x, a in zip(agreements, sol)]
        agreements = [None if not a.strip() else x for x, a in zip(agreements, sol)]    # a blank isn't a "no"
        missing = 0 if drawn else sum(not a.strip() for a in sol)
        sname = "SI solutions" if w["item"] == "problem" else "SI answers"
        disagree = sum(x is False for x in agreements)
        agree = sum(x is True for x in agreements)
        open_ended = all(x is None for x in agreements) and prog == "n/a" and missing < len(sol)
        if not key.strip():
            reasons.append("No answer in the key")
        if p.get("corrected_from") and mc.same_answer(key, p["corrected_from"]) is not True:
            reasons.append(f"The SI wrote {p['corrected_from']}; solving it gives {key}, so MIRROR put {key} in the key")
        if missing:             # one blank is a note; a flag only if nothing else backs the answer
            (notes if proven or (agree and not disagree) else reasons).append(
                f"{missing} of {len(sol)} {sname} gave no answer")
        if disagree:
            (notes if proven else reasons).append(f"{disagree} of {len(sol)} independent {sname} disagree with the key")
        if p.get("original_key_answer") and (
                (key_letter and mc_letter(p["original_key_answer"], p["text"]) not in (None, key_letter.group(1).upper()))
                or (not key_letter and mc.same_answer(key, p["original_key_answer"]) is False)):
            reasons.append(f"Differs from YOUR answer key ({p['original_key_answer']})")
        if hint_gives_answer(p.get("hint", ""), key):
            reasons.append("The hint gives away the answer")
        status = "flag" if reasons else ("teacher" if open_ended else "ok")
        if status == "teacher":
            reasons.append("Graph: students draw the answer; please check the problem and the key" if drawn
                           else f"Open-ended: the program cannot check this {w['item']}; please read it")
        if status == "ok" and notes:
            notes = ["Algebra confirms the answer; " + "; ".join(notes)] if proven else notes
        rows.append(dict(id=pid, text=mt.to_plain(p["text"]), answer=key, solves=sol, program=prog,
                         program_detail=prog_detail, status=status, reasons=reasons + notes, agree=agree,
                         proven=proven))
    return rows


# Spanish is left out on purpose: the free Spanish dictionary is missing ordinary plurals and verb forms
# (libros, escribe, hablamos), so it would flag correct Spanish all the time.
SPELL_LANG = {"French": "fr", "German": "de", "Italian": "it", "Portuguese": "pt"}


def spelling_issues(rw: dict, original_text: str, language: str = "") -> tuple[list[str], str]:
    """Words in the revision that no dictionary knows and that weren't in the original.
    Returns (words, note). Capitalized words (names, places) are skipped."""
    if language and language not in SPELL_LANG:
        return [], f"Spell check isn't available for {language}; please proofread."
    try:
        from spellchecker import SpellChecker
    except ImportError:
        return [], "Spell check needs pyspellchecker (pip install -r requirements.txt)."
    checkers = [SpellChecker()] + ([SpellChecker(language=SPELL_LANG[language])] if language else [])
    seen = {w.lower() for w in re.findall(r"[^\W\d_]+", original_text)}
    text = " ".join([rw.get("title", ""), rw.get("instructions", "")] + rw.get("change_notes", []) +
                    [f"{w.get('term', '')} {w.get('meaning', '')}" for w in rw.get("word_bank", [])] +
                    [f"{sec.get('heading', '')} {sec.get('directions', '')} {p.get('text', '')} {p.get('hint', '')}"
                     for sec in rw.get("sections", []) for p in sec.get("problems", [])])
    words = re.findall(r"(?<![\w$\\])([a-zà-ÿ][^\W\d_]{2,})(?![\w])", " ".join(v for k, v in mt.split_math(text)
                                                                          if k == "text"))
    parts = {"multi", "non", "pre", "sub", "semi", "anti", "mid", "co", "re"}      # "multi-step"
    bad = sorted({w for w in words if w not in seen and w not in parts and all(c.unknown([w]) for c in checkers)})
    return bad[:25], ""


def check_rewrite(original_text, subject, changes, ask_ai, answer_key=None, teacher_notes=None,
                  version_note="", grade: int = 9, language: str = "", lesson_notes=None) -> dict:
    """Everything in one call: rewrite, solve three times, check. Returns dict(rewrite, checks, counts)."""
    rw = rewrite(original_text, subject, changes, ask_ai, answer_key, teacher_notes, version_note, grade, language,
                 lesson_notes)
    rw["spelling"], rw["spelling_note"] = spelling_issues(rw, original_text, language)
    if subjects.words(rw["subject"])["algebra"]:
        correct_answers(rw)
    solves = solve_three_times(rw, ask_ai)
    checks = check_all(rw, solves)
    counts = {k: sum(c["status"] == k for c in checks) for k in ("ok", "flag", "teacher")}
    return dict(rewrite=rw, checks=checks, counts=counts, model=reader.LAST_MODEL)


# ---------------------------------------------------------------------------
# 5. Word file and log
# ---------------------------------------------------------------------------

_GRID_CACHE: dict = {}


def grid_png(g: dict) -> bytes:
    """A blank coordinate grid like the original worksheet's (light squares, axes, labels every 2)."""
    key = tuple(sorted(g.items()))
    if key in _GRID_CACHE:
        return _GRID_CACHE[key]
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x0, x1, y0, y1 = g["xmin"], g["xmax"], g["ymin"], g["ymax"]
    fig, ax = plt.subplots(figsize=(2.3, 2.3 * (y1 - y0) / max(1, x1 - x0)), dpi=200)
    for x in range(x0, x1 + 1):
        ax.axvline(x, color="#C8C8C8", lw=0.5, zorder=0)
    for y in range(y0, y1 + 1):
        ax.axhline(y, color="#C8C8C8", lw=0.5, zorder=0)
    ax.spines["left"].set_position(("data", 0) if x0 <= 0 <= x1 else ("data", x0))
    ax.spines["bottom"].set_position(("data", 0) if y0 <= 0 <= y1 else ("data", y0))
    step = 1 if x1 - x0 <= 8 else 2 if x1 - x0 <= 16 else 5
    ax.set_xticks([v for v in range(x0, x1 + 1) if v % step == 0 and v != 0])
    ax.set_yticks([v for v in range(y0, y1 + 1) if v % step == 0 and v != 0])
    ax.tick_params(labelsize=5, length=0, pad=1)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    for name in ("top", "right"):
        ax.spines[name].set_visible(False)
    for name in ("left", "bottom"):
        ax.spines[name].set_linewidth(0.9)
        ax.spines[name].set_zorder(3)
    ax.text(x1, 0, " x", fontsize=6, va="center", ha="left", style="italic")
    ax.text(0, y1, "y", fontsize=6, va="bottom", ha="center", style="italic")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", pad_inches=0.04)
    plt.close(fig)
    _GRID_CACHE[key] = buf.getvalue()
    return _GRID_CACHE[key]


def build_docx(rw: dict, checks: list[dict], version_label: str = "", title: str = "") -> bytes:
    """title: the rewrite's full name, printed on the teacher's page only; students see the assignment's own title."""
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    sec0 = doc.sections[0]
    sec0.page_width, sec0.page_height = Inches(8.5), Inches(11)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec0, side, Inches(0.8))
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(12)
    st.paragraph_format.space_after = Pt(4)

    def rich(par, text, **kw):
        return mt.add_rich_text(par, text, **kw)

    def problem_block(container, p, with_space=True):
        para = container.add_paragraph()
        para.add_run(f"{p['id']}.  ").bold = True
        rich(para, p["text"])
        if p.get("hint"):
            rich(container.add_paragraph(), "Hint: " + p["hint"], size=Pt(10.5), italic=True)
        if p.get("grid"):
            container.add_paragraph().add_run().add_picture(io.BytesIO(grid_png(p["grid"])), width=Inches(2.3))
        elif with_space:
            container.add_paragraph()

    def short(p):
        return not p.get("hint") and not p.get("grid") and len(mt.to_plain(p["text"])) <= 45

    doc.add_heading(rw["title"], level=1)
    doc.add_paragraph("Name ______________________________    Date ______________")
    if version_label:
        sec0.footer.paragraphs[0].text = f"Form {version_label}"
    if rw.get("instructions"):
        rich(doc.add_paragraph(), rw["instructions"])
    if rw.get("word_bank"):
        doc.add_heading("Word bank", level=3)
        t = doc.add_table(rows=1, cols=2)
        t.style = "Light Grid Accent 1"
        t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Term", "Meaning"
        for w in rw["word_bank"]:
            r = t.add_row().cells
            rich(r[0].paragraphs[0], str(w.get("term", "")))
            rich(r[1].paragraphs[0], str(w.get("meaning", "")))
    w = subjects.words(rw.get("subject", "math"))
    we = rw.get("worked_example")
    if we:
        doc.add_heading(w["Example"], level=3)
        rich(doc.add_paragraph(), str(we.get("problem", "")))
        if not w["model_answer"]:
            for step in we.get("steps", []):
                rich(doc.add_paragraph(style="List Number"), str(step))
            rich(doc.add_paragraph(), f"Answer: {we.get('answer', '')}")
        else:                                            # the model answer first, then what makes it strong
            rich(doc.add_paragraph(), str(we.get("answer", "")))
            if we.get("steps"):
                doc.add_paragraph("What makes this answer strong:")
                for step in we["steps"]:
                    rich(doc.add_paragraph(style="List Bullet"), str(step))
    for sec in rw["sections"]:
        if sec.get("heading"):
            doc.add_heading(sec["heading"], level=2)
        if sec.get("directions"):
            rich(doc.add_paragraph(), sec["directions"], italic=True)
        probs = sec["problems"]
        if any(p.get("grid") for p in probs) or all(short(p) for p in probs):
            # two problems per row, like the original worksheet
            table = doc.add_table(rows=(len(probs) + 1) // 2, cols=2)
            for i, p in enumerate(probs):
                cell = table.cell(i // 2, i % 2)
                cell.width = Inches(3.45)
                cell.paragraphs[0].text = ""
                first = cell.paragraphs[0]
                first.add_run(f"{p['id']}.  ").bold = True
                rich(first, p["text"])
                if p.get("hint"):
                    rich(cell.add_paragraph(), "Hint: " + p["hint"], size=Pt(10.5), italic=True)
                if p.get("grid"):
                    cell.add_paragraph().add_run().add_picture(io.BytesIO(grid_png(p["grid"])), width=Inches(2.3))
                else:
                    cell.add_paragraph()
                    cell.add_paragraph()
            doc.add_paragraph()
        else:
            for p in probs:
                problem_block(doc, p)

    # teacher copy
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_heading("Answer key (teacher copy)" + (f" — Form {version_label}" if version_label else ""), level=1)
    if title:
        doc.add_paragraph().add_run(title).bold = True
    t = doc.add_table(rows=1, cols=3)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ("#", "Answer", "Checks")):
        c.text = h
    status_words = {"ok": "Agreed: 3 SI solutions + program" if w["algebra"] else "Agreed: 3 SI answers",
                    "flag": "FLAGGED",
                    "teacher": "Open-ended: teacher checks"}
    for c in checks:
        r = t.add_row().cells
        r[0].text = c["id"]
        rich(r[1].paragraphs[0], mt.answer_latex(c["answer"]))
        word = status_words[c["status"]]
        if c["status"] == "ok" and w["algebra"] and (c["agree"] < len(c["solves"]) or c["program"] != "pass"):
            word = f"Agreed: {c['agree']} of {len(c['solves'])} SI solutions" + (
                " + program" if c["program"] == "pass" else "")
        r[2].text = word + ("" if c["program"] == "n/a" or c["status"] != "ok" else f" ({c['program_detail']})")
        if c["status"] == "flag":
            r[2].text += ": " + "; ".join(c["reasons"])
            for run in r[2].paragraphs[0].runs:
                run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
    for row in t.rows:
        for cell, wdt in zip(row.cells, (Inches(0.45), Inches(2.6), Inches(3.85))):
            cell.width = wdt
    doc.add_heading("What changed", level=2)
    for n in rw.get("change_notes", []) or rw.get("changes", []):
        rich(doc.add_paragraph(style="List Bullet"), str(n))
    if rw.get("spelling"):
        doc.add_paragraph("Possible spelling errors to check: " + ", ".join(rw["spelling"]))
    if rw.get("grids_original"):
        doc.add_paragraph(f"Graph grids: {rw['grids_original']} in the original, {rw.get('grids_revised', 0)} in "
                          f"this version.")
    doc.add_paragraph(
        (f"Every {w['item']} was answered three times by SI without the key and, where possible, checked with "
         "algebra by the program. " if w["algebra"] else
         f"Every {w['item']} was answered three times by SI without the key; multiple-choice and short answers "
         f"were compared with the key, and open-ended {w['items']} are for the teacher to read. ")
        + "This reduces errors but cannot guarantee there are none. "
        + ("The teacher's own answer key was used. " if rw.get("used_teacher_key") else
           "The answer key was written by SI. "))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def rewrite_title(assignment: str, number: int = 1, version_label: str = "") -> str:
    """'Unit 3 HW - Rewrite 2 - Blue version': which assignment it came from, which try it is, and which version."""
    return f"{assignment} - Rewrite {number}" + (f" - {version_label} version" if version_label else "")


def file_name(title: str) -> str:
    """The title as a Word file name. Characters that computers don't allow in file names are left out."""
    t = re.sub(r"[\\/|]+", "-", re.sub(r'[:*?"<>\x00-\x1f]+', "", title))
    return re.sub(r"\s+", " ", t).strip(" .-")[-150:].strip(" .-") + ".docx"


def who_gets_docx(assignment: str, versions: list[dict], seating: str) -> bytes:
    """The teacher's list: which version goes to which desk. versions: [{color, paper, students: [(desk, name)]}]."""
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(12)
    doc.add_heading("Who gets which version", level=1)
    doc.add_paragraph().add_run(assignment).bold = True
    doc.add_paragraph(f"Teacher copy: please don't hand this page out. Seats: {seating}.")
    for v in versions:
        doc.add_heading(f"{v['color']} version ({len(v['students'])} students)", level=2)
        doc.add_paragraph("Give them: " + v["paper"])
        t = doc.add_table(rows=1, cols=2)
        t.style = "Light Grid Accent 1"
        t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Desk", "Student (synthetic)"
        for desk, name in v["students"]:
            c = t.add_row().cells
            c[0].text, c[1].text = str(desk), name
    doc.add_paragraph()
    doc.add_paragraph("These are MIRROR's made-up students, not a real class list. Grouping by predicted success is a form "
                      "of ability grouping: keep the same learning goal in every version, and decide for yourself who "
                      "gets which one.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def bundle(files: list[tuple[str, bytes]]) -> bytes:
    """One .zip with every file."""
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


def log_download(assignment: str, result: dict, version: str = "", confirmed: bool = True) -> None:
    c = result["counts"]
    row = dict(date=dt.datetime.now().isoformat(timespec="seconds"), assignment=assignment, version=version,
               subject=result["rewrite"].get("subject", ""), changes=" | ".join(result["rewrite"]["changes"]),
               problems=sum(c.values()), flagged=c["flag"], teacher_checks=c["teacher"],
               teacher_confirmed="yes" if confirmed else "no", model=result.get("model", ""))
    new = not LOG_FILE.exists()
    with open(LOG_FILE, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)


def to_text(rw: dict) -> str:
    """Plain text of the student copy (shown in the app, and used if this version is rewritten again)."""
    out = [rw["title"], rw.get("instructions", "")]
    for w in rw.get("word_bank", []):
        out.append(f"{w.get('term', '')}: {w.get('meaning', '')}")
    if rw.get("worked_example"):
        we = rw["worked_example"]
        label = subjects.words(rw.get("subject", "math"))["Example"]
        out += [f"{label}: " + str(we.get("problem", "")), str(we.get("answer", ""))] + \
               [str(s) for s in we.get("steps", [])]
    for sec in rw["sections"]:
        out += [sec.get("heading", ""), sec.get("directions", "")]
        for p in sec["problems"]:
            out.append(f"{p['id']}. {p['text']}" + (f"  (Hint: {p['hint']})" if p.get("hint") else "")
                       + (f"  [grid x {p['grid']['xmin']} to {p['grid']['xmax']}, y {p['grid']['ymin']} to "
                          f"{p['grid']['ymax']}]" if p.get("grid") else ""))
    return "\n".join(x for x in out if x)


if __name__ == "__main__":
    print(json.dumps({"check_kinds": mc.CHECK_KINDS, "solves": N_SOLVES}))
