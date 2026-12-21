import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent / "src"))
from paper_viewer.ui import run
sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else None))
