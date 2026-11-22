"""Check cột lookup trong attribute ``information="col$object.col[%l]"`` của <items>.

Cú pháp nội bộ FBO: <items ... information="ma_kv$dmsdmkv.ten_kv%l"> nghĩa là
field ``ma_kv`` lookup object ``dmsdmkv`` (bảng hoặc view), cần các cột
``ma_kv``, ``ten_kv`` — và thêm ``ten_kv2`` vì hậu tố ``%l`` (đa ngôn ngữ).
Không có ``%l`` thì chỉ check ``ma_kv``, ``ten_kv``.

Check trên DB app (sys.columns, phủ cả table lẫn view). Mỗi object query 1
lần, cache dùng chung giữa các file trong cùng 1 call acceptance_xml.
Thiếu object/cột -> warning nêu rõ cột nào cần sửa.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from query_database.connection import get_connection_config
from query_database.executor import execute_query

from .check_legacy import (
    SEV_WARNING,
    _make_line_index,
    _set_diag,
    expand_fields_views,
    get_field_tags,
)

_INFO_RE = re.compile(r'\binformation\s*=\s*[\'"]([^\'"]+)[\'"]', re.IGNORECASE)
_IDENT_RE = re.compile(r"^\w+$")
_LOCALIZED_SUFFIX = "%l"


def parse_information(value: str) -> Optional[Tuple[str, str, List[str]]]:
    """Parse ``information="ma_kv$dmsdmkv.ten_kv%l"``.

    Trả ``(key_col, object_name, [cols_cần_check])``:
    - key_col = phần trước ``$`` (cột key trong object lookup).
    - object_name = giữa ``$`` và ``.`` đầu tiên (bảng hoặc view).
    - cols = [key_col] + các cột sau ``.`` (tách ``,"``; hậu tố ``%l``
      bung thành ``col`` + ``col2``).

    Trả None khi: value rỗng / chứa ``&entity;`` / không có ``$`` /
    phần nào không phải identifier thuần (vd ``dvt#``, ``m81$%Partition``).
    """
    v = (value or "").strip()
    if not v or "&" in v or "$" not in v:
        return None
    key_col, right = v.split("$", 1)
    key_col = key_col.strip()
    if "." not in right or not _IDENT_RE.match(key_col):
        return None
    obj, cols_spec = right.split(".", 1)
    obj = obj.strip()
    if not _IDENT_RE.match(obj):
        return None

    cols: List[str] = [key_col]
    for part in cols_spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part.endswith(_LOCALIZED_SUFFIX):
            base = part[: -len(_LOCALIZED_SUFFIX)]
            if not _IDENT_RE.match(base):
                return None
            cols += [base, base + "2"]
        else:
            if not _IDENT_RE.match(part):
                return None
            cols.append(part)

    return key_col, obj, list(dict.fromkeys(cols))


def _fetch_columns(parsed_conn: Dict[str, str], object_name: str) -> Optional[Set[str]]:
    """Tên cột (lower) của table/view; None khi object không tồn tại / query lỗi."""
    sql = (
        "SELECT c.name FROM sys.columns c "
        "JOIN sys.objects o ON o.object_id = c.object_id "
        "WHERE o.name = ?"
    )
    res = execute_query(parsed_conn, sql, max_rows=2000, params=(object_name,))
    if not res.get("success"):
        return None
    rows = (res.get("result_sets") or [{}])[0].get("rows", [])
    if not rows:
        return None
    return {str(r[0]).lower() for r in rows}


def check_information_columns(
    abs_path: str,
    content: str,
    entity_contents: Dict[str, str],
    col_cache: Optional[Dict[Tuple[str, str], Optional[Set[str]]]] = None,
) -> Tuple[List[dict], Optional[str]]:
    """Check các ``information`` trong <items> của <field> có cột đúng trong DB.

    Trả ``(diagnostics, skip_reason)`` — ``skip_reason`` khác None khi không
    kết nối được DB (check bị bỏ qua, không phải lỗi file).
    """
    expanded = expand_fields_views(content, entity_contents)
    line_at = _make_line_index(expanded)
    line_count = len(expanded.split("\n"))

    targets: List[dict] = []
    for f in get_field_tags(expanded):
        for m in _INFO_RE.finditer(f["block"]):
            parsed = parse_information(m.group(1))
            if not parsed:
                continue
            key_col, obj, cols = parsed
            targets.append(
                {
                    "field": f["name"],
                    "line": line_at(f["index"]),
                    "value": m.group(1),
                    "object": obj,
                    "cols": cols,
                }
            )
    if not targets:
        return [], None

    conn = get_connection_config(abs_path, "app")
    if not conn.get("success"):
        reason = conn.get("error") or conn.get("message") or "không resolve được connection"
        return [], str(reason)
    parsed_conn = conn["parsed"]
    db_key = f"{parsed_conn.get('server', '')}/{parsed_conn.get('database', '')}"

    cache = col_cache if col_cache is not None else {}
    diagnostics: List[dict] = []
    for t in targets:
        cache_key = (db_key, t["object"].lower())
        if cache_key not in cache:
            cache[cache_key] = _fetch_columns(parsed_conn, t["object"])
        cols_db = cache[cache_key]
        if cols_db is None:
            diagnostics.append(
                _set_diag(
                    t["line"],
                    f'Field "{t["field"]}": information="{t["value"]}" — object "{t["object"]}" '
                    f"không tồn tại trong DB (hoặc không đọc được cột)",
                    line_count,
                    SEV_WARNING,
                )
            )
            continue
        missing = [c for c in t["cols"] if c.lower() not in cols_db]
        if missing:
            diagnostics.append(
                _set_diag(
                    t["line"],
                    f'Field "{t["field"]}": information="{t["value"]}" — object "{t["object"]}" '
                    f'thiếu cột: {", ".join(missing)} — sửa lại information đúng tên cột',
                    line_count,
                    SEV_WARNING,
                )
            )
    return diagnostics, None
