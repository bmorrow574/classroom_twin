"""
main.py — Build the classroom, create virtual students, seat them, then
test assignments and predict their effectiveness.

Run:  python main.py
Outputs:
  classroom_3d.html          3D model colored by current average score
  prediction_3d.html         3D model colored by predicted gain for the first assignment
  students.csv               one row per student with all stored info
  predictions.csv            per-student predictions for every assignment
"""

from pathlib import Path

import pandas as pd

from assignments import Assignment, compare_assignments, equity_report, predict_class
from classroom import Classroom
from students import generate_class

N_STUDENTS = 22
SEATING_CHART = Path("seating_chart.csv")   # edit this file to choose your own seating

# Try your own assignments here.
ASSIGNMENTS = [
    Assignment("Fractions worksheet", subject="math", difficulty=3, modality="reading/writing"),
    Assignment("Fraction pizza lab", subject="math", difficulty=3, modality="kinesthetic",
               group_work=True, scaffolded=True),
    Assignment("Online reading homework", subject="reading", difficulty=4, reading_load=5,
               homework=True, requires_internet=True),
]


def main():
    students = generate_class(N_STUDENTS, seed=42)   # change seed for a new class
    room = Classroom(n_desks=22)
    if SEATING_CHART.exists():
        room.seat_from_chart(students, SEATING_CHART)
        print(f"Seated students using your chart: {SEATING_CHART}")
    else:
        room.seat_students(students)
        room.save_seating_chart(SEATING_CHART)
        print(f"Created {SEATING_CHART} — edit it to choose your own seating, then run again.")
    room.print_desk_map()

    pd.DataFrame([s.to_flat_dict() for s in students]).to_csv("students.csv", index=False)
    room.build_figure(color_by="average").write_html("classroom_3d.html", include_plotlyjs="cdn")

    # --- Whole-class comparison ---
    print("WHOLE-CLASS PREDICTIONS")
    print(compare_assignments(students, ASSIGNMENTS).to_string(index=False))

    # --- Individual predictions ---
    all_preds = []
    for a in ASSIGNMENTS:
        df = predict_class(students, a)
        df.insert(0, "assignment", a.name)
        all_preds.append(df)
    pd.concat(all_preds).to_csv("predictions.csv", index=False)

    first = ASSIGNMENTS[0]
    df = all_preds[0]
    print(f"\nSTUDENTS WHO NEED ATTENTION — '{first.name}' (lowest predicted gain)")
    print(df[["student_id", "expected_gain", "completion_prob", "why"]].head(5).to_string(index=False))

    # --- Equity check: do predicted gains differ by group? ---
    for col in ("race_ethnicity", "gender", "adults_in_home"):
        print(f"\nEQUITY CHECK — '{first.name}' by {col}")
        print(equity_report(df, col).to_string())

    room.build_figure(color_by="prediction", predictions=df,
                      title_note=f" — {first.name}").write_html("prediction_3d.html", include_plotlyjs="cdn")


if __name__ == "__main__":
    main()
