"""Optional desktop workspace shell for Scientific Project Viewer (A1).

Wraps the existing read-only `scripts/scan_project.py --serve` workflow without
duplicating scanning, diffing, figure discovery, or comment inbox logic.
"""

from .manager import DesktopProjectManager, validate_loopback_url

__all__ = ["DesktopProjectManager", "validate_loopback_url"]
