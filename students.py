"""
students.py — Synthetic (made-up) students for the classroom digital twin.

No real student data is used anywhere. Each student is identified only by an
ID (e.g. S9-0001). Students are generated so that their traits relate to each
other the way large public surveys describe (see calibration.py), which makes
the class realistic without touching any real child's records.

Version 2 changes:
  - Learning styles removed (no research support for matching instruction to them).
  - Added: skill-by-skill knowledge, misconceptions, self-efficacy, math anxiety,
    sense of belonging, persistence, and help-seeking.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field

import numpy as np

import calibration as cal


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class TestScores:
    """0-100 scale."""
    reading: float
    math: float
    science: float
    writing: float

    @property
    def average(self) -> float:
        return round((self.reading + self.math + self.science + self.writing) / 4, 1)


@dataclass
class SocioeconomicInfo:
    free_reduced_lunch: bool
    household_income_band: str        # "low" | "middle" | "high"
    parent_education: str
    home_internet: bool
    english_language_learner: bool


@dataclass
class LearningProfile:
    has_iep: bool
    has_504_plan: bool
    attendance_rate: float            # 0.0 - 1.0


@dataclass
class LearnerTraits:
    """1 (low) - 5 (high). Tendencies, not labels — used only inside the simulation."""
    self_efficacy: float              # confidence in doing math
    math_anxiety: float
    belonging: float                  # feels part of the class
    persistence: float                # keeps going after errors
    help_seeking: float               # asks for help when stuck


RACE_CATEGORIES = (   # federal (NCES) reporting categories
    "Hispanic/Latino", "White", "Black/African American", "Asian",
    "Two or more races", "American Indian/Alaska Native", "Native Hawaiian/Pacific Islander",
)
RACE_WEIGHTS = (0.29, 0.44, 0.15, 0.055, 0.05, 0.01, 0.005)   # approx. U.S. public-school shares
GENDER_CATEGORIES = ("female", "male", "not reported")


@dataclass
class Demographics:
    """For the fairness audit ONLY. Never used to make predictions."""
    race_ethnicity: str
    gender: str
    adults_in_home: int


@dataclass
class Student:
    student_id: str
    age: int
    desk_number: int | None = None
    scores: TestScores | None = None
    ses: SocioeconomicInfo | None = None
    profile: LearningProfile | None = None
    traits: LearnerTraits | None = None
    knowledge: dict[str, float] = field(default_factory=dict)   # skill → mastery 0-1
    misconceptions: list[str] = field(default_factory=list)     # ids from calibration.MISCONCEPTIONS
    demographics: Demographics | None = None

    def to_flat_dict(self) -> dict:
        """One flat row per student, for CSV export."""
        row = {"student_id": self.student_id, "age": self.age, "desk_number": self.desk_number}
        for prefix, part in (("demo", self.demographics), ("score", self.scores),
                             ("ses", self.ses), ("profile", self.profile), ("trait", self.traits)):
            if part is not None:
                for k, v in asdict(part).items():
                    row[f"{prefix}_{k}"] = v
        if self.scores:
            row["score_average"] = self.scores.average
        for skill, m in self.knowledge.items():
            row[f"skill_{skill}"] = m
        row["misconceptions"] = "; ".join(self.misconceptions)
        return row


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------

def _clamp(x, lo=0.0, hi=100.0):
    return round(max(lo, min(hi, x)), 1)


def _to_scale_1_5(z: float) -> float:
    return round(max(1.0, min(5.0, 3 + 0.9 * z)), 1)


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def _check_correlations():
    m = np.array(cal.TRAIT_CORRELATIONS)
    if not np.allclose(m, m.T):
        raise ValueError("TRAIT_CORRELATIONS in calibration.py must be symmetric.")
    try:
        np.linalg.cholesky(m)
    except np.linalg.LinAlgError:
        raise ValueError("TRAIT_CORRELATIONS in calibration.py don't fit together "
                         "(not a valid correlation table). Undo your last change.") from None
    return m


def generate_class(n_students: int = 24, seed: int | None = 42,
                   profile: str = "typical") -> list[Student]:
    """Make a class of synthetic students. Same seed → same class every time."""
    if profile not in cal.CLASS_PROFILES:
        raise ValueError(f"profile must be one of {list(cal.CLASS_PROFILES)}")
    p = cal.CLASS_PROFILES[profile]
    corr = _check_correlations()

    rng = random.Random(seed)
    nprng = np.random.default_rng(seed)
    demo_rng = random.Random(None if seed is None else seed + 1000)  # separate stream
    z_all = nprng.multivariate_normal(np.zeros(len(cal.TRAIT_ORDER)), corr, size=n_students)

    students = []
    for i in range(n_students):
        z = dict(zip(cal.TRAIT_ORDER, z_all[i]))

        frl = rng.random() < p["frl"]
        ell = rng.random() < p["ell"]
        income = "low" if frl else rng.choices(["middle", "high"], weights=[0.7, 0.3])[0]
        no_net = p["no_internet_if_frl"] if frl else p["no_internet_otherwise"]
        ses = SocioeconomicInfo(
            free_reduced_lunch=frl,
            household_income_band=income,
            parent_education=rng.choice(["high school", "some college", "bachelor's", "graduate"]),
            home_internet=rng.random() > no_net,
            english_language_learner=ell,
        )
        prof = LearningProfile(
            has_iep=rng.random() < p["iep"],
            has_504_plan=rng.random() < p["plan_504"],
            attendance_rate=round(rng.uniform(0.85, 1.0), 3),
        )

        z_math = z["math"] + (cal.FRL_MATH_SHIFT if frl else 0)
        z_read = z["reading"] + (cal.ELL_READING_SHIFT if ell else 0)
        math_score = _clamp(p["math_mean"] + p["math_sd"] * z_math)
        read_score = _clamp(p["reading_mean"] + p["reading_sd"] * z_read)
        scores = TestScores(
            reading=read_score,
            math=math_score,
            science=_clamp((math_score + read_score) / 2 + rng.gauss(0, 6)),
            writing=_clamp(read_score + rng.gauss(0, 6)),
        )

        traits = LearnerTraits(
            self_efficacy=_to_scale_1_5(z["self_efficacy"]),
            math_anxiety=_to_scale_1_5(z["math_anxiety"]),
            belonging=_to_scale_1_5(z["belonging"]),
            persistence=_to_scale_1_5(z["persistence"]),
            help_seeking=_to_scale_1_5(z["help_seeking"]),
        )

        # skill mastery: driven by math score position, plus skill difficulty and noise
        z_score = (math_score - 72) / 12
        knowledge = {skill: round(_sigmoid(1.2 * z_score + offset + rng.gauss(0, 0.6)), 2)
                     for skill, (_, offset) in cal.SKILLS.items()}

        misconceptions = [mid for mid, (skill, _) in cal.MISCONCEPTIONS.items()
                          if rng.random() < cal.MISCONCEPTION_RATE * (1 - knowledge[skill])]

        students.append(Student(
            student_id=f"{cal.ID_PREFIX}-{i + 1:04d}", age=rng.choice(cal.AGES),
            scores=scores, ses=ses, profile=prof, traits=traits,
            knowledge=knowledge, misconceptions=misconceptions,
            demographics=Demographics(
                race_ethnicity=demo_rng.choices(RACE_CATEGORIES, weights=RACE_WEIGHTS)[0],
                gender=demo_rng.choices(GENDER_CATEGORIES, weights=(0.49, 0.49, 0.02))[0],
                adults_in_home=demo_rng.choices([1, 2, 3, 4], weights=(0.25, 0.60, 0.11, 0.04))[0],
            ),
        ))
    return students
