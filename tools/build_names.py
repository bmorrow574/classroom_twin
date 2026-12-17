"""
tools/build_names.py — Build data/names_by_birth_year.json, the name lists MIRROR uses for synthetic students.

SOURCES (both public domain, U.S. government):
  First names: Social Security Administration, "Beyond the Top 1000 Names", national data (names.zip,
               files yobYYYY.txt: name, sex, number of babies given that name in that birth year).
               https://www.ssa.gov/oact/babynames/limits.html
  Surnames:    U.S. Census Bureau, Frequently Occurring Surnames from the 2010 Census (Names_2010Census.csv).
               https://www2.census.gov/topics/genealogy/2010surnames/names.zip

WHAT IT KEEPS: for each birth year FIRST..LAST, the top TOP_FIRST girls' and boys' names with their counts, and the
top TOP_LAST surnames with their frequency per 100,000 people. Nothing else from either file is kept (the census
file's race and ethnicity columns are NOT used: names stay independent of every other trait).

RUN:  python3 tools/build_names.py FOLDER_WITH_YOB_FILES PATH_TO_Names_2010Census.csv
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

FIRST, LAST = 2000, 2025      # birth years kept (grades 6-12 for school years through the mid-2030s)
TOP_FIRST, TOP_LAST = 400, 2000
OUT = Path(__file__).resolve().parent.parent / "data" / "names_by_birth_year.json"


def surname_case(s: str) -> str:
    s = s.strip().title()
    return re.sub(r"^Mc([a-z])", lambda m: "Mc" + m.group(1).upper(), s)


def main(yob_dir: str, census_csv: str) -> None:
    first = {}
    for y in range(FIRST, LAST + 1):
        rows = [r for r in csv.reader(open(Path(yob_dir) / f"yob{y}.txt", encoding="utf-8")) if len(r) == 3]
        first[str(y)] = {sex: [[n, int(c)] for n, s, c in sorted((r for r in rows if r[1] == sex),
                                                                key=lambda r: -int(r[2]))[:TOP_FIRST]]
                         for sex in ("F", "M")}
    last = []
    for r in csv.DictReader(open(census_csv, encoding="utf-8")):
        if r["name"].upper() == "ALL OTHER NAMES":
            continue
        last.append([surname_case(r["name"]), float(r["prop100k"])])
        if len(last) == TOP_LAST:
            break
    OUT.write_text(json.dumps({
        "source": ("First names: Social Security Administration national baby-name data (yobYYYY.txt), top "
                   f"{TOP_FIRST} per sex per birth year {FIRST}-{LAST}, with counts. Surnames: U.S. Census Bureau, "
                   f"Frequently Occurring Surnames from the 2010 Census, top {TOP_LAST}, frequency per 100,000. "
                   "Built by tools/build_names.py. Public domain."),
        "first_by_birth_year": first, "last": last}, separators=(",", ":")))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
