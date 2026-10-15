"""
main.py — Build the classroom, create virtual students, seat them, and export.

Run:  python main.py
Outputs:
  classroom_3d.html   interactive 3D model (open in any browser; hover a desk)
  students.csv        one row per student with all stored info
"""

import pandas as pd

from classroom import Classroom
from students import generate_class

N_STUDENTS = 22

def main():
    students = generate_class(N_STUDENTS, seed=42)   # change seed for a new class
    room = Classroom(n_desks=22)
    room.seat_students(students)

    df = pd.DataFrame([s.to_flat_dict() for s in students])
    df.to_csv("students.csv", index=False)

    room.build_figure(color_by="average").write_html("classroom_3d.html", include_plotlyjs="cdn")

    print(f"Seated {len(students)} students at {len(room.desks)} desks.\n")
    print(df[["student_id", "desk_number", "score_average",
              "ses_household_income_band", "ses_free_reduced_lunch"]].to_string(index=False))
    print("\nClass average:", round(df["score_average"].mean(), 1))
    print("Lookup example:", room.find_student("S5-0007").student_id,
          "→ desk", room.find_student("S5-0007").desk_number)

if __name__ == "__main__":
    main()
