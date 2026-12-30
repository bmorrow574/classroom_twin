"""
mathtext.py — Make math and science look right in the Word file.  (New in version 3.1.)

The AI writes math between dollar signs in LaTeX, the standard way to type math:
    $y = -\\frac{1}{2}x + 4$      $m = \\frac{y_2 - y_1}{x_2 - x_1}$      $x^2$      $\\sqrt{x}$
    $\\mathrm{H_2O}$              $9.8\\ \\mathrm{m/s^2}$                  $\\Delta t$
Money is written \\$8 so it isn't mistaken for math.

add_rich_text() turns that into real Word equations (stacked fractions, exponents,
subscripts, square roots, a true minus sign). The app shows the same math with
st.markdown, which understands $...$ directly.

Only a common subset of LaTeX is handled. Anything it can't read is printed as
plain text rather than dropped, so nothing disappears from the worksheet.
"""

from __future__ import annotations

import re
from xml.sax.saxutils import escape

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"

SYMBOLS = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "ne": "≠", "neq": "≠", "approx": "≈", "sim": "∼", "equiv": "≡", "propto": "∝", "infty": "∞",
    "circ": "°", "degree": "°", "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒",
    "leftrightarrow": "↔", "rightleftharpoons": "⇌", "perp": "⊥", "parallel": "∥", "angle": "∠",
    "triangle": "△", "in": "∈", "cup": "∪", "cap": "∩", "ldots": "…", "cdots": "⋯", "dots": "…",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "theta": "θ", "lambda": "λ",
    "mu": "μ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "omega": "ω",
    "Delta": "Δ", "Sigma": "Σ", "Omega": "Ω", "Theta": "Θ", "Pi": "Π", "%": "%", "$": "$", "{": "{", "}": "}",
    ",": " ", ";": " ", ":": " ", "!": "", " ": " ", "quad": "  ", "qquad": "    ", "left": "", "right": "",
    "lt": "<", "gt": ">", "#": "#", "&": "&",
}
TEXT_CMDS = {"text", "mathbb", "mathrm", "textrm", "mathbf", "textbf", "operatorname", "mbox", "unit"}
FRAC_CMDS = {"frac", "dfrac", "tfrac"}
UNICODE_FIX = {"-": "−", "*": "·"}


class _Parser:
    """Turns a LaTeX string into a list of OMML pieces."""

    def __init__(self, s: str):
        self.s, self.i = s, 0

    def peek(self):
        return self.s[self.i] if self.i < len(self.s) else ""

    def group(self) -> list[str]:
        """One argument: {...} or a single token."""
        while self.peek() == " ":
            self.i += 1
        if self.peek() == "{":
            self.i += 1
            out = self.seq(stop="}")
            if self.peek() == "}":
                self.i += 1
            return out
        return self.atom() or []

    def seq(self, stop: str = "") -> list[str]:
        out: list[str] = []
        while self.i < len(self.s) and self.peek() != stop:
            c = self.peek()
            if c in "^_":
                self.i += 1
                base = out.pop() if out else _run("")
                arg = self.group()
                sup = sub = None
                if c == "^":
                    sup = arg
                else:
                    sub = arg
                # x_1^2 or x^2_1
                if self.peek() and self.peek() in "^_" and self.peek() != c:
                    c2 = self.peek()
                    self.i += 1
                    arg2 = self.group()
                    if c2 == "^":
                        sup = arg2
                    else:
                        sub = arg2
                out.append(_script(base, sup, sub))
                continue
            pieces = self.atom()
            if pieces is None:
                break
            out.extend(pieces)
        return out

    def atom(self) -> list[str] | None:
        c = self.peek()
        if not c:
            return None
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", self.s[self.i:])
            name = m.group(1)
            self.i += m.end()
            if name in FRAC_CMDS:
                return [_frac(self.group(), self.group())]
            if name == "sqrt":
                deg = None
                if self.peek() == "[":
                    j = self.s.index("]", self.i)
                    deg = _Parser(self.s[self.i + 1:j]).seq()
                    self.i = j + 1
                return [_rad(self.group(), deg)]
            if name in TEXT_CMDS:
                start = self.i
                inner = self.group()
                raw = self.s[start:self.i].strip()
                if raw.startswith("{") and raw.endswith("}") and "\\" not in raw and "_" not in raw and "^" not in raw:
                    return [_run(raw[1:-1], plain=True)]
                return [_plain(p) for p in inner]
            if name in SYMBOLS:
                return [_run(SYMBOLS[name], plain=True)] if SYMBOLS[name] else []
            raise ValueError(f"unknown command \\{name}")
        if c == "{":
            return self.group()
        if c == "}":
            raise ValueError("unbalanced }")
        if c.isdigit() or (c == "." and self.s[self.i + 1:self.i + 2].isdigit()):
            m = re.match(r"\d*\.?\d+", self.s[self.i:])
            self.i += m.end()
            return [_run(m.group(0))]            # numbers: Word shows digits upright anyway
        self.i += 1
        if c == " ":
            return []
        if c.isalpha():
            return [_run(c)]
        return [_run(UNICODE_FIX.get(c, c), plain=True)]


def _run(t: str, plain: bool = False) -> str:
    rpr = '<m:rPr><m:sty m:val="p"/></m:rPr>' if plain else ""
    return f'<m:r>{rpr}<m:t xml:space="preserve">{escape(t)}</m:t></m:r>'


def _plain(piece: str) -> str:
    return piece.replace("<m:r><m:t", '<m:r><m:rPr><m:sty m:val="p"/></m:rPr><m:t')


def _e(pieces) -> str:
    return "".join(pieces) if isinstance(pieces, list) else pieces


def _frac(num, den) -> str:
    return f"<m:f><m:num>{_e(num)}</m:num><m:den>{_e(den)}</m:den></m:f>"


def _rad(body, deg=None) -> str:
    if deg:
        return f"<m:rad><m:deg>{_e(deg)}</m:deg><m:e>{_e(body)}</m:e></m:rad>"
    return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{_e(body)}</m:e></m:rad>'


def _script(base, sup, sub) -> str:
    if sup is not None and sub is not None:
        return f"<m:sSubSup><m:e>{base}</m:e><m:sub>{_e(sub)}</m:sub><m:sup>{_e(sup)}</m:sup></m:sSubSup>"
    if sup is not None:
        return f"<m:sSup><m:e>{base}</m:e><m:sup>{_e(sup)}</m:sup></m:sSup>"
    return f"<m:sSub><m:e>{base}</m:e><m:sub>{_e(sub)}</m:sub></m:sSub>"


def latex_to_omml(latex: str) -> str:
    """'\\frac{1}{2}x' → '<m:oMath ...>...</m:oMath>'. Raises ValueError if it can't be read."""
    p = _Parser(latex.strip())
    pieces = p.seq()
    if p.i < len(p.s):
        raise ValueError("could not read the whole expression")
    return f'<m:oMath xmlns:m="{M_NS}">{"".join(pieces)}</m:oMath>'


# ---------------------------------------------------------------------------
# Splitting text into words and math
# ---------------------------------------------------------------------------

_MATH = re.compile(r"(?<!\\)\$(.+?)(?<!\\)\$")


def split_math(text: str) -> list[tuple[str, str]]:
    """'Solve $x^2 = 4$.' → [('text', 'Solve '), ('math', 'x^2 = 4'), ('text', '.')]"""
    out, pos = [], 0
    for m in _MATH.finditer(text):
        if m.start() > pos:
            out.append(("text", text[pos:m.start()]))
        out.append(("math", m.group(1)))
        pos = m.end()
    if pos < len(text):
        out.append(("text", text[pos:]))
    return [(k, v.replace("\\$", "$") if k == "text" else v) for k, v in out]


def plain_math(latex: str) -> str:
    """Readable plain-text version (for logs, solving prompts, and fallbacks)."""
    s = latex
    for _ in range(3):
        s = re.sub(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}",
                   lambda m: f"({m.group(1)}/{m.group(2)})" if re.fullmatch(r"[\w.]+", m.group(1)) and
                   re.fullmatch(r"[\w.]+", m.group(2)) else f"({m.group(1)})/({m.group(2)})", s)
    s = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", s)
    s = re.sub(r"\\(?:text|mathbb|mathrm|textrm|mathbf|operatorname|mbox|unit)(?=\{)", "", s)
    s = re.sub(r"\\sqrt\[([^\]]*)\]", r"root \1 of ", s)
    s = re.sub(r"\\([,;:! ])", " ", s)
    s = re.sub(r"\\([A-Za-z]+)", lambda m: SYMBOLS.get(m.group(1), m.group(1)), s)
    s = s.replace("{", "").replace("}", "").replace("\\", "")
    return re.sub(r"(?<![\w)])\(([\w.]+/[\w.]+)\)(?![\w(])", r"\1", s)


def to_plain(text: str) -> str:
    """A whole sentence with $...$ math → plain text."""
    return "".join(v if k == "text" else plain_math(v) for k, v in split_math(text))


def fix_latex_escapes(raw: str) -> str:
    """The AI should write \\frac in JSON, but sometimes writes \frac, which JSON reads as a form feed
    plus 'rac'. Double a single backslash in front of any LaTeX command we know."""
    known = set(SYMBOLS) | TEXT_CMDS | FRAC_CMDS | {"sqrt", "textit", "emph"}
    raw = re.sub(r"(?<!\\)\\([A-Za-z]+)",
                 lambda m: ("\\\\" if m.group(1) in known else "\\") + m.group(1), raw)
    # a backslash JSON can't read (\' \` \^ \~ ...) would break the whole reply: double it
    return re.sub(r'(?<!\\)((?:\\\\)*)\\(?=[^"\\/bfnrtu])', lambda m: m.group(1) + "\\\\", raw)


_SUPER = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def pretty(text: str) -> str:
    """Typed math the way it is printed: 2^3 → 2³, 2 x 3 → 2 × 3, x - 4 → x − 4, 3*x → 3·x. For showing only: the SI
    and the algebra checks still get the typed form."""
    s = re.sub(r"\^\{?(-?\d+)\}?", lambda m: m.group(1).translate(_SUPER), str(text))
    s = re.sub(r"(?<=\d) x (?=\d)", " × ", s)
    s = re.sub(r"(?<=[\w)])\s?\*\s?(?=[\w(])", "·", s)
    s = re.sub(r"(?<=[\w)] )-(?= [\w(])", lambda m: "−", s) if re.search(r"\d|=", s) else s
    return re.sub(r"(?<![\w)])-(?=\d|[a-z]\b|\()", "−", s)


def answer_latex(answer: str) -> str:
    """A plain answer like '-1/2', 'y = 2x - 6', '(5, 0)' → LaTeX for the answer key."""
    a = answer.strip()
    if "$" in a:
        return a
    if not re.fullmatch(r"[\sA-Za-z0-9=+\-−*/^().,;:≤≥<>]+", a) or len(re.findall(r"[A-Za-z]{3,}", a)) > 0:
        return a.replace("$", "\\$")                       # words: keep as text
    s = re.sub(r"\(\s*(-?\d+)\s*/\s*(\d+)\s*\)", r"\\frac{\1}{\2}", a)
    s = re.sub(r"(?<![\w.)])(\d+)\s*/\s*(\d+)(?![\w.(])", r"\\frac{\1}{\2}", s)
    s = re.sub(r"\^(\-?\d+)", r"^{\1}", s)
    return f"${s}$"


def add_rich_text(paragraph, text: str, size=None, italic: bool = False, bold: bool = False):
    """Add text with $...$ math to a python-docx paragraph, math as real Word equations."""
    from docx.oxml import parse_xml
    for kind, value in split_math(text):
        if kind == "text":
            if value:
                r = paragraph.add_run(value)
                r.italic, r.bold = italic or None, bold or None
                if size:
                    r.font.size = size
            continue
        try:
            paragraph._p.append(parse_xml(latex_to_omml(value)))
        except Exception:          # noqa: BLE001 — never lose text: print it plainly instead
            r = paragraph.add_run(plain_math(value))
            r.italic = italic or None
            if size:
                r.font.size = size
    return paragraph


# ---------------------------------------------------------------------------
# Repairing text the AI wrote with codes instead of real characters  (version 3.2)
# ---------------------------------------------------------------------------

_ACCENTS = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "c": "\u0327", "v": "\u030c"}


def clean_text(text: str) -> str:
    """'R\\'{e}gime' → 'Régime', '\\u201c' → '“', ``quotes'' → “quotes”, \\textit{x} → x.
    Math between $ signs is left alone."""
    import unicodedata
    if not text:
        return text
    text = re.sub(r"\\+u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    out = []
    for kind, value in split_math(text):
        if kind == "math":
            out.append(f"${value}$")
            continue
        v = re.sub(r"\\+([`'^\"~cv])\{?([A-Za-z])\}?",
                   lambda m: unicodedata.normalize("NFC", m.group(2) + _ACCENTS[m.group(1)]), value)
        v = re.sub(r"\\+(?:textit|textbf|emph|text|textrm)\{([^{}]*)\}", r"\1", v)
        v = v.replace("``", "“").replace("''", "”").replace("\\$", "$")
        out.append(v.replace("$", "\\$"))
    return "".join(out)
