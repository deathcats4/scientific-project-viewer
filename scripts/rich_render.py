#!/usr/bin/env python3
"""Offline publication-grade renderer for scientific Markdown:
- LaTeX display ($$...$$) and inline ($...$) math -> native HTML/CSS fractions, scripts, Greek symbols (zero CDN)
- Markdown pipe tables -> clean academic three-line (booktabs) HTML tables with alignment & scroll wrapper
- Safe chemical formula / ion / unit subscript & superscript styling for display layer only
"""

from __future__ import annotations

import html
import re
from string import ascii_lowercase, ascii_uppercase, digits

_MATH_LETTERS = ascii_uppercase + ascii_lowercase
_MATH_ALPHABETS = {
    r"\mathcal": str.maketrans(
        _MATH_LETTERS,
        "𝒜ℬ𝒞𝒟ℰℱ𝒢ℋℐ𝒥𝒦ℒℳ𝒩𝒪𝒫𝒬ℛ𝒮𝒯𝒰𝒱𝒲𝒳𝒴𝒵"
        "𝒶𝒷𝒸𝒹ℯ𝒻ℊ𝒽𝒾𝒿𝓀𝓁𝓂𝓃ℴ𝓅𝓆𝓇𝓈𝓉𝓊𝓋𝓌𝓍𝓎𝓏",
    ),
    r"\mathbb": str.maketrans(
        _MATH_LETTERS + digits,
        "𝔸𝔹ℂ𝔻𝔼𝔽𝔾ℍ𝕀𝕁𝕂𝕃𝕄ℕ𝕆ℙℚℝ𝕊𝕋𝕌𝕍𝕎𝕏𝕐ℤ"
        "𝕒𝕓𝕔𝕕𝕖𝕗𝕘𝕙𝕚𝕛𝕜𝕝𝕞𝕟𝕠𝕡𝕢𝕣𝕤𝕥𝕦𝕧𝕨𝕩𝕪𝕫"
        "𝟘𝟙𝟚𝟛𝟜𝟝𝟞𝟟𝟠𝟡",
    ),
    r"\mathfrak": str.maketrans(
        _MATH_LETTERS,
        "𝔄𝔅ℭ𝔇𝔈𝔉𝔊ℌℑ𝔍𝔎𝔏𝔐𝔑𝔒𝔓𝔔ℜ𝔖𝔗𝔘𝔙𝔚𝔛𝔜ℨ"
        "𝔞𝔟𝔠𝔡𝔢𝔣𝔤𝔥𝔦𝔧𝔨𝔩𝔪𝔫𝔬𝔭𝔮𝔯𝔰𝔱𝔲𝔳𝔴𝔵𝔶𝔷",
    ),
}

LATEX_SYMBOLS = {
    r"\times": "×",
    r"\cdot": "·",
    r"\pm": "±",
    r"\mp": "∓",
    r"\div": "÷",
    r"\le": "≤",
    r"\leq": "≤",
    r"\leqslant": "≤",
    r"\ge": "≥",
    r"\geq": "≥",
    r"\geqslant": "≥",
    r"\bot": "⊥",
    r"\ell": "ℓ",
    r"\limits": "",
    r"\nolimits": "",
    r"\displaystyle": "",
    r"\textstyle": "",
    r"\neq": "≠",
    r"\ne": "≠",
    r"\approx": "≈",
    r"\sim": "∼",
    r"\equiv": "≡",
    r"\propto": "∝",
    r"\ll": "≪",
    r"\gg": "≫",
    r"\in": "∈",
    r"\notin": "∉",
    r"\subset": "⊂",
    r"\subseteq": "⊆",
    r"\cup": "∪",
    r"\cap": "∩",
    r"\forall": "∀",
    r"\exists": "∃",
    r"\nabla": "∇",
    r"\to": "→",
    r"\rightarrow": "→",
    r"\Rightarrow": "⇒",
    r"\leftarrow": "←",
    r"\Leftarrow": "⇐",
    r"\leftrightarrow": "↔",
    r"\Leftrightarrow": "⇔",
    r"\infty": "∞",
    r"\partial": "∂",
    r"\sum": "∑",
    r"\prod": "∏",
    r"\coprod": "∐",
    r"\int": "∫",
    r"\iint": "∬",
    r"\iiint": "∭",
    r"\oint": "∮",
    r"\langle": "⟨",
    r"\rangle": "⟩",
    r"\lfloor": "⌊",
    r"\rfloor": "⌋",
    r"\lceil": "⌈",
    r"\rceil": "⌉",
    r"\perp": "⊥",
    r"\parallel": "∥",
    r"\angle": "∠",
    r"\hbar": "ℏ",
    r"\Re": "ℜ",
    r"\Im": "ℑ",
    r"\emptyset": "∅",
    r"\wedge": "∧",
    r"\vee": "∨",
    r"\cong": "≅",
    r"\simeq": "≃",
    r"\therefore": "∴",
    r"\because": "∵",
    r"\prec": "≺",
    r"\succ": "≻",
    r"\oplus": "⊕",
    r"\otimes": "⊗",
    r"\odot": "⊙",
    r"\mapsto": "↦",
    r"\vdots": "⋮",
    r"\ddots": "⋱",
    r"\triangle": "△",
    r"\bigcirc": "○",
    r"\supset": "⊃",
    r"\supseteq": "⊇",
    r"\backslash": "\\",
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\Gamma": "Γ",
    r"\delta": "δ",
    r"\Delta": "Δ",
    r"\epsilon": "ε",
    r"\varepsilon": "ε",
    r"\zeta": "ζ",
    r"\eta": "η",
    r"\theta": "θ",
    r"\Theta": "Θ",
    r"\kappa": "κ",
    r"\lambda": "λ",
    r"\Lambda": "Λ",
    r"\mu": "μ",
    r"\nu": "ν",
    r"\xi": "ξ",
    r"\pi": "π",
    r"\Pi": "Π",
    r"\rho": "ρ",
    r"\sigma": "σ",
    r"\Sigma": "Σ",
    r"\tau": "τ",
    r"\phi": "φ",
    r"\varphi": "φ",
    r"\Phi": "Φ",
    r"\chi": "χ",
    r"\psi": "ψ",
    r"\Psi": "Ψ",
    r"\omega": "ω",
    r"\Omega": "Ω",
    r"\degree": "°",
    r"\circ": "°",
    r"\permil": "‰",
    r"\%": "%",
    r"\$": "$",
    r"\&": "&",
    r"\#": "#",
    r"\|": "|",
    r"\{": "{",
    r"\}": "}",
    r"\,": " ",
    r"\;": " ",
    r"\:": " ",
    r"\ ": " ",
    r"\quad": "  ",
    r"\qquad": "    ",
    r"\!": "",
    r"\left": "",
    r"\right": "",
    r"\big": "",
    r"\Big": "",
    r"\bigg": "",
    r"\Bigg": "",
    r"\bigl": "",
    r"\bigr": "",
    r"\Bigl": "",
    r"\Bigr": "",
    r"\biggl": "",
    r"\biggr": "",
    r"\Biggl": "",
    r"\Biggr": "",
    r"\middle": "",
    r"\ldots": "…",
    r"\cdots": "⋯",
    r"\dots": "…",
    r"\lvert": "|",
    r"\rvert": "|",
    r"\vert": "|",
    r"\prime": "′",
    r"\sin": "sin",
    r"\cos": "cos",
    r"\tan": "tan",
    r"\arctan": "arctan",
    r"\arcsin": "arcsin",
    r"\arccos": "arccos",
    r"\lg": "lg",
    r"\ln": "ln",
    r"\log": "log",
    r"\max": "max",
    r"\min": "min",
    r"\exp": "exp",
    r"\sec": "sec",
    r"\csc": "csc",
    r"\cot": "cot",
    r"\lim": "lim",
    r"\sup": "sup",
    r"\inf": "inf",
    r"\arg": "arg",
    r"\det": "det",
}

# Conservative cross-discipline allowlist for common chemical formulas, ions, isotopes & units
CHEM_FORMULA_PATTERNS = (
    (re.compile(r"\b(T?Fe)2(O)3\b"), r"\1<sub>2</sub>\2<sub>3</sub>"),
    (re.compile(r"\b(Al)2(O)3\b"), r"\1<sub>2</sub>\2<sub>3</sub>"),
    (re.compile(r"\b(Ca|Mg|Ba|Sr)(CO)3\b"), r"\1\2<sub>3</sub>"),
    (re.compile(r"\b(Si|Ti|Mn|U|S|C|N)(O)2\b"), r"\1\2<sub>2</sub>"),
    (re.compile(r"\b(Na|K|H)2(O)\b"), r"\1<sub>2</sub>\2"),
    (re.compile(r"\b(H)2(O)2\b"), r"\1<sub>2</sub>\2<sub>2</sub>"),
    (re.compile(r"\b(H)2(SO)4\b"), r"\1<sub>2</sub>\2<sub>4</sub>"),
    (re.compile(r"\b(P)2(O)5\b"), r"\1<sub>2</sub>\2<sub>5</sub>"),
    (re.compile(r"\b(C)(H)4\b"), r"\1\2<sub>4</sub>"),
    (re.compile(r"\b(N)(H)3\b"), r"\1\2<sub>3</sub>"),
    (re.compile(r"\b(N)(H)4(\+)"), r"\1\2<sub>4</sub><sup>\3</sup>"),
    (re.compile(r"\b(N)(O)3(-)"), r"\1\2<sub>3</sub><sup>\3</sup>"),
    (re.compile(r"\b(P)(O)4(3-)"), r"\1\2<sub>4</sub><sup>\3</sup>"),
    (re.compile(r"\b(CO)3\b"), r"\1<sub>3</sub>"),
    (re.compile(r"\b(SO)4\b"), r"\1<sub>4</sub>"),
    (re.compile(r"\b(O|N|H)2\b(?![A-Za-z0-9])"), r"\1<sub>2</sub>"),
    (re.compile(r"\b(Fe)(3\+|2\+)"), r"\1<sup>\2</sup>"),
    (re.compile(r"\b(Ca|Mg|Mn|U|Cu|Zn|Pb)(2\+|4\+|6\+)"), r"\1<sup>\2</sup>"),
    (re.compile(r"\b(La/Yb)N\b"), r"\1<sub>N</sub>"),
    (re.compile(r"\b(mm|cm|km|m|µm|μm|nm)([23])\b"), r"\1<sup>\2</sup>"),
    (re.compile(r"\b(m|cm|km|s|kg|mol|L)(-[123])\b"), r"\1<sup>\2</sup>"),
    (re.compile(r"\bR2(?=\s*[=<>≤≥])"), r"<em>R</em><sup>2</sup>"),
)

DISPLAY_MATH_RE = re.compile(
    r"^\s*\$\$(.+?)\$\$\s*(?:[\(（]\s*([A-Za-z0-9.\-]+)\s*[\)）])?\s*$",
    re.DOTALL,
)
DISPLAY_TEX_ENV_RE = re.compile(
    r"^\s*\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?)\}(.*?)\\end\{\1\}\s*$",
    re.DOTALL,
)
INLINE_MATH_RE = re.compile(r"(?<![\\$])\$(?!\$)((?:\\[^\r\n]|[^\\$\r\n])+?)\$(?!\$)")
INLINE_SCRIPT_RE = re.compile(r"([_^])\{([^{}\r\n]+)\}")
INLINE_SCIENTIFIC_RE = re.compile(f"{INLINE_MATH_RE.pattern}|{INLINE_SCRIPT_RE.pattern}")
_SAFE_MD_LINK_RE = re.compile(
    r"\[([^\[\]\n]+)\]\((https?://[^\s()<>]*(?:\([^\s()<>]*\)[^\s()<>]*)*)\)"
)
_SAFE_AUTOLINK_RE = re.compile(r"<(https?://[^\s<>]+)>")
_PANDOC_SUB_RE = re.compile(r"(?<=[\w)*\]])(?<!~)~([^~\s]{1,24})~(?!~)")
_PANDOC_SUP_RE = re.compile(r"(?<=[\w)*\]])\^([^\^\s]{1,24})\^")


def _read_braced_group(s: str, pos: int) -> tuple[str, int]:
    """Read `{...}` starting at pos (supporting nested braces), or a single token."""
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n:
        return "", pos
    if s[pos] == "{":
        depth = 0
        start = pos + 1
        i = pos
        while i < n:
            ch = s[i]
            if ch == "\\" and i + 1 < n and s[i + 1] in "{}\\":
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return s[start:i], i + 1
            i += 1
        return s[start:], n
    # Single command (including unary commands like \text{N}, \mathrm{N}, \mathbf{x}) or single char
    if s[pos] == "\\":
        m = re.match(r"\\[A-Za-z]+|\\.", s[pos:])
        if m:
            cmd = m.group(0)
            after_cmd = pos + len(cmd)
            if cmd in (r"\text", r"\mathrm", r"\rm", r"\operatorname", r"\mathbf", r"\boldsymbol", r"\bm", r"\mathit", r"\bar", r"\overline", r"\underline", r"\hat", r"\tilde", r"\vec", r"\sqrt", r"\mathcal", r"\mathbb", r"\mathfrak", r"\dot", r"\ddot"):
                arg, end_pos = _read_braced_group(s, after_cmd)
                return f"{cmd}{{{arg}}}", end_pos
            return cmd, after_cmd
    return s[pos], pos + 1


_ENV_TAG_RE = re.compile(r"\\(begin|end)\{([A-Za-z*]+)\}")
_MATRIX_FENCES = {
    "cases": ("{", ""),
    "matrix": ("", ""),
    "pmatrix": ("(", ")"),
    "bmatrix": ("[", "]"),
    "Bmatrix": ("{", "}"),
    "vmatrix": ("|", "|"),
    "Vmatrix": ("‖", "‖"),
    "aligned": ("", ""),
    "align": ("", ""),
    "align*": ("", ""),
    "gathered": ("", ""),
    "split": ("", ""),
}


def _find_top_matrix_env(expr: str, start: int = 0) -> tuple[int, int, str, str] | None:
    """Find the next balanced top-level supported matrix/align/cases environment using a stack."""
    pos = start
    while True:
        m = _ENV_TAG_RE.search(expr, pos)
        if not m:
            return None
        kind, env = m.group(1), m.group(2)
        if kind != "begin" or env not in _MATRIX_FENCES:
            pos = m.end()
            continue
        outer_start = m.start()
        inner_start = m.end()
        stack = [env]
        scan = inner_start
        while stack:
            tm = _ENV_TAG_RE.search(expr, scan)
            if not tm:
                return None
            t_kind, t_env = tm.group(1), tm.group(2)
            if t_kind == "begin":
                stack.append(t_env)
            elif t_kind == "end" and stack[-1] == t_env:
                stack.pop()
                if not stack:
                    return outer_start, tm.end(), env, expr[inner_start:tm.start()]
            else:
                return None
            scan = tm.end()


def _split_math_env(body: str, sep: str) -> list[str]:
    """Split a math environment body on `\\\\` or `&` only at nesting depth 0 outside inner envs and braces."""
    items: list[str] = []
    buf: list[str] = []
    brace_depth = 0
    env_depth = 0
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch == "\\":
            if body.startswith("\\begin{", i):
                env_depth += 1
                end_b = body.find("}", i + 7)
                if end_b != -1:
                    buf.append(body[i:end_b + 1])
                    i = end_b + 1
                    continue
            elif body.startswith("\\end{", i):
                env_depth = max(0, env_depth - 1)
                end_b = body.find("}", i + 5)
                if end_b != -1:
                    buf.append(body[i:end_b + 1])
                    i = end_b + 1
                    continue
            if sep == "\\\\" and brace_depth == 0 and env_depth == 0 and body.startswith("\\\\", i):
                items.append("".join(buf))
                buf = []
                i += 2
                # Skip optional vertical row spacing like [2mm]
                j = i
                while j < n and body[j].isspace():
                    j += 1
                if j < n and body[j] == "[":
                    end_opt = body.find("]", j + 1)
                    if end_opt != -1:
                        i = end_opt + 1
                continue
            if i + 1 < n:
                buf.append(body[i:i + 2])
                i += 2
                continue
        if ch == "{":
            brace_depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "}":
            brace_depth = max(0, brace_depth - 1)
            buf.append(ch)
            i += 1
            continue
        if sep == "&" and brace_depth == 0 and env_depth == 0 and ch == "&":
            items.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    items.append("".join(buf))
    return items


def _render_matrix_or_cases(env: str, body: str, alphabet: dict[int, int] | None = None) -> str:
    rows = [r.strip() for r in _split_math_env(body, "\\\\") if r.strip()]
    if not rows:
        return ""
    css_env = env.rstrip("*")
    l_fence, r_fence = _MATRIX_FENCES.get(env, ("", ""))
    tr_html = []
    for row in rows:
        cells = [c.strip() for c in _split_math_env(row, "&")]
        tds = []
        for c_idx, c in enumerate(cells):
            if css_env in ("aligned", "align", "split"):
                al = "right" if c_idx == 0 and len(cells) > 1 else "left"
            elif css_env == "cases":
                al = "left"
            else:
                al = "center"
            tds.append(
                f'<td style="padding:1px 5px;border:0;text-align:{al}">'
                f"{render_latex_expr(c, alphabet=alphabet)}</td>"
            )
        tr_html.append(f"<tr>{''.join(tds)}</tr>")
    tbl = f'<table class="math-grid" style="display:inline-table;vertical-align:middle;border-collapse:collapse;margin:0 2px">{"".join(tr_html)}</table>'
    left_el = f'<span class="math-fence" style="font-size:1.35em;vertical-align:middle">{html.escape(l_fence)}</span>' if l_fence else ""
    right_el = f'<span class="math-fence" style="font-size:1.35em;vertical-align:middle">{html.escape(r_fence)}</span>' if r_fence else ""
    return f'<span class="math-{css_env}" style="display:inline-flex;align-items:center">{left_el}{tbl}{right_el}</span>'


def render_latex_expr(expr: str, *, alphabet: dict[int, int] | None = None) -> str:
    """Recursively render a subset of scientific LaTeX math into clean semantic HTML."""
    # Support nested matrices, align, and piecewise cases natively via depth-aware matching
    first_env = _find_top_matrix_env(expr, 0)
    if first_env is not None:
        parts: list[str] = []
        cursor = 0
        found = first_env
        while found is not None:
            e_start, e_end, env_name, env_body = found
            if e_start > cursor:
                before = expr[cursor:e_start].strip()
                if before:
                    parts.append(render_latex_expr(before, alphabet=alphabet))
            parts.append(_render_matrix_or_cases(env_name, env_body, alphabet=alphabet))
            cursor = e_end
            found = _find_top_matrix_env(expr, cursor)
        if cursor < len(expr):
            after = expr[cursor:].strip()
            if after:
                parts.append(render_latex_expr(after, alphabet=alphabet))
        return " ".join(p for p in parts if p)
    if re.search(r"\\(?:begin|binom|underset|overset)\b|\\sqrt\[", expr):
        return f'<code class="math-raw">{html.escape(expr)}</code>'
    out: list[str] = []
    i = 0
    n = len(expr)

    while i < n:
        ch = expr[i]
        if ch.isspace():
            if out and not out[-1].endswith(" "):
                out.append(" ")
            i += 1
            continue

        if ch == "\\":
            m_cmd = re.match(r"\\([A-Za-z]+|[,;:% $&#|{}])", expr[i:])
            if m_cmd:
                cmd = "\\" + m_cmd.group(1)
                i += len(m_cmd.group(0))
                if cmd == r"\mkern":
                    m_mu = re.match(r"\s*[-+]?\d*(?:\.\d+)?\s*mu\b", expr[i:])
                    if m_mu:
                        i += len(m_mu.group(0))
                    continue
                if cmd == r"\mathop":
                    grp, i = _read_braced_group(expr, i)
                    out.append(render_latex_expr(grp, alphabet=alphabet))
                    continue
                if cmd in (r"\text", r"\mathrm", r"\rm", r"\operatorname"):
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'<span class="math-rm">{html.escape(grp)}</span>')
                    continue
                if cmd in (r"\mathbf", r"\boldsymbol", r"\bm"):
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'<strong class="math-rm">{render_latex_expr(grp, alphabet=alphabet)}</strong>')
                    continue
                if cmd == r"\mathit":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'<em class="math-var">{render_latex_expr(grp, alphabet=alphabet)}</em>')
                    continue
                if cmd == r"\textcolor":
                    _color, i = _read_braced_group(expr, i)
                    grp, i = _read_braced_group(expr, i)
                    out.append(render_latex_expr(grp, alphabet=alphabet))
                    continue
                if cmd in (r"\bar", r"\overline"):
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'<span style="text-decoration:overline">{render_latex_expr(grp, alphabet=alphabet)}</span>')
                    continue
                if cmd == r"\underline":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'<span style="text-decoration:underline">{render_latex_expr(grp, alphabet=alphabet)}</span>')
                    continue
                if cmd == r"\hat":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'{render_latex_expr(grp, alphabet=alphabet)}\u0302')
                    continue
                if cmd == r"\tilde":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'{render_latex_expr(grp, alphabet=alphabet)}\u0303')
                    continue
                if cmd == r"\vec":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'<strong class="math-rm">{render_latex_expr(grp, alphabet=alphabet)}</strong>')
                    continue
                if cmd in _MATH_ALPHABETS:
                    grp, i = _read_braced_group(expr, i)
                    styled = render_latex_expr(grp, alphabet=_MATH_ALPHABETS[cmd])
                    out.append(f'<span class="math-rm">{styled}</span>')
                    continue
                if cmd == r"\dot":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'{render_latex_expr(grp, alphabet=alphabet)}\u0307')
                    continue
                if cmd == r"\ddot":
                    grp, i = _read_braced_group(expr, i)
                    out.append(f'{render_latex_expr(grp, alphabet=alphabet)}\u0308')
                    continue
                if cmd in (r"\frac", r"\dfrac", r"\tfrac"):
                    num, i = _read_braced_group(expr, i)
                    den, i = _read_braced_group(expr, i)
                    out.append(
                        f'<span class="math-frac">'
                        f'<span class="math-num">{render_latex_expr(num, alphabet=alphabet)}</span>'
                        f'<span class="math-den">{render_latex_expr(den, alphabet=alphabet)}</span>'
                        f"</span>"
                    )
                    continue
                if cmd == r"\sqrt":
                    grp, i = _read_braced_group(expr, i)
                    radicand = render_latex_expr(grp, alphabet=alphabet)
                    out.append(f'<span class="math-sqrt">√<span class="math-rad">{radicand}</span></span>')
                    continue
                if cmd in LATEX_SYMBOLS:
                    sym = LATEX_SYMBOLS[cmd]
                    if sym:
                        out.append(html.escape(sym))
                    continue
                # Unknown command: preserve raw LaTeX command instead of silently dropping backslash
                out.append(f'<code class="math-raw">{html.escape(cmd)}</code>')
                continue
            i += 1
            continue

        if ch == "_":
            grp, i = _read_braced_group(expr, i + 1)
            out.append(f"<sub>{render_latex_expr(grp, alphabet=alphabet)}</sub>")
            continue

        if ch == "^":
            grp, i = _read_braced_group(expr, i + 1)
            out.append(f"<sup>{render_latex_expr(grp, alphabet=alphabet)}</sup>")
            continue

        if ch == "{":
            grp, i = _read_braced_group(expr, i)
            out.append(render_latex_expr(grp, alphabet=alphabet))
            continue

        if ch in ("+", "-", "=", "<", ">"):
            out.append(f" {html.escape(ch)} ")
            i += 1
            continue

        if ch.isalpha():
            # Italicize single math variables, keep multi-letter identifiers upright
            j = i
            while j < n and expr[j].isalpha():
                j += 1
            word = expr[i:j]
            if alphabet is not None:
                out.append(html.escape(word.translate(alphabet)))
            elif len(word) == 1:
                out.append(f'<var class="math-var">{html.escape(word)}</var>')
            else:
                out.append(f'<span class="math-rm">{html.escape(word)}</span>')
            i = j
            continue

        out.append(html.escape(ch.translate(alphabet) if alphabet is not None else ch))
        i += 1

    return re.sub(r"\s{2,}", " ", "".join(out)).strip()


def apply_chemical_styling(html_text: str) -> str:
    """Apply conservative subscript/superscript styling outside HTML tags."""
    # Split on HTML tags so we never mutate attributes or existing tags
    parts = re.split(r"(<[^>]+>)", html_text)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if not seg:
            continue
        for pat, repl in CHEM_FORMULA_PATTERNS:
            seg = pat.sub(repl, seg)
        parts[idx] = seg
    return "".join(parts)


def is_markdown_table(para: str) -> bool:
    lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
    if len(lines) < 2:
        return False
    if "|" not in lines[0] or "|" not in lines[1]:
        return False
    sep = lines[1].strip().strip("|").replace(" ", "")
    return bool(re.match(r"^[:\-|]+$", sep)) and "-" in sep


def _split_table_row(line: str) -> list[str]:
    """Split a Markdown table row while respecting escaped `\\|` inside cells."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "\\" and i + 1 < n and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if s[i] == "|":
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(s[i])
        i += 1
    cells.append("".join(buf).strip())
    return cells


def render_inline_scientific(raw_text: str) -> str:
    """Render inline Markdown + inline $...$ LaTeX + safe links + conservative scripts to publication HTML."""
    scientific_slots: list[str] = []

    def _push_slot(rendered: str) -> str:
        idx = len(scientific_slots)
        scientific_slots.append(rendered)
        return f"\x00MATH{idx}\x00"

    def stash_scientific(m: re.Match[str]) -> str:
        if m[1] is not None:
            return _push_slot(f'<span class="math-inline">{render_latex_expr(m[1])}</span>')
        tag = "sup" if m[2] == "^" else "sub"
        return _push_slot(f"<{tag}>{html.escape(m[3])}</{tag}>")

    prose = INLINE_SCIENTIFIC_RE.sub(stash_scientific, raw_text)
    prose = _SAFE_MD_LINK_RE.sub(
        lambda m: _push_slot(
            f'<a href="{html.escape(m.group(2), quote=True)}" target="_blank" rel="noopener noreferrer">'
            f"{html.escape(m.group(1))}</a>"
        ),
        prose,
    )
    prose = _SAFE_AUTOLINK_RE.sub(
        lambda m: _push_slot(
            f'<a href="{html.escape(m.group(1), quote=True)}" target="_blank" rel="noopener noreferrer">'
            f"{html.escape(m.group(1))}</a>"
        ),
        prose,
    )
    prose = re.sub(r"^>\s+", "", prose)
    prose = re.sub(r"\\([*_`\[\]])", r"\1", prose)
    prose = re.sub(r"\\\s*$", "", prose, flags=re.MULTILINE)
    prose = prose.replace("<br>", "\x00BR\x00").replace("<br/>", "\x00BR\x00").replace("<br />", "\x00BR\x00")
    prose = prose.replace(r"\$", "$")

    # 2. Escape prose & apply clean Markdown + common LaTeX prose formatting
    out = html.escape(prose)
    out = re.sub(r"\\textbf\{([^{}\n]+)\}", r"<strong>\1</strong>", out)
    out = re.sub(r"\\(?:emph|textit)\{([^{}\n]+)\}", r"<em>\1</em>", out)
    out = re.sub(r"\\textsuperscript\{([^{}\n]{1,16})\}", r"<sup>\1</sup>", out)
    out = re.sub(r"\\textsubscript\{([^{}\n]{1,16})\}", r"<sub>\1</sub>", out)
    out = re.sub(r"\\cite[pt]?\{([^{}\n]+)\}", r'<code class="tex-cite">[\1]</code>', out)
    out = re.sub(r"\\eqref\{([^{}\n]+)\}", r'<code class="tex-cite">(\1)</code>', out)
    out = re.sub(r"\\ref\{([^{}\n]+)\}", r'<code class="tex-cite">\1</code>', out)
    out = out.replace(r"\%", "%")
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<!\*)\*([^*\s\n][^*\n]*?[^*\s\n])\*(?!\*)", r"<em>\1</em>", out)
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    parts = re.split(r"(<[^>]+>)", out)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if seg:
            seg = _PANDOC_SUB_RE.sub(r"<sub>\1</sub>", seg)
            seg = _PANDOC_SUP_RE.sub(r"<sup>\1</sup>", seg)
            parts[idx] = seg
    out = "".join(parts)
    out = apply_chemical_styling(out)
    out = out.replace("\x00BR\x00", "<br>")

    # 3. Restore rendered formulas, links, and scripts.
    for idx, m_html in enumerate(scientific_slots):
        out = out.replace(f"\x00MATH{idx}\x00", m_html)
    return out


def table_cells(para: str) -> list[list[str]]:
    lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
    return [_split_table_row(ln) for ln in lines]


def render_markdown_table(para: str, changed: dict[tuple[int, int], str] | None = None) -> str:
    lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
    headers = _split_table_row(lines[0])
    align_cells = _split_table_row(lines[1])
    aligns: list[str] = []
    for ac in align_cells:
        c = ac.strip()
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")

    body_rows_cells = [_split_table_row(row_ln) for row_ln in lines[2:]]
    max_cols = max([len(headers)] + [len(r) for r in body_rows_cells])

    thead_cells = []
    for idx in range(max_cols):
        h = headers[idx] if idx < len(headers) else ""
        al = aligns[idx] if idx < len(aligns) else "left"
        thead_cells.append(f'<th style="text-align:{al}">{render_inline_scientific(h)}</th>')

    tbody_rows = []
    for row, cells in enumerate(body_rows_cells):
        tds = []
        for idx in range(max_cols):
            val = cells[idx] if idx < len(cells) else ""
            al = aligns[idx] if idx < len(aligns) else "left"
            rendered = changed.get((row, idx)) if changed else None
            if rendered is None:
                rendered = render_inline_scientific(val)
            tds.append(f'<td style="text-align:{al}">{rendered}</td>')
        tbody_rows.append(f"<tr>{''.join(tds)}</tr>")

    return (
        '<div class="sci-table-wrap">'
        '<table class="sci-table">'
        f"<thead><tr>{''.join(thead_cells)}</tr></thead>"
        f"<tbody>{''.join(tbody_rows)}</tbody>"
        "</table></div>"
    )


def render_rich_block(para: str) -> tuple[str, str]:
    """Render a paragraph block and return (block_kind, html_str).
    block_kind is one of: 'math' | 'table' | 'eq' | 'text'.
    """
    stripped = para.strip()

    # 0. Fenced code block (Markdown ```lang ... ``` or stashed LaTeX verbatim/lstlisting/minted)
    m_fence = re.match(r"^(`{3,}|~{3,})([^\r\n]*)\r?\n(.*?)\r?\n\1$", stripped, re.DOTALL)
    if m_fence:
        code_body = m_fence.group(3)
        return (
            "text",
            '<pre class="sci-code-block" style="margin:8px 0;padding:10px 12px;border-radius:6px;'
            'background:var(--bg-soft,#f6f7f9);border:1px solid var(--line,#e4e7ec);overflow-x:auto;'
            'font-family:var(--mono,ui-monospace,monospace);font-size:12.5px;line-height:1.55;white-space:pre">'
            f"<code>{html.escape(code_body)}</code></pre>",
        )

    # 0b. Standalone Markdown image line: ![alt](path/to/fig.png) or ![alt](<path> "title")
    m_img = re.match(
        r'^!\[(?P<alt>[^\]]*)\]\(\s*(?:<(?P<angle>[^>\r\n]+)>|(?P<bare>[^)\s\r\n]+))(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)$',
        stripped,
    )
    if m_img:
        alt = m_img.group("alt").strip()
        src = (m_img.group("angle") or m_img.group("bare") or "").strip()
        fname = src.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        return (
            "image",
            f'<div class="md-img-ref" data-md-alt="{html.escape(alt, quote=True)}" '
            f'data-md-src="{html.escape(src, quote=True)}">{html.escape(fname or alt or src)}</div>',
        )

    # 1. Display LaTeX math block: $$...$$ (1) or raw \begin{equation|align|gather|multline}
    m_math = DISPLAY_MATH_RE.match(stripped)
    if m_math:
        expr_html = render_latex_expr(m_math.group(1))
        num = m_math.group(2)
        num_html = f'<span class="math-eqno">({html.escape(num)})</span>' if num else ""
        return (
            "math",
            f'<div class="math-block"><div class="math-expr">{expr_html}</div>{num_html}</div>',
        )
    m_tex_env = DISPLAY_TEX_ENV_RE.match(stripped)
    if m_tex_env:
        env = m_tex_env.group(1).rstrip("*")
        body = m_tex_env.group(2).strip()
        m_tag = re.search(r"\\tag\*?\{([^{}]+)\}", body)
        num = m_tag.group(1).strip() if m_tag else ""
        body = re.sub(r"\\label\{[^{}]*\}", "", body)
        body = re.sub(r"\\(?:nonumber|notag)\b", "", body)
        body = re.sub(r"\\tag\*?\{[^{}]*\}", "", body).strip()
        if env in ("align", "gather", "multline", "eqnarray") and ("\\\\" in body or "&" in body):
            inner = "gathered" if env in ("gather", "multline") else "aligned"
            body = f"\\begin{{{inner}}}\n{body}\n\\end{{{inner}}}"
        expr_html = render_latex_expr(body)
        num_html = f'<span class="math-eqno">({html.escape(num)})</span>' if num else ""
        return (
            "math",
            f'<div class="math-block"><div class="math-expr">{expr_html}</div>{num_html}</div>',
        )

    # 2. Markdown booktabs table
    if is_markdown_table(stripped):
        return "table", render_markdown_table(stripped)

    # 3. Single-line block equation written as `> **Eq. (1):** ...`
    m_eq = re.match(r"^>\s*\*\*Eq\.\s*\((\d+)\)\s*:\*\*\s*`?(.+?)`?\s*$", stripped)
    if m_eq:
        eq_num = m_eq.group(1)
        eq_body = render_inline_scientific(m_eq.group(2))
        return (
            "math",
            f'<div class="math-block"><div class="math-expr math-expr--text">{eq_body}</div>'
            f'<span class="math-eqno">({html.escape(eq_num)})</span></div>',
        )

    # 4. Normal scientific prose paragraph
    return "text", render_inline_scientific(stripped)
