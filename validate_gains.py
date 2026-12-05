"""
validate_gains.py — Does the twin pick the winner of real classroom experiments?
(New in version 3. Learning-gain check against ASSISTments experiments.)

The ASSISTments experiments (Prihar et al., EDM 2022; data at osf.io/59shv) compared
two ways of supporting math students in an online tool (for example, a hint vs. a
worked explanation) and measured which helped more. MIRROR's learning gains rest
on assumptions; this is the only public test of them we know of.

BEFORE USING THE DATA: the data license was not confirmed. Check the license on
the OSF page and cite the paper.

How the test works (fair-test rules):
  1. You describe each experiment's two conditions with MIRROR's settings in
     validation/assistments_experiments.csv — BEFORE looking at which one won.
     Fill in coded_by and coded_date.
  2. Then you copy the result: observed_winner (a, b, or none) and reliable
     (yes if the paper reports a reliable difference, no otherwise).
  3. python3 validate.py (or python3 validate_gains.py) has the twin predict the
     winner for each experiment on 2,000 synthetic students.
  4. Only experiments with a reliable winner are scored. Experiments with no
     reliable difference are reported separately (the twin should predict "about
     the same" for them). Experiments the twin can't tell apart (both conditions
     coded the same) are listed as "not representable" — that is a limit of the
     model, and it should be reported.

Columns: experiment_id, description, skills, difficulty, steps, reading_load,
         then for each condition (a_ and b_): scaffolded, worked_examples, feedback,
         targets_misconceptions (ids from calibration.py, separated by ;)
         then observed_winner, reliable, coded_by, coded_date, notes
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from assignments import Assignment, predict_class
from students import generate_class

FILE = Path("validation") / "assistments_experiments.csv"
CONDITION = ["scaffolded", "worked_examples", "feedback", "targets_misconceptions"]
COLUMNS = (["experiment_id", "description", "skills", "difficulty", "steps", "reading_load"]
           + [f"a_{c}" for c in CONDITION] + [f"b_{c}" for c in CONDITION]
           + ["observed_winner", "reliable", "coded_by", "coded_date", "notes"])
POP_SIZE, POP_SEED = 2000, 59
SAME = 0.5         # predicted % correct closer than this (points) counts as "about the same"


def ensure_template() -> None:
    FILE.parent.mkdir(exist_ok=True)
    if not FILE.exists():
        pd.DataFrame(columns=COLUMNS).to_csv(FILE, index=False)


def _list(v) -> list[str]:
    return [] if pd.isna(v) or str(v).strip() == "" else [x.strip() for x in str(v).replace(",", ";").split(";")
                                                            if x.strip()]


def _yes(v) -> bool:
    return str(v).strip().lower() in ("yes", "y", "true", "1")


def _condition(r, side: str) -> Assignment:
    fb = str(r.get(f"{side}_feedback") or "none").strip().lower()
    return Assignment(
        name=f"{r['experiment_id']} {side.upper()}", skills=_list(r["skills"]),
        difficulty=int(r["difficulty"]), steps=int(r["steps"]) if not pd.isna(r.get("steps")) else 2,
        reading_load=int(r["reading_load"]) if not pd.isna(r.get("reading_load")) else 2,
        scaffolded=_yes(r.get(f"{side}_scaffolded")), worked_examples=_yes(r.get(f"{side}_worked_examples")),
        feedback=fb if fb in ("none", "end", "immediate") else "none",
        targets_misconceptions=_list(r.get(f"{side}_targets_misconceptions")))


def run(pop=None) -> tuple[str, pd.DataFrame | None]:
    """Returns (markdown section, per-experiment table or None)."""
    ensure_template()
    head = "## Learning-gain check (ASSISTments experiments)\n\n"
    df = pd.read_csv(FILE, dtype=str)
    df = df.dropna(subset=["experiment_id", "skills", "difficulty"])
    if df.empty:
        return head + (f"Not run yet: no experiments coded in {FILE}. See the top of validate_gains.py. "
                       "The data license must be confirmed first.\n"), None
    pop = pop or generate_class(POP_SIZE, seed=POP_SEED, school_type="public")
    rows, problems = [], []
    for _, r in df.iterrows():
        try:
            a, b = _condition(r, "a"), _condition(r, "b")
        except Exception as e:
            problems.append(f"{r['experiment_id']}: {e}")
            continue
        ga = predict_class(pop, a, with_range=False)["pct_correct"].mean() * 100
        gb = predict_class(pop, b, with_range=False)["pct_correct"].mean() * 100
        same_settings = {k: v for k, v in vars(a).items() if k != "name"} == \
                        {k: v for k, v in vars(b).items() if k != "name"}
        pred = "not representable" if same_settings else ("none" if abs(ga - gb) < SAME else
                                                          ("a" if ga > gb else "b"))
        obs = str(r.get("observed_winner") or "").strip().lower()
        rows.append(dict(experiment=r["experiment_id"], twin_gain_a=round(ga, 2), twin_gain_b=round(gb, 2),
                         twin_winner=pred, observed_winner=obs or "(not entered)",
                         reliable="yes" if _yes(r.get("reliable")) else "no"))
    res = pd.DataFrame(rows)
    if res.empty:
        return head + "No usable rows. " + "; ".join(problems) + "\n", None
    scored = res[(res["reliable"] == "yes") & res["observed_winner"].isin(["a", "b"])
                 & (res["twin_winner"] != "not representable")]
    nulls = res[(res["reliable"] == "no") & (res["twin_winner"] != "not representable")]
    unrep = res[res["twin_winner"] == "not representable"]
    text = [head, f"{len(res)} experiment(s) coded; {POP_SIZE} synthetic students per condition.\n\n"]
    if len(scored):
        hits = (scored["twin_winner"] == scored["observed_winner"]).sum()
        ties = (scored["twin_winner"] == "none").sum()
        text.append(f"- **Experiments with a reliable winner: {len(scored)}.** The twin picked the real winner in "
                    f"**{hits}** ({hits / len(scored):.0%}); it predicted no difference in {ties}. "
                    f"Guessing would pick the winner about half the time when it picks one.\n")
    else:
        text.append("- No experiment with a reliable winner has been entered yet.\n")
    if len(nulls):
        same = (nulls["twin_winner"] == "none").sum()
        text.append(f"- Experiments with no reliable difference: {len(nulls)}. The twin also predicted "
                    f"\"about the same\" for {same}.\n")
    if len(unrep):
        text.append(f"- Not representable in MIRROR's settings: {len(unrep)} (both conditions look the same to "
                    f"the model). Report this as a limit.\n")
    if problems:
        text.append("\nSkipped rows: " + "; ".join(problems) + "\n")
    from validate import _table
    text.append(f"\n{_table(res)}\n")
    return "".join(text), res


if __name__ == "__main__":
    print(run()[0])
