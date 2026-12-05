"""
tools/fit_kdd.py — Fit MIRROR's practice-learning numbers from real student data.  (New in version 4.)

DATA: KDD Cup 2010 Educational Data Mining Challenge (Carnegie Learning Cognitive Tutor logs).
Cite as: Stamper, J., Niculescu-Mizil, A., Ritter, S., Gordon, G.J., & Koedinger, K.R. (2010).
[Data set name]. [Challenge/Development] data set from KDD Cup 2010 Educational Data Mining Challenge.
Find it at http://pslcdatashop.web.cmu.edu/KDDCup/downloads.jsp

WHAT IT MEASURES: for each Algebra I skill, how much first-try success rises with practice, comparing the SAME
students with themselves (tries 1-3 vs. tries 7-11, students with at least 11 tries). MIRROR uses this rise for
"has this topic been taught yet?".

WHY NOT A REGRESSION: a first version fitted the Additive Factors Model (log-odds = student + skill +
rate x practice). It failed the 2008-09 test and gave negative learning rates for two skills, because the tutor
gives extra problems to students who haven't mastered a skill, so heavy practice is mixed up with struggling.
The same-student comparison avoids that.

FIT on Algebra I 2005-06 and 2006-07; TEST on Algebra I 2008-09 (students and a year the fit never saw).

RUN:  python3 tools/fit_kdd.py FOLDER_WITH_THE_KDD_ZIP_FILES
      (needs algebra_2005_2006.zip, algebra_2006_2007.zip, algebra_2008_2009.zip; writes data/kdd_fit.json)
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

# --- Which tutor units / skill tags count as which MIRROR skill. Reviewable on purpose. ---------------------
UNIT_TO_SKILL = {
    r"^ES_0[1-7]$": "linear_equations",                 # Equation Solving units
    r"^RATIO-PROPORTION$": "proportional_reasoning",
    r"^(EXPONENTS|EXPT-.*|SCI-NOTATION)$": "exponents",
    r"^(LINEAR-SYSTEMS-SOLVING|INEQUALITY-SYSTEMS-SOLVING)$": "systems",
    r"^(LINEAR-INEQUALITY-GRAPHING|GENERAL-LINEAR-FORM|GLF-MODELING)$": "graphing_lines",
    r"^(POLYNOMIAL-ARITHMETIC_ES|RATIONAL-EXPRESSIONS_ES)$": "expressions",
}
KC_TO_SKILL = [   # used for rows whose unit isn't listed above (mostly the coded CTA1_ units)
    (r"placing points|axis bounds|axis intervals|labelling the axes|coordinate point|slope|intercept", "graphing_lines"),
    (r"proportion|ratio", "proportional_reasoning"),
    (r"fraction", "fractions"),
    (r"write expression|combine-like-terms|\bCLT\b|distribute", "expressions"),
    (r"remove (positive|negative) coefficient|remove constant|eliminate parens|isolate", "linear_equations"),
]
FIT_FILES = ["algebra_2005_2006", "algebra_2006_2007"]
TEST_FILE = "algebra_2008_2009"
OPP_CAP = 60          # practice counts above this are treated as 60 (few students get that far)
COLS = ["Anon Student Id", "Problem Hierarchy", "Step Start Time", "Correct First Attempt", "KC(Default)"]


def skill_of(unit: str, kc: str) -> str | None:
    for pat, skill in UNIT_TO_SKILL.items():
        if isinstance(unit, str) and re.match(pat, unit):
            return skill
    first = (kc or "").split("~~")[0]
    for pat, skill in KC_TO_SKILL:
        if re.search(pat, first, re.I):
            return skill
    return None


def load(folder: Path, name: str, max_students: int | None = None) -> pd.DataFrame:
    with zipfile.ZipFile(folder / f"{name}.zip") as z:
        member = next(n for n in z.namelist() if n.endswith("_train.txt"))
        parts = []
        with z.open(member) as f:
            for chunk in pd.read_csv(f, sep="\t", usecols=lambda c: c in COLS, dtype=str, chunksize=1_000_000):
                parts.append(chunk)
                if max_students and chunk["Anon Student Id"].nunique() and \
                        pd.concat(parts)["Anon Student Id"].nunique() > max_students * 1.2:
                    break
    d = pd.concat(parts, ignore_index=True)
    if "KC(Default)" not in d:
        d["KC(Default)"] = ""
    d["unit"] = d["Problem Hierarchy"].str.extract(r"Unit ([^,]+)", expand=False)
    d["skill"] = [skill_of(u, k) for u, k in zip(d["unit"], d["KC(Default)"].fillna(""))]
    d = d.dropna(subset=["skill", "Correct First Attempt"])
    if max_students:
        keep = d["Anon Student Id"].drop_duplicates().iloc[:max_students]
        d = d[d["Anon Student Id"].isin(keep)]
    d["y"] = d["Correct First Attempt"].astype(float).astype(int)
    d["student"] = name + ":" + d["Anon Student Id"]
    d = d.sort_values(["student", "Step Start Time"])
    d["opp"] = d.groupby(["student", "skill"]).cumcount().clip(upper=OPP_CAP)   # practice before this step
    return d[["student", "skill", "opp", "y", "Step Start Time"]]


EARLY = (0, 2)     # a student's 1st-3rd tries on a skill
LATER = (6, 10)    # the same student's 7th-11th tries
MIN_TRIES = 11     # only students who practiced the skill at least this many times (same students in both)


def cohort_rise(d: pd.DataFrame) -> pd.DataFrame:
    """For each skill: first-try success on early vs. later tries, for the SAME students.
    Comparing students with themselves avoids the tutor's mastery-learning bias (strugglers get more problems)."""
    tries = d.groupby(["student", "skill"])["opp"].transform("max") + 1
    c = d[tries >= MIN_TRIES]
    early = c[c["opp"].between(*EARLY)].groupby(["skill", "student"])["y"].mean()
    later = c[c["opp"].between(*LATER)].groupby(["skill", "student"])["y"].mean()
    both = pd.concat([early.rename("early"), later.rename("later")], axis=1).dropna()
    out = both.groupby("skill").agg(students=("early", "size"), early=("early", "mean"), later=("later", "mean"))
    clip = lambda x: x.clip(0.01, 0.99)
    out["logit_rise"] = np.log(clip(out["later"]) / (1 - clip(out["later"]))) - \
        np.log(clip(out["early"]) / (1 - clip(out["early"])))
    return out


def main(folder: Path):
    fit = pd.concat([load(folder, f) for f in FIT_FILES], ignore_index=True)
    test = load(folder, TEST_FILE, max_students=3000)
    a, b = cohort_rise(fit), cohort_rise(test)
    t = a.join(b, lsuffix="_fit", rsuffix="_test", how="left")
    print(f"fit: {len(fit):,} steps, {fit['student'].nunique():,} students; test: {test['student'].nunique():,} students")
    print(t.round(3).to_string())
    ok = t.dropna()
    same_dir = int(((ok["logit_rise_fit"] > 0) == (ok["logit_rise_test"] > 0)).sum())
    corr = float(np.corrcoef(ok["logit_rise_fit"], ok["logit_rise_test"])[0, 1]) if len(ok) > 2 else float("nan")
    print(f"TEST 2008-09: rise has the same direction in {same_dir} of {len(ok)} skills; correlation {corr:.2f}")
    # Per-skill rises did NOT replicate across years (see printout), so MIRROR uses one pooled rise for all skills,
    # with the fit-years value as the estimate and the test-year value as the other end of its range.
    pool = lambda df: float((df["logit_rise"] * df["students"]).sum() / df["students"].sum())
    pooled_fit, pooled_test = pool(a), pool(b.dropna())
    print(f"POOLED rise (log-odds): fit years {pooled_fit:.3f}, test year {pooled_test:.3f}")
    out = dict(
        pooled_logit_rise=round(pooled_fit, 3), pooled_logit_rise_test=round(pooled_test, 3),
        per_skill_replicates=False,
        source="KDD Cup 2010 (Stamper et al., 2010); Algebra I 2005-06 + 2006-07 fit, 2008-09 test",
        method=(f"Same-student comparison: students with >= {MIN_TRIES} tries on a skill; first-try success on tries "
                f"{EARLY[0]+1}-{EARLY[1]+1} vs. tries {LATER[0]+1}-{LATER[1]+1}; change on the log-odds scale."),
        practice_logit_rise={k: round(float(v), 3) for k, v in a["logit_rise"].items()},
        early_success={k: round(float(v), 3) for k, v in a["early"].items()},
        later_success={k: round(float(v), 3) for k, v in a["later"].items()},
        students_per_skill={k: int(v) for k, v in a["students"].items()},
        test_logit_rise={k: (None if pd.isna(v) else round(float(v), 3)) for k, v in b["logit_rise"].items()},
        test_same_direction=f"{same_dir} of {len(ok)}", test_correlation=round(corr, 3),
        fit_students=int(fit["student"].nunique()), test_students=int(test["student"].nunique()),
        unit_to_skill=UNIT_TO_SKILL, kc_to_skill=KC_TO_SKILL,
    )
    Path("data").mkdir(exist_ok=True)
    Path("data/kdd_fit.json").write_text(json.dumps(out, indent=2))
    print("wrote data/kdd_fit.json")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 tools/fit_kdd.py FOLDER_WITH_KDD_ZIPS")
    main(Path(sys.argv[1]))
