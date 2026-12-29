"""Read and annotate ~/.scientific-project-viewer/references-v1/ using Python stdlib only."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

FIGURE_FAMILIES: dict[str, str] = {
    "location_map": "区域位置/地质背景图",
    "stratigraphic_column": "综合柱状图/地层柱",
    "depth_profile": "垂向/剖面曲线图",
    "bivariate_discrimination": "二元散点/判别图",
    "ternary_spider": "三角图/稀土配分图",
    "micrograph_plate": "显微/照片拼版",
    "conceptual_model": "成矿/沉积模式图",
    "workflow_schematic": "工作流/示意图",
    "multi_panel_composite": "跨类型组合大图",
    "unclassified": "待复核归类",
}

SECTION_LABELS: dict[str, str] = {
    "abstract": "摘要 Abstract",
    "introduction": "引言 Introduction",
    "geological_setting": "地质背景 Geological Setting",
    "methods": "样品与方法 Methods",
    "results": "结果 Results",
    "results_and_discussion": "结果与讨论 R&D",
    "discussion": "讨论 Discussion",
    "conclusions": "结论 Conclusions",
    "references": "参考文献 References",
    "other": "其他 Other",
}

QUALITY_STATUSES: dict[str, str] = {
    "ok": "正常可用",
    "cropped_short": "裁缺（漏图例/边框）",
    "cropped_extra": "裁多（含正文/页眉）",
    "hidden": "非图件（隐藏）",
}

_PAPER_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_FIG_FILE_RE = re.compile(r"^[A-Za-z0-9._-]+\.png$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def store_root() -> Path:
    env = os.environ.get("SCIENTIFIC_ATLAS_STORE")
    if env:
        return Path(env).expanduser().resolve()
    return (Path.home() / ".scientific-project-viewer" / "references-v1").resolve()


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _write_json_atomic(path: Path, payload: Any) -> None:
    _write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _slugify_venue(venue: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", venue.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "unnamed_venue"


def _rebuild_index(root: Path) -> dict[str, Any]:
    papers_root = root / "papers"
    papers: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    family_counts: dict[str, int] = {}
    venue_counts: dict[str, int] = {}

    if papers_root.is_dir():
        for pdir in sorted(papers_root.iterdir()):
            if not pdir.is_dir():
                continue
            meta = _read_json(pdir / "meta.json")
            if not isinstance(meta, dict):
                continue
            papers.append(meta)
            venue = str(meta.get("venue") or "").strip()
            if venue:
                venue_counts[venue] = venue_counts.get(venue, 0) + 1
            fdoc = _read_json(pdir / "figures.json", default={}) or {}
            for fig in fdoc.get("figures") or []:
                fam = str(fig.get("family") or "unclassified")
                family_counts[fam] = family_counts.get(fam, 0) + 1
                rel_file = str(fig.get("file") or "")
                abs_file = str((pdir / rel_file).resolve()) if rel_file else ""
                figures.append({
                    "figure_id": fig.get("figure_id"),
                    "paper_id": meta.get("paper_id"),
                    "paper_title": meta.get("title"),
                    "source_pdf": meta.get("source_pdf") or "",
                    "source_filename": meta.get("source_filename"),
                    "venue": venue,
                    "year": meta.get("year"),
                    "language": meta.get("language"),
                    "label": fig.get("label"),
                    "pdf_page": fig.get("pdf_page"),
                    "family": fam,
                    "family_source": fig.get("family_source", "heuristic"),
                    "caption": fig.get("caption") or "",
                    "summary": fig.get("summary") or "",
                    "good_for": fig.get("good_for") or "",
                    "avoid": fig.get("avoid") or "",
                    "starred": bool(fig.get("starred", False)),
                    "verified": bool(fig.get("verified", False)),
                    "quality_status": str(fig.get("quality_status") or "ok"),
                    "quality_note": str(fig.get("quality_note") or ""),
                    "file": rel_file,
                    "abs_path": abs_file,
                })

    venue_note_counts: dict[str, int] = {}
    notes_dir = root / "venue_notes"
    if notes_dir.is_dir():
        for nfile in sorted(notes_dir.glob("*.json")):
            ndoc = _read_json(nfile, default={}) or {}
            vname = str(ndoc.get("venue") or nfile.stem)
            venue_note_counts[vname] = len(ndoc.get("notes") or [])

    index = {
        "schema_version": 1,
        "updated_at": _now_iso(),
        "store_root": str(root),
        "paper_count": len(papers),
        "figure_count": len(figures),
        "family_counts": dict(sorted(family_counts.items())),
        "venue_counts": dict(sorted(venue_counts.items())),
        "venue_note_counts": dict(sorted(venue_note_counts.items())),
        "papers": papers,
        "figures": figures,
    }
    _write_json_atomic(root / "index.json", index)
    return index


def _load_index(root: Path) -> dict[str, Any]:
    data = _read_json(root / "index.json")
    if isinstance(data, dict):
        return data
    if (root / "papers").is_dir() or (root / "venue_notes").is_dir():
        return _rebuild_index(root)
    return {
        "schema_version": 1,
        "store_root": str(root),
        "paper_count": 0,
        "figure_count": 0,
        "family_counts": {},
        "venue_counts": {},
        "venue_note_counts": {},
        "papers": [],
        "figures": [],
    }


def _load_all_venue_notes(root: Path) -> list[dict[str, Any]]:
    notes_dir = root / "venue_notes"
    if not notes_dir.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for nfile in sorted(notes_dir.glob("*.json")):
        doc = _read_json(nfile, default={}) or {}
        vname = str(doc.get("venue") or nfile.stem)
        for note in doc.get("notes") or []:
            if isinstance(note, dict):
                rows.append({"venue": vname, **note})
    return rows


def dashboard(root: Path | None = None) -> dict[str, Any]:
    """Return atlas overview, figure catalog, and saved venue notes for live UI."""
    sroot = (root or store_root()).resolve()
    idx = _load_index(sroot)
    paper_pdf_map = {str(p.get("paper_id") or ""): str(p.get("source_pdf") or "") for p in (idx.get("papers") or [])}
    figures = []
    flagged_count = 0
    for fig in idx.get("figures") or []:
        rel = str(fig.get("file") or "")
        fname = Path(rel).name if rel else ""
        pid = str(fig.get("paper_id") or "")
        item = dict(fig)
        qstatus = str(item.get("quality_status") or "ok")
        if qstatus not in QUALITY_STATUSES:
            qstatus = "ok"
        item["quality_status"] = qstatus
        item["quality_note"] = str(item.get("quality_note") or "")
        if not item.get("source_pdf") and pid in paper_pdf_map:
            item["source_pdf"] = paper_pdf_map[pid]
        if qstatus != "ok":
            flagged_count += 1
        item["image_url"] = (
            f"/api/atlas/figure/{pid}/{fname}"
            if (_PAPER_ID_RE.match(pid) and _FIG_FILE_RE.match(fname))
            else ""
        )
        figures.append(item)

    figures.sort(
        key=lambda f: (
            not bool(f.get("starred")),
            str(f.get("venue") or ""),
            str(f.get("paper_id") or ""),
            int(f.get("pdf_page") or 0),
        )
    )
    return {
        "ok": True,
        "store_root": str(sroot),
        "paper_count": int(idx.get("paper_count") or 0),
        "figure_count": len(figures),
        "flagged_count": flagged_count,
        "family_counts": idx.get("family_counts") or {},
        "venue_counts": idx.get("venue_counts") or {},
        "families": FIGURE_FAMILIES,
        "sections": SECTION_LABELS,
        "quality_statuses": QUALITY_STATUSES,
        "papers": [
            {
                "paper_id": p.get("paper_id"),
                "source_filename": p.get("source_filename"),
                "title": p.get("title"),
                "venue": p.get("venue") or "",
                "year": p.get("year"),
                "language": p.get("language") or "",
                "page_count": p.get("page_count") or 0,
                "figure_count": p.get("figure_count") or 0,
                "section_count": p.get("section_count") or 0,
                "backend": p.get("backend") or "",
                "low_text_pages": p.get("low_text_pages") or [],
            }
            for p in (idx.get("papers") or [])
        ],
        "figures": figures,
        "venue_notes": _load_all_venue_notes(sroot),
    }


def figure_image(subpath: str, root: Path | None = None) -> bytes | None:
    """Safely read a figure PNG under papers/<paper_id>/figures/<filename>."""
    parts = [p for p in subpath.strip("/").split("/") if p]
    if len(parts) != 2:
        return None
    pid, fname = parts
    if not _PAPER_ID_RE.match(pid) or not _FIG_FILE_RE.match(fname):
        return None
    sroot = (root or store_root()).resolve()
    target = (sroot / "papers" / pid / "figures" / fname).resolve()
    expected_parent = (sroot / "papers" / pid / "figures").resolve()
    if target.parent != expected_parent or not target.is_file():
        return None
    try:
        return target.read_bytes()
    except OSError:
        return None


def search_text(
    *,
    venue: str = "",
    section: str = "",
    q: str = "",
    limit: int = 20,
    max_chars: int = 520,
    root: Path | None = None,
) -> dict[str, Any]:
    """Fast stdlib search across section-split clean text in references-v1."""
    sroot = (root or store_root()).resolve()
    idx = _load_index(sroot)
    papers = list(idx.get("papers") or [])
    v_needle = venue.strip().lower()
    if v_needle:
        papers = [p for p in papers if v_needle in str(p.get("venue") or "").lower()]

    sec_filter = section.strip().lower()
    terms = [t.lower() for t in re.split(r"\s+", q.strip()) if t]
    limit = max(1, min(int(limit or 20), 60))

    hits: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for p in papers:
        pid = str(p.get("paper_id") or "")
        if not _PAPER_ID_RE.match(pid):
            continue
        if p.get("low_text_pages"):
            warnings.append({
                "paper_id": pid,
                "source_filename": p.get("source_filename"),
                "low_text_pages": p["low_text_pages"],
            })
        sec_doc = _read_json(sroot / "papers" / pid / "sections.json", default={}) or {}
        for sec in sec_doc.get("sections") or []:
            skey = str(sec.get("section_key") or "other").lower()
            if sec_filter and skey != sec_filter:
                if not (sec_filter in ("results", "discussion") and skey == "results_and_discussion"):
                    continue
            for para in sec.get("paragraphs") or []:
                text = str(para.get("text") or "").strip()
                if not text:
                    continue
                if terms and not all(t in text.lower() for t in terms):
                    continue
                snippet = text if len(text) <= max_chars else text[:max_chars] + "…"
                hits.append({
                    "paper_id": pid,
                    "source_filename": p.get("source_filename") or "",
                    "venue": p.get("venue") or "",
                    "year": p.get("year"),
                    "section_key": skey,
                    "heading": sec.get("heading") or "",
                    "pdf_page": para.get("pdf_page") or 1,
                    "text": snippet,
                })
                if len(hits) >= limit:
                    break
            if len(hits) >= limit:
                break
        if len(hits) >= limit:
            break

    return {
        "ok": True,
        "papers_searched": len(papers),
        "hit_count": len(hits),
        "low_text_warnings": warnings,
        "hits": hits,
    }


def annotate_figure(body: dict[str, Any], root: Path | None = None) -> dict[str, Any]:
    """Update a figure's reviewed family, design notes, or star inside references-v1."""
    sroot = (root or store_root()).resolve()
    fig_id = str(body.get("figure_id") or "").strip()
    pid = str(body.get("paper_id") or "").strip()
    if not fig_id or not _PAPER_ID_RE.match(pid):
        raise ValueError("invalid figure_id or paper_id")

    fdoc_path = sroot / "papers" / pid / "figures.json"
    fdoc = _read_json(fdoc_path)
    if not isinstance(fdoc, dict):
        raise FileNotFoundError("figures.json not found")

    updated = None
    for fig in fdoc.get("figures") or []:
        if fig.get("figure_id") == fig_id:
            if "family" in body and body["family"]:
                fam = str(body["family"]).strip()
                if fam not in FIGURE_FAMILIES:
                    raise ValueError(f"unknown family: {fam}")
                fig["family"] = fam
                fig["family_source"] = "reviewed"
            for field in ("summary", "good_for", "avoid"):
                if field in body and isinstance(body[field], str):
                    if len(body[field]) > 1000:
                        raise ValueError(f"{field} too long")
                    fig[field] = body[field].strip()
            if "starred" in body and isinstance(body["starred"], bool):
                fig["starred"] = body["starred"]
            if "quality_status" in body and body["quality_status"] is not None:
                qs = str(body["quality_status"]).strip()
                if qs not in QUALITY_STATUSES:
                    raise ValueError(f"unknown quality_status: {qs}")
                fig["quality_status"] = qs
            if "quality_note" in body and isinstance(body["quality_note"], str):
                if len(body["quality_note"]) > 500:
                    raise ValueError("quality_note too long")
                fig["quality_note"] = body["quality_note"].strip()
            updated = fig
            break

    if updated is None:
        raise KeyError("figure not found")

    _write_json_atomic(fdoc_path, fdoc)
    _rebuild_index(sroot)
    return {"ok": True, "figure": updated}


def save_venue_note(body: dict[str, Any], root: Path | None = None) -> dict[str, Any]:
    """Create or update a verified journal writing note inside references-v1/venue_notes/."""
    sroot = (root or store_root()).resolve()
    venue = str(body.get("venue") or "").strip()
    section = str(body.get("section") or "other").strip()
    question = str(body.get("question") or "").strip()
    finding = str(body.get("finding") or "").strip()
    scope = str(body.get("scope") or "sample_observation").strip()
    raw_ev = body.get("evidence") or []
    if isinstance(raw_ev, str):
        raw_ev = [x.strip() for x in raw_ev.splitlines() if x.strip()]
    evidence = [str(x).strip() for x in raw_ev if str(x).strip()]

    if not venue or not question or not finding:
        raise ValueError("venue, question, and finding are required")
    if section not in SECTION_LABELS:
        raise ValueError(f"unknown section: {section}")
    if scope not in ("official_guide", "sample_observation", "author_choice"):
        scope = "sample_observation"

    notes_dir = sroot / "venue_notes"
    notes_dir.mkdir(parents=True, exist_ok=True)
    slug = _slugify_venue(venue)
    json_path = notes_dir / f"{slug}.json"
    doc = _read_json(json_path, default=None) or {
        "schema_version": 1,
        "venue": venue,
        "updated_at": _now_iso(),
        "notes": [],
    }
    notes = list(doc.get("notes") or [])
    ts = _now_iso()
    saved = None
    for note in notes:
        if note.get("section") == section and str(note.get("question") or "").strip().lower() == question.lower():
            note["finding"] = finding
            existing = list(note.get("evidence") or [])
            for e in evidence:
                if e not in existing:
                    existing.append(e)
            note["evidence"] = existing
            note["scope"] = scope
            note["updated_at"] = ts
            saved = note
            break
    if saved is None:
        saved = {
            "note_id": f"vn-{len(notes) + 1:03d}",
            "section": section,
            "question": question,
            "finding": finding,
            "evidence": evidence,
            "scope": scope,
            "updated_at": ts,
        }
        notes.append(saved)

    doc["notes"] = notes
    doc["updated_at"] = ts
    _write_json_atomic(json_path, doc)
    _rebuild_index(sroot)
    return {"ok": True, "venue": venue, "note": saved}
