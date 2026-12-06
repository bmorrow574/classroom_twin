"""
validate.py — Evidence that the twin works, using NO student data.

Run:  python3 validate.py
Writes validation_report.md (open it in VS Code; right-click the tab → Open Preview)
and validation_naep.html (a chart; open in a browser).

Checks:
  1. Realistic students   — do the synthetic students relate to each other as intended?
  2. NAEP test            — does the twin predict how hard real released test questions were?
                            (rate questions with python3 naep_rate.py, or tab 7 in the app)
  3. AI reader            — does the AI agree with itself, and how often did teachers fix it?
                            (from reader_log.csv; version 3 removed the teacher-ratings test,
                            because teachers no longer rate assignments)
  4. Fairness audit       — do predictions differ by race or gender? (They should not.)
  5. Version fairness     — who would get which version of an assignment, by race and gender?
  6. Learning gains       — does the twin pick the winner of real ASSISTments experiments?
                            (validate_gains.py; fill in validation/assistments_experiments.csv)
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

import calibration as cal
import validate_gains
from assignments import Assignment, predict_class
from students import generate_class

VALID_DIR = Path("validation")
NAEP_FILE = VALID_DIR / "naep_items.csv"
LOG_FILE = Path("reader_log.csv")
REPORT = Path("validation_report.md")
POP_SIZE = 10000
POP_SEED = 2026
MIN_GROUP = 100    # fairness gaps use only groups with at least this many students

NAEP_COLUMNS = ["item_id", "year", "grade", "description", "skills", "difficulty", "steps",
                "reading_load", "item_type", "rated_by", "actual_pct_correct",
                "actual_pct_frl", "actual_pct_not_frl", "actual_pct_ell", "actual_pct_iep"]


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
    if not NAEP_FILE.exists() or NAEP_FILE.stat().st_size == 0:
        pd.DataFrame(columns=NAEP_COLUMNS).to_csv(NAEP_FILE, index=False)
    validate_gains.ensure_template()


# ---------------------------------------------------------------------------
# 1. Realistic students
# ---------------------------------------------------------------------------

def check_population(pop) -> str:
    """Do the synthetic students reproduce the published numbers they were built from?"""
    df = pd.DataFrame([s.to_flat_dict() for s in pop])
    prof = cal.SCHOOL_TYPES["public"]
    rates = pd.DataFrame([
        {"group": "free/reduced lunch", "target": prof["frl"], "generated": round(df["ses_free_reduced_lunch"].mean(), 3)},
        {"group": "English learners", "target": prof["ell"], "generated": round(df["ses_english_language_learner"].mean(), 3)},
        {"group": "IEP", "target": prof["iep"], "generated": round(df["profile_has_iep"].mean(), 3)},
    ])
    rows = []
    for g, col in (("frl", "ses_free_reduced_lunch"), ("ell", "ses_english_language_learner"),
                   ("iep", "profile_has_iep")):
        for i, (subj, sd) in enumerate((("math", cal.NAEP_MATH_SD), ("reading", cal.NAEP_READING_SD))):
            target = cal.GAPS_POINTS[g][i]
            if target is None:
                continue
            th = df[f"theta_{subj}"]
            gen = (th[~df[col]].mean() - th[df[col]].mean()) * sd
            rows.append({"gap": f"{g} — {subj}", "NAEP (points)": target, "generated (points)": round(gen, 1)})
        # science (NAEP 2015) and writing (NAEP 2011): shown on the desk only, never used in predictions
        for i, (subj, sd) in enumerate((("science", cal.NAEP_SCIENCE_SD), ("writing", cal.NAEP_WRITING_SD))):
            th = df[f"theta_{subj}"]
            gen = (th[~df[col]].mean() - th[df[col]].mean()) * sd
            rows.append({"gap": f"{g} — {subj} (shown only)", "NAEP (points)": cal.GAPS_POINTS_DISPLAY[g][i],
                         "generated (points)": round(gen, 1)})
    gaps = pd.DataFrame(rows)
    r = round(df["theta_math"].corr(df["theta_reading"]), 2)
    return (f"## 1. Realistic synthetic students\n\n{POP_SIZE} synthetic students, public-school settings.\n\n"
            f"Group sizes (targets from NCES / OCR):\n\n{_table(rates)}\n\n"
            f"Score gaps (targets from NAEP Grade 8: math and reading 2013, science 2015, writing 2011):\n\n{_table(gaps)}\n\n"
            f"Math-reading correlation: {r} (within-group value {cal.MATH_READING_R} from Singer & Strasser, 2017; "
            f"the shared group gaps add to it).\n")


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
    try:
        items = pd.read_csv(NAEP_FILE)
    except pd.errors.EmptyDataError:
        items = pd.DataFrame(columns=NAEP_COLUMNS)
    items = items.dropna(subset=["actual_pct_correct", "difficulty", "skills"])
    if len(items) < 5:
        return (f"## 2. Predicting real test-question difficulty (NAEP)\n\n"
                f"Not run yet: {len(items)} complete item(s) in {NAEP_FILE} (need at least 5, aim for 25-30). "
                f"Rate questions with python3 naep_rate.py or tab 7 in the app. If you edited the file in "
                f"Numbers, save it with File > Export To > CSV.\n"), None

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
# 3. AI reader: consistency and teacher fixes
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
    head = "## 3. AI assignment reader\n\n"
    if not LOG_FILE.exists():
        return head + "Not run yet: no assignments have been read (reader_log.csv does not exist).\n"
    log = pd.read_csv(LOG_FILE, dtype=str)
    log = log[~log["status"].isin(["COMPUTED"])]
    ai_rows = log[log["status"] != "FIXED"]
    if log.empty:
        return head + "Not run yet: reader_log.csv has no AI answers.\n"
    rows = []
    for setting, g in log.groupby("setting"):
        g_ai = ai_rows[ai_rows["setting"] == setting]
        if g_ai.empty:
            continue
        both = g_ai[(g_ai["ai_read1"] != "unknown") & (g_ai["ai_read2"] != "unknown")]
        agree = (both["ai_read1"].map(_norm_value) == both["ai_read2"].map(_norm_value)).mean() if len(both) else None
        row = {"setting": setting, "assignments": g_ai["file"].nunique(),
               "two AI reads agree": "" if agree is None else f"{agree:.0%}",
               "needed a check": f"{(g_ai['status'] == 'CHECK').mean():.0%}"}
        if "teacher_changed" in g:
            seen = g[g["teacher_changed"].isin(["yes", "no"])]
            if len(seen):
                files_fixed = seen.groupby("file")["teacher_changed"].apply(lambda x: (x == "yes").any())
                row["teacher fixed it"] = f"{files_fixed.mean():.0%}"
        rows.append(row)
    files = log["file"].nunique()
    return (head + f"{files} assignment file(s) read. The AI reads each assignment twice; "
            "\"two AI reads agree\" is how often both reads gave the same answer. \"Teacher fixed it\" is how often "
            "a teacher changed the AI's automatic setting (version 3 and later).\n\n"
            f"{_table(pd.DataFrame(rows))}\n\n"
            "This measures consistency, not correctness: two reads can agree and both be wrong. "
            "The NAEP test (section 2) is the check against real results.\n")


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
            g = (df.assign(pc=df["pct_correct"] * 100)).groupby(col)["pc"].agg(["mean", "count"])
            g = g[g["count"] >= MIN_GROUP]
            row[f"{col} gap"] = round(g["mean"].max() - g["mean"].min(), 1) if len(g) > 1 else ""
        rows.append(row)
    t = pd.DataFrame(rows)
    return ("## 4. Fairness audit\n\n"
            f"Largest difference in average predicted % correct (points) between groups, {POP_SIZE} synthetic "
            f"students; groups smaller than {MIN_GROUP} are left out because their averages are too noisy:\n\n"
            f"{_table(t)}\n\n"
            "- **Race and gender** are never used to make predictions, so their gaps should be close to zero; "
            "any remaining gap is random noise from group size.\n"
            "- **FRL, ELL and IEP** gaps come from the NAEP 2013 group gaps the students are generated with. "
            "They show where an assignment may need support, not what any student is capable of.\n")


# ---------------------------------------------------------------------------
# 5. Version fairness (who would get which version)
# ---------------------------------------------------------------------------

def check_version_fairness(pop) -> str:
    """Versions are formed from predicted success on the assignment only. On 10,000 students,
    split into 4 equal tiers by predicted success and compare race/gender shares per tier."""
    import main
    rows = []
    for a in [main.ORIGINAL] + main.OTHER_ASSIGNMENTS:
        df = predict_class(pop, a, with_range=False)
        df["tier"] = pd.qcut(df["pct_correct"].rank(method="first"), 4, labels=["1 (lowest)", "2", "3", "4"])
        for col in ("race_ethnicity", "gender"):
            whole = df[col].value_counts(normalize=True)
            big = whole[df[col].value_counts() >= MIN_GROUP].index
            low = df[df["tier"] == "1 (lowest)"][col].value_counts(normalize=True)
            diff = max(abs(low.get(g, 0) - whole[g]) for g in big)
            rows.append({"assignment": a.name, "by": col.replace("_", "/"),
                         "largest difference in share, lowest tier vs. everyone": f"{diff * 100:.1f} pts"})
    return ("## 5. Version fairness\n\n"
            "Tab 5 groups students into versions by predicted success on each assignment. Here "
            f"{POP_SIZE} synthetic students are split into 4 equal tiers the same way, and the share of each "
            "race and gender group in the lowest tier is compared with its share of everyone "
            f"(groups under {MIN_GROUP} students left out):\n\n{_table(pd.DataFrame(rows))}\n\n"
            "Race and gender are not inputs, so differences should be small (random noise). In real classrooms, "
            "group gaps in prior achievement would show up here — that is why a teacher should review "
            "who gets which version.\n")


def main():
    ensure_templates()
    pop = generate_class(POP_SIZE, seed=POP_SEED, school_type="public")
    naep_text, naep_res = check_naep(pop)
    parts = [f"# Validation report — MIRROR classroom twin (version 4)\n\n"
             f"Generated {dt.date.today().isoformat()}. No student data was used: all students are synthetic, "
             f"and the only real data are public, aggregate test results and blank assignments.\n",
             check_population(pop), naep_text, check_reader(), check_fairness(pop),
             check_version_fairness(pop), "## 6. " + validate_gains.run()[0].split("## ", 1)[1],
             "## What this does and does not show\n\n"
             "- It tests whether the twin's **predicted percent correct** matches real public results (NAEP), "
             "whether the **AI reader** is consistent, and — once experiments are coded — whether the twin picks "
             "the winner of real ASSISTments experiments.\n"
             "- Every value that changes a prediction has a published or fitted source (WEIGHT_SOURCES in "
             "calibration.py) and is shown with its range. Whether those published sizes hold in OUR "
             "classrooms still needs a consented, de-identified classroom pilot (next phase).\n"]
    REPORT.write_text("\n".join(parts))
    if naep_res is not None:
        naep_chart(naep_res)
        print("Chart written: validation_naep.html")
    print(f"Report written: {REPORT}")


if __name__ == "__main__":
    main()
