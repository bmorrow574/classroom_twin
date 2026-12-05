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
    ka, va = _kind_of_answer(a)
    kb, vb = _kind_of_answer(b)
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
                low = clean(answer).lower()
                if "no solution" in low or "infinitely" in low or "all real" in low:
                    if len(eqs) != 1:
                        return "n/a", "special case with several equations: teacher checks"
                    e = sp.simplify(eqs[0])
                    if "no solution" in low:
                        ok = e.is_number and e != 0
                    else:
                        ok = e == 0
                    return ("pass", "checked the special case") if ok else ("fail", "special-case answer is wrong")
                return "fail", f"could not read a value from the answer '{answer}'"
            bad = [str(e) for e in eqs if not _is_zero(e.subs(asg))]
            if bad:
                return "fail", "the answer does not make the equation true when substituted back"
            return "pass", "answer substituted back into the equation"
        if kind == "same_line":
            if not lines_equal(equation(check["equation"]), equation(answer)):
                return "fail", "the answer is not the same line as the given equation"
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
