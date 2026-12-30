"""
grouping.py — Should this assignment come in 1, 2, 3 or 4 versions?  (New in version 3.)

How it works, in plain language:
  1. For THIS assignment, the twin predicts how much of it each synthetic student
     would get right (NAEP-based model in assignments.py). Nothing else is used to
     place students: no fixed labels, no demographics, no past groupings. Every new
     assignment is regrouped from scratch, so a student is never "stuck" in a group.
  2. Students are split into 1-4 groups of similar predicted success (each group at
     least MIN_GROUP students). The split that keeps each group's students closest
     together is chosen (exact search, not a guess).
  3. For each group, recommender.py finds the best changes for THOSE students. Each
     group gets its own version of the assignment. The skills taught never change,
     so every version teaches the same thing.
  4. More versions are suggested only if they add at least WORTH_A_VERSION (10%)
     more improvement than one fewer version, and at least 1 point (or one more
     student, for the "reach" goal) — extra versions are extra work for the teacher.
  5. Fairness check: who gets which version is compared with the class as a whole
     (free/reduced lunch, English learners, IEP). Race and gender are not shown for a
     single class (groups are too small to mean anything); validate.py audits them
     on 10,000 synthetic students.

Caution: grouping by predicted success is a form of ability grouping. Research on
tracking raises concerns about lowered expectations for lower groups. MIRROR limits
this by keeping the same skills in every version, regrouping every assignment, and
making versions look alike (neutral color names, same layout) — but the teacher
should decide whether to use versions at all.
"""

from __future__ import annotations

import pandas as pd

import calibration as cal
import recommender
from assignments import Assignment, predict_class
from students import Student

# The team's values in assumptions.json:
MAX_VERSIONS = int(cal.assume("max_versions"))
MIN_GROUP = int(cal.assume("min_group"))            # smallest group that gets its own version
WORTH_A_VERSION = cal.assume("worth_a_version")      # an extra version must add at least this much more improvement...
MIN_EXTRA = {"average": 1.0, "lowest5": 1.0, "reach": 1}   # ...and at least this much (points / students) [SETTING]
# Neutral names, so no version sounds "easier" than another.
VERSION_COLORS = [("Blue", "#2F6DB5"), ("Green", "#2E8A57"), ("Orange", "#D4782A"), ("Purple", "#7A4FA3")]


def best_split(values: list[float], k: int, min_size: int) -> list[int] | None:
    """Exact split of sorted values into k consecutive groups (each ≥ min_size) with the
    smallest total within-group spread. Returns the start index of each group."""
    n = len(values)
    if k * min_size > n:
        return None
    pre, pre2 = [0.0], [0.0]
    for v in values:
        pre.append(pre[-1] + v)
        pre2.append(pre2[-1] + v * v)

    def cost(i, j):                    # spread of values[i:j]
        m = j - i
        s = pre[j] - pre[i]
        return pre2[j] - pre2[i] - s * s / m

    inf = float("inf")
    best = [[inf] * (n + 1) for _ in range(k + 1)]
    back = [[0] * (n + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for g in range(1, k + 1):
        for j in range(g * min_size, n + 1):
            for i in range((g - 1) * min_size, j - min_size + 1):
                c = best[g - 1][i] + cost(i, j)
                if c < best[g][j]:
                    best[g][j], back[g][j] = c, i
    if best[k][n] == inf:
        return None
    starts, j = [], n
    for g in range(k, 0, -1):
        i = back[g][j]
        starts.append(i)
        j = i
    return sorted(starts)


def _class_score(groups: list[list[Student]], versions: list[Assignment], goal: str, gains: recommender.Gains,
                 w=cal.MODEL_WEIGHTS) -> float:
    """The whole class's result when each group gets its own version."""
    by_id = {s.student_id: x for g, v in zip(groups, versions) for s, x in zip(g, gains(g, v, w))}
    return recommender.goal_score([by_id[i] for i in _class_order(groups)], goal)


def _class_order(groups) -> list[str]:
    return sorted(s.student_id for g in groups for s in g)


def _share(students, test) -> float:
    return sum(map(test, students)) / len(students) if students else 0.0


SUPPORT_GROUPS = (("Free/reduced lunch", lambda s: s.ses.free_reduced_lunch),
                  ("English learners", lambda s: s.ses.english_language_learner),
                  ("IEP", lambda s: s.profile.has_iep))


def fairness_table(students: list[Student], groups: list[list[Student]]) -> pd.DataFrame:
    rows = [{"Version": "Whole class", "Students": len(students),
             **{name: f"{_share(students, t):.0%}" for name, t in SUPPORT_GROUPS}}]
    for (color, _), g in zip(VERSION_COLORS, groups):
        rows.append({"Version": color, "Students": len(g),
                     **{name: f"{_share(g, t):.0%}" for name, t in SUPPORT_GROUPS}})
    return pd.DataFrame(rows)


def fairness_notes(students, groups) -> list[str]:
    """Plain-language flags. With groups of 4-12 students, a flag is something to look at, not a finding."""
    notes = []
    if len(groups) < 2:
        return notes
    for name, t in SUPPORT_GROUPS:
        whole = _share(students, t)
        k = sum(map(t, students))
        if k < 2:
            continue
        for (color, _), g in zip(VERSION_COLORS, groups):
            share = _share(g, t)
            if share - whole >= 0.25:
                notes.append(f"{name}: {share:.0%} of the {color} version vs. {whole:.0%} of the class. "
                             f"The grouping comes only from predicted success on this assignment, but check "
                             f"that this version keeps the same expectations.")
    return notes


def propose_versions(students: list[Student], a: Assignment, goal: str = "average",
                     max_versions: int = MAX_VERSIONS, min_size: int = MIN_GROUP) -> dict:
    """Returns dict(best_k, options (one per number of versions), table, a)."""
    base = predict_class(students, a, with_range=False)
    success = dict(zip(base["student_id"], base["pct_correct"]))
    ordered = sorted(students, key=lambda s: success[s.student_id])
    gains = recommender.Gains()                             # shared by every search below, so nothing is computed twice
    draws = recommender.make_draws()
    base_score = recommender.goal_score(gains(students, a), goal)
    base_draws = [recommender.goal_score(gains(students, a, w), goal) for w in draws]

    whole = recommender.recommend(students, a, goal, draws, gains)        # the one-version suggestion (tab 4)
    whole_best, whole_plan = whole["best"], whole["plan"] or []
    options = {}
    for k in range(1, max_versions + 1):
        starts = best_split([success[s.student_id] for s in ordered], k, min_size)
        if starts is None:
            break
        bounds = starts + [len(ordered)]
        groups = [ordered[bounds[i]:bounds[i + 1]] for i in range(k)]
        versions = []
        version_of = {}
        for (color, hexcode), g in zip(VERSION_COLORS, groups):
            g_goal = "average" if goal == "lowest5" else goal     # "lowest 5" is a whole-class goal
            rec = recommender.recommend(g, a, g_goal, draws, gains)
            best = rec["best"] or a
            # A group never gets a version predicted to do worse for it than the whole-class suggestion.
            if whole_best is not None and k > 1:
                mine = recommender.goal_score(gains(g, best), g_goal)
                theirs = recommender.goal_score(gains(g, whole_best), g_goal)
                if theirs > mine:
                    rec = dict(rec, plan=whole_plan)
                    best = whole_best
            for s in g:
                version_of[s.student_id] = best
            versions.append(dict(color=color, hex=hexcode, students=[s.student_id for s in g], n=len(g),
                                 success_low=min(success[s.student_id] for s in g),
                                 success_high=max(success[s.student_id] for s in g),
                                 plan=rec["plan"] or [], assignment=best, rec=rec))
        given = [v["assignment"] for v in versions]
        score = _class_score(groups, given, goal, gains)
        wins = sum(_class_score(groups, given, goal, gains, w) > b for w, b in zip(draws, base_draws)) / len(draws)
        options[k] = dict(k=k, versions=versions, groups=groups, score=score,
                          improvement=score - base_score, holds_up=wins,
                          fairness=fairness_table(students, groups),
                          notes=fairness_notes(students, groups),
                          version_of={sid: v.name for sid, v in version_of.items()},
                          color_of={sid: ver["color"] for ver in versions for sid in ver["students"]})

    # fewest versions unless another one adds ≥ WORTH_A_VERSION more improvement (and holds up)
    best_k = 1
    for k in sorted(options):
        if k == 1:
            continue
        prev = options[best_k]["improvement"]
        cur = options[k]
        if cur["improvement"] > prev * (1 + WORTH_A_VERSION) + 1e-9 and \
                cur["improvement"] - prev >= MIN_EXTRA[goal] - 1e-9 and \
                cur["holds_up"] >= recommender.HOLDS_UP:
            best_k = k
    table = pd.DataFrame([{"Versions": k, f"Class result ({recommender.GOAL_UNITS[goal]})":
                           recommender.fmt(o["score"], goal),
                           "Improvement": recommender.fmt(o["improvement"], goal, sign=True),
                           "Holds up in re-tests": f"{o['holds_up']:.0%}",
                           "Group sizes": " / ".join(str(v["n"]) for v in o["versions"])}
                          for k, o in options.items()])
    return dict(best_k=best_k, options=options, table=table, base_score=base_score, goal=goal, a=a)


if __name__ == "__main__":
    import main as samples
    from students import generate_class
    cls = generate_class(samples.N_STUDENTS, seed=samples.SEED, school_type=samples.SCHOOL_TYPE)
    res = propose_versions(cls, samples.ORIGINAL, "average")
    print(f"'{samples.ORIGINAL.name}': {res['best_k']} version(s) suggested\n")
    print(res["table"].to_string(index=False))
    o = res["options"][res["best_k"]]
    for v in o["versions"]:
        print(f"\n{v['color']} ({v['n']} students, predicted {v['success_low']:.0%}-{v['success_high']:.0%} correct "
              f"on the original):")
        for p in v["plan"] or [{"change": "no change"}]:
            print("  - " + p["change"])
    print("\n" + o["fairness"].to_string(index=False))
    for n in o["notes"]:
        print("Check: " + n)
