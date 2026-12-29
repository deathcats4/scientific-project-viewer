#!/usr/bin/env python3
"""Extract cross-version evolution timelines, per-section rationale, per-figure history,
settled decisions, and Plan-B append-only revision ledger events (strictly read-only)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

MAX_READ_BYTES = 2 * 1024 * 1024
MAX_LEDGER_LINES = 50000
MAX_LEDGER_LINE_CHARS = 32768
MAX_LEDGER_TOTAL_BYTES = 16 * 1024 * 1024


def _is_within_root(path: Path, root: Path) -> bool:
    try:
        p_res = os.path.normcase(str(path.resolve()))
        r_res = os.path.normcase(str(root.resolve()))
        return os.path.commonpath([p_res, r_res]) == r_res
    except (OSError, ValueError):
        return False

SECTION_REF_RE = re.compile(
    r"(?:§\s*(\d+(?:\.\d+)*)|第\s*(\d+(?:\.\d+)*)\s*节|\bSection\s+(\d+(?:\.\d+)*)\b|\b(Abstract|Introduction|Discussion|Conclusions?)\b|(摘要|引言|结论|讨论|图题|表格))",
    re.IGNORECASE,
)

FIG_MENTION_RE = re.compile(
    r"(?:\bFigs?\.?\s*S?(\d{1,2})(?:\s*[–\-]\s*(\d{1,2}))?|附图\s*S?(\d{1,2})|图\s*(\d{1,2})(?:\s*[–\-]\s*(\d{1,2}))?|\b(Graphical[\s_]Abstract|GA)\b)",
    re.IGNORECASE,
)

VERSION_TAG_RE = re.compile(r"\bv(\d{1,3})\b", re.IGNORECASE)


def _safe_read(path: Path, root: Path | None = None) -> str | None:
    try:
        if root is not None and not _is_within_root(path, root):
            return None
        if not path.is_file() or path.stat().st_size > MAX_READ_BYTES:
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


def _strip_md(text: str) -> str:
    text = re.sub(r"\\([*_`])", r"\1", text)
    text = re.sub(r"\$([^$\n]+)\$", lambda m: m.group(1), text)
    text = text.replace(r"\to", "→")
    text = re.sub(r"\^\{([^}]+)\}", r"\1", text)
    text = re.sub(r"_\{([^}]+)\}", r"_\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_section_key(raw: str) -> str:
    s = _strip_md(raw).strip().lower()
    if not s:
        return "front"
    m_num = re.match(r"^§?\s*(\d+(?:\.\d+)*)\b", s)
    if m_num:
        return m_num.group(1)
    if "abstract" in s or "摘要" in s:
        return "abstract"
    if "introduction" in s or "引言" in s:
        return "1"
    if "materials" in s or "method" in s or "材料" in s or "方法" in s:
        return "2"
    if "result" in s or "结果" in s:
        return "3"
    if "discussion" in s or "讨论" in s:
        return "4"
    if "conclusion" in s or "结论" in s:
        return "5"
    if "reference" in s or "参考文献" in s:
        return "references"
    if "figure" in s or "图题" in s:
        return "figures"
    if "table" in s or "表格" in s:
        return "tables"
    if "appendix" in s or "附录" in s:
        return "appendix"
    return re.sub(r"[^\w\u4e00-\u9fff]+", "-", s).strip("-")[:32] or "front"


def normalize_figure_id(raw: str) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    low = s.lower()
    if "graphical" in low or low == "ga":
        return "GA"
    m_s = re.search(r"(?:fig(?:ure)?\.?\s*|附图\s*|图\s*)?s\s*(\d{1,3})([a-z](?=\b|[\s,.;:）)]|$))?", low)
    if m_s and ("fig" in low or "图" in low or low.startswith("s")):
        panel = (m_s.group(2) or "").lower()
        return f"Fig. S{int(m_s.group(1))}{panel}"
    m_n = re.search(r"(\d{1,3})([a-z](?=\b|[\s,.;:）)]|$))?", low)
    if m_n:
        panel = (m_n.group(2) or "").lower()
        return f"Fig. {int(m_n.group(1))}{panel}"
    return None


def _extract_figure_labels(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(lbl: str) -> None:
        if lbl not in seen:
            seen.add(lbl)
            found.append(lbl)

    # Explicit Fig. S1 / 附图 S1
    for m in re.finditer(r"(?:\bFig\.?\s*S|附图\s*S?)(\d{1,2})\b", text, re.IGNORECASE):
        add(f"Fig. S{int(m.group(1))}")

    # Graphical Abstract
    if re.search(r"\bGraphical[\s_-]?Abstract\b", text, re.IGNORECASE):
        add("GA")

    # Main figures: Fig. 1, Fig. 1–10, 图 5 (strictly excluding Fig. S1 / 附图 S1 and ratios like 图 1:1)
    for m in re.finditer(
        r"(?:\bFigs?\.?\s*(?!S)(\d{1,2})(?!\s*[:：]\s*\d)(?:\s*[–\-]\s*(\d{1,2}))?|(?<!附)(?<!\d\s)图\s*(?!S)(\d{1,2})(?!\s*[:：]\s*\d)(?:\s*[–\-]\s*(\d{1,2}))?)",
        text,
        re.IGNORECASE,
    ):
        a_s = m.group(1) or m.group(3)
        b_s = m.group(2) or m.group(4)
        if not a_s:
            continue
        a = int(a_s)
        b = int(b_s) if b_s else a
        # Skip huge generic ranges like Fig. 1-11 when attaching per-figure detail unless <= 4 figs
        if b - a <= 3:
            for n in range(a, b + 1):
                add(f"Fig. {n}")
    return found


_WHOLE_PROJECT_NOISE_RE = re.compile(
    r"(?:manuscript_lint|零警告对齐|\d+\s*篇文献闭环|体检\s*0\s*错|--fail-on-placeholders|同步中文审阅稿|清理临时脚本)",
    re.IGNORECASE,
)


def _extract_section_keys(text: str) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for m in SECTION_REF_RE.finditer(text):
        raw = next((g for g in m.groups() if g), "")
        if not raw:
            continue
        k = normalize_section_key(raw)
        if k not in seen:
            seen.add(k)
            keys.append(k)
    return keys


def _focus_figure_clause(text: str, fig_label: str) -> str:
    """Keep only specific clauses mentioning fig_label; return empty string for unrelated or noisy logs."""
    parts = re.split(r"[；;。]", text)
    matched: list[str] = []
    for p in parts:
        c = p.strip(" -–—:：,，")
        if not c or len(c) < 6:
            continue
        labels_in_c = _extract_figure_labels(c)
        if fig_label not in labels_in_c:
            continue
        # If this clause is long and mixes multiple figures or project-wide lint chatter, narrow down by comma
        if len(c) > 70 and (len(labels_in_c) > 2 or _WHOLE_PROJECT_NOISE_RE.search(c)):
            sub_hits = [
                sp.strip(" -–—:：,，、")
                for sp in re.split(r"[，,]", c)
                if sp.strip() and fig_label in _extract_figure_labels(sp) and not _WHOLE_PROJECT_NOISE_RE.search(sp)
            ]
            if sub_hits:
                matched.append("，".join(sub_hits))
            continue
        if _WHOLE_PROJECT_NOISE_RE.search(c):
            continue
        matched.append(c)
    if not matched:
        return ""
    joined = "；".join(matched)
    return joined[:110].rstrip(" ,，、；;") + ("…" if len(joined) > 110 else "")


def _is_bare_heading_fragment(text: str) -> bool:
    return text.endswith(("：", ":")) and len(text) < 85


def _infer_reason_tag(text: str) -> str:
    low = text.lower()
    if any(w in text for w in ("防御", "断言", "语气", "平实", "去AI", "去 AI", "AI味")):
        return "去AI味与口径"
    if any(w in text for w in ("审稿", "盲审", "硬伤", "错配")) or "peer review" in low:
        return "审稿整改"
    if any(w in text for w in ("导师", "教师")):
        return "导师意见"
    if any(w in text for w in ("重构", "瘦身", "精简", "重写", "撤除", "散文")):
        return "结构精简"
    if any(w in text for w in ("重绘", "图件", "矢量", "字号", "比例尺", "配色")):
        return "图件重绘"
    if any(w in text for w in ("校准", "闭合", "公式", "数值", "数据", "换算", "Avizo", "TIMA")):
        return "数据与口径"
    if any(w in text for w in ("引文", "文献", "DOI", "格式", "排版", "Word", "投稿")):
        return "引文与投稿"
    return "版本演进"


# =============================================================================
# Plan B: Append-Only Revision Ledger (`outputs/revision_ledger.jsonl`)
# =============================================================================


def load_revision_ledger(root: Path) -> dict[str, Any]:
    candidates = [
        root / "outputs" / "revision_ledger.jsonl",
        root / "revision_ledger.jsonl",
    ]
    ledger_path = next(
        (p for p in candidates if p.is_file() and _is_within_root(p, root)),
        None,
    )
    if ledger_path is None:
        return {
            "path": None,
            "revisions": [],
            "comment_results": {},
            "decisions": [],
            "superseded_ids": set(),
            "invalid_lines": 0,
            "truncated": False,
        }

    revisions: list[dict[str, Any]] = []
    comment_result_events: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    superseded_ids: set[str] = set()
    invalid_lines = 0
    truncated = False

    try:
        fh = ledger_path.open("rb")
    except OSError:
        return {
            "path": None,
            "revisions": [],
            "comment_results": {},
            "decisions": [],
            "superseded_ids": set(),
            "invalid_lines": 0,
            "truncated": False,
        }

    total_bytes = 0
    idx = 0
    with fh:
        while True:
            raw_line = fh.readline(MAX_LEDGER_LINE_CHARS + 1)
            if not raw_line:
                break
            idx += 1
            if idx > MAX_LEDGER_LINES:
                truncated = True
                break
            total_bytes += len(raw_line)
            if total_bytes > MAX_LEDGER_TOTAL_BYTES:
                truncated = True
                break
            if len(raw_line) > MAX_LEDGER_LINE_CHARS and not raw_line.endswith(b"\n"):
                # Drain oversized line safely in bounded chunks and skip it
                while True:
                    chunk = fh.readline(MAX_LEDGER_LINE_CHARS)
                    total_bytes += len(chunk)
                    if not chunk or chunk.endswith(b"\n") or total_bytes > MAX_LEDGER_TOTAL_BYTES:
                        break
                invalid_lines += 1
                if total_bytes > MAX_LEDGER_TOTAL_BYTES:
                    truncated = True
                    break
                continue
            s = raw_line.decode("utf-8", errors="replace").strip()
            if not s or s.startswith("#"):
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                invalid_lines += 1
                continue
            if not isinstance(obj, dict):
                invalid_lines += 1
                continue

            evt_id = str(obj.get("event_id") or obj.get("id") or f"evt-line-{idx}")
            evt_type = str(obj.get("event_type") or "revision").lower()

            if evt_type == "supersede":
                ref_id = obj.get("ref_event_id")
                if ref_id:
                    superseded_ids.add(str(ref_id))
                continue

            if evt_type == "comment_result":
                cid = obj.get("comment_id")
                raw_res = obj.get("resolution")
                res_norm = str(raw_res).strip().lower() if isinstance(raw_res, str) else ""
                if not cid or res_norm not in {"applied", "partial", "rejected", "needs_confirm"}:
                    invalid_lines += 1
                    continue
                comment_result_events.append(
                    {
                        "event_id": evt_id,
                        "comment_id": str(cid),
                        "resolution": res_norm,
                        "to_version": str(obj.get("to_version") or obj.get("version") or ""),
                        "date": str(obj.get("date") or ""),
                        "why": str(obj.get("why") or ""),
                        "ref_revision_id": str(obj.get("ref_revision_id") or ""),
                    }
                )
                continue

            if evt_type == "decision":
                decisions.append(
                    {
                        "event_id": evt_id,
                        "kind": str(obj.get("decision_kind") or "accepted"),
                        "version": str(obj.get("to_version") or obj.get("version") or ""),
                        "date": str(obj.get("date") or ""),
                        "section": str(obj.get("section") or ""),
                        "figure": normalize_figure_id(str(obj.get("figure") or "")),
                        "why": str(obj.get("why") or ""),
                    }
                )
                continue

            # Default: revision event (also compatible with simplified v0 draft fields)
            anchor = obj.get("anchor") if isinstance(obj.get("anchor"), dict) else {}
            quote = str(anchor.get("quote") or obj.get("quote") or "").strip()
            raw_pidx = anchor.get("para_index")
            para_index = raw_pidx if isinstance(raw_pidx, int) and not isinstance(raw_pidx, bool) and raw_pidx >= 0 else None
            raw_file = str(obj.get("file") or "").strip().replace("\\", "/")
            revisions.append(
                {
                    "event_id": evt_id,
                    "date": str(obj.get("date") or ""),
                    "from_version": str(obj.get("from_version") or ""),
                    "to_version": str(obj.get("to_version") or obj.get("version") or ""),
                    "actor": str(obj.get("actor") or "agent"),
                    "target_type": str(obj.get("target_type") or "paragraph"),
                    "file": raw_file,
                    "section_key": normalize_section_key(str(obj.get("section") or "")) if obj.get("section") else "",
                    "section_raw": str(obj.get("section") or ""),
                    "figure": normalize_figure_id(str(obj.get("figure") or "")),
                    "quote": quote,
                    "prefix": str(anchor.get("prefix") or ""),
                    "suffix": str(anchor.get("suffix") or ""),
                    "para_index": para_index,
                    "before_snippet": str(obj.get("before_snippet") or ""),
                    "after_snippet": str(obj.get("after_snippet") or ""),
                    "reason_tag": str(obj.get("reason_tag") or "改稿记录"),
                    "why": str(obj.get("why") or ""),
                    "trigger": str(obj.get("trigger") or ""),
                    "comment_id": str(obj.get("comment_id") or ""),
                    "source": "ledger",
                }
            )

    for r in revisions:
        r["superseded"] = r["event_id"] in superseded_ids

    # Reduce comment_result events in append order, honoring supersede on either the result or its referenced revision
    comment_results: dict[str, dict[str, Any]] = {}
    for ev in comment_result_events:
        if ev["event_id"] in superseded_ids:
            continue
        ref_rev = ev.get("ref_revision_id")
        if ref_rev and ref_rev in superseded_ids:
            continue
        comment_results[ev["comment_id"]] = ev

    return {
        "path": ledger_path.relative_to(root).as_posix(),
        "revisions": revisions,
        "comment_results": comment_results,
        "decisions": decisions,
        "superseded_ids": superseded_ids,
        "invalid_lines": invalid_lines,
        "truncated": truncated,
    }


# =============================================================================
# Plan A: Extract Rich History from Existing Project Logs
# =============================================================================


def parse_index_timeline(root: Path) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Parse outputs/INDEX.md markdown table into version milestones & per-figure history."""
    index_text = _safe_read(root / "outputs" / "INDEX.md", root=root)
    if not index_text:
        return [], {}

    timeline: list[dict[str, Any]] = []
    fig_history: dict[str, list[dict[str, Any]]] = {}

    for line in index_text.splitlines():
        if not line.strip().startswith("| O-"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < 6:
            continue
        oid, title_raw, loc_raw, date_str, status_raw, desc_raw = cols[:6]
        title = _strip_md(title_raw)
        desc = _strip_md(desc_raw)
        link = re.fullmatch(r"\[[^\]]+\]\(([^)]+)\)", loc_raw)
        location = (link.group(1) if link else loc_raw).strip(" `")
        # Only infer version from milestone title or primary file location, never from summary prose
        m_v = VERSION_TAG_RE.search(title) or VERSION_TAG_RE.search(loc_raw)
        version_num = int(m_v.group(1)) if m_v else -1

        # Deduplicate 1:1 Chinese mirror rows (keep the primary entry cleanly)
        if "同步中文审阅稿" in title:
            continue

        tag = _infer_reason_tag(title + " " + desc)
        item = {
            "id": oid,
            "version": f"v{version_num}" if version_num >= 0 else "—",
            "version_num": version_num,
            "date": date_str,
            "title": title,
            "summary": desc,
            "tag": tag,
            "status": _strip_md(status_raw),
            "source": "INDEX.md",
            "location": "" if location in {"-", "—"} else location,
        }
        timeline.append(item)

        # Extract per-figure mentions from this milestone (focused to relevant clauses)
        combined = f"{title}。{desc}"
        fig_labels = _extract_figure_labels(combined)
        for fl in fig_labels:
            focused = _focus_figure_clause(desc, fl) or _focus_figure_clause(title, fl)
            if not focused or _is_bare_heading_fragment(focused):
                continue
            fig_history.setdefault(fl, []).append(
                {
                    "version": item["version"] or oid,
                    "date": date_str,
                    "tag": tag,
                    "title": title,
                    "detail": focused,
                    "source": "INDEX.md",
                }
            )

    # Reverse chronological (newest first)
    timeline.reverse()
    return timeline, fig_history


def parse_changelog_and_task_reasons(
    root: Path,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Extract per-section reasons, extra figure history, and fallback timeline from TASK_MANAGER & CHANGELOG."""
    sec_reasons: dict[str, list[dict[str, Any]]] = {}
    fig_history: dict[str, list[dict[str, Any]]] = {}
    fallback_timeline: list[dict[str, Any]] = []

    task_text = _safe_read(root / "TASK_MANAGER.md", root=root) or ""
    changelog_text = _safe_read(root / "CHANGELOG.md", root=root) or ""

    def ingest_clauses(text: str, source_name: str, default_version: str = "", default_date: str = "") -> None:
        # Split long dense bullet paragraphs into readable clauses by ①②③ or semicolons
        clauses = re.split(r"[；;]|(?=[①②③④⑤⑥])", text)
        for clause in clauses:
            clean = _strip_md(clause).strip(" -–—•·。.")
            clean = re.sub(r"^[①②③④⑤⑥]\s*", "", clean)
            if len(clean) < 14 or _is_bare_heading_fragment(clean):
                continue
            if len(clean) > 170:
                clean = clean[:168].rstrip(" ,，、") + "…"

            tag = _infer_reason_tag(clean)
            sec_keys = _extract_section_keys(clean)
            for sk in sec_keys:
                bucket = sec_reasons.setdefault(sk, [])
                if not any(existing["why"] == clean for existing in bucket):
                    bucket.append(
                        {
                            "version": default_version,
                            "date": default_date,
                            "reason_tag": tag,
                            "why": clean,
                            "source": source_name,
                            "match_state": "section",
                        }
                    )

            for fl in _extract_figure_labels(clean):
                focused = _focus_figure_clause(clean, fl)
                if not focused:
                    continue
                fb = fig_history.setdefault(fl, [])
                if not any(existing["detail"][:24] == focused[:24] for existing in fb):
                    fb.append(
                        {
                            "version": default_version,
                            "date": default_date,
                            "tag": tag,
                            "title": f"{default_version} 修订" if default_version else source_name,
                            "detail": focused,
                            "source": source_name,
                        }
                    )

    # Parse TASK_MANAGER top bullets (each bullet typically starts with a version like v37/v36/v35)
    for line in task_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith(("-", "1.", "2.", "3.", "4.")):
            continue
        m_v = VERSION_TAG_RE.search(stripped[:90])
        m_d = re.search(r"(20\d{2}-\d{2}-\d{2})", stripped[:120])
        ver = f"v{int(m_v.group(1))}" if m_v else ""
        date_s = m_d.group(1) if m_d else ""
        if ver or any(k in stripped for k in ("§", "摘要", "结论", "讨论", "Fig.")):
            ingest_clauses(stripped, "TASK_MANAGER.md", ver, date_s)

    # Parse CHANGELOG headings & bullets (great fallback when INDEX.md does not exist)
    curr_date = ""
    for line in changelog_text.splitlines():
        m_h = re.match(r"^##\s+(.+)$", line.strip())
        if m_h:
            curr_date = _strip_md(m_h.group(1))
            continue
        if line.strip().startswith("-"):
            raw_b = _strip_md(line.strip().lstrip("- "))
            if len(raw_b) < 10:
                continue
            m_v = VERSION_TAG_RE.search(raw_b[:80])
            ver = f"v{int(m_v.group(1))}" if m_v else ""
            m_title = re.match(r"^([^：:]{4,48})[：:]\s*(.+)$", raw_b)
            title = m_title.group(1) if m_title else raw_b[:42]
            summary = m_title.group(2) if m_title else raw_b
            fallback_timeline.append(
                {
                    "id": f"cl-{len(fallback_timeline) + 1}",
                    "version": ver,
                    "version_num": int(m_v.group(1)) if m_v else -1,
                    "date": curr_date,
                    "title": title,
                    "summary": summary,
                    "tag": _infer_reason_tag(raw_b),
                    "status": "",
                    "source": "CHANGELOG.md",
                }
            )
            ingest_clauses(raw_b, "CHANGELOG.md", ver, curr_date)

    fallback_timeline.reverse()
    return sec_reasons, fig_history, fallback_timeline


def parse_handoff_author_state(root: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Extract settled author positions (`accepted`) and regression guards (`guard`)."""
    handoff = _safe_read(root / "MANUSCRIPT-SESSION-HANDOFF.md", root=root)
    if not handoff:
        return [], []

    settled: list[dict[str, str]] = []
    guards: list[dict[str, str]] = []

    m_state = re.search(
        r"##\s*(?:Current author state|已定口径)[^\n]*\n(.*?)(?=\n##\s|\Z)",
        handoff,
        re.DOTALL | re.IGNORECASE,
    )
    if m_state:
        for line in m_state.group(1).splitlines():
            s = line.strip()
            if not s.startswith("-"):
                continue
            clean = _strip_md(s.lstrip("- "))
            if "draft-style-role" in clean.lower():
                continue
            m_p = re.match(r"^([^:：]{2,42})[:：]\s*(.+)$", clean)
            if m_p:
                settled.append({"title": m_p.group(1).strip(), "body": m_p.group(2).strip()})
            elif len(clean) >= 8:
                settled.append({"title": "", "body": clean})

    m_guard = re.search(
        r"##\s*(?:Regression guards|已废表述|禁止回退)[^\n]*\n(.*?)(?=\n##\s|\Z)",
        handoff,
        re.DOTALL | re.IGNORECASE,
    )
    if m_guard:
        for line in m_guard.group(1).splitlines():
            s = line.strip()
            if not s.startswith("-"):
                continue
            clean = _strip_md(s.lstrip("- "))
            if len(clean) >= 8:
                parts = re.split(r"\s*->\s*|\s*→\s*", clean, maxsplit=1)
                if len(parts) == 2:
                    guards.append({"retired": parts[0].strip(), "rule": parts[1].strip()})
                else:
                    guards.append({"retired": "", "rule": clean})

    return settled[:10], guards[:10]


# =============================================================================
# Unified History Aggregator (Plan A + Plan B)
# =============================================================================


def extract_project_history(root: Path, figure_labels: list[str]) -> dict[str, Any]:
    ledger = load_revision_ledger(root)
    idx_timeline, idx_figs = parse_index_timeline(root)
    sec_reasons, log_figs, cl_timeline = parse_changelog_and_task_reasons(root)
    settled, guards = parse_handoff_author_state(root)

    # Merge Plan B decisions into settled / guards
    for d in ledger["decisions"]:
        if d["event_id"] in ledger["superseded_ids"]:
            continue
        if d["kind"] == "guard":
            guards.insert(0, {"retired": d["section"] or d["figure"] or "", "rule": d["why"]})
        else:
            settled.insert(0, {"title": d["section"] or d["figure"] or d["version"], "body": d["why"]})

    # Merge Plan B figure revisions into per-figure history
    fig_timelines: dict[str, list[dict[str, Any]]] = {}
    ledger_fig_keys = [r["figure"] for r in ledger["revisions"] if r.get("figure")]
    all_fig_keys = list(dict.fromkeys(figure_labels + ledger_fig_keys + list(idx_figs.keys()) + list(log_figs.keys())))
    for fl in all_fig_keys:
        merged: list[dict[str, Any]] = []
        seen_sigs: set[str] = set()

        # Plan B ledger figure entries first
        for r in ledger["revisions"]:
            if r.get("target_type") == "figure" and r.get("figure") == fl:
                sig = f"{r['to_version']}:{r['why'][:24]}"
                if sig not in seen_sigs:
                    seen_sigs.add(sig)
                    merged.append(
                        {
                            "version": r["to_version"] or r["date"],
                            "date": r["date"],
                            "tag": r["reason_tag"],
                            "title": r["trigger"] or r["reason_tag"],
                            "detail": r["why"],
                            "source": "revision_ledger.jsonl",
                            "superseded": r.get("superseded", False),
                        }
                    )

        # Plan A TASK_MANAGER / CHANGELOG (more specific clauses) + INDEX milestones
        seen_versions: set[str] = {
            (m.get("version") or "").lower()
            for m in merged
            if m.get("version") and m.get("version") != "—"
        }
        for src_bucket in (log_figs.get(fl, []), idx_figs.get(fl, [])):
            for item in src_bucket:
                ver_key = (item.get("version") or "").lower()
                sig = f"{item['version']}:{item['detail'][:22]}"
                if sig in seen_sigs:
                    continue
                # Avoid piling duplicate noisy rows for the same version across multiple logs
                if ver_key and ver_key != "—" and ver_key in seen_versions:
                    continue
                seen_sigs.add(sig)
                if ver_key and ver_key != "—":
                    seen_versions.add(ver_key)
                merged.append(
                    {
                        "version": item["version"],
                        "date": item["date"],
                        "tag": item["tag"],
                        "title": item["title"],
                        "detail": item["detail"],
                        "source": item["source"],
                        "superseded": False,
                    }
                )

        # Sort newest first by date then version number
        def _fig_sort(it: dict[str, Any]) -> tuple[str, int]:
            m_v = VERSION_TAG_RE.search(it.get("version") or "")
            vnum = int(m_v.group(1)) if m_v else -1
            return (it.get("date") or "", vnum)

        merged.sort(key=_fig_sort, reverse=True)
        fig_timelines[fl] = merged[:10]

    # Cap per-section Plan A reasons to keep UI crisp (prioritize newest versions)
    capped_sec_reasons: dict[str, list[dict[str, Any]]] = {}
    for sk, items in sec_reasons.items():
        def _sec_sort(it: dict[str, Any]) -> tuple[int, str]:
            m_v = VERSION_TAG_RE.search(it.get("version") or "")
            return (int(m_v.group(1)) if m_v else -1, it.get("date") or "")

        items.sort(key=_sec_sort, reverse=True)
        capped_sec_reasons[sk] = items[:6]

    timeline = idx_timeline if idx_timeline else cl_timeline
    # Also prepend any Plan B revision summary entries not yet represented
    if ledger["revisions"]:
        ledger_versions = {t["version"] for t in timeline if t.get("version")}
        for r in reversed(ledger["revisions"]):
            v = r.get("to_version") or ""
            if v and v not in ledger_versions:
                ledger_versions.add(v)
                timeline.insert(
                    0,
                    {
                        "id": r["event_id"],
                        "version": v,
                        "version_num": int(VERSION_TAG_RE.search(v).group(1)) if VERSION_TAG_RE.search(v) else 999,
                        "date": r["date"],
                        "title": f"{r['reason_tag']}（{r['section_raw'] or r['figure'] or '正文'}）",
                        "summary": r["why"],
                        "tag": r["reason_tag"],
                        "status": "",
                        "source": "revision_ledger.jsonl",
                        "location": r.get("file", ""),
                    },
                )

    return {
        "ledger_path": ledger["path"],
        "ledger_invalid_lines": ledger.get("invalid_lines", 0),
        "ledger_truncated": bool(ledger.get("truncated", False)),
        "ledger_revisions": ledger["revisions"],
        "comment_results": ledger["comment_results"],
        "section_reasons": capped_sec_reasons,
        "figure_timelines": fig_timelines,
        "timeline": timeline,
        "settled": settled,
        "guards": guards,
    }
