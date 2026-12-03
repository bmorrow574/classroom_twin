"""
recommender.py — Suggest how to change an assignment for the biggest predicted
learning gain in ONE synthetic class.  (New in version 2.4.)

How it works, in plain language:
  1. List every change a teacher could make to the assignment (add scaffolding,
     add worked examples, give immediate feedback, target a misconception the
     class holds, simplify the wording, make it one level easier or harder, ...).
  2. Run the SAME prediction rules (assignments.py) on the SAME students for every
     change and every combination of up to 3 changes.
  3. Rank them by the teacher's goal (see GOALS below).
  4. Robustness check: the model weights are assumptions, so each suggestion is
     re-tested 200 times with every weight shifted up to ±40% (the same method
     used for the "likely range"). A suggestion "holds up" only if it beats the
     original in at least 80% of those re-tests.

Nothing here changes how predictions are made. The AI is not used.
Suggestions are estimates from assumed rules, to support — not replace — the
teacher's judgment.

Run on the built-in sample:   python3 recommender.py

Version 3: also suggests defining technical vocabulary and lowering the math
demand of non-math tasks; reasons use the 80% success target from calibration.py.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations

import pandas as pd

import calibration as cal
import subjects
from assignments import Assignment, _jittered, predict_student
from students import Student

# ---------------- Settings you can change ----------------
MAX_CHANGES = 3            # the best plan uses at most this many changes
HOLDS_UP = 0.80            # share of re-tests a suggestion must win to "hold up"
WORTH_ADDING = 0.10        # an extra change must add at least 10% more improvement
ROBUST_DRAWS = cal.UNCERTAINTY_DRAWS   # 200 re-tests, same as the likely range
ROBUST_SEED = 7                        # same seed as predict_class → repeatable

# The three ways to define "maximum learning gain for the class".
GOALS = {
    "average": "Highest average gain for the whole class",
    "reach": "Most students gaining at least 1 point",
    "lowest5": "Biggest gains for the 5 students who need attention first",
}
GOAL_UNITS = {"average": "points", "reach": "students", "lowest5": "points"}


def fmt(x: float, goal: str, sign: bool = False) -> str:
    """Whole students for the 'reach' goal, two decimals for points."""
    f = ("{:+.0f}" if sign else "{:.0f}") if goal == "reach" else ("{:+.2f}" if sign else "{:.2f}")
    return f.format(x)


def goal_score(gains: list[float], goal: str) -> float:
    """One number for the whole class: bigger is better."""
    if goal == "average":
        return sum(gains) / len(gains)
    if goal == "reach":
        return float(sum(g >= 1.0 for g in gains))          # number of students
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
      * switching to multiple choice (the model's guessing floor would raise
        "percent correct" without real learning, so it could fool the search).
    """
    ch: list[Change] = []
    if not a.scaffolded:
        ch.append(Change("scaffolded", "Add scaffolding (hints, break problems into smaller steps)",
                         {"scaffolded": True}))
    if not a.worked_examples:
        ch.append(Change("worked_examples", "Add a worked example before the problems",
                         {"worked_examples": True}))
    if a.feedback != "immediate":
        ch.append(Change("feedback", "Give immediate feedback (auto-check or check each answer in class)",
                         {"feedback": "immediate"}))
    if a.feedback == "none":
        ch.append(Change("feedback", "Provide an answer key at the end", {"feedback": "end"}))

    # misconceptions this class actually holds, in the assignment's skills
    counts = Counter(m for s in students for m in s.misconceptions
                     if cal.MISCONCEPTIONS[m][0] in a.skills and m not in a.targets_misconceptions)
    for m, _ in counts.most_common(2):
        ch.append(Change(f"misconception:{m}",
                         f"Add a problem that confronts the misconception “{_misc_name(m)}”",
                         {"targets_misconceptions": a.targets_misconceptions + [m]}))

    if a.difficulty > 1:
        ch.append(Change("difficulty", f"Make the problems one level easier (difficulty {a.difficulty} → "
                                       f"{a.difficulty - 1})", {"difficulty": a.difficulty - 1}))
    if a.difficulty < 5:
        ch.append(Change("difficulty", f"Make the problems one level harder (difficulty {a.difficulty} → "
                                       f"{a.difficulty + 1})", {"difficulty": a.difficulty + 1}))
    if a.steps > 1:
        ch.append(Change("steps", f"Shorten the problems (steps {a.steps} → {a.steps - 1})",
                         {"steps": a.steps - 1}))
    if a.reading_load > 1:
        ch.append(Change("reading_load", f"Simplify the wording (reading load {a.reading_load} → "
                                         f"{a.reading_load - 1})", {"reading_load": a.reading_load - 1}))
    if a.reading_load > 2:
        ch.append(Change("reading_load", f"Cut most of the text (reading load {a.reading_load} → "
                                         f"{a.reading_load - 2})", {"reading_load": a.reading_load - 2}))
    if a.vocab_load > 1:
        ch.append(Change("vocab_load", f"Define the technical terms (word bank or glossary; vocabulary "
                                       f"{a.vocab_load} → {a.vocab_load - 1})", {"vocab_load": a.vocab_load - 1}))
    if not subjects.pack(a.subject)["math_is_the_subject"] and a.math_demand > 1:
        ch.append(Change("math_demand", f"Lower the math load (give the formula or a worked calculation; math "
                                        f"demand {a.math_demand} → {a.math_demand - 1})",
                         {"math_demand": a.math_demand - 1}))
    if a.group_work:
        ch.append(Change("group_work", "Have students work on their own instead of in groups",
                         {"group_work": False}))
    else:
        ch.append(Change("group_work", "Have students work with a partner or group", {"group_work": True}))
    if a.homework:
        ch.append(Change("homework", "Do it in class instead of as homework",
                         {"homework": False, "requires_internet": False}))
        if a.requires_internet:
            ch.append(Change("requires_internet", "Offer a paper version (no internet needed at home)",
                             {"requires_internet": False}))
    return ch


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
    if "homework" in settings and "requires_internet" in settings:
        return "“Do it in class” already removes the internet need; pick one of the two."
    return ""


def _compatible(changes) -> bool:
    settings = [c.setting for c in changes]
    if len(set(settings)) < len(settings):
        return False
    # "do it in class" already removes the internet need
    return not ("homework" in settings and "requires_internet" in settings)


# ---------------------------------------------------------------------------
# 2. Why a change helps — tied to the rules in assignments.py, with counts
# ---------------------------------------------------------------------------

def reason(c: Change, students: list[Student], a: Assignment, before: pd.DataFrame) -> str:
    n = len(students)

    def mastery(s):
        return sum(s.knowledge[k] for k in a.skills) / len(a.skills) if a.skills else 0.5
    avg_correct = before["pct_correct"].mean() * 100
    peak = f"{cal.MODEL_WEIGHTS['best_success_rate']:.0%}"
    if c.setting == "scaffolded":
        hard = int((before["pct_correct"] < 0.6).sum())
        iep = sum(s.profile.has_iep for s in students)
        return (f"{hard} of {n} students find this task above their level; hints help them succeed"
                + (f", and the {iep} student(s) with an IEP are more likely to finish." if iep else "."))
    if c.setting == "worked_examples":
        k = sum(mastery(s) < 0.5 for s in students)
        return f"{k} of {n} students have not learned these skills yet (knowledge below 50%)."
    if c.setting == "feedback":
        return ("Feedback while working raises what students learn from each problem (assumed +30%)."
                if c.edits["feedback"] == "immediate" else
                "Checking answers at the end adds a little learning (assumed +10%).")
    if c.setting.startswith("misconception:"):
        m = c.setting.split(":", 1)[1]
        k = sum(m in s.misconceptions for s in students)
        return f"{k} of {n} students hold this misconception."
    if c.setting == "difficulty":
        if c.edits["difficulty"] < a.difficulty:
            return (f"The class is predicted to get only {avg_correct:.0f}% correct; "
                    f"students learn most when they get about {peak} right (Rosenshine, 2012).")
        return (f"The class is predicted to get {avg_correct:.0f}% correct; a harder version leaves "
                f"more to learn (learning peaks near {peak} right).")
    if c.setting == "steps":
        k = sum(s.traits.persistence < 3 for s in students)
        return f"{k} of {n} students give up more easily on long problems."
    if c.setting == "vocab_load":
        k = sum(s.ses.english_language_learner or s.scores.reading < 65 for s in students)
        return f"{k} of {n} students are English learners or weaker readers; unfamiliar technical words slow them most."
    if c.setting == "math_demand":
        k = sum(s.scores.math < 65 for s in students)
        anx = sum(s.traits.math_anxiety > 3 for s in students)
        return f"{k} of {n} students struggle in math and {anx} have high math anxiety; the math is not the point of this task."
    if c.setting == "reading_load":
        k = sum(s.ses.english_language_learner or s.scores.reading < 65 for s in students)
        return f"{k} of {n} students are English learners or weaker readers."
    if c.setting == "group_work":
        hi = sum(s.traits.belonging >= 3 for s in students)
        lo = sum(s.traits.belonging < 2.5 for s in students)
        if c.edits["group_work"]:
            return f"{hi} students feel part of the class and do better in groups; {lo} may do slightly worse."
        return f"{lo} students with a low sense of belonging do slightly worse in groups."
    if c.setting in ("homework", "requires_internet"):
        k = sum(not s.ses.home_internet for s in students)
        return (f"{k} student(s) have no home internet" if a.requires_internet else
                "Some students have less help at home") + "; more students are likely to finish."
    return ""


# ---------------------------------------------------------------------------
# 3. Search and robustness check
# ---------------------------------------------------------------------------

def _gains(students, a, w=cal.MODEL_WEIGHTS) -> list[float]:
    return [predict_student(s, a, w).expected_gain for s in students]


def _robustness(students, base: Assignment, new: Assignment, goal: str, draws) -> float:
    """Share of the re-tests (weights varied ±40%) in which `new` beats `base`."""
    wins = sum(goal_score(_gains(students, new, w), goal) > goal_score(_gains(students, base, w), goal)
               for w in draws)
    return wins / len(draws)


def _group_gaps(students, a) -> dict:
    """Average gain of each support group minus everyone else (negative = group behind)."""
    g = _gains(students, a)
    out = {}
    for key, test in (("free/reduced lunch", lambda s: s.ses.free_reduced_lunch),
                      ("English learners", lambda s: s.ses.english_language_learner),
                      ("students with an IEP", lambda s: s.profile.has_iep)):
        yes = [x for x, s in zip(g, students) if test(s)]
        no = [x for x, s in zip(g, students) if not test(s)]
        if yes and no:
            out[key] = sum(yes) / len(yes) - sum(no) / len(no)
    return out


def recommend(students: list[Student], a: Assignment, goal: str = "average") -> dict:
    """Returns a dict with:
       plan        — the best combination of up to MAX_CHANGES changes (or None)
       singles     — table: every single change on its own, best first
       best        — the suggested Assignment (or None)
       base_score / best_score, units, gaps_before / gaps_after
    """
    from assignments import predict_class          # local import keeps this file light
    if goal not in GOALS:
        raise ValueError(f"goal must be one of {list(GOALS)}")
    rng = random.Random(ROBUST_SEED)
    draws = [_jittered(rng) for _ in range(ROBUST_DRAWS)]
    before = predict_class(students, a, with_range=False)
    base_score = goal_score(_gains(students, a), goal)
    options = possible_changes(students, a)

    # --- every single change on its own ---
    single_rows = []
    for c in options:
        new = apply_changes(a, [c])
        score = goal_score(_gains(students, new), goal)
        single_rows.append(dict(change=c.label, setting=c.setting, improvement=score - base_score,
                                holds_up=_robustness(students, a, new, goal, draws),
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
            score = goal_score(_gains(students, apply_changes(a, list(combo))), goal)
            if score - base_score > 1e-9 and (k not in best_by_size or score > best_by_size[k][1]):
                best_by_size[k] = (list(combo), score)

    # Prefer fewer changes: add a change only if it adds ≥ WORTH_ADDING more improvement,
    # and only if the bigger plan still holds up.
    plan, plan_score, plan_robust = None, base_score, 0.0
    for k in sorted(best_by_size):
        combo, score = best_by_size[k]
        if plan is not None and (score - base_score) < (plan_score - base_score) * (1 + WORTH_ADDING):
            continue
        robust = _robustness(students, a, apply_changes(a, combo), goal, draws)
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
        if abs(after - before) < 0.05:
            verdict = "about the same"
        elif (before < 0) != (after < 0):
            verdict = "this group moves from behind to ahead" if after > 0 else \
                      "this group moves from ahead to behind — check this"
        elif abs(after) < abs(before):
            verdict = "gap narrows"
        else:
            verdict = "gap widens — check this" if after < 0 else "this group moves further ahead"
        out.append(f"{group[0].upper() + group[1:]} vs. everyone else: {before:+.2f} → {after:+.2f} points ({verdict}).")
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
    cls = generate_class(samples.N_STUDENTS, seed=samples.SEED, profile=samples.CLASS_PROFILE)
    for g in GOALS:
        print_report(cls, samples.ORIGINAL, g)
