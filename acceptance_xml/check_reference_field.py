"""Check field reference trong Dir/Filter/Grid:

1. (Dir/Filter) Field nằm trong reference="..." của một field khác nhưng có hidden="true"
   -> cảnh báo (vì user sẽ không thấy thông tin đầy đủ khi chọn field gốc).
2. (Dir/Filter/Grid) Field có external="true" và nằm trong reference="..." của một field gốc:
   - Nếu JS gọi .setItemValue('<field>') (kể cả bỏ đuôi %l như 'ten_phi' / 'ten_phi%l' / 'ten_phi2')
     -> cảnh báo cần sửa sang .setItemControlBehavior('<source>', 'value_<source>', 'value_<base>').
   - Nếu JS gọi ._setItemValue(arg1, <arg2 chứa field>) (vd g._setItemValue(1, g._getColumnOrder('ten_phi%l'), ''))
     -> cảnh báo cần sửa sang g.setItemGridBehavior(o, [['<source>', 'value_<source>', 'value_<base>', false]]).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from find_entity_by_xml.facade import expand_entity_refs

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag, classify_path

_XML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_JS_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_FIELDS_BLOCK_RE = re.compile(r"<fields\b[^>]*>([\s\S]*?)</fields>", re.IGNORECASE)
_FIELD_BLOCK_RE = re.compile(r"<field\b[^>]*?(?:/>|>[\s\S]*?</field>)", re.IGNORECASE)
_FIELD_OPEN_RE = re.compile(r'^<field\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*(?:/)?>', re.IGNORECASE)
_ITEMS_OPEN_RE = re.compile(r'<items\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*(?:/)?>', re.IGNORECASE)
_UNDERSCORE_SET_ITEM_RE = re.compile(r"\._setItemValue\s*\(", re.IGNORECASE)


@dataclass(frozen=True)
class _ParsedField:
    name: str
    is_hidden: bool
    is_external: bool


def _get_attr(tag: str, name: str) -> Optional[str]:
    m = re.search(
        r"\b" + re.escape(name) + r'\s*=\s*(?:"([^"]*)"|\'([^\']*)\')',
        tag,
        re.IGNORECASE,
    )
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


def _mask_preserving_newlines(text: str, pattern: re.Pattern) -> str:
    """Thay nội dung match bằng khoảng trắng nhưng giữ nguyên ký tự xuống dòng để giữ số dòng."""
    return pattern.sub(lambda m: re.sub(r"[^\r\n]", " ", m.group(0)), text)


def _is_in_js_line_comment(text: str, pos: int) -> bool:
    """Kiểm tra vị trí pos có nằm sau // trên cùng một dòng (ngoài chuỗi nháy) hay không."""
    line_start = text.rfind("\n", 0, pos) + 1
    prefix = text[line_start:pos]
    in_quote: Optional[str] = None
    i = 0
    n = len(prefix)
    while i < n:
        ch = prefix[i]
        if in_quote:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        else:
            if ch in ("'", '"'):
                in_quote = ch
            elif ch == "/" and i + 1 < n and prefix[i + 1] == "/":
                return True
        i += 1
    return False


def _parse_fields_and_refs(
    flat_clean: str,
) -> Tuple[List[_ParsedField], Dict[str, Tuple[str, str]]]:
    """Trả (parsed_fields, ref_to_source).

    ref_to_source: ref_name_lower -> (ref_name_original, source_field_name)
    """
    parsed_fields: List[_ParsedField] = []
    ref_to_source: Dict[str, Tuple[str, str]] = {}

    for fb in _FIELDS_BLOCK_RE.finditer(flat_clean):
        for fm in _FIELD_BLOCK_RE.finditer(fb.group(1)):
            block = fm.group(0)
            om = _FIELD_OPEN_RE.match(block)
            open_tag = om.group(0) if om else block

            name = (_get_attr(open_tag, "name") or "").strip()
            if not name:
                continue

            is_hidden = (_get_attr(open_tag, "hidden") or "").strip().lower() == "true"
            is_external = (_get_attr(open_tag, "external") or "").strip().lower() == "true"
            parsed_fields.append(_ParsedField(name=name, is_hidden=is_hidden, is_external=is_external))

            name_low = name.lower()
            for im in _ITEMS_OPEN_RE.finditer(block):
                ref_raw = _get_attr(im.group(0), "reference")
                if not ref_raw:
                    continue
                for part in ref_raw.split(","):
                    ref_name = part.strip()
                    ref_low = ref_name.lower()
                    if not ref_name or ref_low == name_low:
                        continue
                    ref_to_source.setdefault(ref_low, (ref_name, name))

    return parsed_fields, ref_to_source


def _field_base_and_pattern(field_name: str) -> Tuple[str, str]:
    """Trả (base_name, regex_pattern) hỗ trợ đuôi %l (match base, base%l, base2)."""
    if field_name.lower().endswith("%l"):
        base = field_name[:-2]
        return base, re.escape(base) + r"(?:%l|2)?"
    return field_name, re.escape(field_name)


def _find_field_line(content: str, field_name: str, line_at) -> int:
    m = re.search(
        r"<field\b[^>]*\bname\s*=\s*['\"]" + re.escape(field_name) + r"['\"]",
        content,
        re.IGNORECASE,
    )
    if m:
        return line_at(m.start())
    return 1


def _extract_balanced_call_args(text: str, open_paren_idx: int) -> Optional[Tuple[int, List[str]]]:
    """Từ vị trí '(' của lời gọi hàm, trả (end_idx_exclusive, danh sách đối số cấp 1)."""
    depth = 0
    in_quote: Optional[str] = None
    args: List[str] = []
    arg_start = open_paren_idx + 1
    i = open_paren_idx
    n = len(text)

    while i < n:
        ch = text[i]
        if in_quote:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        else:
            if ch in ("'", '"'):
                in_quote = ch
            elif ch in ("(", "[", "{"):
                depth += 1
            elif ch in (")", "]", "}"):
                depth -= 1
                if depth == 0:
                    args.append(text[arg_start:i].strip())
                    return i + 1, args
            elif ch == "," and depth == 1:
                args.append(text[arg_start:i].strip())
                arg_start = i + 1
        i += 1
    return None


def check_reference_field(abs_path: str, content: str) -> List[Dict[str, Any]]:
    """Kiểm tra hidden trên field ref (Dir/Filter) và .setItemValue / ._setItemValue trên field external ref."""
    kind = classify_path(abs_path)
    if kind not in ("dir_filter", "grid"):
        return []

    try:
        flat_text = expand_entity_refs(content, abs_path)
    except Exception:
        flat_text = content

    flat_clean = _XML_COMMENT_RE.sub("", flat_text)
    parsed_fields, ref_to_source = _parse_fields_and_refs(flat_clean)
    if not ref_to_source:
        return []

    diagnostics: List[Dict[str, Any]] = []
    line_at = _make_line_index(content)
    line_count = len(content.split("\n"))

    # 1. (Dir/Filter) Cảnh báo nếu field nằm trong reference="..." nhưng có hidden="true"
    if kind == "dir_filter":
        seen_hidden: set[str] = set()
        for f in parsed_fields:
            low = f.name.lower()
            if not f.is_hidden or low in seen_hidden or low not in ref_to_source:
                continue
            seen_hidden.add(low)
            _ref_name, source_field = ref_to_source[low]
            line_num = _find_field_line(content, f.name, line_at)
            msg = (
                f"field {f.name} là ref từ field {source_field} nó có công dụng load ra khi chọn từ "
                f"field {source_field} khi hidden user sẽ không thấy thông tin đầy đủ khi chọn {source_field}. "
                f"Vui lòng sửa lại nếu đây là code bạn tự code ra chứ không phải code có sẵn trong file"
            )
            diagnostics.append(_set_diag(line_num, msg, line_count, SEV_WARNING))

    # 2. (Dir/Filter/Grid) Cảnh báo .setItemValue / ._setItemValue lên field external="true" + ref
    ext_ref_specs: List[Tuple[str, str, str, str, re.Pattern, re.Pattern]] = []
    seen_ext: set[str] = set()
    for f in parsed_fields:
        low = f.name.lower()
        if not f.is_external or low in seen_ext or low not in ref_to_source:
            continue
        seen_ext.add(low)
        ref_name, source_field = ref_to_source[low]
        base_name, pat_str = _field_base_and_pattern(f.name)
        set_item_re = re.compile(
            r"\.setItemValue\s*\(\s*(['\"])(" + pat_str + r")\1",
            re.IGNORECASE,
        )
        arg_literal_re = re.compile(
            r"(['\"])(" + pat_str + r")\1",
            re.IGNORECASE,
        )
        ext_ref_specs.append((f.name, ref_name, source_field, base_name, set_item_re, arg_literal_re))

    if not ext_ref_specs:
        return diagnostics

    masked_content = _mask_preserving_newlines(content, _XML_COMMENT_RE)
    masked_content = _mask_preserving_newlines(masked_content, _JS_BLOCK_COMMENT_RE)

    # 2a. .setItemValue('ten_phi%l', ...) / .setItemValue('ten_phi', ...)
    for field_name, ref_name, source_field, base_name, set_item_re, _ in ext_ref_specs:
        for m in set_item_re.finditer(masked_content):
            if _is_in_js_line_comment(masked_content, m.start()):
                continue
            line_num = line_at(m.start())
            snippet = m.group(0)
            msg = (
                f'Code {snippet} đang sai: field {field_name} có external="true" và được link với '
                f'field {source_field} qua reference="{ref_name}". '
                f"Cần sửa lại theo code: "
                f".setItemControlBehavior('{source_field}', 'value_{source_field}', 'value_{base_name}')"
            )
            diagnostics.append(_set_diag(line_num, msg, line_count, SEV_WARNING))

    # 2b. ._setItemValue(row, ... chứa 'ten_phi%l' ..., ...)
    for m in _UNDERSCORE_SET_ITEM_RE.finditer(masked_content):
        if _is_in_js_line_comment(masked_content, m.start()):
            continue
        open_paren = m.end() - 1
        extracted = _extract_balanced_call_args(masked_content, open_paren)
        if not extracted:
            continue
        call_end, args = extracted
        if len(args) < 2:
            continue
        second_arg = args[1]
        for field_name, ref_name, source_field, base_name, _, arg_literal_re in ext_ref_specs:
            if not arg_literal_re.search(second_arg):
                continue
            line_num = line_at(m.start())
            call_snippet = content[m.start():call_end].strip()
            msg = (
                f'Code {call_snippet} đang sai: field {field_name} có external="true" và được link với '
                f'field {source_field} qua reference="{ref_name}". '
                f"Không dùng ._setItemValue trực tiếp mà phải dùng:\n"
                f"g.setItemGridBehavior(o, [\n"
                f"  ['{source_field}', 'value_{source_field}', 'value_{base_name}', false]\n"
                f"]);"
            )
            diagnostics.append(_set_diag(line_num, msg, line_count, SEV_WARNING))

    return diagnostics
