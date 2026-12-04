"""Check độ rộng hiển thị của các field trong <view id="Dir"> (Filter/Dir).

Áp dụng cho Controllers\\Filter và Controllers\\Dir:
- Flat toàn bộ entity bằng find_entity_by_xml.facade.expand_entity_refs trước khi đọc.
- Bỏ qua field có hidden="true".
- Các rule độ rộng:
  - dataFormatString="#0"              -> dạng kỳ, bắt buộc = 30 (thiếu/thừa đều cảnh báo)
  - dataFormatString="###0"            -> dạng năm, bắt buộc = 100 (thiếu/thừa đều cảnh báo)
  - dataFormatString="@datetimeFormat" -> dạng ngày, bắt buộc = 100 (thiếu/thừa đều cảnh báo)
  - <items style="Lookup" .../>        -> cảnh báo nếu độ rộng < 450
  - <items style="AutoComplete" .../>  -> độ rộng 100..200 (cảnh báo nếu < 100 hoặc > 200)
  - <items style="Mask"/> / <items style="CheckBox"/> / type="Boolean"
                                       -> mặc định = 30, cảnh báo nếu độ rộng > 30
  - Field thường (ngoài các case trên) -> cảnh báo nếu độ rộng < 100
- Trong <view id="Dir">, tính tổng độ rộng các cột mà [field] chiếm theo pattern 1/0/-
  (dùng columns của <category index="..."> tương ứng với categoryIndex của field, hoặc
  dãy width master ở <item> đầu tiên của view).
- Cảnh báo (warning) kèm nhắc dùng /fbo-ui-design-view-field để thiết kế lại.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from find_entity_by_xml.facade import expand_entity_refs

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag, classify_path

_XML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_FIELDS_BLOCK_RE = re.compile(r"<fields\b[^>]*>([\s\S]*?)</fields>", re.IGNORECASE)
_FIELD_BLOCK_RE = re.compile(r"<field\b[^>]*?(?:/>|>[\s\S]*?</field>)", re.IGNORECASE)
_FIELD_OPEN_RE = re.compile(r"^<field\b[^>]*?(?:/)?>", re.IGNORECASE)
_ITEMS_STYLE_RE = re.compile(
    r'<items\b[^>]*?\bstyle\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE
)
_HANDLE_REF_RE = re.compile(r"<handle\b[^>]*\breference\s*=", re.IGNORECASE)
_HEADER_TAG_RE = re.compile(r"<header\b[^>]*>", re.IGNORECASE)
_VIEW_DIR_RE = re.compile(
    r'<view\b[^>]*?\bid\s*=\s*["\']Dir["\'][^>]*>([\s\S]*?)</view>', re.IGNORECASE
)
_CATEGORY_TAG_RE = re.compile(r"<category\b([^>]*)>", re.IGNORECASE)
_ITEM_VALUE_RE = re.compile(
    r'<item\b[^>]*?\bvalue\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE
)
_BARE_FIELD_RE = re.compile(r"^\[([^\].]+)\]$")

# dataFormatString (lowercase) -> (required_width, label_vi)
_EXACT_FORMAT_RULES: Dict[str, Tuple[int, str]] = {
    "#0": (30, "kỳ"),
    "###0": (100, "năm"),
    "@datetimeformat": (100, "ngày"),
}

_LOOKUP_MIN_WIDTH = 450
_AUTOCOMPLETE_MIN_WIDTH = 100
_AUTOCOMPLETE_MAX_WIDTH = 200
_COMPACT_MAX_WIDTH = 30
_DEFAULT_MIN_WIDTH = 100


@dataclass(frozen=True)
class _FieldRule:
    kind: str  # "exact" | "min" | "max" | "range" | "min_default"
    target_width: int
    desc: str
    category_index: Optional[int]
    max_width: Optional[int] = None


def _get_attr(tag: str, name: str) -> Optional[str]:
    m = re.search(
        r"\b" + re.escape(name) + r'\s*=\s*(?:"([^"]*)"|\'([^\']*)\')',
        tag,
        re.IGNORECASE,
    )
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


def _parse_widths(raw: str) -> Optional[List[int]]:
    seg = raw.strip()
    if not seg or not re.match(r"^[\d,\s]+$", seg):
        return None
    return [int(s) for s in seg.split(",") if s.strip()]


def _collect_field_rules(flat_clean: str) -> Dict[str, _FieldRule]:
    """Trả map field_name -> _FieldRule cho các field cần check độ rộng."""
    rules: Dict[str, _FieldRule] = {}
    for fb in _FIELDS_BLOCK_RE.finditer(flat_clean):
        for fm in _FIELD_BLOCK_RE.finditer(fb.group(1)):
            block = fm.group(0)
            om = _FIELD_OPEN_RE.match(block)
            open_tag = om.group(0) if om else block

            hidden = _get_attr(open_tag, "hidden")
            if hidden and hidden.strip().lower() == "true":
                continue
            if _HANDLE_REF_RE.search(block):
                continue

            name = _get_attr(open_tag, "name")
            if not name:
                continue
            field_name = name.strip()

            # Bỏ qua trường hợp đặc biệt: ma_nt có <header v="Mã nt" e="Currency">
            if field_name.lower() == "ma_nt":
                hm = _HEADER_TAG_RE.search(block)
                if hm:
                    hv = (_get_attr(hm.group(0), "v") or "").strip()
                    he = (_get_attr(hm.group(0), "e") or "").strip()
                    if hv == "Mã nt" and he == "Currency":
                        continue

            cat_raw = _get_attr(open_tag, "categoryIndex")
            cat_idx: Optional[int] = None
            if cat_raw is not None and cat_raw.strip().lstrip("-").isdigit():
                cat_idx = int(cat_raw.strip())

            # 1) dataFormatString exact rules (#0, ###0, @datetimeFormat)
            fmt = _get_attr(open_tag, "dataFormatString")
            field_type = (_get_attr(open_tag, "type") or "").strip()
            field_type_low = field_type.lower()
            if fmt and fmt.strip().lower() in _EXACT_FORMAT_RULES:
                req_w, label = _EXACT_FORMAT_RULES[fmt.strip().lower()]
                rules[field_name] = _FieldRule(
                    kind="exact",
                    target_width=req_w,
                    desc=f'dạng {label}, dataFormatString="{fmt.strip()}"',
                    category_index=cat_idx,
                )
                continue

            # 1b) Field ky (Kỳ/Tháng) hoặc nam (Năm) có type Int32/Decimal nhưng chưa khai dataFormatString
            if not fmt and field_type_low in ("int32", "decimal") and field_name.lower() in ("ky", "nam"):
                hm = _HEADER_TAG_RE.search(block)
                hv = (_get_attr(hm.group(0), "v") or "").strip().lower() if hm else ""
                if field_name.lower() == "ky" and hv in ("kỳ", "tháng"):
                    rules[field_name] = _FieldRule(
                        kind="exact",
                        target_width=30,
                        desc='dạng kỳ, dataFormatString="#0"',
                        category_index=cat_idx,
                    )
                    continue
                if field_name.lower() == "nam" and hv == "năm":
                    rules[field_name] = _FieldRule(
                        kind="exact",
                        target_width=100,
                        desc='dạng năm, dataFormatString="###0"',
                        category_index=cat_idx,
                    )
                    continue

            # 2) <items style="...">
            style_m = _ITEMS_STYLE_RE.search(block)
            item_style = ""
            if style_m:
                item_style = (
                    style_m.group(1) if style_m.group(1) is not None else (style_m.group(2) or "")
                ).strip()
            item_style_low = item_style.lower()

            if item_style_low == "lookup":
                rules[field_name] = _FieldRule(
                    kind="min",
                    target_width=_LOOKUP_MIN_WIDTH,
                    desc='items style="Lookup"',
                    category_index=cat_idx,
                )
                continue

            if item_style_low == "autocomplete":
                rules[field_name] = _FieldRule(
                    kind="range",
                    target_width=_AUTOCOMPLETE_MIN_WIDTH,
                    max_width=_AUTOCOMPLETE_MAX_WIDTH,
                    desc='items style="AutoComplete"',
                    category_index=cat_idx,
                )
                continue

            # 2b) type="Int32" (ngoài kỳ/năm/#0/###0/Lookup) -> bắt buộc >= 100 (< 100 cảnh báo)
            if field_type_low == "int32":
                rules[field_name] = _FieldRule(
                    kind="min_default",
                    target_width=_DEFAULT_MIN_WIDTH,
                    desc='type="Int32"',
                    category_index=cat_idx,
                )
                continue

            # 3) Mask / CheckBox / type="Boolean"
            # Riêng Mask có dataFormatString="@upperCaseFormat" -> check >= 100 như field thường
            fmt_low = (fmt or "").strip().lower()
            if item_style_low == "mask" and fmt_low == "@uppercaseformat":
                rules[field_name] = _FieldRule(
                    kind="min_default",
                    target_width=_DEFAULT_MIN_WIDTH,
                    desc='items style="Mask", dataFormatString="@upperCaseFormat"',
                    category_index=cat_idx,
                )
                continue
            if item_style_low in ("mask", "checkbox"):
                rules[field_name] = _FieldRule(
                    kind="max",
                    target_width=_COMPACT_MAX_WIDTH,
                    desc=f'items style="{item_style}"',
                    category_index=cat_idx,
                )
                continue
            if field_type.lower() == "boolean":
                rules[field_name] = _FieldRule(
                    kind="max",
                    target_width=_COMPACT_MAX_WIDTH,
                    desc='type="Boolean"',
                    category_index=cat_idx,
                )
                continue

            # 4) Field thường (ngoài các case trên): độ rộng phải >= 100 (< 100 cảnh báo)
            rules[field_name] = _FieldRule(
                kind="min_default",
                target_width=_DEFAULT_MIN_WIDTH,
                desc="field thường",
                category_index=cat_idx,
            )

    return rules


def _parse_category_columns(view_body: str) -> Dict[int, List[int]]:
    cat_cols: Dict[int, List[int]] = {}
    for cm in _CATEGORY_TAG_RE.finditer(view_body):
        attrs = cm.group(1)
        idx_raw = _get_attr(attrs, "index")
        cols_raw = _get_attr(attrs, "columns")
        if idx_raw is None or cols_raw is None:
            continue
        if not idx_raw.strip().lstrip("-").isdigit():
            continue
        widths = _parse_widths(cols_raw)
        if widths:
            cat_cols[int(idx_raw.strip())] = widths
    return cat_cols


def _slot_spans(pattern: str, slots: List[str]) -> List[Tuple[str, int, int]]:
    """Map mỗi ký tự '1' trong pattern sang (slot, start_col, end_col_exclusive)."""
    mapped: List[Tuple[str, int, int]] = []
    slot_idx = 0
    n = len(pattern)
    i = 0
    while i < n and slot_idx < len(slots):
        ch = pattern[i]
        if ch == "1":
            end = i + 1
            while end < n and pattern[end] == "0":
                end += 1
            mapped.append((slots[slot_idx], i, end))
            slot_idx += 1
            i = end
        else:
            i += 1
    return mapped


def _find_line_in_original(content: str, item_value: str, field_name: str, line_at) -> int:
    pos = content.find(item_value)
    if pos != -1:
        return line_at(pos)
    pos = content.find(f"[{field_name}]")
    if pos != -1:
        return line_at(pos)
    return 1


def _format_violation(field_name: str, rule: _FieldRule, actual_w: int) -> Optional[str]:
    if rule.kind == "exact":
        if actual_w == rule.target_width:
            return None
        diff = rule.target_width - actual_w
        diff_txt = f"thiếu {diff}" if diff > 0 else f"thừa {-diff}"
        return (
            f'Field [{field_name}] ({rule.desc}) '
            f'trong <view id="Dir"> có độ rộng {actual_w} ({diff_txt}, bắt buộc {rule.target_width}) '
            f"— dùng /fbo-ui-design-view-field để thiết kế lại"
        )
    if rule.kind == "min":
        if actual_w >= rule.target_width:
            return None
        return (
            f'Field [{field_name}] ({rule.desc}) '
            f'trong <view id="Dir"> có độ rộng {actual_w} (< {rule.target_width}) — '
            f"độ rộng khá nhỏ so với trường lookup dạng danh sách, cần khai báo rộng hơn "
            f"(dùng /fbo-ui-design-view-field để thiết kế lại)"
        )
    if rule.kind == "max":
        if actual_w <= rule.target_width:
            return None
        return (
            f'Field [{field_name}] ({rule.desc}) '
            f'trong <view id="Dir"> có độ rộng {actual_w} (> {rule.target_width}) — '
            f"quá dài so với định dạng của field "
            f"(dùng /fbo-ui-design-view-field để thiết kế lại)"
        )
    if rule.kind == "range":
        max_w = rule.max_width if rule.max_width is not None else rule.target_width
        if actual_w < rule.target_width:
            return (
                f'Field [{field_name}] ({rule.desc}) '
                f'trong <view id="Dir"> có độ rộng {actual_w} (< {rule.target_width}, cho phép {rule.target_width}..{max_w}) — '
                f"quá hẹp, cần khai báo rộng hơn "
                f"(dùng /fbo-ui-design-view-field để thiết kế lại)"
            )
        if actual_w > max_w:
            return (
                f'Field [{field_name}] ({rule.desc}) '
                f'trong <view id="Dir"> có độ rộng {actual_w} (> {max_w}, cho phép {rule.target_width}..{max_w}) — '
                f"quá dài so với định dạng của field "
                f"(dùng /fbo-ui-design-view-field để thiết kế lại)"
            )
        return None
    if rule.kind == "min_default":
        if actual_w >= rule.target_width:
            return None
        return (
            f'Field [{field_name}] trong <view id="Dir"> có độ rộng {actual_w} (< {rule.target_width}) — '
            f"quá hẹp so với field thường, cần khai báo rộng hơn "
            f"(dùng /fbo-ui-design-view-field để thiết kế lại)"
        )
    return None


def check_width_field(abs_path: str, content: str) -> List[Dict[str, Any]]:
    """Kiểm tra độ rộng hiển thị của các field trong <view id="Dir"> (Filter/Dir)."""
    if classify_path(abs_path) != "dir_filter":
        return []

    try:
        flat_text = expand_entity_refs(content, abs_path)
    except Exception:
        flat_text = content

    flat_clean = _XML_COMMENT_RE.sub("", flat_text)
    target_rules = _collect_field_rules(flat_clean)
    if not target_rules:
        return []

    diagnostics: List[Dict[str, Any]] = []
    line_at = _make_line_index(content)
    line_count = len(content.split("\n"))

    for vm in _VIEW_DIR_RE.finditer(flat_clean):
        view_body = vm.group(1)
        cat_columns = _parse_category_columns(view_body)
        master_columns: Optional[List[int]] = None

        for im in _ITEM_VALUE_RE.finditer(view_body):
            val = im.group(1) if im.group(1) is not None else (im.group(2) or "")
            if master_columns is None:
                widths = _parse_widths(val)
                if widths is not None:
                    master_columns = widths
                    continue

            if ":" not in val:
                continue

            pattern_part, fields_part = val.split(":", 1)
            pattern = pattern_part.strip()
            slots = [s.strip() for s in fields_part.split(",") if s.strip()]
            if not pattern or not slots:
                continue

            for slot, start_col, end_col in _slot_spans(pattern, slots):
                bm = _BARE_FIELD_RE.match(slot)
                if not bm:
                    continue
                field_name = bm.group(1)
                rule = target_rules.get(field_name)
                if rule is None:
                    continue

                cols = (
                    cat_columns.get(rule.category_index, master_columns)
                    if rule.category_index is not None
                    else master_columns
                )
                if not cols or start_col >= len(cols):
                    continue

                actual_w = sum(cols[start_col : min(end_col, len(cols))])
                msg = _format_violation(field_name, rule, actual_w)
                if msg is None:
                    continue

                line_num = _find_line_in_original(content, val, field_name, line_at)
                diagnostics.append(_set_diag(line_num, msg, line_count, SEV_WARNING))

    return diagnostics
