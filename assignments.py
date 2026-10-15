"""
assignments.py — Define assignments and predict how effective they will be,
for each student and for the class as a whole.

The prediction model is RULE-BASED and fully explainable: every prediction
comes with the factors that produced it. The weights in MODEL_WEIGHTS are
starting guesses grounded in common education research ideas (zone of
proximal development, learning-style fit, access barriers). Later, once you
have real before/after results, these weights can be calibrated or replaced
with a machine-learning model trained on that data.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from students import Student

SUBJECTS = ("reading", "math", "science", "writing")
MODALITIES = ("visual", "auditory", "kinesthetic", "reading/writing")

# Tune these to change how the model behaves.
MODEL_WEIGHTS = {
    "max_gain": 8.0,               # best-case score-point gain from one assignment
    "style_match_bonus": 0.15,     # +15% gain when modality fits learning style
    "scaffold_bonus": 0.10,        # +10% gain for students below level when scaffolded
    "group_work_bonus": 0.08,      # +8% for low-engagement students in group work
    "no_internet_penalty": 0.45,   # completion drop for homework needing internet
    "reading_load_penalty": 0.06,  # completion drop per reading-load level above 2 (ELL / weak readers)
    "iep_unscaffolded_penalty": 0.15,
    "single_adult_homework_penalty": 0.05,   # less adult time for homework help (homework only)
}

# Columns used ONLY to audit fairness — never as prediction inputs.
EQUITY_COLUMNS = ("race_ethnicity", "gender", "adults_in_home", "frl", "ell", "iep")


@dataclass
class Assignment:
    name: str
    subject: str                          # one of SUBJECTS
    difficulty: int                       # 1 (easy) - 5 (hard)
    modality: str = "reading/writing"     # one of MODALITIES
    reading_load: int = 2                 # 1 (little text) - 5 (text heavy)
    group_work: bool = False
    scaffolded: bool = False              # hints, models, chunked steps
    homework: bool = False                # done outside class?
    requires_internet: bool = False

    def __post_init__(self):
        if self.subject not in SUBJECTS:
            raise ValueError(f"subject must be one of {SUBJECTS}")
        if self.modality not in MODALITIES:
            raise ValueError(f"modality must be one of {MODALITIES}")
        if not (1 <= self.difficulty <= 5 and 1 <= self.reading_load <= 5):
            raise ValueError("difficulty and reading_load must be 1-5")


@dataclass
class Prediction:
    student_id: str
    expected_gain: float          # predicted change in subject score (points)
    completion_probability: float
    fit: float                    # 0-1, how well difficulty matches the student's level
    factors: list[str] = field(default_factory=list)   # human-readable explanation


def _skill_level(score: float) -> float:
    """Map a 0-100 score onto the 1-5 difficulty scale (50→1, 90→5)."""
    return max(1.0, min(5.0, 1 + (score - 50) / 10))


def predict_student(student: Student, a: Assignment, w: dict = MODEL_WEIGHTS) -> Prediction:
    factors = []
    score = getattr(student.scores, a.subject)
    skill = _skill_level(score)

    # 1. Zone of proximal development: best gain when the task is ~half a level above current skill.
    target = skill + 0.5
    fit = max(0.0, 1 - abs(a.difficulty - target) / 3)
    gain = w["max_gain"] * fit
    if a.difficulty - target > 1:
        factors.append(f"Too hard (skill ≈ {skill:.1f}, task {a.difficulty})")
    elif target - a.difficulty > 1:
        factors.append(f"Too easy (skill ≈ {skill:.1f}, task {a.difficulty})")
    else:
        factors.append("Good challenge level")

    # 2. Modifiers on the size of the gain
    if student.profile.preferred_learning_style == a.modality:
        gain *= 1 + w["style_match_bonus"]
        factors.append("Matches learning style")
    if a.scaffolded and a.difficulty > skill:
        gain *= 1 + w["scaffold_bonus"]
        factors.append("Scaffolding supports a stretch task")
    if a.group_work and student.profile.engagement_level <= 2:
        gain *= 1 + w["group_work_bonus"]
        factors.append("Group work boosts low engagement")
    gain *= 0.8 + 0.1 * (student.profile.engagement_level - 1) / 2   # engagement 1→0.8x, 5→1.0x

    # 3. Probability the student actually completes it
    p = student.profile.attendance_rate if not a.homework else 0.9   # in class: present? / homework: baseline
    if a.homework and a.requires_internet and not student.ses.home_internet:
        p -= w["no_internet_penalty"]
        factors.append("No home internet for online homework")
    weak_reader = student.ses.english_language_learner or student.scores.reading < 70
    if weak_reader and a.reading_load > 2:
        p -= w["reading_load_penalty"] * (a.reading_load - 2)
        factors.append("Heavy reading load for this student")
    if a.homework and student.demographics and student.demographics.adults_in_home == 1:
        p -= w["single_adult_homework_penalty"]
        factors.append("One adult at home (less homework help time)")
    if student.profile.has_iep and not a.scaffolded:
        p -= w["iep_unscaffolded_penalty"]
        factors.append("IEP student without scaffolding")
    p = max(0.05, min(1.0, p))

    return Prediction(student.student_id, round(gain * p, 2), round(p, 2), round(fit, 2), factors)


def predict_class(students: list[Student], a: Assignment) -> pd.DataFrame:
    """One row per student, sorted by expected gain (lowest first = who needs attention)."""
    rows = []
    for s in students:
        pr = predict_student(s, a)
        rows.append({
            "student_id": s.student_id, "desk": s.desk_number,
            f"current_{a.subject}": getattr(s.scores, a.subject),
            "expected_gain": pr.expected_gain, "completion_prob": pr.completion_probability,
            "difficulty_fit": pr.fit, "frl": s.ses.free_reduced_lunch,
            "ell": s.ses.english_language_learner, "iep": s.profile.has_iep,
            "race_ethnicity": s.demographics.race_ethnicity if s.demographics else None,
            "gender": s.demographics.gender if s.demographics else None,
            "adults_in_home": s.demographics.adults_in_home if s.demographics else None,
            "why": "; ".join(pr.factors),
        })
    return pd.DataFrame(rows).sort_values("expected_gain").reset_index(drop=True)


def class_summary(df: pd.DataFrame, a: Assignment) -> dict:
    """Whole-class effectiveness plus an equity check across student groups."""
    summary = {
        "assignment": a.name,
        "mean_gain": round(df["expected_gain"].mean(), 2),
        "pct_students_benefiting": round((df["expected_gain"] >= 2).mean() * 100),
        "mean_completion": round(df["completion_prob"].mean(), 2),
    }
    for group in ("frl", "ell", "iep"):
        g = df[df[group]]
        summary[f"gain_{group}"] = round(g["expected_gain"].mean(), 2) if len(g) else None
    return summary


def equity_report(df: pd.DataFrame, column: str) -> pd.DataFrame:
    """Predicted gain and completion by group. With ~22 students many groups are
    tiny (n shown), so treat differences as flags to look into, not conclusions."""
    return (df.groupby(column)
              .agg(n=("student_id", "count"),
                   mean_gain=("expected_gain", "mean"),
                   mean_completion=("completion_prob", "mean"))
              .round(2).sort_values("mean_gain"))


def compare_assignments(students: list[Student], assignments: list[Assignment]) -> pd.DataFrame:
    return pd.DataFrame([class_summary(predict_class(students, a), a) for a in assignments])
