"""
students.py — Synthetic (made-up) students for MIRROR.

No real student data is used anywhere. Every student is invented and carries
synthetic=True and a fictitious name built from Social Security Administration baby names (by birth year) and Census 2010 surnames.

Version 4 (cite, fit, or remove):
  * Each student has a hidden math level and reading level in SD units from the
    national average for their grade (0 = average). How far apart groups are
    (free/reduced lunch, English learners, students with an IEP) comes from
    NAEP 2013 Grade 8 results; how common each group is comes from NCES / OCR.
    Every number is in calibration.py with its source.
  * Removed: confidence, math anxiety, belonging, persistence, help-seeking,
    attendance, home internet, adults at home, skill-by-skill knowledge and
    misconceptions — no published source gave their sizes.
  * Teachers see scores the way their school reports them: public schools a
    state-test-style score and achievement level; independent schools an
    ERB-style national percentile.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import numpy as np

import calibration as cal

# Names: Social Security Administration baby names by BIRTH YEAR (so students get names given to children their
# age), and Census 2010 surnames. Built by tools/build_names.py; source details are inside the file.
NAMES = json.loads((Path(__file__).with_name("data") / "names_by_birth_year.json").read_text())
_NAME_YEARS = sorted(int(y) for y in NAMES["first_by_birth_year"])
_POOLS: dict = {}


def birth_years(grade: int, today: date | None = None) -> tuple[int, int]:
    """The two birth years of most students in this grade this school year (a school year starts in August).
    Example: Grade 9 in the 2026-27 school year is 14 at the start of the year, so born in 2011 or 2012."""
    today = today or date.today()
    start = today.year if today.month >= 8 else today.year - 1
    born = start - cal.AGE_FOR_GRADE[grade]
    clip = lambda y: min(max(y, _NAME_YEARS[0]), _NAME_YEARS[-1])
    return clip(born - 1), clip(born)


def first_names(grade: int, gender: str) -> list:
    """[[name, babies], ...] for this grade's two birth years together, girls' or boys' names."""
    key = (birth_years(grade), gender)
    if key not in _POOLS:
        sex = "F" if gender == "female" else "M"
        counts: dict[str, int] = {}
        for y in key[0]:
            for n, c in NAMES["first_by_birth_year"][str(y)][sex]:
                counts[n] = counts.get(n, 0) + c
        _POOLS[key] = sorted(([n, c] for n, c in counts.items()), key=lambda x: -x[1])
    return _POOLS[key]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

def percentile(theta: float) -> int:
    """National percentile (1-99) for a level in SD units (normal curve)."""
    return int(min(99, max(1, round(100 * 0.5 * (1 + math.erf(theta / math.sqrt(2)))))))


@dataclass
class TestScores:
    """National percentiles (1-99) shown to the teacher. Computed from the hidden levels.
    science and writing are shown only; they never change a prediction."""
    reading: int
    math: int
    science: int | None = None
    writing: int | None = None

    @property
    def average(self) -> float:
        return round((self.reading + self.math) / 2, 1)


@dataclass
class SocioeconomicInfo:
    free_reduced_lunch: bool          # public schools
    financial_aid: bool               # independent schools (display only)
    english_language_learner: bool


@dataclass
class LearningProfile:
    has_iep: bool
    has_504_plan: bool


RACE_CATEGORIES = ("Hispanic/Latino", "White", "Black/African American", "Asian",
                   "Two or more races", "American Indian/Alaska Native", "Native Hawaiian/Pacific Islander")
# NCES Condition of Education 2024, public-school enrollment fall 2021 (Hispanic 28.9, Black 14.9,
# Asian 5.5, American Indian 0.9; White, two or more races and Pacific Islander from the same indicator).
RACE_WEIGHTS = (0.289, 0.446, 0.149, 0.055, 0.047, 0.009, 0.004)
GENDER_CATEGORIES = ("female", "male")


@dataclass
class Demographics:
    """For the fairness audit ONLY. Never used to make predictions or to pick names."""
    race_ethnicity: str
    gender: str


@dataclass
class Student:
    student_id: str
    name: str = ""
    grade: int = cal.DEFAULT_GRADE
    age: int = 14
    school_type: str = "public"
    desk_number: int | None = None
    theta_math: float = 0.0           # hidden: SD units from the national average for the student's grade
    theta_reading: float = 0.0
    theta_science: float | None = None    # display only (calibration.py section 1b)
    theta_writing: float | None = None    # display only
    scores: TestScores | None = None
    ses: SocioeconomicInfo | None = None
    profile: LearningProfile | None = None
    demographics: Demographics | None = None
    sport: str = ""                   # teacher may type one in; never used in predictions
    synthetic: bool = True
    level_from_school: bool = False   # True: levels were set from the school's own SAT/ACT/ERB results
    # kept empty for files from version 3 and earlier
    traits: None = None
    knowledge: dict = field(default_factory=dict)
    misconceptions: list = field(default_factory=list)

    @property
    def display_name(self) -> str:
        return f"{self.name} (synthetic)"

    def flags(self) -> list[str]:
        """Accommodation flags the teacher sees on the desk."""
        out = []
        if self.profile.has_iep:
            out.append("IEP")
        if self.profile.has_504_plan:
            out.append("504")
        if self.ses.english_language_learner:
            out.append("EL")
        return out

    def desk_tag(self) -> str:
        """Lines under the name on the desk (plotly text): scores, then plans and services in bold.
        M/R/S/W = math/reading/science/writing national percentile (same numbers as the desk lookup)."""
        sc = self.scores
        tag = f"M{sc.math} R{sc.reading}"
        if sc.science is not None and sc.writing is not None:
            tag += f" S{sc.science} W{sc.writing}"
        return tag + (f"<br><b>{' · '.join(self.flags())}</b>" if self.flags() else "")

    def reported_scores(self) -> dict:
        """What the teacher sees, in the way their school reports scores."""
        extra = {}
        if self.scores.science is not None:
            extra["Science (national percentile; shown only)"] = self.scores.science
        if self.scores.writing is not None:
            extra["Writing (national percentile; shown only)"] = self.scores.writing
        if self.school_type == "independent":
            return {"Math (ERB-style national percentile)": self.scores.math,
                    "Reading (ERB-style national percentile)": self.scores.reading, **extra}
        level = "Below Basic"
        for name, cut in cal.NAEP_MATH_LEVELS.items():
            if cal.NAEP_MATH_MEAN + cal.NAEP_MATH_SD * self.theta_math >= cut:
                level = name
        return {"Math (state-test style, national percentile)": self.scores.math,
                "Math achievement level (NAEP cut scores)": level,
                "Reading (state-test style, national percentile)": self.scores.reading, **extra}

    def to_flat_dict(self) -> dict:
        row = {"student_id": self.student_id, "name": self.display_name, "grade": self.grade,
               "age": self.age, "school_type": self.school_type, "desk_number": self.desk_number,
               "theta_math": self.theta_math, "theta_reading": self.theta_reading,
               "theta_science": self.theta_science, "theta_writing": self.theta_writing, "sport": self.sport,
               "synthetic": self.synthetic}
        for prefix, part in (("demo", self.demographics), ("score", self.scores),
                             ("ses", self.ses), ("profile", self.profile)):
            if part is not None:
                for k, v in asdict(part).items():
                    row[f"{prefix}_{k}"] = v
        return row


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------

def _weighted(rng: random.Random, pairs: list) -> str:
    return rng.choices([p[0] for p in pairs], weights=[p[1] for p in pairs])[0]


def _centered_shifts(groups: dict[str, bool], rates: dict, subject_index: int,
                     gaps: dict | None = None) -> tuple[float, float]:
    """Sum of group shifts (keeps the national average at 0) and the leftover variance.
    A group with gap g and share p: members are g*(1-p) below average, others g*p above.
    gaps: cal.GAPS_SD (math, reading) by default, or cal.GAPS_SD_DISPLAY (science, writing)."""
    gaps = cal.GAPS_SD if gaps is None else gaps
    shift, explained = 0.0, 0.0
    for g, member in groups.items():
        gap = gaps[g][subject_index]
        p = rates[g]
        if gap is None or p <= 0:
            continue
        shift += -gap * (1 - p) if member else gap * p
        explained += gap * gap * p * (1 - p)
    return shift, max(0.1, 1 - explained)


def generate_class(n_students: int = 24, seed: int | None = 42, school_type: str = "public",
                   grades: tuple[int, ...] | list[int] = (cal.DEFAULT_GRADE,),
                   rates: dict | None = None, levels: dict | None = None) -> list[Student]:
    """Make a class of synthetic students. Same seed → same class every time.
    grades: one grade, or several for a mixed-grade class (students are split evenly).
    levels: the school's own level from school_scores.levels_from_entry, {'math': (average, spread),
    'reading': (average, spread)} in SD units. The class is then shifted so its average equals the school's
    and its spread matches. Names, groups and the order of students stay the same as without it."""
    if school_type not in cal.SCHOOL_TYPES:
        raise ValueError(f"school_type must be one of {list(cal.SCHOOL_TYPES)}")
    st = dict(cal.SCHOOL_TYPES[school_type])
    if rates:
        st.update({k: v for k, v in rates.items() if v is not None})
    grades = sorted(set(grades)) or [cal.DEFAULT_GRADE]
    rng = random.Random(seed)
    nprng = np.random.default_rng(seed)
    name_rng = random.Random(None if seed is None else seed + 2000)   # names independent of everything else
    r = cal.MATH_READING_R
    z = nprng.multivariate_normal([0, 0], [[1, r], [r, 1]], size=n_students)
    # Science and writing (display only) use their own random draws, so adding them leaves
    # every math/reading level, group and name exactly as before for the same seed.
    sw_rng = np.random.default_rng(None if seed is None else seed + 3000)
    e_sw = sw_rng.standard_normal((n_students, 2))
    # science given math and reading: regression weights from the three correlations
    r_ms, r_rs = cal.MATH_SCIENCE_R, cal.READING_SCIENCE_R
    b_m, b_r = np.linalg.solve([[1, r], [r, 1]], [r_ms, r_rs])
    sci_resid = math.sqrt(max(0.0, 1 - (b_m * r_ms + b_r * r_rs)))
    r_rw = cal.READING_WRITING_R

    students, used = [], set()
    for i in range(n_students):
        frl = rng.random() < st["frl"]
        aid = st["aid"] is not None and rng.random() < st["aid"]
        ell = rng.random() < st["ell"]
        iep = rng.random() < st["iep"]
        p504 = (not iep) and rng.random() < st["plan_504"]
        groups = {"frl": frl, "ell": ell, "iep": iep}
        sm, vm = _centered_shifts(groups, st, 0)
        sr, vr = _centered_shifts(groups, st, 1)
        th_m = round(sm + math.sqrt(vm) * z[i, 0], 3)
        th_r = round(sr + math.sqrt(vr) * z[i, 1], 3)
        ss, vs = _centered_shifts(groups, st, 0, cal.GAPS_SD_DISPLAY)
        sw, vw = _centered_shifts(groups, st, 1, cal.GAPS_SD_DISPLAY)
        z_s = b_m * z[i, 0] + b_r * z[i, 1] + sci_resid * e_sw[i, 0]
        z_w = r_rw * z[i, 1] + math.sqrt(1 - r_rw ** 2) * e_sw[i, 1]
        th_s = round(ss + math.sqrt(vs) * z_s, 3)
        th_w = round(sw + math.sqrt(vw) * z_w, 3)

        gender = rng.choices(GENDER_CATEGORIES, weights=(0.486, 0.514))[0]   # NCES: ~51.4% male enrollment
        grade = grades[i % len(grades)]
        while True:
            first = _weighted(name_rng, first_names(grade, gender))
            last = _weighted(name_rng, NAMES["last"])
            if (first, last) not in used:
                used.add((first, last))
                break
        students.append(Student(
            student_id=f"{cal.ID_PREFIX}-{i + 1:04d}", name=f"{first} {last}", grade=grade,
            age=cal.AGE_FOR_GRADE[grade], school_type=school_type,
            theta_math=th_m, theta_reading=th_r, theta_science=th_s, theta_writing=th_w,
            scores=TestScores(reading=percentile(th_r), math=percentile(th_m),
                              science=percentile(th_s), writing=percentile(th_w)),
            ses=SocioeconomicInfo(free_reduced_lunch=frl, financial_aid=aid, english_language_learner=ell),
            profile=LearningProfile(has_iep=iep, has_504_plan=p504),
            demographics=Demographics(race_ethnicity=rng.choices(RACE_CATEGORIES, weights=RACE_WEIGHTS)[0],
                                      gender=gender),
        ))
    if levels:
        _match_school(students, levels)
    return students


def _match_school(students: list[Student], levels: dict) -> None:
    """Move the class so its average math and reading equal the school's, with the school's spread.
    Science follows the average of math and reading, writing follows reading (both display only)."""
    def fit(values, mu, sd):
        m = sum(values) / len(values)
        return [round(mu + sd * (v - m), 3) for v in values]
    have = {k: levels[k] for k in ("math", "reading") if k in levels}
    if not have:
        return
    mm, sm = have.get("math", have.get("reading"))
    mr, sr = have.get("reading", have.get("math"))
    cols = {"theta_math": (mm, sm), "theta_reading": (mr, sr), "theta_writing": (mr, sr),
            "theta_science": ((mm + mr) / 2, (sm + sr) / 2)}
    for attr, (mu, sd) in cols.items():
        vals = [getattr(s, attr) for s in students]
        if any(v is None for v in vals):
            continue
        for s, v in zip(students, fit(vals, mu, sd)):
            setattr(s, attr, v)
    for s in students:
        s.level_from_school = True
        s.scores = TestScores(reading=percentile(s.theta_reading), math=percentile(s.theta_math),
                              science=None if s.theta_science is None else percentile(s.theta_science),
                              writing=None if s.theta_writing is None else percentile(s.theta_writing))


if __name__ == "__main__":
    for s in generate_class(8, grades=(9, 10)):
        print(s.student_id, s.display_name, s.grade, s.flags(), s.reported_scores())
