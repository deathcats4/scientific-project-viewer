#!/usr/bin/env python3
"""Read-only scientific review workbench generator (Plan A + Plan B)."""

from __future__ import annotations

import argparse
import base64
import dataclasses
import datetime as dt
import difflib
import hashlib
import html
import io
from itertools import groupby
import json
import mimetypes
import os
import posixpath
import re
import struct
import subprocess
import sys
import tempfile
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from history_extractor import extract_project_history, normalize_section_key  # noqa: E402
from live_server import LiveWorkbenchState, default_inbox_path, is_path_within, run_live_server  # noqa: E402
from paperdiff_omml import M_NS as OMML_NAMESPACE, omml_to_latex  # noqa: E402
from measurement_changes import find_measurement_changes  # noqa: E402
from rich_render import (INLINE_MATH_RE, INLINE_SCIENTIFIC_RE, apply_chemical_styling, render_inline_scientific,
                         render_rich_block, render_markdown_table, table_cells)  # noqa: E402
from word_discovery import WordIndex, compare_indexes, is_auxiliary  # noqa: E402

# =============================================================================
# Constants & Heuristics
# =============================================================================

SKIP_DIRS = {
    ".git",
    ".agents",
    ".codex",
    ".claude",
    ".cursor",
    ".vscode",
    ".idea",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "_archive",
    "local-preview",
    ".pytest_cache",
    ".mypy_cache",
}

TEXT_EXTS = {".md", ".tex", ".txt", ".rst"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".tif", ".tiff", ".pdf"}
IMAGE_PRIORITY = {".png": 6, ".jpg": 5, ".jpeg": 5, ".webp": 4, ".tif": 3, ".tiff": 3, ".svg": 2, ".pdf": 1}

MAX_TEXT_READ_BYTES = 2 * 1024 * 1024
MAX_PREVIEW_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DOCX_BYTES = 50 * 1024 * 1024
MAX_DIFF_PARAGRAPH_TOKENS = 4000
DIFF_WORD_RATIO_THRESHOLD = 0.35

NOISE_FILENAMES = {
    "agents.md",
    "claude.md",
    "gemini.md",
    "readme.md",
    "changelog.md",
    "task_manager.md",
    "research_log.md",
    "project_context.md",
    "manuscript-context.md",
    "manuscript-session-handoff.md",
    "venue-profile.md",
    "venue-format.md",
    "layout-profile.md",
    "author-voice.md",
    "style-profile.md",
    "index.md",
    "revision_ledger.jsonl",
    ".gitignore",
}

NOISE_PREFIXES = (".manuscript_lint", ".git", ".env")
NOISE_DIR_HINTS = {".agents", ".codex", "scripts", "__pycache__", "logs", "tmp", "temp"}

NON_MANUSCRIPT_NAME_HINTS = (
    "supplementary",
    "supplement",
    "cover_letter",
    "cover-letter",
    "coverletter",
    "highlights",
    "response",
    "rebuttal",
    "peer_review",
    "peer-review",
    "review_report",
    "review-report",
    "audit",
    "editorial",
    "checklist",
    "guide_for_authors",
    "index",
    "readme",
    "changelog",
    "task_manager",
    "research_log",
    "handoff",
    "context",
    "profile",
    "blueprint",
    "蓝图",
    "盘点",
    "审查",
    "审稿意见",
    "审稿报告",
    "建议",
    "清单",
    "知识库",
    "实验记录",
    "工作方案",
)

MANUSCRIPT_POSITIVE_HINTS = (
    "manuscript",
    "paper",
    "draft",
    "thesis",
    "article",
    "主稿",
    "论文",
    "正文",
    "初稿",
    "修改稿",
    "终稿",
)

FIGURE_EXCLUDE_DIR_HINTS = (
    "参考",
    "范例",
    "样板",
    "reference",
    "literature",
    "papers",
    "历史",
    "history",
    "old",
    "bak",
    "archive",
    "tmp",
    "temp",
    "source_assets",
    "文献",
    "versions",
    "peer_review",
    "bakeoff",
)

BACKUP_PATTERNS = (
    re.compile(r"(^|[._-])bak([._-]|$)", re.IGNORECASE),
    re.compile(r"\.tmp$", re.IGNORECASE),
    re.compile(r"^~\$"),
    re.compile(r"(^|[._-])(old|backup|copy|副本)([._-]|$)", re.IGNORECASE),
)

VERSION_PATTERNS = (
    re.compile(r"(?:^|[_\-\s])v(\d{1,3})(?:[_\-\s.]|$)", re.IGNORECASE),
    re.compile(r"(?:^|[_\-\s])rev(\d{1,3})(?:[_\-\s.]|$)", re.IGNORECASE),
    re.compile(r"第(\d{1,2})版"),
)

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
TOKEN_RE = re.compile(
    r"[\u4e00-\u9fff]|[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*|\s+|.",
    re.DOTALL,
)
HEADING_RE = re.compile(r"^(#{1,5})\s+(.+?)\s*$")
TEX_SECTION_RE = re.compile(r"^\\(?:chapter|(?:sub)*section|paragraph)\*?\{(.+?)\}")
FIGURE_NUMBER = r"(?P<supp>S?)(?P<first>\d{1,3})(?:\.(?P<second>\d{1,3}))?"
FIGURE_NUMBER_ZH = r"(?P<supp_zh>S?)(?P<first_zh>\d{1,3})(?:[.\-](?P<second_zh>\d{1,3}))?"
FIGURE_NUMBER_END = r"(?!\d|\.\d)"
FIGURE_ID_RE = re.compile(
    rf"(?:(?:^|[_\-\s/\\])fig(?:ure)?\.?[_\-\s]?{FIGURE_NUMBER}{FIGURE_NUMBER_END}"
    rf"|(?P<chinese>附?图)[_\-\s]?{FIGURE_NUMBER_ZH}(?!\d|[.\-]\d))"
    rf"(?P<panel>[a-z](?=[_\-\s.\u4e00-\u9fff]|$))?",
    re.IGNORECASE,
)
FIGURE_CAPTION_RE = re.compile(
    rf"^(?:fig(?:ure)?\.?\s*{FIGURE_NUMBER}(?P<panel>[a-z]?){FIGURE_NUMBER_END}(?!\s*[-–—−]\s*S?\d)"
    rf"|(?P<chinese>附?图)\s*{FIGURE_NUMBER_ZH}(?P<panel_zh>[a-z]?)(?!\d|[.\-]\d)(?!\s*[–—−]\s*S?\d))"
    r"(?=\s+\S|[:：.。|—–-])",
    re.IGNORECASE,
)
_FIGURE_CAPTION_DELIM_RE = re.compile(r"^\s*[:：.。|—–-]")
_FIGURE_PROSE_LEAD_EN_RE = re.compile(
    r"^(?:\([a-zA-Z0-9,\s–-]+\)\s+)?(?:"
    r"shows?|illustrates?|presents?|compares?|depicts?|displays?|summarizes?|demonstrates?|"
    r"indicates?|reveals?|plots?|lists?|gives?|provides?|describes?|highlights?|outlines?|"
    r"confirms?|suggests?|contains?|reports?|tracks?|traces?|is|are|was|were|has|have|had|"
    r"can|could|may|might|will|would|should|also|further|clearly|directly|respectively|and|or"
    r")\b",
    re.IGNORECASE,
)
_FIGURE_PROSE_LEAD_ZH_RE = re.compile(
    r"^(?:展示了?|显示了?|给出了?|对比了?|说明了?|反映了?|描绘了?|呈现了?|总结了?|揭示了?|"
    r"表明了?|列出了?|统计了?|汇总了?|绘制了?|可见|所示|"
    r"分别(?:展示|显示|给出|对比|说明)|进一步(?:展示|显示|说明)|直观地?(?:展示|显示)|"
    r"中(?:可见|显示|表明|展示|给出))"
)
_TOC_SEC_RE = re.compile(r"(?:目录|插图清单|附表清单|list\s+of\s+figures|table\s+of\s+contents)", re.IGNORECASE)
_TOC_TAIL_RE = re.compile(r"(?:[^\da-zA-Z.]|\s)\d{1,4}$")


def _score_figure_caption(
    txt: str,
    match: re.Match[str],
    sec_is_toc: bool = False,
    expected_caption: str = "",
) -> int:
    """Return caption confidence score (0 = TOC or prose reference, 1..3 = formal caption)."""
    stripped = txt.strip()
    if sec_is_toc or _TOC_TAIL_RE.search(stripped):
        return 0
    if expected_caption and stripped == expected_caption.strip():
        return 3
    rest = stripped[match.end():]
    has_delim = bool(_FIGURE_CAPTION_DELIM_RE.match(rest))
    if not has_delim:
        after = rest.lstrip()
        if not after:
            return 0
        if re.match(r"^[a-z]", after):
            return 0
        if _FIGURE_PROSE_LEAD_EN_RE.match(after) or _FIGURE_PROSE_LEAD_ZH_RE.match(after):
            return 0
        return 1
    return 2


# =============================================================================
# Data Models
# =============================================================================


@dataclasses.dataclass
class FileEntry:
    abs_path: Path
    rel_path: str
    name: str
    stem: str
    ext: str
    size: int
    mtime: float
    version: int | None
    family_key: str
    is_noise: bool
    lang: str | None = None
    word_count: int = 0
    is_text: bool = False


@dataclasses.dataclass
class DiffParagraph:
    kind: str  # "equal" | "replace" | "insert" | "delete"
    html_content: str
    added_units: int
    deleted_units: int
    clean_html: str = ""
    before_html: str = ""
    plain_text: str = ""
    para_index: int = 0
    target_para_index: int | None = None
    block_kind: str = "text"  # "text" | "math" | "table" | "image"
    measurement_changes: list[dict[str, str | int]] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class DiffSection:
    heading: str
    paragraphs: list[DiffParagraph]
    added_units: int
    deleted_units: int
    prev_heading: str | None = None
    section_id: str = ""
    section_key: str = ""
    has_changes: bool = False
    level: int = 1


@dataclasses.dataclass
class CompareBaseline:
    id: str
    label: str
    pair_label: str
    prev_rel: str | None
    source_kind: str  # "workspace" | "version" | "none"
    sections: list[DiffSection]
    total_added: int
    total_deleted: int


@dataclasses.dataclass
class ManuscriptDiff:
    lang: str
    curr_rel: str
    prev_rel: str | None
    pair_label: str
    source_kind: str  # "workspace" | "version" | "none"
    sections: list[DiffSection]
    total_added: int
    total_deleted: int
    content_hash: str = ""
    compare_baselines: list[CompareBaseline] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class FigureVersion:
    id: str
    label: str
    date: str
    size: str
    rel_path: str
    abs_path: Path | None = None
    thumb_src: str = ""
    full_src: str = ""


@dataclasses.dataclass
class FigureItem:
    label: str
    sort_key: tuple[int, tuple[int, int], str]
    rel_path: str
    abs_path: Path
    size: int
    mtime: float
    previewable: bool
    format_tag: str = ""
    thumb_src: str = ""
    full_src: str = ""
    versions: list[FigureVersion] = dataclasses.field(default_factory=list)
    embedded: bool = False
    caption_text: str = ""
    width: int = 0
    height: int = 0
    dpi: int = 0
    low_res: bool = False
    related_files: list[dict[str, Any]] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class CompanionItem:
    role: str
    name: str
    rel_path: str
    abs_path: Path
    size: int


@dataclasses.dataclass
class ArchiveCandidate:
    rel_path: str
    name: str
    size: int
    mtime: float
    category: str


@dataclasses.dataclass
class DecisionItem:
    title: str
    body: str


# =============================================================================
# Utility Helpers
# =============================================================================


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def format_mtime(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def format_date(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def format_parent_dir(rel_path: str) -> str:
    parent = Path(rel_path).parent.as_posix()
    return "" if parent in ("", ".") else f"{parent}/"


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:12]


def compute_project_id(root: Path) -> str:
    """Stable project identity decoupled from active manuscript filename/version bumps."""
    return short_hash(os.path.normcase(str(root.resolve())))


def resolve_safe_in_root(root: Path, raw_rel: str) -> Path | None:
    """Resolve a relative path strictly inside root; reject absolute paths, '..' escapes, and out-of-root symlinks."""
    cleaned = raw_rel.strip().replace("\\", "/")
    if not cleaned:
        return None
    p = Path(cleaned)
    if p.is_absolute() or cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        return None
    cand = root / p
    if not is_path_within(cand, root):
        return None
    try:
        return cand.resolve()
    except OSError:
        return None


def safe_read_text(path: Path, max_bytes: int = MAX_TEXT_READ_BYTES) -> str | None:
    try:
        st = path.stat()
        if st.st_size > max_bytes:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) and not raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in raw[:4096]:
        return None
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _extract_docx_para_text(
    p_el: ET.Element,
    ns: dict[str, str],
    ole_latex: dict[str, str] | None = None,
    ole_stats: dict[str, int] | None = None,
    hyperlink_map: dict[str, str] | None = None,
) -> str:
    """Read the final text projection, preserving scientific run, formula, hyperlink, and textbox structure."""
    w_ns = f"{{{ns['w']}}}"
    o_ns = "{urn:schemas-microsoft-com:office:office}"
    mc_ns = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    r_id_attrs = (
        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id",
        "{http://purl.oclc.org/ooxml/officeDocument/relationships}id",
    )
    removed = {f"{w_ns}del", f"{w_ns}moveFrom"}
    accepted = {f"{w_ns}ins", f"{w_ns}moveTo"}
    breaks = {f"{w_ns}tab", f"{w_ns}br"}
    hyphens = {f"{w_ns}noBreakHyphen", f"{w_ns}softHyphen"}
    text_tags = {f"{w_ns}t", f"{OMML_NAMESPACE}t"}
    script_markers = {"superscript": "^", "subscript": "_"}
    runs: list[tuple[str, str]] = []

    def formula_source(el: ET.Element) -> str:
        def final_nodes(node: ET.Element, depth: int = 0):
            if node.tag in removed or depth >= 64:
                return
            if node.tag in accepted:
                for child in node:
                    yield from final_nodes(child, depth + 1)
                return
            copied = ET.Element(node.tag, node.attrib)
            copied.text = node.text
            copied.extend(child for n in node for child in final_nodes(n, depth + 1))
            yield copied

        return omml_to_latex(next(final_nodes(el)))

    def walk(el: ET.Element, script: str = "", depth: int = 0) -> None:
        if el.tag in removed or depth >= 64:
            return
        if el.tag == f"{mc_ns}AlternateContent":
            choice = el.find(f"{mc_ns}Choice")
            if choice is not None:
                walk(choice, script, depth + 1)
                return
            fallback = el.find(f"{mc_ns}Fallback")
            if fallback is not None:
                walk(fallback, script, depth + 1)
            return
        if el.tag == f"{w_ns}txbxContent":
            p_children = [c for c in el if c.tag == f"{w_ns}p"]
            if p_children:
                for idx_p, p_child in enumerate(p_children):
                    before_len = len(runs)
                    walk(p_child, "", depth + 1)
                    if idx_p < len(p_children) - 1 and len(runs) > before_len:
                        runs.append(("", "\n"))
                return
        if el.tag == f"{w_ns}hyperlink" and hyperlink_map:
            rid = next((el.attrib[a] for a in r_id_attrs if a in el.attrib), "")
            url = hyperlink_map.get(rid, "")
            if url and re.match(r"^https?://", url, re.I):
                before_len = len(runs)
                for child in el:
                    walk(child, script, depth + 1)
                link_txt = "".join(val for _, val in runs[before_len:]).strip()
                del runs[before_len:]
                if link_txt:
                    runs.append(("link", f"[{link_txt}]({url})"))
                return
        if el.tag in (f"{OMML_NAMESPACE}oMath", f"{OMML_NAMESPACE}oMathPara"):
            formula = formula_source(el)
            if formula:
                if runs and runs[-1][0] == "math":
                    runs.append(("", " "))
                runs.append(("math", f"${formula}$"))
            return
        if el.tag in (f"{w_ns}object", f"{w_ns}pict"):
            ole_el = el.find(f".//{o_ns}OLEObject")
            if ole_el is not None:
                prog_id = (ole_el.attrib.get("ProgID") or "").lower()
                rid = next((ole_el.attrib[a] for a in r_id_attrs if a in ole_el.attrib), "")
                is_equation = prog_id.startswith("equation.") or (ole_latex is not None and rid in ole_latex)
                if is_equation:
                    if ole_stats is not None:
                        ole_stats["total"] = ole_stats.get("total", 0) + 1
                    formula = (ole_latex or {}).get(rid, "")
                    if formula:
                        if ole_stats is not None:
                            ole_stats["converted"] = ole_stats.get("converted", 0) + 1
                        if runs and runs[-1][0] == "math":
                            runs.append(("", " "))
                        runs.append(("math", f"${formula}$"))
                    else:
                        if ole_stats is not None:
                            ole_stats["unparsed"] = ole_stats.get("unparsed", 0) + 1
                        runs.append(("", "[MathType公式]"))
            return
        if el.tag in text_tags and el.text:
            runs.append((script, el.text))
            return
        if el.tag in breaks:
            runs.append(("", " "))
            return
        if el.tag in hyphens:
            runs.append((script, "-"))
            return
        if el.tag == f"{w_ns}rPr":
            return
        if el.tag == f"{w_ns}r":
            vanish = el.find("./w:rPr/w:vanish", ns)
            if vanish is not None and (vanish.get(f"{w_ns}val") or "1").lower() not in ("0", "false"):
                return
            align = el.find("./w:rPr/w:vertAlign", ns)
            script = script_markers.get(align.get(f"{w_ns}val", ""), "") if align is not None else ""
        for child in el:
            walk(child, script, depth + 1)

    walk(p_el)
    out = []
    for script, group in groupby(runs, key=lambda run: run[0]):
        text = "".join(value for _, value in group)
        if script in ("^", "_"):
            text = re.sub(r"[^{}\s](?:[^{}\r\n]*[^{}\s])?", lambda match: f"{script}{{{match[0]}}}", text)
        elif not script:
            text = text.replace("$", r"\$")
        out.append(text)
    return "".join(out).strip()


def _extract_docx_table_md(
    tbl_el: ET.Element,
    ns: dict[str, str],
    ole_latex: dict[str, str] | None = None,
    ole_stats: dict[str, int] | None = None,
) -> str | None:
    """Convert a Word <w:tbl> into a clean Markdown booktabs table block (honoring gridBefore and gridSpan)."""
    w_ns = f"{{{ns['w']}}}"
    rows: list[list[str]] = []
    for tr in tbl_el.findall("./w:tr", ns):
        cells: list[str] = []
        gb_el = tr.find("./w:trPr/w:gridBefore", ns)
        if gb_el is not None:
            try:
                gb_n = max(0, min(int(gb_el.attrib.get(f"{w_ns}val", "0")), 64))
                cells.extend([""] * gb_n)
            except ValueError:
                pass
        for tc in tr.findall("./w:tc", ns):
            p_texts = [_extract_docx_para_text(p, ns, ole_latex=ole_latex, ole_stats=ole_stats) for p in tc.findall(".//w:p", ns)]
            val = " ".join(t for t in p_texts if t).replace("|", r"\|")
            cells.append(val)
            gs_el = tc.find("./w:tcPr/w:gridSpan", ns)
            if gs_el is not None:
                try:
                    gs_n = max(1, min(int(gs_el.attrib.get(f"{w_ns}val", "1")), 64))
                    if gs_n > 1:
                        cells.extend([""] * (gs_n - 1))
                except ValueError:
                    pass
        if any(c.strip() for c in cells):
            rows.append(cells)
    if not rows:
        return None
    width = max(len(r) for r in rows)
    norm_rows = [r + [""] * (width - len(r)) for r in rows]
    lines = [
        "| " + " | ".join(norm_rows[0]) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    for r in norm_rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _read_docx_hyperlinks(zf: zipfile.ZipFile, rels_member: str) -> dict[str, str]:
    """Safely read external http/https hyperlink targets from a DOCX .rels part."""
    if rels_member not in zf.NameToInfo:
        return {}
    try:
        info = zf.getinfo(rels_member)
        if info.file_size > 512 * 1024:
            return {}
        data = zf.read(info)
        if b"<!DOCTYPE" in data[:1024] or b"<!ENTITY" in data[:1024]:
            return {}
        root_r = ET.fromstring(data)
        out: dict[str, str] = {}
        for rel in root_r:
            rid = rel.get("Id") or ""
            rtype = rel.get("Type") or ""
            target = (rel.get("Target") or "").strip()
            mode = (rel.get("TargetMode") or "Internal")
            if rid and rtype.endswith("/hyperlink") and mode == "External" and re.match(r"^https?://", target, re.I):
                out[rid] = target
        return out
    except (KeyError, ET.ParseError, RuntimeError):
        return {}


def _extract_docx_notes(
    zf: zipfile.ZipFile,
    xml_member: str,
    rels_member: str,
    item_tag: str,
    ns: dict[str, str],
    ole_latex: dict[str, str] | None = None,
    ole_stats: dict[str, int] | None = None,
) -> list[str]:
    """Extract non-separator footnote/endnote entries from word/footnotes.xml or word/endnotes.xml."""
    if xml_member not in zf.NameToInfo:
        return []
    w_ns = f"{{{ns['w']}}}"
    try:
        info = zf.getinfo(xml_member)
        if info.file_size > 2 * 1024 * 1024:
            return []
        data = zf.read(info)
        if b"<!DOCTYPE" in data[:1024] or b"<!ENTITY" in data[:1024]:
            return []
        root_n = ET.fromstring(data)
    except (KeyError, ET.ParseError, RuntimeError):
        return []
    links = _read_docx_hyperlinks(zf, rels_member)
    skip_types = {"separator", "continuationseparator", "continuationnotice"}
    notes: list[str] = []
    for node in root_n.findall(f"./w:{item_tag}", ns):
        ntype = (node.attrib.get(f"{w_ns}type") or "").lower()
        if ntype in skip_types:
            continue
        nid = (node.attrib.get(f"{w_ns}id") or "").strip()
        p_texts = [
            _extract_docx_para_text(p, ns, ole_latex=ole_latex, ole_stats=ole_stats, hyperlink_map=links)
            for p in node.findall(".//w:p", ns)
        ]
        joined = " ".join(t for t in p_texts if t).strip()
        if joined:
            prefix = f"[{nid}] " if nid and nid not in ("-1", "0") else ""
            notes.append(f"{prefix}{joined}")
    return notes


def _resolve_docx_document_parts(zf: zipfile.ZipFile) -> tuple[str, str]:
    """Resolve primary document XML member and its .rels path via _rels/.rels (supports alternate paths & Strict OOXML)."""
    doc_member = "word/document.xml"
    if "_rels/.rels" in zf.NameToInfo:
        try:
            rinfo = zf.getinfo("_rels/.rels")
            if rinfo.file_size <= 256 * 1024:
                rbytes = zf.read(rinfo)
                if b"<!DOCTYPE" not in rbytes[:1024] and b"<!ENTITY" not in rbytes[:1024]:
                    rroot = ET.fromstring(rbytes)
                    for rel in rroot:
                        rtype = rel.get("Type") or ""
                        target = (rel.get("Target") or "").replace("\\", "/").lstrip("/")
                        if rtype.endswith("/officeDocument") and target in zf.NameToInfo:
                            doc_member = target
                            break
        except (ET.ParseError, KeyError, RuntimeError):
            pass
    doc_p = Path(doc_member)
    parent = doc_p.parent.as_posix()
    rels_member = f"{parent}/_rels/{doc_p.name}.rels" if parent and parent != "." else f"_rels/{doc_p.name}.rels"
    return doc_member, rels_member


def _detect_word_ns(root_el: ET.Element) -> str:
    """Detect Transitional vs ISO Strict WordprocessingML namespace from XML root element."""
    if root_el.tag.startswith("{") and "}" in root_el.tag:
        return root_el.tag[1:root_el.tag.index("}")]
    return "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _extract_docx_mathtype_ole_map(zf: zipfile.ZipFile, rels_member: str = "word/_rels/document.xml.rels") -> dict[str, str]:
    """Extract and convert MathType OLE (.bin) objects referenced by the document .rels file."""
    if rels_member not in zf.NameToInfo:
        return {}
    rels_info = zf.getinfo(rels_member)
    if rels_info.file_size > 1024 * 1024:
        return {}
    raw_rels = zf.read(rels_info)
    if b"<!DOCTYPE" in raw_rels[:1024] or b"<!ENTITY" in raw_rels[:1024]:
        return {}
    try:
        rels_root = ET.fromstring(raw_rels)
    except ET.ParseError:
        return {}
    base_dir = Path(rels_member).parent.parent.as_posix()
    ole_bytes: dict[str, bytes] = {}
    for rel in rels_root:
        rid = rel.get("Id", "")
        target = (rel.get("Target") or "").replace("\\", "/")
        if not rid or not target.lower().endswith(".bin") or "embeddings/" not in target.lower():
            continue
        clean_t = target.lstrip("/")
        member = clean_t if clean_t in zf.NameToInfo else (f"{base_dir}/{clean_t}" if base_dir and base_dir != "." else clean_t)
        if member not in zf.NameToInfo:
            continue
        info = zf.getinfo(member)
        if 0 < info.file_size <= 256 * 1024:
            ole_bytes[rid] = zf.read(info)
    if not ole_bytes:
        return {}
    try:
        from mathtype_ole import batch_convert_ole_map
        return batch_convert_ole_map(ole_bytes)
    except Exception:
        return {}


def _parse_docx_style_levels(zf: zipfile.ZipFile, ns: dict[str, str], w_ns: str) -> dict[str, int]:
    """Resolve Word styleId -> 0-based outline heading level (0..3) from word/styles.xml."""
    if "word/styles.xml" not in zf.NameToInfo:
        return {}
    info = zf.getinfo("word/styles.xml")
    if info.file_size > 2 * 1024 * 1024:
        return {}
    raw_bytes = zf.read(info)
    if b"<!DOCTYPE" in raw_bytes[:1024] or b"<!ENTITY" in raw_bytes[:1024]:
        return {}
    try:
        styles_root = ET.fromstring(raw_bytes)
    except ET.ParseError:
        return {}
    raw: dict[str, tuple[str, int | None, str]] = {}
    for st in styles_root.findall("w:style", ns):
        sid = st.attrib.get(f"{w_ns}styleId", "")
        if not sid:
            continue
        name_el = st.find("w:name", ns)
        name_low = (name_el.attrib.get(f"{w_ns}val", "") if name_el is not None else "").strip().lower()
        ol_el = st.find("./w:pPr/w:outlineLvl", ns)
        ol_val: int | None = None
        if ol_el is not None:
            try:
                ol_val = int(ol_el.attrib.get(f"{w_ns}val", ""))
            except ValueError:
                ol_val = None
        based_el = st.find("w:basedOn", ns)
        based = based_el.attrib.get(f"{w_ns}val", "") if based_el is not None else ""
        raw[sid] = (name_low, ol_val, based)

    resolved: dict[str, int] = {}

    def resolve_ol(sid: str, depth: int = 0) -> int | None:
        if not sid or sid not in raw or depth > 10:
            return None
        name_low, ol_val, based = raw[sid]
        if ol_val is not None:
            return ol_val
        m_name = re.match(r"^(?:heading|标题)\s*([1-4])$", name_low)
        if m_name:
            return int(m_name.group(1)) - 1
        return resolve_ol(based, depth + 1)

    for sid, (name_low, _, _) in raw.items():
        if name_low.startswith("toc") or "table of" in name_low or "index" in name_low:
            continue
        ol = resolve_ol(sid)
        if ol is not None and 0 <= ol <= 3:
            resolved[sid] = ol
    return resolved


def extract_docx_text_with_reason(path: Path) -> tuple[str | None, dict[str, Any] | None]:
    """Bounded stdlib extractor for .docx body paragraphs, tables, and tracked insertions with structured failure diagnosis."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    w_ns = f"{{{ns['w']}}}"
    style_levels: dict[str, int] = {}
    try:
        file_size = path.stat().st_size
    except OSError:
        return None, {
            "code": "io_error",
            "reason": "文件无法读取（可能已移动、被占用或权限不足）",
            "next_step": "请确认文件存在且未被其他程序独占锁定，或通过 --manuscript 指定有效稿件",
            "size_bytes": None,
            "limit_bytes": MAX_DOCX_BYTES,
        }
    if file_size > MAX_DOCX_BYTES:
        mb = file_size / (1024 * 1024)
        return None, {
            "code": "size_limit_exceeded",
            "reason": f"DOCX 文件体积 {mb:.1f} MiB 超过 50 MiB 读取上限",
            "next_step": "请在 Word 中压缩图片后另存为 50 MiB 以内的副本，或拆分不含高清原图的审阅稿后重新扫描",
            "size_bytes": file_size,
            "limit_bytes": MAX_DOCX_BYTES,
        }
    xml_limit = 5 * 1024 * 1024
    try:
        with zipfile.ZipFile(path, "r") as zf:
            doc_member, rels_member = _resolve_docx_document_parts(zf)
            if doc_member not in zf.NameToInfo:
                return None, {
                    "code": "corrupt_or_invalid_docx",
                    "reason": "DOCX 缺少正文 word/document.xml（非标准 DOCX 或包结构不完整）",
                    "next_step": "请用 Word 打开确认是否能正常读取并重新另存为 .docx，排查旧版 .doc 改后缀或加密文档",
                    "size_bytes": file_size,
                    "limit_bytes": MAX_DOCX_BYTES,
                }
            info = zf.getinfo(doc_member)
            if info.file_size > xml_limit:
                xml_mb = info.file_size / (1024 * 1024)
                return None, {
                    "code": "xml_size_limit_exceeded",
                    "reason": f"正文 {doc_member} 解压后 {xml_mb:.1f} MiB 超过 5 MiB 上限",
                    "next_step": "请检查是否包含大量修订历史或冗余 XML，在 Word 中清理或另存精简副本后重扫",
                    "size_bytes": info.file_size,
                    "limit_bytes": xml_limit,
                }
            xml_bytes = zf.read(info)
            if b"<!DOCTYPE" in xml_bytes[:1024] or b"<!ENTITY" in xml_bytes[:1024]:
                return None, {
                    "code": "corrupt_or_invalid_docx",
                    "reason": "正文 XML 包含不支持的 DTD/ENTITY 声明，已按安全策略拒绝解析",
                    "next_step": "请用 Word 重新另存为标准 .docx 文件后重新扫描",
                    "size_bytes": file_size,
                    "limit_bytes": MAX_DOCX_BYTES,
                }
            root_el = ET.fromstring(xml_bytes)
            ns = {"w": _detect_word_ns(root_el)}
            w_ns = f"{{{ns['w']}}}"
            style_levels = _parse_docx_style_levels(zf, ns, w_ns)
            ole_latex = _extract_docx_mathtype_ole_map(zf, rels_member=rels_member) if b"OLEObject" in xml_bytes else {}
            footnotes = _extract_docx_notes(zf, "word/footnotes.xml", "word/_rels/footnotes.xml.rels", "footnote", ns, ole_latex=ole_latex)
            endnotes = _extract_docx_notes(zf, "word/endnotes.xml", "word/_rels/endnotes.xml.rels", "endnote", ns, ole_latex=ole_latex)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError):
        return None, {
            "code": "corrupt_or_invalid_docx",
            "reason": "正文 XML 不可读或 DOCX 压缩包已损坏",
            "next_step": "请用 Word 打开该文件检查是否损坏或受密码保护，修复并重新另存为 .docx 后重扫",
            "size_bytes": file_size,
            "limit_bytes": MAX_DOCX_BYTES,
        }
    except OSError:
        return None, {
            "code": "io_error",
            "reason": "读取 DOCX 时发生系统 I/O 错误",
            "next_step": "请关闭占用该文件的程序或检查磁盘/权限后重试",
            "size_bytes": file_size,
            "limit_bytes": MAX_DOCX_BYTES,
        }

    body = root_el.find("./w:body", ns)
    if body is None:
        return None, {
            "code": "corrupt_or_invalid_docx",
            "reason": "正文 XML 缺少 w:body 节点，无法提取文字",
            "next_step": "请用 Word 重新另存为标准 .docx 后重扫",
            "size_bytes": file_size,
            "limit_bytes": MAX_DOCX_BYTES,
        }

    blocks: list[str] = []
    def blocks_in(parent: ET.Element, depth: int = 0):
        for el in parent:
            if el.tag == f"{w_ns}sdt":
                content = el.find("w:sdtContent", ns)
                if content is not None and depth < 16:
                    yield from blocks_in(content, depth + 1)
            else:
                yield el

    disp_eq_re = re.compile(r"^\$([^$\n]+)\$\s*(?:[\(（]\s*([A-Za-z0-9.\-]+)\s*[\)）])?$")
    eq_tag_only_re = re.compile(r"^\s*[\(（]\s*([A-Za-z0-9.\-]+)\s*[\)）]\s*$")
    ole_stats: dict[str, int] = {}
    for child in blocks_in(body):
        if child.tag == f"{OMML_NAMESPACE}oMathPara":
            line = _extract_docx_para_text(child, ns, ole_latex=ole_latex, ole_stats=ole_stats)
            if line:
                blocks.append(f"$${line[1:-1]}$$")
        elif child.tag == f"{w_ns}p":
            line = _extract_docx_para_text(child, ns, ole_latex=ole_latex, ole_stats=ole_stats)
            if not line:
                continue
            pstyle = child.find("./w:pPr/w:pStyle", ns)
            style_raw = (pstyle.attrib.get(f"{w_ns}val") or "") if pstyle is not None else ""
            style_val = style_raw.lower()
            p_ol_el = child.find("./w:pPr/w:outlineLvl", ns)
            heading_lvl: int | None = None
            if p_ol_el is not None:
                try:
                    ol_num = int(p_ol_el.attrib.get(f"{w_ns}val", ""))
                    if 0 <= ol_num <= 3:
                        heading_lvl = ol_num
                except ValueError:
                    pass
            elif style_raw in style_levels:
                heading_lvl = style_levels[style_raw]
            elif "heading1" in style_val or style_val == "1":
                heading_lvl = 0
            elif "heading2" in style_val or style_val == "2":
                heading_lvl = 1
            elif "heading3" in style_val or style_val == "3":
                heading_lvl = 2
            elif "heading4" in style_val or style_val == "4":
                heading_lvl = 3

            if re.fullmatch(r"(?:references?|参考文献)\s*[:：]?", line, re.I):
                blocks.append(f"## {line}")
            elif heading_lvl is not None:
                blocks.append(f"{'#' * (heading_lvl + 2)} {line}")
            else:
                m_tag_only = eq_tag_only_re.match(line)
                if m_tag_only and blocks and re.fullmatch(r"\$\$.+?\$\$", blocks[-1], re.DOTALL):
                    blocks[-1] = f"{blocks[-1]} ({m_tag_only.group(1)})"
                    continue
                m_disp = disp_eq_re.match(line.strip())
                if m_disp:
                    eq_num = f" ({m_disp.group(2)})" if m_disp.group(2) else ""
                    blocks.append(f"$${m_disp.group(1)}$${eq_num}")
                else:
                    blocks.append(line)
        elif child.tag == f"{w_ns}tbl":
            tbl_md = _extract_docx_table_md(child, ns, ole_latex=ole_latex, ole_stats=ole_stats)
            if tbl_md:
                blocks.append(tbl_md)
    if footnotes:
        blocks.append("## Footnotes")
        blocks.extend(footnotes)
    if endnotes:
        blocks.append("## Endnotes")
        blocks.extend(endnotes)
    if not blocks:
        return None, {
            "code": "empty_body",
            "reason": "未提取到正文文字（可能仅含扫描图片或为空白文档）",
            "next_step": "当前扫描不做 OCR；请确认原稿含可编辑正文，或直接对照 Word 原件",
            "size_bytes": file_size,
            "limit_bytes": MAX_DOCX_BYTES,
        }
    return "\n\n".join(blocks), None


def extract_docx_text_safe(path: Path) -> str | None:
    """Bounded stdlib extractor for .docx body paragraphs, tables, and tracked insertions."""
    text, _ = extract_docx_text_with_reason(path)
    return text


def extract_docx_comments_safe(path: Path) -> list[DecisionItem]:
    """Extract native Word review comments from word/comments.xml (read-only, bounded)."""
    try:
        if path.stat().st_size > MAX_DOCX_BYTES:
            return []
        with zipfile.ZipFile(path, "r") as zf:
            if "word/comments.xml" not in zf.namelist():
                return []
            info = zf.getinfo("word/comments.xml")
            if info.file_size > 2 * 1024 * 1024:
                return []
            xml_bytes = zf.read(info)
        if b"<!DOCTYPE" in xml_bytes[:1024] or b"<!ENTITY" in xml_bytes[:1024]:
            return []
        root_el = ET.fromstring(xml_bytes)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError):
        return []

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    w_ns = f"{{{ns['w']}}}"
    items: list[DecisionItem] = []
    for c_el in root_el.findall(".//w:comment", ns):
        author = (c_el.attrib.get(f"{w_ns}author") or "Word 批注").strip()
        p_texts = [_extract_docx_para_text(p, ns) for p in c_el.findall(".//w:p", ns)]
        body = " ".join(t for t in p_texts if t).strip()
        if not body:
            continue
        if len(body) > 160:
            body = body[:158].rstrip(" ,;，；") + "…"
        items.append(DecisionItem(title=f"Word 批注 · {author}", body=body))
        if len(items) >= 8:
            break
    return items


TEX_INCLUDE_RE = re.compile(r"^\s*\\(?:input|include)\{([^{}\n]+)\}\s*(?:%.*)?$")


def read_tex_with_includes(
    root: Path,
    path: Path,
    _depth: int = 0,
    _seen: set[Path] | None = None,
    used_deps: set[str] | None = None,
) -> str | None:
    """Read a .tex manuscript and safely inline \\input{} / \\include{} sub-files strictly inside root."""
    if _depth > 3:
        return None
    resolved = path.resolve()
    if not is_path_within(resolved, root):
        return None
    seen = set(_seen or set())
    if resolved in seen:
        return None
    seen.add(resolved)
    if used_deps is not None:
        try:
            used_deps.add(resolved.relative_to(root.resolve()).as_posix())
        except ValueError:
            pass

    raw = safe_read_text(resolved)
    if raw is None:
        return None

    out_lines: list[str] = []
    for line in raw.splitlines():
        m = TEX_INCLUDE_RE.match(line)
        if m:
            target_raw = m.group(1).strip()
            candidates = [target_raw] if target_raw.lower().endswith(".tex") else [target_raw + ".tex", target_raw]
            inlined = False
            for cand_name in candidates:
                # Resolve relative to current .tex directory first, then project root
                rel_from_dir = (resolved.parent / cand_name)
                if is_path_within(rel_from_dir, root) and rel_from_dir.is_file():
                    sub = read_tex_with_includes(root, rel_from_dir, _depth=_depth + 1, _seen=seen, used_deps=used_deps)
                    if sub is not None:
                        out_lines.append("")
                        out_lines.append(sub)
                        out_lines.append("")
                        inlined = True
                        break
                rel_from_root = resolve_safe_in_root(root, cand_name)
                if rel_from_root and rel_from_root.is_file():
                    sub = read_tex_with_includes(root, rel_from_root, _depth=_depth + 1, _seen=seen, used_deps=used_deps)
                    if sub is not None:
                        out_lines.append("")
                        out_lines.append(sub)
                        out_lines.append("")
                        inlined = True
                        break
            if inlined:
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _normalize_git_rel(rel_path: str) -> str | None:
    """Normalize a POSIX git repo path, rejecting absolute or traversal paths."""
    raw = rel_path.replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return None
    norm = posixpath.normpath(raw)
    if norm in ("", ".") or norm == ".." or norm.startswith("../") or norm.startswith("/"):
        return None
    return norm


def read_git_tex_with_inputs(
    root: Path,
    rev: str,
    rel_path: str,
    _depth: int = 0,
    _seen: set[str] | None = None,
    used_deps: set[str] | None = None,
    _budget: list[int] | None = None,
) -> str | None:
    """Read a .tex manuscript from Git commit `rev` and expand \\input{}/\\include{} from the same commit."""
    if _depth > 3:
        return None
    norm_rel = _normalize_git_rel(rel_path)
    if norm_rel is None:
        return None
    seen = set(_seen or set())
    if norm_rel in seen:
        return None
    seen.add(norm_rel)

    budget = _budget if _budget is not None else [MAX_TEXT_READ_BYTES * 2]
    if budget[0] <= 0:
        return None

    raw = run_git_readonly(root, ["show", f"{rev}:{norm_rel}"])
    if raw is None:
        return None
    raw_bytes = len(raw.encode("utf-8", errors="ignore"))
    if raw_bytes > budget[0]:
        return None
    budget[0] -= raw_bytes

    if used_deps is not None:
        used_deps.add(norm_rel)

    cur_dir = posixpath.dirname(norm_rel)
    out_lines: list[str] = []
    for line in raw.splitlines():
        m = TEX_INCLUDE_RE.match(line)
        if m:
            target_raw = m.group(1).strip()
            candidates = [target_raw] if target_raw.lower().endswith(".tex") else [target_raw + ".tex", target_raw]
            inlined = False
            for cand_name in candidates:
                rel_tries: list[str] = []
                if cur_dir:
                    rel_tries.append(posixpath.join(cur_dir, cand_name))
                rel_tries.append(cand_name)
                for try_path in rel_tries:
                    norm_try = _normalize_git_rel(try_path)
                    if not norm_try or norm_try in seen:
                        continue
                    sub = read_git_tex_with_inputs(
                        root, rev, norm_try,
                        _depth=_depth + 1, _seen=seen, used_deps=used_deps, _budget=budget,
                    )
                    if sub is not None:
                        out_lines.append("")
                        out_lines.append(sub)
                        out_lines.append("")
                        inlined = True
                        break
                if inlined:
                    break
            if inlined:
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _read_tex_braced(s: str, pos: int) -> tuple[str, int] | None:
    """Read a balanced `{...}` group starting at pos (after skipping whitespace)."""
    n = len(s)
    while pos < n and s[pos].isspace():
        pos += 1
    if pos >= n or s[pos] != "{":
        return None
    depth = 0
    start = pos + 1
    i = pos
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start:i], i + 1
        i += 1
    return None


def _skip_tex_opt_arg(s: str, pos: int) -> int:
    """Skip optional `[...]` argument starting at pos (after skipping whitespace)."""
    n = len(s)
    i = pos
    while i < n and s[i].isspace():
        i += 1
    if i >= n or s[i] != "[":
        return pos
    depth = 0
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return pos


def strip_tex_comments(text: str) -> str:
    """Strip unescaped LaTeX `%` comment lines and inline comments while strictly preserving `\\%`."""
    out_lines: list[str] = []
    for line in text.splitlines():
        if re.match(r"^\s*%", line):
            continue
        # Find first unescaped `%`
        cut: int | None = None
        i = 0
        n = len(line)
        while i < n:
            if line[i] == "\\" and i + 1 < n:
                i += 2
                continue
            if line[i] == "%":
                cut = i
                break
            i += 1
        if cut is not None:
            out_lines.append(line[:cut].rstrip(" \t"))
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _extract_tex_command_arg(text: str, cmd_name: str, skip_opt: bool = True) -> str | None:
    """Extract the first braced argument of `\\<cmd_name>[opt]{arg}`."""
    m = re.search(rf"\\{re.escape(cmd_name)}\b", text)
    if not m:
        return None
    pos = _skip_tex_opt_arg(text, m.end()) if skip_opt else m.end()
    grp = _read_tex_braced(text, pos)
    return grp[0] if grp else None


def _replace_tex_unary_macro(text: str, names: tuple[str, ...], fn) -> str:
    """Replace `\\macro{arg}` (balanced braces, optional `[...]` skipped) using `fn(name, arg)`."""
    pat = re.compile(r"\\(" + "|".join(re.escape(n) for n in names) + r")\b")
    for _ in range(4):
        changed = False
        out: list[str] = []
        pos = 0
        while True:
            m = pat.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            name = m.group(1)
            arg_pos = _skip_tex_opt_arg(text, m.end())
            grp = _read_tex_braced(text, arg_pos)
            if grp is None:
                out.append(text[pos:m.end()])
                pos = m.end()
                continue
            arg, end_pos = grp
            out.append(text[pos:m.start()])
            out.append(fn(name, arg))
            pos = end_pos
            changed = True
        text = "".join(out)
        if not changed:
            break
    return text


def _replace_tex_binary_macro(text: str, names: tuple[str, ...], fn) -> str:
    """Replace `\\macro{arg1}{arg2}` (balanced braces) using `fn(name, arg1, arg2)`."""
    pat = re.compile(r"\\(" + "|".join(re.escape(n) for n in names) + r")\b")
    for _ in range(4):
        changed = False
        out: list[str] = []
        pos = 0
        while True:
            m = pat.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            name = m.group(1)
            arg_pos = _skip_tex_opt_arg(text, m.end())
            g1 = _read_tex_braced(text, arg_pos)
            if g1 is None:
                out.append(text[pos:m.end()])
                pos = m.end()
                continue
            g2 = _read_tex_braced(text, g1[1])
            if g2 is None:
                out.append(text[pos:m.end()])
                pos = m.end()
                continue
            out.append(text[pos:m.start()])
            out.append(fn(name, g1[0], g2[0]))
            pos = g2[1]
            changed = True
        text = "".join(out)
        if not changed:
            break
    return text


def _clean_tex_prose_segment(seg: str) -> str:
    """Clean common LaTeX prose macros strictly outside math/code blocks."""
    # Remove formatting / layout commands without content
    seg = re.sub(r"\\(?:label|vspace|hspace|vskip|hskip|kern)\*?(?:\{[^}]*\})?", "", seg)
    seg = re.sub(r"\\(?:centering|raggedright|raggedleft|noindent|FloatBarrier|clearpage|newpage|pagebreak|maketitle|tableofcontents|listoffigures|listoftables|linenumbers|small|footnotesize|scriptsize|normalsize|large|Large|LARGE|arraybackslash|protect)\b", "", seg)
    seg = re.sub(r"\\(?:thispagestyle|pagestyle|bibliographystyle|bibliography|printbibliography|graphicspath|DeclareTableAsset)(?:\[[^\]]*\])?(?:\{[^{}]*\})?", "", seg)
    # 2-arg macros
    seg = _replace_tex_binary_macro(seg, ("textcolor", "href"), lambda n, a, b: b)
    seg = _replace_tex_binary_macro(seg, ("colorbox",), lambda n, a, b: b)
    # Citations (handle optional [pre][post] arguments)
    def _cite_repl(name: str, arg: str) -> str:
        return f"[{arg.strip()}]"
    for _ in range(2):
        seg = re.sub(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\]){0,2}\{([^{}]+)\}", lambda m: f"[{m.group(1).strip()}]", seg)
    seg = _replace_tex_unary_macro(seg, ("eqref",), lambda n, a: f"({a.strip()})")
    seg = _replace_tex_unary_macro(seg, ("ref", "autoref", "cref", "Cref", "pageref"), lambda n, a: f"[{a.strip()}]")
    seg = _replace_tex_unary_macro(seg, ("textbf", "mathbf"), lambda n, a: f"**{a.strip()}**" if a.strip() else "")
    seg = _replace_tex_unary_macro(seg, ("textit", "emph"), lambda n, a: f"*{a.strip()}*" if a.strip() else "")
    seg = _replace_tex_unary_macro(seg, ("textnormal", "textrm", "textsf", "textup", "textsc", "text"), lambda n, a: a)
    seg = _replace_tex_unary_macro(seg, ("texttt", "url"), lambda n, a: f"`{a.strip()}`" if "`" not in a else a.strip())
    seg = _replace_tex_unary_macro(seg, ("footnote",), lambda n, a: (" (" + re.sub(r"\s+", " ", a).strip() + ")") if a.strip() else "")
    # Non-breaking space ~ -> space (outside math)
    seg = re.sub(r"(?<!\\)~", " ", seg)
    # Common escaped punctuation outside math (keep \$ escaped so inline math regex stays safe)
    seg = seg.replace(r"\%", "%").replace(r"\&", "&").replace(r"\_", "_").replace(r"\#", "#")
    seg = seg.replace(r"\textdegree", "°").replace(r"\textendash", "–").replace(r"\textemdash", "—")
    seg = seg.replace(r"``", "“").replace(r"''", "”")
    seg = re.sub(r"\\par\b", "\n\n", seg)
    return seg


def _clean_tex_inline_macros(text: str) -> str:
    """Apply `_clean_tex_prose_segment` while strictly preserving $$...$$, $...$, and fenced code blocks."""
    token_re = re.compile(r"```.*?```|\$\$.*?\$\$|(?<![\\$])\$(?!\$)(?:\\[^\r\n]|[^\\$\r\n])+?\$(?!\$)", re.DOTALL)
    slots: list[str] = []

    def _stash(m: re.Match[str]) -> str:
        idx = len(slots)
        slots.append(m.group(0))
        return f"\x00TEXM{idx}\x00"

    stashed = token_re.sub(_stash, text)
    cleaned = _clean_tex_prose_segment(stashed)
    for idx, val in enumerate(slots):
        cleaned = cleaned.replace(f"\x00TEXM{idx}\x00", val)
    return cleaned


def _split_tex_balanced(text: str, sep: str) -> list[str]:
    """Split `text` on unescaped `sep` outside `{...}` braces and inline `$...$` math."""
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    in_math = False
    i = 0
    n = len(text)
    slen = len(sep)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            if sep == "\\\\" and depth == 0 and not in_math and text.startswith("\\\\", i):
                items.append("".join(buf))
                buf = []
                i += 2
                # Skip optional row spacing like [2mm]
                i = _skip_tex_opt_arg(text, i)
                continue
            buf.append(text[i:i + 2])
            i += 2
            continue
        if ch == "$":
            in_math = not in_math
            buf.append(ch)
            i += 1
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
            continue
        if sep != "\\\\" and depth == 0 and not in_math and text.startswith(sep, i):
            items.append("".join(buf))
            buf = []
            i += slen
            continue
        buf.append(ch)
        i += 1
    items.append("".join(buf))
    return items


def _clean_tex_table_cell(raw_cell: str) -> list[str]:
    """Clean one tabular cell, expanding `\\multicolumn{n}{spec}{content}` into `n` cells."""
    s = raw_cell.strip()
    m_mc = re.match(r"^\\multicolumn\{(\d+)\}\s*", s)
    if m_mc:
        span = max(1, min(int(m_mc.group(1)), 12))
        pos = _read_tex_braced(s, m_mc.end())
        if pos is not None:
            content_grp = _read_tex_braced(s, pos[1])
            if content_grp is not None:
                inner_cells = _clean_tex_table_cell(content_grp[0])
                return [inner_cells[0]] + [""] * (span - 1)
    # Unwrap \multirow[vpos]{n}[fixup]{width}[vmove]{content}
    m_mr = re.match(r"^\\multirow\b", s)
    if m_mr:
        p = _skip_tex_opt_arg(s, m_mr.end())
        g_num = _read_tex_braced(s, p)
        if g_num:
            p = _skip_tex_opt_arg(s, g_num[1])
            g_w = _read_tex_braced(s, p)
            if g_w:
                p = _skip_tex_opt_arg(s, g_w[1])
                g_c = _read_tex_braced(s, p)
                if g_c:
                    s = g_c[0].strip()
    s = re.sub(r"\\(?:rule)(?:\[[^\]]*\])?\{[^{}]*\}\{[^{}]*\}", "", s)
    s = re.sub(r"\\boldmath\b", "", s)
    s = _clean_tex_inline_macros(s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"(?<!\\)\|", r"\\|", s)
    return [s]


def _convert_tex_tabular_to_md(tabular_body: str) -> str:
    """Convert the inner body of a LaTeX `tabular` environment into a Markdown pipe table."""
    # Remove rule commands before splitting rows
    cleaned = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|addlinespace)(?:\[[^\]]*\])?", "", tabular_body)
    cleaned = re.sub(r"\\specialrule\{[^{}]*\}\{[^{}]*\}\{[^{}]*\}", "", cleaned)
    cleaned = re.sub(r"\\cmidrule(?:\([^)]*\))?\{[^}]*\}", "", cleaned)
    cleaned = re.sub(r"\\cline\{[^}]*\}", "", cleaned)
    raw_rows = _split_tex_balanced(cleaned, "\\\\")
    rows: list[list[str]] = []
    for rr in raw_rows:
        rr_s = rr.strip()
        if not rr_s:
            continue
        raw_cells = _split_tex_balanced(rr_s, "&")
        expanded: list[str] = []
        for rc in raw_cells:
            expanded.extend(_clean_tex_table_cell(rc))
        if any(c.strip() for c in expanded):
            rows.append(expanded)
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    padded = [r + [""] * (ncols - len(r)) for r in rows]
    header = padded[0]
    sep = ["---"] * ncols
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for r in padded[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _clean_tex_longtable_body(inner: str) -> tuple[str, str]:
    """Extract caption and clean repeated header/footer markers from a `longtable` inner body."""
    cap_clean = ""
    m_cap = re.search(r"\\caption\b", inner)
    if m_cap:
        cap_pos = _skip_tex_opt_arg(inner, m_cap.end())
        g_cap = _read_tex_braced(inner, cap_pos)
        if g_cap:
            cap_clean = re.sub(r"\s+", " ", _clean_tex_inline_macros(g_cap[0])).strip()
            end_cap = g_cap[1]
            # Strip trailing \label{...} and optional \\ row break right after caption
            while True:
                ws_m = re.match(r"[^\S\r\n]*", inner[end_cap:])
                cur = end_cap + (len(ws_m.group(0)) if ws_m else 0)
                if inner.startswith(r"\label", cur):
                    lbl_g = _read_tex_braced(inner, cur + 6)
                    if lbl_g:
                        end_cap = lbl_g[1]
                        continue
                break
            tail_m = re.match(r"[^\S\r\n]*(?:\\\\(?:\[[^\]]*\])?)?[^\S\r\n]*\n?", inner[end_cap:])
            if tail_m:
                end_cap += len(tail_m.group(0))
            inner = inner[:m_cap.start()] + inner[end_cap:]
    # Drop duplicate headers and repeated/last-page footers cleanly.
    # In LaTeX longtable, \endfirsthead / \endhead / \endfoot / \endlastfoot delimit
    # repeated sections before the main table body.
    m_fh = re.search(r"\\endfirsthead\b", inner)
    m_hd = re.search(r"\\endhead\b", inner)
    m_ft = re.search(r"\\endfoot\b", inner)
    m_lf = re.search(r"\\endlastfoot\b", inner)
    markers = [m for m in (m_fh, m_hd, m_ft, m_lf) if m is not None]
    if markers:
        body_start = max(m.end() for m in markers)
        if m_fh is not None:
            head_end = m_fh.start()
        elif m_hd is not None:
            head_end = m_hd.start()
        else:
            head_end = None
        if head_end is not None and head_end < body_start:
            inner = inner[:head_end] + inner[body_start:]
        else:
            inner = inner[body_start:]
    inner = re.sub(r"\\label\{[^{}]*\}", "", inner)
    return cap_clean, _convert_tex_tabular_to_md(inner)


def _extract_tabular_block(body: str) -> str | None:
    """Find the first `\\begin{tabular[*]|tabularx|longtable}` ... `\\end{...}` inside `body`, skipping spec args."""
    m = re.search(r"\\begin\{(tabular\*?|tabularx|longtable)\}", body)
    if not m:
        return None
    env = m.group(1)
    pos = m.end()
    if env in ("tabular*", "tabularx"):
        g_w = _read_tex_braced(body, pos)
        if g_w:
            pos = g_w[1]
    pos = _skip_tex_opt_arg(body, pos)
    g_spec = _read_tex_braced(body, pos)
    if g_spec:
        pos = g_spec[1]
    end_m = re.search(rf"\\end\{{{re.escape(env)}\}}", body[pos:])
    if not end_m:
        return None
    inner = body[pos:pos + end_m.start()]
    if env == "longtable":
        _, md = _clean_tex_longtable_body(inner)
        return md
    return _convert_tex_tabular_to_md(inner)


def _clean_tex_display_math(text: str) -> str:
    """Normalize LaTeX display math environments and `\\[...\\]` into standalone `$$ ... $$` blocks."""
    def _format_eq(env: str, raw_body: str) -> str:
        body = raw_body.strip()
        tag_val = ""
        m_tag = re.search(r"\\tag\*?\{([^{}]+)\}", body)
        if m_tag:
            tag_val = m_tag.group(1).strip()
        body = re.sub(r"\\label\{[^{}]*\}", "", body)
        body = re.sub(r"\\(?:nonumber|notag)\b", "", body)
        body = re.sub(r"\\tag\*?\{[^{}]*\}", "", body)
        body = _replace_tex_binary_macro(body, ("textcolor",), lambda n, a, b: b)
        body = re.sub(r"\\\\\[[^\]]*\]", r"\\\\", body)
        body = body.strip()
        if not body:
            return ""
        base_env = env.rstrip("*")
        if base_env in ("align", "gather", "multline", "eqnarray") and not re.search(r"\\begin\{(?:aligned|gathered|split)\}", body):
            inner_env = "gathered" if base_env in ("gather", "multline") else "aligned"
            if "\\\\" in body or "&" in body:
                body = f"\\begin{{{inner_env}}}\n{body}\n\\end{{{inner_env}}}"
        suffix = f" ({tag_val})" if tag_val and re.fullmatch(r"[A-Za-z0-9.\-]+", tag_val) else ""
        return f"\n\n$$\n{body}\n$${suffix}\n\n"

    env_pat = re.compile(
        r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?)\}(.*?)\\end\{\1\}",
        re.DOTALL,
    )
    text = env_pat.sub(lambda m: _format_eq(m.group(1), m.group(2)), text)
    text = re.sub(r"\\\[(.*?)\\\]", lambda m: _format_eq("equation*", m.group(1)), text, flags=re.DOTALL)
    return text


def _clean_tex_tables(text: str) -> str:
    """Convert `\\begin{table}` and standalone `\\begin{tabular}` environments into Markdown pipe tables."""
    tbl_idx = 0
    table_re = re.compile(r"\\begin\{(table\*?)\}(?:(?!\\begin\{table\*?\}).)*?\\end\{\1\}", re.DOTALL)

    def _repl_table(m: re.Match[str]) -> str:
        nonlocal tbl_idx
        tbl_idx += 1
        block = m.group(0)
        cap_raw = _extract_tex_command_arg(block, "caption", skip_opt=True)
        cap_clean = re.sub(r"\s+", " ", _clean_tex_inline_macros(cap_raw or "")).strip()
        md_tbl = _extract_tabular_block(block)
        if not md_tbl:
            return f"\n\nTable {tbl_idx}. {cap_clean}\n\n" if cap_clean else ""
        parts: list[str] = []
        if cap_clean:
            parts.append(f"Table {tbl_idx}. {cap_clean}")
        parts.append(md_tbl)
        return "\n\n" + "\n\n".join(parts) + "\n\n"

    text = table_re.sub(_repl_table, text)

    # Also convert any standalone tabular / tabularx / longtable outside \begin{table}
    search_pos = 0
    while True:
        m = re.search(r"\\begin\{(tabular\*?|tabularx|longtable)\}", text[search_pos:])
        if not m:
            break
        start_abs = search_pos + m.start()
        env = m.group(1)
        pos = search_pos + m.end()
        if env in ("tabular*", "tabularx"):
            g_w = _read_tex_braced(text, pos)
            if g_w:
                pos = g_w[1]
        pos = _skip_tex_opt_arg(text, pos)
        g_spec = _read_tex_braced(text, pos)
        if g_spec:
            pos = g_spec[1]
        end_m = re.search(rf"\\end\{{{re.escape(env)}\}}", text[pos:])
        if not end_m:
            search_pos = pos
            continue
        end_abs = pos + end_m.end()
        inner = text[pos:pos + end_m.start()]
        if env == "longtable":
            cap_clean, md_tbl = _clean_tex_longtable_body(inner)
            if cap_clean or md_tbl:
                tbl_idx += 1
            parts_lt: list[str] = []
            if cap_clean:
                parts_lt.append(f"Table {tbl_idx}. {cap_clean}")
            if md_tbl:
                parts_lt.append(md_tbl)
            if not parts_lt:
                search_pos = end_abs
                continue
            repl = "\n\n" + "\n\n".join(parts_lt) + "\n\n"
        else:
            md_tbl = _convert_tex_tabular_to_md(inner)
            if not md_tbl:
                search_pos = end_abs
                continue
            repl = f"\n\n{md_tbl}\n\n"
        text = text[:start_abs] + repl + text[end_abs:]
        search_pos = start_abs + len(repl)
    return text


_TEX_FIG_ENV_RE = re.compile(r"\\begin\{(figure\*?)\}(?:(?!\\begin\{figure\*?\}).)*?\\end\{\1\}", re.DOTALL)
_TEX_INCLUDEGRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^{}\n]+)\}")


def _clean_tex_figures(text: str) -> str:
    """Replace `\\begin{figure}...\\end{figure}` raw TeX with clean `Fig. N. <caption>` paragraphs."""
    fig_idx = 0

    def _repl_fig(m: re.Match[str]) -> str:
        nonlocal fig_idx
        block = m.group(0)
        cap_raw = _extract_tex_command_arg(block, "caption", skip_opt=True)
        has_img = bool(_TEX_INCLUDEGRAPHICS_RE.search(block))
        if not has_img and not cap_raw:
            return ""
        fig_idx += 1
        cap_clean = re.sub(r"\s+", " ", _clean_tex_inline_macros(cap_raw or "")).strip()
        if cap_clean:
            return f"\n\nFig. {fig_idx}. {cap_clean}\n\n"
        return f"\n\nFig. {fig_idx}.\n\n"

    text = _TEX_FIG_ENV_RE.sub(_repl_fig, text)
    # Clean any stray orphaned \begin{figure} (e.g. from commented-out \end{figure})
    text = re.sub(r"^\s*\\(?:begin|end)\{figure\*?\}(?:\[[^\]]*\])?\s*$", "", text, flags=re.MULTILINE)
    # Clean standalone \includegraphics outside figure environments
    text = _TEX_INCLUDEGRAPHICS_RE.sub("", text)
    return text


def _parse_tex_graphicspath(text: str) -> list[str]:
    dirs: list[str] = []
    for m in re.finditer(r"\\graphicspath\b", text):
        grp = _read_tex_braced(text, m.end())
        if not grp:
            continue
        for dm in re.finditer(r"\{([^{}]+)\}", grp[0]):
            d = dm.group(1).strip().strip("/")
            if d and d not in dirs:
                dirs.append(d)
    return dirs


def _resolve_tex_image_path(root: Path, tex_dir: Path, graphics_paths: list[str], raw_target: str) -> Path | None:
    tgt = raw_target.strip().replace("\\", "/")
    if tgt.startswith("./"):
        tgt = tgt[2:]
    if not tgt:
        return None
    has_ext = Path(tgt).suffix.lower() in IMAGE_EXTS
    name_cands = [tgt] if has_ext else [tgt + ext for ext in (".png", ".jpg", ".jpeg", ".webp", ".svg", ".tif", ".tiff", ".pdf")] + [tgt]
    search_bases: list[Path] = [tex_dir]
    for gp in graphics_paths:
        search_bases.append(tex_dir / gp)
        search_bases.append(root / gp)
    search_bases.append(root)
    for base in search_bases:
        for nc in name_cands:
            cand = base / nc
            if is_path_within(cand, root) and cand.is_file() and cand.suffix.lower() in IMAGE_EXTS:
                return cand.resolve()
    return None


def discover_tex_figures(root: Path, tex_entry: FileEntry, raw_tex: str) -> list[FigureItem]:
    """Discover real image files referenced by `\\includegraphics` inside active (uncommented) LaTeX figures."""
    stripped = strip_tex_comments(raw_tex)
    if r"\begin{document}" in stripped:
        preamble, _, body_and_end = stripped.partition(r"\begin{document}")
        graphics_paths = _parse_tex_graphicspath(preamble) + _parse_tex_graphicspath(body_and_end)
        body = body_and_end.split(r"\end{document}", 1)[0]
    else:
        graphics_paths = _parse_tex_graphicspath(stripped)
        body = stripped

    root_resolved = root.resolve()
    tex_dir = tex_entry.abs_path.parent
    discovered: list[FigureItem] = []
    fig_idx = 0

    for m in _TEX_FIG_ENV_RE.finditer(body):
        block = m.group(0)
        cap_raw = _extract_tex_command_arg(block, "caption", skip_opt=True)
        img_targets = [im.group(1).strip() for im in _TEX_INCLUDEGRAPHICS_RE.finditer(block)]
        if not img_targets and not cap_raw:
            continue
        fig_idx += 1
        cap_clean = re.sub(r"\s+", " ", _clean_tex_inline_macros(cap_raw or "")).strip()
        resolved_paths: list[Path] = []
        seen_paths: set[Path] = set()
        for tgt in img_targets:
            rp = _resolve_tex_image_path(root_resolved, tex_dir, graphics_paths, tgt)
            if rp and rp not in seen_paths:
                seen_paths.add(rp)
                resolved_paths.append(rp)
        for p_idx, rp in enumerate(resolved_paths):
            try:
                rel = rp.relative_to(root_resolved).as_posix()
                st = rp.stat()
            except (ValueError, OSError):
                continue
            ext = rp.suffix.lower()
            panel = chr(ord("a") + p_idx) if len(resolved_paths) > 1 and p_idx < 26 else ""
            label = f"Fig. {fig_idx}{panel}"
            sort_key = (0, (fig_idx, 0), panel)
            discovered.append(
                FigureItem(
                    label=label,
                    sort_key=sort_key,
                    rel_path=rel,
                    abs_path=rp,
                    size=st.st_size,
                    mtime=st.st_mtime,
                    previewable=(ext != ".pdf" and st.st_size <= MAX_PREVIEW_IMAGE_BYTES),
                    format_tag=ext.lstrip(".").upper(),
                    caption_text=cap_clean,
                )
            )
    return discovered


_TEX_CODE_BEGIN_RE = re.compile(r"\\begin\{(verbatim\*?|lstlisting|minted)\}")


def _is_tex_commented_out(text: str, pos: int) -> bool:
    """Return True if an unescaped `%` appears earlier on the same line as `pos`."""
    line_start = text.rfind("\n", 0, pos) + 1
    i = line_start
    while i < pos:
        if text[i] == "\\" and i + 1 < pos:
            i += 2
            continue
        if text[i] == "%":
            return True
        i += 1
    return False


def _stash_tex_code_blocks(raw_tex: str) -> tuple[str, list[str]]:
    """Convert verbatim/lstlisting/minted blocks to fenced Markdown placeholders before comment stripping."""
    slots: list[str] = []
    out: list[str] = []
    pos = 0
    while True:
        m = _TEX_CODE_BEGIN_RE.search(raw_tex, pos)
        if not m:
            out.append(raw_tex[pos:])
            break
        if _is_tex_commented_out(raw_tex, m.start()):
            out.append(raw_tex[pos:m.end()])
            pos = m.end()
            continue
        env = m.group(1)
        body_start = m.end()
        lang = ""
        if env in ("lstlisting", "minted"):
            opt_end = _skip_tex_opt_arg(raw_tex, body_start)
            if opt_end > body_start:
                opt_txt = raw_tex[body_start:opt_end]
                m_lang = re.search(r"\blanguage\s*=\s*([A-Za-z0-9_+#-]+)", opt_txt, re.IGNORECASE)
                if m_lang:
                    lang = m_lang.group(1).lower()
                body_start = opt_end
            if env == "minted":
                g_lang = _read_tex_braced(raw_tex, body_start)
                if g_lang:
                    lang = re.sub(r"[^A-Za-z0-9_+#-]", "", g_lang[0].strip()).lower()
                    body_start = g_lang[1]
        end_tag = f"\\end{{{env}}}"
        end_pos = raw_tex.find(end_tag, body_start)
        if end_pos == -1:
            out.append(raw_tex[pos:m.end()])
            pos = m.end()
            continue
        code = raw_tex[body_start:end_pos].strip("\r\n")
        fence_len = 3
        while "`" * fence_len in code:
            fence_len += 1
        fence = "`" * fence_len
        idx = len(slots)
        slots.append(f"{fence}{lang}\n{code}\n{fence}" if code else f"{fence}{lang}\n{fence}")
        out.append(raw_tex[pos:m.start()])
        out.append(f"\n\n\x00TEXCODE{idx}\x00\n\n")
        pos = end_pos + len(end_tag)
    return "".join(out), slots


def clean_tex_source(raw_tex: str) -> str:
    """Clean raw (optionally \\input-expanded) LaTeX into structured Markdown-like text for reading and diffing."""
    text, code_slots = _stash_tex_code_blocks(raw_tex)
    text = strip_tex_comments(text)
    title_line = ""
    if r"\begin{document}" in text:
        preamble, _, body = text.partition(r"\begin{document}")
        raw_title = _extract_tex_command_arg(preamble, "title", skip_opt=True)
        if raw_title:
            cleaned_t = re.sub(r"\\thanks\{[^{}]*\}", "", raw_title)
            cleaned_t = cleaned_t.replace("\\\\", " ")
            cleaned_t = re.sub(r"\s+", " ", _clean_tex_inline_macros(cleaned_t)).strip()
            if cleaned_t:
                title_line = f"# {cleaned_t}\n\n"
        text = body
    if r"\end{document}" in text:
        text = text.split(r"\end{document}", 1)[0]

    # Normalize \section[short]{Long}\label{...} headings cleanly
    text = re.sub(
        r"^(\\(?:chapter|(?:sub)*section|paragraph)\*?)\[[^\]]*\]\{",
        r"\1{",
        text,
        flags=re.MULTILINE,
    )
    text = _clean_tex_display_math(text)
    text = _clean_tex_tables(text)
    text = _clean_tex_figures(text)
    text = _clean_tex_inline_macros(text)
    for idx, block in enumerate(code_slots):
        text = text.replace(f"\x00TEXCODE{idx}\x00", block)
    # Collapse excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return title_line + text


def read_manuscript_text_with_reason(
    root: Path, path: Path, used_deps: set[str] | None = None
) -> tuple[str | None, dict[str, Any] | None]:
    """Unified safe manuscript text reader returning (text, failure_detail)."""
    ext = path.suffix.lower()
    if ext == ".docx":
        return extract_docx_text_with_reason(path)
    if ext == ".tex":
        txt = read_tex_with_includes(root, path, used_deps=used_deps)
    else:
        txt = safe_read_text(path)
    if txt is not None:
        return txt, None
    limit_mib = MAX_TEXT_READ_BYTES // (1024 * 1024)
    try:
        st = path.stat()
    except OSError:
        return None, {
            "code": "io_error",
            "reason": "原稿文件不存在或无法读取",
            "next_step": "请检查路径是否移动或删除，必要时通过 --manuscript / --baseline 重新指定",
            "size_bytes": None,
            "limit_bytes": MAX_TEXT_READ_BYTES,
        }
    if st.st_size > MAX_TEXT_READ_BYTES:
        mb = st.st_size / (1024 * 1024)
        return None, {
            "code": "size_limit_exceeded",
            "reason": f"文本文件体积 {mb:.1f} MiB 超过 {limit_mib} MiB 读取上限",
            "next_step": "请精简或拆分过大的文本稿件后重新扫描",
            "size_bytes": st.st_size,
            "limit_bytes": MAX_TEXT_READ_BYTES,
        }
    return None, {
        "code": "io_error",
        "reason": "无法读取原稿正文（可能编码异常或被占用）",
        "next_step": "请确认文件为可读 UTF-8/UTF-16/GBK 文本并检查读取权限后重扫",
        "size_bytes": st.st_size,
        "limit_bytes": MAX_TEXT_READ_BYTES,
    }


def read_manuscript_text(root: Path, path: Path, used_deps: set[str] | None = None) -> str | None:
    """Unified safe manuscript text reader across Markdown, multi-file LaTeX, plain text, and DOCX."""
    text, _ = read_manuscript_text_with_reason(root, path, used_deps=used_deps)
    return text


def diagnose_manuscript_read_failure(root: Path, path: Path) -> dict[str, Any]:
    """Classify why a manuscript file failed to produce readable text, with actionable next step."""
    _, detail = read_manuscript_text_with_reason(root, path)
    if detail is not None:
        return detail
    return {
        "code": "active_unreadable",
        "reason": "文稿读取受限（可能超大小上限或格式损坏）",
        "next_step": "请检查原稿状态或通过 --manuscript / --baseline 重新指定可读稿件",
        "size_bytes": None,
        "limit_bytes": None,
    }


def detect_lang_and_count(text: str, name: str) -> tuple[str, int]:
    sample = text[:3000]
    cjk_chars = len(CJK_RE.findall(sample))
    non_ws = len(re.sub(r"\s+", "", sample)) or 1
    cjk_ratio = cjk_chars / non_ws
    lower = name.lower()
    if cjk_ratio >= 0.15 or "_zh" in lower or "-zh" in lower or "中文" in name:
        total_cjk = len(CJK_RE.findall(text))
        total_en = len(re.findall(r"[A-Za-z0-9]+", text))
        return "zh", total_cjk + total_en
    words = len(re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", text))
    return "en", words


def extract_version(stem: str) -> int | None:
    for pat in VERSION_PATTERNS:
        m = pat.search(stem)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                pass
    return None


def compute_family_key(rel_path: str) -> str:
    p = Path(rel_path)
    stem = p.stem.lower()
    stem = re.sub(r"(?:^|[_\-\s])v\d{1,3}(?=[_\-\s.]|$)", "", stem)
    stem = re.sub(r"(?:^|[_\-\s])rev\d{1,3}(?=[_\-\s.]|$)", "", stem)
    stem = re.sub(r"第\d{1,2}版", "", stem)
    stem = re.sub(r"(?:_|-|\s)?20\d{2}[-_]?\d{2}[-_]?\d{2}", "", stem)
    stem = re.sub(r"[_\-\s]+(final|draft|clean|改|修改稿|初稿|终稿|定稿)$", "", stem)
    stem = re.sub(r"[_\-\s]+", "_", stem).strip("_")
    parent = p.parent.as_posix().lower()
    return f"{parent}/{stem}{p.suffix.lower()}"


def is_noise_path(rel_path: str) -> bool:
    p = Path(rel_path)
    name_low = p.name.lower()
    if name_low in NOISE_FILENAMES:
        return True
    if any(name_low.startswith(pref) for pref in NOISE_PREFIXES):
        return True
    parts_low = [part.lower() for part in p.parts[:-1]]
    if any(part in NOISE_DIR_HINTS for part in parts_low):
        return True
    if p.suffix.lower() in {".py", ".sh", ".ps1", ".bat", ".json", ".jsonl", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".log"}:
        return True
    return False


def is_backup_name(name: str) -> bool:
    return any(pat.search(name) for pat in BACKUP_PATTERNS)


def strip_md_inline(text: str) -> str:
    text = re.sub(r"^>\s+", "", text)
    text = re.sub(r"\\([*_`\[\]])", r"\1", text)
    text = re.sub(r"\\\s*$", "", text, flags=re.MULTILINE)
    text = INLINE_MATH_RE.sub(r"\1", text).replace(r"\$", "$")
    text = text.replace(r"\to", "→")
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*\s][^*]*?)\*", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


_PANDOC_ATTR_RE = re.compile(r"\s*\{(?:[.#][A-Za-z0-9_:\-]+)(?:\s+[^{}\n]*)?\}")


def clean_md_for_review(text: str) -> str:
    """Strip HTML comments, Pandoc/Manubot attribute blocks, and normalize LaTeX display math outside fenced code blocks."""
    fence_re = re.compile(r"(```.*?```|~~~.*?~~~)", re.DOTALL)
    parts = fence_re.split(text)
    out: list[str] = []
    for idx, seg in enumerate(parts):
        if idx % 2 == 1:
            out.append(seg)
            continue
        seg = re.sub(r"<!--.*?-->", "", seg, flags=re.DOTALL)
        seg = _clean_tex_display_math(seg)
        math_slots: list[str] = []
        def _stash_m(m: re.Match[str]) -> str:
            math_slots.append(m.group(0))
            return f"\x00MDM{len(math_slots) - 1}\x00"
        seg = re.sub(r"\$\$.*?\$\$|(?<![\\$])\$(?!\$)(?:\\[^\r\n]|[^\\$\r\n])+?\$(?!\$)", _stash_m, seg, flags=re.DOTALL)
        seg = _PANDOC_ATTR_RE.sub("", seg)
        for mi, mv in enumerate(math_slots):
            seg = seg.replace(f"\x00MDM{mi}\x00", mv)
        out.append(seg)
    return "".join(out)


def clean_md_source(text: str) -> str:
    """Clean raw markdown escape artifacts before tokenization so reading/diff surfaces never leak raw tokens."""
    out = re.sub(r"^>\s+", "", text)
    out = re.sub(r"\\([*_`\[\]])", r"\1", out)
    out = re.sub(r"\\\s*$", "", out, flags=re.MULTILINE)
    out = re.sub(r"`([^`\n]+)`", r"\1", out)
    out = re.sub(r"\$([^$\n]+)\$", lambda m: m.group(1).replace(r"\to", "→"), out)
    return out


def render_inline_md(escaped_text: str) -> str:
    out = re.sub(r"^&gt;\s+", "", escaped_text)
    out = re.sub(r"\\([*_`\[\]])", r"\1", out)
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<!\*)\*([^*\s\n][^*\n]*?[^*\s\n])\*(?!\*)", r"<em>\1</em>", out)
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\^\{([^}\n]{1,12})\}", r"<sup>\1</sup>", out)
    out = re.sub(r"_\{([^}\n]{1,12})\}", r"<sub>\1</sub>", out)
    return out


def render_asset_bytes(path: Path, variant: str = "full") -> tuple[bytes, str] | None:
    """Render an image asset to bytes for /api/asset (supports Pillow resize/TIFF->JPEG or raw passthrough)."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        return None
    if ext == ".svg":
        try:
            return path.read_bytes(), "image/svg+xml"
        except OSError:
            return None

    max_dim = 320 if variant == "thumb" else 1400
    quality = 76 if variant == "thumb" else 84
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as img:
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                rgb = bg
            else:
                rgb = img.convert("RGB")
            rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            return buf.getvalue(), "image/jpeg"
    except Exception:
        pass

    if ext in {".tif", ".tiff"}:
        return None
    try:
        raw = path.read_bytes()
        mime, _ = mimetypes.guess_type(str(path))
        return raw, (mime or "image/png")
    except OSError:
        return None


def encode_image_data_uri(path: Path, max_dim: int, quality: int = 82) -> str | None:
    ext = path.suffix.lower()
    if ext == ".pdf":
        return None
    if ext == ".svg":
        try:
            raw = path.read_bytes()
            if len(raw) <= 350 * 1024:
                return "data:image/svg+xml;base64," + base64.b64encode(raw).decode("ascii")
        except OSError:
            return None
        return None

    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as img:
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                rgb = bg
            else:
                rgb = img.convert("RGB")
            rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        pass

    if ext in {".tif", ".tiff"}:
        return None
    try:
        raw = path.read_bytes()
        if len(raw) <= 350 * 1024:
            mime, _ = mimetypes.guess_type(str(path))
            mime = mime or "image/png"
            return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
    except OSError:
        return None
    return None


# =============================================================================
# 1. Directory Scanner
# =============================================================================


def scan_directory(root: Path) -> list[FileEntry]:
    entries: list[FileEntry] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            d
            for d in dirnames
            if d not in SKIP_DIRS and not (d.startswith(".") and d != ".bak")
        ]
        cur_dir = Path(dirpath)
        for fname in filenames:
            abs_p = cur_dir / fname
            if abs_p.is_symlink() and not is_path_within(abs_p, root):
                continue
            try:
                st = abs_p.stat()
            except OSError:
                continue
            rel = abs_p.relative_to(root).as_posix()
            ext = abs_p.suffix.lower()
            entries.append(
                FileEntry(
                    abs_path=abs_p,
                    rel_path=rel,
                    name=fname,
                    stem=abs_p.stem,
                    ext=ext,
                    size=st.st_size,
                    mtime=st.st_mtime,
                    version=extract_version(abs_p.stem),
                    family_key=compute_family_key(rel),
                    is_noise=is_noise_path(rel),
                    is_text=ext in TEXT_EXTS,
                )
            )
    return entries


# =============================================================================
# 2. Optional Writing-Workflow Metadata Adapter
# =============================================================================


def parse_writing_metadata(root: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "venue": None,
        "anchor_en": None,
        "anchor_zh": None,
        "prev_en": None,
        "prev_zh": None,
        "figure_dir": None,
        "companions": [],
        "decisions": [],
        "referenced_names": set(),
        "missing_anchors": [],
    }

    index_path = resolve_safe_in_root(root, "outputs/INDEX.md")
    index_text = safe_read_text(index_path) if index_path and index_path.is_file() else None
    if index_text:
        for tick in re.findall(r"`([^`\n]+)`", index_text):
            cleaned = tick.strip().replace("\\", "/")
            if "/" in cleaned or "." in cleaned:
                meta["referenced_names"].add(Path(cleaned.rstrip("/")).name.lower())

        m_sec = re.search(r"##\s*主稿入口.*$", index_text, re.DOTALL)
        if m_sec:
            for line in m_sec.group(0).splitlines():
                tick_matches = [
                    (m.start(), m.group(1).strip().replace("\\", "/"))
                    for m in re.finditer(r"`([^`\n]+)`", line)
                ]
                ticks = [t for _, t in tick_matches]
                if not ticks:
                    continue
                low_line = line.lower()
                m_prev_marker = re.search(r"(?:上版|上一版|对照)", line)
                prev_marker_pos = m_prev_marker.start() if m_prev_marker else None
                if "日常" in line or "唯一入口" in line or "主稿" in line:
                    for pos, t in tick_matches:
                        cand = resolve_safe_in_root(root, t)
                        is_prev_ref = prev_marker_pos is not None and pos > prev_marker_pos
                        if cand and cand.is_file() and (cand.suffix.lower() in TEXT_EXTS or cand.suffix.lower() == ".docx"):
                            txt = read_manuscript_text(root, cand) or ""
                            real_lang, _ = detect_lang_and_count(txt, cand.name)
                            slot = "anchor_zh" if real_lang == "zh" else "anchor_en"
                            prev_slot = "prev_zh" if real_lang == "zh" else "prev_en"
                            if is_prev_ref:
                                if meta[prev_slot] is None:
                                    meta[prev_slot] = cand.relative_to(root).as_posix()
                            elif meta[slot] is None:
                                meta[slot] = cand.relative_to(root).as_posix()
                        elif not is_prev_ref and (Path(t).suffix.lower() in TEXT_EXTS or Path(t).suffix.lower() == ".docx"):
                            if t not in meta["missing_anchors"]:
                                meta["missing_anchors"].append(t)
                elif "中文" in line and ("审阅" in line or "入口" in line):
                    for pos, t in tick_matches:
                        cand = resolve_safe_in_root(root, t)
                        is_prev_ref = prev_marker_pos is not None and pos > prev_marker_pos
                        if cand and cand.is_file() and (cand.suffix.lower() in TEXT_EXTS or cand.suffix.lower() == ".docx"):
                            if is_prev_ref:
                                if meta["prev_zh"] is None:
                                    meta["prev_zh"] = cand.relative_to(root).as_posix()
                            elif meta["anchor_zh"] is None:
                                meta["anchor_zh"] = cand.relative_to(root).as_posix()
                        elif not is_prev_ref and (Path(t).suffix.lower() in TEXT_EXTS or Path(t).suffix.lower() == ".docx"):
                            if t not in meta["missing_anchors"]:
                                meta["missing_anchors"].append(t)
                elif "图件" in line or "figure" in low_line:
                    for t in ticks:
                        cand = resolve_safe_in_root(root, t.rstrip("/"))
                        if cand and cand.is_dir():
                            meta["figure_dir"] = cand.relative_to(root).as_posix()
                            break
                elif "附件" in line or "supplementary" in low_line:
                    for t in ticks:
                        cand = resolve_safe_in_root(root, t)
                        if cand and cand.is_file() and cand.suffix.lower() in {".md", ".docx", ".pdf"}:
                            meta["companions"].append(("补充材料", cand.relative_to(root).as_posix()))
                            break
                elif "投稿包" in line or "submission" in low_line:
                    for t in ticks:
                        cand = resolve_safe_in_root(root, t.rstrip("/"))
                        if cand and cand.is_file() and cand.suffix.lower() == ".zip":
                            meta["companions"].append(("投稿包", cand.relative_to(root).as_posix()))
                            break
                elif "检阅版" in line or "word" in low_line or "pdf" in low_line:
                    for t in ticks:
                        cand = resolve_safe_in_root(root, t)
                        if cand and cand.is_file() and cand.suffix.lower() in {".docx", ".pdf"}:
                            role = "PDF" if cand.suffix.lower() == ".pdf" else "Word"
                            meta["companions"].append((role, cand.relative_to(root).as_posix()))

    handoff_path = resolve_safe_in_root(root, "MANUSCRIPT-SESSION-HANDOFF.md")
    handoff_text = safe_read_text(handoff_path) if handoff_path and handoff_path.is_file() else None
    task_path = resolve_safe_in_root(root, "TASK_MANAGER.md")
    task_text = safe_read_text(task_path) if task_path and task_path.is_file() else None
    venue_path = resolve_safe_in_root(root, "VENUE-PROFILE.md")
    venue_text = safe_read_text(venue_path) if venue_path and venue_path.is_file() else None

    for doc_text in (handoff_text, task_text, venue_text, index_text):
        if not doc_text:
            continue
        if not meta["venue"]:
            m_venue = re.search(
                r"(?:目标期刊|Venue contract)\s*[：:]\s*\*{0,3}([^(*\n（;；]+?)\*{0,3}(?:\s*[（(]|;|$)",
                doc_text,
            )
            if m_venue:
                meta["venue"] = strip_md_inline(m_venue.group(1)).strip(" -–—")
            else:
                m_cn_j = re.search(r"《([^》\n]{2,28})》", doc_text[:1200])
                if m_cn_j:
                    meta["venue"] = f"《{m_cn_j.group(1)}》"
        for tick in re.findall(r"`([^`\n]+)`", doc_text):
            cleaned = tick.strip().replace("\\", "/")
            if "/" in cleaned or "." in cleaned:
                meta["referenced_names"].add(Path(cleaned.rstrip("/")).name.lower())

    if not meta["figure_dir"]:
        for rel_dir in ("03_图表/终版矢量图", "03_图表/当前图件"):
            cand_dir = resolve_safe_in_root(root, rel_dir)
            if cand_dir and cand_dir.is_dir():
                meta["figure_dir"] = rel_dir
                break

    decisions_task: list[DecisionItem] = []
    if task_text:
        for line in task_text.splitlines():
            m_chk = re.match(r"^\s*[-*]\s*\[\s*\]\s+(.+)$", line)
            if m_chk:
                body = strip_md_inline(m_chk.group(1))
                if len(body) > 160:
                    body = body[:158].rstrip(" ,;，；") + "…"
                decisions_task.append(DecisionItem(title="", body=body))
        if not decisions_task:
            m_next = re.search(r"下一步\s*[：:]\s*(.+)", task_text)
            if m_next:
                for part in re.split(r"[①②③④⑤]", m_next.group(1)):
                    cleaned = strip_md_inline(part).strip("；;。. ")
                    if len(cleaned) >= 6:
                        if len(cleaned) > 160:
                            cleaned = cleaned[:158].rstrip(" ,;，；") + "…"
                        decisions_task.append(DecisionItem(title="", body=cleaned))

    decisions_handoff: list[DecisionItem] = []
    if handoff_text:
        m_open = re.search(
            r"##\s*(?:Open decisions|待决)[^\n]*\n(.*?)(?=\n##\s|\Z)",
            handoff_text,
            re.DOTALL | re.IGNORECASE,
        )
        if m_open:
            decision_lines = m_open.group(1).splitlines()
            item_pat = re.compile(r"^\s*(?:\d+\.|[-*]\s*(?:\[\s*\])?)\s+(.+)$")
        else:
            decision_lines = handoff_text.splitlines()
            item_pat = re.compile(r"^\s*[-*]\s*\[\s*\]\s+(.+)$")
        if True:
            for line in decision_lines:
                m_item = item_pat.match(line)
                if not m_item:
                    continue
                raw = m_item.group(1).strip()
                m_bold = re.match(r"^\*\*([^*]+)\*\*\s*[：:]\s*(.+)$", raw)
                if m_bold:
                    title = strip_md_inline(m_bold.group(1))
                    body = strip_md_inline(m_bold.group(2))
                else:
                    title, body = "", strip_md_inline(raw)
                if len(body) > 160:
                    body = body[:158].rstrip(" ,;，；") + "…"
                decisions_handoff.append(DecisionItem(title=title, body=body))

    if decisions_task and decisions_handoff:
        t_mt = task_path.stat().st_mtime if task_path and task_path.is_file() else 0.0
        h_mt = handoff_path.stat().st_mtime if handoff_path and handoff_path.is_file() else 0.0
        decisions = decisions_task if t_mt >= h_mt else decisions_handoff
    else:
        decisions = decisions_task or decisions_handoff

    meta["decisions"] = decisions[:5]
    return meta


# =============================================================================
# 3. Dual-Track Manuscript Identification & Asset Classification
# =============================================================================


def score_manuscript_candidate(entry: FileEntry, text: str) -> float:
    score = 0.0
    rel_low = entry.rel_path.lower()
    parent_low = Path(rel_low).parent.as_posix() + "/"
    name_low = entry.name.lower()

    if entry.is_noise or is_backup_name(entry.name):
        return -1000.0
    if any(h in parent_low for h in ("versions/", "peer_review/", "bakeoff/", "文献/", "reference/", "references/", "literature/", "投稿包/", "审阅与投稿包/", "output/")):
        score -= 80.0
    if any(h in name_low for h in NON_MANUSCRIPT_NAME_HINTS):
        score -= 90.0
    if any(h in name_low for h in MANUSCRIPT_POSITIVE_HINTS) or (entry.ext == ".tex" and entry.stem.lower().startswith("main")):
        score += 45.0
    if any(h in parent_low for h in ("01_主稿/", "manuscript/", "draft/", "drafts/", "paper/")):
        score += 25.0
    if entry.version is not None:
        score += 18.0 + min(entry.version, 60) * 0.6

    if entry.word_count >= 1500:
        score += 35.0
    elif entry.word_count >= 400:
        score += 18.0
    elif entry.word_count < 150:
        score -= 40.0

    if re.search(r"^#{1,2}\s+(?:Abstract|1\.\s*Introduction|摘要|引言)", text, re.MULTILINE | re.IGNORECASE):
        score += 25.0
    elif entry.ext == ".tex" and re.search(r"\\(?:documentclass|begin\{abstract\}|section\*?\{|input\{|include\{)", text):
        score += 30.0
    return score


def pick_manuscripts(
    root: Path,
    entries: list[FileEntry],
    meta: dict[str, Any],
    manuscript_override: str | None = None,
    baseline_override: str | None = None,
) -> tuple[dict[str, FileEntry], dict[str, FileEntry], dict[str, list[FileEntry]], dict[str, Any]]:
    by_rel = {e.rel_path: e for e in entries}
    scored: dict[str, list[tuple[float, FileEntry]]] = {"en": [], "zh": []}
    words = WordIndex()
    pins = []
    for raw in (manuscript_override, meta.get("anchor_en"), meta.get("anchor_zh"),
                baseline_override, meta.get("prev_en"), meta.get("prev_zh")):
        path = resolve_safe_in_root(root, raw) if raw else None
        if path:
            pins.append(path.relative_to(root).as_posix())

    for e in entries:
        word = e.ext == ".docx"
        if not e.is_text and not word:
            continue
        if word:
            words.counts["docx"] += 1
        if e.rel_path not in pins and (e.is_noise or e.name.startswith("~$") or is_auxiliary(e.rel_path)):
            if word:
                words.counts["excluded_role"] += 1
            continue
        txt = read_manuscript_text(root, e.abs_path)
        if not txt:
            if word:
                fail_detail = diagnose_manuscript_read_failure(root, e.abs_path)
                words.add_unreadable(
                    e.rel_path,
                    code=fail_detail["code"],
                    reason=fail_detail["reason"],
                    next_step=fail_detail["next_step"],
                    size_bytes=fail_detail.get("size_bytes"),
                    limit_bytes=fail_detail.get("limit_bytes"),
                )
            continue
        lang, wc = detect_lang_and_count(txt, e.name)
        e.lang = lang
        e.word_count = wc
        sc = score_manuscript_candidate(e, txt)
        if word:
            words.add(e, txt, sc, e.rel_path in pins)
        elif sc > 0:
            scored[lang].append((sc, e))
    for score, candidate in words.group(pins):
        scored[candidate.lang].append((score, candidate))

    active: dict[str, FileEntry] = {}
    debug_scores: dict[str, Any] = {}
    override_lang: str | None = None

    if manuscript_override:
        cand_path = resolve_safe_in_root(root, manuscript_override)
        if cand_path and cand_path.is_file():
            rel_ov = cand_path.relative_to(root).as_posix()
            ov_entry = by_rel.get(rel_ov)
            if ov_entry is not None:
                txt = read_manuscript_text(root, ov_entry.abs_path) or ""
                ov_entry.lang, ov_entry.word_count = detect_lang_and_count(txt, ov_entry.name)
                override_lang = ov_entry.lang
                active[ov_entry.lang] = ov_entry
                debug_scores[ov_entry.lang] = {"source": "cli-override", "rel": ov_entry.rel_path}

    selection_notices: list[dict[str, Any]] = []
    for missing_rel in meta.get("missing_anchors") or []:
        selection_notices.append({
            "scope": "active",
            "code": "indexed_anchor_missing",
            "rel": missing_rel,
            "message": f"项目索引指向的稿件 {missing_rel} 不存在或已移出目录，已回退自动识别",
            "next_step": "请更新项目索引，或通过 --manuscript <相对路径> 显式指定当前主稿",
        })
    for lang, key in (("en", "anchor_en"), ("zh", "anchor_zh")):
        if lang in active:
            continue
        anchored_rel = meta.get(key)
        if anchored_rel and anchored_rel in by_rel:
            e = by_rel[anchored_rel]
            if e.lang is None:
                txt = read_manuscript_text(root, e.abs_path) or ""
                e.lang, e.word_count = detect_lang_and_count(txt, e.name)
            active[lang] = e
            debug_scores[lang] = {"source": "index", "rel": e.rel_path}
            continue
        if anchored_rel and anchored_rel not in by_rel:
            selection_notices.append({
                "scope": "active",
                "code": "indexed_anchor_missing",
                "rel": anchored_rel,
                "message": f"项目索引指向的稿件 {anchored_rel} 不存在或已移出目录，已回退自动识别",
                "next_step": "请更新项目索引，或通过 --manuscript <相对路径> 显式指定当前主稿",
            })

        cands = scored[lang]
        if cands:
            cands.sort(key=lambda item: (item[0], item[1].version or -1, item[1].mtime), reverse=True)
            best_score, best_entry = cands[0]
            if best_score >= 25.0:
                active[lang] = best_entry
                debug_scores[lang] = {
                    "source": "heuristic",
                    "rel": best_entry.rel_path,
                    "score": round(best_score, 1),
                    "candidates_count": len(cands),
                }

    # Exclude .tex child files already included via \input/\include by another selected master .tex file
    if active:
        included_tex_deps: set[str] = set()
        for e in active.values():
            if e.ext == ".tex":
                deps: set[str] = set()
                read_tex_with_includes(root, e.abs_path, used_deps=deps)
                deps.discard(e.rel_path)
                included_tex_deps |= deps
        if included_tex_deps:
            for lang in list(active.keys()):
                if (
                    active[lang].ext == ".tex"
                    and active[lang].rel_path in included_tex_deps
                    and debug_scores.get(lang, {}).get("source") == "heuristic"
                ):
                    del active[lang], debug_scores[lang]

    # Short-Word fallback: when no standard manuscript passed thresholds at all, fall back to readable non-auxiliary .docx files
    if not active and words.short_candidates:
        words.groups.clear()
        words.edges.clear()
        for e_short, txt_short, sc_short in words.short_candidates:
            words.add(e_short, txt_short, max(sc_short, 25.0), pinned=True)
        fb_scored: dict[str, list[tuple[float, FileEntry]]] = {"en": [], "zh": []}
        for sc_fb, cand_fb in words.group(pins, min_score=None):
            fb_scored[cand_fb.lang].append((sc_fb, cand_fb))
        for lang in ("en", "zh"):
            if fb_scored[lang]:
                fb_scored[lang].sort(key=lambda item: (item[0], item[1].mtime, item[1].word_count), reverse=True)
                best_sc, best_e = fb_scored[lang][0]
                active[lang] = best_e
                debug_scores[lang] = {"source": "heuristic-short-fallback", "rel": best_e.rel_path, "score": round(best_sc, 1)}
                selection_notices.append({
                    "scope": "active",
                    "code": "short_word_fallback",
                    "rel": best_e.rel_path,
                    "message": f"目录内未发现常规篇幅稿件，已按短稿兜底选中 {best_e.rel_path}",
                    "next_step": "如需审阅其他文件，请通过 --manuscript <相对路径> 显式指定",
                })
    meta["selection_notices"] = selection_notices

    unpaired = words.unpaired(active)
    if unpaired and debug_scores[unpaired]["source"] == "heuristic":
        del active[unpaired], debug_scores[unpaired]
    prev_by_lang: dict[str, FileEntry] = {}
    older_by_lang: dict[str, list[FileEntry]] = {}

    baseline_entry: FileEntry | None = None
    baseline_lang: str | None = None
    if baseline_override:
        b_path = resolve_safe_in_root(root, baseline_override)
        if b_path and b_path.is_file():
            b_rel = b_path.relative_to(root).as_posix()
            baseline_entry = by_rel.get(b_rel)
            if baseline_entry is not None:
                if baseline_entry.lang is None:
                    b_txt = read_manuscript_text(root, baseline_entry.abs_path) or ""
                    baseline_entry.lang, _ = detect_lang_and_count(b_txt, baseline_entry.name)
                baseline_lang = baseline_entry.lang

    for lang, curr in active.items():
        idx_prev_rel = meta.get(f"prev_{lang}")
        curr_family_name = Path(curr.family_key).name
        same_dir_siblings = [
            e
            for e in entries
            if e.is_text
            and e.ext == curr.ext
            and e.rel_path != curr.rel_path
            and e.family_key == curr.family_key
            and not is_backup_name(e.name)
        ]
        # Cross-directory fallback (e.g. drafts/paper_v2.md <-> versions/paper_v1.md)
        cross_dir_siblings = [
            e
            for e in entries
            if e.is_text
            and e.ext == curr.ext
            and e.rel_path != curr.rel_path
            and e.family_key != curr.family_key
            and Path(e.family_key).name == curr_family_name
            and not is_backup_name(e.name)
        ]
        siblings = same_dir_siblings + cross_dir_siblings

        earlier: list[FileEntry] = []
        for s in siblings:
            if curr.version is not None and s.version is not None:
                if s.version < curr.version:
                    earlier.append(s)
            elif s.mtime < curr.mtime:
                earlier.append(s)
        earlier.sort(key=lambda e: (e.version if e.version is not None else -1, e.mtime), reverse=True)
        if curr.ext == ".docx":
            earlier = words.versions(lang, curr, debug_scores[lang]["source"])
            if baseline_entry and baseline_entry.rel_path in words.docs:
                # If a pinned baseline is an alias, prefer its exact path.
                digest = words.docs[baseline_entry.rel_path].sha
                earlier = [e for e in earlier if words.docs[e.rel_path].sha != digest]

        chosen_prev: FileEntry | None = None
        if (
            baseline_entry is not None
            and baseline_entry.rel_path != curr.rel_path
            and (
                (override_lang is not None and lang == override_lang)
                or (override_lang is None and (baseline_lang is None or lang == baseline_lang))
            )
        ):
            chosen_prev = baseline_entry
        elif idx_prev_rel and idx_prev_rel in by_rel and idx_prev_rel != curr.rel_path:
            chosen_prev = by_rel[idx_prev_rel]
        elif earlier:
            chosen_prev = earlier[0]

        if chosen_prev:
            prev_by_lang[lang] = chosen_prev
            older_by_lang[lang] = [s for s in earlier if s.rel_path != chosen_prev.rel_path]
        else:
            older_by_lang[lang] = []

    meta["word_index"] = words.summary()
    return active, prev_by_lang, older_by_lang, debug_scores


def collect_companions(
    root: Path,
    entries: list[FileEntry],
    active: dict[str, FileEntry],
    meta: dict[str, Any],
) -> list[CompanionItem]:
    by_rel = {e.rel_path: e for e in entries}
    seen_rels: set[str] = {e.rel_path for e in active.values()}
    items: list[CompanionItem] = []

    def add_rel(role: str, rel: str) -> None:
        if rel in seen_rels or rel not in by_rel:
            return
        e = by_rel[rel]
        seen_rels.add(rel)
        items.append(CompanionItem(role=role, name=e.name, rel_path=e.rel_path, abs_path=e.abs_path, size=e.size))

    for role, rel in meta.get("companions", []):
        add_rel(role, rel)

    if not any(i.role == "Word" for i in items) and not any(e.ext == ".docx" for e in active.values()):
        docx_cands = [
            e
            for e in entries
            if e.ext == ".docx"
            and not e.is_noise
            and not is_backup_name(e.name)
            and "template" not in e.name.lower()
            and "supplementary" not in e.name.lower()
            and "versions/" not in e.rel_path.lower()
            and "投稿包" not in e.rel_path
        ]
        if docx_cands:
            docx_cands.sort(key=lambda e: (e.version or -1, e.mtime), reverse=True)
            add_rel("Word", docx_cands[0].rel_path)

    if not any(i.role == "补充材料" for i in items):
        other_roots = {Path(a["rel"]).parts[0] for a in meta.get("word_index", {}).get("alternatives", [])
                       if "/" in a["rel"]} - {Path(e.rel_path).parts[0] for e in active.values()}
        sm_cands = [
            e
            for e in entries
            if "supplementary" in e.name.lower()
            and Path(e.rel_path).parts[0] not in other_roots
            and e.ext in {".md", ".docx", ".pdf"}
            and "versions/" not in e.rel_path.lower()
            and "投稿包" not in e.rel_path
        ]
        if sm_cands:
            sm_cands.sort(key=lambda e: (e.version or -1, e.ext == ".md", e.mtime), reverse=True)
            add_rel("补充材料", sm_cands[0].rel_path)

    return items[:6]


def _fig_num_key(first: str, second: str | None) -> tuple[int, int]:
    # Keep plain Fig. 3 separate from Fig. 3.0 and sort it first.
    return int(first), int(second) if second is not None else -1


def _fmt_fig_num(num_key: tuple[int, int]) -> str:
    first, second = num_key
    return f"{first}.{second}" if second >= 0 else str(first)


def _figure_label_from_match(match: re.Match[str]) -> tuple[str, tuple[int, tuple[int, int], str]]:
    gd = match.groupdict()
    is_zh = bool(gd.get("chinese"))
    supp = gd.get("supp_zh") if is_zh else gd.get("supp")
    first = gd.get("first_zh") if is_zh else gd.get("first")
    second = gd.get("second_zh") if is_zh else gd.get("second")
    panel = (gd.get("panel_zh") if (is_zh and "panel_zh" in gd) else gd.get("panel")) or ""
    is_supp = bool(supp) or gd.get("chinese") == "附图"
    num_key = _fig_num_key(first, second)
    panel = panel.lower()
    return f"Fig. {'S' if is_supp else ''}{_fmt_fig_num(num_key)}{panel}", (int(is_supp), num_key, panel)


def parse_figure_label(name: str) -> tuple[str, tuple[int, tuple[int, int], str]] | None:
    low = name.lower()
    if "graphical_abstract" in low or "graphical-abstract" in low or low.startswith("ga_") or low.startswith("toc_"):
        return "GA", (2, (0, 0), low)
    match = FIGURE_ID_RE.search(name)
    return _figure_label_from_match(match) if match else None


def _path_has_excluded_fig_dir(rel_path: str) -> bool:
    """Check directory segments only (never substrings inside filenames like Fig01_Temperature.png or Fig02_Gold.png)."""
    dir_parts = [part.lower() for part in Path(rel_path).parts[:-1]]
    token_hints = {h for h in FIGURE_EXCLUDE_DIR_HINTS if "_" not in h and h.isascii()}
    substr_hints = [h for h in FIGURE_EXCLUDE_DIR_HINTS if "_" in h or not h.isascii()]
    for dp in dir_parts:
        if dp in FIGURE_EXCLUDE_DIR_HINTS or "投稿包" in dp:
            return True
        if any(sh in dp for sh in substr_hints):
            return True
        tokens = set(re.split(r"[^a-z0-9\u4e00-\u9fff]+", dp))
        if tokens & token_hints:
            return True
    return False


def _extract_cited_figure_refs(active_texts: list[str]) -> tuple[set[tuple[int, int]], set[tuple[int, int]], set[str]]:
    """Extract cited main numbers, supplementary numbers, and explicit subpanel labels (e.g. Fig. 3b or Fig. 2.3)."""
    cited_nums: set[tuple[int, int]] = set()
    cited_supp: set[tuple[int, int]] = set()
    cited_panels: set[str] = set()
    main_group_re = re.compile(
        r"(?:\b(?:Figs?|Figures?)\.?\s*(?!S)(\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?(?:\s*(?:[-–—−]|,|、|and|&|和)\s*\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?)*)"
        r"|(?<!附)图\s*(?!S)(\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?(?:\s*(?:[-–—−]|,|、|和)\s*\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?)*))",
        re.IGNORECASE,
    )
    supp_group_re = re.compile(
        r"(?:\b(?:Figs?|Figures?)\.?\s*S(\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?(?:\s*(?:[-–—−]|,|、|and|&|和)\s*S?\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?)*)"
        r"|附图\s*S?(\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?(?:\s*(?:[-–—−]|,|、|和)\s*S?\d{1,3}(?:\.\d{1,3})?(?:[a-z](?=\b|[\s,.;:）)]|$))?)*))",
        re.IGNORECASE,
    )

    # Detect whether Chinese hyphenated chapter numbering (e.g. "图 1-1", "图 3-10") is used in captions
    has_zh_hyphen_captions = any(
        re.search(r"(?:^|\n)附?图\s*S?\d{1,3}-\d{1,3}(?!\d|-\d)(?:\s+\S|[:：.。])", txt)
        for txt in active_texts
    )

    def _expand_num_list(expr: str, dest: set[tuple[int, int]], is_supp: bool, is_chinese: bool = False) -> None:
        cleaned = re.sub(r"\bS", "", expr, flags=re.IGNORECASE)
        for token in re.split(r"[,、&]|\band\b|和", cleaned, flags=re.IGNORECASE):
            tok = token.strip()
            if not tok:
                continue
            m_zh_ch = re.match(r"^(\d{1,3})-(\d{1,3})([a-zA-Z]?)$", tok) if is_chinese else None
            if m_zh_ch and (has_zh_hyphen_captions or int(m_zh_ch.group(1)) >= int(m_zh_ch.group(2))):
                num_key = _fig_num_key(m_zh_ch.group(1), m_zh_ch.group(2))
                dest.add(num_key)
                panel = m_zh_ch.group(3).lower()
                if panel:
                    cited_panels.add(f"Fig. {'S' if is_supp else ''}{_fmt_fig_num(num_key)}{panel}")
                continue
            m_rng = re.match(r"^(\d{1,3})(?:\.(\d{1,3}))?\s*[-–—−]\s*(\d{1,3})(?:\.(\d{1,3}))?$", tok)
            if m_rng:
                a1, a2 = _fig_num_key(m_rng.group(1), m_rng.group(2))
                b1, b2 = _fig_num_key(m_rng.group(3), m_rng.group(4))
                if a2 == b2 == -1:
                    for n in range(a1, min(b1, a1 + 20) + 1):
                        dest.add((n, -1))
                elif a1 == b1 and 0 <= a2 <= b2:
                    for s in range(a2, min(b2, a2 + 20) + 1):
                        dest.add((a1, s))
                else:
                    dest.add((a1, a2))
                    dest.add((b1, b2))
            else:
                m_one = re.match(r"^(\d{1,3})(?:\.(\d{1,3}))?([a-zA-Z]?)$", tok)
                if m_one:
                    num_key = _fig_num_key(m_one.group(1), m_one.group(2))
                    panel = m_one.group(3).lower()
                    dest.add(num_key)
                    if panel:
                        cited_panels.add(f"Fig. {'S' if is_supp else ''}{_fmt_fig_num(num_key)}{panel}")

    for txt in active_texts:
        for m in main_group_re.finditer(txt):
            _expand_num_list(m.group(1) or m.group(2) or "", cited_nums, is_supp=False, is_chinese=bool(m.group(2)))
        for m in supp_group_re.finditer(txt):
            _expand_num_list(m.group(1) or m.group(2) or "", cited_supp, is_supp=True, is_chinese=bool(m.group(2)))
    return cited_nums, cited_supp, cited_panels


def embedded_word_figures(entry: FileEntry) -> list[FigureItem]:
    """Only trust unique, adjacent image/caption pairs with an internal JPEG/PNG/EMF target."""
    items: dict[str, FigureItem] = {}
    ambiguous = set()
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
          "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
    budget = 40 * 1024 * 1024
    if entry.size > MAX_DOCX_BYTES:
        return []
    try:
        with zipfile.ZipFile(entry.abs_path) as z:
            def xml(name: str, limit: int) -> ET.Element:
                info = z.getinfo(name)
                if info.file_size > limit:
                    raise ValueError("oversized XML")
                data = z.read(info)
                if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
                    raise ValueError("unsupported XML")
                return ET.fromstring(data)

            doc_member, rels_member = _resolve_docx_document_parts(z)
            base_dir = Path(doc_member).parent.as_posix()
            rels_root = xml(rels_member, 512 * 1024)
            rels = {r.get("Id"): r.get("Target", "") for r in rels_root
                    if r.get("Id") and r.get("Type", "").endswith("/image")
                    and r.get("TargetMode", "Internal") == "Internal"}
            doc_root = xml(doc_member, 5 * 1024 * 1024)
            w_ns_uri = _detect_word_ns(doc_root)
            a_ns_uri = "http://purl.oclc.org/ooxml/drawingml/main" if "purl.oclc.org" in w_ns_uri else "http://schemas.openxmlformats.org/drawingml/2006/main"
            r_ns_uri = "http://purl.oclc.org/ooxml/officeDocument/relationships" if "purl.oclc.org" in w_ns_uri else "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
            ns = {"a": a_ns_uri, "w": w_ns_uri}
            rid = f"{{{r_ns_uri}}}embed"
            body = doc_root.find("w:body", ns)
            if body is None:
                return []
            w_p = f"{{{ns['w']}}}p"
            w_tr = f"{{{ns['w']}}}tr"
            w_tc = f"{{{ns['w']}}}tc"
            w_tbl = f"{{{ns['w']}}}tbl"
            w_grid_span = f"w:tcPr/w:gridSpan"
            candidate_pairs: list[tuple[ET.Element, ET.Element]] = list(zip(body, list(body)[1:]))
            for tbl in body.iter(w_tbl):
                direct_rows = [r for r in tbl if r.tag == w_tr]
                # Case A: image paragraph followed by caption paragraph inside the same table cell
                for tr in direct_rows:
                    for tc in tr:
                        if tc.tag != w_tc:
                            continue
                        cell_paras = [c for c in tc if c.tag == w_p]
                        candidate_pairs.extend(zip(cell_paras, cell_paras[1:]))
                # Case B: row-paired layout table (row i = images, row i+1 = captions in matching columns)
                for r_img, r_cap in zip(direct_rows, direct_rows[1:]):
                    img_cells = [tc for tc in r_img if tc.tag == w_tc]
                    cap_cells = [tc for tc in r_cap if tc.tag == w_tc]
                    if len(img_cells) != len(cap_cells):
                        continue
                    for tc_img, tc_cap in zip(img_cells, cap_cells):
                        if tc_img.find(w_grid_span, ns) is not None or tc_cap.find(w_grid_span, ns) is not None:
                            continue
                        if len(tc_img.findall(".//a:blip", ns)) != 1 or tc_cap.findall(".//a:blip", ns):
                            continue
                        cap_paras = [c for c in tc_cap if c.tag == w_p and _extract_docx_para_text(c, ns).strip()]
                        if len(cap_paras) == 1:
                            candidate_pairs.append((tc_img, cap_paras[0]))
            seen_pairs: set[tuple[int, int]] = set()
            for image, caption in candidate_pairs:
                pics = image.findall(".//a:blip", ns)
                if len(pics) != 1 or caption.tag != w_p:
                    continue
                pair_key = (id(pics[0]), id(caption))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                title = _extract_docx_para_text(caption, ns)
                m = FIGURE_CAPTION_RE.match(title)
                if not m or _score_figure_caption(title, m) == 0:
                    continue
                label, key = _figure_label_from_match(m)
                if label in items:
                    ambiguous.add(label)
                    continue
                target = rels.get(pics[0].get(rid), "").replace("\\", "/")
                if not re.fullmatch(r"media/[^/\\]+[.](?:jpe?g|png|emf)", target, re.I):
                    continue
                member = f"{base_dir}/{target}" if base_dir and base_dir != "." else target
                if member not in z.NameToInfo:
                    continue
                info = z.getinfo(member)
                is_emf = target.lower().endswith(".emf")
                if not is_emf and info.file_size > min(MAX_PREVIEW_IMAGE_BYTES, budget):
                    ext_upper = "PNG" if target.lower().endswith(".png") else "JPEG"
                    note = ">8MB" if info.file_size > MAX_PREVIEW_IMAGE_BYTES else "超预算"
                    items[label] = FigureItem(
                        label, key, entry.rel_path + "!/" + member, entry.abs_path,
                        info.file_size, entry.mtime, False, f"Word · {ext_upper} ({note})",
                        "", "", embedded=True, caption_text=title.strip(),
                    )
                    continue
                if is_emf and info.file_size > 20 * 1024 * 1024:
                    items[label] = FigureItem(
                        label, key, entry.rel_path + "!/" + member, entry.abs_path,
                        info.file_size, entry.mtime, False, "Word · EMF (>20MB)",
                        "", "", embedded=True, caption_text=title.strip(),
                    )
                    continue
                raw = z.read(info)
                fmt_tag = ""
                if is_emf:
                    try:
                        import io
                        from PIL import Image
                        with Image.open(io.BytesIO(raw)) as im:
                            im.load()
                            buf = io.BytesIO()
                            im.save(buf, format="PNG")
                            raw = buf.getvalue()
                        if len(raw) > min(MAX_PREVIEW_IMAGE_BYTES, budget):
                            note = ">8MB" if len(raw) > MAX_PREVIEW_IMAGE_BYTES else "超预算"
                            items[label] = FigureItem(
                                label, key, entry.rel_path + "!/" + member, entry.abs_path,
                                len(raw), entry.mtime, False, f"Word · EMF→PNG ({note})",
                                "", "", embedded=True, caption_text=title.strip(),
                            )
                            continue
                        mime = "png"
                        fmt_tag = "Word · EMF→PNG"
                    except Exception:
                        continue
                elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
                    mime = "png"
                    fmt_tag = "Word · PNG"
                elif raw.startswith(b"\xff\xd8\xff"):
                    mime = "jpeg"
                    fmt_tag = "Word · JPEG"
                else:
                    continue
                budget -= len(raw)
                uri = f"data:image/{mime};base64," + base64.b64encode(raw).decode("ascii")
                items[label] = FigureItem(label, key, entry.rel_path + "!/" + member, entry.abs_path,
                                          len(raw), entry.mtime, True, fmt_tag,
                                          uri, uri, embedded=True, caption_text=title.strip())
    except (KeyError, ValueError, OSError, RuntimeError, zipfile.BadZipFile, ET.ParseError):
        return []
    return [f for label, f in items.items() if label not in ambiguous]


def collect_figures(
    root: Path,
    entries: list[FileEntry],
    meta: dict[str, Any],
    active_texts: list[str],
    skip_image_embed: bool = False,
    strict_fig_dir: bool = False,
    embedded: list[FigureItem] | None = None,
    tex_figures: list[FigureItem] | None = None,
    has_non_docx_active: bool = False,
) -> tuple[list[FigureItem], dict[str, Any]]:
    fig_dir = meta.get("figure_dir")
    cands: list[FileEntry] = []
    explicit_dir_used = False

    if fig_dir:
        prefix = fig_dir.rstrip("/") + "/"
        for e in entries:
            if e.ext in IMAGE_EXTS and e.rel_path.startswith(prefix):
                rel_after = e.rel_path[len(prefix) :]
                if _path_has_excluded_fig_dir(rel_after):
                    continue
                cands.append(e)
        explicit_dir_used = bool(cands) or strict_fig_dir

    if not cands and not strict_fig_dir and (not embedded or has_non_docx_active):
        for e in entries:
            if e.ext not in IMAGE_EXTS:
                continue
            if _path_has_excluded_fig_dir(e.rel_path):
                continue
            if parse_figure_label(e.name) is not None:
                cands.append(e)

    cited_nums, cited_supp, cited_panels = _extract_cited_figure_refs(active_texts)

    best_by_label: dict[str, tuple[tuple[int, float, int], FigureItem]] = {}
    found_main_nums: set[tuple[int, int]] = set()
    found_supp_nums: set[tuple[int, int]] = set()
    found_labels: set[str] = set()
    found_panel_bases: set[str] = set()
    for e in cands:
        parsed = parse_figure_label(e.name)
        if parsed:
            label, sort_key = parsed
            found_labels.add(label)
            if sort_key[2]:
                found_panel_bases.add(f"Fig. {'S' if sort_key[0] == 1 else ''}{_fmt_fig_num(sort_key[1])}")
            if sort_key[0] == 0:
                found_main_nums.add(sort_key[1])
            elif sort_key[0] == 1:
                found_supp_nums.add(sort_key[1])
        elif explicit_dir_used:
            # Preserve unnumbered figures inside explicit figure directory (e.g. workflow.png)
            label = e.stem[:28]
            sort_key = (3, (0, 0), e.name.lower())
        else:
            continue

        is_browser_renderable = e.ext != ".pdf"
        prio = (IMAGE_PRIORITY.get(e.ext, 0), e.mtime, -e.size)
        item = FigureItem(
            label=label,
            sort_key=sort_key,
            rel_path=e.rel_path,
            abs_path=e.abs_path,
            size=e.size,
            mtime=e.mtime,
            previewable=(is_browser_renderable and e.size <= MAX_PREVIEW_IMAGE_BYTES),
            format_tag=e.ext.lstrip(".").upper(),
        )
        if label not in best_by_label or prio > best_by_label[label][0]:
            best_by_label[label] = (prio, item)

    result = [v[1] for v in best_by_label.values()]
    existing_labels = {item.label for item in result}
    existing_rels = {item.rel_path for item in result}
    for item in (tex_figures or []):
        if item.label in existing_labels or item.rel_path in existing_rels:
            continue
        found_labels.add(item.label)
        if item.sort_key[2]:
            found_panel_bases.add(f"Fig. {'S' if item.sort_key[0] == 1 else ''}{_fmt_fig_num(item.sort_key[1])}")
        (found_supp_nums if item.sort_key[0] else found_main_nums).add(item.sort_key[1])
        result.append(item)
        existing_labels.add(item.label)
        existing_rels.add(item.rel_path)
    for item in embedded or []:
        if item.label in existing_labels:
            continue
        found_labels.add(item.label)
        (found_supp_nums if item.sort_key[0] else found_main_nums).add(item.sort_key[1])
        result.append(item)
        existing_labels.add(item.label)
    result.sort(key=lambda x: x.sort_key)
    for item in result:
        if item.embedded:
            continue
        w_px, h_px, dpi_v = _read_image_dimensions(item.abs_path)
        item.width, item.height, item.dpi = w_px, h_px, dpi_v
        item.low_res = bool((w_px and w_px < 900) or (0 < dpi_v < 250))
        # Always discover _history snapshots (including legacy archives and older same-figure files)
        item.versions = collect_figure_versions(root, item, entries=entries, skip_image_embed=skip_image_embed)
        item.related_files = collect_figure_related_files(root, item, entries)
        if not item.previewable:
            continue
        if skip_image_embed:
            if item.abs_path.suffix.lower() in {".tif", ".tiff"}:
                try:
                    import PIL.Image  # noqa: F401
                except Exception:
                    item.previewable = False
            continue
        thumb_uri = encode_image_data_uri(item.abs_path, max_dim=320, quality=76)
        full_uri = encode_image_data_uri(item.abs_path, max_dim=1180, quality=80)
        if thumb_uri or full_uri:
            item.thumb_src = thumb_uri or full_uri or ""
            item.full_src = full_uri or thumb_uri or ""
        elif item.abs_path.suffix.lower() not in {".tif", ".tiff", ".pdf"}:
            file_uri = item.abs_path.as_uri()
            item.thumb_src = file_uri
            item.full_src = file_uri
        else:
            item.previewable = False

    missing_figs = [f"Fig. {_fmt_fig_num(n)}" for n in sorted(cited_nums - found_main_nums)] + [
        f"Fig. S{_fmt_fig_num(n)}" for n in sorted(cited_supp - found_supp_nums)
    ]
    # Flag missing subpanels only when that figure is organized as separate panel files (e.g. Fig. 3a exists, Fig. 3b missing)
    for plbl in sorted(cited_panels):
        base_lbl = re.sub(r"[a-z]$", "", plbl)
        if base_lbl in found_panel_bases and plbl not in found_labels and base_lbl not in found_labels:
            missing_figs.append(plbl)
    unreferenced_figs = (
        [f"Fig. {_fmt_fig_num(n)}" for n in sorted(found_main_nums - cited_nums)] if cited_nums else []
    ) + (
        [f"Fig. S{_fmt_fig_num(n)}" for n in sorted(found_supp_nums - cited_supp)] if cited_supp else []
    )
    diagnostics = {
        "missing_figures": missing_figs,
        "unreferenced_figures": unreferenced_figs,
    }
    return result, diagnostics


def _read_image_dimensions(path: Path) -> tuple[int, int, int]:
    """Read (width, height, dpi) from PNG/JPEG headers using Python stdlib only."""
    ext = path.suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg"}:
        return 0, 0, 0
    try:
        with path.open("rb") as fh:
            head = fh.read(65536)
    except OSError:
        return 0, 0, 0
    if ext == ".png" and len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n":
        try:
            w, h = struct.unpack(">II", head[16:24])
        except struct.error:
            return 0, 0, 0
        dpi = 0
        pos = 8
        while pos + 8 <= len(head):
            try:
                clen = struct.unpack(">I", head[pos : pos + 4])[0]
            except struct.error:
                break
            ctype = head[pos + 4 : pos + 8]
            cdata_end = pos + 8 + clen
            if ctype == b"pHYs" and clen == 9 and cdata_end <= len(head):
                ppu_x, _ppu_y, unit = struct.unpack(">IIB", head[pos + 8 : cdata_end])
                if unit == 1 and ppu_x > 0:
                    dpi = int(round(ppu_x * 0.0254))
                break
            if ctype == b"IDAT" or cdata_end + 4 > len(head):
                break
            pos = cdata_end + 4
        return int(w), int(h), dpi
    if ext in {".jpg", ".jpeg"} and len(head) >= 4 and head[:2] == b"\xff\xd8":
        w, h, dpi = 0, 0, 0
        pos = 2
        while pos + 4 <= len(head):
            if head[pos] != 0xFF:
                pos += 1
                continue
            while pos < len(head) and head[pos] == 0xFF:
                pos += 1
            if pos >= len(head):
                break
            marker = head[pos]
            pos += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if pos + 2 > len(head):
                break
            seg_len = struct.unpack(">H", head[pos : pos + 2])[0]
            if seg_len < 2 or pos + seg_len > len(head):
                break
            seg = head[pos + 2 : pos + seg_len]
            if marker == 0xE0 and len(seg) >= 12 and seg[:5] == b"JFIF\x00":
                units = seg[7]
                xd = struct.unpack(">H", seg[8:10])[0]
                if units == 1 and xd > 0:
                    dpi = int(xd)
                elif units == 2 and xd > 0:
                    dpi = int(round(xd * 2.54))
            elif marker in (0xC0, 0xC1, 0xC2, 0xC3) and len(seg) >= 5:
                h, w = struct.unpack(">HH", seg[1:5])
                if w and h:
                    break
            pos += seg_len
        return int(w), int(h), dpi
    return 0, 0, 0


_FIG_VER_NUM_RE = re.compile(r"(?:^|[_\-\s])v(\d{1,3})(?:[_\-\s.]|$)", re.IGNORECASE)
_VECTOR_SOURCE_EXTS = {".svg", ".pdf", ".eps", ".tif", ".tiff", ".cdr", ".ai", ".psd"}
_PLOT_SCRIPT_EXTS = {".py", ".r", ".m"}
_DATA_FILE_REF_RE = re.compile(
    r"""['"]([^'"\r\n]{2,120}\.(?:csv|xlsx|xls|tsv|txt|json|parquet))['"]""",
    re.IGNORECASE,
)


def _format_figure_version_label(path: Path) -> str:
    stem = path.stem
    m = re.match(r"^(v\d{1,3})[_-](\d{4})(\d{2})(\d{2})(?:[_-](\d{2})(\d{2}))?", stem, re.IGNORECASE)
    if m:
        ver, yy, mm, dd = m.group(1), m.group(2), m.group(3), m.group(4)
        return f"{ver} · {yy}-{mm}-{dd}"
    m2 = re.match(r"^(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})", stem)
    if m2:
        return f"{m2.group(1)}-{m2.group(2)}-{m2.group(3)} {m2.group(4)}:{m2.group(5)}"
    mv = _FIG_VER_NUM_RE.search(stem)
    if mv:
        try:
            dstr = dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%m-%d")
        except OSError:
            dstr = ""
        return f"v{int(mv.group(1))}" + (f" · {dstr}" if dstr else "")
    return stem


def _version_sort_key(path: Path) -> tuple[int, float, str]:
    mv = _FIG_VER_NUM_RE.search(path.stem)
    vnum = int(mv.group(1)) if mv else -1
    try:
        mt = path.stat().st_mtime
    except OSError:
        mt = 0.0
    return (vnum, mt, path.name)


def collect_figure_versions(
    root: Path,
    item: FigureItem,
    max_versions: int = 24,
    skip_image_embed: bool = False,
    entries: list[FileEntry] | None = None,
) -> list[FigureVersion]:
    cur_res = os.path.normcase(str(item.abs_path.resolve()))
    snaps_by_path: dict[str, Path] = {}

    def add_snap(p: Path) -> None:
        if not p.is_file() or p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            return
        if not is_path_within(p, root):
            return
        norm = os.path.normcase(str(p.resolve()))
        if norm == cur_res or norm in snaps_by_path:
            return
        snaps_by_path[norm] = p

    # 1. Classic exact-stem snapshot directory: <fig_dir>/_history/<stem>/*
    exact_hist = item.abs_path.parent / "_history" / item.abs_path.stem
    if exact_hist.is_dir() and is_path_within(exact_hist, root):
        for p in exact_hist.iterdir():
            add_snap(p)

    # 2. Broader figure-label history discovery inside <fig_dir>/_history/** and <root>/_history/**
    is_numbered_fig = item.label.startswith("Fig.") or item.label == "GA"
    if is_numbered_fig:
        hist_roots: list[Path] = []
        for cand_dir in (item.abs_path.parent / "_history", item.abs_path.parent.parent / "_history", root / "_history"):
            if cand_dir.is_dir() and is_path_within(cand_dir, root) and cand_dir not in hist_roots:
                hist_roots.append(cand_dir)
        for hroot in hist_roots:
            for dirpath, dirnames, filenames in os.walk(hroot, followlinks=False):
                dp = Path(dirpath)
                rel_depth = len(dp.relative_to(hroot).parts)
                if rel_depth >= 3:
                    dirnames[:] = []
                for fn in filenames:
                    p = dp / fn
                    if p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                        continue
                    parsed = parse_figure_label(p.name)
                    if parsed and parsed[0] == item.label:
                        add_snap(p)

        # 3. Same-directory older version files for the same figure label (e.g. Fig1_v37.png alongside Fig1_v39.png)
        if entries:
            parent_norm = os.path.normcase(str(item.abs_path.parent.resolve()))
            for e in entries:
                if e.ext not in {".png", ".jpg", ".jpeg", ".webp"}:
                    continue
                if os.path.normcase(str(e.abs_path.parent.resolve())) != parent_norm:
                    continue
                parsed = parse_figure_label(e.name)
                if parsed and parsed[0] == item.label:
                    add_snap(e.abs_path)

    if not snaps_by_path:
        return []

    snaps = sorted(snaps_by_path.values(), key=_version_sort_key, reverse=True)
    versions: list[FigureVersion] = []
    for idx, spath in enumerate(snaps[:max_versions]):
        st = spath.stat()
        previewable = st.st_size <= MAX_PREVIEW_IMAGE_BYTES
        if skip_image_embed:
            thumb_src = "lazy" if previewable else ""
            full_src = "lazy" if previewable else ""
        else:
            thumb_uri = encode_image_data_uri(spath, max_dim=280, quality=74) if previewable else None
            full_uri = encode_image_data_uri(spath, max_dim=1180, quality=80) if previewable else None
            file_uri = spath.as_uri()
            thumb_src = (thumb_uri or file_uri) if previewable else ""
            full_src = (full_uri or file_uri) if previewable else ""
        versions.append(
            FigureVersion(
                id=f"hist-{idx}-{spath.stem}",
                label=_format_figure_version_label(spath),
                date=format_mtime(st.st_mtime),
                size=format_size(st.st_size),
                rel_path=spath.relative_to(root).as_posix(),
                abs_path=spath,
                thumb_src=thumb_src,
                full_src=full_src,
            )
        )
    return versions


def collect_figure_related_files(
    root: Path,
    item: FigureItem,
    entries: list[FileEntry],
) -> list[dict[str, Any]]:
    """Find real, verifiable companion vector/project files, plotting scripts, and script-read datasets."""
    cur_norm = os.path.normcase(str(item.abs_path.resolve()))
    cur_parent = os.path.normcase(str(item.abs_path.parent.resolve()))
    cur_stem_low = item.abs_path.stem.lower()
    base_stem = re.sub(r"[_\-\s]*v\d{1,3}$", "", cur_stem_low, flags=re.IGNORECASE)
    is_numbered = item.label.startswith("Fig.") or item.label == "GA"

    vectors: list[tuple[tuple[int, float], dict[str, Any]]] = []
    for e in entries:
        if e.ext not in _VECTOR_SOURCE_EXTS:
            continue
        if _path_has_excluded_fig_dir(e.rel_path):
            continue
        enorm = os.path.normcase(str(e.abs_path.resolve()))
        if enorm == cur_norm or not is_path_within(e.abs_path, root):
            continue
        same_dir = os.path.normcase(str(e.abs_path.parent.resolve())) == cur_parent
        e_stem = e.stem.lower()
        matched = False
        if e_stem == cur_stem_low or (base_stem and len(base_stem) >= 4 and re.sub(r"[_\-\s]*v\d{1,3}$", "", e_stem) == base_stem):
            matched = True
        elif is_numbered:
            parsed = parse_figure_label(e.name)
            if parsed and parsed[0] == item.label:
                matched = True
        if not matched:
            continue
        kind = "source" if e.ext in {".cdr", ".ai", ".psd"} else "vector"
        stale = (e.mtime + 60.0) < item.mtime
        vectors.append(
            (
                (2 if same_dir and e_stem == cur_stem_low else (1 if same_dir else 0), e.mtime),
                {
                    "kind": kind,
                    "ext": e.ext.lstrip(".").upper(),
                    "name": e.name,
                    "rel_path": e.rel_path,
                    "mtime": format_mtime(e.mtime),
                    "size": format_size(e.size),
                    "stale": stale,
                },
            )
        )
    # Keep newest per extension to avoid cluttering with redundant copies
    vectors.sort(key=lambda x: x[0], reverse=True)
    picked_vec: list[dict[str, Any]] = []
    seen_ext: set[str] = set()
    for _, rec in vectors:
        if rec["ext"] in seen_ext:
            continue
        seen_ext.add(rec["ext"])
        picked_vec.append(rec)
        if len(picked_vec) >= 4:
            break

    # Build figure-specific script search patterns (strict enough to avoid false positives)
    fig_tokens: list[str] = [item.abs_path.name.lower(), cur_stem_low]
    if base_stem and len(base_stem) >= 6:
        fig_tokens.append(base_stem)
    fig_num_re: re.Pattern[str] | None = None
    m_fnum = re.fullmatch(r"Fig\.\s*(S?)(\d+)([a-z]?)", item.label)
    if m_fnum:
        s_flag, num_s, pan_s = m_fnum.group(1), m_fnum.group(2), m_fnum.group(3)
        fig_num_re = re.compile(
            rf"(?:fig(?:ure)?[_\-\s]*{s_flag}0?{num_s}{pan_s}(?=[_\-\s.\"'/]|$))",
            re.IGNORECASE,
        )

    entries_by_name: dict[str, FileEntry] = {}
    entries_by_rel: dict[str, FileEntry] = {}
    for e in entries:
        entries_by_rel[e.rel_path.lower()] = e
        if e.name.lower() not in entries_by_name:
            entries_by_name[e.name.lower()] = e

    scripts_out: list[dict[str, Any]] = []
    data_out: list[dict[str, Any]] = []
    seen_data: set[str] = set()
    for e in entries:
        if e.ext not in _PLOT_SCRIPT_EXTS or e.size > 256 * 1024:
            continue
        low_rel = e.rel_path.lower()
        if any(seg in low_rel.split("/") for seg in ("_history", "tests", "__pycache__", ".git", "node_modules")):
            continue
        if not is_path_within(e.abs_path, root):
            continue
        try:
            txt = e.abs_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        txt_low = txt.lower()
        hit = any(tok in txt_low for tok in fig_tokens if tok)
        if not hit and fig_num_re is not None:
            # Match script filename or explicit save/export statement referencing this figure number
            if fig_num_re.search(e.name) or (
                fig_num_re.search(txt) and re.search(r"(?:savefig|ggsave|write_image|export|svg|png|pdf)", txt_low)
            ):
                hit = True
        if not hit:
            continue
        scripts_out.append(
            {
                "kind": "script",
                "ext": e.ext.lstrip(".").upper(),
                "name": e.name,
                "rel_path": e.rel_path,
                "mtime": format_mtime(e.mtime),
                "size": format_size(e.size),
                "stale": False,
            }
        )
        # Extract real dataset files referenced inside matched plotting script
        for dm in _DATA_FILE_REF_RE.finditer(txt):
            raw_ref = dm.group(1).replace("\\", "/").lstrip("./")
            found_e = entries_by_rel.get(raw_ref.lower()) or entries_by_name.get(Path(raw_ref).name.lower())
            if found_e and found_e.rel_path not in seen_data and is_path_within(found_e.abs_path, root):
                seen_data.add(found_e.rel_path)
                data_out.append(
                    {
                        "kind": "data",
                        "ext": found_e.ext.lstrip(".").upper(),
                        "name": found_e.name,
                        "rel_path": found_e.rel_path,
                        "mtime": format_mtime(found_e.mtime),
                        "size": format_size(found_e.size),
                        "stale": False,
                    }
                )
        if len(scripts_out) >= 3:
            break

    return picked_vec + scripts_out + data_out[:4]


def _extract_figure_manuscript_links(
    figures: list[FigureItem],
    manuscripts_payload: list[dict[str, Any]],
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    """Extract caption text and clickable section/paragraph citations from active manuscript sections."""
    captions: dict[str, str] = {f.label: f.caption_text for f in figures if f.caption_text}
    refs: dict[str, list[dict[str, Any]]] = {f.label: [] for f in figures}
    if not manuscripts_payload or not figures:
        return captions, refs

    sections = manuscripts_payload[0].get("sections") or []
    fig_labels = {f.label for f in figures}
    cap_scores: dict[str, int] = {k: 4 for k in captions}
    sec_buckets: dict[tuple[str, str], dict[str, Any]] = {}

    for sec in sections:
        sec_id = str(sec.get("id") or "")
        sec_title = str(sec.get("heading") or "")
        if _TOC_SEC_RE.search(sec_title):
            continue
        for p in sec.get("paragraphs") or []:
            if p.get("kind") == "delete":
                continue
            text = str(p.get("plain") or "").strip()
            if not text:
                continue
            p_idx = int(p.get("idx", 0))
            # 1. Check formal caption match
            cap_hit = _match_caption_candidate(text)
            cap_label = ""
            if cap_hit:
                cap_tail, cap_m = cap_hit
                fl, _ = _figure_label_from_match(cap_m)
                if fl in fig_labels:
                    sc = _score_figure_caption(cap_tail, cap_m, sec_is_toc=False, expected_caption=captions.get(fl, ""))
                    if sc >= 1:
                        cap_label = fl
                        if sc > cap_scores.get(fl, 0) or (sc == cap_scores.get(fl, 0) and len(cap_tail) > len(captions.get(fl, ""))):
                            captions[fl] = cap_tail[:500]
                            cap_scores[fl] = sc
            # 2. Extract prose citations (exclude the caption paragraph itself)
            cited_here: set[str] = set()
            for m in FIGURE_ID_RE.finditer(text):
                # Guard against ratios like "图 1:1"
                after = text[m.end() : m.end() + 4]
                if re.match(r"^\s*[:：]\s*\d", after):
                    continue
                fl, _ = _figure_label_from_match(m)
                base_fl = re.sub(r"[a-z]$", "", fl)
                if fl in fig_labels:
                    cited_here.add(fl)
                elif base_fl in fig_labels:
                    cited_here.add(base_fl)
            for fl in cited_here:
                if fl == cap_label:
                    continue
                bkey = (fl, sec_id)
                if bkey not in sec_buckets:
                    clean_ex = re.sub(r"\s+", " ", text).strip()
                    sec_buckets[bkey] = {
                        "sec_id": sec_id,
                        "sec_title": sec_title or "正文",
                        "para_idx": p_idx,
                        "count": 1,
                        "excerpt": clean_ex[:120] + ("…" if len(clean_ex) > 120 else ""),
                    }
                    refs[fl].append(sec_buckets[bkey])
                else:
                    sec_buckets[bkey]["count"] += 1

    return captions, refs


# =============================================================================
# 4. Read-Only Git Inspection & Full-Document 3-Level Diff Engine
# =============================================================================


def run_git_readonly(root: Path, args: list[str]) -> str | None:
    if not (root / ".git").exists():
        return None
    cmd = ["git", "--no-optional-locks", "-C", str(root), "-c", "core.quotepath=false"] + args
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def inspect_git_status(root: Path) -> tuple[bool, list[tuple[str, str]]]:
    out = run_git_readonly(root, ["status", "--porcelain", "-uall"])
    if out is None:
        return False, []
    changes: list[tuple[str, str]] = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        code = line[:2].strip() or "M"
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"').replace("\\", "/")
        changes.append((code, path_part))
    return True, changes


LIST_ITEM_START_RE = re.compile(r"^(?:[-*+]\s+|\d{1,3}[.)]\s+|\[\d{1,3}\]\s+)")
REF_AUTHOR_START_RE = re.compile(r"^[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ'\- ]{1,32},\s+[A-Z]")


def _heading_level_from_line(line: str) -> int:
    m_md = HEADING_RE.match(line)
    if m_md:
        hashes = len(m_md.group(1))
        return 1 if hashes <= 2 else min(hashes - 1, 4)
    m_tex = re.match(r"^\\(chapter|(?:sub)*section|paragraph)\*?\{", line)
    if m_tex:
        cmd = m_tex.group(1)
        if cmd == "chapter":
            return 1
        if cmd == "section":
            return 2
        if cmd == "subsection":
            return 3
        return 4
    return 1


def _split_into_sections_with_levels(text: str) -> list[tuple[str, list[str], int]]:
    lines = text.splitlines()
    sections: list[tuple[str, list[str], int]] = []
    curr_heading = "题头"
    curr_level = 1
    has_explicit_heading = False
    buf: list[str] = []
    seen_en_abstract = False
    seen_zh_abstract = False
    in_fence = False
    has_cjk_doc = bool(CJK_RE.search(text[:2400]))

    def flush_para(paras: list[str]) -> None:
        if not buf:
            return
        para = "\n".join(buf).strip()
        buf.clear()
        if para:
            paras.append(para)

    curr_paras: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```") or stripped == "$$":
            in_fence = not in_fence
            buf.append(line.rstrip())
            continue

        if in_fence:
            buf.append(line.rstrip())
            continue

        # Skip standalone HTML comment lines and horizontal rules
        if re.match(r"^<!--.*-->$", stripped):
            continue
        if re.match(r"^\\begin\{abstract\}$", stripped, re.IGNORECASE):
            flush_para(curr_paras)
            if curr_paras or has_explicit_heading:
                sections.append((curr_heading, curr_paras, curr_level))
            curr_heading = "Abstract"
            curr_level = 1
            has_explicit_heading = True
            curr_paras = []
            continue
        if re.match(r"^\\end\{abstract\}$", stripped, re.IGNORECASE):
            flush_para(curr_paras)
            continue
        if re.match(r"^[-*_]{3,}$", stripped):
            flush_para(curr_paras)
            # Chinese journals often transition from English Abstract block to untitled Intro after `---`
            if seen_en_abstract and curr_paras:
                sections.append((curr_heading, curr_paras, curr_level))
                curr_heading = "引言"
                curr_level = 1
                has_explicit_heading = True
                curr_paras = []
                seen_en_abstract = False
            continue

        m_h = HEADING_RE.match(line) or TEX_SECTION_RE.match(line)
        if m_h:
            flush_para(curr_paras)
            if curr_paras or has_explicit_heading:
                sections.append((curr_heading, curr_paras, curr_level))
            raw_h = strip_md_inline(m_h.group(2) if HEADING_RE.match(line) else m_h.group(1))
            next_level = _heading_level_from_line(line)
            # Only relabel second H1 as "英文摘要" in Chinese-journal manuscripts after Chinese abstract
            if has_cjk_doc and seen_zh_abstract and not seen_en_abstract and sections and line.startswith("# ") and not CJK_RE.search(raw_h):
                curr_heading = "英文摘要"
                curr_level = 1
                seen_en_abstract = True
            else:
                curr_heading = raw_h
                curr_level = next_level
                if "摘要" in raw_h:
                    seen_zh_abstract = True
            has_explicit_heading = True
            curr_paras = []
            continue

        # Chinese journal inline "摘 要：" without ## heading
        if re.match(r"^摘\s*要\s*[：:]", stripped) and curr_heading != "摘要":
            flush_para(curr_paras)
            if curr_paras or has_explicit_heading:
                sections.append((curr_heading, curr_paras, curr_level))
            curr_heading = "摘要"
            curr_level = 1
            has_explicit_heading = True
            seen_zh_abstract = True
            curr_paras = []
            buf.append(line.rstrip())
            continue

        if re.match(r"^Abstract\s*:", stripped, re.IGNORECASE):
            seen_en_abstract = True

        if not stripped:
            flush_para(curr_paras)
        else:
            if buf and not stripped.startswith("|"):
                h_low = curr_heading.lower()
                is_ref_sec = ("reference" in h_low) or ("参考文献" in curr_heading)
                if LIST_ITEM_START_RE.match(stripped) or (is_ref_sec and REF_AUTHOR_START_RE.match(stripped)):
                    flush_para(curr_paras)
            buf.append(line.rstrip())

    flush_para(curr_paras)
    if curr_paras or has_explicit_heading:
        sections.append((curr_heading, curr_paras, curr_level))
    return sections


def split_into_sections(text: str) -> list[tuple[str, list[str]]]:
    return [(h, p) for h, p, _ in _split_into_sections_with_levels(text)]


def count_meaningful_tokens(tokens: list[str]) -> int:
    return sum(1 for t in tokens if t.strip())


def _diff_tokens(text: str, *, table_cell: bool = False) -> list[str]:
    """Keep inline formulae and explicit scripts intact in word or character diffs."""
    def prose_tokens(part: str) -> list[str]:
        return list(part) if table_cell else TOKEN_RE.findall(clean_md_source(part))

    tokens = []
    start = 0
    for match in INLINE_SCIENTIFIC_RE.finditer(text):
        tokens.extend(prose_tokens(text[start:match.start()]))
        tokens.append(match[0])
        start = match.end()
    tokens.extend(prose_tokens(text[start:]))
    return tokens


def _render_diff_tokens(tokens: list[str], *, prose_markup: bool = False) -> str:
    def render_prose(part: list[str]) -> str:
        escaped = html.escape("".join(part).replace(r"\$", "$"))
        return apply_chemical_styling(render_inline_md(escaped)) if prose_markup else escaped

    parts = []
    start = 0
    for index, token in enumerate(tokens):
        if INLINE_SCIENTIFIC_RE.fullmatch(token):
            parts.append(render_prose(tokens[start:index]))
            parts.append(render_inline_scientific(token))
            start = index + 1
    parts.append(render_prose(tokens[start:]))
    return "".join(parts)


def _table_diff(old: str, new: str, before: str, after: str) -> DiffParagraph | None:
    left, right = table_cells(old), table_cells(new)
    # Do not assume coordinate identity after column, header, or row-key changes.
    if len(left) != len(right) or left[:2] != right[:2]:
        return None
    changed = {}
    measurements: list[dict[str, str | int]] = []
    added = deleted = 0
    for row, (a, b) in enumerate(zip(left[2:], right[2:])):
        if not a or len(a) != len(b) or a[0] != b[0]:
            return None
        for col, (x, y) in enumerate(zip(a, b)):
            if x == y:
                continue
            if len(x) + len(y) > 2000:
                return None
            x_tokens, y_tokens = _diff_tokens(x, table_cell=True), _diff_tokens(y, table_cell=True)
            parts = []
            for tag, i, j, k, l in difflib.SequenceMatcher(None, x_tokens, y_tokens, autojunk=False).get_opcodes():
                if tag == "equal":
                    parts.append(_render_diff_tokens(y_tokens[k:l]))
                    continue
                if i != j:
                    parts.append(f'<del class="d">{_render_diff_tokens(x_tokens[i:j])}</del>')
                    deleted += count_meaningful_tokens(_diff_tokens("".join(x_tokens[i:j])))
                if k != l:
                    parts.append(f'<ins class="i">{_render_diff_tokens(y_tokens[k:l])}</ins>')
                    added += count_meaningful_tokens(_diff_tokens("".join(y_tokens[k:l])))
            changed[row, col] = "".join(parts)
            if len(measurements) < 20:
                measurements.extend(
                    {**change, "row": row, "col": col}
                    for change in find_measurement_changes(x, y)[:20 - len(measurements)]
                )
    return DiffParagraph(kind="replace", html_content=render_markdown_table(new, changed),
                         clean_html=after, before_html=before, plain_text=strip_md_inline(new),
                         added_units=added, deleted_units=deleted, block_kind="table",
                         measurement_changes=measurements)


def diff_paragraph_pair(old_para: str, new_para: str) -> list[DiffParagraph]:
    old_bkind, old_clean = render_rich_block(old_para)
    new_bkind, new_clean = render_rich_block(new_para)

    if old_bkind == new_bkind == "table" and old_para.lstrip().startswith("|") and new_para.lstrip().startswith("|"):
        granular = _table_diff(old_para, new_para, old_clean, new_clean)
        if granular:
            return [granular]

    # For display equations, tables, or standalone image links, render cleanly instead of raw char-diff
    if old_bkind in ("math", "table", "image") or new_bkind in ("math", "table", "image"):
        return [
            DiffParagraph(
                kind="replace",
                html_content=new_clean,
                clean_html=new_clean,
                before_html=old_clean,
                plain_text=strip_md_inline(new_para),
                added_units=count_meaningful_tokens(TOKEN_RE.findall(new_para)),
                deleted_units=count_meaningful_tokens(TOKEN_RE.findall(old_para)),
                block_kind=new_bkind,
            )
        ]

    old_tokens = _diff_tokens(old_para)
    new_tokens = _diff_tokens(new_para)

    if (
        len(old_tokens) + len(new_tokens) > MAX_DIFF_PARAGRAPH_TOKENS
        or difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False).quick_ratio()
        < DIFF_WORD_RATIO_THRESHOLD
    ):
        return [
            DiffParagraph(
                kind="delete",
                html_content=old_clean,
                clean_html="",
                before_html=old_clean,
                plain_text=strip_md_inline(old_para),
                added_units=0,
                deleted_units=count_meaningful_tokens(old_tokens),
                block_kind=old_bkind,
            ),
            DiffParagraph(
                kind="insert",
                html_content=new_clean,
                clean_html=new_clean,
                before_html="",
                plain_text=strip_md_inline(new_para),
                added_units=count_meaningful_tokens(new_tokens),
                deleted_units=0,
                block_kind=new_bkind,
            ),
        ]

    matcher = difflib.SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    chunks: list[str] = []
    added = 0
    deleted = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            chunks.append(_render_diff_tokens(new_tokens[j1:j2], prose_markup=True))
        elif tag == "delete":
            seg = "".join(old_tokens[i1:i2])
            deleted += count_meaningful_tokens(old_tokens[i1:i2])
            if seg.strip():
                chunks.append(f'<del class="d">{_render_diff_tokens(old_tokens[i1:i2])}</del>')
            else:
                chunks.append(html.escape(seg))
        elif tag == "insert":
            seg = "".join(new_tokens[j1:j2])
            added += count_meaningful_tokens(new_tokens[j1:j2])
            if seg.strip():
                chunks.append(f'<ins class="i">{_render_diff_tokens(new_tokens[j1:j2])}</ins>')
            else:
                chunks.append(html.escape(seg))
        elif tag == "replace":
            old_seg = "".join(old_tokens[i1:i2])
            new_seg = "".join(new_tokens[j1:j2])
            deleted += count_meaningful_tokens(old_tokens[i1:i2])
            added += count_meaningful_tokens(new_tokens[j1:j2])
            if old_seg.strip():
                chunks.append(f'<del class="d">{_render_diff_tokens(old_tokens[i1:i2])}</del>')
            if new_seg.strip():
                chunks.append(f'<ins class="i">{_render_diff_tokens(new_tokens[j1:j2])}</ins>')

    return [
        DiffParagraph(
            kind="replace",
            html_content="".join(chunks),
            clean_html=new_clean,
            before_html=old_clean,
            plain_text=strip_md_inline(new_para),
            added_units=added,
            deleted_units=deleted,
            block_kind=new_bkind,
            measurement_changes=find_measurement_changes(old_para, new_para),
        )
    ]


def diff_paragraph_list_full(old_paras: list[str], new_paras: list[str]) -> list[DiffParagraph]:
    """Return full aligned paragraph stream with stable target_para_index for current-manuscript paragraphs."""
    sm = difflib.SequenceMatcher(None, old_paras, new_paras, autojunk=False)
    results: list[DiffParagraph] = []
    p_idx = 0
    t_idx = 0

    def push(dp: DiffParagraph) -> None:
        nonlocal p_idx, t_idx
        dp.para_index = p_idx
        p_idx += 1
        if dp.kind == "delete":
            dp.target_para_index = None
        else:
            dp.target_para_index = t_idx
            t_idx += 1
        results.append(dp)

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for p in new_paras[j1:j2]:
                bkind, clean = render_rich_block(p)
                push(
                    DiffParagraph(
                        kind="equal",
                        html_content=clean,
                        clean_html=clean,
                        before_html=clean,
                        plain_text=strip_md_inline(p),
                        added_units=0,
                        deleted_units=0,
                        block_kind=bkind,
                    )
                )
        elif tag == "delete":
            for p in old_paras[i1:i2]:
                bkind, clean = render_rich_block(p)
                toks = TOKEN_RE.findall(clean_md_source(p))
                push(
                    DiffParagraph(
                        kind="delete",
                        html_content=clean,
                        clean_html="",
                        before_html=clean,
                        plain_text=strip_md_inline(p),
                        added_units=0,
                        deleted_units=count_meaningful_tokens(toks),
                        block_kind=bkind,
                    )
                )
        elif tag == "insert":
            for p in new_paras[j1:j2]:
                bkind, clean = render_rich_block(p)
                toks = TOKEN_RE.findall(clean_md_source(p))
                push(
                    DiffParagraph(
                        kind="insert",
                        html_content=clean,
                        clean_html=clean,
                        before_html="",
                        plain_text=strip_md_inline(p),
                        added_units=count_meaningful_tokens(toks),
                        deleted_units=0,
                        block_kind=bkind,
                    )
                )
        elif tag == "replace":
            old_slice = old_paras[i1:i2]
            new_slice = new_paras[j1:j2]
            common = min(len(old_slice), len(new_slice))
            for k in range(common):
                for dp in diff_paragraph_pair(old_slice[k], new_slice[k]):
                    push(dp)
            for p in old_slice[common:]:
                bkind, clean = render_rich_block(p)
                toks = TOKEN_RE.findall(clean_md_source(p))
                push(
                    DiffParagraph(
                        kind="delete",
                        html_content=clean,
                        clean_html="",
                        before_html=clean,
                        plain_text=strip_md_inline(p),
                        added_units=0,
                        deleted_units=count_meaningful_tokens(toks),
                        block_kind=bkind,
                    )
                )
            for p in new_slice[common:]:
                bkind, clean = render_rich_block(p)
                toks = TOKEN_RE.findall(clean_md_source(p))
                push(
                    DiffParagraph(
                        kind="insert",
                        html_content=clean,
                        clean_html=clean,
                        before_html="",
                        plain_text=strip_md_inline(p),
                        added_units=count_meaningful_tokens(toks),
                        deleted_units=0,
                        block_kind=bkind,
                    )
                )
    return results


def compute_document_sections(old_text: str | None, new_text: str) -> list[DiffSection]:
    new_secs = _split_into_sections_with_levels(new_text)
    if old_text is None:
        sections: list[DiffSection] = []
        for idx, (nh, np, nlvl) in enumerate(new_secs):
            paras = diff_paragraph_list_full(np, np)
            sections.append(
                DiffSection(
                    heading=nh,
                    paragraphs=paras,
                    added_units=0,
                    deleted_units=0,
                    section_id=f"sec-{idx}",
                    section_key=normalize_section_key(nh),
                    has_changes=False,
                    level=nlvl,
                )
            )
        return sections

    old_secs = _split_into_sections_with_levels(old_text)
    def comparable_heading(raw: str) -> str:
        label = re.sub(r"^(\d+(?:\.\d+)*)[.、．\s]+", r"\1 ", raw.strip().casefold())
        if re.fullmatch(r"(?:references?|参考文献)\s*[:：]?", label):
            return "references"
        return label

    old_heads = [comparable_heading(h) for h, _, _ in old_secs]
    new_heads = [comparable_heading(h) for h, _, _ in new_secs]
    sm = difflib.SequenceMatcher(None, old_heads, new_heads, autojunk=False)

    sections = []

    def append_sec(heading: str, paras: list[DiffParagraph], prev_heading: str | None = None, level: int = 1) -> None:
        add_n = sum(p.added_units for p in paras)
        del_n = sum(p.deleted_units for p in paras)
        changed = any(p.kind != "equal" for p in paras) or (bool(prev_heading) and prev_heading != heading)
        sections.append(
            DiffSection(
                heading=heading,
                paragraphs=paras,
                added_units=add_n,
                deleted_units=del_n,
                prev_heading=prev_heading if (prev_heading and prev_heading != heading) else None,
                section_id=f"sec-{len(sections)}",
                section_key=normalize_section_key(heading),
                has_changes=changed,
                level=level,
            )
        )

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                oh, op, _ = old_secs[i1 + k]
                nh, np, nlvl = new_secs[j1 + k]
                append_sec(nh, diff_paragraph_list_full(op, np), prev_heading=oh, level=nlvl)
        elif tag == "delete":
            for oh, op, olvl in old_secs[i1:i2]:
                append_sec(oh, diff_paragraph_list_full(op, []), level=olvl)
        elif tag == "insert":
            for nh, np, nlvl in new_secs[j1:j2]:
                append_sec(nh, diff_paragraph_list_full([], np), level=nlvl)
        elif tag == "replace":
            old_slice = old_secs[i1:i2]
            new_slice = new_secs[j1:j2]

            def _sec_match_score(oi: int, nj: int) -> float:
                oh, op, olvl = old_slice[oi]
                nh, np, nlvl = new_slice[nj]
                ch_o, ch_n = comparable_heading(oh), comparable_heading(nh)
                # 1. Paper title rewrite at document start (both H1, no body or short title block)
                if i1 + oi == 0 and j1 + nj == 0 and olvl == 1 and nlvl == 1 and (not op and not np):
                    return 0.75
                # 2. Same numeric section prefix (e.g. "4.1 Old" vs "4.1 New")
                m_o = re.match(r"^(\d+(?:\.\d+)*)\s+", ch_o)
                m_n = re.match(r"^(\d+(?:\.\d+)*)\s+", ch_n)
                head_ratio = difflib.SequenceMatcher(None, ch_o, ch_n, autojunk=False).ratio()
                if m_o and m_n and m_o.group(1) == m_n.group(1):
                    return max(0.75, head_ratio)
                # 3. Body content overlap via 4-gram shingles (avoids false matches from common single CJK characters)
                o_body = re.sub(r"\s+", "", " ".join(op)[:4000]).casefold()
                n_body = re.sub(r"\s+", "", " ".join(np)[:4000]).casefold()
                body_overlap = 0.0
                if len(o_body) >= 16 and len(n_body) >= 16:
                    o_grams = {o_body[idx:idx + 4] for idx in range(len(o_body) - 3)}
                    n_grams = {n_body[idx:idx + 4] for idx in range(len(n_body) - 3)}
                    common_grams = len(o_grams & n_grams)
                    dice = (2.0 * common_grams) / max(1, len(o_grams) + len(n_grams))
                    min_cov = common_grams / max(1, min(len(o_grams), len(n_grams)))
                    len_ratio = max(len(o_grams), len(n_grams)) / max(1, min(len(o_grams), len(n_grams)))
                    if common_grams >= 10 and (dice >= 0.28 or (min_cov >= 0.45 and len_ratio <= 3.5)):
                        body_overlap = max(dice, min_cov * 0.8)
                if head_ratio >= 0.50:
                    return max(head_ratio, body_overlap)
                if body_overlap >= 0.28:
                    return body_overlap
                return 0.0

            m_len, n_len = len(old_slice), len(new_slice)
            pairs: list[tuple[int, int]] = []
            if m_len * n_len <= 2500:
                scores = [[_sec_match_score(a, b) for b in range(n_len)] for a in range(m_len)]
                dp = [[0.0] * (n_len + 1) for _ in range(m_len + 1)]
                for a in range(m_len - 1, -1, -1):
                    for b in range(n_len - 1, -1, -1):
                        best = dp[a + 1][b]
                        if dp[a][b + 1] > best:
                            best = dp[a][b + 1]
                        if scores[a][b] > 0.0:
                            cand = scores[a][b] + dp[a + 1][b + 1]
                            if cand > best:
                                best = cand
                        dp[a][b] = best
                a = b = 0
                while a < m_len and b < n_len:
                    if scores[a][b] > 0.0 and abs(dp[a][b] - (scores[a][b] + dp[a + 1][b + 1])) < 1e-9:
                        pairs.append((a, b))
                        a += 1
                        b += 1
                    elif dp[a + 1][b] >= dp[a][b + 1]:
                        a += 1
                    else:
                        b += 1
            else:
                for k in range(min(m_len, n_len)):
                    if _sec_match_score(k, k) > 0.0:
                        pairs.append((k, k))

            prev_o = prev_n = 0
            for po, pn in pairs:
                for oh, op, olvl in old_slice[prev_o:po]:
                    append_sec(oh, diff_paragraph_list_full(op, []), level=olvl)
                for nh, np, nlvl in new_slice[prev_n:pn]:
                    append_sec(nh, diff_paragraph_list_full([], np), level=nlvl)
                oh, op, _ = old_slice[po]
                nh, np, nlvl = new_slice[pn]
                append_sec(nh, diff_paragraph_list_full(op, np), prev_heading=oh, level=nlvl)
                prev_o, prev_n = po + 1, pn + 1
            for oh, op, olvl in old_slice[prev_o:]:
                append_sec(oh, diff_paragraph_list_full(op, []), level=olvl)
            for nh, np, nlvl in new_slice[prev_n:]:
                append_sec(nh, diff_paragraph_list_full([], np), level=nlvl)

    return sections


MAX_COMPARE_VERSIONS = 25


def build_manuscript_diffs(
    root: Path,
    active: dict[str, FileEntry],
    prev_by_lang: dict[str, FileEntry],
    git_changes: list[tuple[str, str]],
    older_by_lang: dict[str, list[FileEntry]] | None = None,
    explicit_baseline: bool = False,
    read_warnings: list[str] | None = None,
    file_status: list[dict[str, Any]] | None = None,
    has_git: bool = False,
) -> list[ManuscriptDiff]:
    dirty_paths = {rel for _, rel in git_changes}
    results: list[ManuscriptDiff] = []

    def _build_extra_baselines(
        lang: str,
        curr: FileEntry,
        curr_text: str,
        primary: ManuscriptDiff,
    ) -> list[CompareBaseline]:
        m_git = re.search(r"Git ([0-9a-f]{7,})", primary.pair_label)
        base_label = (
            (f"Git {m_git.group(1)}" if m_git else "上次保存")
            if primary.source_kind == "workspace"
            else (
                f"v{prev_by_lang[lang].version}"
                if lang in prev_by_lang and prev_by_lang[lang].version is not None
                else (Path(primary.prev_rel).name if primary.prev_rel else curr.name)
            )
        )
        baselines: list[CompareBaseline] = [
            CompareBaseline(
                id="default",
                label=base_label,
                pair_label=primary.pair_label,
                prev_rel=primary.prev_rel,
                source_kind=primary.source_kind,
                sections=[],
                total_added=primary.total_added,
                total_deleted=primary.total_deleted,
            )
        ]
        seen_rels: set[str] = {curr.rel_path}
        if primary.prev_rel:
            seen_rels.add(primary.prev_rel)

        cands: list[FileEntry] = []
        if lang in prev_by_lang:
            cands.append(prev_by_lang[lang])
        if older_by_lang and lang in older_by_lang:
            cands.extend(older_by_lang[lang])

        for cand in cands:
            if len(baselines) >= MAX_COMPARE_VERSIONS:
                break
            if cand.rel_path in seen_rels:
                continue
            seen_rels.add(cand.rel_path)
            cand_raw = read_manuscript_text(root, cand.abs_path)
            if not cand_raw:
                continue
            cand_text = clean_tex_source(cand_raw) if cand.ext == ".tex" else (clean_md_for_review(cand_raw) if cand.ext == ".md" else cand_raw)
            cand_secs = compute_document_sections(cand_text, curr_text)
            if cand.version is not None and curr.version is not None:
                lbl = f"v{cand.version}"
                plbl = f"v{cand.version} → v{curr.version}"
            elif cand.name == curr.name and cand.rel_path != curr.rel_path:
                lbl = cand.rel_path
                plbl = f"{cand.rel_path} → {curr.rel_path}"
            else:
                lbl = cand.name
                plbl = f"{cand.name} → {curr.name}"
            baselines.append(
                CompareBaseline(
                    id=f"ver:{cand.rel_path}",
                    label=lbl,
                    pair_label=plbl,
                    prev_rel=cand.rel_path,
                    source_kind="version",
                    sections=cand_secs,
                    total_added=sum(s.added_units for s in cand_secs),
                    total_deleted=sum(s.deleted_units for s in cand_secs),
                )
            )
        return baselines

    for lang in ("zh", "en"):
        if lang not in active:
            continue
        curr = active[lang]
        curr_deps: set[str] = set()
        curr_raw = read_manuscript_text(root, curr.abs_path, used_deps=curr_deps if curr.ext == ".tex" else None)
        if curr_raw is None:
            curr_fail = diagnose_manuscript_read_failure(root, curr.abs_path)
            reason_txt = curr_fail["reason"]
            next_step = curr_fail["next_step"]
            code = curr_fail["code"]
            if read_warnings is not None:
                read_warnings.append(f"无法读取主稿 {curr.rel_path}（{reason_txt}），已跳过差异比较；建议：{next_step}")
            if file_status is not None:
                file_status.append({
                    "scope": "active",
                    "code": code,
                    "rel": curr.rel_path,
                    "message": f"主稿 {curr.rel_path} 读取失败：{reason_txt}",
                    "next_step": next_step,
                })
            results.append(
                ManuscriptDiff(
                    lang=lang,
                    curr_rel=curr.rel_path,
                    prev_rel=None,
                    pair_label=f"{curr.name} · 读取受限",
                    source_kind="none",
                    sections=[],
                    total_added=0,
                    total_deleted=0,
                    content_hash="",
                )
            )
            continue
        curr_norm = curr_raw.replace("\r\n", "\n").replace("\r", "\n")
        if curr.ext == ".tex":
            curr_text = clean_tex_source(curr_raw)
        elif curr.ext == ".md":
            curr_text = clean_md_for_review(curr_raw)
        else:
            curr_text = curr_raw
        chash = short_hash(curr_text)

        primary: ManuscriptDiff | None = None
        is_curr_dirty = (curr.rel_path in dirty_paths) or bool(curr_deps & dirty_paths)
        if not explicit_baseline and is_curr_dirty and curr.ext != ".docx":
            head_raw = (
                read_git_tex_with_inputs(root, "HEAD", curr.rel_path)
                if curr.ext == ".tex"
                else run_git_readonly(root, ["show", f"HEAD:{curr.rel_path}"])
            )
            if head_raw is not None and head_raw.replace("\r\n", "\n").replace("\r", "\n") != curr_norm:
                head_text = clean_tex_source(head_raw) if curr.ext == ".tex" else (clean_md_for_review(head_raw) if curr.ext == ".md" else head_raw)
                secs = compute_document_sections(head_text, curr_text)
                primary = ManuscriptDiff(
                    lang=lang,
                    curr_rel=curr.rel_path,
                    prev_rel=None,
                    pair_label=f"{curr.name} · 上次保存 → 当前修改",
                    source_kind="workspace",
                    sections=secs,
                    total_added=sum(s.added_units for s in secs),
                    total_deleted=sum(s.deleted_units for s in secs),
                    content_hash=chash,
                )

        if primary is None:
            prev = prev_by_lang.get(lang)
            if prev is not None:
                prev_raw = read_manuscript_text(root, prev.abs_path)
                if prev_raw is None:
                    prev_fail = diagnose_manuscript_read_failure(root, prev.abs_path)
                    p_reason = prev_fail["reason"]
                    p_next = prev_fail["next_step"]
                    p_code = prev_fail["code"]
                    if read_warnings is not None:
                        read_warnings.append(f"无法读取对照基线 {prev.rel_path}（{p_reason}），已仅显示现行主稿；建议：{p_next}")
                    if file_status is not None:
                        file_status.append({
                            "scope": "baseline",
                            "code": p_code,
                            "rel": prev.rel_path,
                            "message": f"对照基线 {prev.rel_path} 读取失败：{p_reason}",
                            "next_step": p_next,
                        })
                else:
                    prev_text = clean_tex_source(prev_raw) if prev.ext == ".tex" else (clean_md_for_review(prev_raw) if prev.ext == ".md" else prev_raw)
                    secs = compute_document_sections(prev_text, curr_text)
                    if prev.version is not None and curr.version is not None:
                        pair_label = f"v{prev.version} → v{curr.version}"
                    elif prev.name == curr.name and prev.rel_path != curr.rel_path:
                        pair_label = f"{prev.rel_path} → {curr.rel_path}"
                    else:
                        pair_label = f"{prev.name} → {curr.name}"
                    primary = ManuscriptDiff(
                        lang=lang,
                        curr_rel=curr.rel_path,
                        prev_rel=prev.rel_path,
                        pair_label=pair_label,
                        source_kind="version",
                        sections=secs,
                        total_added=sum(s.added_units for s in secs),
                        total_deleted=sum(s.deleted_units for s in secs),
                        content_hash=chash,
                    )

        if primary is None and not explicit_baseline and has_git and curr.ext != ".docx":
            log_paths = sorted({curr.rel_path} | curr_deps)
            log_out = run_git_readonly(root, ["log", "-n", "5", "--format=%H", "--"] + log_paths)
            if log_out:
                for sha in [ln.strip() for ln in log_out.splitlines() if ln.strip()]:
                    hist_raw = (
                        read_git_tex_with_inputs(root, sha, curr.rel_path)
                        if curr.ext == ".tex"
                        else run_git_readonly(root, ["show", f"{sha}:{curr.rel_path}"])
                    )
                    if hist_raw is None or hist_raw.replace("\r\n", "\n").replace("\r", "\n") == curr_norm:
                        continue
                    hist_text = clean_tex_source(hist_raw) if curr.ext == ".tex" else (clean_md_for_review(hist_raw) if curr.ext == ".md" else hist_raw)
                    secs = compute_document_sections(hist_text, curr_text)
                    primary = ManuscriptDiff(
                        lang=lang,
                        curr_rel=curr.rel_path,
                        prev_rel=None,
                        pair_label=f"{curr.name} · Git {sha[:7]} → 当前版本",
                        source_kind="workspace",
                        sections=secs,
                        total_added=sum(s.added_units for s in secs),
                        total_deleted=sum(s.deleted_units for s in secs),
                        content_hash=chash,
                    )
                    break

        if primary is None:
            secs = compute_document_sections(None, curr_text)
            primary = ManuscriptDiff(
                lang=lang,
                curr_rel=curr.rel_path,
                prev_rel=None,
                pair_label=curr.name,
                source_kind="none",
                sections=secs,
                total_added=0,
                total_deleted=0,
                content_hash=chash,
            )
            if file_status is not None and not any(
                fs.get("scope") == "baseline" and fs.get("rel") == (prev_by_lang[lang].rel_path if lang in prev_by_lang else "")
                for fs in file_status
            ):
                file_status.append({
                    "scope": "baseline",
                    "code": "no_baseline",
                    "rel": curr.rel_path,
                    "message": f"当前稿 {curr.rel_path} 暂无可对照的历史基线，仅展示正文阅读视图",
                    "next_step": "如需查看修订对比，请将上一版稿件放入项目目录，或通过 --baseline <相对路径> 指定对照稿",
                })

        primary.compare_baselines = _build_extra_baselines(lang, curr, curr_text, primary)
        results.append(primary)

    return results


# =============================================================================
# 5. Conservative Archive Candidates & Safe Move Command
# =============================================================================


def build_archive_candidates(
    root: Path,
    entries: list[FileEntry],
    active: dict[str, FileEntry],
    prev_by_lang: dict[str, FileEntry],
    older_by_lang: dict[str, list[FileEntry]],
    meta: dict[str, Any],
    active_texts: list[str],
    extra_protected_rels: set[str] | None = None,
) -> tuple[list[ArchiveCandidate], str]:
    protected_rels = (
        {e.rel_path for e in active.values()}
        | {e.rel_path for e in prev_by_lang.values()}
        | set(extra_protected_rels or set())
    )
    protected_names: set[str] = set(meta.get("referenced_names", set()))

    for txt in active_texts:
        for m in re.findall(r"[A-Za-z0-9_\-\u4e00-\u9fff]+\.(?:png|jpg|jpeg|svg|pdf|tif|tiff|csv|xlsx|md|docx|tex|bib|py)", txt, re.IGNORECASE):
            protected_names.add(m.lower())
        for m in re.findall(r"\\(?:includegraphics(?:\[[^\]]*\])?|bibliography|input|include)\{([^{}\n]+)\}", txt):
            for part in m.split(","):
                name = Path(part.strip()).name.lower()
                if name:
                    protected_names.add(name)
                    if "." not in name:
                        for ext in (".tex", ".bib", ".png", ".pdf", ".jpg", ".svg"):
                            protected_names.add(name + ext)

    candidates: list[ArchiveCandidate] = []
    seen: set[str] = set()

    for lang_list in older_by_lang.values():
        for e in lang_list:
            if e.rel_path in protected_rels or e.rel_path in seen:
                continue
            if e.name.lower() in protected_names or e.rel_path.lower() in protected_names:
                continue
            seen.add(e.rel_path)
            candidates.append(
                ArchiveCandidate(
                    rel_path=e.rel_path,
                    name=e.name,
                    size=e.size,
                    mtime=e.mtime,
                    category="旧版本",
                )
            )

    for e in entries:
        if e.rel_path in protected_rels or e.rel_path in seen:
            continue
        if any(part.lower() == "_history" for part in Path(e.rel_path).parts):
            continue
        if e.name.lower() in protected_names:
            continue
        if is_backup_name(e.name) or any(part.lower().startswith(".bak") for part in Path(e.rel_path).parts):
            seen.add(e.rel_path)
            candidates.append(
                ArchiveCandidate(
                    rel_path=e.rel_path,
                    name=e.name,
                    size=e.size,
                    mtime=e.mtime,
                    category="备份",
                )
            )

    candidates.sort(key=lambda c: (0 if c.category == "旧版本" else 1, c.rel_path))
    return candidates, generate_archive_command(root, candidates)


def ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def generate_archive_command(root: Path, candidates: list[ArchiveCandidate]) -> str:
    if not candidates:
        return ""
    today = dt.date.today().isoformat()
    lines: list[str] = []
    if os.name == "nt":
        for c in candidates:
            src = str(root / Path(c.rel_path))
            dst_dir = str(root / "_archive" / today / Path(c.rel_path).parent)
            lines.append(
                f"New-Item -ItemType Directory -Force -Path {ps_quote(dst_dir)} | Out-Null; "
                f"Move-Item -LiteralPath {ps_quote(src)} -Destination {ps_quote(dst_dir)}"
            )
    else:
        for c in candidates:
            src = str(root / Path(c.rel_path))
            dst_dir = str(root / "_archive" / today / Path(c.rel_path).parent)
            lines.append(f"mkdir -p {sh_quote(dst_dir)} && mv -n {sh_quote(src)} {sh_quote(dst_dir)}/")
    return "\n".join(lines)


# =============================================================================
# 6. Plan B Exact Anchor Binding + Workbench Payload Assembly
# =============================================================================


def _ledger_file_matches_target(rev_file: str, curr_rel: str) -> bool:
    """Return False when a ledger entry explicitly targets a different manuscript family/track."""
    if not rev_file or not curr_rel:
        return True
    rf = rev_file.replace("\\", "/").strip()
    cf = curr_rel.replace("\\", "/").strip()
    if rf.lower() == cf.lower():
        return True
    if compute_family_key(rf) == compute_family_key(cf):
        return True
    # Also allow cross-dir same-stem family (e.g. versions/manuscript_v36.md vs 01_主稿/manuscript_v37.md)
    rf_name = Path(compute_family_key(rf)).name
    cf_name = Path(compute_family_key(cf)).name
    return rf_name == cf_name


def _find_all_occurrences(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    hits: list[int] = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx < 0:
            break
        hits.append(idx)
        start = idx + max(1, len(needle))
    return hits


def anchor_ledger_to_sections(
    sections: list[DiffSection],
    history: dict[str, Any],
    curr_rel: str = "",
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    """Bind Plan-B paragraph ledger entries (exact vs ambiguous vs stale) using file + quote + prefix/suffix."""
    sec_reasons_map: dict[str, list[dict[str, Any]]] = {}
    para_reasons_map: dict[str, list[dict[str, Any]]] = {}

    sec_by_key: dict[str, list[DiffSection]] = {}
    for s in sections:
        sec_by_key.setdefault(s.section_key, []).append(s)

    # 1. Plan B paragraph revisions with strict file + context disambiguation
    for rev in history.get("ledger_revisions", []):
        if rev.get("target_type") != "paragraph":
            continue
        if not _ledger_file_matches_target(rev.get("file") or "", curr_rel):
            continue

        quote = rev.get("quote") or ""
        prefix = (rev.get("prefix") or "").strip()
        suffix = (rev.get("suffix") or "").strip()
        hint_para_idx = rev.get("para_index")
        skey = rev.get("section_key") or ""
        matched_sec_id: str | None = None
        matched_para_idx: int | None = None

        # Search within matching section first, then across all sections
        search_secs = sec_by_key.get(skey, []) if skey else []
        if not search_secs:
            search_secs = sections

        raw_hits: list[tuple[DiffSection, DiffParagraph, int]] = []
        if quote:
            for sec in search_secs:
                for p in sec.paragraphs:
                    if p.kind == "delete":
                        continue
                    for pos in _find_all_occurrences(p.plain_text, quote):
                        raw_hits.append((sec, p, pos))

        filtered_hits = raw_hits
        if len(filtered_hits) > 0 and (prefix or suffix):
            ctx_hits: list[tuple[DiffSection, DiffParagraph, int]] = []
            for sec, p, pos in filtered_hits:
                before_txt = p.plain_text[max(0, pos - max(len(prefix) + 8, 24)) : pos]
                after_txt = p.plain_text[pos + len(quote) : pos + len(quote) + max(len(suffix) + 8, 24)]
                pre_ok = (not prefix) or (prefix in before_txt)
                suf_ok = (not suffix) or (suffix in after_txt)
                if pre_ok and suf_ok:
                    ctx_hits.append((sec, p, pos))
            filtered_hits = ctx_hits

        if len(filtered_hits) > 1 and isinstance(hint_para_idx, int):
            idx_hits = [
                h for h in filtered_hits
                if h[1].target_para_index == hint_para_idx
            ]
            if len(idx_hits) == 1:
                filtered_hits = idx_hits

        unique_paras = list(dict.fromkeys((h[0].section_id, h[1].para_index) for h in filtered_hits))
        if len(unique_paras) == 1:
            if not rev.get("file") and not skey:
                match_state = "ambiguous"
            else:
                matched_sec_id, matched_para_idx = unique_paras[0]
                match_state = "exact"
        elif len(unique_paras) > 1:
            match_state = "ambiguous"
        else:
            match_state = "stale"

        if match_state == "stale" and quote and search_secs:
            sample_txt = " ".join(p.plain_text for p in search_secs[0].paragraphs[:3])
            quote_is_cjk = bool(CJK_RE.search(quote))
            sec_is_cjk = bool(CJK_RE.search(sample_txt))
            if quote_is_cjk != sec_is_cjk:
                match_state = "section"

        entry_payload = {
            "event_id": rev["event_id"],
            "version": rev["to_version"] or rev["date"],
            "from_version": rev["from_version"],
            "date": rev["date"],
            "reason_tag": rev["reason_tag"],
            "why": rev["why"],
            "trigger": rev["trigger"],
            "quote": quote,
            "before_snippet": rev["before_snippet"],
            "after_snippet": rev["after_snippet"],
            "source": "revision_ledger.jsonl",
            "superseded": rev.get("superseded", False),
            "match_state": match_state,
        }

        if matched_sec_id is not None and matched_para_idx is not None:
            key = f"{matched_sec_id}:{matched_para_idx}"
            para_reasons_map.setdefault(key, []).append(entry_payload)
            sec_reasons_map.setdefault(matched_sec_id, []).append(entry_payload)
        else:
            # Explicit stale/ambiguous fallback: never pretend it uniquely points to a live paragraph
            target_secs = sec_by_key.get(skey, [])
            if target_secs:
                sec_reasons_map.setdefault(target_secs[0].section_id, []).append(entry_payload)

    # 2. Plan A section-level reasons from existing project logs
    plan_a_by_key = history.get("section_reasons", {})
    for sec in sections:
        existing_whys = {r["why"][:28] for r in sec_reasons_map.get(sec.section_id, [])}
        # Match exact key or parent major section (e.g. "4" for "4.1" only if exact empty)
        candidates = list(plan_a_by_key.get(sec.section_key, []))
        for item in candidates:
            if item["why"][:28] in existing_whys:
                continue
            existing_whys.add(item["why"][:28])
            sec_reasons_map.setdefault(sec.section_id, []).append(
                {
                    "event_id": "",
                    "version": item.get("version", ""),
                    "from_version": "",
                    "date": item.get("date", ""),
                    "reason_tag": item.get("reason_tag", "版本演进"),
                    "why": item["why"],
                    "trigger": item.get("source", ""),
                    "quote": "",
                    "before_snippet": "",
                    "after_snippet": "",
                    "source": item.get("source", ""),
                    "superseded": False,
                    "match_state": "section",
                }
            )

    # Sort section reasons so active (non-superseded) and newest entries always precede superseded ones before UI cap
    for sid, rlist in sec_reasons_map.items():
        rlist.sort(key=lambda r: (1 if r.get("superseded") else 0, -(int(re.search(r"\d+", r.get("version") or "0").group(0)) if re.search(r"\d+", r.get("version") or "") else 0)))
    return sec_reasons_map, para_reasons_map


def _build_version_title_map(history: dict[str, Any]) -> dict[str, str]:
    """Map lowercase version tags (e.g. 'v40') to concise human-readable labels from timeline."""
    out: dict[str, str] = {}
    for item in history.get("timeline", []):
        ver = str(item.get("version") or "").strip().lower()
        if not ver or not ver.startswith("v"):
            continue
        if ver in out:
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        # Strip redundant leading version tag or punctuation
        title = re.sub(r"^v\d{1,3}\s*[·：:、\-\s]*", "", title, flags=re.IGNORECASE).strip()
        title = re.sub(r"\s*（[^）]{12,}）$", "", title).strip()
        if len(title) > 22:
            title = title[:21] + "…"
        if title:
            out[ver] = title
    return out


_MD_IMG_ATTR_RE = re.compile(r'data-md-(alt|src)="([^"]*)"')
_SUBFIG_PREFIX_RE = re.compile(r"^(?:[A-Za-z]\s*[—–\-:：.]|[（(][A-Za-z0-9][)）])")
_EMBEDDED_CAPTION_START_RE = re.compile(
    rf"(?:\s+)(?=(?:附?图\s*{FIGURE_NUMBER_ZH}|fig(?:ure)?\.?\s*{FIGURE_NUMBER})(?=[a-z]?(?:\s+\S|[:：.。|—–-])))",
    re.IGNORECASE,
)


def _extract_md_image_label(clean_html: str) -> str:
    attrs = {k: html.unescape(v) for k, v in _MD_IMG_ATTR_RE.findall(clean_html or "")}
    src = attrs.get("src", "").strip()
    alt = attrs.get("alt", "").strip()
    if src:
        fname = src.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        parsed = parse_figure_label(fname)
        if parsed:
            return parsed[0]
    if alt:
        parsed = parse_figure_label(alt)
        if parsed:
            return parsed[0]
    return ""


def _match_caption_candidate(txt: str) -> tuple[str, re.Match[str]] | None:
    stripped = txt.strip()
    m = FIGURE_CAPTION_RE.match(stripped)
    if m:
        return stripped, m
    # Support Chinese/bilingual captions where subfigure legend ("A—...; B—...") precedes "图1 ..." in the same paragraph.
    if _SUBFIG_PREFIX_RE.match(stripped):
        for split_m in _EMBEDDED_CAPTION_START_RE.finditer(stripped):
            tail = stripped[split_m.end():].strip()
            cap_m = FIGURE_CAPTION_RE.match(tail)
            if cap_m:
                return tail, cap_m
    return None


def _serialize_diff_sections(
    sections: list[DiffSection],
    sec_reasons: dict[str, list[dict[str, Any]]],
    para_reasons: dict[str, list[dict[str, Any]]],
    available_figs: set[str],
    compact: bool = False,
    fig_captions: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    # Pre-select best anchor per figure label:
    # 1) Explicit standalone Markdown image blocks (![...](...)) take top priority (score 10),
    # 2) Otherwise best formal caption paragraph (supporting leading subfigure legend lines).
    chosen_fig_anchor: dict[str, tuple[str, int]] = {}
    chosen_fig_score: dict[str, int] = {}
    expected_map = fig_captions or {}
    for s in sections:
        sec_is_toc = bool(_TOC_SEC_RE.search(s.heading or ""))
        for p in s.paragraphs:
            if p.kind == "delete":
                continue
            if p.block_kind == "image":
                flbl = _extract_md_image_label(p.clean_html)
                if flbl and flbl in available_figs and chosen_fig_score.get(flbl, 0) < 10:
                    chosen_fig_anchor[flbl] = (s.section_id, p.para_index)
                    chosen_fig_score[flbl] = 10
                continue
            if p.block_kind != "text":
                continue
            found = _match_caption_candidate(p.plain_text)
            if not found:
                continue
            cap_txt, caption = found
            flbl, _ = _figure_label_from_match(caption)
            if flbl not in available_figs:
                continue
            score = _score_figure_caption(cap_txt, caption, sec_is_toc=sec_is_toc, expected_caption=expected_map.get(flbl, ""))
            if score <= 0:
                continue
            if flbl not in chosen_fig_anchor or score > chosen_fig_score[flbl]:
                chosen_fig_anchor[flbl] = (s.section_id, p.para_index)
                chosen_fig_score[flbl] = score

    anchor_to_fig = {loc: flbl for flbl, loc in chosen_fig_anchor.items()}
    secs_json: list[dict[str, Any]] = []
    for s in sections:
        paras_json = []
        for p in s.paragraphs:
            pkey = f"{s.section_id}:{p.para_index}"
            embed_fig = anchor_to_fig.get((s.section_id, p.para_index), "")
            is_eq_compact = compact and p.kind == "equal"
            paras_json.append(
                {
                    "idx": p.para_index,
                    "target_idx": p.target_para_index,
                    "kind": p.kind,
                    "block_kind": p.block_kind,
                    "embed_fig": embed_fig,
                    "clean_html": p.clean_html,
                    "diff_html": "" if is_eq_compact else p.html_content,
                    "before_html": "" if is_eq_compact else p.before_html,
                    "plain": p.plain_text,
                    "reasons": para_reasons.get(pkey, []),
                    **({"measurement_changes": p.measurement_changes} if p.measurement_changes else {}),
                }
            )
        secs_json.append(
            {
                "id": s.section_id,
                "key": s.section_key,
                "heading": s.heading,
                "level": s.level,
                "prev_heading": s.prev_heading or "",
                "added": s.added_units,
                "deleted": s.deleted_units,
                "has_changes": s.has_changes,
                "reasons": sec_reasons.get(s.section_id, [])[:6],
                "paragraphs": paras_json,
            }
        )
    return secs_json


def compute_arbitrary_diff_payload(
    model: dict[str, Any],
    lang: str,
    from_rel: str,
    to_rel: str,
) -> dict[str, Any]:
    """Safely compute a read-only diff between any two known manuscript versions of the same language."""
    all_vers: list[FileEntry] = model.get("all_versions_by_lang", {}).get(lang, [])
    by_rel = {e.rel_path: e for e in all_vers}
    if from_rel not in by_rel or to_rel not in by_rel:
        raise ValueError("invalid_version")
    if from_rel == to_rel:
        raise ValueError("same_version")

    src = by_rel[from_rel]
    dst = by_rel[to_rel]
    root_path = Path(model["root"])
    src_raw = read_manuscript_text(root_path, src.abs_path)
    dst_raw = read_manuscript_text(root_path, dst.abs_path)
    if src_raw is None or dst_raw is None:
        raise ValueError("unreadable_version")
    src_text = clean_tex_source(src_raw) if src.ext == ".tex" else (clean_md_for_review(src_raw) if src.ext == ".md" else src_raw)
    dst_text = clean_tex_source(dst_raw) if dst.ext == ".tex" else (clean_md_for_review(dst_raw) if dst.ext == ".md" else dst_raw)
    secs = compute_document_sections(src_text, dst_text)

    if src.version is not None and dst.version is not None:
        pair_label = f"v{src.version} → v{dst.version}"
    else:
        pair_label = f"{src.name} → {dst.name}"

    curr_rel = ""
    for e in model.get("active_list", []):
        if e.lang == lang:
            curr_rel = e.rel_path
            break

    available_figs = {f.label for f in model.get("figures", [])} if to_rel == curr_rel else set()
    history = model.get("history", {})
    sec_reasons, para_reasons = (
        anchor_ledger_to_sections(secs, history, curr_rel=to_rel) if to_rel == curr_rel else ({}, {})
    )
    secs_json = _serialize_diff_sections(secs, sec_reasons, para_reasons, available_figs, compact=True)
    return {
        "lang": lang,
        "from_rel": from_rel,
        "to_rel": to_rel,
        "pair_label": pair_label,
        "is_readonly": to_rel != curr_rel,
        "source_kind": "version",
        "total_added": sum(s.added_units for s in secs),
        "total_deleted": sum(s.deleted_units for s in secs),
        "sections": secs_json,
    }


def _short_milestone_label(raw_title: str, tag: str, is_first: bool, is_last: bool) -> str:
    if is_last:
        return "现行稿"
    if is_first:
        return "初稿"
    t = re.sub(r"^v\d{1,3}\s*[-–—·:：]?\s*", "", (raw_title or "").strip(), flags=re.IGNORECASE)
    t = re.sub(r"（[^）]*）|\([^)]*\)|《[^》]*》", "", t).strip(" ·—–-:：")
    # Strip generic noise prefixes to reveal real phase meaning
    t = re.sub(r"^(?:第\s*\d+\s*轮|同步|全稿|中文|英文|审阅稿|投稿稿|稿件)\s*", "", t).strip()
    if t and len(t) <= 10:
        return t
    if t:
        return t[:9] + "…"
    return tag or "阶段稿"


def _chapter_num_prefix(heading: str) -> str:
    m = re.match(r"^\s*(?:§\s*)?(\d{1,2})(?:\.\d+)*\b", heading or "")
    return m.group(1) if m else ""


def _chapter_semantic_kind(heading: str) -> str:
    h = (heading or "").strip()
    low = h.lower()
    if re.search(r"参考文献|references\b", low):
        return "refs"
    if re.search(r"结论|conclusions?\b", low):
        return "conclusion"
    if re.search(r"讨论|discussion\b", low):
        return "discussion"
    if re.search(r"结果|results?\b", low):
        return "results"
    if re.search(r"样品|方法|实验|materials?\b|methods?\b", low):
        return "methods"
    if re.search(r"地质背景|研究区|geological\s+setting|study\s+area", low):
        return "setting"
    if re.search(r"引言|前言|绪论|introduction\b", low):
        return "intro"
    if re.search(r"abstract\b|english\s+title", low):
        return "en_abs"
    if re.search(r"摘要", low):
        return "zh_abs"
    return ""


def _display_chapter_name(heading: str, idx: int) -> str:
    h = (heading or "").strip()
    if not h:
        return f"章节 {idx + 1}"
    low = h.lower()
    if re.search(r"参考文献|references\b", low):
        return "参考文献"
    if idx == 0 and len(h) > 18 and not _chapter_num_prefix(h):
        return "标题与摘要"
    if idx == 1 and re.match(r"^[A-Za-z]", h) and not _chapter_num_prefix(h):
        return "英文标题与摘要"
    return h[:18] + ("…" if len(h) > 18 else "")


def build_evolution_heatmap(
    model: dict[str, Any],
    ver_titles: dict[str, str],
    history: dict[str, Any],
    figures_payload: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Build a real section-by-stage evolution heatmap from actual manuscript snapshots."""
    diffs = model.get("diffs") or []
    if not diffs:
        return None
    primary_diff = diffs[0]
    lang = primary_diff.lang
    all_vers: list[FileEntry] = list(model.get("all_versions_by_lang", {}).get(lang, []))
    if len(all_vers) < 2:
        return None

    # Sort chronologically (oldest -> newest)
    chron = sorted(
        all_vers,
        key=lambda e: (e.version if e.version is not None else -1, e.mtime, e.name),
    )
    # Ensure current active manuscript is the final node
    curr_idx = next((i for i, e in enumerate(chron) if e.rel_path == primary_diff.curr_rel), len(chron) - 1)
    if curr_idx != len(chron) - 1:
        curr_e = chron.pop(curr_idx)
        chron.append(curr_e)

    # Index milestone metadata from timeline for smarter milestone picking
    tl_by_ver: dict[str, dict[str, Any]] = {}
    for t in history.get("timeline") or []:
        vk = (t.get("version") or "").lower()
        if vk and vk != "—" and vk not in tl_by_ver:
            tl_by_ver[vk] = t

    max_nodes = 6  # yields up to 5 clean stage columns
    if len(chron) <= max_nodes:
        picked = chron
    else:
        # Exclude the immediate predecessor when we have plenty of versions so the final stage spans a meaningful phase
        trim_tail = 2 if len(chron) >= 16 else 1
        mid = chron[1:-trim_tail]
        buckets = max_nodes - 2
        # Score middle versions by high-value milestone tags (导师/盲审/审稿) + file size jump
        scores: list[float] = []
        for idx_m, e in enumerate(mid):
            prev_e = chron[idx_m]
            size_jump = abs(e.size - prev_e.size) / max(prev_e.size, 1)
            sc = min(size_jump * 4.0, 3.0)
            vk = f"v{e.version}" if e.version is not None else ""
            tl_item = tl_by_ver.get(vk)
            if tl_item:
                tag = tl_item.get("tag") or ""
                title_desc = (tl_item.get("title") or "") + " " + (tl_item.get("summary") or "")
                if tag in {"导师意见", "审稿整改"} or any(k in title_desc for k in ("导师", "盲审", "审稿", "返修")):
                    sc += 8.0
                elif tag in {"数据与口径", "引文与投稿"}:
                    sc += 3.5
                elif tag in {"结构精简", "图件重绘"}:
                    sc += 2.0
                else:
                    sc += 1.0
            scores.append(sc)
        chosen_mid: list[FileEntry] = []
        step = len(mid) / float(buckets)
        for bi in range(buckets):
            lo = int(round(bi * step))
            hi = max(lo + 1, int(round((bi + 1) * step)))
            best_i = max(range(lo, min(hi, len(mid))), key=lambda k: (scores[k], k))
            chosen_mid.append(mid[best_i])
        picked = [chron[0]] + chosen_mid + [chron[-1]]

    # Deduplicate while preserving chronological order
    uniq_picked: list[FileEntry] = []
    seen_rels: set[str] = set()
    for e in picked:
        if e.rel_path not in seen_rels:
            seen_rels.add(e.rel_path)
            uniq_picked.append(e)
    if len(uniq_picked) < 2:
        return None

    root_path = Path(model["root"])
    cleaned_texts: list[str | None] = []
    for e in uniq_picked:
        raw = read_manuscript_text(root_path, e.abs_path)
        if raw is None:
            cleaned_texts.append(None)
        elif e.ext == ".tex":
            cleaned_texts.append(clean_tex_source(raw))
        elif e.ext == ".md":
            cleaned_texts.append(clean_md_for_review(raw))
        else:
            cleaned_texts.append(raw)

    # Filter out unreadable snapshots
    valid_pairs = [(e, txt) for e, txt in zip(uniq_picked, cleaned_texts) if txt is not None]
    if len(valid_pairs) < 2:
        return None
    picked_entries = [p[0] for p in valid_pairs]
    picked_texts = [p[1] for p in valid_pairs]

    # Build top-level chapter buckets from active manuscript sections
    curr_secs = primary_diff.sections
    if not curr_secs:
        return None
    min_lvl = min((s.level for s in curr_secs), default=1)
    rows_meta: list[dict[str, Any]] = []
    for s in curr_secs:
        if s.level == min_lvl or not rows_meta:
            rows_meta.append(
                {
                    "id": f"hm-r-{len(rows_meta)}",
                    "sec_id": s.section_id,
                    "sec_key": s.section_key,
                    "heading": s.heading,
                    "label": _display_chapter_name(s.heading, len(rows_meta)),
                    "num_prefix": _chapter_num_prefix(s.heading),
                    "sem_kind": _chapter_semantic_kind(s.heading),
                    "sub_keys": {s.section_key},
                }
            )
        else:
            rows_meta[-1]["sub_keys"].add(s.section_key)

    # Keep vertical rows crisp (cap to 10 by merging trailing tiny rows if needed)
    if len(rows_meta) > 10:
        rows_meta = rows_meta[:9] + [
            {
                "id": "hm-r-9",
                "sec_id": rows_meta[9]["sec_id"],
                "sec_key": rows_meta[9]["sec_key"],
                "heading": "其余章节",
                "label": "其余章节",
                "num_prefix": "",
                "sem_kind": "",
                "sub_keys": set().union(*(r["sub_keys"] for r in rows_meta[9:])),
            }
        ]

    def match_row_idx(sec: DiffSection) -> int:
        for i, rm in enumerate(rows_meta):
            if sec.section_key in rm["sub_keys"]:
                return i
        np = _chapter_num_prefix(sec.heading)
        if np:
            for i, rm in enumerate(rows_meta):
                if rm["num_prefix"] == np:
                    return i
        sk = _chapter_semantic_kind(sec.heading)
        if sk:
            for i, rm in enumerate(rows_meta):
                if rm["sem_kind"] == sk:
                    return i
        # Fallback: first non-ref row or last row
        return 0

    nodes_out: list[dict[str, Any]] = []
    for i, e in enumerate(picked_entries):
        v_lbl = f"v{e.version}" if e.version is not None else e.stem[:12]
        tl_it = tl_by_ver.get(v_lbl.lower()) or {}
        raw_t = ver_titles.get(v_lbl.lower(), "") or tl_it.get("title", "")
        tag = tl_it.get("tag", "")
        nodes_out.append(
            {
                "ver": v_lbl,
                "ver_num": e.version if e.version is not None else -1,
                "rel_path": e.rel_path,
                "date": format_mtime(e.mtime)[:10],
                "short": _short_milestone_label(raw_t, tag, i == 0, i == len(picked_entries) - 1),
                "is_current": i == len(picked_entries) - 1,
            }
        )

    stages_out: list[dict[str, Any]] = []
    # Matrix cells: rows x stages
    cells_by_row: list[list[dict[str, Any]]] = [[] for _ in rows_meta]

    for si in range(len(picked_entries) - 1):
        e_from, e_to = picked_entries[si], picked_entries[si + 1]
        n_from, n_to = nodes_out[si], nodes_out[si + 1]
        d_secs = compute_document_sections(picked_texts[si], picked_texts[si + 1])

        # Accumulate stats per top-level chapter bucket
        agg = [
            {"added": 0, "deleted": 0, "changed_paras": 0, "meas": 0, "samples": []}
            for _ in rows_meta
        ]
        # Attach child headings to preceding matched top-level heading inside diff
        last_bucket = 0
        for ds in d_secs:
            if ds.level == min_lvl or _chapter_num_prefix(ds.heading) or _chapter_semantic_kind(ds.heading):
                b_idx = match_row_idx(ds)
                last_bucket = b_idx
            else:
                b_idx = last_bucket
            slot = agg[b_idx]
            slot["added"] += ds.added_units
            slot["deleted"] += ds.deleted_units
            for p in ds.paragraphs:
                if p.kind == "equal":
                    continue
                slot["changed_paras"] += 1
                slot["meas"] += len(p.measurement_changes or [])
                weight = len(p.plain_text or "") + (40 if p.measurement_changes else 0)
                if p.html_content and len(p.html_content) <= 2800:
                    slot["samples"].append((weight, ds.heading, p.kind, p.html_content))

        tl_to = tl_by_ver.get(n_to["ver"].lower()) or {}
        stage_reason = tl_to.get("summary") or tl_to.get("title") or ""
        stages_out.append(
            {
                "id": f"st-{si}",
                "from_ver": n_from["ver"],
                "to_ver": n_to["ver"],
                "from_rel": e_from.rel_path,
                "to_rel": e_to.rel_path,
                "pair_label": f"{n_from['ver']} → {n_to['ver']}",
                "sub": n_to["short"],
                "date": n_to["date"],
                "reason": stage_reason[:120],
                "total_added": sum(a["added"] for a in agg),
                "total_deleted": sum(a["deleted"] for a in agg),
            }
        )

        for ri, slot in enumerate(agg):
            total_chg = slot["added"] + slot["deleted"]
            if total_chg == 0 and slot["changed_paras"] == 0:
                sub_lbl = "—"
            else:
                sub_lbl = f"+{slot['added']}/-{slot['deleted']}" if total_chg else f"{slot['changed_paras']}段"
            if slot["meas"] > 0 and (total_chg > 0 or slot["changed_paras"] > 0):
                sub_lbl += f" · {slot['meas']}数"

            slot["samples"].sort(key=lambda x: x[0], reverse=True)
            top_samples = [
                {"heading": h_txt, "kind": k_txt, "diff_html": d_html}
                for _, h_txt, k_txt, d_html in slot["samples"][:3]
            ]
            cells_by_row[ri].append(
                {
                    "lvl": 0,
                    "main": "未动",
                    "sub": sub_lbl,
                    "added": slot["added"],
                    "deleted": slot["deleted"],
                    "changed_paras": slot["changed_paras"],
                    "meas": slot["meas"],
                    "samples": top_samples,
                }
            )

    # Adaptive relative heat tiers across all non-zero text cells so major rewrites stand out cleanly
    non_zero_totals = sorted(
        (c["added"] + c["deleted"])
        for row_cells in cells_by_row
        for c in row_cells
        if (c["added"] + c["deleted"]) > 0 or c["changed_paras"] > 0
    )
    if non_zero_totals:
        q35 = non_zero_totals[int((len(non_zero_totals) - 1) * 0.35)]
        q75 = non_zero_totals[int((len(non_zero_totals) - 1) * 0.75)]
        t_med = max(120, q35)
        t_high = max(450, q75)
    else:
        t_med, t_high = 120, 450
    for row_cells in cells_by_row:
        for c in row_cells:
            tot = c["added"] + c["deleted"]
            if tot == 0 and c["changed_paras"] == 0:
                c["lvl"], c["main"] = 0, "未动"
            elif tot >= t_high:
                c["lvl"], c["main"] = 3, "大改"
            elif tot >= t_med:
                c["lvl"], c["main"] = 2, "较大幅"
            else:
                c["lvl"], c["main"] = 1, "微调"

    rows_out = [
        {
            "id": rm["id"],
            "sec_id": rm["sec_id"],
            "sec_key": rm["sec_key"],
            "label": rm["label"],
            "heading": rm["heading"],
            "is_figure_row": False,
            "cells": cells_by_row[i],
        }
        for i, rm in enumerate(rows_meta)
    ]

    # Append a real "图件更新" row if figures have version tags or per-figure history
    if figures_payload:
        fig_cells: list[dict[str, Any]] = []
        any_fig_hit = False
        for si, st in enumerate(stages_out):
            v_lo = nodes_out[si]["ver_num"]
            v_hi = nodes_out[si + 1]["ver_num"]
            hit_figs: list[dict[str, str]] = []
            for fp in figures_payload:
                matched_detail = ""
                for h_it in fp.get("history") or []:
                    mv = _FIG_VER_NUM_RE.search(str(h_it.get("version") or ""))
                    if mv and v_lo >= 0 and v_hi >= 0:
                        hv = int(mv.group(1))
                        if v_lo < hv <= v_hi:
                            matched_detail = str(h_it.get("detail") or "")
                            break
                if not matched_detail:
                    # Also check figure filename / archived version tags falling in (v_lo, v_hi]
                    all_vnames = [fp.get("name") or ""] + [v.get("label") or "" for v in fp.get("versions") or []]
                    for vn in all_vnames:
                        mv = _FIG_VER_NUM_RE.search(vn)
                        if mv and v_lo >= 0 and v_hi >= 0 and v_lo < int(mv.group(1)) <= v_hi:
                            matched_detail = f"更新至 v{int(mv.group(1))}"
                            break
                if matched_detail:
                    hit_figs.append({"label": fp["label"], "detail": matched_detail})
            if hit_figs:
                any_fig_hit = True
                lbls = ", ".join(x["label"] for x in hit_figs[:3]) + ("…" if len(hit_figs) > 3 else "")
                fig_cells.append(
                    {
                        "lvl": 4,
                        "main": f"{len(hit_figs)} 幅更新",
                        "sub": lbls,
                        "added": 0,
                        "deleted": 0,
                        "changed_paras": 0,
                        "meas": 0,
                        "samples": [],
                        "figure_hits": hit_figs,
                    }
                )
            else:
                fig_cells.append(
                    {
                        "lvl": 0,
                        "main": "未动",
                        "sub": "—",
                        "added": 0,
                        "deleted": 0,
                        "changed_paras": 0,
                        "meas": 0,
                        "samples": [],
                        "figure_hits": [],
                    }
                )
        if any_fig_hit:
            rows_out.append(
                {
                    "id": "hm-r-figs",
                    "sec_id": "",
                    "sec_key": "",
                    "label": f"图件 ({len(figures_payload)})",
                    "heading": "图件版本更新",
                    "is_figure_row": True,
                    "cells": fig_cells,
                }
            )

    return {
        "lang": lang,
        "total_versions": len(chron),
        "nodes": nodes_out,
        "stages": stages_out,
        "rows": rows_out,
    }


def _build_timeline_payload(
    timeline: list[dict[str, Any]],
    manuscripts: list[dict[str, Any]],
    versions_by_lang: dict[str, list[FileEntry]],
    root: Path,
    live: bool,
    word_index: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    by_path: dict[str, list[tuple[dict[str, Any], FileEntry]]] = {}
    by_number: dict[int, list[tuple[dict[str, Any], FileEntry]]] = {}
    for ms in manuscripts:
        for version in versions_by_lang.get(ms["lang"], []):
            match = (ms, version)
            by_path.setdefault(os.path.normcase(version.rel_path), []).append(match)
            if version.version is not None:
                by_number.setdefault(version.version, []).append(match)

    rows = []
    covered: set[str] = set()
    for item in timeline:
        row = dict(item)
        location = row.pop("location", "")
        rows.append(row)
        if location:
            path = resolve_safe_in_root(root, location)
            matches = by_path.get(os.path.normcase(path.relative_to(root).as_posix()), []) if path else []
        else:
            tag = re.fullmatch(r"v(\d{1,3})", row.get("version", ""), re.IGNORECASE)
            matches = by_number.get(int(tag.group(1)), []) if tag else []
        if len(matches) != 1:
            continue

        ms, version = matches[0]
        covered.add(version.rel_path)
        if version.version is not None:
            row["version"] = f"v{version.version}"
        lang = ms["lang"]
        versions = versions_by_lang[lang]
        current = next(entry for entry in versions if entry.rel_path == ms["curr_rel"])
        disk_baselines = [b for b in ms["compare_baselines"] if b["source_kind"] == "version"]
        if version.rel_path == current.rel_path:
            if disk_baselines:
                baseline = disk_baselines[0]
                row["comparison"] = {
                    "lang": lang, "from_rel": baseline["prev_rel"], "to_rel": current.rel_path,
                    "pair_label": baseline["pair_label"], "baseline_id": baseline["id"],
                }
            continue

        source, target = version, current
        if live and version.version is not None:
            earlier = [e for e in versions if e.version is not None and e.version < version.version]
            if earlier:
                nearest = max(e.version for e in earlier)
                predecessors = [e for e in earlier if e.version == nearest]
                if len(predecessors) == 1:
                    source, target = predecessors[0], version

        baseline = next((b for b in disk_baselines if b["prev_rel"] == source.rel_path), None) if target == current else None
        if not (baseline or live):
            continue
        if baseline:
            label = baseline["pair_label"]
        elif source.version is not None and target.version is not None:
            label = f"v{source.version} → v{target.version}"
        else:
            label = f"{source.name} → {target.name}"
        row["comparison"] = {
            "lang": lang, "from_rel": source.rel_path, "to_rel": target.rel_path,
            "pair_label": label, "baseline_id": baseline["id"] if baseline else "",
        }
    for lang, group in (word_index or {}).get("languages", {}).items():
        ms = next(m for m in manuscripts if m["lang"] == lang)
        records = group["versions"]
        labels = {r["rel"]: f"#{len(records)-i:02d}" for i, r in enumerate(records)}
        bases = {b["prev_rel"]: b for b in ms["compare_baselines"] if b["source_kind"] == "version"}
        current = group["current"]
        for i, record in enumerate(records):
            rel = record["rel"]
            if rel in covered:
                continue
            summary = [record["date_source"], format_parent_dir(rel) or "项目根目录"]
            via = record["matched_with"]
            if via:
                summary.append(f'与 {labels[via]} 的正文指纹重合约 {record["overlap"]:.1%}')
            if record["same_text_as_previous"]:
                summary.append("与前一份提取文字相同，文件不同")
            if record["aliases"]:
                summary.append(f'另有 {len(record["aliases"])} 份相同副本')
            row = {"version": labels[rel], "title": Path(rel).name, "date": record["date"],
                   "summary": " · ".join(summary), "tag": "当前" if rel == current else "推测关联"}
            source, target = rel, current
            if rel == current:
                source = next(iter(bases), "")
            elif live and i + 1 < len(records):
                source, target = records[i + 1]["rel"], rel
            base = bases.get(source) if target == current else None
            if source and (live or base):
                row["comparison"] = {
                    "lang": lang, "from_rel": source, "to_rel": target,
                    "pair_label": f"{labels.get(source, Path(source).name)} → {labels[target]}",
                    "baseline_id": base["id"] if base else "",
                }
            rows.append(row)
    return rows


def build_workbench_payload(
    model: dict[str, Any],
    live_asset_mode: bool = False,
    share_mode: bool = False,
) -> dict[str, Any]:
    history = model["history"]
    manuscripts_payload: list[dict[str, Any]] = []
    ver_titles = {} if share_mode else _build_version_title_map(history)
    all_vers_by_lang: dict[str, list[FileEntry]] = model.get("all_versions_by_lang", {})
    asset_registry: dict[str, tuple[Path, str]] = {}

    def register_asset(abs_path: Path | None, variant: str, fallback_src: str) -> str:
        if live_asset_mode and abs_path is not None and abs_path.is_file():
            aid = short_hash(f"{abs_path.as_posix()}|{variant}")
            asset_registry[aid] = (abs_path, variant)
            return f"/api/asset?id={aid}"
        if share_mode and fallback_src.startswith("file:"):
            return ""
        return fallback_src

    available_figs = {f.label for f in model["figures"]}
    fig_captions = {f.label: f.caption_text for f in model["figures"] if f.caption_text}

    for d in model["diffs"]:
        word_group = {} if share_mode else model.get("word_index", {}).get("languages", {}).get(d.lang, {})
        records = word_group.get("versions", [])
        labels = {r["rel"]: f"#{len(records)-i:02d}" for i, r in enumerate(records)}
        lang_vers = all_vers_by_lang.get(d.lang, [])
        dup_names = {
            ve.name for ve in lang_vers
            if sum(1 for other in lang_vers if other.name == ve.name) > 1
        }
        sec_reasons, para_reasons = ({}, {}) if share_mode else anchor_ledger_to_sections(d.sections, history, curr_rel=d.curr_rel)
        secs_json = _serialize_diff_sections(
            d.sections, sec_reasons, para_reasons, available_figs, compact=False, fig_captions=fig_captions
        )

        baselines_json: list[dict[str, Any]] = []
        src_baselines = d.compare_baselines[:1] if share_mode else d.compare_baselines
        for idx_b, b in enumerate(src_baselines):
            b_title = ver_titles.get(b.label.lower(), "")
            disp = f"{b.pair_label} · {b_title}" if b_title else b.pair_label
            if b.prev_rel in labels:
                b_name = b.prev_rel if Path(b.prev_rel).name in dup_names else Path(b.prev_rel).name
                disp = f"{labels[b.prev_rel]} → {labels[d.curr_rel]} · {b_name}"
            if idx_b == 0:
                baselines_json.append(
                    {
                        "id": b.id,
                        "label": b.label,
                        "title": b_title,
                        "pair_label": b.pair_label,
                        "display_label": disp,
                        "prev_rel": b.prev_rel or "",
                        "source_kind": b.source_kind,
                        "total_added": b.total_added,
                        "total_deleted": b.total_deleted,
                        "use_primary": True,
                    }
                )
            else:
                b_sec_reasons, b_para_reasons = anchor_ledger_to_sections(b.sections, history, curr_rel=d.curr_rel)
                baselines_json.append(
                    {
                        "id": b.id,
                        "label": b.label,
                        "title": b_title,
                        "pair_label": b.pair_label,
                        "display_label": disp,
                        "prev_rel": b.prev_rel or "",
                        "source_kind": b.source_kind,
                        "total_added": b.total_added,
                        "total_deleted": b.total_deleted,
                        "use_primary": False,
                        "sections": _serialize_diff_sections(
                            b.sections, b_sec_reasons, b_para_reasons, available_figs, compact=True, fig_captions=fig_captions
                        ),
                    }
                )

        all_vers_json: list[dict[str, Any]] = []
        if not share_mode:
            for ve in lang_vers:
                v_lbl = f"v{ve.version}" if ve.version is not None else (ve.rel_path if ve.name in dup_names else ve.name)
                v_title = ver_titles.get(v_lbl.lower(), "")
                is_curr = ve.rel_path == d.curr_rel
                disp_v = v_lbl
                if v_title:
                    disp_v += f" · {v_title}"
                if ve.rel_path in labels:
                    v_name = ve.rel_path if ve.name in dup_names else ve.name
                    disp_v = f"{labels[ve.rel_path]} · {v_name}"
                if is_curr:
                    disp_v += "（当前）"
                all_vers_json.append(
                    {
                        "rel_path": ve.rel_path,
                        "name": ve.name,
                        "version_label": v_lbl,
                        "title": v_title,
                        "display_label": disp_v,
                        "mtime": format_mtime(ve.mtime),
                        "is_current": is_curr,
                    }
                )

        manuscripts_payload.append(
            {
                "lang": d.lang,
                "label": "中文" if d.lang == "zh" else "英文",
                "curr_rel": d.curr_rel,
                "curr_name": Path(d.curr_rel).name,
                "prev_rel": d.prev_rel or "",
                "pair_label": d.pair_label,
                "source_kind": d.source_kind,
                "content_hash": d.content_hash,
                "total_added": d.total_added,
                "total_deleted": d.total_deleted,
                "sections": secs_json,
                "compare_baselines": baselines_json,
                "all_versions": all_vers_json,
            }
        )

    figures_payload = []
    fig_timelines = history.get("figure_timelines", {})
    fig_cap_map, fig_ref_map = _extract_figure_manuscript_links(model["figures"], manuscripts_payload)
    for f in model["figures"]:
        asset = None if f.embedded else f.abs_path
        f_thumb = register_asset(asset, "thumb", f.thumb_src) if f.previewable else ""
        f_full = register_asset(asset, "full", f.full_src) if f.previewable else ""
        # Deduplicate identical embedded data:image/ previews
        if f_thumb == f_full and f_full.startswith("data:image/"):
            f_thumb = ""
        vers_out = []
        if not share_mode:
            for v in f.versions:
                v_thumb = register_asset(v.abs_path, "thumb", v.thumb_src) if v.thumb_src else ""
                v_full = register_asset(v.abs_path, "full", v.full_src) if v.full_src else ""
                # Deduplicate identical embedded data:image/ previews
                if v_thumb == v_full and v_full.startswith("data:image/"):
                    v_thumb = ""
                vers_out.append(
                    {
                        "id": v.id,
                        "label": v.label,
                        "date": v.date,
                        "size": v.size,
                        "rel_path": v.rel_path,
                        "thumb_src": v_thumb,
                        "full_src": v_full,
                    }
                )
        figures_payload.append(
            {
                "label": f.label,
                "name": Path(f.rel_path).name,
                "rel_path": "" if share_mode else f.rel_path,
                "dir": "" if share_mode else format_parent_dir(f.rel_path),
                "size": format_size(f.size),
                "mtime": format_mtime(f.mtime),
                "format_tag": f.format_tag,
                "embedded": bool(f.embedded),
                "previewable": bool(f.previewable and (f_full or f_thumb)),
                "thumb_src": f_thumb,
                "full_src": f_full,
                "caption": fig_cap_map.get(f.label, ""),
                "manuscript_refs": fig_ref_map.get(f.label, []),
                "related_files": [] if share_mode else f.related_files,
                "spec": {
                    "width": f.width,
                    "height": f.height,
                    "dpi": f.dpi,
                    "low_res": f.low_res,
                },
                "history": [] if share_mode else fig_timelines.get(f.label, []),
                "versions": vers_out,
            }
        )

    active_files = [
        {
            "lang": "中文" if e.lang == "zh" else "EN",
            "name": e.name,
            "rel_path": e.rel_path,
            "dir": format_parent_dir(e.rel_path),
            "abs_path": "" if share_mode else str(e.abs_path),
            "stat": f"{e.word_count:,} {'字' if e.lang == 'zh' else '词'}" if e.word_count else format_size(e.size),
            "mtime": format_mtime(e.mtime),
        }
        for e in model["active_list"]
    ]

    companions = (
        []
        if share_mode
        else [
            {
                "role": c.role,
                "name": c.name,
                "rel_path": c.rel_path,
                "dir": format_parent_dir(c.rel_path),
                "href": c.abs_path.as_uri(),
                "abs_path": str(c.abs_path),
                "size": format_size(c.size),
            }
            for c in model["companions"]
        ]
    )

    archives = (
        []
        if share_mode
        else [
            {
                "category": a.category,
                "name": a.name,
                "rel_path": a.rel_path,
                "dir": format_parent_dir(a.rel_path),
                "size": format_size(a.size),
                "date": format_date(a.mtime),
            }
            for a in model["archives"]
        ]
    )

    raw_diag = model.get("diagnostics", {})
    share_diag = {
        k: raw_diag[k]
        for k in ("missing_figures", "unreferenced_figures")
        if k in raw_diag
    }
    out_payload: dict[str, Any] = {
        "project_id": model["project_id"],
        "project_name": model["project_name"],
        "venue": model["venue"] or "",
        "version_tag": model["version_tag"] or "",
        "latest_date": model["latest_date"],
        "share_mode": share_mode,
        "ledger_path": "" if share_mode else (history.get("ledger_path") or ""),
        "diagnostics": share_diag if share_mode else raw_diag,
        "manuscripts": manuscripts_payload,
        "figures": figures_payload,
        "evolution_heatmap": None if share_mode else build_evolution_heatmap(
            model, ver_titles, history, figures_payload,
        ),
        "timeline": [] if share_mode else _build_timeline_payload(
            history.get("timeline", []), manuscripts_payload, all_vers_by_lang, Path(model["root"]), live_asset_mode,
            model.get("word_index"),
        ),
        "word_index": {} if share_mode else model.get("word_index", {}),
        "settled": [] if share_mode else history.get("settled", []),
        "guards": [] if share_mode else history.get("guards", []),
        "decisions": [] if share_mode else [dataclasses.asdict(d) for d in model["decisions"]],
        "comment_results": {} if share_mode else history.get("comment_results", {}),
        "active_files": active_files,
        "companions": companions,
        "workspace_substantive": []
        if share_mode
        else [
            {"status": st, "name": Path(rel).name, "rel_path": rel, "dir": format_parent_dir(rel)}
            for st, rel in model["workspace_substantive"]
        ],
        "noise_changes": [] if share_mode else [{"status": st, "rel_path": rel} for st, rel in model["noise_changes"]],
        "archives": archives,
        "archive_cmd": "" if share_mode else model["archive_cmd"],
    }
    if live_asset_mode:
        out_payload["_asset_registry"] = asset_registry
    return out_payload


def render_html_document(
    model: dict[str, Any],
    template_path: Path | None = None,
    share_mode: bool = False,
) -> str:
    if template_path is None:
        template_path = Path(__file__).resolve().parent.parent / "templates" / "workbench.html"
    template = template_path.read_text(encoding="utf-8")
    payload = build_workbench_payload(model, live_asset_mode=False, share_mode=share_mode)
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    page_title = model["project_name"]
    if model["version_tag"]:
        page_title = f'{model["project_name"]} · {model["version_tag"]}'
    return template.replace("{{PAGE_TITLE}}", html.escape(page_title)).replace("{{WORKBENCH_DATA}}", safe_json)


# =============================================================================
# 7. Orchestrator & CLI
# =============================================================================


def analyze_project(
    root: Path,
    manuscript_override: str | None = None,
    baseline_override: str | None = None,
    fig_dir_override: str | None = None,
    skip_image_embed: bool = False,
) -> dict[str, Any]:
    root = root.resolve()
    entries = scan_directory(root)
    meta = parse_writing_metadata(root)
    if fig_dir_override:
        cand_fd = resolve_safe_in_root(root, fig_dir_override)
        if not cand_fd or not cand_fd.is_dir():
            raise ValueError(f"--fig-dir not found inside project root: {fig_dir_override}")
        meta["figure_dir"] = cand_fd.relative_to(root).as_posix()
    if manuscript_override:
        cand_ms = resolve_safe_in_root(root, manuscript_override)
        if not cand_ms or not cand_ms.is_file():
            raise ValueError(f"--manuscript not found inside project root: {manuscript_override}")
    if baseline_override:
        cand_bl = resolve_safe_in_root(root, baseline_override)
        if not cand_bl or not cand_bl.is_file():
            raise ValueError(f"--baseline not found inside project root: {baseline_override}")

    active, prev_by_lang, older_by_lang, debug_scores = pick_manuscripts(
        root,
        entries,
        meta,
        manuscript_override=manuscript_override,
        baseline_override=baseline_override,
    )

    used_tex_deps: set[str] = set()
    active_texts: list[str] = []
    active_raw_by_rel: dict[str, str] = {}
    for e in active.values():
        t_val = read_manuscript_text(root, e.abs_path, used_deps=used_tex_deps if e.ext == ".tex" else None)
        if t_val is not None:
            active_raw_by_rel[e.rel_path] = t_val
            active_texts.append(strip_tex_comments(t_val) if e.ext == ".tex" else t_val)
    companions = collect_companions(root, entries, active, meta)
    embedded: list[FigureItem] = []
    tex_figures: list[FigureItem] = []
    if not fig_dir_override:
        for e in active.values():
            if e.ext == ".docx":
                embedded.extend(embedded_word_figures(e))
            elif e.ext == ".tex" and e.rel_path in active_raw_by_rel:
                tex_figures.extend(discover_tex_figures(root, e, active_raw_by_rel[e.rel_path]))
    has_non_docx_active = any(e.ext != ".docx" for e in active.values())
    figures, fig_diagnostics = collect_figures(
        root,
        entries,
        meta,
        active_texts,
        skip_image_embed=skip_image_embed,
        strict_fig_dir=bool(fig_dir_override),
        embedded=embedded,
        tex_figures=tex_figures,
        has_non_docx_active=has_non_docx_active,
    )

    # Surface native Word review comments and any unparsed MathType OLE placeholders
    docx_comments: list[DecisionItem] = []
    read_warnings: list[str] = []
    file_status: list[dict[str, Any]] = list(meta.get("selection_notices") or [])
    for e in active.values():
        if e.ext == ".docx":
            docx_comments.extend(extract_docx_comments_safe(e.abs_path))
    if docx_comments:
        meta["decisions"] = (meta["decisions"] + docx_comments)[:8]
    fig_diagnostics["docx_comments_count"] = len(docx_comments)

    for e, txt_val in zip(active.values(), active_texts):
        if e.ext == ".docx":
            placeholder_cnt = txt_val.count("[MathType公式]")
            if placeholder_cnt:
                msg = f"{e.rel_path} 中有 {placeholder_cnt} 处 MathType/Equation 公式未能自动解析，已以 [MathType公式] 占位"
                read_warnings.append(msg)
                file_status.append({
                    "scope": "active",
                    "code": "mathtype_partial_fallback",
                    "rel": e.rel_path,
                    "message": msg,
                    "next_step": "请对照 Word 原稿核查占位处的公式细节（或在装有 MathType 的 Windows 环境下重新扫描）",
                })

    for detail in meta.get("word_index", {}).get("unreadable_details", []):
        file_status.append({
            "scope": "word_scan",
            "code": detail.get("code", "corrupt_or_invalid_docx"),
            "rel": detail.get("rel", ""),
            "message": f"未纳入 Word 文件 {detail.get('rel', '')}：{detail.get('reason', '无法提取正文')}",
            "next_step": detail.get("next_step", "请检查原文件后重扫"),
        })
    has_git, git_changes = inspect_git_status(root)
    diffs = build_manuscript_diffs(
        root,
        active,
        prev_by_lang,
        git_changes,
        older_by_lang=older_by_lang,
        explicit_baseline=bool(baseline_override),
        read_warnings=read_warnings,
        file_status=file_status,
        has_git=has_git,
    )
    if read_warnings:
        fig_diagnostics["read_warnings"] = read_warnings
    if file_status:
        fig_diagnostics["file_status"] = file_status

    active_rels = {e.rel_path for e in active.values()}
    ws_substantive: list[tuple[str, str]] = []
    noise_changes: list[tuple[str, str]] = []
    for code, rel in git_changes:
        if rel in active_rels:
            continue
        status_lbl = "新增" if "?" in code or "A" in code else ("删除" if "D" in code else "修改")
        if is_noise_path(rel) or rel.startswith("output/"):
            noise_changes.append((status_lbl, rel))
        else:
            ws_substantive.append((status_lbl, rel))

    # Detect recently regenerated active figures ignored by .gitignore (mtime newer than latest Git commit)
    if has_git and figures:
        head_ts_raw = run_git_readonly(root, ["log", "-1", "--format=%ct"])
        try:
            head_ts = float(head_ts_raw.strip()) if head_ts_raw and head_ts_raw.strip() else None
        except ValueError:
            head_ts = None
        if head_ts is not None:
            seen_ws = {rel for _, rel in ws_substantive}
            for fig in figures:
                if fig.rel_path not in seen_ws and fig.mtime > head_ts + 2.0:
                    ws_substantive.append(("图件更新", fig.rel_path))
                    seen_ws.add(fig.rel_path)

    archives, archive_cmd = build_archive_candidates(
        root,
        entries,
        active,
        prev_by_lang,
        older_by_lang,
        meta,
        active_texts,
        extra_protected_rels=(used_tex_deps | {c.rel_path for c in companions} | {f.rel_path for f in figures}
                              | {e.rel_path for e in entries if e.ext == ".docx"}),
    )

    history = extract_project_history(root, [f.label for f in figures])
    if history.get("ledger_invalid_lines") or history.get("ledger_truncated"):
        lw: list[str] = []
        if history.get("ledger_invalid_lines"):
            lw.append(f"账本跳过 {history['ledger_invalid_lines']} 条格式异常或不完整记录")
        if history.get("ledger_truncated"):
            lw.append("账本超过读取预算上限，末尾部分事件未载入")
        fig_diagnostics["ledger_warnings"] = lw

    active_list: list[FileEntry] = []
    for lang in ("en", "zh"):
        if lang in active:
            active_list.append(active[lang])

    project_id = compute_project_id(root)

    versions = [e.version for e in active_list if e.version is not None]
    version_tag = f"v{max(versions)}" if versions else ""
    latest_mtime = max(
        (e.mtime for e in active_list),
        default=max((e.mtime for e in entries), default=dt.datetime.now().timestamp()),
    )

    all_versions_by_lang: dict[str, list[FileEntry]] = {}
    for lang, curr in active.items():
        seen_v: set[str] = set()
        vlist: list[FileEntry] = []
        for cand in [curr] + ([prev_by_lang[lang]] if lang in prev_by_lang else []) + older_by_lang.get(lang, []):
            if cand.rel_path not in seen_v:
                seen_v.add(cand.rel_path)
                vlist.append(cand)
        all_versions_by_lang[lang] = vlist

    return {
        "root": str(root),
        "project_id": project_id,
        "project_name": root.name,
        "venue": meta["venue"],
        "version_tag": version_tag,
        "latest_date": format_mtime(latest_mtime),
        "total_files": len(entries),
        "has_git": has_git,
        "active_list": active_list,
        "all_versions_by_lang": all_versions_by_lang,
        "word_index": meta["word_index"],
        "companions": companions,
        "figures": figures,
        "diffs": diffs,
        "workspace_substantive": ws_substantive,
        "noise_changes": noise_changes,
        "decisions": meta["decisions"],
        "diagnostics": fig_diagnostics,
        "archives": archives,
        "archive_cmd": archive_cmd,
        "history": history,
        "debug": {"scores": debug_scores},
    }


def serialize_summary(model: dict[str, Any]) -> dict[str, Any]:
    history = model["history"]
    timeline_ms = [{"lang": d.lang, "curr_rel": d.curr_rel, "compare_baselines": []} for d in model["diffs"]]
    timeline = _build_timeline_payload(history.get("timeline", []), timeline_ms,
                                       model.get("all_versions_by_lang", {}), Path(model["root"]), False,
                                       model.get("word_index"))
    return {
        "schema": "scientific-project-viewer.summary.v1",
        "project_id": model["project_id"],
        "project_name": model["project_name"],
        "venue": model["venue"],
        "version_tag": model["version_tag"],
        "total_files": model["total_files"],
        "diagnostics": model.get("diagnostics", {}),
        "word_index": model.get("word_index", {}),
        "has_git": model["has_git"],
        "ledger_path": history.get("ledger_path"),
        "active_manuscripts": [
            {
                "lang": e.lang,
                "name": e.name,
                "rel_path": e.rel_path,
                "version": e.version,
                "word_count": e.word_count,
            }
            for e in model["active_list"]
        ],
        "companions": [{"role": c.role, "rel_path": c.rel_path} for c in model["companions"]],
        "figures": [
            {
                "label": f.label,
                "rel_path": f.rel_path,
                "previewable": f.previewable,
                "history_events": len(history.get("figure_timelines", {}).get(f.label, [])),
            }
            for f in model["figures"]
        ],
        "diffs": [
            {
                "lang": d.lang,
                "pair_label": d.pair_label,
                "source_kind": d.source_kind,
                "sections_total": len(d.sections),
                "sections_changed": sum(1 for s in d.sections if s.has_changes),
                "total_added": d.total_added,
                "total_deleted": d.total_deleted,
            }
            for d in model["diffs"]
        ],
        "timeline_count": len(timeline),
        "settled_count": len(history.get("settled", [])),
        "guards_count": len(history.get("guards", [])),
        "workspace_substantive": model["workspace_substantive"],
        "noise_changes": model["noise_changes"],
        "decisions": [dataclasses.asdict(d) for d in model["decisions"]],
        "archives": [
            {"category": a.category, "rel_path": a.rel_path, "size": a.size}
            for a in model["archives"]
        ],
        "debug": model["debug"],
    }


def default_output_path(root: Path) -> Path:
    """Compute default HTML output path without creating directories before boundary validation."""
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", root.name).strip("_") or "project"
    filename = f"{slug[:80]}-{compute_project_id(root)}.html"
    return Path(tempfile.gettempdir()) / "scientific-project-viewer" / filename


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only scientific review workbench generator (Plan A + Plan B)."
    )
    parser.add_argument("--root", required=True, help="Target scientific project directory (read-only).")
    parser.add_argument("--out", help="Output HTML file path (defaults to system temp directory).")
    parser.add_argument("--json", dest="json_out", help="Optional path to write structured JSON summary.")
    parser.add_argument("--index-only", action="store_true", help="Write a private draft index to --json without rendering HTML or computing diffs.")
    parser.add_argument("--since-index", help="Compare the selected Word files with a prior private index from the same project.")
    parser.add_argument("--open", action="store_true", help="Open generated HTML or live server in the default browser.")
    parser.add_argument("--serve", action="store_true", help="Run localhost live workbench server with auto-refresh & inbox persistence.")
    parser.add_argument("--port", type=int, default=0, help="Localhost port for --serve (default: 0 for auto free port).")
    parser.add_argument("--inbox", help="Optional comment inbox JSON path for --serve (defaults outside target repo).")
    parser.add_argument("--manuscript", help="Explicit relative path to active manuscript (overrides auto-detection).")
    parser.add_argument("--baseline", help="Explicit relative path to comparison baseline manuscript.")
    parser.add_argument("--fig-dir", dest="fig_dir", help="Explicit relative path to figure directory.")
    parser.add_argument("--share", action="store_true", help="Sanitized shareable offline HTML (strips local paths, archive cmds & extra history).")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"Error: directory not found: {root}", file=sys.stderr)
        return 1

    def _analyze(target_root: Path, skip_image_embed: bool = False) -> dict[str, Any]:
        return analyze_project(
            target_root,
            manuscript_override=args.manuscript,
            baseline_override=args.baseline,
            fig_dir_override=args.fig_dir,
            skip_image_embed=skip_image_embed,
        )

    # Validate explicit CLI overrides upfront instead of silently falling back
    for flag_name, raw_val, expect_dir in (
        ("--manuscript", args.manuscript, False),
        ("--baseline", args.baseline, False),
        ("--fig-dir", args.fig_dir, True),
    ):
        if raw_val:
            resolved_ov = resolve_safe_in_root(root, raw_val)
            ok = bool(resolved_ov and (resolved_ov.is_dir() if expect_dir else resolved_ov.is_file()))
            if not ok:
                print(f"Error: {flag_name} target not found inside project root: {raw_val}", file=sys.stderr)
                return 2

    if args.share and args.serve:
        print("Error: --share cannot be combined with --serve.", file=sys.stderr)
        return 2

    if args.since_index and not args.index_only:
        print("Error: --since-index requires --index-only.", file=sys.stderr)
        return 2

    if args.index_only:
        if not args.json_out or args.out or args.serve or args.share or args.open:
            print("Error: --index-only requires --json and excludes --out/--serve/--share/--open.", file=sys.stderr)
            return 2
        jp = Path(args.json_out).resolve()
        if is_path_within(jp, root) or (jp.is_file() and jp.stat().st_nlink > 1):
            print("Error: --json must stay outside target project directory.", file=sys.stderr)
            return 2
        meta = parse_writing_metadata(root)
        _, prev, _, scores = pick_manuscripts(root, scan_directory(root), meta, args.manuscript, args.baseline)
        index = {"schema": "scientific-project-viewer.index.v1",
                 "project_id": compute_project_id(root), "scanned_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                 "active": scores,
                 "baseline": {k: e.rel_path for k, e in prev.items()}, "word_index": meta["word_index"]}
        if args.since_index:
            previous = Path(args.since_index).resolve()
            try:
                if previous == jp or (jp.exists() and previous.samefile(jp)):
                    raise ValueError("use a new output path to keep the previous index")
                if previous.stat().st_size > 16 * 1024 * 1024:
                    raise ValueError("index exceeds 16 MiB")
                prior = json.loads(previous.read_text(encoding="utf-8"))
                index["changes"] = compare_indexes(prior, index)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
                print(f"Error: --since-index: {exc}", file=sys.stderr)
                return 2
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        print(str(jp))
        return 0

    if args.serve:
        inbox = Path(args.inbox).resolve() if args.inbox else default_inbox_path(compute_project_id(root))
        if is_path_within(inbox, root):
            print(f"Error: --inbox must stay outside target project directory: {inbox}", file=sys.stderr)
            return 2
        template_path = Path(__file__).resolve().parent.parent / "templates" / "workbench.html"
        live_state = LiveWorkbenchState(
            root=root,
            inbox_path=inbox,
            skip_dirs=SKIP_DIRS,
            analyze_fn=_analyze,
            payload_fn=build_workbench_payload,
            template_path=template_path,
            diff_fn=compute_arbitrary_diff_payload,
        )
        live_state.asset_fn = render_asset_bytes
        return run_live_server(live_state, port=args.port, open_browser=args.open)

    out_path = Path(args.out).resolve() if args.out else default_output_path(root)
    if is_path_within(out_path, root):
        print(f"Error: --out must stay outside target project directory: {out_path}", file=sys.stderr)
        return 2

    jp: Path | None = None
    if args.json_out:
        jp = Path(args.json_out).resolve()
        if is_path_within(jp, root):
            print(f"Error: --json must stay outside target project directory: {jp}", file=sys.stderr)
            return 2
        if os.path.normcase(str(jp)) == os.path.normcase(str(out_path)):
            print("Error: --out and --json must not point to the same file.", file=sys.stderr)
            return 2

    model = _analyze(root)
    html_text = render_html_document(model, share_mode=args.share)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_text, encoding="utf-8")

    if jp is not None:
        jp.parent.mkdir(parents=True, exist_ok=True)
        summary_data = serialize_summary(model)
        if args.share:
            summary_data = {
                "schema": summary_data["schema"],
                "project_id": summary_data["project_id"],
                "project_name": summary_data["project_name"],
                "venue": summary_data["venue"],
                "version_tag": summary_data["version_tag"],
                "share_mode": True,
                "active_manuscripts": summary_data["active_manuscripts"],
                "figures": [{"label": f["label"], "previewable": f["previewable"]} for f in summary_data["figures"]],
                "diffs": summary_data["diffs"],
            }
        jp.write_text(json.dumps(summary_data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(str(out_path))
    if args.open:
        webbrowser.open(out_path.as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
