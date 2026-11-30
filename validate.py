"""
validate.py — Evidence that the twin works, using NO student data.

Run:  python3 validate.py
Writes validation_report.md (open it in VS Code; right-click the tab → Open Preview)
and validation_naep.html (a chart; open in a browser).

Four checks:
  1. Realistic students   — do the synthetic students relate to each other as intended?
  2. NAEP test            — does the twin predict how hard real released test questions were?
                            (fill in validation/naep_items.csv)
  3. AI reader accuracy   — does the AI rate assignments the way teachers do?
                            (fill in validation/teacher_ratings.csv, run reader.py on the same files)
  4. Fairness audit       — do predictions differ by race or gender? (They should not.)
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

import calibration as cal
from assignments import Assignment, predict_class
from students import generate_class

VALID_DIR = Path("validation")
NAEP_FILE = VALID_DIR / "naep_items.csv"
RATINGS_FILE = VALID_DIR / "teacher_ratings.csv"
LOG_FILE = Path("reader_log.csv")
REPORT = Path("validation_report.md")
POP_SIZE = 10000
POP_SEED = 2026
MIN_GROUP = 100    # fairness gaps use only groups with at least this many students

NAEP_COLUMNS = ["item_id", "year", "grade", "description", "skills", "difficulty", "steps",
                "reading_load", "item_type", "rated_by", "actual_pct_correct",
                "actual_pct_frl", "actual_pct_not_frl", "actual_pct_ell", "actual_pct_iep"]
RATING_COLUMNS = ["assignment_file", "rater", "subject", "skills", "difficulty", "steps",
                  "scaffolded", "worked_examples", "feedback", "group_work", "item_type",
                  "targets_misconceptions"]
COMPARED = RATING_COLUMNS[2:]


def _table(df: pd.DataFrame) -> str:
    """Markdown table without extra libraries."""
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in r.values) + " |")
    return "\n".join(lines)


def _spearman(a, b) -> float:
    return float(pd.Series(a).rank().corr(pd.Series(b).rank()))


def ensure_templates():
    VALID_DIR.mkdir(exist_ok=True)
    for path, cols in ((NAEP_FILE, NAEP_COLUMNS), (RATINGS_FILE, RATING_COLUMNS)):
        if not path.exists():
            pd.DataFrame(columns=cols).to_csv(path, index=False)


# ---------------------------------------------------------------------------
# 1. Realistic students
# ---------------------------------------------------------------------------

def check_population(pop) -> str:
    df = pd.DataFrame([s.to_flat_dict() for s in pop])
    col = {"math": "score_math", "reading": "score_reading", "self_efficacy": "trait_self_efficacy",
           "math_anxiety": "trait_math_anxiety", "belonging": "trait_belonging",
           "persistence": "trait_persistence", "help_seeking": "trait_help_seeking"}
    rows = []
    for i, a in enumerate(cal.TRAIT_ORDER):
        for j, b in enumerate(cal.TRAIT_ORDER):
            if j > i and (a in ("math", "self_efficacy") or b == "math_anxiety"):
                rows.append({"pair": f"{a} ↔ {b}", "target": cal.TRAIT_CORRELATIONS[i][j],
                             "generated": round(df[col[a]].corr(df[col[b]]), 2)})
    t = pd.DataFrame(rows)
    t["difference"] = (t["generated"] - t["target"]).round(2)
    prof = cal.CLASS_PROFILES["typical"]
    rates = pd.DataFrame([
        {"group": "free/reduced lunch", "target": prof["frl"], "generated": round(df["ses_free_reduced_lunch"].mean(), 2)},
        {"group": "English learners", "target": prof["ell"], "generated": round(df["ses_english_language_learner"].mean(), 2)},
        {"group": "IEP", "target": prof["iep"], "generated": round(df["profile_has_iep"].mean(), 2)},
    ])
    worst = t["difference"].abs().max()
    return (f"## 1. Realistic synthetic students\n\n{POP_SIZE} synthetic students, 'typical' profile.\n\n"
            f"How traits relate (correlations; targets are the settings in calibration.py):\n\n{_table(t)}\n\n"
            f"Largest difference from target: {worst:.2f} "
            f"({'close match' if worst <= 0.1 else 'check calibration'}). Small differences are expected because "
            f"scores are capped at 0-100 and traits are rounded to a 1-5 scale.\n\n"
            f"Group sizes:\n\n{_table(rates)}\n")


# ---------------------------------------------------------------------------
# 2. NAEP released items
# ---------------------------------------------------------------------------

def _row_to_assignment(r) -> Assignment:
    skills = [s.strip() for s in str(r["skills"]).replace(",", ";").split(";") if s.strip()]
    return Assignment(name=str(r["item_id"]), skills=skills, difficulty=int(r["difficulty"]),
                      steps=int(r.get("steps") or 2) if not pd.isna(r.get("steps")) else 2,
                      reading_load=int(r["reading_load"]) if not pd.isna(r.get("reading_load")) else 2,
                      item_type=str(r.get("item_type") or "open").strip().lower()
                      if not pd.isna(r.get("item_type")) else "open")


def check_naep(pop):
    items = pd.read_csv(NAEP_FILE)
    items = items.dropna(subset=["actual_pct_correct", "difficulty", "skills"])
    if len(items) < 5:
        return (f"## 2. Predicting real test-question difficulty (NAEP)\n\n"
                f"Not run yet: {len(items)} complete item(s) in {NAEP_FILE} (need at least 5, aim for 25-30). "
                f"See README, 'NAEP test'.\n"), None

    out, problems = [], []
    for _, r in items.iterrows():
        try:
            a = _row_to_assignment(r)
        except Exception as e:
            problems.append(f"{r['item_id']}: {e}")
            continue
        full = predict_class(pop, a, with_range=False)
        base = predict_class(pop, a, use_traits=False, with_range=False)
        row = {"item_id": r["item_id"], "actual": float(r["actual_pct_correct"]),
               "twin": round(full["pct_correct"].mean() * 100, 1),
               "baseline": round(base["pct_correct"].mean() * 100, 1)}
        for g, col, mask in (("frl", "actual_pct_frl", full["frl"]),
                             ("not_frl", "actual_pct_not_frl", ~full["frl"]),
                             ("ell", "actual_pct_ell", full["ell"]),
                             ("iep", "actual_pct_iep", full["iep"])):
            if col in r and not pd.isna(r[col]):
                row[f"actual_{g}"] = float(r[col])
                row[f"twin_{g}"] = round(full.loc[mask, "pct_correct"].mean() * 100, 1)
        out.append(row)
    res = pd.DataFrame(out)

    def stats(pred):
        return {"correlation (r)": round(res["actual"].corr(res[pred]), 2),
                "rank correlation": round(_spearman(res["actual"], res[pred]), 2),
                "avg. miss (points)": round((res[pred] - res["actual"]).abs().mean(), 1),
                "avg. over(+)/under(-)": round((res[pred] - res["actual"]).mean(), 1)}
    summary = pd.DataFrame([{"model": "Twin (full)", **stats("twin")},
                            {"model": "Baseline (scores only)", **stats("baseline")}])

    text = [f"## 2. Predicting real test-question difficulty (NAEP)\n\n"
            f"{len(res)} released NAEP questions. The twin predicted the percent of students answering "
            f"correctly from the question's ratings only, then was compared with the real national result.\n\n"
            f"{_table(summary)}\n\n"
            "- **Correlation** near 1 means the twin ranks questions from easy to hard the way real students did.\n"
            "- **Avg. over/under** shows a constant offset; that can be fixed by recalibrating the difficulty "
            "scale, but only on NEW questions afterward (otherwise the test is not fair).\n"]
    if "actual_frl" in res and "actual_not_frl" in res:
        sub = res.dropna(subset=["actual_frl", "actual_not_frl"])
        if len(sub):
            gap_a = (sub["actual_not_frl"] - sub["actual_frl"]).mean()
            gap_t = (sub["twin_not_frl"] - sub["twin_frl"]).mean()
            text.append(f"\nGap between students not eligible and eligible for free/reduced lunch: "
                        f"real {gap_a:.1f} points, twin {gap_t:.1f} points ({len(sub)} questions).\n")
    if problems:
        text.append("\nSkipped rows: " + "; ".join(problems) + "\n")
    text.append(f"\nPer question:\n\n{_table(res[['item_id', 'actual', 'twin', 'baseline']])}\n")
    return "".join(text), res


def naep_chart(res: pd.DataFrame):
    import plotly.graph_objects as go
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=res["actual"], y=res["twin"], mode="markers+text", text=res["item_id"],
                             textposition="top center", name="Twin (full)"))
    fig.add_trace(go.Scatter(x=res["actual"], y=res["baseline"], mode="markers", name="Baseline (scores only)",
                             marker=dict(symbol="x")))
    fig.add_trace(go.Scatter(x=[0, 100], y=[0, 100], mode="lines", name="Perfect prediction",
                             line=dict(dash="dash", color="#999")))
    fig.update_layout(title="Twin prediction vs. real NAEP percent correct",
                      xaxis_title="Real percent correct (NAEP)", yaxis_title="Twin predicted percent correct",
                      xaxis_range=[0, 100], yaxis_range=[0, 100])
    fig.write_html("validation_naep.html", include_plotlyjs="cdn")


# ---------------------------------------------------------------------------
# 3. AI reader accuracy
# ---------------------------------------------------------------------------

def _norm_value(v) -> str:
    if pd.isna(v):
        return ""
    s = str(v).strip().lower()
    s = {"true": "yes", "false": "no", "y": "yes", "n": "no", "[]": "none", "": ""}.get(s, s)
    if "," in s or ";" in s:
        parts = sorted(p.strip() for p in s.replace(";", ",").split(",") if p.strip())
        s = ", ".join(parts)
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s


def check_reader() -> str:
    head = "## 3. AI assignment reader accuracy\n\n"
    ratings = pd.read_csv(RATINGS_FILE)
    if ratings.empty or not LOG_FILE.exists():
        return head + ("Not run yet. Rate assignments by hand in validation/teacher_ratings.csv, run "
                       "reader.py on the same files, then rerun this. See README, 'AI reader test'.\n")
    log = pd.read_csv(LOG_FILE)
    ai = (log.drop_duplicates(subset=["file", "setting"], keep="last")
             .pivot(index="file", columns="setting", values="ai_answer"))

    rows, overrides = [], []
    for setting in COMPARED:
        agree = near = n = 0
        for _, r in ratings.iterrows():
            f = str(r["assignment_file"]).strip()
            if f not in ai.index or setting not in ai.columns or pd.isna(r.get(setting)):
                continue
            t, a = _norm_value(r[setting]), _norm_value(ai.loc[f, setting])
            n += 1
            agree += t == a
            if t.isdigit() and a.isdigit():
                near += abs(int(t) - int(a)) <= 1
        if n:
            rows.append({"setting": setting, "comparisons": n, "exact agreement": f"{agree / n:.0%}",
                         "within 1 level": f"{near / n:.0%}" if setting in ("difficulty", "steps") else ""})
    for setting, grp in log[log["teacher_final"].notna() & (log["status"] != "COMPUTED")].groupby("setting"):
        changed = (grp["ai_answer"].map(_norm_value) != grp["teacher_final"].map(_norm_value)).mean()
        overrides.append({"setting": setting, "reviews": len(grp), "teacher changed AI answer": f"{changed:.0%}"})

    text = [head]
    if rows:
        text.append(f"AI answers vs. teacher hand ratings made without seeing the AI's answers:\n\n"
                    f"{_table(pd.DataFrame(rows))}\n")
    else:
        text.append("No matching files between teacher_ratings.csv and reader_log.csv "
                    "(check that assignment_file matches the file name exactly).\n")

    raters = ratings["rater"].dropna().unique()
    if len(raters) >= 2:
        a, b = ratings[ratings["rater"] == raters[0]], ratings[ratings["rater"] == raters[1]]
        both = a.merge(b, on="assignment_file", suffixes=("_1", "_2"))
        if len(both):
            tt = [{"setting": s, "teacher-teacher agreement":
                   f"{(both[s + '_1'].map(_norm_value) == both[s + '_2'].map(_norm_value)).mean():.0%}"}
                  for s in COMPARED]
            text.append(f"\nFor comparison, two teachers ({raters[0]}, {raters[1]}) on {len(both)} "
                        f"assignment(s):\n\n{_table(pd.DataFrame(tt))}\n")
    if overrides:
        text.append(f"\nDuring normal review, how often the teacher corrected the AI:\n\n"
                    f"{_table(pd.DataFrame(overrides))}\n")
    return "".join(text)


# ---------------------------------------------------------------------------
# 4. Fairness audit
# ---------------------------------------------------------------------------

def check_fairness(pop) -> str:
    import main
    rows = []
    for a in [main.ORIGINAL, main.REVISED] + main.OTHER_ASSIGNMENTS:
        df = predict_class(pop, a, with_range=False)
        row = {"assignment": a.name}
        for col in ("race_ethnicity", "gender", "frl", "ell", "iep"):
            g = df.groupby(col)["expected_gain"].agg(["mean", "count"])
            g = g[g["count"] >= MIN_GROUP]
            row[f"{col} gap"] = round(g["mean"].max() - g["mean"].min(), 2) if len(g) > 1 else ""
        rows.append(row)
    t = pd.DataFrame(rows)
    return ("## 4. Fairness audit\n\n"
            f"Largest difference in average predicted gain (points) between groups, {POP_SIZE} synthetic "
            f"students; groups smaller than {MIN_GROUP} are left out because their averages are too noisy:\n\n"
            f"{_table(t)}\n\n"
            "- **Race and gender** are never used to make predictions, so their gaps should be close to zero; "
            "any remaining gap is random noise from group size.\n"
            "- **FRL, ELL and IEP** gaps come from real barriers the model includes (e.g., no home internet, "
            "heavy reading load, no scaffolding). They show where an assignment may need support, "
            "not what students are capable of.\n")


def main():
    ensure_templates()
    pop = generate_class(POP_SIZE, seed=POP_SEED, profile="typical")
    naep_text, naep_res = check_naep(pop)
    parts = [f"# Validation report — {cal.GRADE_LABEL} classroom twin\n\n"
             f"Generated {dt.date.today().isoformat()}. No student data was used: all students are synthetic, "
             f"and the only real data are public, aggregate test results and blank assignments.\n",
             check_population(pop), naep_text, check_reader(), check_fairness(pop),
             "## What this does and does not show\n\n"
             "- It tests whether the twin's **predicted percent correct** matches real public results, and "
             "whether the **AI reader** agrees with teachers.\n"
             "- It does **not** prove the predicted **learning gains**. Those rest on the assumptions in "
             "calibration.py and are shown with a range. Testing them needs a consented, de-identified "
             "classroom pilot (next phase).\n"]
    REPORT.write_text("\n".join(parts))
    if naep_res is not None:
        naep_chart(naep_res)
        print("Chart written: validation_naep.html")
    print(f"Report written: {REPORT}")


if __name__ == "__main__":
    main()
