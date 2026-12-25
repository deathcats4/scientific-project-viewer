"""Infer review candidates from bounded Word body samples, without a revision log."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import heapq
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any
import xml.etree.ElementTree as ET
import zipfile
import zlib

if TYPE_CHECKING:
    from scan_project import FileEntry


_AUXILIARY = re.compile(
    r"zotero|(?:^|/)(?:references?|literature|extracts?|文献|参考文献)/|"
    r"(?:^|/)[^/]*(?:重构路线|修订记录|核对记录|文献摘录|检测报告|送样单|审稿邮件|"
    r"鉴定报告|逐条回复|回复信|审稿意见回复|cover[ _-]?letter|response[ _-]?to[ _-]?reviewers|rebuttal|"
    r"supplement(?:ary)?[ _-]?(?:material|information|table))[^/]*$|(?:^|/)table[ _-]?[A-Z0-9]+[._-]",
    re.I,
)
_STRUCTURE = re.compile(
    r"^(?:#+\s*)?(?:\d+[.、 ]*\s*)?(摘\s*要|引言|绪论|结论|关键词|参考文献|"
    r"abstract|introduction|methods|results|discussion|conclusions?|references?|keywords)\s*(?:[:：]|$)",
    re.I | re.M,
)
_DATE = re.compile(r"(?<!\d)(20\d\d)(?:[._年-](\d{1,2})[._月-](\d{1,2})|(\d\d)(\d\d))(?!\d)")


def is_auxiliary(rel: str) -> bool:
    return bool(_AUXILIARY.search(rel))


def _filename_date(stem: str) -> str:
    for match in _DATE.finditer(stem):
        y, m, d, mm, dd = match.groups()
        try:
            return datetime(int(y), int(m or mm), int(d or dd)).date().isoformat()
        except ValueError:
            continue
    return ""


def _modified(path: Path) -> float | None:
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("docProps/core.xml")
            if info.file_size > 65536:
                return None
            xml = z.read(info)
        if b"<!" in xml:
            return None
        raw = ET.fromstring(xml).findtext("{http://purl.org/dc/terms/}modified")
        if raw:
            t = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            if 0 < t <= datetime.now().timestamp() + 86400:
                return t
    except (KeyError, zipfile.BadZipFile, ValueError, OSError, RuntimeError, OverflowError, ET.ParseError):
        pass
    return None


def _fingerprint(prose: str) -> set[int]:
    # Content-based sampling survives edits near the start of a paragraph.
    # CRC is only for retrieving similar passages. Never deduplicate with it.
    text = re.sub(r"[\W_]+", "", prose[:80000].casefold())
    grams = set()
    for i in range(len(text) - 11):
        value = zlib.crc32(text[i:i + 12].encode())
        if value % 8 == 0:
            grams.add(value)
    return set(sorted(grams)[:2048])


@dataclass
class _Document:
    entry: FileEntry
    sha: str
    body_hash: str
    grams: set[int]
    title: str
    score: float
    modified: float | None
    aliases: list[str] = field(default_factory=list)
    date: str = ""
    source: str = ""
    order: tuple = ()

    def set_order(self, reused: bool) -> None:
        # Copied files may have new filesystem times. Batch exports may inherit
        # one core.xml timestamp across many *different* Word packages.
        e = self.entry
        day = _filename_date(e.stem)
        stamp = self.modified if self.modified and not reused else e.mtime
        self.source = "文件名日期" if day else ("Word 属性" if self.modified and not reused else "文件时间")
        self.date = day or datetime.fromtimestamp(stamp).date().isoformat()
        self.order = (self.date, stamp, e.version or 0, e.mtime, e.rel_path)


def _similarity(a: _Document, b: _Document, common: int) -> float:
    if a.entry.lang != b.entry.lang:
        return 0
    if a.body_hash == b.body_hash:
        return 1
    # Compare against the shorter draft so an unfinished early draft can match.
    small, large = sorted((len(a.grams), len(b.grams)))
    coverage = common / max(1, small)
    title_match = len(a.title) >= 10 and a.title == b.title
    named = (a.entry.version is not None and b.entry.version is not None
             and Path(a.entry.family_key).name == Path(b.entry.family_key).name)
    if named and common and coverage >= .4:
        return coverage
    if common < 16 or (small < large * .18 and not title_match):
        return 0
    if coverage >= (.32 if title_match else .48):
        return coverage
    return 0


class WordIndex:
    """Build a sparse overlap graph once. A link is evidence, never a parent claim."""

    def __init__(self) -> None:
        self.docs: dict[str, _Document] = {}
        self.groups: list[list[str]] = []
        self.edges: dict[str, dict[str, float]] = defaultdict(dict)
        self.counts = Counter()
        self.unreadable: list[str] = []
        self.unreadable_details: list[dict[str, Any]] = []
        self.short_candidates: list[tuple[FileEntry, str, float]] = []
        self.selected: dict[str, dict[str, Any]] = {}

    def add_unreadable(
        self,
        rel: str,
        code: str = "corrupt_or_invalid_docx",
        reason: str = "正文 XML 不可读或文件损坏",
        next_step: str = "请用 Word 打开确认并重新另存为 .docx 后重扫",
        size_bytes: int | None = None,
        limit_bytes: int | None = None,
    ) -> None:
        if rel not in self.unreadable:
            self.unreadable.append(rel)
            detail: dict[str, Any] = {
                "rel": rel,
                "code": code,
                "reason": reason,
                "next_step": next_step,
            }
            if size_bytes is not None:
                detail["size_bytes"] = size_bytes
            if limit_bytes is not None:
                detail["limit_bytes"] = limit_bytes
            self.unreadable_details.append(detail)

    def add(self, e: FileEntry, text: str, score: float, pinned: bool) -> None:
        body = re.split(r"(?im)^(?:#+\s*)?(?:参考文献|references?)\s*[:：]?\s*$", text, 1)[0]
        lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.startswith("|")]
        title = re.sub(r"\W+", "", lines[0].casefold()) if lines else ""
        prose = "\n".join(ln for ln in lines if len(ln) >= 32 and not ln.startswith("#"))
        structure = len({m[1].lower() for m in _STRUCTURE.finditer(text)})
        if not pinned and lines and (
            re.match(r"^(?:尊敬的|Dear\s+)(?:.*编辑|.*审稿|editor|reviewer)", lines[0], re.I)
            or (structure < 2 and re.match(r"^(?:表|table)\s*[sS]?\d+", lines[0], re.I))
        ):
            self.counts["excluded_role"] += 1
            return
        if not pinned and (len(prose) < 240 or (not structure and score < 25 and len(prose) < 1200)):
            self.counts["insufficient_prose"] += 1
            if len(body.strip()) >= 12 and score > -500:
                self.short_candidates.append((e, text, score))
            return
        digest = hashlib.sha256()
        try:
            with e.abs_path.open("rb") as f:
                for block in iter(lambda: f.read(262144), b""):
                    digest.update(block)
        except OSError:
            self.add_unreadable(
                e.rel_path,
                code="io_error",
                reason="文件无法读取（权限不足或被占用）",
                next_step="请关闭占用该文件的程序或检查权限后重新扫描",
                size_bytes=e.size,
            )
            return
        # Name and version are hints. A long structured paper can have neither.
        quality = min(score, 85) + min(4, structure) * 12
        if structure >= 2 and len(prose) >= 800:
            quality = max(quality, 45 + min(4, structure) * 10)
        if (not structure and len(lines) < 3) or score <= -900:
            quality = min(quality, 20)
        self.docs[e.rel_path] = _Document(e, digest.hexdigest(), hashlib.sha256(text.encode()).hexdigest(),
                                          _fingerprint(prose), title, quality, _modified(e.abs_path))

    def group(self, pins: list[str], min_score: float | None = 25.0) -> list[tuple[float, FileEntry]]:
        unique: dict[str, _Document] = {}

        def preference(rel: str) -> tuple:
            doc = self.docs[rel]
            return (pins.index(rel) if rel in pins else len(pins), doc.entry.name.startswith("_"),
                    doc.score < 25, int(doc.entry.mtime // 60), rel.count("/"), len(rel), rel)

        for rel in sorted(self.docs, key=preference):
            doc = self.docs[rel]
            if doc.sha in unique:
                unique[doc.sha].aliases.append(rel)
            else:
                unique[doc.sha] = doc
        self.counts["duplicate_files"] = len(self.docs) - len(unique)
        reused = Counter(d.modified for d in unique.values() if d.modified)
        first: set[float] = set()
        postings: dict[int, list[str]] = defaultdict(list)
        identical: dict[str, str] = {}
        for doc in sorted(unique.values(), key=lambda d: (d.entry.mtime, d.entry.rel_path)):
            rel = doc.entry.rel_path
            doc.set_order(bool(doc.modified and reused[doc.modified] > 1 and doc.modified in first))
            if doc.modified:
                first.add(doc.modified)
            hits: Counter[str] = Counter()
            for gram in doc.grams:
                hits.update(postings[gram])
                postings[gram].append(rel)
            if doc.body_hash in identical:
                hits[identical[doc.body_hash]] += 0
            identical[doc.body_hash] = rel
            for other, count in hits.items():
                sim = _similarity(doc, self.docs[other], count)
                if sim:
                    self.edges[rel][other] = self.edges[other][rel] = sim

        remaining = {d.entry.rel_path for d in unique.values()}
        candidates = []
        while remaining:
            stack = [remaining.pop()]
            members = []
            while stack:
                rel = stack.pop()
                members.append(rel)
                for neighbor in self.edges[rel]:
                    if neighbor in remaining:
                        stack.append(neighbor)
                        remaining.remove(neighbor)
            members.sort(key=lambda r: self.docs[r].order, reverse=True)
            self.groups.append(members)
            eligible = [self.docs[r] for r in members if min_score is None or self.docs[r].score >= min_score]
            if eligible:
                best = max(d.score for d in eligible) + min(36, (len(members) - 1) * 9)
                candidates.append((best, eligible[0].entry))
        self.groups.sort(key=lambda g: (-len(g), g[0]))
        return candidates

    def unpaired(self, active: dict[str, FileEntry]) -> str | None:
        """A singleton in an unrelated subproject is weak evidence of a translation."""
        if len(active) != 2 or not self.groups or len(self.groups[0]) < 3:
            return None
        group = self.groups[0]
        for lang, e in active.items():
            if e.rel_path in group or e.ext != ".docx":
                continue
            if not any(a.rel_path in group for a in active.values()):
                continue
            if not any(g == [e.rel_path] for g in self.groups):
                continue
            folder = Path(e.rel_path).parent
            if folder != Path(".") and not any(Path(r).is_relative_to(folder) for r in group):
                return lang
        return None

    def versions(self, lang: str, curr: FileEntry, origin: str) -> list[FileEntry]:
        start = curr.rel_path
        group = next((g for g in self.groups if start in g), [])
        if not group:
            return []
        # Grow a maximum-overlap tree from the selected draft for explanations.
        links: dict[str, tuple[str, float]] = {}
        queue = [(-1.0, start, "")]
        while queue:
            neg_sim, rel, via = heapq.heappop(queue)
            if rel in links:
                continue
            links[rel] = (via, -neg_sim)
            for other, sim in self.edges[rel].items():
                if other not in links:
                    heapq.heappush(queue, (-sim, other, rel))
        rows = []
        for i, rel in enumerate(group):
            d = self.docs[rel]
            via, sim = links[rel]
            rows.append(dict(
                rel=rel, sha256=d.sha, aliases=d.aliases, date=d.date, date_source=d.source,
                file_time=datetime.fromtimestamp(d.entry.mtime).isoformat(timespec="seconds"),
                word_time=datetime.fromtimestamp(d.modified).isoformat(timespec="seconds") if d.modified else "",
                matched_with=via, overlap=round(sim, 3) if via else None,
                same_text_as_previous=(i + 1 < len(group) and d.body_hash == self.docs[group[i + 1]].body_hash),
            ))
        order_uncertain = False
        order_note = "仅发现单份稿件"
        if len(rows) >= 2:
            top, prev_row = rows[0], rows[1]
            top_doc, prev_doc = self.docs[top["rel"]], self.docs[prev_row["rel"]]
            has_distinct_ver = (
                top_doc.entry.version is not None
                and prev_doc.entry.version is not None
                and top_doc.entry.version != prev_doc.entry.version
            )
            if top["same_text_as_previous"]:
                order_uncertain = True
                order_note = (
                    f"最新两份相似稿正文提取一致（依据：{top['date_source']} {top['date']}），"
                    "仅按时间与路径排序；如判断不符请用 --manuscript / --baseline 指定"
                )
            elif top["date"] == prev_row["date"] and not has_distinct_ver:
                order_uncertain = True
                order_note = (
                    f"相邻相似稿日期相同（{top['date']}，依据：{top['date_source']}），缺少明确版本号，"
                    "当前按时间戳与路径推测先后；如判断不符请用 --manuscript / --baseline 指定"
                )
            elif (top["date_source"] == "文件时间" or prev_row["date_source"] == "文件时间") and not has_distinct_ver:
                order_uncertain = True
                order_note = (
                    "相邻相似稿缺少文件名日期或独立 Word 修改时间，当前按文件系统时间推测先后；"
                    "复制/下载可能改变文件时间，如判断不符请用 --manuscript / --baseline 指定"
                )
            else:
                order_note = f"按{top['date_source']}（{top['date']}）及正文指纹关联排序"
        self.selected[lang] = {
            "current": start,
            "source": origin,
            "order_uncertain": order_uncertain,
            "order_note": order_note,
            "versions": rows,
        }
        # Keep later alternatives accessible when the author pins a middle draft,
        # but prefer the nearest preceding file as the comparison baseline.
        pos = group.index(start)
        return [self.docs[r].entry for r in group[pos + 1:] + group[:pos]]

    def summary(self) -> dict[str, Any]:
        chosen = {m["current"] for m in self.selected.values()}
        return {
            "counts": dict(self.counts),
            "unreadable": self.unreadable,
            "unreadable_details": self.unreadable_details,
            "languages": self.selected,
            "alternatives": [{"rel": g[0], "count": len(g)} for g in self.groups
                             if not chosen.intersection(g) and any(self.docs[r].score >= 25 for r in g)],
        }


def compare_indexes(before: dict, after: dict) -> dict:
    """Report changes in the selected inventory. An absent path need not be deleted."""
    if before["project_id"] != after["project_id"]:
        raise ValueError("different project")

    def inventory(snapshot: dict) -> dict[str, str]:
        files = {}
        for group in snapshot["word_index"]["languages"].values():
            for row in group["versions"]:
                sha = row["sha256"]
                if not re.fullmatch("[a-f0-9]{64}", sha):
                    raise ValueError("invalid SHA-256")
                for path in [row["rel"], *row["aliases"]]:
                    if not isinstance(path, str):
                        raise ValueError("invalid file name")
                    files[path] = sha
        return files

    old, new = inventory(before), inventory(after)
    known = set(old.values())
    return {
        "new_files": sorted(p for p in new.keys() - old.keys() if new[p] not in known),
        "new_paths_with_known_content": sorted(p for p in new.keys() - old.keys() if new[p] in known),
        "changed_in_place": sorted(p for p in old.keys() & new.keys() if old[p] != new[p]),
        "no_longer_selected": sorted(old.keys() - new.keys()),
    }
