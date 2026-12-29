"""Read small, named project records for the local overview. Never edit them."""
from pathlib import Path
import re


def _lines(root, name):
    path = root / name
    try:
        if path.resolve() != path or not path.is_file():
            return
        with path.open("rb") as stream:
            data = stream.read(1048577)
        if len(data) > 1048576:
            return
        section = ""
        for index, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            if line.startswith("## "):
                section = re.sub(r"^##\s+(?:\d+[.、]\s*)?", "", line).strip()
            elif line.strip() and section and not re.search(r"历史|归档|archive", section, re.I):
                yield section, index, line.rstrip()
    except (OSError, UnicodeError, RuntimeError):
        return


def _text(value):
    value = value.replace("**", "").replace(chr(96), "").strip()
    return re.sub(r"[\w.+-]+@[\w.-]+\.\w+", "[邮箱已隐藏]", value)


def _record(name, section, index, raw):
    raw = re.sub(r"^\s*(?:[-*+]|\d+[.)、])\s+", "", raw)
    bold = re.match(r"^\*\*(.+?)\*\*", raw)
    body = _text(raw)
    title = _text(bold[1]) if bold else body
    date = re.search(r"\d{4}-\d\d-\d\d(?:\s*[–—至]\s*\d{4}-\d\d-\d\d)?", title)
    title = re.sub(r"（(?:\d{4}-\d\d-\d\d|对照基准)[^）]*）", "", title)
    return dict(file=name, section=section, line=index, body=body[:3000],
                title=title.rstrip("。：")[:400] or body[:200], date=date[0] if date else "")


def overview(root: Path):
    root = root.resolve()
    result = {key: [] for key in ("next", "recent", "focus", "decisions", "claims", "terms", "bounds")}
    priority, blocks, running, pending, handoff = [], [], [], [], []
    in_next = False
    group = None
    name = "TASK_MANAGER.md"
    for section, index, line in _lines(root, name):
        if not re.match(r"^\s*(?:[-*+]|\d+[.)、])\s+", line):
            continue
        row = _record(name, section, index, line)
        body = row["body"]
        if section.startswith("当前状态摘要") or section.startswith("下一步"):
            if not line[0].isspace():
                in_next = section.startswith("下一步") or body.startswith("下一步")
                group = None
            if in_next:
                if body.startswith("下一步"):
                    content = re.split(r"[：:]", body, maxsplit=1)
                    if len(content) < 2 or not content[1].strip():
                        continue
                    row["title"] = content[1].strip()
                priority.append(row)
            elif group and line[0].isspace():
                group["body"] = (group["body"] + "\n" + body)[:3000]
            elif (len(result["recent"]) < 4 and not line[0].isspace()
                  and not body.startswith(("目标期刊", "截止"))
                  and (row["date"] or re.search(r"\bv\d+", row["title"], re.I))):
                if not row["date"] and not re.match(r"v\d+", row["title"], re.I):
                    stamp = re.search(r"\d{4}-\d\d-\d\d", section)
                    row["date"] = stamp[0] if stamp else ""
                result["recent"].append(row)
                if body.endswith("："):
                    group = row
        elif section == "阻塞项" and not re.match(r"^(?:无|暂无|目前无|没有|已解决|none\b)", body, re.I):
            blocks.append(row)
        elif section == "当前任务" and re.search(r"[：:]\s*进行中", body):
            running.append(row)

    name = "PROJECT_CONTEXT.md"
    for section, index, line in _lines(root, name):
        if not line.startswith(("- ", "* ")):
            continue
        row = _record(name, section, index, line)
        if section == "范围与目标":
            result["focus"].append(row)
        elif section == "作者已确认口径":
            if not re.search(r"未确认|尚未|待.{0,5}确认|待作者|待定|provisional|pending", row["body"], re.I):
                result["decisions"].append(row)
        elif section == "待确认事项" and re.match(r"^[-*] \[[ xX]\]", line):
            row["title"] = row["title"][3:].strip()
            if "[ ]" in line[:6]:
                pending.append(row)
            elif re.match(r"^(?:作者(?:确认|明确|决定)|确认.{1,10}边界|锁定目标期刊)", row["title"]):
                result["decisions"].append(row)

    name = "MANUSCRIPT-CONTEXT.md"
    accepted = []
    for section, index, line in _lines(root, name):
        row = _record(name, section, index, line)
        if section in ("术语表", "论断状态") and line.startswith("|"):
            cells = [_text(cell) for cell in re.split(r"(?<!\\)\|", line.strip("|"))]
            if section == "术语表" and len(cells) == 4 and cells[0] != "术语" and not re.match(r"^:?-+", cells[0]):
                row.update(code=cells[0], title=cells[1], evidence=cells[2], status=cells[3])
                result["terms"].append(row)
            if section == "论断状态" and len(cells) == 5 and re.fullmatch(r"C-\d+", cells[0], re.I):
                row.update(code=cells[0], title=cells[1], evidence=cells[2], status=cells[3], note=cells[4])
                result["claims"].append(row)
        elif section.lower() == "claim boundaries" and line.lstrip().startswith("- "):
            if row["body"].startswith("[accepted]"):
                row["title"] = row["body"][10:].strip()
                accepted.append(row)
            else:
                result["bounds"].append(row)
    result["decisions"] = accepted + result["decisions"]

    name = "MANUSCRIPT-SESSION-HANDOFF.md"
    for section, index, line in _lines(root, name):
        if section.startswith("Open decisions") and re.match(r"^(?:-|\d+\.) ", line):
            if not re.search(r"manuscript_v\d+", line, re.I):
                handoff.append(_record(name, section, index, line))
    result["next"] = (priority + blocks) or running or handoff or pending
    return {key: rows[:100] for key, rows in result.items()}
