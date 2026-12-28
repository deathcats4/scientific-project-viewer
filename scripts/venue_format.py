"""Read a verified venue checklist. Rendering pages is an optional, explicit CLI step."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
from urllib.parse import urlsplit

START = "<!-- VENUE-FORMAT:START -->"
END = "<!-- VENUE-FORMAT:END -->"
STATES = ("有差异", "待核对", "已核对", "按条件")
ROLES = {"指南": "guide", "成品": "proof", "主稿": "draft", "排版稿": "word"}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def checked_file(root, name, role, expected):
    try:
        path = (root / name).resolve(strict=True)
        extensions = {"draft": (".md", ".tex", ".docx", ".qmd", ".txt"), "word": (".docx",)}
        if (Path(name).is_absolute() or ":" in name or ".." in Path(name).parts
                or not path.is_relative_to(root) or not path.is_file()
                or path.suffix.lower() not in extensions.get(role, (".pdf",))
                or path.stat().st_size > 256 * 1024 * 1024):
            return False
        return digest(path) == expected
    except (OSError, RuntimeError, ValueError):
        return False


def reference(ref):
    """Return display label, optional external link and optional PDF locator."""
    first, _, detail = ref.partition("·")
    first = first.strip()
    if re.fullmatch(r"[0-9][0-9,@\- ]*", first) and not re.fullmatch(r"\d{4}-\d\d-\d\d", first):
        return re.sub(r"@[0-9]+-[0-9]+", "", ref), "", ref
    if ref == "-":
        return "出处待核", "", "-"
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\s)", first):
        try:
            url = urlsplit(first)
            if (url.scheme in ("https", "http") and url.hostname and url.username is None
                    and url.port != 0 and not re.search(r'[\s\\<>"\x00-\x1f]', first)):
                label = " · ".join(filter(None, (url.hostname, detail.strip())))
                return label, first, "-"
        except ValueError:
            pass
        return "网页链接待核", "", "-"
    if first.startswith((".", "/", "\\")):
        raise ValueError("invalid locator")
    return ref, "", "-"


def parse(root, text, *, guide_only=False):
    if START not in text and END not in text:
        return None
    if text.count(START) != 1 or text.count(END) != 1 or text.index(END) < text.index(START):
        raise ValueError("block")
    block = text.split(START)[1].split(END)[0]
    fields = {}
    rows = []
    docs = {}
    group = "格式要求"
    has_comparison = False
    for line in block.splitlines():
        line = line.strip()
        if line.startswith("### "):
            group = line[4:].strip()
        elif line.startswith("- "):
            key, value = line[2:].split("：", 1)
            if key in ROLES:
                role = ROLES[key]
                if guide_only and role != "guide":
                    continue
                name, sha = value.strip().rsplit(" ", 1)
                if role in docs or not re.fullmatch("[a-f0-9]{64}", sha):
                    raise ValueError("digest")
                docs[role] = dict(name=name, sha=sha, ok=checked_file(root, name, role, sha))
            elif key in ("期刊", "版本", "范围", "核对稿"):
                fields[key] = value.strip()
        elif line.startswith("|"):
            cells = [x.strip().replace(r"\|", "|") for x in re.split(r"(?<!\\)\|", line[1:-1])]
            if cells[0] in ("核对项", "项目", "---"):
                continue
            if len(cells) == 7:
                has_comparison = True
            if guide_only or len(cells) == 3:
                item, ref, rule = cells[:3]
                action, result, status, page = "", "", "", "-"
            else:
                item, ref, rule, action, result, status, page = cells
                if status not in STATES:
                    raise ValueError("status")
            if not line.endswith("|") or not all(cells[:3] if guide_only else cells):
                raise ValueError("row")
            pages = []
            bands = {}
            ref, url, locator = reference(ref)
            for field in (locator, page):
                nums = [] if field == "-" else [n.strip() for n in field.split("·")[0].split(",")]
                ids = []
                for number in nums:
                    match = re.fullmatch(r"([1-9][0-9]{0,3})(?:@([0-9]{1,2})-([0-9]{1,3}))?", number)
                    if not match:
                        raise ValueError("page")
                    n, top, bottom = match.groups()
                    if top is not None:
                        if not int(top) < int(bottom) <= 100:
                            raise ValueError("band")
                        bands[("proof" if pages else "guide") + n] = [int(top), int(bottom)]
                    ids.append(int(n))
                pages.append(ids)
            rows.append(dict(group=group, item=item, ref=ref, url=url, bands=bands, rule=rule, action=action, result=result,
                             status=status, guide=pages[0], proof=pages[1]))
        elif line:
            raise ValueError("line")
    if not rows or not all(fields.get(key) for key in ("期刊", "版本", "范围")):
        raise ValueError("missing")
    required = {"draft", "proof"} if has_comparison and not guide_only else set()
    if any(row["guide"] for row in rows):
        required.add("guide")
    warnings = [key + "缺失或内容有变化" for key, role in ROLES.items()
                if (role in docs or role in required)
                and not docs.get(role, {}).get("ok")]
    return dict(title=fields["期刊"], version=fields["版本"], scope=fields["范围"],
                edition="" if guide_only else fields.get("核对稿", "未注明版本"),
                comparison=has_comparison, files=docs, rows=rows, warnings=warnings)


def read_venue(root, *, guide_only=False):
    try:
        profile = root / "VENUE-FORMAT.md"
        if not profile.is_file() or profile.resolve().parent != root:
            return None
        if profile.stat().st_size > 4_000_000:
            raise ValueError("size")
        data = parse(root, profile.read_text(encoding="utf-8-sig"), guide_only=guide_only)
        if not data:
            raise ValueError("missing block")
        return data
    except (ValueError, OSError, RuntimeError):
        return {"error": "期刊格式记录不完整，请检查 VENUE-FORMAT.md 的标记、表格、页码和文件指纹。", "rows": []}


def cache_dir(root, sha):
    home = Path.home().resolve()
    base = home / ".scientific-project-viewer" / "venue-pages" / sha
    if base.resolve() != base or base.is_relative_to(root):
        raise ValueError("invalid page cache")
    return base


def preview(root, tail):
    match = re.fullmatch(r"(guide|proof)/([a-f0-9]{64})/([1-9][0-9]{0,3})", tail)
    if not match:
        return None
    role, sha, page = match.groups()
    venue = read_venue(root, guide_only=role == "guide") or {}
    doc = venue.get("files", {}).get(role, {})
    if (not doc.get("ok") or doc["sha"] != sha
            or not any(int(page) in row[role] for row in venue["rows"])):
        return None
    try:
        path = cache_dir(root, sha) / (page + ".jpg")
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= 8_000_000:
            data = path.read_bytes()
            if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
                return data
    except (OSError, RuntimeError, ValueError):
        pass
    return None


if __name__ == "__main__":
    import argparse
    import subprocess
    import tempfile

    parser = argparse.ArgumentParser(description="Cache the selected PDF pages outside a trusted project with pdftoppm")
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    venue = read_venue(root)
    if not venue or venue.get("error"):
        parser.error("check the format record first")
    if not any(r["guide"] or r["proof"] for r in venue["rows"]):
        print("No PDF pages to cache.")
    for role in ("guide", "proof"):
        pages = sorted({n for row in venue["rows"] for n in row[role]})
        if not pages:
            continue
        if not venue["files"].get(role, {}).get("ok"):
            parser.error(f"check {role} PDF and file fingerprint first")
        doc = venue["files"][role]
        dest = cache_dir(root, doc["sha"])
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest) as td:
            for page in pages:
                stem = Path(td) / str(page)
                subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
                                "-scale-to", "2100", "-jpeg", "-jpegopt", "quality=90",
                                str(root / doc["name"]), str(stem)], check=True)
                stem.with_suffix(".jpg").replace(dest / (str(page) + ".jpg"))
        print(role, pages)
