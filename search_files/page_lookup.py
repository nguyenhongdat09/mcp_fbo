"""Tra cứu trang / menu (.aspx) theo thế hệ project FBO (SP30+ vs SP<30).

Tách riêng khỏi ``search_files/service.py`` và chỉ nhúng qua ``mode="pages"``.
Tận dụng ``find_connect_by_path.project_version`` để phân biệt:
- SP30+ (``metadata``): quét ``App_Data/PageMetadata.xml`` và các file entity
  ``App_Data/Metadata/Page*.xml`` (mỗi dòng ``<page id=".." v=".." e=".." controller=".."/>``).
- SP<30 (``legacy``): quét các file ``Main/*.aspx`` (đọc ``v``, ``e``, ``Title``, ``Controller``).

Trả về danh sách trang gồm ``aspx``, ``link`` (``Main/<id>.aspx``), ``id``,
``v`` (tên tiếng Việt), ``e`` (tên tiếng Anh), ``controller``, ``source`` — sắp xếp
theo độ khớp để agent tìm đúng link menu cần mở.
"""

from __future__ import annotations

import html
import os
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List

from clone_things.page_registry import _page_files, page_base_attrs_from_aspx
from fastbusiness_mcp.utils.file_utils import decode_bytes
from find_connect_by_path.project_version import (
    LEGACY,
    METADATA,
    generation_of,
)

_RE_PAGE_LINE = re.compile(r"^\s*<page\s", re.IGNORECASE)
_RE_ID = re.compile(r'\bid\s*=\s*"([^"]*)"', re.IGNORECASE)
_RE_V = re.compile(r'\bv\s*=\s*"([^"]*)"', re.IGNORECASE)
_RE_E = re.compile(r'\be\s*=\s*"([^"]*)"', re.IGNORECASE)
_RE_CTRL = re.compile(r'\bcontroller\s*=\s*"([^"]*)"', re.IGNORECASE)
_RE_TEMPLATE = re.compile(r'\btemplate\s*=\s*"([^"]*)"', re.IGNORECASE)

_RE_ASPX_V = re.compile(r'<%@\s*Page\b[^>]*?\bv\s*=\s*"([^"]*)"', re.IGNORECASE | re.DOTALL)
_RE_ASPX_E = re.compile(r'<%@\s*Page\b[^>]*?\be\s*=\s*"([^"]*)"', re.IGNORECASE | re.DOTALL)
_RE_ASPX_TITLE = re.compile(r'<%@\s*Page\b[^>]*?\bTitle\s*=\s*"([^"]*)"', re.IGNORECASE | re.DOTALL)

# Đọc tối đa 16KB đầu mỗi file .aspx (thực tế chỉ cần <%@ Page %> và ReportExtender).
_ASPX_HEAD_BYTES = 16384


def _strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt để khớp cả có dấu lẫn không dấu."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _norm_key(text: str, case_sensitive: bool) -> str:
    return text if case_sensitive else text.lower()


def _norm_fold(text: str) -> str:
    return _strip_accents(text).lower()


def _resolve_project_root(root_path: Path, resolved_project_root: str | None) -> Path:
    """Quy về thư mục gốc project kể cả khi caller truyền subfolder (Main, App_Data...)."""
    if resolved_project_root:
        return Path(resolved_project_root)
    cur = root_path
    name_l = cur.name.lower()
    if name_l == "main" and (cur.parent / "App_Data").is_dir():
        return cur.parent
    if name_l == "app_data" and (cur / "PageMetadata.xml").is_file():
        return cur.parent
    if name_l == "metadata" and cur.parent.name.lower() == "app_data":
        return cur.parent.parent
    return cur


def _detect_generation(proj_root: Path) -> str:
    """Ưu tiên project_version (SP30+ vs SP<30); fallback theo cấu trúc thư mục."""
    gen = generation_of(proj_root)
    if gen in (METADATA, LEGACY):
        return gen
    if (proj_root / "App_Data" / "PageMetadata.xml").is_file():
        return METADATA
    if (proj_root / "Main").is_dir():
        return LEGACY
    return LEGACY


def _parse_sp30_line(
    rel_source: str, line_no: int, line: str
) -> Dict[str, Any] | None:
    m_id = _RE_ID.search(line)
    if not m_id:
        return None
    page_id = m_id.group(1).strip()
    if not page_id:
        return None
    m_v = _RE_V.search(line)
    m_e = _RE_E.search(line)
    m_ctrl = _RE_CTRL.search(line)
    m_tpl = _RE_TEMPLATE.search(line)
    aspx_name = page_id if page_id.lower().endswith(".aspx") else f"{page_id}.aspx"
    stem = aspx_name[:-5] if aspx_name.lower().endswith(".aspx") else page_id
    entry: Dict[str, Any] = {
        "aspx": aspx_name,
        "link": f"Main/{aspx_name}",
        "id": stem,
        "v": html.unescape(m_v.group(1).strip()) if m_v else "",
        "e": html.unescape(m_e.group(1).strip()) if m_e else "",
        "controller": m_ctrl.group(1).strip() if m_ctrl else "",
        "source": f"{rel_source}:{line_no}",
    }
    if m_tpl and m_tpl.group(1).strip():
        entry["template"] = m_tpl.group(1).strip()
    return entry


def _scan_sp30_pages(
    proj_root: Path, deadline: float, warnings: List[str]
) -> tuple[List[Dict[str, Any]], int, bool]:
    """Quét mọi dòng <page .../> trong PageMetadata.xml và các file entity Metadata/Page*.xml."""
    files = _page_files(proj_root)
    if not files:
        warnings.append(
            f"Khong tim thay App_Data/PageMetadata.xml hoac App_Data/Metadata/Page*.xml trong {proj_root}"
        )
        return [], 0, False

    entries: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    timed_out = False
    proj_resolved = proj_root.resolve()
    for _fname, fpath in files:
        if time.monotonic() > deadline:
            timed_out = True
            break
        try:
            rel_source = fpath.resolve().relative_to(proj_resolved).as_posix()
        except Exception:
            rel_source = str(fpath).replace("\\", "/")
        try:
            raw = fpath.read_bytes()
            text, _ = decode_bytes(raw)
        except Exception:
            continue
        for no, line in enumerate(text.splitlines(), 1):
            if not _RE_PAGE_LINE.match(line):
                continue
            item = _parse_sp30_line(rel_source, no, line)
            if not item:
                continue
            key = (item["id"].lower(), item["controller"].lower(), item["source"].lower())
            if key in seen_ids:
                continue
            seen_ids.add(key)
            entries.append(item)
    return entries, len(entries), timed_out


def _read_aspx_entry(proj_root: Path, fpath: Path) -> Dict[str, Any] | None:
    try:
        with open(fpath, "rb") as fh:
            raw = fh.read(_ASPX_HEAD_BYTES)
        content, _ = decode_bytes(raw)
    except Exception:
        return None

    base = page_base_attrs_from_aspx(content)
    if base is not None:
        v = html.unescape(str(base.get("v") or "").strip())
        e = html.unescape(str(base.get("e") or "").strip())
        ctrl = str(base.get("controller") or "").strip()
    else:
        m_v = _RE_ASPX_V.search(content) or _RE_ASPX_TITLE.search(content)
        m_e = _RE_ASPX_E.search(content)
        v = html.unescape(m_v.group(1).strip()) if m_v else ""
        e = html.unescape(m_e.group(1).strip()) if m_e else ""
        ctrl = ""

    aspx_name = fpath.name
    stem = fpath.stem
    return {
        "aspx": aspx_name,
        "link": f"Main/{aspx_name}",
        "id": stem,
        "v": v,
        "e": e,
        "controller": ctrl,
        "source": f"Main/{aspx_name}",
    }


def _scan_legacy_pages(
    proj_root: Path,
    deadline: float,
    max_workers: int,
    warnings: List[str],
) -> tuple[List[Dict[str, Any]], int, bool]:
    """Quét toàn bộ file Main/*.aspx cho bản SP<30."""
    main_dir = proj_root / "Main"
    if not main_dir.is_dir():
        warnings.append(f"Khong tim thay thu muc Main trong {proj_root}")
        return [], 0, False

    aspx_files: List[Path] = []
    try:
        for entry in os.scandir(main_dir):
            if entry.is_file() and entry.name.lower().endswith(".aspx"):
                aspx_files.append(Path(entry.path))
    except OSError as ex:
        warnings.append(f"Khong doc duoc thu muc Main: {ex}")
        return [], 0, False

    aspx_files.sort(key=lambda p: p.name.lower())
    if not aspx_files:
        return [], 0, False

    entries: List[Dict[str, Any]] = []
    scanned = 0
    timed_out = False
    workers = max(1, min(max_workers, len(aspx_files)))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(p, pool.submit(_read_aspx_entry, proj_root, p)) for p in aspx_files]
        for _p, fut in futures:
            if time.monotonic() > deadline:
                timed_out = True
                for _p2, f2 in futures:
                    f2.cancel()
                break
            try:
                item = fut.result(timeout=max(0.1, deadline - time.monotonic()))
            except Exception:
                continue
            scanned += 1
            if item is not None:
                entries.append(item)

    return entries, scanned, timed_out


def _score_entry(
    entry: Dict[str, Any],
    query: str,
    compiled_re: re.Pattern[str] | None,
    case_sensitive: bool,
) -> tuple[int, List[str]] | None:
    """Chấm điểm mức độ khớp của 1 trang với tên/từ khóa tìm kiếm."""
    fields = (
        ("id", entry.get("id", "")),
        ("aspx", entry.get("aspx", "")),
        ("controller", entry.get("controller", "")),
        ("v", entry.get("v", "")),
        ("e", entry.get("e", "")),
    )

    if compiled_re is not None:
        matched_in = [k for k, val in fields if val and compiled_re.search(val)]
        if not matched_in:
            return None
        score = 100 if ("id" in matched_in or "aspx" in matched_in) else (
            85 if "controller" in matched_in else 75
        )
        return score, matched_in

    q_raw = query.strip()
    q_cmp = _norm_key(q_raw, case_sensitive)
    q_fold = _norm_fold(q_raw)
    q_tokens = [tok for tok in re.split(r"\s+", q_fold) if tok]

    best_score = 0
    matched_in: List[str] = []

    for fname, fval in fields:
        if not fval:
            continue
        f_cmp = _norm_key(fval, case_sensitive)
        f_fold = _norm_fold(fval)
        f_score = 0

        if f_cmp == q_cmp or (not case_sensitive and f_fold == q_fold):
            if fname in ("id", "aspx"):
                f_score = 100
            elif fname == "controller":
                f_score = 95
            else:
                f_score = 92
        elif q_cmp in f_cmp:
            if fname in ("v", "e"):
                f_score = 86 if f_cmp.startswith(q_cmp) else 82
            elif fname in ("id", "aspx"):
                f_score = 80 if f_cmp.startswith(q_cmp) else 76
            else:
                f_score = 78 if f_cmp.startswith(q_cmp) else 74
        elif not case_sensitive and q_fold and q_fold in f_fold:
            if fname in ("v", "e"):
                f_score = 80 if f_fold.startswith(q_fold) else 76
            elif fname in ("id", "aspx"):
                f_score = 74
            else:
                f_score = 72
        elif not case_sensitive and len(q_tokens) > 1 and all(t in f_fold for t in q_tokens):
            f_score = 60 if fname in ("v", "e") else 55

        if f_score > 0:
            matched_in.append(fname)
            if f_score > best_score:
                best_score = f_score

    if not matched_in:
        # Khớp tổ hợp token rải trên nhiều trường (vd "ARTran hóa đơn")
        if not case_sensitive and len(q_tokens) > 1:
            combined = " ".join(_norm_fold(v) for _, v in fields if v)
            if all(t in combined for t in q_tokens):
                return 45, ["combined"]
        return None

    return best_score, matched_in


def search_pages(
    root_path: Path,
    project_root: str | None,
    query: str,
    regex: bool = False,
    case_sensitive: bool = False,
    max_results: int = 100,
    time_budget_seconds: float = 45.0,
    max_workers: int = 16,
    warnings: List[str] | None = None,
) -> Dict[str, Any]:
    """Tìm trang/menu (.aspx) theo tên tiếng Việt/Anh, mã trang (id) hoặc controller."""
    warn_list = list(warnings or [])
    q = (query or "").strip()
    if not q:
        return {
            "success": False,
            "error_code": "invalid_pattern",
            "message": "pattern (hoac symbol) la bat buoc khi mode='pages' — truyen ten menu, ma trang (id) hoac controller",
            "warnings": warn_list,
        }

    compiled_re: re.Pattern[str] | None = None
    if regex:
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            compiled_re = re.compile(q, flags)
        except re.error as ex:
            return {
                "success": False,
                "error_code": "invalid_regex",
                "message": f"Invalid regex pattern: {ex}",
                "warnings": warn_list,
            }

    proj_root = _resolve_project_root(root_path, project_root)
    gen = _detect_generation(proj_root)
    deadline = time.monotonic() + max(1.0, float(time_budget_seconds or 45.0))

    if gen == METADATA:
        source_type = "PageMetadata.xml"
        all_entries, total_scanned, timed_out = _scan_sp30_pages(
            proj_root, deadline, warn_list
        )
    else:
        source_type = "Main/*.aspx"
        all_entries, total_scanned, timed_out = _scan_legacy_pages(
            proj_root, deadline, max_workers, warn_list
        )

    scored: List[tuple[int, Dict[str, Any]]] = []
    for entry in all_entries:
        res = _score_entry(entry, q, compiled_re, case_sensitive)
        if res is None:
            continue
        score, matched_in = res
        scored.append((score, {**entry, "matched_in": matched_in}))

    scored.sort(
        key=lambda pair: (
            -pair[0],
            len(pair[1].get("v") or pair[1].get("id") or ""),
            (pair[1].get("id") or "").lower(),
        )
    )

    limit = max(1, int(max_results or 100))
    total_matched = len(scored)
    truncated = total_matched > limit
    pages_out = [item for _, item in scored[:limit]]

    if total_matched:
        status = "found"
    elif timed_out:
        status = "inconclusive"
    else:
        status = "not_found"

    return {
        "success": True,
        "status": status,
        "mode": "pages",
        "generation": gen,
        "source_type": source_type,
        "query": q,
        "total_pages_scanned": total_scanned,
        "total_matched": total_matched,
        "truncated": truncated,
        "timed_out": timed_out,
        "pages": pages_out,
        "warnings": warn_list,
    }
