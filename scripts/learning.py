"""Live-only feedback library. Project materials are always read-only."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile


def _profile(root: Path, name: str) -> str:
    p = root / name
    if p.is_file() and p.resolve().parent == root and p.stat().st_size <= 4_000_000:
        return p.read_text(encoding="utf-8-sig")
    return ""


def evidence(root: Path):
    sections, notes = [], []
    try:
        data = json.loads(_profile(root, ".manuscript_lint.baseline.json") or "{}")
        for title, section in data.get("sections", {}).items():
            sections.append(dict(
                name="全文" if title == "__all__" else title, extractor=section.get("extractor"),
                samples=[dict(name=Path(s["path"]).name, words=s.get("en_words"), chars=s.get("zh_chars"),
                              sentences=s.get("sentences"), share=s.get("share_percent"),
                              headings=s.get("matched_headings", []), reason=s.get("reason"))
                         for s in section.get("sources", []) + section.get("skipped_sources", [])]))
    except (ValueError, TypeError, KeyError, AttributeError):
        sections.append(dict(name="无法解析学习缓存，请检查文件", samples=[]))
    for name in ("LAYOUT-PROFILE.md", "VENUE-PROFILE.md"):
        for block in re.findall(r"<!-- LAYOUT-NOTES:START -->(.*?)<!-- LAYOUT-NOTES:END -->",
                                _profile(root, name), re.S):
            for line in block.splitlines():
                if line.startswith("|") and line.endswith("|"):
                    cells = [x.strip() for x in re.split(r"(?<!\\)\|", line[1:-1])]
                    if len(cells) == 5 and cells[0] not in ("对象", "Scope / object", "---"):
                        notes.append(cells)
    return dict(sections=sections, notes=notes)


class Library:
    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        self.project = hashlib.sha256(os.path.normcase(str(self.root)).encode()).hexdigest()[:24]
        self.folder = Path.home() / ".scientific-project-viewer" / "learning-v1" / "rules"

    def check(self):
        if self.folder.resolve().is_relative_to(self.root) or self.folder.is_symlink():
            raise ValueError("library must stay outside the project")

    @property
    def capture(self):
        return self.folder / (self.project + ".enabled")

    @property
    def adaptive(self):
        return self.folder / (self.project + ".adaptive")

    def set_adaptive(self, value):
        self.check()
        if not isinstance(value, bool) or self.adaptive.is_symlink():
            raise ValueError("invalid learning mode")
        if value:
            self.set_capture(True)
            self.adaptive.touch()
        else:
            self.adaptive.unlink(missing_ok=True)
        return {"capture": self.capture.is_file(), "adaptive": value}

    def set_capture(self, value):
        self.check()
        if not isinstance(value, bool) or self.capture.is_symlink():
            raise ValueError("invalid preference")
        if value:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.capture.touch()
        else:
            self.set_adaptive(False)
            self.capture.unlink(missing_ok=True)
        return {"capture": value}

    def cards(self):
        self.check()
        cards = []
        for path in self.folder.glob("*.json"):
            if path.is_symlink() or not re.fullmatch(r"[a-f0-9]{32}", path.stem):
                continue
            row = json.loads(path.read_text(encoding="utf8"))
            if row["project"] == self.project:
                cards.append(row)
            elif row["status"] == "personal":
                cards.append({k: row[k] for k in ("id", "revision", "rule", "context", "category", "updated", "status")}
                             | dict(external=True, source="其他项目已确认", history=[]))
        return sorted(cards, key=lambda r: r["updated"], reverse=True)

    def read(self):
        return dict(cards=self.cards(),
                    capture=self.capture.is_file(), adaptive=self.capture.is_file() and self.adaptive.is_file(),
                    **evidence(self.root))

    def save(self, body):
        self.check()
        key = body.get("id") or secrets.token_hex(16)
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("invalid id")
        path = self.folder / (key + ".json")
        if path.is_symlink():
            raise ValueError("invalid path")
        history = []
        if body.get("id"):
            previous = json.loads(path.read_text(encoding="utf8"))
            if previous["project"] != self.project:
                raise ValueError("edit in the source project")
            if previous["revision"] != body.get("revision"):
                raise FileExistsError("refresh first")
            history = previous.pop("history")
            history.append(previous)
        row = {}
        for k, n in (("rule", 1200), ("context", 500), ("source", 200), ("category", 24), ("status", 16)):
            value = body.get(k)
            if not isinstance(value, str) or not value.strip() or len(value) > n:
                raise ValueError("invalid " + k)
            row[k] = value.strip()
        if row["status"] not in ("candidate", "project", "personal", "retired", "learned", "observed"):
            raise ValueError("invalid status")
        if row["status"] == "observed" and row["category"] not in ("文风", "文字表达"):
            raise ValueError("style hints only")
        if row["status"] == "personal" and body.get("confirm") is not True:
            raise ValueError("confirm scope")
        if history:
            row["source"] = history[-1]["source"]
        row.update(id=key, project=self.project, revision=len(history)+1, history=history,
                   updated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
        self.folder.mkdir(parents=True, exist_ok=True)
        lock = path.with_suffix(".lock")
        lock.touch(exist_ok=False)
        try:
            if path.exists() and (not history or json.loads(path.read_text(encoding="utf8"))["revision"] != len(history)):
                raise FileExistsError("refresh first")
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=self.folder, delete=False) as tmp:
                json.dump(row, tmp, ensure_ascii=False)
            try:
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        finally:
            lock.unlink(missing_ok=True)
        return row
