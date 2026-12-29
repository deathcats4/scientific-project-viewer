"""Optional, local research records. Never execute code specified by a project."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re

from project_overview import _lines, _text, overview


def journal(root):
    entries = []
    for section, line, raw in _lines(root, "RESEARCH_LOG.md"):
        match = re.match(r"(\d{4}-\d\d-\d\d)[ ·:：—-]*(.*)", section)
        if not match or raw.startswith("<!--"):
            continue
        if not entries or entries[-1]["section"] != section:
            entries.append(dict(section=section, date=match[1], title=_text(match[2]) or match[1],
                                line=line, body=""))
        row = entries[-1]
        if len(row["body"]) < 6000:
            row["body"] += _text(raw.lstrip("- ")) + "\n"
    return sorted(entries, key=lambda r: (r["date"], r["line"]), reverse=True)[:200]


def profiles(root):
    groups, contract = [], []
    group = None
    part = ""
    for section, line, raw in _lines(root, "VENUE-PROFILE.md"):
        if raw.startswith("<!--"):
            continue
        if not re.search(r"分章节|Section.Specific|章节写作", section, re.I):
            if (raw.lstrip().startswith(("- ", "|")) and len(contract) < 16 and
                    re.search(r"提交|投稿|匿名|双盲|字数|投稿信|highlights|delivery|blinding|declaration|submission", raw, re.I)):
                contract.append(dict(line=line, body=_text(raw.lstrip(" -|"))[:1800]))
            continue
        header = re.match(r"### (?:Section[:：]\s*)?(.+)", raw)
        if header or not group:
            group = dict(title=_text(header[1]) if header else "全文", line=line,
                         rules=[], samples=[], metrics=[], pairs=[])
            groups.append(group)
            part = ""
        if header:
            continue
        if raw.startswith("#### "):
            part = raw[5:].lower()
            continue
        text = _text(raw.lstrip(" -"))
        if raw.startswith("|") and "function-paired" in part:
            if not raw.startswith(("| Shared function", "| ---")):
                group["pairs"].append(_text(raw.strip("|")))
        elif raw.startswith("|") and ("per-paper" in part or "pooled quantitative" in part):
            cells = [_text(x) for x in raw.strip("|").split("|")]
            if not re.match(r"^:?-+", cells[0]) and len(cells) > 1:
                if "per-paper" in part:
                    group["samples"].append(cells)
                else:
                    group["metrics"].append(cells)
        elif raw.lstrip().startswith("- "):
            if "qualitative" in part or "写作" in part:
                group["rules"].append(text)
            elif "function-paired" in part:
                group["pairs"].append(text)
            elif not part and ("参考样刊" in text or "文风观察" in text):
                part = "样刊" if "参考样刊" in text else "写作"
            elif "样刊" in part:
                if "文风观察" in text:
                    part = "写作"
                else:
                    group["pairs"].append(text)
            elif not part and not re.match(r"Section scope|Target |References used|Corpus scale|量化基线|.*\.(?:txt|pdf)\b", text, re.I):
                group["rules"].append(text)
    return groups[:40], contract


def outputs(root):
    path = root / "outputs" / "INDEX.md"
    try:
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 1048576:
            return []
        records = []
        for line, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            cells = [_text(s) for s in re.split(r"(?<!\\)\|", raw.strip("|"))]
            if len(cells) == 6 and re.fullmatch(r"O-\d+", cells[0]):
                records.append(dict(code=cells[0], title=cells[1], date=cells[3], status=cells[4], line=line))
        return records[::-1][:180]
    except (OSError, UnicodeError, RuntimeError):
        return []


MATERIALS = {
    "投稿信": r"cover[ _-]?letter|投稿信",
    "研究亮点": r"highlights?|研究亮点",
    "补充材料": r"supplement|supporting[ _-]?(?:info|material)|附表|补充材料",
    "声明": r"declaration|conflict|contribution|声明|作者贡献",
    "图文摘要": r"graphical[ _-]?abstract|图文摘要|^GA[_.-]",
}


def materials(root, manuscripts):
    found = {k: [] for k in MATERIALS}
    dirs = {root, *((root / m["curr_rel"]).parent for m in manuscripts)}
    for folder in sorted(dirs):
        try:
            if folder.resolve() != folder or not folder.is_relative_to(root):
                continue
            for path in folder.iterdir():
                category = next((k for k, v in MATERIALS.items() if re.search(v, path.name, re.I)), None)
                if not category or path.suffix.lower() not in (".md", ".docx", ".pdf", ".xlsx", ".txt", ".png", ".tif", ".jpg", ".tex"):
                    continue
                if path.resolve() != path or not path.is_file() or path.name.startswith(("~", ".")):
                    continue
                v = re.search(r"v(\d+)", path.name, re.I)
                found[category].append(dict(path=path.relative_to(root).as_posix(),
                                            version=int(v[1]) if v else None, time=path.stat().st_mtime))
        except (OSError, RuntimeError):
            continue
    return {k: sorted(v, key=lambda x: -x["time"])[:16] for k, v in found.items()}


def report_location(root, path):
    folder = Path.home() / ".scientific-project-viewer" / "checks-v1"
    if (folder.resolve() != folder or folder.is_relative_to(root) or
            path.resolve() != path or not path.is_relative_to(root) or not path.is_file()):
        raise ValueError("Invalid report location")
    key = hashlib.sha256(os.path.normcase(str(path)).encode()).hexdigest()
    return folder / (key + ".json")


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(131072), b""):
            digest.update(block)
    return digest.hexdigest()


def save_report(root, path, report, digest):
    """Import an explicit one-file manuscript_lint --json result outside the project."""
    target = report_location(root, path)
    metrics = report["metrics"]
    if (len(metrics) != 1 or Path(metrics[0]["path"]).resolve() != path
            or digest != fingerprint(path) or report["checks"]["mechanical"] != "completed"):
        raise ValueError("Report does not match the current file")
    result = dict(hash=digest, date=dt.date.today().isoformat(), checks=report["checks"],
                  metrics={k: metrics[0].get(k) for k in ("errors", "warnings", "abstract_words", "abstract_unit", "references_count")},
                  findings=[{k: r.get(k) for k in ("line", "kind", "detail", "severity")} for r in report["findings"][:120]])
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError("Invalid report file")
    target.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


def read_report(root, path):
    try:
        target = report_location(root, path)
        if target.resolve() != target or not target.is_file() or target.stat().st_size > 1048576:
            return None
        result = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(result, dict) and result.get("hash") == fingerprint(path):
            return result
    except (ValueError, RuntimeError, OSError):
        pass
    return None


def research(root, manuscripts):
    root = root.resolve()
    groups, contract = profiles(root)
    return dict(records=overview(root), journal=journal(root), profiles=groups, contract=contract,
                outputs=outputs(root), materials=materials(root, manuscripts),
                reports=[read_report(root, root / m["curr_rel"]) for m in manuscripts])
