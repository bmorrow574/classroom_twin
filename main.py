"""
main.py — Build the classroom, create synthetic students, seat them, then
test assignments and predict how well they will work.

Run:  python3 main.py

Outputs (open the .html files in a browser):
  classroom_3d.html            3D room colored by current average score
  prediction_3d.html           3D room colored by predicted % correct — ORIGINAL assignment
  prediction_revised_3d.html   the same class with the REVISED assignment
  students.csv                 every synthetic student
  predictions.csv              per-student predictions for every assignment
  revision_comparison.csv      before/after change for each student
  seating_chart.csv            edit this to choose seats (created on first run)

Version 4: predictions use NAEP item statistics and published effect sizes only.
Version 3: the class-level equity check shows support groups (FRL, ELL, IEP);
race and gender are audited on 10,000 synthetic students in validate.py.
"""

from pathlib import Path

import pandas as pd

import calibration as cal
from assignments import (Assignment, compare_assignments, compare_versions, equity_report,
                         load_approved, predict_class)
from classroom import ChartMismatch, Classroom
from students import generate_class

# ---------------- Settings you can change ----------------
SCHOOL_TYPE = "public"        # "public" or "independent" (see calibration.SCHOOL_TYPES)
GRADES = (9,)                 # one grade, or several for a mixed-grade class
N_STUDENTS = 24               # 20-30
SEED = 42                     # change for a different (random) class
SEATING_CHART = Path("seating_chart.csv")

# The revise-and-retest pair: the same lesson before and after the teacher improves it.
ORIGINAL = Assignment(
    "Equations worksheet (original)", skills=["linear_equations"], difficulty=3, steps=3)
REVISED = Assignment(
    "Equations worksheet (revised)", skills=["linear_equations"], difficulty=2, steps=3,
    scaffolded=True, worked_examples=True, feedback="immediate")

# More sample assignments. Ones you approve in reader.py are added automatically.
OTHER_ASSIGNMENTS = [
    Assignment("Graphing lines online homework", skills=["graphing_lines"], difficulty=3,
               steps=2, feedback="immediate", homework=True, requires_internet=True),
    Assignment("Systems word problems (groups)", skills=["systems", "linear_equations"],
               difficulty=4, reading_load=4, steps=4, group_work=True),
    Assignment("Integer warm-up", skills=["integers"], difficulty=1, steps=1, item_type="mc"),
]


def seat_class(room, students):
    if SEATING_CHART.exists():
        try:
            room.seat_from_chart(students, SEATING_CHART)
            print(f"Seated students using your chart: {SEATING_CHART}")
            return
        except ChartMismatch:
            print("Your seating chart was for a different class — making a new one.")
    room.seat_students(students)
    room.save_seating_chart(SEATING_CHART)
    print(f"Created {SEATING_CHART} — edit it to choose your own seating, then run again.")


def main():
    students = generate_class(N_STUDENTS, seed=SEED, school_type=SCHOOL_TYPE, grades=GRADES)
    room = Classroom(n_desks=max(20, N_STUDENTS))
    seat_class(room, students)
    print(f"\nGrade(s) {', '.join(map(str, GRADES))} — {SCHOOL_TYPE} school, {N_STUDENTS} synthetic students")
    room.print_desk_map()

    pd.DataFrame([s.to_flat_dict() for s in students]).to_csv("students.csv", index=False)
    room.build_figure(color_by="average").write_html("classroom_3d.html", include_plotlyjs="cdn")

    approved = load_approved()
    if approved:
        print(f"Loaded {len(approved)} teacher-approved assignment(s) from assignments_approved/")
    assignments = [ORIGINAL, REVISED] + OTHER_ASSIGNMENTS + approved

    pd.set_option("display.width", 200)
    print("WHOLE-CLASS PREDICTIONS  (% correct; range = 10th-90th percentile; mean_gain = average points from the 80% target)")
    print(compare_assignments(students, assignments).to_string(index=False))

    all_preds = []
    for a in assignments:
        df = predict_class(students, a)
        df.insert(0, "assignment", a.name)
        all_preds.append(df)
    pd.concat(all_preds).to_csv("predictions.csv", index=False)

    # --- Revise and retest ---
    summary, per = compare_versions(students, ORIGINAL, REVISED)
    per.to_csv("revision_comparison.csv", index=False)
    print(f"\nREVISE AND RETEST — '{ORIGINAL.name}' → '{REVISED.name}'")
    print(summary[["assignment", "pct_correct", "pct_range", "pct_benefiting"]]
          .to_string(index=False))
    print("Biggest predicted improvements:")
    print(per[["name", "pct_correct_before", "pct_correct_after", "change"]].head(5).to_string(index=False))

    df = all_preds[0]
    print(f"\nSTUDENTS WHO NEED ATTENTION — '{ORIGINAL.name}' (farthest from 80%)")
    print(df[["name", "pct_correct", "expected_gain", "why"]].head(5).to_string(index=False))

    # --- Same assignment, different kinds of classes ---
    print(f"\nSAME ASSIGNMENT, DIFFERENT CLASSES — '{REVISED.name}'")
    rows = []
    for prof in cal.SCHOOL_TYPES:
        other = generate_class(N_STUDENTS, seed=SEED, school_type=prof, grades=GRADES)
        row = compare_assignments(other, [REVISED]).iloc[0].to_dict()
        row["assignment"] = prof
        rows.append(row)
    print(pd.DataFrame(rows).rename(columns={"assignment": "school_type"})
          [["school_type", "pct_correct", "pct_range", "pct_benefiting"]].to_string(index=False))

    # --- Fairness check (support groups; race and gender are audited on 10,000 students in validate.py) ---
    for col in ("frl", "ell", "iep"):
        print(f"\nEQUITY CHECK — '{ORIGINAL.name}' by {col}  (small groups: flags, not conclusions)")
        print(equity_report(df, col).to_string())

    room.build_figure(color_by="prediction", predictions=all_preds[0],
                      title_note=f" — {ORIGINAL.name}").write_html("prediction_3d.html", include_plotlyjs="cdn")
    room.build_figure(color_by="prediction", predictions=all_preds[1],
                      title_note=f" — {REVISED.name}").write_html("prediction_revised_3d.html",
                                                                  include_plotlyjs="cdn")
    print("\nDone. Open classroom_3d.html, prediction_3d.html and prediction_revised_3d.html in a browser.")


if __name__ == "__main__":
    main()
