"""Check đăng ký controller cho file *Approval.xml.

Filter/Grid file đuôi Approval.xml (vd Filter/HUTApproval.xml) phải được
khai báo controller name = tên file (bỏ .xml) trong:

- Controllers/Filter/Config/Initialize.xml : <controller name="HUTApproval" group="Aggregation.Approval"/>
- Controllers/Grid/Config/Aggregation.v    : <controller name="HUTApproval" description="..."/>

Thiếu -> warning (màn hình duyệt sẽ không nhận filter).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastbusiness_mcp.utils.file_utils import decode_bytes

SEV_WARNING = "warning"

# (đường dẫn tương đối từ Controllers root, gợi ý dòng khai báo)
_CONFIG_TARGETS = [
    (
        ("Filter", "Config", "Initialize.xml"),
        '<controller name="{name}" group="Aggregation.Approval"/>',
    ),
    (
        ("Grid", "Config", "Aggregation.v"),
        '<controller name="{name}" description="..."/>',
    ),
]


def _find_controllers_root(p: Path) -> Optional[Path]:
    """Lấy thư mục 'Controllers' chứa file (đi lên từ thư mục cha của file)."""
    for parent in p.parents:
        if parent.name.lower() == "controllers":
            return parent
    return None


def _is_registered(config_path: Path, name: str) -> Optional[bool]:
    """True/False nếu đọc được file config; None nếu file không có/không đọc được."""
    try:
        raw = config_path.read_bytes()
    except OSError:
        return None
    text, _enc = decode_bytes(raw)
    pattern = re.compile(
        r'<controller\b[^>]*\bname\s*=\s*"' + re.escape(name) + r'"',
        re.IGNORECASE,
    )
    return pattern.search(text) is not None


def check_approval_registration(abs_path: str) -> List[Dict[str, Any]]:
    """Trả list diagnostic warning cho file *Approval.xml chưa đăng ký.

    Chỉ áp dụng cho file .xml nằm dưới thư mục 'Controllers'; file khác trả [].
    """
    p = Path(abs_path)
    name = p.stem
    if not name.lower().endswith("approval"):
        return []

    root = _find_controllers_root(p)
    if root is None:
        return []

    diagnostics: List[Dict[str, Any]] = []
    for rel_parts, hint_line in _CONFIG_TARGETS:
        config_path = root.joinpath(*rel_parts)
        rel_display = "Controllers\\" + "\\".join(rel_parts)
        registered = _is_registered(config_path, name)
        if registered is None:
            diagnostics.append(
                {
                    "line": 1,
                    "severity": SEV_WARNING,
                    "message": (
                        f'Không tìm thấy "{rel_display}" — chưa kiểm tra được '
                        f'đăng ký controller "{name}"'
                    ),
                }
            )
        elif not registered:
            diagnostics.append(
                {
                    "line": 1,
                    "severity": SEV_WARNING,
                    "message": (
                        f'Controller "{name}" chưa đăng ký trong {rel_display} '
                        f'(thêm {hint_line.format(name=name)}) — màn hình duyệt sẽ không nhận'
                    ),
                }
            )
    return diagnostics
