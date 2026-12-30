"""
math_check.py — The program's OWN math check for rewritten assignments (no AI).

The AI that rewrites an assignment also writes, for each math problem, a small
"check" that this file can verify with exact algebra (SymPy):

  solve            {"equations": ["3(x - 2) = 2x + 4"]}             answer like "x = 10"
                   The answer is substituted back into every equation.
  same_line        {"equation": "4x - 2y = 12"}                     answer like "y = 2x - 6"
                   The answer must describe exactly the same line.
  slope            {"points": [[-4, -1], [2, 8]]}                   answer like "3/2" or "undefined"
  line_through     {"points": [[2, 5]], "slope": "-3"}              answer like "y = -3x + 11"
                   (slope optional; with two points, give both points)
  intercepts       {"equation": "2x + 5y = 10"}                     answer like "x-intercept (5, 0); y-intercept (0, 2)"
  equivalent       {"expression": "3(x + 2) - x"}                   answer like "2x + 6"
  value            {"expression": "8 + 4*3"}                        answer like "20"
  none             open-ended or not checkable by algebra — the teacher checks it.

It also checks that the numbers in the check really appear in the problem
(so a check cannot quietly test a different problem than the one printed).

same_answer() decides whether two written answers mean the same thing; it is
used to compare the three independent AI solutions with the answer key.

This reduces errors. It cannot guarantee zero errors: a problem can be
correct algebra and still be a poor question, and "none" problems are not
checked by the program at all.
"""

from __future__ import annotations

import re
from fractions import Fraction

import sympy as sp
from sympy.parsing.sympy_parser import (convert_xor, implicit_multiplication_application,
                                        parse_expr, standard_transformations)

TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)
SYMBOLS = {c: sp.Symbol(c) for c in "abcdhkmnpqrstuvwxyz"}
SYMBOLS["C"] = sp.Symbol("C")
CHECK_KINDS = ("solve", "same_line", "slope", "line_through", "intercepts", "equivalent", "value", "none")
UNDEFINED_WORDS = ("undefined", "no slope", "does not exist", "dne")


class MathParseError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def clean(s: str) -> str:
    s = str(s)
    for a, b in (("−", "-"), ("–", "-"), ("—", "-"), ("×", "*"), ("·", "*"), ("÷", "/"),
                 ("²", "^2"), ("³", "^3"), ("$", ""), (" ", " ")):
        s = s.replace(a, b)
    s = re.sub(r"\bf\s*\(\s*x\s*\)", "y", s)        # f(x) = ... is the same as y = ...
    s = re.sub(r"(\d),(\d{3})\b", r"\1\2", s)       # 1,000 → 1000
    return s.strip().rstrip(".")


def expr(s: str):
    s = clean(s)
    if not s:
        raise MathParseError("empty")
    try:
        return parse_expr(s, local_dict=SYMBOLS, transformations=TRANSFORMS, evaluate=True)
    except Exception as e:
        raise MathParseError(f"cannot read '{s}'") from e


def equation(s: str):
    """'3x + y = 8' → sympy expression equal to zero (lhs - rhs)."""
    s = clean(s)
    if s.count("=") != 1:
        raise MathParseError(f"'{s}' is not one equation")
    left, right = s.split("=")
    return sp.expand(expr(left) - expr(right))


def assignments(s: str) -> dict:
    """'x = 3, y = -2' → {x: 3, y: -2} (numbers only)."""
    out = {}
    for name, val in re.findall(r"\b([a-zA-Z])\s*=\s*([^,;=]+?)(?=(?:,|;|\band\b|$|\s[a-zA-Z]\s*=))", clean(s)):
        try:
            v = expr(val)
        except MathParseError:
            continue
        if v.free_symbols:
            continue
        out[SYMBOLS.get(name, sp.Symbol(name))] = v
    return out


def points(s: str) -> list[tuple]:
    """All ordered pairs '(5, 0)' in a string."""
    out = []
    for a, b in re.findall(r"\(\s*([^(),]+?)\s*,\s*([^(),]+?)\s*\)", clean(s)):
        try:
            out.append((sp.nsimplify(expr(a)), sp.nsimplify(expr(b))))
        except (MathParseError, sp.SympifyError, TypeError):
            continue
    return out


def numbers_in(s: str) -> set[str]:
    """Numbers written in a string, normalized (−4 → 4, 2.50 → 2.5)."""
    out = set()
    for n in re.findall(r"\d+(?:\.\d+)?", clean(s)):
        out.add(str(Fraction(n).limit_denominator(1000)) if "." in n else str(int(n)))
    return out


def _is_zero(e) -> bool:
    try:
        return sp.simplify(e) == 0
    except Exception:
        return False


def _rhs_for_y(eq):
    y = SYMBOLS["y"]
    sol = sp.solve(eq, y)
    return sol[0] if len(sol) == 1 else None


def lines_equal(eq1, eq2) -> bool:
    """Two linear equations describe the same set of points."""
    syms = sorted((eq1.free_symbols | eq2.free_symbols), key=str)
    if not syms:
        return False
    for v in syms:                                   # solve both for the same variable
        s1, s2 = sp.solve(eq1, v), sp.solve(eq2, v)
        if len(s1) == 1 and len(s2) == 1:
            return _is_zero(s1[0] - s2[0])
    return False


# ---------------------------------------------------------------------------
# Comparing two written answers
# ---------------------------------------------------------------------------

_ALL = re.compile(r"\ball (?:the )?real|infinite(?:ly)?|any (?:real )?(?:number|value)|every (?:real )?number|all numbers|identity"
                  r"|∈\s*(?:ℝ|r\b|reals?)|\bin\s+(?:ℝ|r\b|reals?)|^ℝ$|mathbb\s*r\b")
_NONE = re.compile(r"no (?:real )?solutions?|∅|empty set|no such")


def special_case(s: str) -> str:
    """'all' for "all real numbers", "infinitely many solutions", "x ∈ ℝ"; 'none' for "no solution"; else ''."""
    low = clean(s).lower().replace("{", " ").replace("}", " ")
    return "all" if _ALL.search(low) else "none" if _NONE.search(low) else ""


def number_with_unit(s: str):
    """5 for "5 tickets", 8 for "$8 per week"; None if there isn't exactly one number, or it's an equation."""
    c = clean(s).lower()
    m = re.fullmatch(r"(?:about |he |she |they |it |saves? |emma )*(-?\d+(?:\.\d+)?(?:/\d+)?)((?:\s+[a-z]{2,}){1,5})", c)
    return sp.nsimplify(expr(m.group(1))) if m else None


def _kind_of_answer(s: str):
    """('undefined', None) | ('equation', eq) | ('assign', dict) | ('points', list) | ('expr', e) | ('text', str)"""
    c = clean(s).lower()
    if not c:
        return "empty", None
    if any(w in c for w in UNDEFINED_WORDS):
        return "undefined", None
    pts = points(s)
    if pts and len(re.sub(r"\(.*?\)", "", c).split()) <= 8:
        return "points", pts
    asg = assignments(s)
    if asg and len(asg) == len(re.findall(r"=", c)):
        return "assign", asg
    if c.count("=") == 1 and not re.search(r"[a-z]{2,}", re.sub(r"sqrt|pi", "", c)):
        try:
            return "equation", equation(s)
        except MathParseError:
            pass
    if len(c.split()) <= 6 and not re.search(r"[a-z]{2,}", re.sub(r"sqrt|pi", "", c)):
        try:
            e = expr(c)
            return "expr", e
        except MathParseError:
            pass
    return "text", re.sub(r"[^a-z0-9]+", " ", c).strip()


def _norm_answer(s: str) -> str:
    """Spelling-level normalization: x_1, x_{1} and x1 are the same; spaces, $ and a final period don't matter."""
    s = re.sub(r"_\{?([A-Za-z0-9]+)\}?", r"\1", str(s))
    s = s.replace("$", "").replace("\\", "").replace("−", "-")
    return re.sub(r"\s+", "", s).rstrip(".")


FILLER = {"a", "an", "the", "straight"}      # "line" = "a straight line"


_SLOPE = re.compile(r"(?:\bslope\b(?:\s*\(?m\)?)?|(?<![a-z0-9])m)\s*(?:=|:|is)?\s*(undefined|-?\d+(?:\.\d+)?(?:\s*/\s*\d+)?)")
_EQ_PART = re.compile(r"(?<![a-z0-9(])([^,;:]*?[xy][^,;:]*=[^,;:]*)")


def line_facts(s: str) -> dict:
    """What an answer about a line states: {"slope": ..., "y0": ..., "line": equation}.
    'y = 2x - 6, slope: 2, y-intercept: (0, -6)' states all three; 'm = 2, y-int. (0, -6)' states two."""
    c = re.sub(r"\s+", " ", clean(s).lower())
    facts: dict = {}
    m = _SLOPE.search(c)
    if m:
        facts["slope"] = "undefined" if m.group(1) == "undefined" else sp.nsimplify(expr(m.group(1)))
    # letters that aren't math ("slope", "y-intercept", "and") end an equation
    for part in re.split(r"[,;]|\band\b|\bslope\b|\by-?\s?int\w*\.?|\bx-?\s?int\w*\.?", re.sub(r"\([^()]*,[^()]*\)", ",", c)):
        part = part.strip(" :.")
        if part.count("=") == 1 and re.search(r"[xy]", part) and not re.search(r"[a-z]{2,}", part):
            try:
                eq = equation(part)
            except MathParseError:
                continue
            if eq.free_symbols and eq.free_symbols <= {SYMBOLS["x"], SYMBOLS["y"]}:
                facts["line"] = eq
                break
    pts = points(s)
    if len(pts) == 1 and pts[0][0] == 0 and ("slope" in facts or "line" in facts or re.search(r"\by-?\s?int", c)):
        facts["y0"] = pts[0][1]
    return facts


def _implied(facts: dict) -> dict:
    """facts plus the slope and y-intercept its equation implies (only where the answer didn't state them)."""
    out = dict(facts)
    if "line" in facts:
        rhs = _rhs_for_y(facts["line"])
        if rhs is not None:
            x = SYMBOLS["x"]
            out.setdefault("slope", sp.diff(rhs, x))
            out.setdefault("y0", rhs.subs(x, 0))
    return out


def same_line_facts(a: str, b: str) -> bool | None:
    """Compare two answers that state a slope, a y-intercept and/or an equation of the same line.
    None when at least one of them isn't that kind of answer. A slope of -2 against a slope of 2 is False even if
    the intercepts match (fixed Dec 30, 2026: only the points used to be compared)."""
    fa, fb = line_facts(a), line_facts(b)
    if max(len(fa), len(fb)) < 2 or not fa or not fb:
        return None
    ia, ib = _implied(fa), _implied(fb)
    shared = [k for k in ("slope", "y0") if k in ia and k in ib]
    if not shared:
        return None
    for k in shared:
        if "undefined" in (ia[k], ib[k]):
            if ia[k] != ib[k]:
                return False
        elif not _is_zero(ia[k] - ib[k]):
            return False
    return True


def same_answer(a: str, b: str) -> bool | None:
    """True / False, or None when the answers are open-ended text that can't be compared."""
    if _norm_answer(a) and _norm_answer(a) == _norm_answer(b):
        return True
    a = re.sub(r"_\{?([A-Za-z0-9]+)\}?", r"\1", str(a))
    b = re.sub(r"_\{?([A-Za-z0-9]+)\}?", r"\1", str(b))
    wa = set(re.findall(r"[a-z]+", a.lower())) - FILLER
    wb = set(re.findall(r"[a-z]+", b.lower())) - FILLER
    if wa and wa == wb and not re.search(r"[0-9=+*/^]", a + b):
        return True                           # same words apart from "a", "the", "straight"
    try:
        about_line = same_line_facts(a, b)
    except Exception:                         # noqa: BLE001 — not that kind of answer after all
        about_line = None
    if about_line is not None:
        return about_line
    if a.strip() and b.strip():
        sa, sb = special_case(a), special_case(b)
        if sa and sb:
            return sa == sb
        if sa or sb:                          # "all real numbers" against "x = 2" is a no; against prose, unclear
            other = _kind_of_answer(b if sa else a)[0]
            return None if other == "text" else False
    ka, va = _kind_of_answer(a)
    kb, vb = _kind_of_answer(b)
    ua, ub = number_with_unit(a) if ka == "text" else None, number_with_unit(b) if kb == "text" else None
    if ua is not None and ub is not None:     # "5 tickets" / "5 tickets were bought"
        return _is_zero(ua - ub)
    if ua is not None and (kb == "expr" or (kb == "assign" and len(vb) == 1)):
        return _is_zero(ua - (vb if kb == "expr" else next(iter(vb.values()))))
    if ub is not None and (ka == "expr" or (ka == "assign" and len(va) == 1)):
        return _is_zero(ub - (va if ka == "expr" else next(iter(va.values()))))
    if "empty" in (ka, kb):
        return False
    if ka == kb == "undefined":
        return True
    if "undefined" in (ka, kb):
        return False
    if ka == "points" or kb == "points":
        return ka == kb and sorted(map(str, va)) == sorted(map(str, vb))
    if ka == "assign" and kb == "assign":
        return set(va) == set(vb) and all(_is_zero(va[k] - vb[k]) for k in va)
    if ka == "assign" and kb == "expr" and len(va) == 1:
        return _is_zero(next(iter(va.values())) - vb)
    if kb == "assign" and ka == "expr" and len(vb) == 1:
        return _is_zero(next(iter(vb.values())) - va)
    if ka == "equation" and kb == "equation":
        return lines_equal(va, vb)
    if ka == "equation" and kb == "assign" or ka == "assign" and kb == "equation":
        eq, asg = (va, vb) if ka == "equation" else (vb, va)
        return lines_equal(eq, sp.expand(sum(k - v for k, v in asg.items()))) if len(asg) == 1 else False
    if ka == kb == "expr":
        return _is_zero(va - vb)
    if ka == kb == "text":
        if len(va.split()) > 3 or len(vb.split()) > 3:
            return None                       # explanations: the teacher compares them
        return va == vb
    if "text" in (ka, kb):                    # e.g. "the slope is 2" vs "2"
        text, other = (va, vb) if ka == "text" else (vb, va)
        k_other = kb if ka == "text" else ka
        nums = re.findall(r"-?\d+(?:\.\d+)?(?:/\d+)?", text)
        if k_other == "expr" and len(nums) == 1 and len(text.split()) <= 8:
            return _is_zero(expr(nums[0]) - other)
        return None if len(text.split()) > 3 else False
    return False


# ---------------------------------------------------------------------------
# Checking the teacher's own answer key, without the SI  (new Dec 30, 2026)
# ---------------------------------------------------------------------------
_LABEL = re.compile(r"(?:^|(?<=\s))(\d{1,2})\s*[.)](?=\s|$|[^\d\s])")
_ONLY_MATH = re.compile(r"[0-9a-z+\-*/^().= ]{3,80}")


def _solvable(s: str):
    """(variable, solutions, equation) for one equation in one unknown such as '3(2x + 1) - 4x = 17', else None.
    Only digits, one letter and + - * / ^ ( ) = are let through, so no other text ever reaches the solver."""
    c = clean(s).lower().strip(" :;,")
    if c.count("=") != 1 or not _ONLY_MATH.fullmatch(c) or re.search(r"[a-z]{2,}|\^\s*[^23 ]|\^\s*\d\d|\d{7,}", c):
        return None
    letters = set(re.findall(r"[a-z]", c))
    if len(letters) != 1 or not letters <= set(SYMBOLS):
        return None
    v = SYMBOLS[letters.pop()]
    try:
        eq = equation(c)
        poly = sp.Poly(eq, v) if eq.free_symbols else None
    except Exception:                         # noqa: BLE001 — not something the program can solve
        return None
    if poly is None:                          # the letter cancels: every number works, or none does
        return v, ("all" if _is_zero(eq) else "none"), re.sub(r"\s+", "", c)
    if poly.degree() > 2:
        return None
    return v, sp.solve(eq, v), re.sub(r"\s+", "", c)


def _is_label(before: str) -> bool:
    """The "2)" in "5(x + 2) = 35" is not problem 2, and neither is the "8." in "x = 8."."""
    return before.count("(") <= before.count(")") and not re.search(r"[=+\-*/^(,]\s*$", before)


def _nice_number(n) -> str:
    return str(sp.nsimplify(n))


def check_teacher_key(assignment: str, key: str) -> list[dict]:
    """Solves every numbered one-unknown equation in the assignment and compares it with the answers written in the
    key. No SI call. One row per solved problem: label, equation, solution, found (values in the key), status
    'match' | 'differs' | 'not found'. Problems the program can't solve (word problems, graphs) are left out."""
    problems: dict[str, tuple] = {}
    for line in str(assignment).splitlines():
        m = re.match(r"\s*(\d{1,2})\s*[.)]\s*(.+)$", line)
        got = _solvable(m.group(2)) if m else None
        if got and m.group(1) not in problems:
            problems[m.group(1)] = (*got, clean(m.group(2)))
    if not problems:
        return []
    by_eq = {}
    for lab, (_, _, flat, _) in problems.items():
        by_eq[flat] = None if flat in by_eq else lab      # the same equation twice: can't tell them apart
    found: dict[str, list[str]] = {lab: [] for lab in problems}

    def values(chunk: str, var) -> list[str]:
        # "x = 5", not "3x = 15", "x = 2y" or "x = 15/3 + 1"
        return re.findall(rf"(?<![\w.)/*^+-])(?<![+\-*/]\s){var}\s*=\s*(-?\s?\d+(?:\.\d+)?(?:\s*/\s*\d+)?)(?!\s*[\w(+\-*/^=]|\.\d)", chunk)

    current = None
    for line in clean(str(key)).lower().replace("\t", "   ").splitlines():
        line = clean(line)
        cuts = [m for m in _LABEL.finditer(line) if _is_label(line[:m.start()])]
        pieces = []
        if cuts and cuts[0].start() > 0:
            pieces.append((None, line[:cuts[0].start()]))
        for i, m in enumerate(cuts):
            pieces.append((m.group(1), line[m.end():cuts[i + 1].start() if i + 1 < len(cuts) else len(line)]))
        if not cuts:
            pieces = [(None, line)]
        for n, (label, chunk) in enumerate(pieces):
            if label is not None:
                current = label
            else:
                nxt = pieces[n + 1][0] if n + 1 < len(pieces) else None
                if nxt and re.fullmatch(r"\W*[a-z]\s*=\s*-?\s?[\d./ ]+\W*", chunk):
                    if nxt in problems:                # an answer box printed before "8."
                        found[nxt] += values(chunk, problems[nxt][0])
                    continue
            flat = re.sub(r"\s+", "", chunk)
            hit = next((lab for eq, lab in by_eq.items() if lab and eq in flat), None)
            if hit:                                     # work written elsewhere on the page, found by its equation
                current = hit
            elif label is None and re.search(r"[a-z]{3,}", chunk) and not re.search(r"answer|solution|check", chunk):
                current = None                          # a sentence: the work above has ended
            if current in problems:
                found[current] += values(chunk, problems[current][0])
    rows = []
    for lab, (v, sol, _, shown) in problems.items():
        vals = []
        for t in found[lab]:
            try:
                n = sp.nsimplify(expr(t))
            except MathParseError:
                continue
            if n not in vals:
                vals.append(n)
        if isinstance(sol, str):
            text = "all real numbers" if sol == "all" else "no solution"
            status = "differs" if vals else "not found"
        else:
            text = " or ".join(f"{v} = {_nice_number(x)}" for x in sol) or "no real solution"
            status = "not found" if not vals else ("match" if all(any(_is_zero(n - x) for x in sol) for n in vals)
                                                   else "differs")
        rows.append(dict(label=lab, equation=shown, solution=text, var=str(v),
                         found=[f"{v} = {_nice_number(n)}" for n in vals], status=status))
    return rows


# ---------------------------------------------------------------------------
# Checking one problem
# ---------------------------------------------------------------------------

def _numbers_from_check(check: dict) -> set[str]:
    out = set()
    for k in ("equations", "equation", "points", "slope", "expression"):
        v = check.get(k)
        if v is None:
            continue
        out |= numbers_in(" ".join(map(str, v)) if isinstance(v, list) else str(v))
    return out


def _same_equation(e1, e2) -> bool:
    """8x + 5 = 45 and 45 = 5 + 8x (or 16x + 10 = 90) are the same equation; x = 5 is its solution, not the same."""
    if e1.free_symbols != e2.free_symbols or not e1.free_symbols or _is_zero(e2):
        return False
    ratio = sp.simplify(e1 / e2)
    return ratio.is_number and ratio != 0


def _flat(s: str) -> str:
    c = re.sub(r"[a-z]{2,}", "|", clean(s).lower())            # words end an equation: "Solve 3x = 6"
    return re.sub(r"/\((\w+)\)", r"/\1", re.sub(r"\s+|\*", "", c))      # (x + 3)/(2) is (x + 3)/2


def printed_in(check: dict | None, problem_text: str) -> bool:
    """True if exactly what the check tests is printed in the problem, so a passed check is a proof for THIS problem
    and not for a slightly different one."""
    if not check:
        return False
    text, kind = _flat(problem_text), check.get("kind")
    asks_slope = "slope" in problem_text.lower()
    if kind == "solve":
        want = [str(e) for e in check.get("equations") or []]
    elif kind in ("same_line", "intercepts"):
        want = [str(check.get("equation") or "")]
    elif kind == "slope" and asks_slope:
        want = ["(" + ",".join(map(str, p)) + ")" for p in check.get("points") or []]
    else:
        return False
    # the character before and after must not be part of a longer equation: "3x+5=2" is not printed in "3x+5=20"
    return bool(want) and all(w and re.search(r"(?<![\w+\-*/^.)])" + re.escape(_flat(w)) + r"(?![\w+\-*/^(]|\.\d)", text)
                              for w in want)


def solution(check: dict | None) -> str | None:
    """The one right answer to a 'solve' check with one equation in one unknown ("x = 7"), else None."""
    eqs = (check or {}).get("equations") or []
    got = _solvable(str(eqs[0])) if (check or {}).get("kind") == "solve" and len(eqs) == 1 else None
    if not got:
        return None
    v, sol, _ = got
    if isinstance(sol, str):
        return "all real numbers" if sol == "all" else "no solution"
    return f"{v} = {_nice_number(sol[0])}" if len(sol) == 1 else None


def verify(check: dict | None, answer: str, problem_text: str = "") -> tuple[str, str]:
    """Returns (status, detail): status is 'pass', 'fail', or 'n/a'."""
    if not check or check.get("kind", "none") == "none":
        return "n/a", "not checkable by the program (teacher checks)"
    kind = check.get("kind")
    if kind not in CHECK_KINDS:
        return "fail", f"unknown check type '{kind}'"
    if problem_text:
        missing = _numbers_from_check(check) - numbers_in(problem_text) - {"0", "1"}
        if missing:
            return "fail", ("the program's check uses numbers not in the problem (" + ", ".join(sorted(missing))
                            + ") — the problem or its check may be wrong")
    if not str(answer or "").strip():
        return "fail", "no answer in the key"
    try:
        if kind == "solve":
            eqs = [equation(e) for e in check.get("equations", [])]
            asg = assignments(answer)
            if not eqs:
                return "fail", "no equation to check"
            if not asg:
                special = special_case(answer)
                if special:
                    if len(eqs) != 1:
                        return "n/a", "special case with several equations: teacher checks"
                    e = sp.simplify(eqs[0])
                    if special == "none":
                        ok = e.is_number and e != 0
                    else:
                        ok = e == 0
                    return ("pass", "checked the special case") if ok else ("fail", "special-case answer is wrong")
                given = _kind_of_answer(answer)
                if given[0] == "equation" and any(_same_equation(given[1], e) for e in eqs):
                    return "pass", "the same equation as the program's"        # "write an equation" problems
                one = number_with_unit(answer)
                if one is None and given[0] == "expr" and not given[1].free_symbols:
                    one = given[1]
                unknowns = set().union(*(e.free_symbols for e in eqs))
                if one is None or len(unknowns) != 1:
                    return "fail", f"could not read a value from the answer '{answer}'"
                asg = {unknowns.pop(): one}                                     # "5 tickets", "8"
            bad = [str(e) for e in eqs if not _is_zero(e.subs(asg))]
            if bad:
                return "fail", "the answer does not make the equation true when substituted back"
            return "pass", "answer substituted back into the equation"
        if kind == "same_line":
            facts = line_facts(answer)
            stated = facts.get("line")
            if stated is None:
                stated = equation(answer)
            if not lines_equal(equation(check["equation"]), stated):
                return "fail", "the answer is not the same line as the given equation"
            true = _implied({"line": stated})
            for k, name in (("slope", "slope"), ("y0", "y-intercept")):       # "y = 2x - 6, slope: 2, ..."
                if k in facts and k in true and (facts[k] == "undefined" or not _is_zero(facts[k] - true[k])):
                    return "fail", f"the {name} in the answer doesn't match its own equation"
            return "pass", "same line as the given equation"
        if kind == "slope":
            (x1, y1), (x2, y2) = [tuple(sp.nsimplify(expr(str(v))) for v in p) for p in check["points"][:2]]
            if x2 == x1:
                ok = _kind_of_answer(answer)[0] == "undefined"
                return ("pass", "vertical line: slope undefined") if ok else ("fail", "slope should be undefined")
            true = (y2 - y1) / (x2 - x1)
            k, v = _kind_of_answer(answer)
            if k == "assign" and len(v) == 1:
                v, k = next(iter(v.values())), "expr"
            if k != "expr" or not _is_zero(v - true):
                return "fail", f"slope from the two points is {true}"
            return "pass", "slope recomputed from the two points"
        if kind == "line_through":
            eq = equation(answer)
            x, y = SYMBOLS["x"], SYMBOLS["y"]
            for p in check.get("points", []):
                px, py = (sp.nsimplify(expr(str(v))) for v in p)
                if not _is_zero(eq.subs({x: px, y: py})):
                    return "fail", f"the line does not pass through ({px}, {py})"
            if check.get("slope") not in (None, ""):
                rhs = _rhs_for_y(eq)
                if rhs is None or not _is_zero(sp.diff(rhs, x) - expr(str(check["slope"]))):
                    return "fail", "the line has the wrong slope"
            return "pass", "line goes through the given point(s) with the given slope"
        if kind == "intercepts":
            eq = equation(check["equation"])
            x, y = SYMBOLS["x"], SYMBOLS["y"]
            want = set()
            xs, ys = sp.solve(eq.subs(y, 0), x), sp.solve(eq.subs(x, 0), y)
            if len(xs) == 1:
                want.add((sp.nsimplify(xs[0]), sp.Integer(0)))
            if len(ys) == 1:
                want.add((sp.Integer(0), sp.nsimplify(ys[0])))
            got = set(points(answer))
            if got != want:
                return "fail", "intercepts should be " + " and ".join(f"({a}, {b})" for a, b in sorted(want, key=str))
            return "pass", "intercepts recomputed from the equation"
        if kind in ("equivalent", "value"):
            e = expr(check["expression"])
            k, v = _kind_of_answer(answer)
            if k == "assign" and len(v) == 1:
                v, k = next(iter(v.values())), "expr"
            if k != "expr" or not _is_zero(e - v):
                return "fail", "the answer is not equal to the expression"
            if kind == "value" and v.free_symbols:
                return "fail", "the answer should be a number"
            return "pass", "answer equals the expression"
    except (MathParseError, KeyError, IndexError, TypeError, ValueError, sp.SympifyError) as e:
        return "fail", f"the program could not read the check ({e})"
    return "n/a", ""
