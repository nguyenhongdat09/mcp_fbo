"""Check khai báo sysfilterdeclares (DB sys) cho file Grid đuôi MultiGrid.

File ``Controllers/Grid/*MultiGrid.xml`` phải có dòng trong bảng
``sysfilterdeclares`` (database sys) với ``controller`` = tên trong
``<!ENTITY Controller "'HUTAdvanceMultiGrid'">``. Thiếu -> warning.
Không kết nối được DB -> bỏ qua (skip_reason), không phải lỗi file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .check_legacy import SEV_WARNING, _set_diag

_ENTITY_CONTROLLER_RE = re.compile(
    r'<!ENTITY\s+Controller\s+"\'([^\']+)\'"', re.IGNORECASE
)


def _extract_controller(content: str, fallback: str) -> Tuple[str, int]:
    """Tên controller từ <!ENTITY Controller "'Name'"> + line; fallback = tên file."""
    m = _ENTITY_CONTROLLER_RE.search(content)
    if m:
        return m.group(1), content.count("\n", 0, m.start()) + 1
    return fallback, 1


def is_multigrid_file(abs_path: str) -> bool:
    """File trong Controllers\\Grid có tên đuôi MultiGrid."""
    p = Path(abs_path)
    dir_path = str(p.parent).replace("\\", "/").lower()
    return "controllers/grid" in dir_path and p.stem.lower().endswith("multigrid")


def check_sysfilterdeclare(
    abs_path: str, content: str
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Trả ``(diagnostics, skip_reason)``.

    Chỉ chạy cho file .xml trong Controllers\\Grid có tên đuôi MultiGrid —
    file khác trả ([], None) ngay, không đụng DB.
    """
    if not is_multigrid_file(abs_path):
        return [], None

    controller, line = _extract_controller(content, Path(abs_path).stem)

    from query_database.connection import get_connection_config
    from query_database.executor import execute_query

    conn = get_connection_config(abs_path, "sys")
    if not conn.get("success"):
        reason = conn.get("error") or conn.get("message") or "không resolve được connection sys"
        return [], str(reason)

    res = execute_query(
        conn["parsed"],
        "SELECT 1 FROM sysfilterdeclares WHERE controller = ?",
        max_rows=1,
        params=(controller,),
    )
    if not res.get("success"):
        return [], f"query sysfilterdeclares lỗi: {res.get('error') or res.get('message')}"

    rows = (res.get("result_sets") or [{}])[0].get("rows", [])
    if rows:
        return [], None

    return [
        _set_diag(
            line,
            f'Chưa khai báo điều kiện lọc cho bảng sysfilterdeclares trong db sys '
            f'(thiếu controller = \'{controller}\'). Tham khảo '
            f"select * from sysfilterdeclares where controller like '%Multi%' "
            f"để biết cách khai báo cho {controller}",
            len(content.split("\n")),
            SEV_WARNING,
        )
    ], None
