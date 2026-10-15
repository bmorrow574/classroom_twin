"""
students.py — Virtual student records for the Grade 5 classroom digital twin.

Every student is identified ONLY by a student ID number (e.g. "S5-0001").
All data here is synthetic (randomly generated) so no real child's
information is ever used while building and testing the model.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field, asdict

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------
RACE_CATEGORIES = (   # federal (NCES) reporting categories
    "Hispanic/Latino", "White", "Black/African American", "Asian",
    "Two or more races", "American Indian/Alaska Native", "Native Hawaiian/Pacific Islander",
)
# Roughly matches U.S. public-school enrollment shares; adjust to match your school.
RACE_WEIGHTS = (0.29, 0.44, 0.15, 0.055, 0.05, 0.01, 0.005)
GENDER_CATEGORIES = ("female", "male", "not reported")


@dataclass
class Demographics:
    """Stored for equity analysis. Race and gender are NOT used as inputs to
    predictions — they are used to check whether outcomes differ by group."""
    race_ethnicity: str
    gender: str
    adults_in_home: int
@dataclass
class TestScores:
    """Scores on a 0-100 scale for core grade-5 subjects."""
    reading: float
    math: float
    science: float
    writing: float

    @property
    def average(self) -> float:
        return round((self.reading + self.math + self.science + self.writing) / 4, 1)


@dataclass
class SocioeconomicInfo:
    free_reduced_lunch: bool          # common SES proxy used in schools
    household_income_band: str        # "low" | "middle" | "high"
    parent_education: str             # highest level in household
    home_internet: bool
    english_language_learner: bool


RACE_CATEGORIES = (   # federal (NCES) reporting categories
    "Hispanic/Latino", "White", "Black/African American", "Asian",
    "Two or more races", "American Indian/Alaska Native", "Native Hawaiian/Pacific Islander",
)
# Roughly matches U.S. public-school enrollment shares; adjust to match your school.
RACE_WEIGHTS = (0.29, 0.44, 0.15, 0.055, 0.05, 0.01, 0.005)
GENDER_CATEGORIES = ("female", "male", "not reported")


@dataclass
class Demographics:
    """Stored for equity analysis. Race and gender are NOT used as inputs to
    predictions — they are used to check whether outcomes differ by group."""
    race_ethnicity: str
    gender: str
    adults_in_home: int


@dataclass
class LearningProfile:
    has_iep: bool                     # Individualized Education Program
    has_504_plan: bool
    attendance_rate: float            # 0.0 - 1.0
    preferred_learning_style: str     # "visual" | "auditory" | "kinesthetic" | "reading/writing"
    engagement_level: int             # 1 (low) - 5 (high)


@dataclass
class Student:
    student_id: str
    age: int
    desk_number: int | None = None
    scores: TestScores | None = None
    ses: SocioeconomicInfo | None = None
    profile: LearningProfile | None = None
    demographics: Demographics | None = None
    demographics: Demographics | None = None
    notes: list[str] = field(default_factory=list)

    def to_flat_dict(self) -> dict:
        """One flat row per student — handy for pandas / CSV export."""
        row = {"student_id": self.student_id, "age": self.age, "desk_number": self.desk_number}
        for prefix, part in (("demo", self.demographics), ("score", self.scores),
                             ("ses", self.ses), ("profile", self.profile)):
            if part is not None:
                for k, v in asdict(part).items():
                    row[f"{prefix}_{k}"] = v
        if self.scores:
            row["score_average"] = self.scores.average
        return row


# ---------------------------------------------------------------------------
# Synthetic data generator
# ---------------------------------------------------------------------------

def _clamp(x: float, lo: float = 0, hi: float = 100) -> float:
    return round(max(lo, min(hi, x)), 1)


def generate_student(index: int, rng: random.Random) -> Student:
    sid = f"S5-{index:04d}"

    income = rng.choices(["low", "middle", "high"], weights=[0.3, 0.5, 0.2])[0]
    ses = SocioeconomicInfo(
        free_reduced_lunch=(income == "low") or rng.random() < 0.1,
        household_income_band=income,
        parent_education=rng.choice(["high school", "some college", "bachelor's", "graduate"]),
        home_internet=rng.random() > (0.25 if income == "low" else 0.05),
        english_language_learner=rng.random() < 0.12,
    )

    profile = LearningProfile(
        has_iep=rng.random() < 0.13,
        has_504_plan=rng.random() < 0.05,
        attendance_rate=round(rng.uniform(0.85, 1.0), 3),
        preferred_learning_style=rng.choice(["visual", "auditory", "kinesthetic", "reading/writing"]),
        engagement_level=rng.randint(1, 5),
    )

    # Base ability with small, realistic nudges — a starting point you can tune.
    base = rng.gauss(75, 10)
    base += {"low": -3, "middle": 0, "high": 3}[income]
    base += (profile.engagement_level - 3) * 2
    base += (profile.attendance_rate - 0.93) * 40

    scores = TestScores(
        reading=_clamp(base + rng.gauss(0, 6) - (4 if ses.english_language_learner else 0)),
        math=_clamp(base + rng.gauss(0, 7)),
        science=_clamp(base + rng.gauss(0, 6)),
        writing=_clamp(base + rng.gauss(0, 6) - (3 if ses.english_language_learner else 0)),
    )

    return Student(student_id=sid, age=rng.choice([10, 10, 10, 11]), scores=scores, ses=ses, profile=profile)


def generate_demographics(rng: random.Random) -> Demographics:
    return Demographics(
        race_ethnicity=rng.choices(RACE_CATEGORIES, weights=RACE_WEIGHTS)[0],
        gender=rng.choices(GENDER_CATEGORIES, weights=(0.49, 0.49, 0.02))[0],
        adults_in_home=rng.choices([1, 2, 3, 4], weights=(0.25, 0.60, 0.11, 0.04))[0],
    )


def generate_class(n_students: int = 22, seed: int | None = 42) -> list[Student]:
    rng = random.Random(seed)
    demo_rng = random.Random(None if seed is None else seed + 1000)   # separate stream: scores stay the same
    students = [generate_student(i + 1, rng) for i in range(n_students)]
    for s in students:
        s.demographics = generate_demographics(demo_rng)
    return students
