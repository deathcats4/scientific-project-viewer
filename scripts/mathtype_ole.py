#!/usr/bin/env python3
"""Read-only MathType OLE (.bin) -> LaTeX converter with local hash cache.

Uses pure-Python CFBF/OLE2 parsing to extract the 'Equation Native' MTEF stream.
When 64-bit MathType MT6.dll is installed on Windows, it can convert equations
through MT6.dll; when MT6.dll is unavailable (including Windows without MathType,
macOS, and Linux), it automatically falls back to a built-in pure-Python
MTEF v5 / v3 -> LaTeX parser with zero external dependencies.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

_MT6_CANDIDATES = (
    r"C:\Program Files (x86)\MathType\System\64\MT6.dll",
    r"C:\Program Files\MathType\System\64\MT6.dll",
    r"C:\Program Files (x86)\MathType\System\MT6.dll",
)

_MEM_CACHE: dict[str, str] | None = None


def _cache_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or str(Path.home())
    return Path(base) / "scientific-project-viewer" / "cache" / "mathtype_latex_v5.json"


def _load_cache() -> dict[str, str]:
    global _MEM_CACHE
    if _MEM_CACHE is not None:
        return _MEM_CACHE
    path = _cache_path()
    try:
        if path.is_file() and path.stat().st_size <= 16 * 1024 * 1024:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _MEM_CACHE = {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
                return _MEM_CACHE
    except Exception:
        pass
    _MEM_CACHE = {}
    return _MEM_CACHE


def _save_cache(cache: dict[str, str]) -> None:
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def extract_mtef_from_ole(ole_bytes: bytes) -> bytes | None:
    """Minimal pure-Python OLE2/CFBF reader for the 'Equation Native' MTEF stream."""
    if len(ole_bytes) < 512 or ole_bytes[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return None
    try:
        sec_shift = struct.unpack_from("<H", ole_bytes, 30)[0]
        mini_shift = struct.unpack_from("<H", ole_bytes, 32)[0]
        if not (6 <= sec_shift <= 16) or not (4 <= mini_shift <= sec_shift):
            return None
        sec_size = 1 << sec_shift
        mini_size = 1 << mini_shift
        first_dir_sec = struct.unpack_from("<I", ole_bytes, 48)[0]
        mini_cutoff = struct.unpack_from("<I", ole_bytes, 56)[0]
        first_minifat_sec = struct.unpack_from("<I", ole_bytes, 60)[0]
        num_minifat_secs = struct.unpack_from("<I", ole_bytes, 64)[0]

        difat = list(struct.unpack_from("<109I", ole_bytes, 76))
        fat: list[int] = []
        for s in difat:
            if s >= 0xFFFFFFFC:
                break
            off = (s + 1) * sec_size
            if off + sec_size > len(ole_bytes):
                break
            fat.extend(struct.unpack_from(f"<{sec_size // 4}I", ole_bytes, off))

        def read_chain(start_sec: int) -> bytes:
            out = bytearray()
            cur = start_sec
            seen = 0
            while cur < 0xFFFFFFFE and cur < len(fat) and seen < 10000:
                off = (cur + 1) * sec_size
                if off + sec_size > len(ole_bytes):
                    break
                out.extend(ole_bytes[off:off + sec_size])
                cur = fat[cur]
                seen += 1
            return bytes(out)

        dir_bytes = read_chain(first_dir_sec)
        root_mini = b""
        minifat: list[int] = []
        if first_minifat_sec < 0xFFFFFFFE and num_minifat_secs > 0:
            mf_bytes = read_chain(first_minifat_sec)
            minifat = list(struct.unpack_from(f"<{len(mf_bytes) // 4}I", mf_bytes, 0))

        target: tuple[int, int] | None = None
        for i in range(0, len(dir_bytes), 128):
            entry = dir_bytes[i:i + 128]
            if len(entry) < 128:
                break
            nl = struct.unpack_from("<H", entry, 64)[0]
            if nl < 2 or nl > 64:
                continue
            name = entry[:nl - 2].decode("utf-16-le", errors="ignore")
            etype = entry[66]
            ss = struct.unpack_from("<I", entry, 116)[0]
            sz = struct.unpack_from("<I", entry, 120)[0]
            if etype == 5:
                root_mini = read_chain(ss)[:sz]
            elif name == "Equation Native":
                target = (ss, sz)

        if not target:
            return None
        ss, sz = target
        if sz < mini_cutoff and root_mini and minifat:
            out = bytearray()
            cur = ss
            seen = 0
            while cur < 0xFFFFFFFE and cur < len(minifat) and len(out) < sz and seen < 10000:
                off = cur * mini_size
                out.extend(root_mini[off:off + mini_size])
                cur = minifat[cur]
                seen += 1
            eq = bytes(out[:sz])
        else:
            eq = read_chain(ss)[:sz]

        if len(eq) < 28:
            return None
        cb_hdr = struct.unpack_from("<H", eq, 0)[0]
        if cb_hdr >= len(eq):
            return None
        return eq[cb_hdr:]
    except Exception:
        return None


# =============================================================================
# Pure-Python MTEF v5 / v3 -> LaTeX Parser (zero external dependencies)
# =============================================================================

# MathType built-in logical typeface styles (after unbiasing raw_byte - 128)
_FN_TEXT = 1
_FN_FUNCTION = 2
_FN_VARIABLE = 3
_FN_LCGREEK = 4
_FN_UCGREEK = 5
_FN_SYMBOL = 6
_FN_VECTOR = 7
_FN_NUMBER = 8
_FN_MTEXTRA = 11
_FN_SPACE = 24

_MTCODE_TO_LATEX: dict[int, str] = {
    0x0025: r"\%",
    0x0026: r"\&",
    0x0023: r"\#",
    0x0024: r"\$",
    0x005C: r"\backslash ",
    0x007B: r"\{",
    0x007D: r"\}",
    0x00A0: " ",
    0x00B0: r"^\circ",
    0x00B1: r"\pm ",
    0x00B7: r"\cdot ",
    0x00D7: r"\times ",
    0x00F7: r"\div ",
    # Greek uppercase
    0x0391: "A",
    0x0392: "B",
    0x0393: r"\Gamma ",
    0x0394: r"\Delta ",
    0x0395: "E",
    0x0396: "Z",
    0x0397: "H",
    0x0398: r"\Theta ",
    0x0399: "I",
    0x039A: "K",
    0x039B: r"\Lambda ",
    0x039C: "M",
    0x039D: "N",
    0x039E: r"\Xi ",
    0x039F: "O",
    0x03A0: r"\Pi ",
    0x03A1: "P",
    0x03A3: r"\Sigma ",
    0x03A4: "T",
    0x03A5: r"\Upsilon ",
    0x03A6: r"\Phi ",
    0x03A7: "X",
    0x03A8: r"\Psi ",
    0x03A9: r"\Omega ",
    # Greek lowercase
    0x03B1: r"\alpha ",
    0x03B2: r"\beta ",
    0x03B3: r"\gamma ",
    0x03B4: r"\delta ",
    0x03B5: r"\varepsilon ",
    0x03B6: r"\zeta ",
    0x03B7: r"\eta ",
    0x03B8: r"\theta ",
    0x03B9: r"\iota ",
    0x03BA: r"\kappa ",
    0x03BB: r"\lambda ",
    0x03BC: r"\mu ",
    0x03BD: r"\nu ",
    0x03BE: r"\xi ",
    0x03BF: "o",
    0x03C0: r"\pi ",
    0x03C1: r"\rho ",
    0x03C2: r"\varsigma ",
    0x03C3: r"\sigma ",
    0x03C4: r"\tau ",
    0x03C5: r"\upsilon ",
    0x03C6: r"\phi ",
    0x03C7: r"\chi ",
    0x03C8: r"\psi ",
    0x03C9: r"\omega ",
    0x03D1: r"\vartheta ",
    0x03D5: r"\varphi ",
    0x03D6: r"\varpi ",
    # Punctuation / primes / letterlike
    0x2009: r"\,",
    0x2026: r"\ldots ",
    0x2030: r"\permil ",
    0x2032: "'",
    0x2033: "''",
    0x2034: "'''",
    0x2102: r"\mathbb{C}",
    0x210F: r"\hbar ",
    0x2111: r"\Im ",
    0x2113: r"\ell ",
    0x2115: r"\mathbb{N}",
    0x211A: r"\mathbb{Q}",
    0x211C: r"\Re ",
    0x211D: r"\mathbb{R}",
    0x2124: r"\mathbb{Z}",
    # Arrows
    0x2190: r"\leftarrow ",
    0x2192: r"\rightarrow ",
    0x2194: r"\leftrightarrow ",
    0x21A6: r"\mapsto ",
    0x21D0: r"\Leftarrow ",
    0x21D2: r"\Rightarrow ",
    0x21D4: r"\Leftrightarrow ",
    # Mathematical operators
    0x2200: r"\forall ",
    0x2202: r"\partial ",
    0x2203: r"\exists ",
    0x2205: r"\emptyset ",
    0x2206: r"\Delta ",
    0x2207: r"\nabla ",
    0x2208: r"\in ",
    0x2209: r"\notin ",
    0x220F: r"\prod ",
    0x2210: r"\coprod ",
    0x2211: r"\sum ",
    0x2212: "-",
    0x2213: r"\mp ",
    0x2217: "*",
    0x2218: r"\circ ",
    0x2219: r"\cdot ",
    0x221A: r"\sqrt",
    0x221D: r"\propto ",
    0x221E: r"\infty ",
    0x2220: r"\angle ",
    0x2225: r"\parallel ",
    0x2227: r"\wedge ",
    0x2228: r"\vee ",
    0x2229: r"\cap ",
    0x222A: r"\cup ",
    0x222B: r"\int ",
    0x222C: r"\iint ",
    0x222D: r"\iiint ",
    0x222E: r"\oint ",
    0x2234: r"\therefore ",
    0x2235: r"\because ",
    0x223C: r"\sim ",
    0x2243: r"\simeq ",
    0x2245: r"\cong ",
    0x2248: r"\approx ",
    0x2260: r"\neq ",
    0x2261: r"\equiv ",
    0x2264: r"\leq ",
    0x2265: r"\geq ",
    0x226A: r"\ll ",
    0x226B: r"\gg ",
    0x227A: r"\prec ",
    0x227B: r"\succ ",
    0x2282: r"\subset ",
    0x2283: r"\supset ",
    0x2286: r"\subseteq ",
    0x2287: r"\supseteq ",
    0x2295: r"\oplus ",
    0x2297: r"\otimes ",
    0x22A5: r"\perp ",
    0x22C5: r"\cdot ",
    0x22EE: r"\vdots ",
    0x22EF: r"\cdots ",
    0x22F1: r"\ddots ",
    0x2308: r"\lceil ",
    0x2309: r"\rceil ",
    0x230A: r"\lfloor ",
    0x230B: r"\rfloor ",
    0x2329: r"\langle ",
    0x232A: r"\rangle ",
    0x27E8: r"\langle ",
    0x27E9: r"\rangle ",
    # Common MathType PUA spaces / symbols (MTCode E9xx/EBxx/EFxx/F0xx)
    0xE90B: r"\Delta ",
    0xEB01: " ",
    0xEB02: r"\,",
    0xEB04: r"\;",
    0xEB05: r"\quad ",
    0xEC07: "|",
    0xEC08: "|",
    0xEF00: " ",
    0xEF01: r"\,",
    0xEF02: r"\,",
    0xEF03: r"\;",
    0xEF04: r"\quad ",
    0xEF05: r"\qquad ",
    0xEF06: " ",
    0xF020: " ",
    0xF8EE: r"\lceil ",
    0xF8F0: r"\lfloor ",
    0xF8F9: r"\rceil ",
    0xF8FB: r"\rfloor ",
}

_SYMBOL_FONT_8BIT: dict[int, str] = {
    0x22: r"\forall ",
    0x24: r"\exists ",
    0x27: r"\ni ",
    0x2A: "*",
    0x2D: "-",
    0x40: r"\cong ",
    0x41: "A",
    0x42: "B",
    0x43: "X",
    0x44: r"\Delta ",
    0x45: "E",
    0x46: r"\Phi ",
    0x47: r"\Gamma ",
    0x48: "H",
    0x49: "I",
    0x4A: r"\vartheta ",
    0x4B: "K",
    0x4C: r"\Lambda ",
    0x4D: "M",
    0x4E: "N",
    0x4F: "O",
    0x50: r"\Pi ",
    0x51: r"\Theta ",
    0x52: "P",
    0x53: r"\Sigma ",
    0x54: "T",
    0x55: r"\Upsilon ",
    0x57: r"\Omega ",
    0x58: r"\Xi ",
    0x59: r"\Psi ",
    0x5A: "Z",
    0x5E: r"\perp ",
    0x61: r"\alpha ",
    0x62: r"\beta ",
    0x63: r"\chi ",
    0x64: r"\delta ",
    0x65: r"\varepsilon ",
    0x66: r"\phi ",
    0x67: r"\gamma ",
    0x68: r"\eta ",
    0x69: r"\iota ",
    0x6A: r"\varphi ",
    0x6B: r"\kappa ",
    0x6C: r"\lambda ",
    0x6D: r"\mu ",
    0x6E: r"\nu ",
    0x6F: "o",
    0x70: r"\pi ",
    0x71: r"\theta ",
    0x72: r"\rho ",
    0x73: r"\sigma ",
    0x74: r"\tau ",
    0x75: r"\upsilon ",
    0x76: r"\varpi ",
    0x77: r"\omega ",
    0x78: r"\xi ",
    0x79: r"\psi ",
    0x7A: r"\zeta ",
    0x7E: r"\sim ",
    0xA3: r"\leq ",
    0xA5: r"\infty ",
    0xAB: r"\leftrightarrow ",
    0xAC: r"\leftarrow ",
    0xAE: r"\rightarrow ",
    0xB0: r"^\circ",
    0xB1: r"\pm ",
    0xB2: "''",
    0xB3: r"\geq ",
    0xB4: r"\times ",
    0xB5: r"\propto ",
    0xB6: r"\partial ",
    0xB7: r"\cdot ",
    0xB8: r"\div ",
    0xB9: r"\neq ",
    0xBA: r"\equiv ",
    0xBB: r"\approx ",
    0xBC: r"\ldots ",
    0xC4: r"\otimes ",
    0xC5: r"\oplus ",
    0xC6: r"\emptyset ",
    0xC7: r"\cap ",
    0xC8: r"\cup ",
    0xC9: r"\supset ",
    0xCA: r"\supseteq ",
    0xCC: r"\subset ",
    0xCD: r"\subseteq ",
    0xCE: r"\in ",
    0xCF: r"\notin ",
    0xD0: r"\angle ",
    0xD1: r"\nabla ",
    0xD5: r"\prod ",
    0xD7: r"\cdot ",
    0xD9: r"\wedge ",
    0xDA: r"\vee ",
    0xDB: r"\Leftrightarrow ",
    0xDC: r"\Leftarrow ",
    0xDE: r"\Rightarrow ",
    0xE1: r"\langle ",
    0xE5: r"\sum ",
    0xF1: r"\rangle ",
    0xF2: r"\int ",
}

# Common MT Extra TrueType font code points used by MathType / Equation Editor 3.0
_MTEXTRA_8BIT: dict[int, str] = {
    0x23: r"\prime ",
    0x26: r"\cdot ",
    0x31: r"\cdots ",
    0x32: r"\vdots ",
    0x33: r"\ddots ",
    0x36: r"\ldots ",
    0x3C: r"\langle ",
    0x3E: r"\rangle ",
    0x43: r"\bigcirc ",
    0x49: r"\cap ",
    0x4B: r"\ldots ",
    0x4C: r"\cdots ",
    0x4D: r"\vdots ",
    0x4E: r"\ddots ",
    0x55: r"\cup ",
    0x61: r"\mapsto ",
    0x62: r"\hbar ",
    0x68: r"\hbar ",
    0x6C: r"\ell ",
    0x70: r"\prec ",
    0x73: r"\succ ",
    0x74: r"\triangle ",
}

_KNOWN_FUNCTIONS = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "ln", "log", "lg", "exp", "lim", "max", "min", "sup", "inf",
    "det", "dim", "arg", "deg", "gcd", "hom", "ker", "Pr",
})

_EMBELL_WRAP: dict[int, tuple[str, str]] = {
    2: (r"\dot{", "}"),
    3: (r"\ddot{", "}"),
    4: (r"\ddot{", "}"),
    5: ("", "'"),
    6: ("", "''"),
    8: (r"\tilde{", "}"),
    9: (r"\hat{", "}"),
    11: (r"\vec{", "}"),
    12: (r"\overline{", "}"),
    13: (r"\overline{", "}"),
    17: (r"\bar{", "}"),
    18: ("", "'''"),
    29: (r"\underline{", "}"),
    30: (r"\tilde{", "}"),
}

_FENCE_PAIRS: dict[int, tuple[str, str]] = {
    0: (r"\langle ", r"\rangle "),
    1: ("(", ")"),
    2: (r"\{", r"\}"),
    3: ("[", "]"),
    4: ("|", "|"),
    5: (r"\|", r"\|"),
    6: (r"\lfloor ", r"\rfloor "),
    7: (r"\lceil ", r"\rceil "),
    8: ("[", "]"),
}

# MTEF v3 template selector IDs (Equation Editor 3.0) -> normalized internal selector IDs
# Verified against MTEF v3 spec and real Equation 3.0 fixtures.
_MTEF3_TO_V5_TMPL: dict[int, int] = {
    0: 0,    # tmANGLE
    1: 1,    # tmPAREN
    2: 2,    # tmBRACE
    3: 3,    # tmBRACK
    4: 4,    # tmBAR
    5: 5,    # tmDBAR
    6: 6,    # tmFLOOR
    7: 7,    # tmCEILING
    8: 8,    # tmOBRACK
    9: 9,    # tmINTERVAL
    10: 10,  # tmROOT (fallback)
    11: 11,  # tmFRACT (fallback)
    12: 12,  # tmUBAR
    13: 10,  # v3 tmROOT -> v5 tmROOT (10)
    14: 11,  # v3 tmFRACT -> v5 tmFRACT (11)
    15: 29,  # v3 tmSCRIPT (sub/sup/subsup) -> v5 tmSUBSUP (29)
    16: 12,  # v3 tmUBAR
    17: 13,  # v3 tmOBAR
    18: 14,  # v3 tmARROW
    21: 15,  # v3 tmINTEG
    29: 16,  # v3 tmSUM
    30: 17,  # v3 tmPROD
    31: 18,  # v3 tmCOPROD
    32: 19,  # v3 tmUNION
    33: 20,  # v3 tmINTER
    39: 23,  # v3 tmLIM
}


class _MtefParser:
    """Bounded recursive-descent parser for MTEF v5 and MTEF v3 binary streams."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.n = len(data)
        self.version = 0
        self.nodes = 0
        self.max_nodes = 8000
        self.fonts: dict[int, str] = {}
        self.font_styles: dict[int, tuple[int, int]] = {}

    def _u8(self) -> int:
        if self.pos >= self.n:
            raise EOFError("truncated mtef")
        v = self.data[self.pos]
        self.pos += 1
        return v

    def _u16(self) -> int:
        if self.pos + 2 > self.n:
            raise EOFError("truncated mtef u16")
        v = struct.unpack_from("<H", self.data, self.pos)[0]
        self.pos += 2
        return v

    def _i16(self) -> int:
        if self.pos + 2 > self.n:
            raise EOFError("truncated mtef i16")
        v = struct.unpack_from("<h", self.data, self.pos)[0]
        self.pos += 2
        return v

    def _uint_mtef(self) -> int:
        v = self._u8()
        if v == 255:
            return self._u16()
        return v

    def _cstr(self) -> str:
        end = self.data.find(b"\x00", self.pos)
        if end == -1:
            raise EOFError("unterminated cstr")
        raw = self.data[self.pos:end]
        self.pos = end + 1
        return raw.decode("latin-1", errors="ignore")

    def _skip_nudge(self) -> None:
        # Small nudge: 2 bytes biased by +128; large nudge: (0x80, 0x80) followed by int16 dx, int16 dy
        dx = self._u8()
        dy = self._u8()
        if dx == 128 and dy == 128:
            self._i16()
            self._i16()

    def _skip_dim_array(self) -> None:
        count = self._u8()
        if count == 0:
            return
        remaining = count
        while remaining > 0:
            b = self._u8()
            hi = (b >> 4) & 0x0F
            lo = b & 0x0F
            if hi == 0x0F:
                remaining -= 1
                if remaining == 0:
                    break
            if lo == 0x0F:
                remaining -= 1

    def _skip_ruler(self) -> None:
        n_stops = self._u8()
        for _ in range(n_stops):
            self._u8()
            self._u16()

    def _skip_eqn_prefs(self) -> None:
        _opts = self._u8()
        self._skip_dim_array()  # sizes
        self._skip_dim_array()  # spaces
        n_styles = self._u8()
        for _ in range(n_styles):
            font_idx = self._uint_mtef()
            if font_idx != 0:
                self._u8()  # char_style

    def _skip_size(self) -> None:
        lsize = self._u8()
        if lsize == 100:
            self._u8()
            self._i16()
        elif lsize == 101:
            self._i16()
        else:
            self._u8()

    def _skip_color_def(self) -> None:
        # MTEF 5 COLOR_DEF options: 0x01 = CMYK (4 comps, else RGB 3 comps), 0x02 = SPOT, 0x04 = NAME
        opts = self._u8()
        n_comps = 4 if (opts & 0x01) else 3
        for _ in range(n_comps):
            self._u16()
        if opts & 0x04:
            self._cstr()

    def _read_tag_and_opts(self) -> tuple[int, int]:
        raw = self._u8()
        if self.version >= 5:
            tag = raw
            if tag in (1, 2, 3, 4, 5, 6):
                return tag, self._u8()
            return tag, 0
        # MTEF v3 packs legacy option flags into the upper nibble of the tag byte:
        # 0x80 = xfLMOVE (nudge), 0x40 = xfRULER, 0x20 = xfEMBELL (CHAR) / xfLSPACE (LINE/PILE), 0x10 = xfNULL (LINE) / xfAUTO (CHAR)
        tag = raw & 0x0F
        hi = raw & 0xF0
        opts = 0
        if hi & 0x80:
            opts |= 0x08  # normalize nudge -> 0x08
        if tag == 1:  # LINE
            if hi & 0x10:
                opts |= 0x01  # LINE_NULL
            if hi & 0x40:
                opts |= 0x02  # RULER
            if hi & 0x20:
                opts |= 0x04  # LSPACE
        elif tag == 2:  # CHAR
            if hi & 0x20:
                opts |= 0x01  # EMBELL
        elif tag == 4:  # PILE
            if hi & 0x40:
                opts |= 0x02  # RULER
        return tag, opts

    def _resolve_font_name(self, typeface: int) -> str:
        if typeface < 0:
            # MTEF 5: negative typeface indexes FONT_STYLE_DEF first, which references FONT_DEF
            fs = self.font_styles.get(-typeface)
            if fs is not None:
                return self.fonts.get(fs[0], "").lower()
            return self.fonts.get(-typeface, "").lower()
        if typeface in self.font_styles:
            fidx, _ = self.font_styles[typeface]
            return self.fonts.get(fidx, "").lower()
        return ""

    def _decode_char(self, mtcode: int | None, font_pos: int | None, typeface: int) -> str:
        if typeface == _FN_SPACE:
            return " "
        font_name = self._resolve_font_name(typeface)

        # Special Euclid math alphabet fonts (MathType double-struck / calligraphic / fraktur)
        if font_pos is not None and 0x20 <= (font_pos & 0xFF) <= 0x7E:
            c_ascii = chr(font_pos & 0xFF)
            if "euclid math two" in font_name and c_ascii.isalnum():
                return f"\\mathbb{{{c_ascii}}}"
            if "euclid math one" in font_name and c_ascii.isalnum():
                return f"\\mathcal{{{c_ascii}}}"
            if "euclid fraktur" in font_name and c_ascii.isalnum():
                return f"\\mathfrak{{{c_ascii}}}"

        # Resolve MTCode (Unicode / MathType PUA) first when available
        if mtcode is not None and mtcode != 0:
            if mtcode in _MTCODE_TO_LATEX:
                return _MTCODE_TO_LATEX[mtcode]
            if 0x20 <= mtcode <= 0x7E:
                if typeface in (_FN_LCGREEK, _FN_UCGREEK, _FN_SYMBOL) and "symbol" in font_name:
                    sym = _SYMBOL_FONT_8BIT.get(mtcode)
                    if sym:
                        return sym
                return chr(mtcode)
            if 0x00A1 <= mtcode <= 0x2FFF or 0x3000 <= mtcode <= 0x9FFF:
                return chr(mtcode)
            if 0xF020 <= mtcode <= 0xF0FF:
                code8 = mtcode & 0xFF
                if typeface == _FN_MTEXTRA or "extra" in font_name:
                    sym = _MTEXTRA_8BIT.get(code8)
                    if sym:
                        return sym
                sym = _SYMBOL_FONT_8BIT.get(code8)
                if sym:
                    return sym

        # Resolve 8-bit / 16-bit font position (when NO_MTCODE is set, PUA MTCode is unmapped, or in MTEF v3)
        if font_pos is not None:
            if font_pos in _MTCODE_TO_LATEX and font_pos > 0xFF:
                return _MTCODE_TO_LATEX[font_pos]
            code8 = font_pos & 0xFF
            if typeface == _FN_MTEXTRA or "extra" in font_name:
                sym = _MTEXTRA_8BIT.get(code8)
                if sym:
                    return sym
            if typeface in (_FN_LCGREEK, _FN_UCGREEK, _FN_SYMBOL) or "symbol" in font_name or code8 >= 0x80:
                sym = _SYMBOL_FONT_8BIT.get(code8)
                if sym:
                    return sym
            if 0x20 <= code8 <= 0x7E:
                return chr(code8)
        return ""

    def _parse_char(self, opts: int, depth: int) -> tuple[str, str]:
        if opts & 0x08:
            self._skip_nudge()
        tf_raw = self._u8()
        # Official MTEF spec: typeface byte is biased by +128 (positive = built-in style 1..24, negative = -font_style_idx)
        typeface = tf_raw - 128
        mtcode: int | None = None
        font_pos: int | None = None
        if self.version >= 5:
            if not (opts & 0x20):
                mtcode = self._u16()
            if opts & 0x04:
                font_pos = self._u8()
            if opts & 0x10:
                font_pos = self._u16()
        else:
            # MTEF v3 CHAR stores 16-bit little-endian MTCode / character code
            code16 = self._u16()
            if code16 > 0xFF:
                mtcode = code16
            else:
                font_pos = code16

        ch = self._decode_char(mtcode, font_pos, typeface)
        is_func_start = bool(opts & 0x02) if self.version >= 5 else False

        # Apply vector/bold style for fnVECTOR when single alphanumeric symbol
        if typeface == _FN_VECTOR and ch and len(ch.strip()) == 1 and ch.strip().isalnum():
            ch = f"\\mathbf{{{ch.strip()}}}"

        if opts & 0x01:
            embells: list[int] = []
            while self.pos < self.n and len(embells) < 16:
                etag, eopts = self._read_tag_and_opts()
                if etag == 0:
                    break
                if etag == 6:
                    if eopts & 0x08:
                        self._skip_nudge()
                    embells.append(self._u8() if self.version >= 5 else self._u16())
                else:
                    break
            for emb in embells:
                wrap = _EMBELL_WRAP.get(emb)
                if wrap and ch:
                    pre, suf = wrap
                    ch = f"{pre}{ch.strip()}{suf}"

        if is_func_start or typeface == _FN_FUNCTION:
            return "func_char", ch
        if typeface == _FN_TEXT and ch and (ch.isalnum() or ch in " -/"):
            return "text_char", ch
        return "char", ch

    def _parse_object_list(self, depth: int) -> list[tuple[str, str]]:
        """Parse objects until END(0). Returns list of (kind, latex_text) tuples."""
        if depth > 64:
            return []
        items: list[tuple[str, str]] = []
        while self.pos < self.n:
            self.nodes += 1
            if self.nodes > self.max_nodes:
                break
            tag, opts = self._read_tag_and_opts()
            if tag == 0:  # END
                break
            if tag == 1:  # LINE
                line_txt = self._parse_line(opts, depth + 1)
                items.append(("line", line_txt))
            elif tag == 2:  # CHAR
                ckind, ch = self._parse_char(opts, depth + 1)
                items.append((ckind, ch))
            elif tag == 3:  # TMPL
                t_kind, t_txt = self._parse_tmpl(opts, depth + 1)
                items.append((t_kind, t_txt))
            elif tag == 4:  # PILE
                p_txt = self._parse_pile(opts, depth + 1)
                items.append(("pile", p_txt))
            elif tag == 5:  # MATRIX
                m_txt = self._parse_matrix(opts, depth + 1)
                items.append(("matrix", m_txt))
            elif tag == 6:  # standalone EMBELL
                if opts & 0x08:
                    self._skip_nudge()
                self._u8() if self.version >= 5 else self._u16()
            elif tag == 7:  # RULER
                self._skip_ruler()
            elif tag == 8:  # FONT_STYLE_DEF (v5) / FONT (v3)
                if self.version >= 5:
                    fidx = self._uint_mtef()
                    cstyle = self._u8()
                    self.font_styles[len(self.font_styles) + 1] = (fidx, cstyle)
                else:
                    tf_idx = self._u8()
                    _style = self._u8()
                    fname = self._cstr()
                    self.fonts[tf_idx] = fname
            elif tag == 9:  # SIZE
                self._skip_size()
            elif tag in (10, 11, 12, 13, 14):  # FULL, SUB, SUB2, SYM, SUBSYM
                continue
            elif tag == 15:  # COLOR
                self._uint_mtef()
            elif tag == 16:  # COLOR_DEF
                self._skip_color_def()
            elif tag == 17:  # FONT_DEF
                _enc = self._uint_mtef()
                fname = self._cstr()
                self.fonts[len(self.fonts) + 1] = fname
            elif tag == 18:  # EQN_PREFS
                self._skip_eqn_prefs()
            elif tag == 19:  # ENCODING_DEF
                self._cstr()
            elif self.version >= 5 and tag >= 100:  # MTEF 5 FUTURE extension record: [uint length][payload]
                skip_len = self._uint_mtef()
                if self.pos + skip_len > self.n:
                    break
                self.pos += skip_len
            else:
                break
        return items

    def _join_line_items(self, items: list[tuple[str, str]]) -> str:
        """Assemble line items, recognizing math functions, text runs, and pre-scripts."""
        out: list[str] = []
        i = 0
        m = len(items)
        while i < m:
            kind, val = items[i]
            if kind == "func_char" and len(val) == 1 and val.isalpha():
                word = [val]
                j = i + 1
                while j < m and items[j][0] in ("func_char", "char") and len(items[j][1]) == 1 and items[j][1].isalpha():
                    word.append(items[j][1])
                    j += 1
                joined = "".join(word)
                if joined in _KNOWN_FUNCTIONS:
                    out.append(f"\\{joined} ")
                else:
                    out.append(f"\\mathrm{{{joined}}}")
                i = j
                continue
            if kind == "text_char":
                run = [val]
                j = i + 1
                while j < m and items[j][0] == "text_char":
                    run.append(items[j][1])
                    j += 1
                joined = "".join(run).strip()
                if joined:
                    out.append(f"\\text{{{joined}}}" if len(joined) >= 2 else joined)
                i = j
                continue
            if kind == "prescript" and val:
                out.append(f"{{}}{val}")
                i += 1
                continue
            if val:
                out.append(val)
            i += 1
        return "".join(out).strip()

    def _parse_line(self, opts: int, depth: int) -> str:
        if opts & 0x08:
            self._skip_nudge()
        if opts & 0x04:
            self._i16()  # line spacing
        if opts & 0x02:
            rtag = self._u8()
            if (rtag & 0x0F) == 7:
                self._skip_ruler()
        if opts & 0x01:  # mtefOPT_LINE_NULL
            return ""
        items = self._parse_object_list(depth)
        return self._join_line_items(items)

    def _parse_pile(self, opts: int, depth: int) -> str:
        if opts & 0x08:
            self._skip_nudge()
        self._u8()  # halign
        self._u8()  # valign
        if opts & 0x02:
            rtag = self._u8()
            if (rtag & 0x0F) == 7:
                self._skip_ruler()
        items = self._parse_object_list(depth)
        lines = [val for kind, val in items if kind in ("line", "pile", "matrix") and val]
        return r" \\ ".join(lines)

    def _parse_matrix(self, opts: int, depth: int) -> str:
        if opts & 0x08:
            self._skip_nudge()
        self._u8()  # valign
        self._u8()  # h_just
        self._u8()  # v_just
        rows = self._u8()
        cols = self._u8()
        row_part_bytes = ((rows + 1) * 2 + 7) // 8
        col_part_bytes = ((cols + 1) * 2 + 7) // 8
        if self.pos + row_part_bytes + col_part_bytes > self.n:
            raise EOFError("truncated matrix partitions")
        self.pos += row_part_bytes + col_part_bytes
        items = self._parse_object_list(depth)
        cells = [val for kind, val in items if kind == "line"]
        if rows <= 0 or cols <= 0 or not cells:
            return ""
        grid_rows: list[str] = []
        for r in range(rows):
            row_cells = cells[r * cols:(r + 1) * cols]
            if row_cells:
                grid_rows.append(" & ".join(row_cells))
        inner = r" \\ ".join(grid_rows)
        return f"\\begin{{matrix}}{inner}\\end{{matrix}}"

    def _parse_tmpl(self, opts: int, depth: int) -> tuple[str, str]:
        if opts & 0x08:
            self._skip_nudge()
        raw_selector = self._u8()
        selector = raw_selector if self.version >= 5 else _MTEF3_TO_V5_TMPL.get(raw_selector, raw_selector)
        var_b = self._u8()
        if self.version >= 5 and (var_b & 0x80):
            var_b2 = self._u8()
            variation = (var_b & 0x7F) | (var_b2 << 8)
        else:
            variation = var_b
        # Both MTEF v5 and real Equation 3.0 MTEF v3 carry a template-specific options byte
        _tmpl_opts = self._u8()
        raw_children = self._parse_object_list(depth)

        slot_items = [(kind, val) for kind, val in raw_children if kind in ("line", "pile", "matrix")]
        slots = [val for _, val in slot_items]
        sym_chars = [val for kind, val in raw_children if kind in ("char", "func_char", "text_char") and val.strip()]

        def slot(idx: int) -> str:
            return slots[idx] if idx < len(slots) else ""

        # Fences: 0..8
        if selector in _FENCE_PAIRS:
            left_sym, right_sym = _FENCE_PAIRS[selector]
            has_left = bool(variation & 0x01)
            has_right = bool(variation & 0x02)
            if not has_left and not has_right:
                has_left = has_right = True
            body = slot(0)
            body_kind = slot_items[0][0] if slot_items else ""
            if selector == 2 and has_left and not has_right and body_kind in ("pile", "matrix") and body:
                if body.startswith(r"\begin{matrix}") and body.endswith(r"\end{matrix}"):
                    body = body[len(r"\begin{matrix}"):-len(r"\end{matrix}")]
                return "tmpl", f"\\begin{{cases}}{body}\\end{{cases}}"
            if body.startswith(r"\begin{matrix}") and body.endswith(r"\end{matrix}") and has_left and has_right:
                env_map = {1: "pmatrix", 2: "Bmatrix", 3: "bmatrix", 4: "vmatrix", 5: "Vmatrix"}
                if selector in env_map:
                    env = env_map[selector]
                    inner = body[len(r"\begin{matrix}"):-len(r"\end{matrix}")]
                    return "tmpl", f"\\begin{{{env}}}{inner}\\end{{{env}}}"
            l_out = f"\\left{left_sym}" if has_left else ""
            r_out = f"\\right{right_sym}" if has_right else ""
            return "tmpl", f"{l_out}{body}{r_out}"

        if selector == 9:  # tmINTERVAL
            l_sym = "[" if (variation & 0x01) else "("
            r_sym = "]" if (variation & 0x02) else ")"
            return "tmpl", f"{l_sym}{slot(0)}{r_sym}"

        if selector == 10:  # tmROOT
            rad = slot(0)
            idx = slot(1)
            if (variation & 0x01) and idx:
                return "tmpl", f"\\sqrt[{idx}]{{{rad}}}"
            return "tmpl", f"\\sqrt{{{rad}}}"

        if selector == 11:  # tmFRACT
            return "tmpl", f"\\frac{{{slot(0)}}}{{{slot(1)}}}"

        if selector == 12:  # tmUBAR
            return "tmpl", f"\\underline{{{slot(0)}}}"

        if selector == 13:  # tmOBAR
            return "tmpl", f"\\overline{{{slot(0)}}}"

        if selector == 14:  # tmARROW
            top = slot(0)
            bot = slot(1)
            arrow = r"\leftarrow" if (variation & 0x02) and not (variation & 0x01) else (
                r"\leftrightarrow" if (variation & 0x03) == 0x03 else r"\rightarrow"
            )
            if top and bot:
                return "tmpl", f"{arrow}_{{{bot}}}^{{{top}}}"
            if top:
                return "tmpl", f"{arrow}^{{{top}}}"
            if bot:
                return "tmpl", f"{arrow}_{{{bot}}}"
            return "tmpl", f"{arrow} "

        if selector == 15:  # tmINTEG
            base_kind = variation & 0x03
            is_loop = bool(variation & 0x04)
            if is_loop:
                op = r"\oint"
            elif base_kind == 2:
                op = r"\iint"
            elif base_kind == 3:
                op = r"\iiint"
            else:
                op = r"\int"
            main, low, high = slot(0), slot(1), slot(2)
            lim = (f"_{{{low}}}" if low else "") + (f"^{{{high}}}" if high else "")
            return "tmpl", f"{op}{lim} {main}".strip()

        if selector in (16, 17, 18, 19, 20, 21, 22):  # Big operators
            op_map = {
                16: r"\sum",
                17: r"\prod",
                18: r"\coprod",
                19: r"\cup",
                20: r"\cap",
            }
            op = op_map.get(selector) or (sym_chars[-1].strip() if sym_chars else r"\sum")
            main, low, high = slot(0), slot(1), slot(2)
            lim = (f"_{{{low}}}" if low else "") + (f"^{{{high}}}" if high else "")
            return "tmpl", f"{op}{lim} {main}".strip()

        if selector == 23:  # tmLIM
            main, low, high = slot(0), slot(1), slot(2)
            base = main or r"\lim"
            lim = (f"_{{{low}}}" if low else "") + (f"^{{{high}}}" if high else "")
            return "tmpl", f"{base}{lim}"

        if selector in (24, 25):  # tmHBRACE / tmHBRACK
            main, label = slot(0), slot(1)
            if label:
                return "tmpl", f"{main}^{{{label}}}" if (variation & 0x01) else f"{main}_{{{label}}}"
            return "tmpl", main

        if selector == 26:  # tmLDIV
            dividend, quotient = slot(0), slot(1)
            return "tmpl", f"{quotient} / {dividend}".strip(" /")

        if selector == 27:  # tmSUB
            sub = slot(0) or slot(1)
            kind = "prescript" if (variation & 0x01) else "tmpl"
            return kind, f"_{{{sub}}}" if sub else ""

        if selector == 28:  # tmSUP
            sup = slot(1) or slot(0)
            kind = "prescript" if (variation & 0x01) else "tmpl"
            return kind, f"^{{{sup}}}" if sup else ""

        if selector == 29:  # tmSUBSUP (and v3 tmSCRIPT)
            sub, sup = slot(0), slot(1)
            out = ""
            if sub:
                out += f"_{{{sub}}}"
            if sup:
                out += f"^{{{sup}}}"
            kind = "prescript" if (self.version >= 5 and (variation & 0x01)) else "tmpl"
            return kind, out

        if selector == 30:  # tmDIRAC
            left_s, right_s = slot(0), slot(1)
            if left_s and right_s:
                return "tmpl", f"\\langle {left_s} | {right_s} \\rangle "
            if left_s:
                return "tmpl", f"\\langle {left_s} |"
            return "tmpl", f"| {right_s} \\rangle "

        if selector == 31:  # tmVEC
            return "tmpl", f"\\vec{{{slot(0)}}}"

        if selector == 32:  # tmHAT
            return "tmpl", f"\\hat{{{slot(0)}}}"

        if selector in (33, 35, 36):  # tmARC / tmSTRIKE / tmBOX
            return "tmpl", slot(0)

        return "tmpl", " ".join(s for s in slots if s)

    def parse(self) -> str:
        if self.n < 6:
            return ""
        self.version = self._u8()
        if self.version not in (3, 5):
            return ""
        # Remaining 4 fixed header bytes: platform, product, prod_ver, prod_subver
        self._u8()
        self._u8()
        self._u8()
        self._u8()
        if self.version == 5:
            _app_key = self._cstr()
            _eq_opts = self._u8()
        items = self._parse_object_list(0)
        parts = [val for kind, val in items if kind in ("line", "pile", "matrix", "tmpl", "char", "func_char", "text_char") and val]
        return " ".join(parts).strip()


def parse_mtef_to_latex(mtef_bytes: bytes) -> str:
    """Convert raw MTEF v5/v3 bytes (with optional 28-byte EQNOLEFILEHDR) to clean LaTeX using pure Python stdlib."""
    if not mtef_bytes or len(mtef_bytes) < 6:
        return ""
    # Auto-unwrap standalone Equation Native stream prefixed by 28-byte EQNOLEFILEHDR (cbHdr == 28)
    if (
        len(mtef_bytes) > 34
        and struct.unpack_from("<H", mtef_bytes, 0)[0] == 28
        and mtef_bytes[28] in (3, 5)
    ):
        mtef_bytes = mtef_bytes[28:]
    try:
        raw = _MtefParser(mtef_bytes).parse()
    except Exception:
        return ""
    return _clean_mathtype_latex(raw) if raw else ""


def _clean_mathtype_latex(raw: str) -> str:
    # Strip MathType comment headers first so outer math delimiters are exposed
    s = "\n".join(ln for ln in raw.splitlines() if not ln.lstrip().startswith("%")).strip()
    if s.startswith(r"\[") and s.endswith(r"\]"):
        s = s[2:-2].strip()
    elif s.startswith("$$") and s.endswith("$$"):
        s = s[2:-2].strip()
    elif s.startswith("$") and s.endswith("$"):
        s = s[1:-1].strip()
    # Collapse single-line whitespace and empty \text{ } spacers
    s = re.sub(r"\{\\text\{\s+\}\}", " ", s)
    s = re.sub(r"\\text\{\s+\}", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _find_mt6_dll() -> str | None:
    if sys.platform != "win32":
        return None
    for cand in _MT6_CANDIDATES:
        if os.path.isfile(cand):
            return cand
    return None


def batch_convert_ole_map(ole_bytes_by_rid: dict[str, bytes]) -> dict[str, str]:
    """Convert {rId: ole_bytes} -> {rId: clean_latex} via cache, MT6.dll (if present), and pure-Python MTEF fallback."""
    if not ole_bytes_by_rid:
        return {}
    cache = _load_cache()
    result: dict[str, str] = {}
    missing: list[tuple[str, str, bytes]] = []

    for rid, raw in ole_bytes_by_rid.items():
        digest = hashlib.sha256(raw).hexdigest()[:24]
        cached = cache.get(digest)
        if cached is not None:
            if cached:
                result[rid] = cached
        else:
            missing.append((rid, digest, raw))

    if not missing:
        return result

    dirty = False
    remaining: list[tuple[str, str, bytes, bytes | None]] = []
    dll_path = _find_mt6_dll()

    if dll_path:
        mt6 = None
        try:
            mt6 = ctypes.WinDLL(dll_path)
            mt6.MTXFormEqn.argtypes = [
                ctypes.c_short, ctypes.c_short, ctypes.c_void_p, ctypes.c_long,
                ctypes.c_short, ctypes.c_short, ctypes.c_void_p, ctypes.c_long,
                ctypes.c_char_p, ctypes.c_void_p,
            ]
            mt6.MTXFormEqn.restype = ctypes.c_long
            mt6.MTXFormSetTranslator.argtypes = [ctypes.c_ushort, ctypes.c_char_p]
            mt6.MTXFormSetTranslator.restype = ctypes.c_long
        except Exception:
            mt6 = None

        connected = False
        if mt6 is not None:
            try:
                if mt6.MTAPIConnect(1, 30) == 0:
                    connected = True
                    mt6.MTXFormReset()
                    dst_buf = ctypes.create_string_buffer(65536)
                    sdk_failed = False
                    for rid, digest, raw in missing:
                        mtef = extract_mtef_from_ole(raw)
                        if not mtef:
                            continue
                        if not sdk_failed:
                            if mt6.MTXFormSetTranslator(0, b"AMS LaTeX.tdl") != 0:
                                sdk_failed = True
                            else:
                                src_buf = ctypes.create_string_buffer(mtef, len(mtef))
                                dst_buf[0] = 0
                                # Local text output requires neither a destination path nor picture dimensions.
                                rc = mt6.MTXFormEqn(-3, 4, src_buf, len(mtef), -3, 7, dst_buf, len(dst_buf), None, None)
                                if rc == 0:
                                    latex = _clean_mathtype_latex(dst_buf.value.decode("utf-8", errors="replace"))
                                    if latex:
                                        cache[digest] = latex
                                        dirty = True
                                        result[rid] = latex
                                        continue
                        remaining.append((rid, digest, raw, mtef))
                else:
                    remaining = [(rid, digest, raw, extract_mtef_from_ole(raw)) for rid, digest, raw in missing]
            except Exception:
                remaining = [(rid, digest, raw, extract_mtef_from_ole(raw)) for rid, digest, raw in missing if rid not in result]
            finally:
                if connected:
                    try:
                        mt6.MTAPIDisconnect()
                    except Exception:
                        pass
        else:
            remaining = [(rid, digest, raw, extract_mtef_from_ole(raw)) for rid, digest, raw in missing]
    else:
        remaining = [(rid, digest, raw, extract_mtef_from_ole(raw)) for rid, digest, raw in missing]

    # Pure-Python MTEF v5/v3 fallback for any item not translated by MT6.dll (zero install required).
    for rid, digest, _raw, mtef in remaining:
        if not mtef or rid in result:
            continue
        latex = parse_mtef_to_latex(mtef)
        if latex:
            cache[digest] = latex
            dirty = True
            result[rid] = latex

    if dirty:
        _save_cache(cache)

    return result
