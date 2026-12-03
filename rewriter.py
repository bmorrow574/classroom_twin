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

import math_check as mc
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

def build_rewrite_prompt(original_text: str, subject: str, changes: list[str], answer_key: str | None = None,
                         teacher_notes: list[str] | None = None, version_note: str = "") -> str:
    pk = subjects.pack(subject)
    kinds = ", ".join(mc.CHECK_KINDS)
    change_list = "\n".join(f"- {c}" for c in changes) or "- (no changes: keep the assignment as it is)"
    key_part = (f"\nTEACHER'S ANSWER KEY FOR THE ORIGINAL (trust it; for every problem you keep, copy its answer "
                f"into \"original_key_answer\"):\n<<<\n{answer_key}\n>>>\n" if answer_key else "")
    notes_part = ("\nTHIS TEACHER'S PREFERENCES (from their past choices; follow them unless they conflict with "
                  "the changes):\n" + "\n".join(f"- {n}" for n in teacher_notes[-8:]) + "\n") if teacher_notes else ""
    version_part = (f"\nVERSION: {version_note}\nAll versions of this assignment must LOOK ALIKE: same title, "
                    f"same sections, same number of problems where possible, no labels like 'easy' or "
                    f"'support'.\n" if version_note else "")
    return f"""You are helping a {pk['label']} teacher revise a student assignment.
Make ONLY the changes listed below. Keep the same topic, the same learning goal, and the same skills.
Keep problems that the changes don't affect. Write for the same grade level.

CHANGES THE TEACHER CHOSE
{change_list}

How to carry out common changes:
- Scaffolding: add a short hint under harder problems, or break a problem into labeled parts (a), (b).
- Worked example: add one fully solved example (each step shown) before the first problem it applies to.
- Immediate feedback: add a short "Check yourself" line (e.g. substitute your answer back in). Do not print answers on the student page.
- Answer key at the end: the answer key you return will be printed on a separate teacher page.
- Misconception problem: add one "find the mistake" problem showing that exact mistake.
- Easier/harder: change the numbers or the number of steps, not the topic.
- Simplify wording / define terms: shorter sentences; add a word bank of the technical terms.
- Lower the math load: give the formula or a worked calculation so the math is not the obstacle.
{version_part}{notes_part}{key_part}
FOR EVERY PROBLEM give "answer" (the correct final answer, short) and a "check" the program can verify with algebra.
Check kinds: {kinds}.
  solve:        {{"kind": "solve", "equations": ["3(x - 2) = 2x + 4"]}}   (answer like "x = 10")
  same_line:    {{"kind": "same_line", "equation": "4x - 2y = 12"}}      (answer is the rewritten equation)
  slope:        {{"kind": "slope", "points": [[-4, -1], [2, 8]]}}        (answer like "3/2" or "undefined")
  line_through: {{"kind": "line_through", "points": [[2, 5]], "slope": "-3"}}  (answer like "y = -3x + 11")
  intercepts:   {{"kind": "intercepts", "equation": "2x + 5y = 10"}}     (answer like "(5, 0) and (0, 2)")
  equivalent:   {{"kind": "equivalent", "expression": "3(x + 2) - x"}}   (answer like "2x + 6")
  value:        {{"kind": "value", "expression": "8 + 4*3"}}             (answer like "20")
  none:         {{"kind": "none"}} for open-ended, graphing, or explanation problems.
The numbers in a check must be the numbers printed in that problem.

Reply with JSON only:
{{"title": "...",
 "instructions": "...",
 "word_bank": [{{"term": "...", "meaning": "..."}}],
 "worked_example": {{"problem": "...", "steps": ["...", "..."], "answer": "..."}} or null,
 "sections": [{{"heading": "...", "directions": "...",
               "problems": [{{"id": "1", "text": "...", "hint": "", "answer": "...",
                             "original_key_answer": "", "check": {{"kind": "..."}}}}]}}],
 "change_notes": ["one line per change: what you did"]}}

ORIGINAL ASSIGNMENT
<<<
{original_text}
>>>"""


def _problems(rw: dict) -> list[dict]:
    return [p for sec in rw.get("sections", []) for p in sec.get("problems", [])]


def rewrite(original_text: str, subject: str, changes: list[str], ask_ai, answer_key: str | None = None,
            teacher_notes: list[str] | None = None, version_note: str = "") -> dict:
    prompt = build_rewrite_prompt(original_text, subject, changes, answer_key, teacher_notes, version_note)
    for attempt in range(2):
        rw = reader.parse_json(ask_ai([{"type": "text", "text": prompt}]))
        if _problems(rw):
            break
    else:
        raise RewriteError("The AI did not return a usable rewritten assignment. Please try again.")
    # give every problem a unique id, in order
    n = 0
    for sec in rw["sections"]:
        sec.setdefault("heading", "")
        sec.setdefault("directions", "")
        for p in sec["problems"]:
            n += 1
            p["id"] = str(n)
            p.setdefault("hint", "")
            p["answer"] = str(p.get("answer", "") or "")
            p["original_key_answer"] = str(p.get("original_key_answer", "") or "")
            if not isinstance(p.get("check"), dict):
                p["check"] = {"kind": "none"}
    rw.setdefault("title", "Revised assignment")
    rw.setdefault("instructions", "")
    rw.setdefault("word_bank", [])
    rw.setdefault("change_notes", [])
    rw["changes"] = list(changes)
    rw["subject"] = subjects.canonical(subject)
    rw["version_note"] = version_note
    rw["used_teacher_key"] = bool(answer_key)
    return rw


# ---------------------------------------------------------------------------
# 2. Three independent solutions
# ---------------------------------------------------------------------------

def build_solve_prompt(rw: dict) -> str:
    lines = []
    if rw.get("worked_example"):
        lines.append("(A worked example is printed on the page; it is not a problem to solve.)")
    for sec in rw["sections"]:
        if sec.get("directions"):
            lines.append(f"[{sec.get('heading', '')}] {sec['directions']}")
        for p in sec["problems"]:
            lines.append(f"Problem {p['id']}: {p['text']}")
    body = "\n".join(lines)
    return f"""Solve every problem below on your own. Work carefully; do not assume any answer is given.
Give only the final answer for each problem, short (for example "x = 10", "3/2", "y = 2x - 6",
"(5, 0) and (0, 2)", "undefined"). For problems that ask for an explanation or a graph, give a one-sentence answer.

Reply with JSON only: {{"answers": [{{"id": "1", "answer": "..."}}]}}

PROBLEMS
<<<
{body}
>>>"""


def solve_three_times(rw: dict, ask_ai, n: int = N_SOLVES) -> list[dict]:
    """n independent solutions: [{problem_id: answer}, ...]. Each call starts fresh."""
    prompt = build_solve_prompt(rw)
    out = []
    for _ in range(n):
        reply = reader.parse_json(ask_ai([{"type": "text", "text": prompt}]))
        ans = {}
        for item in reply.get("answers", []) if isinstance(reply, dict) else []:
            if isinstance(item, dict) and "id" in item:
                ans[str(item["id"]).strip().rstrip(".")] = str(item.get("answer", ""))
        out.append(ans)
    return out


# ---------------------------------------------------------------------------
# 3-4. Checks and flags
# ---------------------------------------------------------------------------

def check_all(rw: dict, solves: list[dict]) -> list[dict]:
    """One row per problem: id, text, answer, solves, program check, status, reasons.
    status: 'ok' (all checks agree), 'flag' (a disagreement or failed check),
            'teacher' (open-ended: the program can't check it, the teacher must)."""
    rows = []
    for p in _problems(rw):
        pid, key = p["id"], p["answer"]
        reasons = []
        prog, prog_detail = mc.verify(p.get("check"), key, p["text"])
        if prog == "fail":
            reasons.append("Program check failed: " + prog_detail)
        sol = [s.get(pid, "") for s in solves]
        agreements = [mc.same_answer(key, a) for a in sol]
        missing = sum(not a.strip() for a in sol)
        disagree = sum(x is False for x in agreements)
        open_ended = all(x is None for x in agreements) and prog == "n/a"
        if not key.strip():
            reasons.append("No answer in the key")
        if missing:
            reasons.append(f"{missing} of {len(sol)} AI solutions gave no answer")
        if disagree:
            reasons.append(f"{disagree} of {len(sol)} independent AI solutions disagree with the key")
        if p.get("original_key_answer") and mc.same_answer(key, p["original_key_answer"]) is False:
            reasons.append(f"Differs from YOUR answer key ({p['original_key_answer']})")
        status = "flag" if reasons else ("teacher" if open_ended else "ok")
        if status == "teacher":
            reasons.append("Open-ended: the program cannot check this; please read it")
        rows.append(dict(id=pid, text=p["text"], answer=key, solves=sol, program=prog,
                         program_detail=prog_detail, status=status, reasons=reasons))
    return rows


def check_rewrite(original_text, subject, changes, ask_ai, answer_key=None, teacher_notes=None,
                  version_note="") -> dict:
    """Everything in one call: rewrite, solve three times, check. Returns dict(rewrite, checks, counts)."""
    rw = rewrite(original_text, subject, changes, ask_ai, answer_key, teacher_notes, version_note)
    solves = solve_three_times(rw, ask_ai)
    checks = check_all(rw, solves)
    counts = {k: sum(c["status"] == k for c in checks) for k in ("ok", "flag", "teacher")}
    return dict(rewrite=rw, checks=checks, counts=counts, model=reader.LAST_MODEL)


# ---------------------------------------------------------------------------
# 5. Word file and log
# ---------------------------------------------------------------------------

def build_docx(rw: dict, checks: list[dict], version_label: str = "") -> bytes:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(12)

    doc.add_heading(rw["title"], level=1)
    doc.add_paragraph("Name ______________________________    Date ______________")
    if version_label:
        doc.sections[0].footer.paragraphs[0].text = f"Form {version_label}"
    if rw.get("instructions"):
        doc.add_paragraph(rw["instructions"])
    if rw.get("word_bank"):
        doc.add_heading("Word bank", level=3)
        t = doc.add_table(rows=1, cols=2)
        t.style = "Light Grid Accent 1"
        t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Term", "Meaning"
        for w in rw["word_bank"]:
            r = t.add_row().cells
            r[0].text, r[1].text = str(w.get("term", "")), str(w.get("meaning", ""))
    we = rw.get("worked_example")
    if we:
        doc.add_heading("Worked example", level=3)
        doc.add_paragraph(str(we.get("problem", "")))
        for i, step in enumerate(we.get("steps", []), 1):
            doc.add_paragraph(str(step), style="List Number")
        doc.add_paragraph(f"Answer: {we.get('answer', '')}")
    for sec in rw["sections"]:
        if sec.get("heading"):
            doc.add_heading(sec["heading"], level=2)
        if sec.get("directions"):
            doc.add_paragraph(sec["directions"]).runs[0].italic = True
        for p in sec["problems"]:
            para = doc.add_paragraph()
            para.add_run(f"{p['id']}.  ").bold = True
            para.add_run(p["text"])
            if p.get("hint"):
                h = doc.add_paragraph()
                r = h.add_run(f"Hint: {p['hint']}")
                r.italic = True
                r.font.size = Pt(10.5)
            doc.add_paragraph("\n")

    # teacher copy
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_heading("Answer key (teacher copy)" + (f" — Form {version_label}" if version_label else ""), level=1)
    t = doc.add_table(rows=1, cols=3)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ("#", "Answer", "Checks")):
        c.text = h
    status_words = {"ok": "Agreed: 3 AI solutions + program", "flag": "FLAGGED",
                    "teacher": "Open-ended: teacher checks"}
    for c in checks:
        r = t.add_row().cells
        r[0].text, r[1].text = c["id"], c["answer"]
        r[2].text = status_words[c["status"]] + ("" if c["program"] == "n/a" or c["status"] != "ok"
                                                 else f" ({c['program_detail']})")
        if c["status"] == "flag":
            r[2].text += ": " + "; ".join(c["reasons"])
            for run in r[2].paragraphs[0].runs:
                run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
    for row in t.rows:
        for cell, wdt in zip(row.cells, (Inches(0.45), Inches(2.6), Inches(3.45))):
            cell.width = wdt
    doc.add_heading("What changed", level=2)
    for n in rw.get("change_notes", []) or rw.get("changes", []):
        doc.add_paragraph(str(n), style="List Bullet")
    doc.add_paragraph(
        "Every problem was solved three times by AI without the key and, where possible, checked with "
        "algebra by the program. This reduces errors but cannot guarantee there are none. "
        + ("The teacher's own answer key was used. " if rw.get("used_teacher_key") else
           "The answer key was written by AI. "))
    buf = io.BytesIO()
    doc.save(buf)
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
        out += ["Worked example: " + str(we.get("problem", ""))] + [str(s) for s in we.get("steps", [])]
    for sec in rw["sections"]:
        out += [sec.get("heading", ""), sec.get("directions", "")]
        for p in sec["problems"]:
            out.append(f"{p['id']}. {p['text']}" + (f"  (Hint: {p['hint']})" if p.get("hint") else ""))
    return "\n".join(x for x in out if x)


if __name__ == "__main__":
    print(json.dumps({"check_kinds": mc.CHECK_KINDS, "solves": N_SOLVES}))
