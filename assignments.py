"""
assignments.py — Describe an assignment and predict, for each synthetic
student and for the whole class:

  1. predicted % correct     — can be checked against real public test data (validate.py)
  2. chance of completing it
  3. expected learning gain  — with a low-high range, because it rests on assumptions

The model is RULE-BASED and explainable: every prediction lists its reasons.
All weights live in calibration.py.

Race and gender are never inputs. They are used only in equity_report().

Version 3: any subject (subject packs in subject_packs/), two general settings —
technical vocabulary (vocab_load) and math demand (math_demand) — and gain peaks
at about 80% correct (Rosenshine, 2012) instead of 70%.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import pandas as pd

import calibration as cal
import subjects
from students import Student
from subjects import SUBJECTS
FEEDBACK = ("none", "end", "immediate")
ITEM_TYPES = ("open", "mc")


@dataclass
class Assignment:
    name: str
    subject: str = "math"                 # a subject pack key (subjects.SUBJECTS)
    skills: list[str] = field(default_factory=list)          # from calibration.SKILLS (math only)
    difficulty: int = 3                   # 1-5, see DIFFICULTY_RUBRIC in reader.py
    reading_load: int = 2                 # 1 (little text) - 5 (text heavy)
    steps: int = 2                        # 1 (one step) - 5 (long multi-step)
    scaffolded: bool = False              # hints, chunked steps
    worked_examples: bool = False
    feedback: str = "none"                # none | end | immediate
    group_work: bool = False
    homework: bool = False
    requires_internet: bool = False
    targets_misconceptions: list[str] = field(default_factory=list)
    item_type: str = "open"               # "mc" adds a guessing floor
    vocab_load: int = 1                   # 1 (everyday words) - 5 (dense technical vocabulary)
    math_demand: int = 1                  # non-math subjects: 1 (no math) - 5 (heavy math). Ignored for math.

    def __post_init__(self):
        problems = []
        self.subject = subjects.canonical(self.subject)
        if self.subject not in SUBJECTS:
            problems.append(f"subject must be one of {SUBJECTS}")
        elif not subjects.pack(self.subject)["skill_layer"] and (self.skills or self.targets_misconceptions):
            problems.append("skills and misconceptions are only used for math (Algebra 1)")
        bad = [s for s in self.skills if s not in cal.SKILLS]
        if bad:
            problems.append(f"unknown skills {bad}; allowed: {list(cal.SKILLS)}")
        bad = [m for m in self.targets_misconceptions if m not in cal.MISCONCEPTIONS]
        if bad:
            problems.append(f"unknown misconceptions {bad}")
        for name in ("difficulty", "reading_load", "steps", "vocab_load", "math_demand"):
            if not 1 <= int(getattr(self, name)) <= 5:
                problems.append(f"{name} must be 1-5")
        if self.feedback not in FEEDBACK:
            problems.append(f"feedback must be one of {FEEDBACK}")
        if self.item_type not in ITEM_TYPES:
            problems.append(f"item_type must be one of {ITEM_TYPES}")
        if problems:
            raise ValueError(f"Assignment '{self.name}': " + "; ".join(problems))

    # saving / loading (used by reader.py and main.py)
    def to_json(self, path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def from_json(cls, path) -> "Assignment":
        data = json.loads(Path(path).read_text())
        allowed = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in allowed})


@dataclass
class Prediction:
    student_id: str
    pct_correct: float
    completion: float
    expected_gain: float
    factors: list[str]


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def _logit(p: float) -> float:
    p = min(0.98, max(0.02, p))
    return math.log(p / (1 - p))


def predict_student(s: Student, a: Assignment, w: dict = cal.MODEL_WEIGHTS,
                    use_traits: bool = True) -> Prediction:
    """use_traits=False is the BASELINE model: subject score only, no knowledge,
    misconceptions, or learner traits. validate.py compares the two."""
    t, factors = s.traits, []
    weak_reader = s.ses.english_language_learner or s.scores.reading < 65
    is_math = subjects.pack(a.subject)["math_is_the_subject"]
    math_load = a.difficulty if is_math else a.math_demand      # how much math the task asks for
    math_share = 1.0 if is_math else (a.math_demand - 1) / 4     # 0 = no math, 1 = all math

    # ---------- 1. chance of answering correctly ----------
    if use_traits and a.skills:
        mastery = sum(s.knowledge[k] for k in a.skills) / len(a.skills)
        ability = _logit(mastery)
    else:
        score = subjects.subject_score(s.scores, a.subject)
        ability = (score - 72) / 12 * 1.2
        mastery = _sigmoid(ability)
    task = (a.difficulty - 3.5) * w["difficulty_step"]   # level 3 ≈ 60% for an average student
    gap = ability - task
    adj = 0.0

    if use_traits:
        if math_load >= 3 and t.math_anxiety > 3:
            adj -= w["anxiety_on_hard_tasks"] * (t.math_anxiety - 3) / 2
            factors.append("Math anxiety on a demanding task" if is_math
                           else "Math anxiety on a math-heavy task")
        adj += w["self_efficacy"] * (t.self_efficacy - 3) / 2 * math_share
        held = [m for m in s.misconceptions if cal.MISCONCEPTIONS[m][0] in a.skills]
        if held:
            adj -= w["misconception_hit"] * len(held)
            factors.append("Holds misconception: " + ", ".join(cal.MISCONCEPTIONS[m][1] for m in held))
        if a.worked_examples and mastery < 0.5:
            adj += w["worked_examples_low"]
            factors.append("Worked examples support an unlearned skill")
        if a.group_work:
            if t.belonging >= 3:
                adj += w["group_belonging"]
                factors.append("Group work + feels part of the class")
            elif t.belonging < 2.5:
                adj -= w["group_low_belonging"]
                factors.append("Group work + low sense of belonging")
    if weak_reader and a.reading_load > 2:
        adj -= w["reading_load_weak"] * (a.reading_load - 2)
        factors.append("Heavy reading load for this student")
    if weak_reader and a.vocab_load > 2:
        adj -= w["vocab_load_weak"] * (a.vocab_load - 2)
        factors.append("Hard technical vocabulary for this student")
    if not is_math and a.math_demand > 2 and s.scores.math < 65:
        adj -= w["math_demand_weak"] * (a.math_demand - 2)
        factors.append("Math-heavy task for a student who struggles in math")
    if a.scaffolded and gap < 0:
        adj += w["scaffold_stretch"]
        factors.append("Scaffolding supports a stretch task")

    p = _sigmoid(gap + adj)
    if p < 0.25:
        factors.insert(0, "Too hard right now")
    elif p > 0.92:
        factors.insert(0, "Too easy — little to learn")
    else:
        factors.insert(0, "Workable challenge level")
    if a.item_type == "mc":
        p = w["mc_guessing"] + (1 - w["mc_guessing"]) * p

    # ---------- 2. chance of finishing ----------
    c = s.profile.attendance_rate if not a.homework else 0.9
    if a.homework and a.requires_internet and not s.ses.home_internet:
        c -= w["no_internet"]
        factors.append("No home internet for online homework")
    if a.homework and s.demographics and s.demographics.adults_in_home == 1:
        c -= w["single_adult_homework"]
        factors.append("One adult at home (less homework help time)")
    if s.profile.has_iep and not a.scaffolded:
        c -= w["iep_unscaffolded"]
        factors.append("IEP student without scaffolding")
    if use_traits:
        if t.persistence < 3 and a.steps > 2:
            c -= w["low_persistence_steps"] * (a.steps - 2) * (3 - t.persistence)
            factors.append("Long multi-step task + low persistence")
        if p < 0.35 and t.help_seeking < 2.5 and not a.scaffolded:
            c -= w["stuck_no_help"]
            factors.append("Likely to get stuck and not ask for help")
    c = max(0.05, min(1.0, c))

    # ---------- 3. expected learning gain ----------
    fit = math.exp(-((p - w["best_success_rate"]) / w["fit_width"]) ** 2)
    gain = w["max_effect_sd"] * cal.POINTS_PER_SD * fit
    if a.feedback == "immediate":
        gain *= 1 + w["feedback_immediate"]
    elif a.feedback == "end":
        gain *= 1 + w["feedback_end"]
    if use_traits:
        if set(a.targets_misconceptions) & set(s.misconceptions):
            gain *= 1 + w["targets_misconception"]
            factors.append("Assignment addresses a misconception this student has")
        if a.worked_examples and mastery < 0.5:
            gain *= 1 + w["worked_examples_gain"]
        gain *= 1 + w["persistence_gain"] * (t.persistence - 3) / 2
    gain *= c

    return Prediction(s.student_id, round(p, 3), round(c, 3), round(gain, 2), factors)


def _jittered(rng: random.Random) -> dict:
    u = cal.UNCERTAINTY
    return {k: v * rng.uniform(1 - u, 1 + u) for k, v in cal.MODEL_WEIGHTS.items()}


def predict_class(students: list[Student], a: Assignment, use_traits: bool = True,
                  with_range: bool = True, seed: int = 7) -> pd.DataFrame:
    """One row per student, lowest expected gain first (= who needs attention).
    gain_low / gain_high: 10th-90th percentile when the weights are varied."""
    rng = random.Random(seed)
    draws = [_jittered(rng) for _ in range(cal.UNCERTAINTY_DRAWS)] if with_range else []
    rows = []
    for s in students:
        pr = predict_student(s, a, use_traits=use_traits)
        row = {
            "student_id": s.student_id, "desk": s.desk_number,
            "current_score": subjects.subject_score(s.scores, a.subject),
            "pct_correct": pr.pct_correct, "completion_prob": pr.completion,
            "expected_gain": pr.expected_gain,
        }
        if draws:
            g = sorted(predict_student(s, a, w, use_traits).expected_gain for w in draws)
            row["gain_low"] = g[int(0.10 * len(g))]
            row["gain_high"] = g[int(0.90 * len(g)) - 1]
        row.update({
            "frl": s.ses.free_reduced_lunch, "ell": s.ses.english_language_learner,
            "iep": s.profile.has_iep,
            "race_ethnicity": s.demographics.race_ethnicity,
            "gender": s.demographics.gender,
            "adults_in_home": s.demographics.adults_in_home,
            "why": "; ".join(pr.factors),
        })
        rows.append(row)
    return pd.DataFrame(rows).sort_values("expected_gain").reset_index(drop=True)


def class_summary(df: pd.DataFrame, a: Assignment) -> dict:
    out = {
        "assignment": a.name,
        "pct_correct": round(df["pct_correct"].mean() * 100),
        "mean_gain": round(df["expected_gain"].mean(), 2),
    }
    if "gain_low" in df:
        out["gain_range"] = f"{df['gain_low'].mean():.1f}-{df['gain_high'].mean():.1f}"
    out["pct_benefiting"] = round((df["expected_gain"] >= 1.0).mean() * 100)
    out["completion"] = round(df["completion_prob"].mean(), 2)
    for g in ("frl", "ell", "iep"):
        sub = df[df[g]]
        out[f"gain_{g}"] = round(sub["expected_gain"].mean(), 2) if len(sub) else None
    return out


def compare_assignments(students, assignments) -> pd.DataFrame:
    return pd.DataFrame([class_summary(predict_class(students, a), a) for a in assignments])


def compare_versions(students, original: Assignment, revised: Assignment):
    """Revise-and-retest: the same class, before and after the teacher's changes.
    Returns (class-level table, per-student changes sorted by biggest improvement)."""
    before = predict_class(students, original).set_index("student_id")
    after = predict_class(students, revised).set_index("student_id")
    summary = compare_assignments(students, [original, revised])
    per = pd.DataFrame({
        "gain_before": before["expected_gain"],
        "gain_after": after["expected_gain"],
        "pct_correct_before": before["pct_correct"],
        "pct_correct_after": after["pct_correct"],
    })
    per["change"] = (per["gain_after"] - per["gain_before"]).round(2)
    per["why_after"] = after["why"]
    return summary, per.sort_values("change", ascending=False).reset_index()


def equity_report(df: pd.DataFrame, column: str) -> pd.DataFrame:
    """Predicted results by group. Groups are small in one class (n shown), so
    differences are flags to look into, not conclusions."""
    return (df.groupby(column)
              .agg(n=("student_id", "count"),
                   pct_correct=("pct_correct", "mean"),
                   mean_gain=("expected_gain", "mean"),
                   completion=("completion_prob", "mean"))
              .round(2).sort_values("mean_gain"))


def load_approved(folder="assignments_approved") -> list[Assignment]:
    """Assignments the teacher approved in reader.py."""
    folder = Path(folder)
    if not folder.exists():
        return []
    return [Assignment.from_json(p) for p in sorted(folder.glob("*.json"))]
