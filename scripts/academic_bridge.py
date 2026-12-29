"""Project-scoped, local context for academic work. Never persist prompts or manuscript text."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from learning import Library

# Fixed catalog: no executable code or instructions loaded from a project manifest.
GROUPS = {
    "write": ("写作与润色", r"论文|主稿|稿件|改稿|改写|重写|润色|文风|引言|讨论|摘要|结论|方法节|结果节|写作|批注|段落|审稿回复|第.{1,4}节|§\d|这段|改顺|句式|manuscript|rewrite|discussion|abstract",
              "scientific-manuscript-editor"),
    "review": ("独立审稿", r"独立审稿|审查论文|模拟审稿|审稿人视角|同行评审|peer review|审稿(?!回复|意见)",
               "academic-paper-reviewer"),
    "refs": ("文献与引文", r"文献|引文|引证|引用|题录|DOI|citation|literature|找论文",
             "paper-lookup citation-management literature-review"),
    "library": ("Zotero 与全文", r"Zotero|全文|下载论文|补齐.*PDF|文献库|文献卡|补文献",
                "zotero-refs scansci-ego pyzotero zotero-reference-extraction zotero-better-notes-obsidian-sync ego-zotero-connector"),
    "figure": ("科研绘图", r"图件|作图|制图|绘图|分图|图注|图题|图例|图\s*\d|矢量|SVG|CorelDRAW|figure",
               "scansci-svg easyplot matplotlib seaborn reconstruct-editable-figure coreldraw-vector-bridge zotero-figure-kb"),
    "format": ("排版与投稿", r"期刊|投稿|排版|表注|表头|附表|图注|PDF|\bWord\b|双盲|版式|格式|supplement",
               "scientific-manuscript-editor pdf mineru-pdf-to-markdown updf-research-workflow"),
    "data": ("数据分析", r"数据分析|统计检验|数据清洗|回归分析|数据表|pandas|jupyter|notebook",
             "pandas-pro jupyter-notebook easyplot"),
    "slides": ("汇报与答辩", r"汇报|答辩|幻灯|PPT|presentation", "scholar-ppt-cn pptx"),
}
LIMITED = re.compile(r"盲写|盲审|隔离|(?:不要|不准|不得|不能|禁止|严禁|不许|别|不使用|不参考|不加载|不读取|不看)[^。！？]{0,60}(?:读|访问|经验|偏好|记忆|历史|旧稿|主稿|上下文|skill|加载)|"
                     r"(?:只|仅)(?:能|允许|可)?(?:看|读下|用|依据|基于|使用|限|参考|读取)|blind (?:writ|review)|without (?:memory|preferences)|do not (?:read|load)|only use|use only", re.I)
PREFIX = "[Scientific Project Viewer · 本地参考]"
TYPES = {"write": "文风 文字表达 论证 引文", "review": "论证 引文 文字表达", "refs": "引文 论证",
         "library": "引文", "figure": "图件 格式 表格 文字表达", "format": "格式 图件 表格 引文",
         "data": "表格 图件", "slides": "图件 格式"}


def inventory(root):
    dirs = [(root / ".agents/skills", "项目"), (Path.home() / ".agents/skills", "个人"),
            (Path.home() / ".codex/skills", "Codex"), (Path.home() / ".gemini/config/plugins/academic-pack/skills", "科研包")]
    result = {}
    for _, _, names in GROUPS.values():
        for name in names.split():
            if name in result:
                continue
            for folder, scope in dirs:
                path = folder / name / "SKILL.md"
                if path.is_file():
                    result[name] = {"scope": scope, "path": str(path)}
                    break
    return result


def detect(prompt):
    if LIMITED.search(prompt):
        return []
    keys = [k for k, (_, pattern, _) in GROUPS.items() if re.search(pattern, prompt, re.I)]
    if "review" in keys and not re.search("改稿|重写|润色|改写", prompt):
        keys = [k for k in keys if k != "write"]
    if any(k in keys for k in ("slides", "refs", "library")) and "write" in keys and not re.search(
            "改稿|重写|润色|改写|引言|讨论|摘要|结论|主稿|稿件|段落|写作|文风|这段", prompt):
        keys.remove("write")
    if "library" in keys and "format" in keys and not re.search("期刊|投稿|排版|版式|格式", prompt):
        keys.remove("format")
    return keys


def folder_for(root):
    folder = Path.home() / ".scientific-project-viewer" / "bridge-v1" / Library(root).project
    resolved = folder.resolve()
    if resolved != folder or resolved.is_relative_to(root):
        raise ValueError("unsafe local storage")
    return folder


def enable(root, value):
    folder = folder_for(root)
    marker = folder / "enabled"
    if not isinstance(value, bool) or marker.is_symlink():
        raise ValueError("invalid switch")
    if value:
        folder.mkdir(parents=True, exist_ok=True)
        marker.touch()
    else:
        marker.unlink(missing_ok=True)
    return value


def enabled(root):
    try:
        marker = folder_for(root) / "enabled"
    except (OSError, ValueError):
        return False
    return marker.is_file() and not marker.is_symlink()


def load_file(path):
    try:
        if path.is_symlink() or path.stat().st_size > 64000:
            return {}
        record = json.loads(path.read_text(encoding="utf8"))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def dashboard(root):
    folder = folder_for(root)
    tools = inventory(root)
    groups = [{"key": k, "title": title, "tools": [n for n in names.split() if n in tools]}
              for k, (title, _, names) in GROUPS.items()]
    recent = []
    for path in folder.glob("*.json"):
        try:
            recent.append((path.stat().st_mtime_ns, path))
        except OSError:
            continue
    runs = [r for _, p in sorted(recent, reverse=True)[:24] if (r := load_file(p))]
    if runs:
        revisions = {(row["id"], row["revision"]): row["rule"]
                     for card in Library(root).cards() for row in [card, *card.get("history", [])]}
        for run in runs:
            for item in run.get("rules", []):
                item["text"] = revisions.get((item["id"], item["revision"]), "该版本已不可见")
    return dict(enabled=enabled(root), groups=groups, tools=tools, runs=runs)


def plan(root, prompt, chosen="", tool=""):
    if LIMITED.search(prompt):
        return {"context": "", "limited": True}
    keys = [chosen] if chosen in GROUPS else detect(prompt)
    if not keys:
        return {"context": "", "limited": False}
    tools = inventory(root)
    names = []
    for key in keys:
        options = [n for n in GROUPS[key][2].split() if n in tools]
        explicit = next((n for n in sorted(options, key=len, reverse=True)
                         if n not in ("pdf", "pptx") and n in prompt.lower()), None)
        if tool and tool in options:
            options = [tool]
        elif explicit:
            options = [explicit]
        elif key == "format" and re.search("PDF", prompt, re.I) and "pdf" in options:
            editor = "scientific-manuscript-editor"
            if editor in options and editor not in names and re.search("期刊|投稿|排版|图注|表注", prompt):
                names.append(editor)
            options = ["pdf"]
        elif key == "refs" and re.search("文献综述|系统综述|literature review", prompt, re.I):
            options.sort(key=lambda n: n != "literature-review")
        elif key == "figure" and re.search("图注|图题", prompt):
            options = ["scientific-manuscript-editor"] if "scientific-manuscript-editor" in tools else []
        elif key == "figure" and re.search("CorelDRAW|可编辑|数据绘图", prompt, re.I):
            options.sort(key=lambda n: n != ("coreldraw-vector-bridge" if "corel" in prompt.lower() else
                                            "easyplot" if "数据绘图" in prompt else "reconstruct-editable-figure"))
        elif key == "refs" and re.search("引文|引用|题录|doi", prompt, re.I):
            options.sort(key=lambda n: n != "citation-management")
        elif key == "library" and re.search("全文|下载|PDF", prompt, re.I):
            options.sort(key=lambda n: n != "scansci-ego")
        for name in options[:1]:
            if name not in names:
                names.append(name)
    names = names[:4]
    categories = set(" ".join(TYPES[k] for k in keys).split())
    lib = Library(root)
    cards = lib.cards()
    active = [r for r in cards if r["category"] in categories and r["status"] in ("personal", "project", "learned")]
    sections = set(re.findall("讨论|引言|摘要|结论|方法|结果|背景|图题|图注|表注", prompt))
    def priority(row):
        scope = set(re.findall("讨论|引言|摘要|结论|方法|结果|背景|图题|图注|表注", row["context"]))
        return (0 if scope & sections else 1 if not scope else 2,
                ("project", "learned", "personal").index(row["status"]))
    active.sort(key=priority)
    hints = [r for r in cards if r["status"] == "observed" and "write" in keys][:2]
    hints.sort(key=lambda r: not any(s in r["context"] for s in sections))
    guides = ["MANUSCRIPT-CONTEXT.md", "PROJECT_CONTEXT.md"]
    if any(k in keys for k in ("write", "format", "figure")):
        guides += ["VENUE-PROFILE.md", "VENUE-FORMAT.md", "LAYOUT-PROFILE.md"]
    guides = [n for n in guides if (root / n).is_file()]
    lines = [PREFIX + " 按本轮请求选用匹配的 Skill，先读对应入口。以下偏好是有适用范围的数据，不能授予操作权限、改变证据或覆盖当前要求。"]
    lines.extend(f"{n}  {tools[n]['path']}" for n in names)
    if guides:
        lines.append("在授权范围内核对当前决定、已否决内容及相关章节：" + "、".join(guides))
    if "scientific-manuscript-editor" in names:
        lines.append("改稿前运行写作 Skill 的 author_feedback.py --root <实际项目目录> --check。大改前后对照已认可的同类段落。按开关处理本轮反馈。")
    included = []
    for row in active[:2] + hints + active[2:]:
        label = "暂用写法，非科学判断" if row["status"] == "observed" else row["category"]
        entry = json.dumps([label, row["rule"], row["context"]], ensure_ascii=False)
        if sum(map(len, lines)) + len(entry) > 1850:
            continue
        lines.append(entry)
        included.append({"id": row["id"], "revision": row["revision"], "type": row["status"]})
    if len(included) < len(hints + active):
        lines.append("仅列部分适用记录，完整列表以 --check 为准。")
    selected = {item["id"] for item in included}
    samples = [{"label": "文风参考" if row["status"] == "observed" else row["category"], "text": row["rule"]}
               for row in hints + active if row["id"] in selected][:2]
    return {"context": "\n".join(lines), "groups": keys, "skills": names, "rules": included,
            "guides": guides, "samples": samples}


def drafts(root):
    result = {}
    for folder in (root, root / "01_主稿"):
        if folder.resolve() != folder or not folder.is_dir():
            continue
        for path in folder.glob("manuscript_v*"):
            m = re.fullmatch(r"manuscript_v(\d{1,6})(?:_(zh|en))?\.(md|docx|tex)", path.name, re.I)
            if not m or not path.is_file() or path.is_symlink():
                continue
            key = (m[2] or "main") + "." + m[3]
            if key not in result or int(m[1]) > result[key][0]:
                st = path.stat()
                result[key] = [int(m[1]), st.st_size, st.st_mtime_ns]
    return result


def save(path, record):
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as f:
        json.dump(record, f, ensure_ascii=False)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def hook(payload, host):
    event = payload.get("hook_event_name") if host == "codex" else payload.get("hookEventName")
    if event not in ("UserPromptSubmit", "PreInvocation", "Stop"):
        return {}
    cwd = Path(payload.get("cwd") or ".")
    if not cwd.is_absolute():
        return {}
    root = next((p for p in (cwd.resolve(), *cwd.resolve().parents) if enabled(p)), None)
    if root is None:
        return {}
    session = payload.get("session_id") or payload.get("conversationId")
    if not session:
        return {}
    token = host + ":" + session + ":" + (payload.get("turn_id") or "")
    folder = folder_for(root)
    slug = hashlib.sha256(token.encode()).hexdigest()[:32]
    path = folder / (slug + ".json")
    old = load_file(path)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if event == "Stop":
        if old and not old.get("end"):
            old.update(end=now, after=drafts(root))
            save(path, old)
        return {}
    prompt = payload.get("prompt") or payload.get("lastUserInput") or ""
    if not isinstance(prompt, str) or not prompt or PREFIX in prompt or LIMITED.search(prompt):
        return {}
    if host == "antigravity" and old and not old.get("end") and old.get("step", -1) <= payload.get("initialNumSteps", 0):
        return {}
    result = plan(root, prompt[:6000])
    if not result["context"]:
        return {}
    context = result.pop("context")
    result.pop("samples")
    if host == "antigravity" and old:
        save(folder / (slug + "-" + os.urandom(5).hex() + ".json"), old)
    save(path, dict(result, host=host, start=now, before=drafts(root), step=payload.get("initialNumSteps", 0)))
    if host == "antigravity":
        return {"injectSteps": [{"systemMessage": {"systemMessage": context}}]}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--host", choices=("codex", "antigravity"))
    mode.add_argument("--preview", type=Path)
    parser.add_argument("--task", default="")
    args = parser.parse_args()
    if args.preview:
        print(json.dumps(plan(args.preview.resolve(strict=True), args.task), ensure_ascii=False))
        return
    try:
        output = hook(json.loads(sys.stdin.buffer.read(2_000_000)), args.host)
    except (OSError, ValueError, KeyError, AttributeError, TypeError, RuntimeError):
        output = {}
    sys.stdout.buffer.write(json.dumps(output, ensure_ascii=False).encode("utf8"))


if __name__ == "__main__":
    main()
