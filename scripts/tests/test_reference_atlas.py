"""Unit tests for scientific-project-viewer's stdlib reference_atlas integration."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import reference_atlas as atlas  # noqa: E402

# Minimal valid 1x1 PNG bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?"
    b"\x00\x05\xfe\x02\xfe\xa7V\xbd\xfa\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestReferenceAtlasViewerModule(unittest.TestCase):
    def _seed_store(self, root: Path) -> str:
        pid = "0123456789abcdef"
        pdir = root / "papers" / pid
        (pdir / "figures").mkdir(parents=True, exist_ok=True)
        (pdir / "figures" / "p0004-fig01.png").write_bytes(_TINY_PNG)
        (pdir / "meta.json").write_text(
            json.dumps({
                "schema_version": 1,
                "paper_id": pid,
                "source_filename": "Synthetic_2026_OGR.pdf",
                "title": "Synthetic Study",
                "venue": "Ore Geology Reviews",
                "year": 2026,
                "language": "en",
                "page_count": 10,
                "backend": "pymupdf",
                "low_text_pages": [],
            }),
            encoding="utf-8",
        )
        (pdir / "figures.json").write_text(
            json.dumps({
                "schema_version": 1,
                "paper_id": pid,
                "figures": [{
                    "figure_id": "01234567:p0004-fig01",
                    "paper_id": pid,
                    "label": "Fig. 1",
                    "pdf_page": 4,
                    "file": "figures/p0004-fig01.png",
                    "caption": "Fig. 1 Depth profile of trace elements",
                    "family": "depth_profile",
                    "family_source": "heuristic",
                    "summary": "",
                    "good_for": "",
                    "avoid": "",
                    "starred": False,
                    "verified": True,
                }],
            }),
            encoding="utf-8",
        )
        (pdir / "sections.json").write_text(
            json.dumps({
                "schema_version": 1,
                "paper_id": pid,
                "sections": [{
                    "section_key": "discussion",
                    "heading": "5. Discussion",
                    "start_page": 7,
                    "end_page": 9,
                    "paragraphs": [{
                        "pdf_page": 8,
                        "text": "Aridification intensified during the Middle Jurassic across the basin.",
                    }],
                }],
            }),
            encoding="utf-8",
        )
        return pid

    def test_dashboard_search_annotate_and_path_traversal_guard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="spv-atlas-") as tmp:
            root = Path(tmp)
            pid = self._seed_store(root)

            dash = atlas.dashboard(root)
            self.assertTrue(dash["ok"])
            self.assertEqual(dash["paper_count"], 1)
            self.assertEqual(dash["figure_count"], 1)
            self.assertEqual(dash["figures"][0]["image_url"], f"/api/atlas/figure/{pid}/p0004-fig01.png")

            # Valid figure image fetch
            img = atlas.figure_image(f"{pid}/p0004-fig01.png", root=root)
            self.assertEqual(img, _TINY_PNG)

            # Path traversal and invalid IDs must return None
            self.assertIsNone(atlas.figure_image(f"../{pid}/p0004-fig01.png", root=root))
            self.assertIsNone(atlas.figure_image(f"{pid}/../meta.json", root=root))
            self.assertIsNone(atlas.figure_image("badid/p0004-fig01.png", root=root))

            # Text search
            res = atlas.search_text(venue="Ore Geology", section="discussion", q="Aridification", root=root)
            self.assertEqual(res["hit_count"], 1)
            self.assertEqual(res["hits"][0]["pdf_page"], 8)

            # Annotate figure including crop quality feedback
            upd = atlas.annotate_figure({
                "paper_id": pid,
                "figure_id": "01234567:p0004-fig01",
                "family": "depth_profile",
                "good_for": "Shared depth axis",
                "starred": True,
                "quality_status": "cropped_short",
                "quality_note": "Top legend cut off",
            }, root=root)
            self.assertEqual(upd["figure"]["quality_status"], "cropped_short")
            self.assertEqual(upd["figure"]["quality_note"], "Top legend cut off")
            dash2 = atlas.dashboard(root)
            self.assertEqual(dash2["flagged_count"], 1)
            with self.assertRaises(ValueError):
                atlas.annotate_figure({
                    "paper_id": pid,
                    "figure_id": "01234567:p0004-fig01",
                    "quality_status": "invalid_status",
                }, root=root)
            self.assertTrue(upd["ok"])
            self.assertTrue(upd["figure"]["starred"])
            self.assertEqual(upd["figure"]["family_source"], "reviewed")

            # Save venue note
            note = atlas.save_venue_note({
                "venue": "Ore Geology Reviews",
                "section": "discussion",
                "question": "How are paleoclimate proxies cited?",
                "finding": "Define formula and range on first mention.",
                "evidence": ["Synthetic_2026_OGR.pdf p8"],
            }, root=root)
            self.assertTrue(note["ok"])
            dash2 = atlas.dashboard(root)
            self.assertEqual(len(dash2["venue_notes"]), 1)

    def test_empty_store_returns_clean_empty_payload(self) -> None:
        with tempfile.TemporaryDirectory(prefix="spv-atlas-empty-") as tmp:
            dash = atlas.dashboard(Path(tmp))
            self.assertTrue(dash["ok"])
            self.assertEqual(dash["paper_count"], 0)
            self.assertEqual(dash["figure_count"], 0)


if __name__ == "__main__":
    unittest.main()
