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
               item_type=final["item_type"], rated_by=f"SI ({reader.LAST_MODEL or 'model'})")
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


# ---------------------------------------------------------------------------
# Many questions at once (spreadsheet)
# ---------------------------------------------------------------------------
# One row per question. The AI is given ONLY question_text; the percent-correct
# columns are saved after its rating, so the rating cannot depend on the result.
BATCH_COLUMNS = ["question_id", "year", "grade", "question_text", "pct_correct",
                 "pct_frl", "pct_not_frl", "pct_ell", "pct_iep"]
BATCH_REQUIRED = ["question_id", "question_text", "pct_correct"]
_GROUP_COLS = {"pct_frl": "actual_pct_frl", "pct_not_frl": "actual_pct_not_frl",
               "pct_ell": "actual_pct_ell", "pct_iep": "actual_pct_iep"}


def batch_template() -> str:
    """A blank spreadsheet (CSV) with one example row."""
    ex = pd.DataFrame([dict(question_id="2019-8M3 #12", year="2019", grade="8",
                            question_text="Paste the full question here, with the answer choices if it is multiple "
                                          "choice.", pct_correct=62, pct_frl="", pct_not_frl="", pct_ell="",
                            pct_iep="")], columns=BATCH_COLUMNS)
    return ex.to_csv(index=False)


def read_batch(file) -> pd.DataFrame:
    df = pd.read_csv(file, dtype=str).fillna("")
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    missing = [c for c in BATCH_REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("The spreadsheet needs these columns: " + ", ".join(BATCH_REQUIRED)
                         + ". Missing: " + ", ".join(missing) + ". Download the template to see the layout.")
    for c in BATCH_COLUMNS:
        if c not in df.columns:
            df[c] = ""
    df = df[df["question_text"].str.strip() != ""]
    return df[BATCH_COLUMNS]


def _num(v):
    v = str(v).strip().rstrip("%").strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        raise ValueError(f"'{v}' is not a number (percent columns need numbers like 62)") from None


def rate_batch(df: pd.DataFrame, ask_ai, on_progress=None) -> list[str]:
    """Rate every new row, then save its real result. Saves after each question, so a
    stopped run keeps what it finished. Returns one line per question for the teacher."""
    done = set(load()["item_id"].astype(str))
    out = []
    for i, r in enumerate(df.to_dict("records")):
        qid = str(r["question_id"]).strip() or f"row {i + 2}"
        if on_progress:
            on_progress(i, len(df), qid)
        if qid in done:
            out.append(f"{qid}: already rated — skipped")
            continue
        try:
            pct = _num(r["pct_correct"])
            if pct is None or not 0 <= pct <= 100:
                raise ValueError("pct_correct must be a number from 0 to 100")
            row, flags = rate(qid, r["year"], r["grade"] or "8", r["question_text"], ask_ai)   # text only
            add(row)
            set_actual(qid, pct, **{_GROUP_COLS[k]: _num(r[k]) for k in _GROUP_COLS if _num(r[k]) is not None})
            out.append(f"{qid}: difficulty {row['difficulty']}, real {pct:.0f}% correct"
                       + (f" (check: {'; '.join(flags)})" if flags else ""))
            done.add(qid)
        except Exception as e:          # noqa: BLE001 — keep going with the next question
            out.append(f"{qid}: NOT saved — {e}")
    if on_progress:
        on_progress(len(df), len(df), "")
    return out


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
        print(f"Saved the SI rating: skills {row['skills'] or '(none)'}, difficulty {row['difficulty']}, "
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
