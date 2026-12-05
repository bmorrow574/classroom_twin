"""
naep_rate.py — Rate released NAEP questions with AI, then type only the real result.
(New in version 3; replaces rating NAEP items by hand.)

Why: validate.py tests whether the twin predicts how hard real test questions were.
That test is fair only if each question is rated BEFORE anyone looks at how
students actually did. Here the AI rates the question from its pasted text (the
same reader and the same rules as for assignments), the row is saved, and only
then do you type the real national percent correct.

Run:   python3 naep_rate.py
       (or use tab 7 "Evidence checks" in the app)

For each question:
  1. Open the NAEP Questions Tool (nces.ed.gov/nationsreportcard/nqt) in a browser.
  2. Copy the question's text (and answer choices, if multiple choice). Don't look at the results yet.
  3. Paste it here; type END on its own line when done.
  4. The AI's rating is saved to validation/naep_items.csv.
  5. Now open the question's results and type the national percent correct.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

import reader

NAEP_FILE = Path("validation") / "naep_items.csv"
NAEP_COLUMNS = ["item_id", "year", "grade", "description", "skills", "difficulty", "steps",
                "reading_load", "item_type", "rated_by", "actual_pct_correct",
                "actual_pct_frl", "actual_pct_not_frl", "actual_pct_ell", "actual_pct_iep"]


def load() -> pd.DataFrame:
    if NAEP_FILE.exists():
        try:
            df = pd.read_csv(NAEP_FILE, dtype={"item_id": str})
            for c in NAEP_COLUMNS:
                if c not in df:
                    df[c] = pd.NA
            return df[NAEP_COLUMNS]
        except pd.errors.EmptyDataError:
            pass
    return pd.DataFrame(columns=NAEP_COLUMNS)


def save(df: pd.DataFrame) -> None:
    NAEP_FILE.parent.mkdir(exist_ok=True)
    df.to_csv(NAEP_FILE, index=False)


def rate(item_id: str, year: str, grade: str, text: str, ask_ai) -> tuple[dict, list[str]]:
    """AI rating of one question. Returns (row, flags). Does NOT save."""
    if len(text.split()) < 4:
        raise reader.ReaderError("Paste the full question text (at least a few words).")
    g = int(grade) if str(grade).strip().isdigit() and int(grade) in reader.cal.GRADES else 8
    result = reader.analyze_text(text, "pasted text", ask_ai, "math", g)
    final, flags = reader.auto_settings(result)
    row = dict(item_id=str(item_id).strip(), year=str(year).strip(), grade=str(grade).strip(),
               description=" ".join(text.split())[:100], skills=";".join(final.get("skills", [])),
               difficulty=final["difficulty"], steps=final["steps"], reading_load=final["reading_load"],
               item_type=final["item_type"], rated_by=f"AI ({reader.LAST_MODEL or 'model'})")
    return row, flags


def add(row: dict) -> None:
    df = load()
    if row["item_id"] in set(df["item_id"].astype(str)):
        raise ValueError(f"Question {row['item_id']} is already in {NAEP_FILE}.")
    df = pd.concat([df, pd.DataFrame([{c: row.get(c, pd.NA) for c in NAEP_COLUMNS}])], ignore_index=True)
    save(df)


def set_actual(item_id: str, pct_correct: float, **groups) -> None:
    """Type the real result AFTER the rating is saved. groups: actual_pct_frl=..., etc."""
    df = load()
    mask = df["item_id"].astype(str) == str(item_id)
    if not mask.any():
        raise ValueError(f"Question {item_id} has not been rated yet.")
    if not 0 <= float(pct_correct) <= 100:
        raise ValueError("Percent correct must be between 0 and 100.")
    df.loc[mask, "actual_pct_correct"] = float(pct_correct)
    for k, v in groups.items():
        if k in NAEP_COLUMNS and v not in (None, ""):
            df.loc[mask, k] = float(v)
    save(df)


def main():
    try:
        ask_ai = reader.make_ai_caller()
    except reader.ReaderError as e:
        sys.exit(str(e))
    print(__doc__.split("For each question:")[1])
    while True:
        item_id = input("\nNAEP question ID (Enter to stop): ").strip()
        if not item_id:
            break
        year = input("Year: ").strip()
        grade = input("Grade (e.g. 8): ").strip()
        print("Paste the question text. Type END on its own line when done:")
        lines = []
        while (line := input()) != "END":
            lines.append(line)
        try:
            row, flags = rate(item_id, year, grade, "\n".join(lines), ask_ai)
            add(row)
        except (reader.ReaderError, ValueError) as e:
            print(f"Not saved: {e}")
            continue
        print(f"Saved the AI rating: skills {row['skills'] or '(none)'}, difficulty {row['difficulty']}, "
              f"steps {row['steps']}, reading load {row['reading_load']}, {row['item_type']}.")
        for f in flags:
            print("  check: " + f)
        pct = input("NOW look up the national percent correct and type it (Enter to skip): ").strip()
        if pct:
            try:
                set_actual(item_id, float(pct))
                print("Saved.")
            except ValueError as e:
                print(f"Not saved: {e}")
    n = load()["actual_pct_correct"].notna().sum()
    print(f"\n{n} question(s) have a real result. validate.py needs at least 5 (aim for 25-30).")


if __name__ == "__main__":
    main()
