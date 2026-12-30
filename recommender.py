"""
recommender.py — Suggest how to change an assignment for the biggest predicted
learning gain in ONE synthetic class.  (New in version 2.4.)

How it works, in plain language:
  1. List every change a teacher could make to the assignment (add scaffolding,
     add worked examples, give immediate feedback, add a word bank, make it one
     level easier or harder, ...).
  2. Run the SAME prediction rules (assignments.py) on the SAME students for every
     change and every combination of up to 3 changes.
  3. Rank them by the teacher's goal (see GOALS below).
  4. Robustness check: the model weights are assumptions, so each suggestion is
     re-tested 200 times with every weight shifted up to ±40% (the same method
     used for the "likely range"). A suggestion "holds up" only if it beats the
     original in at least 80% of those re-tests.

Version 4: the goal is to bring students closer to the 80% success target
(Rosenshine, 2012). The re-tests draw every sourced value from its published range
(calibration.RANGES). Only changes that move a number in the version 4 model are
tried: difficulty, scaffolding, worked examples, immediate feedback, group work, a
word bank, and (non-math subjects) the math load.

Nothing here changes how predictions are made. The AI is not used.
Suggestions are estimates from assumed rules, to support — not replace — the
teacher's judgment.

Run on the built-in sample:   python3 recommender.py

Version 3: also suggests defining technical vocabulary and lowering the math
demand of non-math tasks; reasons use the 80% success target from calibration.py.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from itertools import combinations

import pandas as pd

import calibration as cal
import subjects
from assignments import ASSIGNMENT_TYPES, Assignment, _jittered, predict_student
from students import Student

# ---------------- Settings you can change ----------------
# The team's values in assumptions.json:
MAX_CHANGES = int(cal.assume("max_changes"))       # the best plan uses at most this many changes
HOLDS_UP = cal.assume("suggestion_holds_up")         # share of re-tests a suggestion must win to "hold up"
WORTH_ADDING = cal.assume("worth_adding_change")     # an extra change must add at least this much more improvement
ROBUST_DRAWS = cal.UNCERTAINTY_DRAWS   # 200 re-tests, same as the likely range
ROBUST_SEED = 7                        # same seed as predict_class → repeatable

# The three ways to define "maximum learning gain for the class".
GOALS = {
    "average": "Whole class as close to 80% correct as possible (average)",
    "reach": f"Most students in the {round(100 * cal.assume('green_from'))}-{round(100 * cal.assume('blue_from'))}% zone",
    "lowest5": "The 5 students farthest from 80% move closest",
}
GOAL_UNITS = {"average": "points from 80%", "reach": "students in the zone", "lowest5": "points from 80%"}


def fmt(x: float, goal: str, sign: bool = False) -> str:
    """Whole students for the 'reach' goal, two decimals for points."""
    f = ("{:+.0f}" if sign else "{:.0f}") if goal == "reach" else ("{:+.1f}" if sign else "{:.1f}")
    return f.format(x)


def goal_score(gains: list[float], goal: str) -> float:
    """One number for the whole class: bigger is better."""
    if goal == "average":
        return sum(gains) / len(gains)
    if goal == "reach":
        return float(sum(g >= -10.0 for g in gains))        # students within 10 points of 80%
    if goal == "lowest5":
        low = sorted(gains)[:5]
        return sum(low) / len(low)
    raise ValueError(f"goal must be one of {list(GOALS)}")


# ---------------------------------------------------------------------------
# 1. The changes a teacher can make
# ---------------------------------------------------------------------------

@dataclass
class Change:
    setting: str     # which setting it changes (at most one change per setting in a plan)
    label: str       # what the teacher would do, in plain words
    edits: dict      # new values for the Assignment


def _misc_name(m: str) -> str:
    return cal.MISCONCEPTIONS[m][1]


def possible_changes(students: list[Student], a: Assignment) -> list[Change]:
    """Every single change worth trying for this assignment and this class.

    Not tried on purpose:
      * changing the skills (that changes WHAT is taught, not how);
      * switching to multiple choice (the guessing floor would raise "percent
        correct" without real learning, so it could fool the search);
      * reading load, steps, homework vs. class, internet: they are flags only in
        version 4 (no published size), so they cannot be ranked.
    """
    ch: list[Change] = []
    w = subjects.words(a.subject)
    if not a.scaffolded:
        ch.append(Change("scaffolded", w["scaffold_label"], {"scaffolded": True}))
    if not a.worked_examples:
        ch.append(Change("worked_examples", f"Add a {w['example']} before the {w['items']}",
                         {"worked_examples": True}))
    if a.feedback != "immediate":
        ch.append(Change("feedback", "Give immediate feedback (auto-check or check each answer in class)",
                         {"feedback": "immediate"}))
    if a.feedback == "none":
        ch.append(Change("feedback", "Provide an answer key at the end", {"feedback": "end"}))

    if a.difficulty > 1:
        ch.append(Change("difficulty", f"Make the {w['items']} one level easier (difficulty {a.difficulty} → "
                                       f"{a.difficulty - 1})", {"difficulty": a.difficulty - 1}))
    if a.difficulty < 5:
        ch.append(Change("difficulty", f"Make the {w['items']} one level harder (difficulty {a.difficulty} → "
                                       f"{a.difficulty + 1})", {"difficulty": a.difficulty + 1}))
    if not a.glossary and any(st.ses.english_language_learner for st in students):
        ch.append(Change("glossary", "Add a word bank / glossary of the technical terms", {"glossary": True}))
    if not subjects.pack(a.subject)["math_is_the_subject"] and a.math_demand > 1:
        ch.append(Change("math_demand", f"Lower the math load (give the formula or a worked calculation; math "
                                        f"demand {a.math_demand} → {a.math_demand - 1})",
                         {"math_demand": a.math_demand - 1}))
    if not a.group_work:
        ch.append(Change("group_work", "Have students work with a partner or group", {"group_work": True}))
    return _allowed(ch, a)


def _change_id(c: Change, a: Assignment) -> str:
    if c.setting == "feedback":
        return "feedback_immediate" if c.edits["feedback"] == "immediate" else "feedback_end"
    if c.setting == "difficulty":
        return "harder" if c.edits["difficulty"] > a.difficulty else "easier"
    return c.setting


def _allowed(changes: list[Change], a: Assignment) -> list[Change]:
    """Keep only the changes the subject file allows for this assignment type, in the subject file's wording.
    The list is set by the team in subject_packs/<subject>.json ("suggestions"). A subject file without a list
    allows every change (older files)."""
    rules = subjects.pack(a.subject).get("suggestions")
    if rules is None:
        return changes
    by_id = {r["change"]: r for r in rules}
    out = []
    for c in changes:
        r = by_id.get(_change_id(c, a))
        if r is None:
            continue
        allowed = r.get("allowed_for", [])
        if a.assignment_type not in allowed and not (a.assignment_type not in ASSIGNMENT_TYPES and "Custom" in allowed):
            continue
        out.append(replace(c, label=r["label"]) if r.get("label") else c)
    return out


def apply_changes(a: Assignment, changes: list[Change]) -> Assignment:
    edits: dict = {}
    for c in changes:
        for k, v in c.edits.items():
            if k == "targets_misconceptions":       # several misconception changes add up
                v = sorted(set(edits.get(k, a.targets_misconceptions)) | set(v))
            edits[k] = v
    return replace(a, name=f"{a.name} (suggested)", **edits)


def plan_from_labels(rec: dict, labels: list[str]) -> list[Change]:
    """The Change objects for the labels the teacher ticked (unknown labels are ignored)."""
    return [rec["options"][x] for x in labels if x in rec["options"]]


def check_choice(changes: list[Change]) -> str:
    """'' if the teacher's ticked changes can be combined, otherwise a plain-language problem."""
    settings = [c.setting for c in changes]
    dup = sorted({x for x in settings if settings.count(x) > 1})
    if dup:
        return "Pick only one change for: " + ", ".join(d.replace("_", " ") for d in dup) + "."
    return ""


def _compatible(changes) -> bool:
    settings = [c.setting for c in changes]
    return len(set(settings)) == len(settings)


# ---------------------------------------------------------------------------
# 2. Why a change helps — tied to the rules in assignments.py, with counts
# ---------------------------------------------------------------------------

def reason(c: Change, students: list[Student], a: Assignment, before: pd.DataFrame) -> str:
    n = len(students)
    avg_correct = before["pct_correct"].mean() * 100
    below = int((before["pct_correct"] < 0.5).sum())
    peak = f"{cal.MODEL_WEIGHTS['best_success_rate']:.0%}"
    each = cal.MODEL_WEIGHTS["support_each_sd"]
    if c.setting in ("scaffolded", "worked_examples"):
        what = "Scaffolding" if c.setting == "scaffolded" else "A worked example"
        return (f"{below} of {n} students are predicted below 50% correct. {what} helps students who are not yet "
                f"succeeding (Kalyuga et al., 2003); size {each:.2f} SD per support (Lortie-Forgues & Inglis, 2019).")
    if c.setting == "feedback":
        return (f"Immediate feedback counts as one support for every student ({each:.2f} SD; feedback effect "
                f"direction: Hattie & Timperley, 2007; size: Lortie-Forgues & Inglis, 2019).")
    if c.setting == "group_work":
        return f"Group work counts as one support for every student ({each:.2f} SD; Lortie-Forgues & Inglis, 2019)."
    if c.setting == "glossary":
        k = sum(s.ses.english_language_learner for s in students)
        return (f"{k} English learner(s) in the class. Word banks/glossaries were among the accommodations that "
                f"helped English learners in Kieffer et al. (2009); size {each:.2f} SD.")
    if c.setting == "difficulty":
        if c.edits["difficulty"] < a.difficulty:
            return (f"The class is predicted to get {avg_correct:.0f}% correct; the target is about {peak} "
                    f"(Rosenshine, 2012). Difficulty levels come from NAEP item statistics.")
        return (f"The class is predicted to get {avg_correct:.0f}% correct, above the {peak} target "
                f"(Rosenshine, 2012); a harder version gives more challenge.")
    if c.setting == "math_demand":
        k = sum(s.scores.math < 25 for s in students)
        return f"{k} of {n} students score below the 25th percentile in math; the math is not the point of this task."
    return ""


# ---------------------------------------------------------------------------
# 3. Search and robustness check
# ---------------------------------------------------------------------------

class Gains:
    """Predicted points from the 80% target, remembered so no student/assignment/re-test is computed twice in one
    search (the same numbers as calling predict_student each time). Make a new one for every search."""

    def __init__(self):
        self.memo: dict = {}

    def __call__(self, students, a, w=cal.MODEL_WEIGHTS) -> list[float]:
        # the name is a label only: "HW" and "HW (suggested)" with the same settings predict the same
        ka = tuple(tuple(v) if isinstance(v, list) else v for k, v in vars(a).items() if k != "name")
        seen = self.memo.setdefault((ka, id(w)), {})
        out = []
        for s in students:
            g = seen.get(s.student_id)
            if g is None:
                g = seen[s.student_id] = predict_student(s, a, w).expected_gain
            out.append(g)
        return out


def make_draws() -> list[dict]:
    """The 200 re-tests: every sourced value drawn from its published range, always the same draws."""
    rng = random.Random(ROBUST_SEED)
    return [_jittered(rng) for _ in range(ROBUST_DRAWS)]


def _robustness(students, base: Assignment, new: Assignment, goal: str, draws, gains: Gains) -> float:
    """Share of the re-tests (sourced values drawn from their ranges) in which `new` beats `base`."""
    wins = sum(goal_score(gains(students, new, w), goal) > goal_score(gains(students, base, w), goal)
               for w in draws)
    return wins / len(draws)


def _group_gaps(students, a) -> dict:
    """Average predicted % correct (points) of each support group minus everyone else (negative = behind)."""
    g = [100 * predict_student(s, a).pct_correct for s in students]
    out = {}
    for key, test in (("free/reduced lunch", lambda s: s.ses.free_reduced_lunch),
                      ("English learners", lambda s: s.ses.english_language_learner),
                      ("students with an IEP", lambda s: s.profile.has_iep)):
        yes = [x for x, s in zip(g, students) if test(s)]
        no = [x for x, s in zip(g, students) if not test(s)]
        if yes and no:
            out[key] = sum(yes) / len(yes) - sum(no) / len(no)
    return out


def recommend(students: list[Student], a: Assignment, goal: str = "average", draws: list[dict] | None = None,
              gains: Gains | None = None) -> dict:
    """draws, gains: given by grouping.py so a version search shares its work; leave them out otherwise.
    Returns a dict with:
       plan        — the best combination of up to MAX_CHANGES changes (or None)
       singles     — table: every single change on its own, best first
       best        — the suggested Assignment (or None)
       base_score / best_score, units, gaps_before / gaps_after
    """
    from assignments import predict_class          # local import keeps this file light
    if goal not in GOALS:
        raise ValueError(f"goal must be one of {list(GOALS)}")
    draws = make_draws() if draws is None else draws
    gains = Gains() if gains is None else gains
    before = predict_class(students, a, with_range=False)
    base_score = goal_score(gains(students, a), goal)
    options = possible_changes(students, a)

    # --- every single change on its own ---
    single_rows = []
    for c in options:
        new = apply_changes(a, [c])
        score = goal_score(gains(students, new), goal)
        single_rows.append(dict(change=c.label, setting=c.setting, improvement=score - base_score,
                                holds_up=_robustness(students, a, new, goal, draws, gains),
                                why=reason(c, students, a, before)))
    singles = pd.DataFrame(single_rows, columns=["change", "setting", "improvement", "holds_up", "why"])
    if len(singles):
        singles = singles.sort_values("improvement", ascending=False).reset_index(drop=True)

    # --- best combination of each size (1, 2, 3 changes) ---
    best_by_size = {}
    for k in range(1, MAX_CHANGES + 1):
        for combo in combinations(options, k):
            if not _compatible(combo):
                continue
            score = goal_score(gains(students, apply_changes(a, list(combo))), goal)
            if score - base_score > 1e-9 and (k not in best_by_size or score > best_by_size[k][1]):
                best_by_size[k] = (list(combo), score)

    # Prefer fewer changes: add a change only if it adds ≥ WORTH_ADDING more improvement,
    # and only if the bigger plan still holds up.
    plan, plan_score, plan_robust = None, base_score, 0.0
    for k in sorted(best_by_size):
        combo, score = best_by_size[k]
        if plan is not None and (score - base_score) < (plan_score - base_score) * (1 + WORTH_ADDING):
            continue
        robust = _robustness(students, a, apply_changes(a, combo), goal, draws, gains)
        if robust >= HOLDS_UP or plan is None:
            plan, plan_score, plan_robust = combo, score, robust

    best = apply_changes(a, plan) if plan else None
    return dict(
        goal=goal, units=GOAL_UNITS[goal], base_score=base_score,
        plan=[dict(change=c.label, setting=c.setting, why=reason(c, students, a, before))
              for c in plan] if plan else None,
        options={c.label: c for c in options},
        best=best, best_score=plan_score, holds_up=plan_robust,
        holds_up_ok=plan_robust >= HOLDS_UP,
        singles=singles,
        gaps_before=_group_gaps(students, a),
        gaps_after=_group_gaps(students, best) if best else None,
    )


def gap_sentences(rec: dict) -> list[str]:
    """Plain-language: does the suggested plan narrow or widen gaps between groups?"""
    out = []
    if not rec["gaps_after"]:
        return out
    for group, before in rec["gaps_before"].items():
        after = rec["gaps_after"][group]
        if abs(after - before) < 0.5:
            verdict = "about the same"
        elif (before < 0) != (after < 0):
            verdict = "this group moves from behind to ahead" if after > 0 else \
                      "this group moves from ahead to behind — check this"
        elif abs(after) < abs(before):
            verdict = "gap narrows"
        else:
            verdict = "gap widens — check this" if after < 0 else "this group moves further ahead"
        out.append(f"{group[0].upper() + group[1:]} vs. everyone else: {before:+.0f} → {after:+.0f} points of % correct ({verdict}).")
    return out


# ---------------------------------------------------------------------------
# Terminal version
# ---------------------------------------------------------------------------

def print_report(students, a: Assignment, goal: str = "average") -> dict:
    rec = recommend(students, a, goal)
    u = rec["units"]
    print(f"\nSUGGESTIONS for '{a.name}'  —  goal: {GOALS[goal]}")
    print(f"Now: {fmt(rec['base_score'], goal)} {u}")
    if not rec["plan"]:
        print("No change in the list is predicted to help this class. The assignment already fits well.")
    else:
        print(f"With the suggested changes: {fmt(rec['best_score'], goal)} {u} "
              f"({fmt(rec['best_score'] - rec['base_score'], goal, sign=True)}); "
              f"beats the original in {rec['holds_up']:.0%} of 200 re-tests"
              + ("" if rec["holds_up_ok"] else "  ** uncertain — use with care **"))
        for i, p in enumerate(rec["plan"], 1):
            print(f"  {i}. {p['change']}\n     Why: {p['why']}")
        for line in gap_sentences(rec):
            print("  " + line)
    print("\nEach change on its own:")
    t = rec["singles"].copy()
    t["improvement"] = t["improvement"].round(2)
    t["holds_up"] = (t["holds_up"] * 100).round(0).astype(int).astype(str) + "%"
    with pd.option_context("display.width", 200, "display.max_colwidth", 70):
        print(t[["change", "improvement", "holds_up"]].to_string(index=False))
    return rec


if __name__ == "__main__":
    import main as samples
    from students import generate_class
    cls = generate_class(samples.N_STUDENTS, seed=samples.SEED, school_type=samples.SCHOOL_TYPE)
    for g in GOALS:
        print_report(cls, samples.ORIGINAL, g)
