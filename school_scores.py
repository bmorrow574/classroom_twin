"""school_scores.py — turn a school's published SAT, ACT or ERB results into the starting level of its
synthetic students.

How it works
  1. A score (an average, or the 25th and 75th percentile of a school's graduating class) is turned into a
     NATIONAL percentile with the tables below, then into SD units (0 = national average) with the normal curve.
  2. The class is built so its average equals the school's level. If the 25th and 75th percentiles are given,
     the spread matches them too (the middle 50% of a normal curve is 1.349 SD wide).
  3. Nothing about a school is ever sent to the SI. Teachers type the numbers (from their college counseling
     office's SAT/ACT summary or their ERB national-norm percentiles). A profile upload read by the SI was
     removed on Dec 9: many schools publish no scores, and profiles carry staff names and contact details.

Assumptions to state in the paper
  - SAT and ACT are taken in grades 11-12. MIRROR assumes a school stands in the same place relative to the
    nation in earlier grades.
  - A recent graduating class stands in for the current students.
  - ACT ranks compare with ACT-takers only (about a third of graduates), so an ACT conversion is rougher than
    an SAT one. SAT uses College Board's NATIONALLY REPRESENTATIVE percentiles (all U.S. 11th and 12th
    graders, whether or not they take the SAT).
  - ERB percentiles must be NATIONAL-norm percentiles, not independent-school norms.

Sources (each table also carries its own)
  SAT: College Board, "SAT Nationally Representative and User Percentiles",
       https://research.collegeboard.org/reports/sat-suite/understanding-scores/sat (no edition year is shown
       on the page; retrieved 2026-12-08; values checked twice).
  ACT: ACT Score National Ranks, 2024-2025 (graduates of 2022-2024) and 2026-2027 (graduates of 2024-2026),
       act.org (values checked twice).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from statistics import NormalDist

_N = NormalDist()

# ---------------------------------------------------------------------------
# Valid score ranges (checked when a teacher types numbers)
# ---------------------------------------------------------------------------
RANGES = {"SAT": (200, 800), "ACT": (1, 36), "ERB": (1, 99)}

# Which parts each test has, and which student level each part sets.
PARTS = {
    "SAT": {"reading_writing": ("Reading and Writing", "reading"), "math": ("Math", "math")},
    "ACT": {"english": ("English", "reading"), "reading": ("Reading", "reading"), "math": ("Math", "math"),
            "composite": ("Composite (used only if the parts are missing)", "both")},
    "ERB": {"reading": ("Reading comprehension", "reading"), "math": ("Mathematics", "math")},
}

# ---------------------------------------------------------------------------
# National tables: score -> national percentile ("1-" stored as 0.5, "99+" as 99.5)
# ---------------------------------------------------------------------------
SAT_TABLE = dict(
    label="College Board nationally representative percentiles (all U.S. 11th and 12th graders)",
    source="https://research.collegeboard.org/reports/sat-suite/understanding-scores/sat",
    retrieved="2026-12-08",
    note="College Board shows no edition year for this table; it is used for every class year. The SAT has "
         "used the 200-800 section scale since 2016 (digital since 2024).",
    reading_writing=[(200, 0.5), (250, 0.5), (300, 1), (350, 5), (400, 16), (450, 31), (500, 48), (550, 65),
                     (600, 79), (650, 90), (700, 97), (750, 99), (800, 99.5)],
    math=[(200, 0.5), (250, 0.5), (300, 1), (350, 5), (400, 15), (450, 29), (500, 47), (550, 68),
          (600, 81), (650, 90), (700, 95), (750, 98), (800, 99.5)],
)

ACT_TABLES = {
    "2024-2025": dict(
        label="ACT Score National Ranks 2024-2025 (ACT-tested graduates of 2022, 2023 and 2024)",
        source="https://act.org/content/dam/act/unsecured/documents/ACT-Score-National-Ranks-2024-2025.pdf",
        classes=(2022, 2023, 2024),
        english=[(1, 0.5), (10, 11), (13, 26), (16, 44), (19, 57), (22, 72), (25, 83), (28, 89), (31, 93),
                 (34, 97), (36, 99.5)],
        math=[(1, 0.5), (10, 1), (13, 9), (16, 43), (19, 63), (22, 73), (25, 84), (28, 93), (31, 97),
              (34, 99), (36, 99.5)],
        reading=[(1, 0.5), (10, 4), (13, 20), (16, 36), (19, 49), (22, 66), (25, 77), (28, 85), (31, 91),
                 (34, 97), (36, 99.5)],
    ),
    "2026-2027": dict(
        label="ACT Score National Ranks 2026-2027 (ACT-tested graduates of 2024, 2025 and 2026)",
        source="https://www.act.org/content/dam/act/unsecured/documents/act-score-national-ranks-2026-2027.pdf",
        classes=(2024, 2025, 2026),
        english=[(1, 0.5), (10, 11), (13, 28), (16, 46), (19, 58), (22, 74), (25, 84), (28, 90), (31, 94),
                 (34, 97), (36, 99.5)],
        math=[(1, 0.5), (10, 2), (13, 11), (16, 45), (19, 64), (22, 74), (25, 84), (28, 93), (31, 96),
              (34, 99), (36, 99.5)],
        reading=[(1, 0.5), (10, 5), (13, 22), (16, 37), (19, 51), (22, 66), (25, 78), (28, 85), (31, 91),
                 (34, 97), (36, 99.5)],
        composite=[(1, 0.5), (10, 2), (13, 20), (16, 41), (19, 58), (22, 72), (25, 83), (28, 91), (31, 96),
                   (34, 99), (36, 99.5)],
    ),
}
# The 2024-2025 composite column was not collected; a composite always uses the 2026-2027 table.

# Spread when only an average is given: the usual spread of the synthetic class (SD 1, as now).
DEFAULT_SPREAD = 1.0
MIN_SPREAD, MAX_SPREAD = 0.3, 1.5


def act_table_for(class_year: int | None) -> tuple[str, dict]:
    """The ACT table whose graduating classes include class_year (otherwise the nearest one)."""
    if class_year:
        for key, t in ACT_TABLES.items():
            if class_year in t["classes"]:
                return key, t
        key = min(ACT_TABLES, key=lambda k: min(abs(class_year - c) for c in ACT_TABLES[k]["classes"]))
        return key, ACT_TABLES[key]
    key = max(ACT_TABLES)
    return key, ACT_TABLES[key]


def _z_from_table(score: float, table: list[tuple[float, float]]) -> float:
    """Score -> national z, interpolating on the z scale between table rows."""
    pts = [(s, _N.inv_cdf(min(max(p, 0.5), 99.5) / 100)) for s, p in table]
    if score <= pts[0][0]:
        return pts[0][1]
    for (s0, z0), (s1, z1) in zip(pts, pts[1:]):
        if score <= s1:
            return z0 + (z1 - z0) * (score - s0) / (s1 - s0)
    return pts[-1][1]


def score_to_z(test: str, part: str, score: float, class_year: int | None = None) -> float:
    if test == "SAT":
        return _z_from_table(score, SAT_TABLE[part])
    if test == "ACT":
        _, t = act_table_for(class_year)
        table = t.get(part) or ACT_TABLES["2026-2027"][part]
        return _z_from_table(score, table)
    if test == "ERB":                                   # already a national percentile
        return _N.inv_cdf(min(max(score, 0.5), 99.5) / 100)
    raise ValueError(f"Unknown test {test}")


def check_entry(entry: dict) -> list[str]:
    """Problems with a school entry (empty list = fine)."""
    test = entry.get("test")
    if test not in RANGES:
        return ["Pick SAT, ACT or ERB."]
    lo, hi = RANGES[test]
    problems, any_number = [], False
    for part, (label, _) in PARTS[test].items():
        v = entry.get("parts", {}).get(part) or {}
        for k in ("mean", "p25", "p75"):
            x = v.get(k)
            if x in (None, ""):
                continue
            any_number = True
            if not (lo <= float(x) <= hi):
                problems.append(f"{test} {label}: {x} is outside the {test} range {lo}-{hi}.")
        if v.get("p25") not in (None, "") and v.get("p75") not in (None, "") and float(v["p25"]) > float(v["p75"]):
            problems.append(f"{test} {label}: the 25th percentile is higher than the 75th.")
    if not any_number:
        problems.append("Enter at least one score.")
    return problems


def _part_level(test: str, part: str, v: dict, class_year: int | None) -> tuple[float, float] | None:
    """(average z, spread) for one part, or None if it has no numbers."""
    p25, p75, mean = (v.get(k) for k in ("p25", "p75", "mean"))
    if p25 not in (None, "") and p75 not in (None, ""):
        z25, z75 = score_to_z(test, part, float(p25), class_year), score_to_z(test, part, float(p75), class_year)
        mu = (z25 + z75) / 2 if mean in (None, "") else score_to_z(test, part, float(mean), class_year)
        return mu, min(MAX_SPREAD, max(MIN_SPREAD, (z75 - z25) / 1.349))
    if mean not in (None, ""):
        return score_to_z(test, part, float(mean), class_year), DEFAULT_SPREAD
    return None


def levels_from_entry(entry: dict) -> dict | None:
    """{'math': (average, spread), 'reading': (average, spread), 'note': ...} in SD units, or None."""
    if not entry or check_entry(entry):
        return None
    test, year = entry["test"], entry.get("class_year")
    found: dict[str, list] = {"math": [], "reading": []}
    composite = None
    for part, (_, goes_to) in PARTS[test].items():
        lv = _part_level(test, part, entry.get("parts", {}).get(part) or {}, year)
        if lv is None:
            continue
        if goes_to == "both":
            composite = lv
        else:
            found[goes_to].append(lv)
    out = {}
    for k in ("math", "reading"):
        if found[k]:                                  # ACT English + Reading are averaged for reading
            out[k] = (sum(m for m, _ in found[k]) / len(found[k]), sum(s for _, s in found[k]) / len(found[k]))
        elif composite:
            out[k] = composite
    if not out:
        return None
    if test == "SAT":
        table = SAT_TABLE["label"]
    elif test == "ACT":
        table = act_table_for(year)[1]["label"]
    else:
        table = "ERB national-norm percentiles"
    out["note"] = (f"{entry.get('name') or 'Your school'}: {test}"
                   + (f", class of {year}" if year else "") + f". Converted with {table}.")
    return out


def describe_levels(levels: dict) -> str:
    """One line a teacher can read, e.g. 'Math: 82nd national percentile on average; Reading: 77th'."""
    def pct(z):
        p = round(_N.cdf(z) * 100)
        p = min(99, max(1, p))
        return f"{p}{'th' if 10 <= p % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(p % 10, 'th')}"
    bits = [f"{k.capitalize()}: {pct(levels[k][0])} national percentile on average"
            for k in ("math", "reading") if k in levels]
    return "; ".join(bits)


# ---------------------------------------------------------------------------
# The school list (online: on the storage disk; project lead approves new schools in tab 7)
# ---------------------------------------------------------------------------
LIST_FILE = Path("school_scores_list.json")


def load_list() -> dict:
    try:
        return json.loads(LIST_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_list(d: dict) -> None:
    LIST_FILE.write_text(json.dumps(d, indent=2))


def clean_code(code: str) -> str:
    return "".join(ch for ch in str(code) if ch.isalnum()).upper()


def listed(code: str) -> dict | None:
    """The APPROVED entry for this school code, or None."""
    e = load_list().get(clean_code(code))
    return e if e and e.get("status") == "approved" else None


def submit(entry: dict, by: str) -> None:
    """Add a school to the list as 'pending' (the project lead approves it in tab 7)."""
    code = clean_code(entry.get("code", ""))
    if not code:
        raise ValueError("A school code is needed to add the school to the list.")
    d = load_list()
    if d.get(code, {}).get("status") == "approved":
        raise ValueError("This school is already on the list. Use your own numbers instead, or ask the project "
                         "lead to update it.")
    d[code] = {**entry, "code": code, "status": "pending", "submitted_by": by,
               "submitted": date.today().isoformat()}
    save_list(d)


def set_status(code: str, status: str) -> None:
    d = load_list()
    code = clean_code(code)
    if code in d:
        if status == "rejected":
            d.pop(code)
        else:
            d[code]["status"] = status
            d[code]["approved"] = date.today().isoformat()
        save_list(d)
