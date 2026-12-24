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
            cache_file = Path(tmp) / "mathtype_latex_v1.json"
            cache_file.write_text(json.dumps({digest_a: r"\alpha + \beta"}), encoding="utf-8")
            with mock.patch.object(mto, "_MEM_CACHE", None), \
                 mock.patch.object(mto, "_cache_path", return_value=cache_file), \
                 mock.patch.object(mto, "_find_mt6_dll", return_value=None):
                res = mto.batch_convert_ole_map({"rId1": sample_a, "rId2": sample_b})
                self.assertEqual(res, {"rId1": r"\alpha + \beta"})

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
            '<w:p><w:r><w:t>Inline </w:t></w:r>'
            '<w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId1"/></w:object></w:r>'
            '<w:r><w:t> end.</w:t></w:r></w:p>'
            '<w:p><w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId2"/></w:object></w:r>'
            '<w:r><w:t> (3.1)</w:t></w:r></w:p>'
            '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Symbol</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><w:object><o:OLEObject ProgID="Equation.DSMT4" r:id="rId1"/></w:object></w:r></w:p></w:tc></w:tr></w:tbl>'
            '</w:body></w:document>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx = Path(tmp) / "mt.docx"
            with zipfile.ZipFile(docx, "w") as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/embeddings/oleObject1.bin", b"OLE1")
                zf.writestr("word/embeddings/oleObject2.bin", b"OLE2")
            with mock.patch.object(mto, "batch_convert_ole_map", return_value={"rId1": r"\alpha_d", "rId2": r"v_h = \sqrt{T}"}):
                text = sp.extract_docx_text_safe(docx)
            self.assertIsNotNone(text)
            assert text is not None
            self.assertIn(r"Inline $\alpha_d$ end.", text)
            self.assertIn(r"$$v_h = \sqrt{T}$$ (3.1)", text)
            self.assertIn(r"| Symbol | $\alpha_d$ |", text)

    def test_rich_render_mathtype_latex_extensions(self):
        rendered = rr.render_latex_expr(r"\dot{x} \leqslant \mathcal{L} \mkern 1mu \sin(\theta)")
        self.assertIn("≤", rendered)
        self.assertIn("sin", rendered)
        self.assertIn("\u0307", rendered)
        self.assertIn("L", rendered)
        self.assertNotIn(r"\mkern", rendered)


if __name__ == "__main__":
    unittest.main()
