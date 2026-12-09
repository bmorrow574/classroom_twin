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
  item_word          what one task is called on screen and in prompts: "problem" (default for subjects
                     with math notation) or "question" (default for plain-text subjects)
  example_word       what a solved example is called: "worked example" (default with math notation) or
                     "model answer" (default for plain-text subjects)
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
        d.setdefault("item_word", "problem" if d["math_notation"] else "question")
        d.setdefault("example_word", "worked example" if d["math_notation"] else "model answer")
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
                example=ex, Example=ex[0].upper() + ex[1:], is_math=bool(pk["math_notation"]))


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
