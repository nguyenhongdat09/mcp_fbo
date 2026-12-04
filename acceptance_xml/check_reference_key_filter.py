"""Check setReferenceKeyFilter cho các field AutoComplete/Lookup có {$%c[field]} (Filter/Dir).

Áp dụng cho Controllers\\Filter và Controllers\\Dir:
- Flat toàn bộ entity bằng find_entity_by_xml.facade.expand_entity_refs trước khi đọc.
- Dò vào <items style="AutoComplete" .../> hoặc <items style="Lookup" .../> trong mỗi <field>.
- Bóc thuộc tính key và check, nhận diện pattern {$%c[field_ref]} (bỏ qua self-reference và field có hidden="true").
- Nếu field chính có hidden="true" thì cũng bỏ qua.
- Nếu có, kiểm tra trong toàn bộ XML đã flat (đã bỏ comment XML) xem có gọi
  setReferenceKeyFilter('<field_chinh>') hay chưa.
- Nếu thiếu: trả warning kèm hướng dẫn khai báo hàm onChange gọi setReferenceKeyFilter.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from find_entity_by_xml.facade import expand_entity_refs

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag, classify_path

_XML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_FIELDS_BLOCK_RE = re.compile(r"<fields\b[^>]*>([\s\S]*?)</fields>", re.IGNORECASE)
_FIELD_BLOCK_RE = re.compile(r"<field\b[^>]*?(?:/>|>[\s\S]*?</field>)", re.IGNORECASE)
_FIELD_OPEN_RE = re.compile(r"^<field\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*(?:/)?>", re.IGNORECASE)
_ITEMS_OPEN_RE = re.compile(r"<items\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*(?:/)?>", re.IGNORECASE)
_REF_FIELD_RE = re.compile(r"\{\$%c\[([^\]]+)\]\}", re.IGNORECASE)

_TARGET_STYLES = {"autocomplete", "lookup"}


def _get_attr(tag: str, name: str) -> Optional[str]:
    m = re.search(
        r"\b" + re.escape(name) + r'\s*=\s*(?:"([^"]*)"|\'([^\']*)\')',
        tag,
        re.IGNORECASE,
    )
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


def _extract_ref_fields(field_block: str, field_name: str) -> List[str]:
    """Trả danh sách field tham chiếu trong {$%c[...]} từ key/check của <items AutoComplete/Lookup>."""
    seen: set[str] = set()
    refs: List[str] = []
    field_low = field_name.lower()

    for im in _ITEMS_OPEN_RE.finditer(field_block):
        tag = im.group(0)
        style = (_get_attr(tag, "style") or "").strip().lower()
        if style not in _TARGET_STYLES:
            continue

        for attr_name in ("key", "check"):
            attr_val = _get_attr(tag, attr_name)
            if not attr_val:
                continue
            for rm in _REF_FIELD_RE.finditer(attr_val):
                ref_name = rm.group(1).strip()
                ref_low = ref_name.lower()
                if not ref_name or ref_low == field_low or ref_low in seen:
                    continue
                seen.add(ref_low)
                refs.append(ref_name)

    return refs


def _has_set_reference_key_filter(flat_clean: str, field_name: str) -> bool:
    """Kiểm tra toàn bộ XML đã flat (bỏ comment) có setReferenceKeyFilter('<field_name>') không."""
    pattern = (
        r"\bsetReferenceKeyFilter\s*\(\s*['\"](?i:"
        + re.escape(field_name)
        + r")['\"]\s*(?:,|\))"
    )
    return re.search(pattern, flat_clean) is not None


def _find_field_line(content: str, field_name: str, line_at) -> int:
    m = re.search(
        r"<field\b[^>]*\bname\s*=\s*['\"]" + re.escape(field_name) + r"['\"]",
        content,
        re.IGNORECASE,
    )
    if m:
        return line_at(m.start())
    return 1


def _build_warning_message(field_name: str, ref_fields: List[str]) -> str:
    ref_list = ", ".join(ref_fields)
    return (
        f"Trường {field_name} cần được reload lại khi các trường tham chiếu đến nó ({ref_list}) "
        f"thay đổi value nên cần setReferenceKeyFilter('{field_name}'). "
        f"Vui lòng khai báo dạng theo ví dụ:\n"
        f"function onChange$Form$FieldRefName(o) {{\n"
        f"  var f = o.parentForm;\n"
        f"  f.setReferenceKeyFilter('{field_name}');\n"
        f"}}"
    )


def check_reference_key_filter(abs_path: str, content: str) -> List[Dict[str, Any]]:
    """Kiểm tra field AutoComplete/Lookup có {$%c[...]} đã khai báo setReferenceKeyFilter chưa."""
    if classify_path(abs_path) != "dir_filter":
        return []

    try:
        flat_text = expand_entity_refs(content, abs_path)
    except Exception:
        flat_text = content

    flat_clean = _XML_COMMENT_RE.sub("", flat_text)

    diagnostics: List[Dict[str, Any]] = []
    line_at = _make_line_index(content)
    line_count = len(content.split("\n"))
    checked_fields: set[str] = set()

    parsed_fields: List[tuple[str, str]] = []
    hidden_fields: set[str] = set()

    for fb in _FIELDS_BLOCK_RE.finditer(flat_clean):
        for fm in _FIELD_BLOCK_RE.finditer(fb.group(1)):
            block = fm.group(0)
            om = _FIELD_OPEN_RE.match(block)
            open_tag = om.group(0) if om else block

            name = (_get_attr(open_tag, "name") or "").strip()
            if not name:
                continue
            if (_get_attr(open_tag, "hidden") or "").strip().lower() == "true":
                hidden_fields.add(name.lower())
            parsed_fields.append((name, block))

    for name, block in parsed_fields:
        name_low = name.lower()
        if name_low in checked_fields or name_low in hidden_fields:
            continue

        ref_fields = [
            ref for ref in _extract_ref_fields(block, name)
            if ref.lower() not in hidden_fields
        ]
        if not ref_fields:
            continue

        checked_fields.add(name_low)
        if _has_set_reference_key_filter(flat_clean, name):
            continue

        line_num = _find_field_line(content, name, line_at)
        msg = _build_warning_message(name, ref_fields)
        diagnostics.append(_set_diag(line_num, msg, line_count, SEV_WARNING))

    return diagnostics
