"""Check hai chiều giữa <category index="N"> và field categoryIndex="N" (Dir/Filter).

- Field khai categoryIndex="N" (trừ "-1" = footer mặc định) mà không có
  <category index="N"> trong <categories> -> warning.
- <category index="N"> đã khai mà không có field nào categoryIndex="N" -> warning.
- <categories> còn entity chưa resolve (&xxx;) -> bỏ qua, không kết luận.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag, get_field_tags

_ENTITY_LEFT_RE = re.compile(r"&(?!gt;|lt;|amp;|quot;|apos;)[\w.]+;")


def check_category_index(content: str) -> List[Dict[str, Any]]:
    """content: XML đã expand entity trong <fields>/<views>. Trả diagnostics."""
    line_count = len(content.split("\n"))
    line_at = _make_line_index(content)
    diagnostics: List[Dict[str, Any]] = []

    cat_blocks = re.findall(r"<categories>[\s\S]*?</categories>", content, re.IGNORECASE)
    if any(_ENTITY_LEFT_RE.search(b) for b in cat_blocks):
        return diagnostics

    cat_index_line: Dict[str, int] = {}
    for m in re.finditer(
        r'<category\b[^>]*?\bindex\s*=\s*"(-?\d+)"[^>]*>', content, re.IGNORECASE
    ):
        cat_index_line.setdefault(m.group(1), line_at(m.start()))
    cat_indexes = set(cat_index_line)

    used_indexes: set[str] = set()
    for f in get_field_tags(content):
        ci = re.search(r'\bcategoryIndex\s*=\s*"(-?\d+)"', f["tag"], re.IGNORECASE)
        if not ci:
            continue
        used_indexes.add(ci.group(1))
        if ci.group(1) == "-1":
            continue
        if ci.group(1) not in cat_indexes:
            diagnostics.append(
                _set_diag(
                    line_at(f["index"]),
                    f'Field "{f["name"]}" categoryIndex="{ci.group(1)}" không khớp <category index> nào trong view',
                    line_count,
                    SEV_WARNING,
                )
            )

    for idx, line in cat_index_line.items():
        if idx not in used_indexes:
            diagnostics.append(
                _set_diag(
                    line,
                    f'<category index="{idx}"> đã khai báo nhưng không có field nào categoryIndex="{idx}"',
                    line_count,
                    SEV_WARNING,
                )
            )

    return diagnostics
