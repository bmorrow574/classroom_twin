"""
subjects.py — Subject packs: one small settings file per subject in subject_packs/.

To add a subject, copy any file in subject_packs/ (for example science.json),
change "key", "label", "score_from" and the difficulty rubric, and restart the app.
No code changes are needed.

Each pack says:
  key                the short name used inside the program (e.g. "engineering")
  label              the name teachers see
  score_from         how to build the student's starting level from the synthetic
                     test scores (math, reading, science, writing). Weights add to 1.
                     For every subject except math and science this is an
                     ASSUMPTION — synthetic students have no engineering or CS score.
  skill_layer        true only for math (Algebra 1): skill-by-skill knowledge and
                     misconceptions from calibration.py. Other subjects use the
                     general layer only (difficulty, steps, reading load, technical
                     vocabulary, math demand, supports).
  math_is_the_subject  true for math: the task's math load is its difficulty.
  math_notation      false for subjects written in plain text (no $...$ math in rewrites)
  languages          world language only: the languages a teacher can pick
  difficulty_rubric  what difficulty 1-5 means in this subject (the AI uses this)
  vocab_examples     examples of technical vocabulary (helps the AI rate it)
  item_word          what one task is called on screen and in prompts ("problem", "question", "task")
  example_word       what a solved example is called ("worked example" or "model answer")
  example_layout     "steps" (the example's steps, then its answer) or "model_answer" (the answer, then what
                     makes it strong) in the Word file
  algebra_checks     true: answers are also checked with algebra by the program (math, science, engineering);
                     false: the SI's three answers are compared with the key as text (code output, words)
  check_message      what the app says while it checks a rewrite
  scaffold_label     how the "add scaffolding" suggestion is worded
  rewrite_guide      how the SI should carry out common changes in this subject (one rule per line)
  answer_guide       how each kind of item is written in the answer key
Missing fields get defaults (from math_notation), so a new subject file still works.
"""

from __future__ import annotations

import json
from pathlib import Path

PACK_DIR = Path(__file__).with_name("subject_packs")
ALIASES = {"reading": "english", "writing": "english"}   # subjects used before version 3
SCORE_FIELDS = ("math", "reading", "science", "writing")


def _load() -> dict[str, dict]:
    packs = {}
    for p in sorted(PACK_DIR.glob("*.json")):
        d = json.loads(p.read_text())
        problems = []
        if not d.get("key"):
            problems.append("missing 'key'")
        sf = d.get("score_from", {})
        if not sf or any(k not in SCORE_FIELDS for k in sf) or abs(sum(sf.values()) - 1) > 0.01:
            problems.append(f"score_from must use {SCORE_FIELDS} and add up to 1")
        if sorted(d.get("difficulty_rubric", {})) != ["1", "2", "3", "4", "5"]:
            problems.append("difficulty_rubric needs levels 1-5")
        if problems:
            raise ValueError(f"Subject pack {p.name}: " + "; ".join(problems))
        d.setdefault("skill_layer", False)
        d.setdefault("math_is_the_subject", False)
        d.setdefault("vocab_examples", "")
        d.setdefault("math_notation", True)          # false: plain text, no $...$ math (history, English, languages)
        d.setdefault("languages", [])
        mathy = bool(d["math_notation"])
        d.setdefault("item_word", "problem" if mathy else "question")
        d.setdefault("example_word", "worked example" if mathy else "model answer")
        d.setdefault("example_layout", "steps" if mathy else "model_answer")
        d.setdefault("algebra_checks", mathy)
        d.setdefault("check_message", f"answering every {d['item_word']} three times and comparing with the key")
        d.setdefault("scaffold_label", f"Add scaffolding (hints; break {d['item_word']}s into smaller parts)")
        d.setdefault("rewrite_guide", [
            f"Scaffolding: add a short hint, or break a {d['item_word']} into labeled parts (a), (b).",
            f"{d['example_word'].capitalize()}: add one for a SIMILAR {d['item_word']}, never one of the "
            f"assignment's own.",
            "Immediate feedback: add a short \"Check yourself\" line. Do not print answers on the student page.",
            "Answer key at the end: the answer key you return is printed on a separate teacher page.",
            "Easier/harder: change the amount of support or the number of steps, not the topic.",
            "Simplify wording / define terms: shorter sentences; add a word bank.",
            "Hints must NEVER contain the answer."])
        d.setdefault("answer_guide", ["multiple choice: ONLY the letter", "one right answer: that answer, short",
                                      "open-ended: start with \"Key points:\" and list what a strong answer includes"])
        packs[d["key"]] = d
    if "math" not in packs:
        raise ValueError("subject_packs/math.json is missing.")
    return {"math": packs.pop("math"), **packs}          # Algebra 1 first (the default)


PACKS = _load()
SUBJECTS = tuple(PACKS)


def canonical(subject: str) -> str:
    return ALIASES.get(subject, subject)


def pack(subject: str) -> dict:
    return PACKS[canonical(subject)]


def label(subject: str) -> str:
    return pack(subject)["label"]


def words(subject: str) -> dict:
    """The words the app and the SI use for this subject's tasks, e.g. problem/problems or question/questions."""
    pk = pack(subject)
    item, ex = pk["item_word"], pk["example_word"]
    return dict(item=item, items=item + "s", Item=item.capitalize(), Items=item.capitalize() + "s",
                example=ex, Example=ex[0].upper() + ex[1:], is_math=bool(pk["math_notation"]),
                algebra=bool(pk["algebra_checks"]), check_message=pk["check_message"],
                model_answer=pk["example_layout"] == "model_answer", scaffold_label=pk["scaffold_label"])


THETA_FROM = {"math": lambda s: s.theta_math, "reading": lambda s: s.theta_reading,
              "writing": lambda s: s.theta_reading,
              "science": lambda s: (s.theta_math + s.theta_reading) / 2}
# Only math and reading levels are generated (NAEP gives the group gaps for those two).
# Science counts as the average of math and reading; writing counts as reading. [SETTING]


def subject_theta(student, subject: str) -> float:
    """The student's level for this subject in SD units, using the pack's score_from weights."""
    sf = pack(subject)["score_from"]
    return sum(THETA_FROM[k](student) * w for k, w in sf.items())


def subject_percentile(student, subject: str) -> int:
    from students import percentile
    return percentile(subject_theta(student, subject))


def subject_score(scores, subject: str) -> float:
    """The student's starting level for this subject, on the 0-100 scale."""
    sf = pack(subject)["score_from"]
    return round(sum(getattr(scores, k) * w for k, w in sf.items()), 1)
