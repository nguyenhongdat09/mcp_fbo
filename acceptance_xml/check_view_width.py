"""Check tổng độ rộng cột của <view id="Dir"> (Dir/Filter).

Item đầu tiên của view là dãy width master (vd "120, 30, 70, 100, 230").
Cộng lại < 550 -> warning: UI sẽ không đúng chuẩn.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag

MIN_VIEW_WIDTH = 550


def check_view_dir_width(content: str) -> List[Dict[str, Any]]:
    """content: XML đã expand entity. Trả diagnostics (warning)."""
    diagnostics: List[Dict[str, Any]] = []
    line_at = _make_line_index(content)
    line_count = len(content.split("\n"))

    for vm in re.finditer(
        r'<view\b[^>]*?\bid\s*=\s*"Dir"[^>]*>[\s\S]*?</view>', content, re.IGNORECASE
    ):
        body = vm.group(0)
        # Item đầu tiên trong view là dãy width master (chỉ gồm số + dấu phẩy)
        for im in re.finditer(r'<item\b[^>]*?\bvalue\s*=\s*"([^"]*)"', body):
            seg = im.group(1).strip()
            if not re.match(r"^[\d,\s]+$", seg):
                break  # item đầu không phải dãy width -> view này bỏ qua
            widths = [int(s) for s in seg.split(",") if s.strip()]
            total = sum(widths)
            if widths and total < MIN_VIEW_WIDTH:
                diagnostics.append(
                    _set_diag(
                        line_at(vm.start() + im.start()),
                        f'Độ rộng đoạn "{seg}" (tổng {total}) thiếu {MIN_VIEW_WIDTH - total} — '
                        f'phải >= {MIN_VIEW_WIDTH} thì UI mới đúng chuẩn',
                        line_count,
                        SEV_WARNING,
                    )
                )
            break  # chỉ check item đầu tiên
    return diagnostics
