"""Check khai báo sysfilterdeclares theo field lọc của Grid (không phải MultiGrid).

Field trong ``Controllers/Grid/*.xml`` có ``<query>&InsertCommandFilter;</query>``
(không xét ``allowFilter``) phải có dòng trong bảng ``sysfilterdeclares``
(database sys) với ``controller`` = tên file, ``name`` = tên field
(``%l`` đổi thành ``%2``). Thiếu -> warning.
DB sys không có bảng này -> không check. Không kết nối được DB -> skip_reason.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .check_legacy import (
    SEV_WARNING,
    _make_line_index,
    _set_diag,
    expand_fields_views,
    get_field_tags,
)

_FILTER_ENTITY = "InsertCommandFilter"
_FILTER_QUERY_RE = re.compile(r"<query>\s*&InsertCommandFilter;\s*</query>")
_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_REFERENCE_CONTROLLER = "CBTran"


def _blank_comments(content: str) -> str:
    """Xóa nội dung comment XML nhưng giữ nguyên số dòng."""
    return _COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), content)


def _filter_fields(content: str, entity_contents: Dict[str, str]) -> Dict[str, Tuple[str, int]]:
    """Dict<name khai báo (lower), (name khai báo, line)> của các field có query lọc."""
    # Giữ nguyên &InsertCommandFilter; khi expand để còn nhận diện được field
    entities = {k: v for k, v in entity_contents.items() if k != _FILTER_ENTITY}
    expanded = _blank_comments(expand_fields_views(_blank_comments(content), entities))
    line_at = _make_line_index(expanded)

    fields: Dict[str, Tuple[str, int]] = {}
    for f in get_field_tags(expanded):
        if not f["name"] or not _FILTER_QUERY_RE.search(f["block"]):
            continue
        name = f["name"].replace("%l", "%2")
        fields.setdefault(name.lower(), (name, line_at(f["index"])))
    return fields


def check_sysfilterdeclare_query(
    abs_path: str, content: str, entity_contents: Dict[str, str]
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Trả ``(diagnostics, skip_reason)``.

    Chỉ chạy cho file .xml trong Controllers\\Grid có field lọc —
    file khác trả ([], None) ngay, không đụng DB.
    """
    p = Path(abs_path)
    dir_path = str(p.parent).replace("\\", "/").lower()
    if "controllers/grid" not in dir_path:
        return [], None

    fields = _filter_fields(content, entity_contents)
    if not fields:
        return [], None

    from query_database.connection import get_connection_config
    from query_database.executor import execute_query

    conn = get_connection_config(abs_path, "sys")
    if not conn.get("success"):
        reason = conn.get("error") or conn.get("message") or "không resolve được connection sys"
        return [], str(reason)

    res = execute_query(
        conn["parsed"],
        "SELECT 1 WHERE OBJECT_ID('sysfilterdeclares') IS NOT NULL",
        max_rows=1,
    )
    if not res.get("success"):
        return [], f"query sysfilterdeclares lỗi: {res.get('error') or res.get('message')}"
    if not (res.get("result_sets") or [{}])[0].get("rows"):
        return [], None

    controller = p.stem
    res = execute_query(
        conn["parsed"],
        "SELECT name FROM sysfilterdeclares WHERE controller = ?",
        max_rows=5000,
        params=(controller,),
    )
    if not res.get("success"):
        return [], f"query sysfilterdeclares lỗi: {res.get('error') or res.get('message')}"

    rows = (res.get("result_sets") or [{}])[0].get("rows", [])
    declared = {str(r[0]).strip().lower() for r in rows if r[0] is not None}
    missing = [value for key, value in fields.items() if key not in declared]
    if not missing:
        return [], None

    names = ", ".join(name for name, _line in missing)
    return [
        _set_diag(
            missing[0][1],
            f"Thiếu {names} trong sysfilterdeclares (controller = '{controller}'), "
            f"cần khai báo thêm, hãy tham khảo controller chuẩn "
            f"controller = '{_REFERENCE_CONTROLLER}' để biết cách khai báo theo",
            len(content.split("\n")),
            SEV_WARNING,
        )
    ], None
