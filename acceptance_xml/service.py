"""Service acceptance_xml — format XML + auto UTF-8 BOM + check legacy.

Port pipeline từ extension fbo-autocomplete (CheckLegacy + FormatXML +
Utf8BomHandler) sang MCP tool.

Flow per file: validate .xml -> resolve path -> đọc+decode ->
[format ghi đè nếu bật] -> [auto thêm UTF-8 BOM nếu UTF-8 no-BOM] ->
check legacy full -> JSON per-file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from fastbusiness_mcp.utils.file_utils import decode_bytes
from xml_fbograph.utils.any_path import resolve_any_path

from .auto_fix import auto_fix
from .bom import UTF8_BOM, ensure_utf8_bom, is_utf8_no_bom
from .check_approval_registration import check_approval_registration
from .check_information import check_information_columns
from .check_sysfilterdeclare import check_sysfilterdeclare
from .check_legacy import check_legacy, check_message_duplicates, classify_path
from .dir_title_case import fix_dir_title_case, is_dir_controller
from .entity_contents import get_entity_contents
from .xml_beautify import xml_beautify

_SEV_ORDER = {"error": 3, "warning": 2, "information": 1, "hint": 1}


def _split_paths(file_paths: Union[str, List[str], None]) -> List[str]:
    if not file_paths:
        return []
    if isinstance(file_paths, str):
        parts = file_paths.split(",")
    else:
        parts = []
        for item in file_paths:
            parts.extend(str(item).split(","))
    return [p.strip().strip('"').strip("'") for p in parts if p and p.strip()]


def _status_of(diagnostics: List[dict]) -> str:
    worst = 0
    for d in diagnostics:
        worst = max(worst, _SEV_ORDER.get(d.get("severity", "error"), 3))
    if worst >= 3:
        return "error"
    if worst >= 1:
        return "warning"
    return "ok"


def _dominant_eol(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf >= lf else "\n"


def _entity_error_diagnostics(abs_path: str, content: str) -> List[dict]:
    """Check entity (port get_xml_entities mode=checking): &name; chưa khai báo,
    SYSTEM entity trỏ file thiếu -> diagnostics gắn line trong content."""
    from check_things.service import check_entities

    res = check_entities([abs_path])
    diags: List[dict] = []
    for warn in res.get("warnings") or []:
        diags.append({"line": 1, "severity": "warning", "message": str(warn)})
    for err in res.get("errors") or []:
        name = (err.get("entity_name") or "").strip()
        line = 1
        if name:
            if err.get("type") == "missing_file":
                m = re.search(r"<!ENTITY\s+(?:%\s+)?" + re.escape(name) + r"\b", content)
            else:
                m = re.search(r"&" + re.escape(name) + r"\s*;", content)
            if not m:
                m = re.search(re.escape(name), content)
            if m:
                line = content.count("\n", 0, m.start()) + 1
        diags.append(
            {
                "line": line,
                "severity": "error",
                "message": err.get("message") or "Lỗi entity",
            }
        )
    return diags


def _process_one(
    path_str: str,
    do_format: bool,
    reference_file: str,
    indent_step,
    col_cache: Optional[dict] = None,
) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "file": path_str,
        "status": "error",
        "formatted": False,
        "changed": False,
        "bom_added": False,
        "title_fixed": False,
        "diagnostics": [],
    }

    # Resolve path (abs / relative / sticky project / UNC)
    resolved = resolve_any_path(path_str, reference_file)
    if not resolved.ok:
        err = resolved.error or {}
        result["status"] = "error"
        code = err.get("error_code") or "resolve_failed"
        msg = err.get("message") or {
            "path_not_found": f"File không tồn tại: {path_str}",
            "no_project_context": f"Path tương đối nhưng chưa có project context: {path_str}",
        }.get(code, f"Không resolve được path ({code}): {path_str}")
        if err.get("hint"):
            msg += f" — {err['hint']}"
        result["message"] = msg
        if err.get("tried"):
            result["tried"] = err["tried"]
        return result

    abs_path = resolved.abs_path
    result["file"] = abs_path

    p = Path(abs_path)
    try:
        raw = p.read_bytes()
    except OSError as e:
        result["message"] = f"Không đọc được file: {e}"
        return result
    if not raw:
        result["message"] = "File rỗng"
        return result

    # .aspx: chỉ check UTF-8 BOM — thiếu thì convert, không format/check legacy
    if p.suffix.lower() == ".aspx":
        return _process_aspx(result, p, raw)

    text, enc = decode_bytes(raw)
    needs_bom = is_utf8_no_bom(raw)

    # Auto lowercase chữ đầu <title v="..."> (chỉ Controllers\Dir) — chạy ngầm
    if is_dir_controller(abs_path):
        fixed = fix_dir_title_case(text)
        if fixed is not None:
            text = fixed
            result["title_fixed"] = True

    # Auto-fix ngầm: thêm <items style="Numeric"/>, xóa category/categoryIndex thừa
    kind_pre = classify_path(abs_path)
    auto_fixed: List[dict] = []
    if kind_pre in ("grid", "dir_filter"):
        try:
            text, auto_fixed = auto_fix(text, kind_pre, get_entity_contents(abs_path))
        except Exception as e:
            result["auto_fix_skipped"] = str(e)
    if auto_fixed:
        result["auto_fixed"] = auto_fixed
    text_modified = result["title_fixed"] or bool(auto_fixed)
    content_for_check = text

    # --- Format (ghi đè) nếu bật ---
    if do_format:
        try:
            formatted = xml_beautify(text, indent_step)
            eol = _dominant_eol(text)
            if eol != "\n":
                formatted = formatted.replace("\r\n", "\n").replace("\n", eol)
            target_enc = "utf-8-sig" if needs_bom else enc
            try:
                out_bytes = formatted.encode(target_enc)
            except LookupError:
                target_enc = "utf-8-sig"
                out_bytes = formatted.encode(target_enc)
            try:
                p.write_bytes(out_bytes)
                result["formatted"] = True
                result["changed"] = out_bytes != raw
                result["bom_added"] = needs_bom
            except OSError as e:
                result["format_error"] = f"Không ghi được file sau format: {e}"
            content_for_check = formatted
        except Exception as e:  # format lỗi -> vẫn check trên nội dung gốc
            result["format_error"] = f"Format thất bại: {e}"
    else:
        # Không format: ghi lại nếu title/auto-fix vừa sửa (kèm BOM nếu thiếu)
        if text_modified:
            target_enc = "utf-8-sig" if needs_bom else enc
            try:
                out_bytes = text.encode(target_enc)
            except LookupError:
                out_bytes = text.encode("utf-8-sig")
            try:
                p.write_bytes(out_bytes)
                result["changed"] = out_bytes != raw
                result["bom_added"] = needs_bom
            except OSError as e:
                result["title_fix_error"] = f"Không ghi được file sau sửa title/auto-fix: {e}"
        elif needs_bom:
            # Không format: auto BOM byte-level (chức năng ẩn)
            result["bom_added"] = ensure_utf8_bom(abs_path)

    # --- Check entity (port get_xml_entities mode=checking) — mọi file .xml ---
    entity_diags: List[dict] = []
    try:
        entity_diags = _entity_error_diagnostics(abs_path, content_for_check)
    except Exception as e:
        result["entity_check_skipped"] = str(e)

    # --- Check legacy (full) ---
    kind = classify_path(abs_path)
    norm = abs_path.replace("\\", "/").lower()
    is_message_xml = norm.endswith("/options/message.xml")

    if kind == "other" and not is_message_xml:
        result["diagnostics"] = entity_diags
        result["status"] = _status_of(entity_diags) if entity_diags else "skipped"
        result["message"] = (
            "File .xml không nằm trong Controllers\\{Dir,Grid,Filter} — "
            "chỉ check entity (bỏ qua check legacy)"
            + (", đã format/BOM nếu bật" if do_format or result["bom_added"] else "")
        )
        return result

    try:
        if is_message_xml and kind == "other":
            diags = check_message_duplicates(content_for_check)
        else:
            entity_contents = get_entity_contents(abs_path)
            diags = check_legacy(abs_path, content_for_check, entity_contents)
            try:
                info_diags, skip_reason = check_information_columns(
                    abs_path, content_for_check, entity_contents, col_cache
                )
                diags += info_diags
                if skip_reason:
                    result["information_check_skipped"] = skip_reason
            except Exception as e:
                result["information_check_skipped"] = str(e)
            try:
                diags += check_approval_registration(abs_path)
            except Exception as e:
                result["approval_check_skipped"] = str(e)
            try:
                sf_diags, sf_skip = check_sysfilterdeclare(abs_path, content_for_check)
                diags += sf_diags
                if sf_skip:
                    result["sysfilter_check_skipped"] = sf_skip
            except Exception as e:
                result["sysfilter_check_skipped"] = str(e)
    except Exception as e:
        result["diagnostics"] = entity_diags
        result["status"] = _status_of(entity_diags) if entity_diags else "error"
        result["message"] = f"Check legacy thất bại: {e}"
        return result

    result["diagnostics"] = entity_diags + diags
    result["status"] = _status_of(result["diagnostics"])
    return result


def _process_aspx(result: Dict[str, Any], p: Path, raw: bytes) -> Dict[str, Any]:
    """.aspx: chỉ check UTF-8 BOM — chưa đúng thì decode + ghi lại utf-8-sig."""
    if raw[:3] == UTF8_BOM:
        result["status"] = "ok"
        return result
    text, enc = decode_bytes(raw)
    try:
        p.write_bytes(text.encode("utf-8-sig"))
        result["status"] = "ok"
        result["bom_added"] = True
        result["changed"] = True
        result["encoding"] = enc
    except OSError as e:
        result["message"] = f"Không ghi được file khi chuyển UTF-8 BOM: {e}"
    return result


def acceptance_xml(
    file_paths: Union[str, List[str]],
    format: Optional[bool] = None,
    reference_file: str = "",
    format_in_acceptance_default: bool = False,
    indent_step=4,
) -> Dict[str, Any]:
    """Format (tuỳ config/param) + auto UTF-8 BOM + check legacy cho 1..n file .xml.

    - file_paths: 1 path hoặc CSV nhiều path (hoặc list).
    - format: True/False override; None -> theo config format_in_acceptance.
    - File không phải .xml -> invalid_files, vẫn xử lý file còn lại.
    """
    do_format = format_in_acceptance_default if format is None else bool(format)

    results: List[Dict[str, Any]] = []
    invalid_files: List[Dict[str, str]] = []

    col_cache: Dict[tuple, Any] = {}
    seen: set[str] = set()
    for raw_entry in _split_paths(file_paths):
        key = raw_entry.lower()
        if key in seen:
            continue
        seen.add(key)

        if Path(raw_entry).suffix.lower() not in (".xml", ".aspx"):
            invalid_files.append(
                {"input": raw_entry, "reason": "Không phải file .xml/.aspx — chỉ chấp nhận .xml, .aspx"}
            )
            results.append(
                {
                    "file": raw_entry,
                    "status": "invalid",
                    "formatted": False,
                    "changed": False,
                    "bom_added": False,
                    "diagnostics": [],
                    "message": "Không phải file .xml/.aspx — chỉ chấp nhận .xml, .aspx",
                }
            )
            continue

        results.append(_process_one(raw_entry, do_format, reference_file, indent_step, col_cache))

    counts = {"total": len(results), "ok": 0, "warning": 0, "error": 0,
              "skipped": 0, "invalid": 0, "formatted": 0, "bom_added": 0, "auto_fixed": 0}
    for r in results:
        st = r.get("status", "error")
        counts[st] = counts.get(st, 0) + 1
        if r.get("formatted"):
            counts["formatted"] += 1
        if r.get("bom_added"):
            counts["bom_added"] += 1
        if r.get("auto_fixed"):
            counts["auto_fixed"] += len(r["auto_fixed"])

    return {
        "success": True,
        "format_enabled": do_format,
        "summary": counts,
        "invalid_files": invalid_files,
        "results": results,
    }
