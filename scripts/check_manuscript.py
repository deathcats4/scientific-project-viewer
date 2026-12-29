"""Run a caller-selected external lint tool and retain a read-only Viewer summary."""
import argparse
from pathlib import Path
import json
import subprocess
import sys

from research import fingerprint, save_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--lint", required=True, type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("draft", type=Path)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    draft = (root / args.draft).resolve(strict=True)
    lint = args.lint.resolve(strict=True)
    if not draft.is_relative_to(root) or not draft.is_file() or lint.is_relative_to(root):
        parser.error("Choose a draft within the project and a trusted lint script outside it.")
    digest = fingerprint(draft)
    command = [sys.executable, "-B", "-E", "-s", "-X", "utf8", str(lint), "--json"]
    if args.config:
        command.extend(["--config", str((root / args.config).resolve(strict=True))])
    result = subprocess.run(command + [str(draft)], cwd=lint.parent, capture_output=True, timeout=120)
    if not result.stdout:
        parser.error("No JSON report returned by the lint tool")
    report = json.loads(result.stdout)
    save_report(root, draft, report, digest)
    print(draft.name, "findings:", len(report["findings"]))
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
