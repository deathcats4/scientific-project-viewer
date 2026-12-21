# -*- coding: utf-8 -*-
"""py -m paper_viewer           打开工作台
   py -m paper_viewer DIR     直接打开某个项目目录
"""
import sys

from .ui import run

sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else None))
