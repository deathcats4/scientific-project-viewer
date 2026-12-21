# -*- coding: utf-8 -*-
"""PyInstaller entry point."""
import sys

from paper_viewer.ui import run

sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else None))
