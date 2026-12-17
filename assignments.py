"""
assignments.py — Describe an assignment and predict, for each synthetic student:

  1. predicted % correct, with a likely range  (the main prediction)
  2. distance from the 80% success target      (used to rank changes and versions)

Version 4 model (every number in calibration.py with its source):
  * Difficulty level 1-5 = the median difficulty (b) of one fifth of 70 NAEP 2022
    Grade 8 algebra items. Chance correct = NAEP's own 3-parameter IRT formula.
  * Student level = hidden math/reading level (SD from the national average),
    moved for mixed grades (Bloom et al., 2008), independent schools (NAEP 2013),
    graded tests (Wise & DeMars, 2005), supports (Lortie-Forgues & Inglis, 2019,
    capped by Kraft, 2020) and topics not yet practiced (fitted from KDD Cup 2010).
  * Reading load, vocabulary, math demand and home internet are FLAGS only:
    no published size was found, so they never change a number.

Race and gender are never inputs. They are used only in equity_report().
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
TAUGHT = ("not_yet", "being_taught", "taught", "review")
TAUGHT_NAMES = {"not_yet": "Not yet taught", "being_taught": "Being taught now", "taught": "Already taught",
                "review": "Review"}
ASSIGNMENT_TYPES = ("Graded Assessment (test/quiz)", "Long-Term Project (individual)", "Long-Term Project (group)",
                    "Homework", "Classwork (graded)", "Classwork (ungraded)", "Custom")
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
    grade: int = 9                        # grade level of the class (6-12); used by the AI reader and rewriter
    language: str = ""                    # world language only: the target language (e.g. "Spanish")
    graded: bool = False                  # graded test or quiz (students try harder than on NAEP)
    taught: str = "taught"                # not_yet | being_taught | taught | review
    start_point: str = "naep"             # "naep" (national test) | "during_unit" (taught math topics: real
                                          # students' first tries during the unit; set by the app, never by NAEP)
    practice_opps: float = 0.0            # average practice opportunities on the content it builds on
                                          # ("Already taught" list; calibration.practice_opps)
    glossary: bool = False                # word bank / glossary of technical terms
    assignment_type: str = "Classwork"    # see ASSIGNMENT_TYPES
    course: str = ""                      # math course (Algebra I, Geometry, ...) or blank
    minutes: int = 0                      # time allowed in minutes (0 = not given)
    days: int = 0                         # or in days (long-term projects)
    topic: str = ""                       # Common Core domain (label only)
    teacher: str = ""                     # whose lesson bank it belongs to
    criteria: str = ""                    # custom assignment type: teacher-approved criteria (label only)

    def __post_init__(self):
        problems = []
        self.subject = subjects.canonical(self.subject)
        if self.subject not in SUBJECTS:
            problems.append(f"subject must be one of {SUBJECTS}")
        elif not subjects.pack(self.subject)["skill_layer"] and (self.skills or self.targets_misconceptions):
            self.skills, self.targets_misconceptions = [], []      # labels only; math subjects only
        if self.taught not in TAUGHT:
            problems.append(f"taught must be one of {TAUGHT}")
        bad = [s for s in self.skills if s not in cal.SKILLS]
        if bad:
            problems.append(f"unknown skills {bad}; allowed: {list(cal.SKILLS)}")
        bad = [m for m in self.targets_misconceptions if m not in cal.MISCONCEPTIONS]
        if bad:
            problems.append(f"unknown misconceptions {bad}")
        if self.grade not in cal.GRADES:
            problems.append(f"grade must be one of {list(cal.GRADES)}")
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


def course_theta(s: Student, a: Assignment, w: dict = cal.MODEL_WEIGHTS) -> tuple[float, float]:
    """The student's level for THIS assignment (SD units, relative to students in the course's grade)
    and the share of it that is math (1 = all math)."""
    is_math = subjects.pack(a.subject)["math_is_the_subject"]
    share = 1.0 if is_math else (a.math_demand - 1) / 4
    th_m = s.theta_math - cal.growth_between("math", s.grade, a.grade)
    th_text = subjects.subject_theta(s, a.subject) - cal.growth_between("reading", s.grade, a.grade)
    th = share * th_m + (1 - share) * (th_m if is_math else th_text)
    if s.school_type == "independent" and not getattr(s, "level_from_school", False):
        # national default for independent schools; a school's own SAT/ACT/ERB results replace it
        th += share * w["independent_shift_sd"] + (1 - share) * w.get("independent_reading_shift_sd", 0.0)
    return th, share


def uses_during_unit(a: Assignment) -> bool:
    """Taught math topics start from real students' first tries during the unit, not from the national test."""
    return (a.start_point == "during_unit" and a.taught != "not_yet"
            and subjects.pack(a.subject).get("skill_layer", False))


def _p(theta: float, a: Assignment, w: dict) -> float:
    da = cal.NAEP_D * cal.NAEP_A
    opps = min(cal.PRACTICE_CAP, max(0.0, a.practice_opps))
    if uses_during_unit(a):
        # Start: KDD Cup 2010 first-try success during the unit (tries 1-3, about 2 opportunities), placed at the
        # team's anchor level; other levels and other students move by NAEP's difficulty and ability gaps.
        early = cal.during_unit_success(a.skills)
        anchor_b = cal.DIFFICULTY_B[int(cal.assume("during_unit_anchor_level"))]
        logit = math.log(early / (1 - early)) + da * (theta - cal.DIFFICULTY_B[int(a.difficulty)] + anchor_b)
        logit += w.get("practice_logit_per_opp", 0.0) * max(0.0, opps - 2)   # tries 1-3 are already in the start
    else:
        logit = da * (theta - cal.DIFFICULTY_B[int(a.difficulty)])
        if a.taught in ("not_yet", "being_taught"):
            logit -= w["untaught_logit"]
        logit += w.get("practice_logit_per_opp", 0.0) * opps
    p = 1 / (1 + math.exp(-logit))
    if a.item_type == "mc":
        p = cal.MC_GUESS + (1 - cal.MC_GUESS) * p
    return p


def supports_for(s: Student, a: Assignment, p_without: float) -> list[str]:
    """Supports that fit this student. Scaffolding and worked examples help students who are
    not yet succeeding (expertise reversal: Kalyuga et al., 2003), so they count only below the team's
    cutoff (assumptions.json: support_only_below)."""
    out = []
    if a.scaffolded and p_without < cal.assume("support_only_below"):
        out.append("scaffolding on a stretch task")
    if a.worked_examples and p_without < cal.assume("support_only_below"):
        out.append("a worked example")
    if a.feedback == "immediate":
        out.append("immediate feedback")
    if a.group_work:
        out.append("group work")
    if a.glossary and s.ses.english_language_learner:
        out.append("a word bank for an English learner")
    return out


def predict_student(s: Student, a: Assignment, w: dict = cal.MODEL_WEIGHTS,
                    use_traits: bool = True) -> Prediction:
    """use_traits=False is the BASELINE model: the student's level and the NAEP difficulty only
    (no graded-test, support, school-type or taught-yet adjustments). validate.py compares the two."""
    factors: list[str] = []
    th, share = course_theta(s, a, w) if use_traits else course_theta(s, a, {**w, "independent_shift_sd": 0,
                                                                         "independent_reading_shift_sd": 0})
    if use_traits:
        if a.graded:
            th += w["graded_boost_sd"]
            factors.append("Graded test/quiz (students try harder than on the no-stakes NAEP)")
        sup = supports_for(s, a, _p(th, a, w))
        if sup:
            th += min(w["support_cap_sd"], w["support_each_sd"] * len(sup))
            factors.append("Supports that fit: " + ", ".join(sup))
        if a.taught == "not_yet":
            factors.append("Not yet taught: uses the smallest measured drop; the real drop is likely bigger")
        elif a.taught == "being_taught":
            factors.append("Being taught now (early practice)")
        if uses_during_unit(a):
            factors.append(f"Taught topic: starts from real Algebra I students' first tries during the unit "
                           f"({round(100 * cal.during_unit_success(a.skills))}% right; KDD Cup 2010)")
        if a.practice_opps > 0:
            factors.append(f"Practice on content it builds on (about {min(cal.PRACTICE_CAP, a.practice_opps):g} "
                           "practice opportunities)")
        if s.grade != a.grade:
            factors.append(f"Grade {s.grade} student in a grade {a.grade} course")
    else:
        a = Assignment(**{**asdict(a), "taught": "taught", "practice_opps": 0.0, "start_point": "naep"})
    p = _p(th, a, w)
    target = w["best_success_rate"]
    lo, hi = cal.assume("green_from"), cal.assume("blue_from")
    zone = f"{round(100 * lo)}-{round(100 * hi)}% zone"
    if p < lo:
        factors.insert(0, f"Below the {zone} (hard right now)")
    elif p > hi:
        factors.insert(0, f"Above the {zone} (little challenge)")
    else:
        factors.insert(0, f"In the {zone}")

    # ---- flags: shown to the teacher, never change the number ----
    weak_reader = s.ses.english_language_learner or s.scores.reading < 25
    if weak_reader and a.reading_load > 2:
        factors.append("Flag: heavy reading for this student")
    if weak_reader and a.vocab_load > 2:
        factors.append("Flag: hard technical vocabulary for this student")
    if share < 1 and a.math_demand > 2 and s.scores.math < 25:
        factors.append("Flag: math-heavy task for a student who scores low in math")
    if a.homework and a.requires_internet:
        factors.append("Flag: online homework — check home internet access")

    fit = -round(100 * abs(p - target), 1)
    return Prediction(s.student_id, round(p, 3), 1.0, fit, factors)


def _jittered(rng: random.Random) -> dict:
    """One draw of every value from its published range (calibration.RANGES)."""
    w = dict(cal.MODEL_WEIGHTS)
    for k, (lo, hi) in cal.RANGES.items():
        if k != "practice_logit_per_opp":
            w[k] = rng.uniform(lo, hi)
    # The practice boost gets its own draw (seeded from the current state, which it doesn't advance),
    # so adding it left every other draw, and every earlier likely range, exactly as before.
    lo, hi = cal.RANGES["practice_logit_per_opp"]
    w["practice_logit_per_opp"] = random.Random(hash(rng.getstate())).uniform(lo, hi)
    return w


def predict_class(students: list[Student], a: Assignment, use_traits: bool = True,
                  with_range: bool = True, seed: int = 7) -> pd.DataFrame:
    """One row per student, farthest from the 80% target first (= who needs attention).
    pct_low / pct_high: 10th-90th percentile of % correct when every sourced value is drawn
    from its published range (calibration.RANGES)."""
    rng = random.Random(seed)
    draws = [_jittered(rng) for _ in range(cal.UNCERTAINTY_DRAWS)] if with_range else []
    rows = []
    for s in students:
        pr = predict_student(s, a, use_traits=use_traits)
        row = {
            "student_id": s.student_id, "name": s.display_name, "grade": s.grade, "desk": s.desk_number,
            "flags": ", ".join(s.flags()),
            "current_score": subjects.subject_percentile(s, a.subject),
            "pct_correct": pr.pct_correct, "completion_prob": pr.completion,
            "expected_gain": pr.expected_gain,
        }
        if draws:
            runs = [predict_student(s, a, w, use_traits) for w in draws]
            p = sorted(r.pct_correct for r in runs)
            g = sorted(r.expected_gain for r in runs)
            row["pct_low"], row["pct_high"] = p[int(0.10 * len(p))], p[int(0.90 * len(p)) - 1]
            row["gain_low"], row["gain_high"] = g[int(0.10 * len(g))], g[int(0.90 * len(g)) - 1]
        row.update({
            "frl": s.ses.free_reduced_lunch, "ell": s.ses.english_language_learner,
            "iep": s.profile.has_iep,
            "race_ethnicity": s.demographics.race_ethnicity,
            "gender": s.demographics.gender,
            "why": "; ".join(pr.factors),
        })
        rows.append(row)
    return pd.DataFrame(rows).sort_values("expected_gain").reset_index(drop=True)


def in_zone(df: pd.DataFrame) -> pd.Series:
    return df["pct_correct"].between(cal.assume("green_from"), cal.assume("blue_from"))


def class_summary(df: pd.DataFrame, a: Assignment) -> dict:
    out = {
        "assignment": a.name,
        "pct_correct": round(df["pct_correct"].mean() * 100),
        "mean_gain": round(df["expected_gain"].mean(), 1),     # average points from the 80% target
    }
    if "pct_low" in df:
        out["pct_range"] = f"{df['pct_low'].mean() * 100:.0f}-{df['pct_high'].mean() * 100:.0f}%"
    out["pct_benefiting"] = round(in_zone(df).mean() * 100)     # % of students in the 70-90% zone
    out["pct_below"] = round((df["pct_correct"] < 0.70).mean() * 100)
    out["pct_above"] = round((df["pct_correct"] > 0.90).mean() * 100)
    for g in ("frl", "ell", "iep"):
        sub = df[df[g]]
        out[f"pct_{g}"] = round(sub["pct_correct"].mean() * 100) if len(sub) else None
    return out


def compare_assignments(students, assignments) -> pd.DataFrame:
    return pd.DataFrame([class_summary(predict_class(students, a), a) for a in assignments])


def compare_versions(students, original: Assignment, revised: Assignment):
    """Revise-and-retest: the same class, before and after the teacher's changes.
    Returns (class-level table, per-student changes sorted by biggest move toward 80%)."""
    before = predict_class(students, original).set_index("student_id")
    after = predict_class(students, revised).set_index("student_id")
    summary = compare_assignments(students, [original, revised])
    per = pd.DataFrame({
        "name": before["name"],
        "pct_correct_before": before["pct_correct"],
        "pct_correct_after": after["pct_correct"],
        "gain_before": before["expected_gain"],
        "gain_after": after["expected_gain"],
    })
    per["change"] = (per["gain_after"] - per["gain_before"]).round(1)
    per["why_after"] = after["why"]
    return summary, per.sort_values("change", ascending=False).reset_index()


def equity_report(df: pd.DataFrame, column: str) -> pd.DataFrame:
    """Predicted results by group. Groups are small in one class (n shown), so
    differences are flags to look into, not conclusions."""
    return (df.groupby(column)
              .agg(n=("student_id", "count"),
                   pct_correct=("pct_correct", "mean"),
                   points_from_target=("expected_gain", "mean"))
              .round(2).sort_values("pct_correct"))


def load_approved(folder="assignments_approved") -> list[Assignment]:
    """Assignments the teacher approved in reader.py."""
    folder = Path(folder)
    if not folder.exists():
        return []
    return [Assignment.from_json(p) for p in sorted(folder.glob("*.json"))]
