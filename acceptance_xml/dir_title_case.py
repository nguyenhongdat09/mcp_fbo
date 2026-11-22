"""Auto lowercase chữ cái đầu của ``v="..."`` trong <title> đầu tiên — chỉ Dir.

Port từ extension fbo-autocomplete (DirTitleCase/registerDirTitleCase.js):
FastBusiness render "Cập nhật " + title nên chữ đầu title phải viết thường
(v="giá bán", không phải v="Giá bán"). Chạy ngầm khi acceptance_xml xử lý
file Controllers\\Dir\\*.xml — giống cơ chế auto UTF-8 BOM.
"""

from __future__ import annotations

import re
from typing import Optional

_TITLE_RE = re.compile(r"<title\b[^>]*>", re.IGNORECASE)
_V_ATTR_RE = re.compile(r'\bv="([^"]*)"')


def is_dir_controller(file_path: str) -> bool:
    """File thuộc Controllers\\Dir\\*.xml (hỗ trợ cả UNC path)."""
    p = str(file_path or "").replace("\\", "/").lower()
    return p.endswith(".xml") and "/controllers/dir/" in p


def fix_dir_title_case(text: str) -> Optional[str]:
    """Trả text đã sửa, hoặc None khi không có gì cần sửa.

    Chỉ đụng <title> ĐẦU TIÊN (title của <dir>): attr ``v`` ở vị trí bất kỳ
    trong tag; ký tự đầu value viết hoa -> lowercase (unicode-aware).
    ``v="&Entity;"`` / ký tự không phải chữ -> None.
    """
    m_title = _TITLE_RE.search(text)
    if not m_title:
        return None
    m_v = _V_ATTR_RE.search(m_title.group(0))
    if not m_v or not m_v.group(1):
        return None
    c0 = m_v.group(1)[0]
    low = c0.lower()
    if low == c0:
        return None
    start = m_title.start() + m_v.start(1)
    return text[:start] + low + text[start + 1 :]
