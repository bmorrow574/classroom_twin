"""
calibration.py — Every number MIRROR is built on, in one place, with its source.

Version 4 rule ("cite, fit, or remove"): every number that changes a prediction
either (a) comes from a published source named next to it, or (b) was fitted by
us from public data (tools/fit_kdd.py), or (c) was removed. Numbers that are
display choices or teacher settings (not claims about students) are marked
[SETTING]. Nothing comes from real students at your school.

The full explanation for the team is in MIRROR_v4_how_it_works.docx.
If you change a number, rerun:  python3 main.py   and   python3 validate.py
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

# ---------------------------------------------------------------------------
# 0. ASSUMPTIONS — values with no published source, set by the team in assumptions.json.
#    Nothing in the code may set these; if the sheet is missing or a value is out of range,
#    MIRROR stops instead of guessing.
# ---------------------------------------------------------------------------
ASSUMPTIONS_FILE = Path(__file__).with_name("assumptions.json")


class AssumptionError(RuntimeError):
    pass


def _load_assumptions() -> dict:
    if not ASSUMPTIONS_FILE.exists():
        raise AssumptionError("assumptions.json is missing from the classroom_twin folder. MIRROR will not run "
                              "without it, because it will not guess the values your team sets there.")
    rows = json.loads(ASSUMPTIONS_FILE.read_text())["assumptions"]
    out = {}
    for r in rows:
        lo, hi = r["allowed"]
        v = r["value"]
        if not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise AssumptionError(f"assumptions.json: '{r['id']}' is {v!r}; it must be a number from {lo} to {hi}.")
        out[r["id"]] = r
    return out


ASSUMPTIONS = _load_assumptions()
NOTED_ASSUMPTIONS = json.loads(ASSUMPTIONS_FILE.read_text()).get("not_numbers_but_still_assumptions", [])


def assume(key: str) -> float:
    """The team's value for one assumption (KeyError if the sheet doesn't define it)."""
    if key not in ASSUMPTIONS:
        raise AssumptionError(f"assumptions.json has no '{key}'. Add it to the sheet; the code may not set it.")
    return float(ASSUMPTIONS[key]["value"])

# ---------------------------------------------------------------------------
# Grades  [SETTING]
# ---------------------------------------------------------------------------
GRADES = tuple(range(6, 13))      # grades a teacher can choose
DEFAULT_GRADE = 9
GRADE_LABEL = "Grade 9"
ID_PREFIX = "S"                   # student IDs look like S-0001 (S = synthetic)
AGE_FOR_GRADE = {g: g + 5 for g in GRADES}   # usual US age at the start of the year (grade 9 → 14)

# Math courses a teacher can pick from grade 6 up  [SETTING]
MATH_COURSES = ("Grade 6 Math", "Grade 7 Math", "Grade 8 Math", "Algebra I", "Geometry",
                "Algebra II", "Trigonometry", "Precalculus", "Calculus")

# ---------------------------------------------------------------------------
# Algebra skills and misconceptions  (labels only — they no longer change any
# prediction in version 4; the AI still tags them so the teacher sees them)
# ---------------------------------------------------------------------------
SKILLS = {
    "integers":               ("Operations with integers", 0.0),
    "fractions":              ("Fractions and rational numbers", 0.0),
    "proportional_reasoning": ("Ratios and proportional reasoning", 0.0),
    "expressions":            ("Writing/simplifying expressions", 0.0),
    "linear_equations":       ("Solving linear equations", 0.0),
    "graphing_lines":         ("Slope and graphing lines", 0.0),
    "exponents":              ("Exponents", 0.0),
    "systems":                ("Systems of equations", 0.0),
}
MISCONCEPTIONS = {
    "neg_times_neg":          ("integers", "Thinks a negative times a negative is negative"),
    "subtract_negative":      ("integers", "Treats subtracting a negative as ordinary subtraction"),
    "add_denominators":       ("fractions", "Adds fractions by adding tops and bottoms"),
    "bigger_denominator":     ("fractions", "Thinks a bigger denominator means a bigger fraction"),
    "additive_ratio":         ("proportional_reasoning", "Adds instead of multiplying to scale a ratio"),
    "distribute_first_term":  ("expressions", "Distributes to only the first term in parentheses"),
    "combine_unlike_terms":   ("expressions", "Combines unlike terms (3x + 2 = 5x)"),
    "one_side_only":          ("linear_equations", "Does an operation to only one side of an equation"),
    "equals_means_answer":    ("linear_equations", "Reads '=' as 'the answer is' instead of 'balanced'"),
    "slope_run_over_rise":    ("graphing_lines", "Computes slope as run over rise"),
    "intercept_mixup":        ("graphing_lines", "Confuses the x- and y-intercepts"),
    "exponent_as_multiply":   ("exponents", "Treats 2^3 as 2 x 3"),
    "negative_exponent_sign": ("exponents", "Thinks a negative exponent makes a number negative"),
    "systems_one_equation":   ("systems", "Solves one equation and stops"),
}

# ---------------------------------------------------------------------------
# 1. WHO IS IN THE CLASS — synthetic students
# ---------------------------------------------------------------------------
# Every student gets a hidden "level" in math and in reading, measured in
# standard deviations (SD) from the national average for their grade
# (0 = average, +1 = one SD above). Group gaps come from NAEP 2013, Grade 8.
NAEP_MATH_SD = 37        # NCES Digest 2019, Table 222.77 (Grade 8 math SD, 2013)
NAEP_READING_SD = 34     # NCES (2015) Mapping State Proficiency Standards onto NAEP Scales (Grade 8 reading SD)
NAEP_MATH_MEAN = 285     # NCES Digest 2019, Table 222.77 (Grade 8 math average, 2013)

# Score gaps in NAEP points (not-in-group minus in-group), Grade 8, 2013.
GAPS_POINTS = {
    #           math  reading
    "frl":  (27, None),  # math: NSB Science & Engineering Indicators 2018, Table 1-1 (297 vs 270).
                         # Reading gap by student lunch eligibility was not found → not applied.
    "ell":  (41, 45),    # math: NCES Digest 2019 Table 222.12 (287 vs 246); reading: Table 221.12 (270 vs 225)
    "iep":  (40, 40),    # math: Table 222.12 (289 vs 249); reading: Table 221.12 (272 vs 232)
}
GAPS_SD = {g: (m / NAEP_MATH_SD, None if r is None else r / NAEP_READING_SD)
           for g, (m, r) in GAPS_POINTS.items()}

# How strongly math and reading go together for the same student.
MATH_READING_R = 0.55    # Singer & Strasser (2017), School Psychology Quarterly 32(4):435-448 (meta-analysis, r = .55)

# ---------------------------------------------------------------------------
# 1b. SCIENCE AND WRITING — shown on the desk only, NEVER used in a prediction
# ---------------------------------------------------------------------------
# Teachers usually see science and writing scores too, so each synthetic student also
# gets a science and a writing level (SD units, 0 = national average). Predictions for
# science and writing assignments still use math and reading (subjects.THETA_FROM).
# NAEP did not test science or writing in 2013, so the nearest Grade 8 years are used.
NAEP_SCIENCE_SD = 34     # NCES Digest 2018, Table 223.10 (Grade 8 science SD, 2015)
NAEP_WRITING_SD = 35     # NCES Digest 2013, Table 224.60 (Grade 8 writing SD, 2011)

# Score gaps in NAEP points (not-in-group minus in-group), Grade 8.
GAPS_POINTS_DISPLAY = {
    #          science writing
    "frl":  (27, 27),    # science 2015: 167 vs 140 (NSB Science & Engineering Indicators 2018, Appendix Table 1-3);
                         # writing 2011: 161 vs 134 (NCES Digest 2013, Table 224.60)
    "ell":  (47, 44),    # science 2015: 157 vs 110 (NCES Digest 2018, Table 223.10);
                         # writing 2011: 152 vs 108 (ELL 108: Nation's Report Card, Writing 2011 Grade 8;
                         # non-ELL 152: as reported by Education Week, Sept 2012)
    "iep":  (34, 41),    # science 2015: 158 vs 124 (Digest 2018, Table 223.10; NAEP's "students with
                         # disabilities" includes 504-only students, same group as the math/reading gaps);
                         # writing 2011: students with disabilities 113 (Nation's Report Card, Writing 2011).
                         # The not-disabled average was not published, so we derived it from the overall
                         # average 150 and the 10% of assessed students with disabilities:
                         # (150 - 0.102 * 113) / 0.898 = 154 -> gap 41.
}
GAPS_SD_DISPLAY = {g: (s / NAEP_SCIENCE_SD, w / NAEP_WRITING_SD) for g, (s, w) in GAPS_POINTS_DISPLAY.items()}

# How strongly science and writing go with math and reading for the same student.
# NAEP tests each student in only one subject, so it cannot give these; they come from other
# large studies. They are from different tests, so treat the resulting scores as approximate.
READING_SCIENCE_R = 0.82   # Cromley (2009), Reading Psychology 30(2):89-118 (PISA 2006, student level, r = .819)
MATH_SCIENCE_R = 0.63      # Wang & Ma, Athens Journal of Education (TIMSS 1995, Grade 7, mean of 35 countries, r = .63)
READING_WRITING_R = 0.44   # Kim, Wolters & Lee (2024), Review of Educational Research 94(3):311-342
                           # (meta-analysis: reading comprehension with written composition, r = .44)
# Writing is linked to math only through reading (no math-writing source was found);
# science and writing are linked to each other only through math and reading.

# NAEP Grade 8 math achievement-level cut scores (NAGB). Converted to SD units for display.
NAEP_MATH_LEVELS = {"Basic": 262, "Proficient": 299, "Advanced": 333}

# How common each group is.
# SAT means by school type, 2017 (College Board, as reported by NCEA, "2017 SAT Scores"):
# public ERW 527 / Math 517; independent ERW 570 / Math 590. Converted to SD units through College Board's
# nationally representative percentiles (school_scores.py): reading 0.37 SD, math 0.69 SD. Most
# independent-school students take the SAT and many public-school students do not, so this gap is the
# UPPER end of the range; the lower end is 0 (no difference).
SAT_INDEPENDENT_GAP_SD = {"reading": 0.369, "math": 0.687}

SCHOOL_TYPES = {
    "public": dict(
        label="Public school",
        frl=0.533,        # NCES Digest 2023, Table 204.10 (2022-23: 53.3% eligible for free/reduced lunch)
        ell=0.106,        # NCES Condition of Education 2024 (fall 2021: 10.6% English learners)
        iep=0.15,         # NCES Condition of Education 2024 (2022-23: 15% served under IDEA)
        plan_504=0.03,    # OCR Civil Rights Data Collection 2020-21 (3% served only under Section 504)
        aid=None,
        math_shift=(0.0, 0.0),
        score_label="State end-of-grade / end-of-course style score",
    ),
    "independent": dict(
        label="Independent school",
        frl=0.0,          # independent schools do not use the lunch program
        aid=0.262,        # NAIS 2024-25: median 26.2% of students receive financial aid (shown only; no
                          # source links aid to achievement, so it does NOT change predictions)
        # No national independent-school source found: the team sets these in assumptions.json.
        ell=assume("independent_ell_rate"), iep=assume("independent_iep_rate"),
        plan_504=assume("independent_504_rate"),
        # Independent-school students start between the national average (0) and the SAT gap between
        # independent- and public-school test takers (MODEL_WEIGHTS / RANGES below). Used only when the
        # school has not entered its own SAT/ACT/ERB results (school_scores.py), which replace it.
        math_shift=(0.0, SAT_INDEPENDENT_GAP_SD["math"]),
        score_label="ERB-style national percentile",
    ),
}

# Annual growth in SD units between grades (Bloom, Hill, Black & Lipsey, 2008,
# Journal of Research on Educational Effectiveness 1(4):289-328, Table 3, nationally normed tests).
# Used ONLY when a student's grade differs from the course's grade (mixed-grade classes).
GROWTH = {
    "math":    {(5, 6): 0.41, (6, 7): 0.30, (7, 8): 0.32, (8, 9): 0.22, (9, 10): 0.25, (10, 11): 0.14, (11, 12): 0.01},
    "reading": {(5, 6): 0.32, (6, 7): 0.23, (7, 8): 0.26, (8, 9): 0.24, (9, 10): 0.19, (10, 11): 0.19, (11, 12): 0.06},
}


def growth_between(subject: str, from_grade: int, to_grade: int) -> float:
    """SD of growth from one grade to another (negative if going down)."""
    if from_grade == to_grade:
        return 0.0
    lo, hi = sorted((from_grade, to_grade))
    total = sum(GROWTH[subject].get((g, g + 1), 0.0) for g in range(lo, hi))
    return total if to_grade > from_grade else -total


# ---------------------------------------------------------------------------
# 2. HOW HARD THE ASSIGNMENT IS — NAEP item statistics
# ---------------------------------------------------------------------------
# NAEP 2022 Grade 8 mathematics, Algebra content area, 70 items with published
# 3-parameter IRT item statistics. Items were split into five equal groups by
# difficulty (b); the median b of each group is MIRROR's difficulty level 1-5.
DIFFICULTY_B = {1: -0.92, 2: -0.20, 3: 0.43, 4: 1.03, 5: 1.46}
NAEP_A = 0.90            # median discrimination of the same 70 items
NAEP_D = 1.7             # standard IRT scaling constant
MC_GUESS = 0.16          # median guessing parameter (c) of the multiple-choice items

# ---------------------------------------------------------------------------
# 3. WHAT CHANGES A STUDENT'S CHANCE — each with a published or fitted size
# ---------------------------------------------------------------------------
KDD_FIT = Path(__file__).with_name("data") / "kdd_fit.json"


def _kdd(key: str, default: float) -> float:
    try:
        return float(json.loads(KDD_FIT.read_text())[key])
    except Exception:
        return default


def during_unit_success(skills: list[str]) -> float:
    """See _during_unit_success. Remembered per set of skills: the version search asks for it over a million times,
    and reopening the file each time made "Suggest versions" take minutes on the online app."""
    return _during_unit_success(tuple(skills))


@lru_cache(maxsize=None)
def _during_unit_success(skills: tuple) -> float:
    """Share of first tries that were right DURING the unit (tries 1-3), averaged over the assignment's skills.
    Fitted by MIRROR from KDD Cup 2010 Algebra I tutor logs (data/kdd_fit.json, "early_success"). Skills not in
    the data use the average over all fitted skills."""
    try:
        early = json.loads(KDD_FIT.read_text())["early_success"]
    except Exception:
        return 0.65                                   # Koedinger et al. (2023): median accuracy after instruction
    vals = [early[k] for k in skills if k in early] or list(early.values())
    return sum(vals) / len(vals)


MODEL_WEIGHTS = {
    # Graded test or quiz vs. ungraded work. NAEP is a no-stakes test, so students try
    # harder when it counts. Wise & DeMars (2005), Educational Assessment 10(1):1-17: d ≈ 0.6.
    "graded_boost_sd":     0.60,
    # Topic not yet fully practiced. Fitted by us from KDD Cup 2010 (Carnegie Learning) logs:
    # first-try success rises 0.405 log-odds from tries 1-3 to tries 7-11 (same students).
    "untaught_logit":      _kdd("pooled_logit_rise", 0.405),
    # Practice on the content an assignment builds on ("Already taught" list). Each practice opportunity
    # raises first-try success by a fixed step on the log-odds scale. Fitted from the same KDD Cup 2010
    # logs: the rise above happens over 7 tries (tries 1-3 vs. 7-11), so one try = rise / 7.
    # Koedinger et al. (2023), PNAS 120(13):e2221311120, find the same kind of steady per-try gain
    # across 27 datasets (about 65% -> 80% correct in about 7 practice opportunities).
    "practice_logit_per_opp": _kdd("pooled_logit_rise", 0.405) / 7,
    # Each support that fits the student (scaffolding, worked example, immediate feedback,
    # group work, word bank for English learners). Lortie-Forgues & Inglis (2019),
    # Educational Researcher 48(3):158-166: average effect in 141 large school RCTs = 0.06 SD.
    "support_each_sd":     0.06,
    # All supports together are capped at 0.20 SD — Kraft (2020), Educational Researcher
    # 49(4):241-253: 0.20 SD or more is a "large" effect for a school intervention.
    "support_cap_sd":      0.20,
    # Independent school (no school results entered): middle of the range in RANGES.
    "independent_shift_sd": SAT_INDEPENDENT_GAP_SD["math"] / 2,
    "independent_reading_shift_sd": SAT_INDEPENDENT_GAP_SD["reading"] / 2,
    # Target success rate (Rosenshine, 2012, American Educator 36(1):12-39: about 80%).
    "best_success_rate":   0.80,
}

# Every prediction is rerun UNCERTAINTY_DRAWS times with each value drawn from its
# published range; the 10th-90th percentile of those runs is the "likely range".
RANGES = {
    "graded_boost_sd":      (0.08, 0.60),   # low end: Braun, Kirsch & Yamamoto (2011), Teachers College
                                            # Record 113(11) — NAEP money incentives, 0.08-0.25 SD
    "untaught_logit":       (_kdd("pooled_logit_rise", 0.405), _kdd("pooled_logit_rise_test", 0.655)),
    "practice_logit_per_opp": (_kdd("pooled_logit_rise", 0.405) / 7, _kdd("pooled_logit_rise_test", 0.655) / 7),
    "support_each_sd":      (0.00, 0.12),   # Lortie-Forgues & Inglis: average 0.06, many near zero
    "independent_shift_sd": (0.0, SAT_INDEPENDENT_GAP_SD["math"]),
    "independent_reading_shift_sd": (0.0, SAT_INDEPENDENT_GAP_SD["reading"]),
}
UNCERTAINTY_DRAWS = 200

# "How long have students worked with it?" -> class days -> practice opportunities.
# All of these are the team's values in assumptions.json (no published conversion exists).
PRACTICE_CAP = assume("practice_cap")
PRACTICE_PER_DAY = assume("practice_per_class_day")
PRACTICE_DAYS = {
    "Introduced in the last few days": assume("class_days_few_days"),
    "About 1 week": assume("class_days_one_week"),
    "2–3 weeks": assume("class_days_two_three_weeks"),
    "About a month": assume("class_days_month"),
    "More than a month": assume("class_days_more_than_month"),
    "Taught in an earlier year": assume("class_days_earlier_year"),
}


def practice_opps(durations: list[str]) -> float:
    """Average practice opportunities across the 'Already taught' topics (each capped). 0 if none."""
    opps = [min(PRACTICE_CAP, PRACTICE_DAYS[d] * PRACTICE_PER_DAY) for d in durations if d in PRACTICE_DAYS]
    return round(sum(opps) / len(opps), 2) if opps else 0.0
# The single "best guess" for each ranged value is the MIDDLE of its range, so the
# best guess always sits inside the likely range:
#   graded test (0.08 + 0.60) / 2 = 0.34 SD; not-yet-practiced (0.405 + 0.655) / 2 = 0.53 log-odds.
# Where in the range is set by the team (assumptions.json: best_guess_position; 0.5 = middle).
for _k, (_lo, _hi) in RANGES.items():
    MODEL_WEIGHTS[_k] = _lo + assume("best_guess_position") * (_hi - _lo)

# Where each number comes from (shown in the app and in the team document).
WEIGHT_SOURCES = {
    "graded_boost_sd": ("SOURCE", "Wise & DeMars (2005), Educational Assessment 10(1):1-17 (d ≈ 0.59); "
                                  "low end Braun, Kirsch & Yamamoto (2011), Teachers College Record 113(11)."),
    "untaught_logit": ("FITTED", "Fitted by MIRROR from KDD Cup 2010 Algebra data (tools/fit_kdd.py): "
                                 "0.405 log-odds in 2005-07, 0.655 in 2008-09."),
    "practice_logit_per_opp": ("FITTED", "Fitted by MIRROR from KDD Cup 2010 Algebra data (tools/fit_kdd.py): "
                                         "0.058-0.094 log-odds per practice opportunity (the data stop at try 11). "
                                         "Same pattern: Koedinger et al. (2023), PNAS 120(13). Days are converted "
                                         "to opportunities by the team's values in assumptions.json."),
    "support_each_sd": ("SOURCE", "Lortie-Forgues & Inglis (2019), Educational Researcher 48(3):158-166."),
    "support_cap_sd": ("SOURCE", "Kraft (2020), Educational Researcher 49(4):241-253."),
    "independent_shift_sd": ("SOURCE", "SAT 2017 by school type, math: public 517 vs. independent 590 (College "
                                       "Board via NCEA), converted with College Board's nationally "
                                       "representative percentiles. Range 0 to 0.69 SD."),
    "independent_reading_shift_sd": ("SOURCE", "SAT 2017 by school type, Evidence-Based Reading and Writing: "
                                               "public 527 vs. independent 570 (College Board via NCEA), "
                                               "converted the same way. Range 0 to 0.37 SD."),
    "best_success_rate": ("SOURCE", "Rosenshine (2012), Principles of Instruction, American Educator 36(1):12-39."),
}

# Removed in version 4 (no published size could be found):
REMOVED = [
    "math anxiety and self-efficacy adjustments", "misconception penalty", "group work × sense of belonging",
    "persistence and help-seeking", "one adult at home", "IEP without scaffolding", "attendance and chance of finishing",
    "reading-load and vocabulary penalties (now flags only)", "gain fall-off width around 80%",
    "skill-by-skill knowledge and skill difficulty offsets",
]

# Columns used ONLY to audit fairness — never prediction inputs.
EQUITY_COLUMNS = ("race_ethnicity", "gender", "frl", "ell", "iep")
