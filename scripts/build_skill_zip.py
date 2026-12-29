#!/usr/bin/env python3
"""Build a clean release ZIP for scientific-project-viewer using an explicit allowlist."""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ALLOWLIST_FILES = (
    "LICENSE",
    "SKILL.md",
    "LEDGER_SPEC.md",
    "README.md",
    "CLI_JSON.md",
    "WORD_DISCOVERY.md",
    "scripts/scan_project.py",
    "scripts/launcher.pyw",
    "scripts/read_comments.py",
    "scripts/tests/test_read_comments.py",
    "scripts/word_discovery.py",
    "scripts/measurement_changes.py",
    "scripts/paperdiff_omml.py",
    "scripts/PAPERDIFF_LICENSE.txt",
    "scripts/mathtype_ole.py",
    "scripts/live_server.py",
    "scripts/learning.py",
    "scripts/academic_bridge.py",
    "scripts/build_academic_plugins.py",
    "scripts/tests/test_academic_bridge.py",
    "scripts/project_overview.py",
    "scripts/research.py",
    "scripts/check_manuscript.py",
    "scripts/tests/test_research.py",
    "scripts/venue_format.py",
    "scripts/history_extractor.py",
    "scripts/rich_render.py",
    "scripts/build_skill_zip.py",
    "scripts/tests/test_scan_project.py",
    "scripts/tests/test_learning.py",
    "scripts/tests/test_project_overview.py",
    "scripts/tests/test_word_discovery.py",
    "scripts/tests/test_measurement_changes.py",
    "scripts/tests/test_mathtype_ole.py",
    "templates/workbench.html",
    "templates/learning.js",
    "templates/academic.js",
    "templates/agent_review.js",
    "templates/overview.js",
    "templates/research.js",
)


def build_zip(version: str, out_path: Path | None = None) -> Path:
    target = out_path or (ROOT / f"scientific-project-viewer_skill_v{version}.zip")
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in ALLOWLIST_FILES:
            src = ROOT / rel
            if not src.is_file():
                raise FileNotFoundError(f"Missing required release file: {rel}")
            zf.write(src, arcname=f"scientific-project-viewer/{rel}")
        # Include synthetic public demo fixture (strictly sanitized)
        fixture_root = ROOT / "fixtures" / "synthetic-paper"
        if fixture_root.is_dir():
            for f in sorted(fixture_root.rglob("*")):
                if f.is_file():
                    rel_f = f.relative_to(ROOT).as_posix()
                    zf.write(f, arcname=f"scientific-project-viewer/{rel_f}")
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Build allowlisted skill release ZIP.")
    parser.add_argument("--version", default="1.6.0", help="Release version tag (default: 1.6.0).")
    args = parser.parse_args()
    out = build_zip(args.version)
    print(str(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
