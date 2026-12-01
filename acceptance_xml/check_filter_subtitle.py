"""Check placeholder %... trong <subTitle> của Grid tương ứng với Filter báo cáo.

Khi file nằm trong Controllers\\Filter\\*.xml và có <command event="Processing">:
- Flat entity của Filter XML (bằng find_entity_by_xml.facade.expand_entity_refs)
- Cắt tên file (vd zcktcthtttbill.xml -> zcktcthtttbill)
- Tìm file Controllers\\Grid\\<stem>.xml và flat entity (bằng find_entity_by_xml.facade.flat_xml)
- Đọc <subTitle v="..." e="..."> của Grid, trích các placeholder %... (vd %d1, %d2, %s)
- Nếu placeholder nào không xuất hiện trong Filter XML đã flat:
  trả warning kèm đoạn code mẫu on$Filter$ResponseComplete để agent bổ sung nhanh.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from find_entity_by_xml.facade import expand_entity_refs, flat_xml

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag

_XML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_PROCESSING_CMD_RE = re.compile(
    r'<command\b[^>]*\bevent\s*=\s*["\']Processing["\']', re.IGNORECASE
)
_SUBTITLE_TAG_RE = re.compile(r"<subTitle\b([^>]*)>", re.IGNORECASE)
_ATTR_VE_RE = re.compile(
    r'\b(?:v|e)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE
)
_PLACEHOLDER_RE = re.compile(r"%[A-Za-z0-9_]+")
_SCRIPT_TAG_RE = re.compile(r"<script\b", re.IGNORECASE)

_SAMPLE_RESPONSE_COMPLETE = (
    "function active$VoucherFilter$(sender) {\n"
    "  sender.add_onResponseComplete(on$Filter$ResponseComplete);\n"
    "}\n"
    "function close$VoucherFilter$(sender) {\n"
    "  try {sender.remove_onResponseComplete(on$Filter$ResponseComplete);} catch (ex) {}\n"
    "}\n"
    "function on$Filter$ResponseComplete(sender, e) {\n"
    "  var f = e.object, context = e.type.Context, result = e.type.Result;\n"
    "  switch (context) {\n"
    "    case 'Checking':\n"
    "      var g = f.grid, d1 = f.getItem('ngay_tu').value, d2 = f.getItem('ngay_den').value;\n"
    "      g._alterTitle = [null, [['%d1', d1, true], ['%d2', d2, true]]];\n"
    "      break;\n"
    "    default:\n"
    "      break;\n"
    "  }\n"
    "}"
)


def is_filter_controller(file_path: str) -> bool:
    """File thuộc Controllers\\Filter\\*.xml (hỗ trợ cả UNC path)."""
    p = "/" + str(file_path or "").replace("\\", "/").lstrip("/").lower()
    return p.endswith(".xml") and "/controllers/filter/" in p


def _find_controllers_root(p: Path) -> Optional[Path]:
    for parent in p.parents:
        if parent.name.lower() == "controllers":
            return parent
    return None


def _extract_subtitle_placeholders(grid_text: str) -> List[str]:
    """Trích các placeholder %... (không trùng, giữ thứ tự) từ <subTitle> của Grid."""
    clean = _XML_COMMENT_RE.sub("", grid_text)
    seen: set[str] = set()
    placeholders: List[str] = []
    for tag_m in _SUBTITLE_TAG_RE.finditer(clean):
        attrs = tag_m.group(1)
        for attr_m in _ATTR_VE_RE.finditer(attrs):
            val = attr_m.group(1) if attr_m.group(1) is not None else (attr_m.group(2) or "")
            for ph_m in _PLACEHOLDER_RE.finditer(val):
                ph = ph_m.group(0)
                if ph not in seen:
                    seen.add(ph)
                    placeholders.append(ph)
    return placeholders


def _flat_filter_content(abs_path: str, content: str) -> str:
    try:
        return expand_entity_refs(content, abs_path)
    except Exception:
        return content


def _flat_grid_file(grid_path: Path) -> str:
    if not grid_path.is_file():
        return ""
    try:
        return flat_xml(str(grid_path))
    except Exception:
        return ""


def check_filter_subtitle(abs_path: str, content: str) -> List[Dict[str, Any]]:
    """Kiểm tra placeholder %... trong Grid\\<stem>.xml <subTitle> có trong Filter\\<stem>.xml chưa."""
    if not is_filter_controller(abs_path):
        return []

    flat_filter = _flat_filter_content(abs_path, content)
    filter_clean = _XML_COMMENT_RE.sub("", flat_filter)
    if _PROCESSING_CMD_RE.search(filter_clean) is None:
        return []

    p = Path(abs_path)
    root = _find_controllers_root(p)
    if root is None:
        return []

    grid_text = _flat_grid_file(root / "Grid" / f"{p.stem}.xml")
    if not grid_text:
        return []

    placeholders = _extract_subtitle_placeholders(grid_text)
    if not placeholders:
        return []

    missing = [
        ph
        for ph in placeholders
        if re.search(re.escape(ph) + r"(?![A-Za-z0-9_])", filter_clean) is None
    ]
    if not missing:
        return []

    line_at = _make_line_index(content)
    line_count = len(content.split("\n"))
    target_m = _SCRIPT_TAG_RE.search(content) or _PROCESSING_CMD_RE.search(content)
    line_num = line_at(target_m.start()) if target_m else 1

    missing_str = ", ".join(missing)
    msg = (
        f"Grid\\{p.stem}.xml có <subTitle> chứa placeholder ({missing_str}) "
        f"nhưng Filter\\{p.name} chưa khai báo trong _alterTitle / on$Filter$ResponseComplete. "
        f"Cần bổ sung xử lý theo mẫu:\n{_SAMPLE_RESPONSE_COMPLETE}"
    )
    return [_set_diag(line_num, msg, line_count, SEV_WARNING)]
