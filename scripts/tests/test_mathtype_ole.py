#!/usr/bin/env python3
"""Unit tests for optional MathType OLE extraction and extended LaTeX rendering."""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import mathtype_ole as mto
import rich_render as rr
import scan_project as sp


def _build_minimal_ole_with_equation_native(mtef_payload: bytes) -> bytes:
    """Build a valid 512-byte-sector CFBF container holding an 'Equation Native' stream."""
    eq_hdr = struct.pack("<H", 28) + b"\x00" * 26
    eq_stream = eq_hdr + mtef_payload
    # Pad eq_stream to >= 4096 bytes so it uses regular FAT sectors (simplifies minimal fixture)
    stream_size = len(eq_stream)
    sec_size = 512
    # Sector layout: 0 = FAT, 1 = Directory, 2..N = Equation Native stream
    n_stream_secs = max(8, (stream_size + sec_size - 1) // sec_size)
    eq_padded = eq_stream.ljust(n_stream_secs * sec_size, b"\x00")

    header = bytearray(512)
    header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<H", header, 24, 0x003E)  # minor version
    struct.pack_into("<H", header, 26, 0x0003)  # major version
    struct.pack_into("<H", header, 28, 0xFFFE)  # little-endian
    struct.pack_into("<H", header, 30, 9)       # sector shift = 512
    struct.pack_into("<H", header, 32, 6)       # mini sector shift = 64
    struct.pack_into("<I", header, 44, 1)       # num FAT sectors
    struct.pack_into("<I", header, 48, 1)       # first dir sector = 1
    struct.pack_into("<I", header, 56, 4096)    # mini stream cutoff
    struct.pack_into("<I", header, 60, 0xFFFFFFFE)  # no mini FAT
    struct.pack_into("<I", header, 64, 0)
    struct.pack_into("<I", header, 68, 0xFFFFFFFE)  # no DIFAT chain
    struct.pack_into("<I", header, 72, 0)
    # DIFAT[0] = sector 0, rest FREESECT (0xFFFFFFFF)
    struct.pack_into("<I", header, 76, 0)
    for i in range(1, 109):
        struct.pack_into("<I", header, 76 + i * 4, 0xFFFFFFFF)

    # Sector 0: FAT
    fat = [0xFFFFFFFF] * 128
    fat[0] = 0xFFFFFFFD  # FATSECT
    fat[1] = 0xFFFFFFFE  # ENDOFCHAIN (directory)
    for idx in range(n_stream_secs):
        sec_id = 2 + idx
        fat[sec_id] = sec_id + 1 if idx + 1 < n_stream_secs else 0xFFFFFFFE
    fat_sec = struct.pack("<128I", *fat)

    # Sector 1: Directory (Root Entry + Equation Native)
    dir_sec = bytearray(512)
    root_name = "Root Entry\x00".encode("utf-16-le")
    dir_sec[0:len(root_name)] = root_name
    struct.pack_into("<H", dir_sec, 64, len(root_name))
    dir_sec[66] = 5  # root storage
    struct.pack_into("<I", dir_sec, 116, 0xFFFFFFFE)
    struct.pack_into("<I", dir_sec, 120, 0)

    eq_name = "Equation Native\x00".encode("utf-16-le")
    dir_sec[128:128 + len(eq_name)] = eq_name
    struct.pack_into("<H", dir_sec, 128 + 64, len(eq_name))
    dir_sec[128 + 66] = 2  # stream
    struct.pack_into("<I", dir_sec, 128 + 116, 2)
    struct.pack_into("<I", dir_sec, 128 + 120, max(stream_size, 4096))

    return bytes(header) + fat_sec + bytes(dir_sec) + eq_padded


class MathTypeOleTests(unittest.TestCase):
    def test_extract_mtef_from_ole_valid_and_malformed(self):
        self.assertIsNone(mto.extract_mtef_from_ole(b""))
        self.assertIsNone(mto.extract_mtef_from_ole(b"not an ole file" * 50))
        payload = b"\x05\x01\x00\x05\x01MTEF_TEST_BYTES"
        ole_blob = _build_minimal_ole_with_equation_native(payload)
        extracted = mto.extract_mtef_from_ole(ole_blob)
        self.assertIsNotNone(extracted)
        assert extracted is not None
        self.assertTrue(extracted.startswith(payload))

    def test_clean_mathtype_latex(self):
        raw = "% MathType!MTEF!2!1!\n\\[  v_h = \\sqrt{\\frac{T_d}{2\\rho\\pi R^2}} {\\text{ }} \\]"
        self.assertEqual(mto._clean_mathtype_latex(raw), r"v_h = \sqrt{\frac{T_d}{2\rho\pi R^2}}")
        self.assertEqual(mto._clean_mathtype_latex("$\\alpha_d$"), r"\alpha_d")

    def test_batch_convert_graceful_fallback_and_cache_hit(self):
        sample_a = b"FAKE_OLE_BYTES_A"
        sample_b = b"FAKE_OLE_BYTES_B"
        digest_a = hashlib.sha256(sample_a).hexdigest()[:24]
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "mathtype_latex_v2.json"
            cache_file.write_text(json.dumps({digest_a: r"\alpha + \beta"}), encoding="utf-8")
            with mock.patch.object(mto, "_MEM_CACHE", None), \
                 mock.patch.object(mto, "_cache_path", return_value=cache_file), \
                 mock.patch.object(mto, "_find_mt6_dll", return_value=None):
                res = mto.batch_convert_ole_map({"rId1": sample_a, "rId2": sample_b})
                self.assertEqual(res, {"rId1": r"\alpha + \beta"})

    def test_batch_conversion_only_caches_successful_latex(self):
        inputs = {
            f"rId{i}": _build_minimal_ole_with_equation_native(b"\x05\x01" + bytes([i]))
            for i in range(1, 3)
        }
        sdk = mock.Mock()
        sdk.MTAPIConnect.return_value = 0
        sdk.MTXFormSetTranslator.side_effect = [0, -1]

        def translate(src, src_format, src_data, src_length, dst, dst_format,
                      dst_data, dst_length, path, dimensions):
            self.assertEqual((src, src_format, dst, dst_format), (-3, 4, -3, 7))
            self.assertTrue(src_data.raw.startswith(b"\x05\x01\x01"))
            self.assertIsNone(path)
            self.assertIsNone(dimensions)
            dst_data.value = rb"\[\mathbb{R}\]"
            return 0

        sdk.MTXFormEqn.side_effect = translate
        cache = {}
        with (
            mock.patch.object(mto, "_load_cache", return_value=cache),
            mock.patch.object(mto, "_save_cache") as save,
            mock.patch.object(mto, "_find_mt6_dll", return_value="stub"),
            mock.patch.object(mto.ctypes, "WinDLL", return_value=sdk, create=True),
        ):
            self.assertEqual(mto.batch_convert_ole_map(inputs), {"rId1": r"\mathbb{R}"})

        sdk.MTXFormEqn.assert_called_once()
        sdk.MTAPIDisconnect.assert_called_once()
        self.assertEqual(list(cache.values()), [r"\mathbb{R}"])
        save.assert_called_once_with(cache)

    def test_extract_docx_with_mathtype_ole_inline_display_and_table(self):
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject1.bin"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject2.bin"/>'
            '</Relationships>'
        )
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:o="urn:schemas-microsoft-com:office:office"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="EquationSection"/></w:pPr><w:r><w:t>Equations</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Inline </w:t></w:r>'
            '<w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId1"/></w:object></w:r>'
            '<w:r><w:t> end.</w:t></w:r></w:p>'
            '<w:p><w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId2"/></w:object></w:r>'
            '<w:r><w:t> (3.1)</w:t></w:r></w:p>'
            '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Symbol</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId1"/></w:object></w:r></w:p></w:tc></w:tr></w:tbl>'
            '</w:body></w:document>'
        )
        styles_xml = (
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:style w:type="paragraph" w:styleId="EquationSection">'
            '<w:pPr><w:outlineLvl w:val="3"/></w:pPr></w:style></w:styles>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx = Path(tmp) / "mt.docx"
            with zipfile.ZipFile(docx, "w") as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/styles.xml", styles_xml)
                zf.writestr("word/embeddings/oleObject1.bin", b"OLE1")
                zf.writestr("word/embeddings/oleObject2.bin", b"OLE2")
            with mock.patch.object(mto, "batch_convert_ole_map", return_value={"rId1": r"\alpha_d", "rId2": r"v_h = \sqrt{T}"}):
                text = sp.extract_docx_text_safe(docx)
            self.assertIsNotNone(text)
            assert text is not None
            self.assertIn("##### Equations", text)
            self.assertIn(r"Inline $\alpha_d$ end.", text)
            self.assertIn(r"$$v_h = \sqrt{T}$$ (3.1)", text)
            self.assertIn(r"| Symbol | $\alpha_d$ |", text)

    def test_rich_render_mathtype_latex_extensions(self):
        rendered = rr.render_latex_expr(r"\dot{x} \leqslant \mathcal{L} \mkern 1mu \sin(\theta)")
        self.assertIn("≤", rendered)
        self.assertIn("sin", rendered)
        self.assertIn("\u0307", rendered)
        self.assertIn("ℒ", rendered)
        self.assertNotIn(r"\mkern", rendered)

    def test_rich_render_preserves_mathematical_alphabets_and_structure(self):
        self.assertEqual(rr.render_latex_expr(r"\mathbb{R}"), '<span class="math-rm">ℝ</span>')
        self.assertEqual(rr.render_latex_expr(r"\mathcal{R}"), '<span class="math-rm">ℛ</span>')
        self.assertEqual(rr.render_latex_expr("R"), '<var class="math-var">R</var>')
        expression = rr.render_latex_expr(r"\mathbb{N}_{0}+\mathcal{F_i}+\mathbb{1}+\mathcal{\frac{A}{B}}")
        self.assertIn(">ℕ</span><sub>0</sub>", expression)
        self.assertIn(">ℱ<sub>𝒾</sub></span>", expression)
        self.assertIn(">𝟙</span>", expression)
        self.assertIn('<span class="math-num">𝒜</span><span class="math-den">ℬ</span>', expression)

    def test_pure_python_mtef5_scientific_formulas_without_mt6(self):
        """Pure-Python MTEF v5/v3 parser handles 128-biased typefaces, EQN_PREFS, COLOR_DEF, MT Extra, cases/matrices, Equation 3.0, version diffs, and unparsed placeholders with zero MathType installed."""
        def m5_hdr() -> bytes:
            # ver=5, win=1, mathtype=0, prod_ver=6, prod_sub=9, app_key="DSMT6\0", inline=0
            return bytes([5, 1, 0, 6, 9]) + b"DSMT6\x00" + bytes([0])

        def m5_char(mtcode: int, opts: int = 0, tf_style: int = 3, font_pos: int | None = None, embells: list[int] | None = None) -> bytes:
            # Official MTEF 5 spec: typeface byte is biased by +128 (positive = style 1..24, negative = -font_def_idx)
            out = bytearray([2, opts, (tf_style + 128) & 0xFF])
            if not (opts & 0x20):
                out += struct.pack("<H", mtcode)
            if opts & 0x04:
                out.append((font_pos or 0) & 0xFF)
            if opts & 0x01:
                for emb in (embells or []):
                    out += bytes([6, 0, emb])
                out.append(0)  # END embell list
            return bytes(out)

        def m5_line(*parts: bytes) -> bytes:
            if not parts:
                return bytes([1, 0x01])  # LINE_NULL
            return bytes([1, 0]) + b"".join(parts) + bytes([0])

        def m5_pile(*lines: bytes) -> bytes:
            return bytes([4, 0, 1, 1]) + b"".join(lines) + bytes([0])

        def m5_tmpl(selector: int, variation: int, *slots: bytes) -> bytes:
            return bytes([3, 0, selector, variation, 0]) + b"".join(slots) + bytes([0])

        def m5_eqn_prefs() -> bytes:
            sizes_bytes = bytes([2, 0x11, 0x2F, 0x18, 0xF0])
            spaces_bytes = bytes([1, 0x41, 0x00, 0xF0])
            styles_bytes = bytes([2, 1, 0, 0])
            return bytes([18, 0]) + sizes_bytes + spaces_bytes + styles_bytes

        def m5_font_def(enc: int, name: str) -> bytes:
            return bytes([17, enc]) + name.encode("latin-1") + b"\x00"

        def m5_color_def_named(name: str) -> bytes:
            # COLOR_DEF (16): opts=0x04 (RGB + NAME), 3 uint16 RGB values, null-terminated name
            return bytes([16, 0x04]) + struct.pack("<HHH", 1000, 0, 0) + name.encode("latin-1") + b"\x00"

        def make_vel_eq(coeff_digit: str) -> bytes:
            frac = m5_tmpl(
                11, 0,
                m5_line(m5_char(ord("T")), m5_tmpl(27, 0, m5_line(m5_char(ord("d"))))),
                m5_line(
                    m5_char(ord(coeff_digit), tf_style=8), m5_char(0x03C1, tf_style=4), m5_char(0x03C0, tf_style=4),
                    m5_char(ord("R")), m5_tmpl(28, 0, m5_line(), m5_line(m5_char(ord("2"), tf_style=8))),
                ),
            )
            return (
                m5_hdr()
                + m5_eqn_prefs()
                + m5_font_def(1, "Times New Roman")
                + m5_font_def(2, "Symbol")
                + m5_color_def_named("Red")
                + bytes([15, 1])  # COLOR #1
                + bytes([10])     # FULL size
                + m5_line(
                    m5_char(ord("v")),
                    m5_tmpl(27, 0, m5_line(m5_char(ord("h")))),
                    m5_char(ord("=")),
                    m5_tmpl(10, 0, m5_line(frac)),
                )
                + bytes([0])
            )

        # 1. Real MTEF 5 with EQN_PREFS + FONT_DEF + named COLOR_DEF + 128-biased styles
        eq1_v1 = make_vel_eq("2")
        eq1_v2 = make_vel_eq("4")
        latex1 = mto.parse_mtef_to_latex(eq1_v1)
        self.assertEqual(latex1, r"v_{h}=\sqrt{\frac{T_{d}}{2\rho \pi R^{2}}}")

        # 2. Sum + Integral + embellishments + fnVECTOR (\mathbf) + fnTEXT (\text) + fnMTEXTRA (\hbar)
        sum_t = m5_tmpl(
            16, 0,
            m5_line(m5_char(ord("x"), opts=0x01, embells=[9]), m5_tmpl(27, 0, m5_line(m5_char(ord("i"))))),
            m5_line(m5_char(ord("i")), m5_char(ord("=")), m5_char(ord("1"), tf_style=8)),
            m5_line(m5_char(ord("n"))),
        )
        int_t = m5_tmpl(
            15, 1,
            m5_line(
                m5_char(ord("f"), opts=0x01, embells=[2]),
                m5_tmpl(1, 0x03, m5_line(m5_char(ord("t")))),
            ),
            m5_line(m5_char(ord("0"), tf_style=8)),
            m5_line(m5_char(0x221E, tf_style=6)),
        )
        eq2 = m5_hdr() + m5_line(
            m5_char(ord("A"), tf_style=7),  # fnVECTOR -> \mathbf{A}
            m5_char(ord("=")),
            sum_t, m5_char(0x2264, tf_style=6), int_t,
            m5_char(ord("+")),
            m5_char(0, opts=0x24, tf_style=11, font_pos=0x68),  # fnMTEXTRA -> \hbar
        ) + bytes([0])
        latex2 = mto.parse_mtef_to_latex(eq2)
        self.assertIn(r"\mathbf{A}=", latex2)
        self.assertIn(r"\sum_{i=1}^{n}", latex2)
        self.assertIn(r"\hat{x}_{i}", latex2)
        self.assertIn(r"\int_{0}^{\infty}", latex2)
        self.assertIn(r"\dot{f}\left(t\right)", latex2)
        self.assertIn(r"\hbar", latex2)

        # 3. Explicit negative FONT_DEF (-1 -> byte 127) Symbol 8-bit fallback + fnFUNCTION (\sin) + nth root
        eq3 = (
            m5_hdr()
            + m5_font_def(2, "Symbol")
            + m5_line(
                m5_tmpl(
                    10, 1,
                    m5_line(
                        m5_char(0, opts=0x24, tf_style=-1, font_pos=0x61),  # \alpha via FONT_DEF #1 (Symbol)
                        m5_char(ord("+")),
                        m5_char(0, opts=0x24, tf_style=-1, font_pos=0x62),  # \beta via FONT_DEF #1 (Symbol)
                    ),
                    m5_line(m5_char(ord("3"), tf_style=8)),
                ),
                m5_char(ord("+")),
                m5_char(ord("s"), tf_style=2), m5_char(ord("i"), tf_style=2), m5_char(ord("n"), tf_style=2),
                m5_tmpl(1, 0x03, m5_line(m5_char(0x03B8, tf_style=4))),
            )
            + bytes([0])
        )
        latex3 = mto.parse_mtef_to_latex(eq3)
        self.assertEqual(latex3, r"\sqrt[3]{\alpha +\beta}+\sin \left(\theta\right)")

        # 4. Piecewise cases (left-only tmBRACE + PILE) and pmatrix (tmPAREN + 2x2 MATRIX) + rich HTML rendering
        cases_eq = m5_hdr() + m5_line(
            m5_char(ord("y")), m5_char(ord("=")),
            m5_tmpl(
                2, 0x01,  # left-only brace
                m5_pile(
                    m5_line(m5_char(ord("x"))),
                    m5_line(m5_char(ord("-")), m5_char(ord("x"))),
                ),
            ),
        ) + bytes([0])
        cases_latex = mto.parse_mtef_to_latex(cases_eq)
        self.assertEqual(cases_latex, r"y=\begin{cases}x \\ -x\end{cases}")
        cases_html = rr.render_latex_expr(cases_latex)
        self.assertIn("math-cases", cases_html)
        self.assertNotIn("math-raw", cases_html)

        mat_raw = (
            bytes([5, 0, 0, 0, 0, 2, 2, 0, 0])
            + m5_line(m5_char(ord("a")))
            + m5_line(m5_char(ord("b")))
            + m5_line(m5_char(ord("c")))
            + m5_line(m5_char(ord("d")))
            + bytes([0])
        )
        pmat_eq = m5_hdr() + m5_line(m5_tmpl(1, 0x03, mat_raw)) + bytes([0])
        pmat_latex = mto.parse_mtef_to_latex(pmat_eq)
        self.assertEqual(pmat_latex, r"\begin{pmatrix}a & b \\ c & d\end{pmatrix}")
        pmat_html = rr.render_latex_expr(pmat_latex)
        self.assertIn("math-pmatrix", pmat_html)
        self.assertIn("<table", pmat_html)
        self.assertNotIn("math-raw", pmat_html)

        # 5. Legacy Microsoft Equation Editor 3.0 (MTEF v3: selector 14=FRACT, 13=ROOT, 15=SCRIPT, xfAUTO=0x10, tmpl_opts byte)
        def m3_char(code16: int, tf_style: int = 3, tag_byte: int = 0x12) -> bytes:
            return bytes([tag_byte, (tf_style + 128) & 0xFF]) + struct.pack("<H", code16)

        eq_v3 = (
            bytes([3, 1, 1, 3, 10])      # MTEF v3 header
            + bytes([10, 1])             # FULL + LINE
            + bytes([3, 14, 0, 0])       # v3 tmFRACT (14), variation=0, tmpl_opts=0
            + bytes([1]) + m3_char(ord("a"), tag_byte=0x32) + bytes([6, 8, 0, 0]) + bytes([0])  # \tilde{a} with v3 16-bit EMBELL
            + bytes([1]) + m3_char(ord("b")) + bytes([0])
            + bytes([0])                 # END TMPL
            + bytes([0, 0])              # END LINE + END stream
        )
        self.assertEqual(mto.parse_mtef_to_latex(eq_v3), r"\frac{\tilde{a}}{b}")

        # 5b. MTEF v5 FUTURE extension record (tag=100) + Euclid Math fonts via FONT_STYLE_DEF + 28-byte EQNOLEFILEHDR unwrap
        euclid_stream = (
            struct.pack("<H", 28) + b"\x00" * 26  # 28-byte EQNOLEFILEHDR
            + m5_hdr()
            + bytes([100, 3, 0, 0, 0])            # FUTURE record (tag=100, len=3, payload=00 00 00)
            + m5_font_def(5, "Euclid Math Two")   # FONT_DEF #1 -> \mathbb
            + m5_font_def(5, "Euclid Fraktur")    # FONT_DEF #2 -> \mathfrak
            + bytes([8, 1, 0])                    # FONT_STYLE_DEF #1 -> FONT_DEF #1
            + bytes([8, 2, 0])                    # FONT_STYLE_DEF #2 -> FONT_DEF #2
            + m5_line(
                m5_char(0xF080, opts=0x04, tf_style=-1, font_pos=ord("R")),
                m5_char(ord("+")),
                m5_char(0xF020, opts=0x04, tf_style=-2, font_pos=ord("g")),
            )
            + bytes([0])
        )
        self.assertEqual(mto.parse_mtef_to_latex(euclid_stream), r"\mathbb{R}+\mathfrak{g}")
        self.assertIn("𝔤", rr.render_latex_expr(r"\mathbb{R}+\mathfrak{g}"))

        # 6. Malformed/truncated MTEF returns empty safely
        self.assertEqual(mto.parse_mtef_to_latex(b""), "")
        self.assertEqual(mto.parse_mtef_to_latex(b"\x05\x01\x01"), "")
        self.assertEqual(mto.parse_mtef_to_latex(b"\x99" * 40), "")

        # 7. End-to-end two-version Word DOCX diff + unparseable MathType OLE placeholder & diagnostic (zero MT6.dll)
        def build_docx(path: Path, eq_bytes: bytes, include_corrupt: bool = False) -> None:
            rels = [
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject1.bin"/>'
            ]
            extra_p = ""
            if include_corrupt:
                rels.append(
                    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject" Target="embeddings/oleObject2.bin"/>'
                )
                extra_p = (
                    '<w:p><w:r><w:t>Broken eq: </w:t></w:r>'
                    '<w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId2"/></w:object></w:r></w:p>'
                )
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(rels) + "</Relationships>"
            )
            pad = " ".join(
                f"Observation {i}: porous sandstone transport analysis across sample {i} confirms consistent flow behavior."
                for i in range(1, 14)
            )
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
                ' xmlns:o="urn:schemas-microsoft-com:office:office"'
                ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>Abstract</w:t></w:r></w:p>'
                f'<w:p><w:r><w:t>{pad}</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Velocity formula: </w:t></w:r>'
                '<w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId1"/></w:object></w:r></w:p>'
                + extra_p +
                '</w:body></w:document>'
            )
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/embeddings/oleObject1.bin", _build_minimal_ole_with_equation_native(eq_bytes))
                if include_corrupt:
                    zf.writestr("word/embeddings/oleObject2.bin", b"CORRUPT_NOT_OLE")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mt_diff_proj"
            root.mkdir()
            cache_file = Path(tmp) / "cache.json"
            build_docx(root / "thesis_20261201.docx", eq1_v1, include_corrupt=False)
            build_docx(root / "thesis_20261205.docx", eq1_v2, include_corrupt=True)
            with mock.patch.object(mto, "_MEM_CACHE", None), \
                 mock.patch.object(mto, "_cache_path", return_value=cache_file), \
                 mock.patch.object(mto, "_find_mt6_dll", return_value=None):
                model = sp.analyze_project(root)
            self.assertEqual(model["diffs"][0].curr_rel, "thesis_20261205.docx")
            self.assertEqual(model["diffs"][0].prev_rel, "thesis_20261201.docx")
            all_plains = [p.plain_text for s in model["diffs"][0].sections for p in s.paragraphs]
            self.assertTrue(any(r"4\rho" in t for t in all_plains))
            self.assertTrue(any("[MathType公式]" in t for t in all_plains))
            # Unparsed MathType OLE emits clear diagnostic warning rather than disappearing silently
            self.assertTrue(any(fs["code"] == "mathtype_partial_fallback" for fs in model["diagnostics"]["file_status"]))
            self.assertTrue(any("[MathType公式]" in w for w in model["diagnostics"]["read_warnings"]))
            self.assertTrue(cache_file.is_file())


if __name__ == "__main__":
    unittest.main()
