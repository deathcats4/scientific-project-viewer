# -*- coding: utf-8 -*-
"""Zero-console Windows double-click entry for Scientific Project Viewer Desktop (A1).

    pyw desktop/launch.pyw                Open desktop workspace shell
    pyw desktop/launch.pyw "path/to/dir"  Open directly to a paper directory
"""

from __future__ import annotations

import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from desktop.app import main

if __name__ == "__main__":
    argv = ["--root", sys.argv[1]] if len(sys.argv) > 1 and sys.argv[1].strip() else []
    raise SystemExit(main(argv))
