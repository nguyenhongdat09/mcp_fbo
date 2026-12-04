"""Auto-fix chạy ngầm trong acceptance_xml (giống auto BOM / title case).

1. Field numeric (Decimal/Int*) thiếu <items style="Numeric"> -> tự thêm
   ``<items style="Numeric"/>`` (Dir/Filter/Grid).
   Field type="Boolean" thiếu <items style="CheckBox"> -> tự thêm
   ``<items style="CheckBox"/>`` (Dir/Filter/Grid).
   Field không có type nhưng có dataFormatString dạng danh sách (vd "1, 2", "0, 1")
   thiếu <items style="Mask"> -> tự thêm ``<items style="Mask"/>`` (Dir/Filter/Grid).
2. Category (Dir/Filter):
   - <category index="N"> không field nào categoryIndex="N" -> xóa category đó;
     <categories> không còn category/entity nào -> xóa luôn <categories>.
   - Field categoryIndex="N" không có <category index="N"> -> xóa attr
     categoryIndex khỏi field (trừ "-1" = footer mặc định).
3. ReadOnly -> Disabled (Dir/Filter):
   - Field có external="false" hoặc không khai báo external nhưng có
     readOnly="true" -> tự đổi readOnly="true" thành disabled="true".
4. Field width (Dir/Filter):
   - Xóa thuộc tính width="..." khỏi mọi <field> trong Dir/Filter vì width chỉ
     áp dụng cho Grid.

Chỉ sửa phần nằm nguyên văn trong file (không sửa nội dung file entity). Khi
còn entity chưa resolve làm không kết luận chắc được thì bỏ qua, để check
diagnostics báo như cũ.

Mỗi thay đổi trả về 1 dict {action, ..., message} để agent nắm.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from .check_legacy import _NUMERIC_FIELD_TYPES, expand_fields_views, get_field_tags

_ENTITY_LEFT_RE = re.compile(r"&(?!gt;|lt;|amp;|quot;|apos;|#\d+;)[\w.]+;")
_FIELDS_BLOCK_RE = re.compile(r"<fields>[\s\S]*?</fields>", re.IGNORECASE)
_FIELD_RE = re.compile(r"<field\b[^>]*?(?:/>|>[\s\S]*?</field>)")
_CATEGORIES_RE = re.compile(r"<categories\b[^>]*>[\s\S]*?</categories>", re.IGNORECASE)
_CATEGORY_RE = re.compile(
    r"<category\b[^>]*?(?:/>|>[\s\S]*?</category>)", re.IGNORECASE
)
_CAT_INDEX_RE = re.compile(r'<category\b[^>]*?\bindex\s*=\s*"(-?\d+)"', re.IGNORECASE)
_FIELD_CAT_ATTR_RE = re.compile(r'\s+categoryIndex\s*=\s*"(-?\d+)"', re.IGNORECASE)
_NAME_RE = re.compile(r'\bname\s*=\s*"([^"]+)"')
_TYPE_RE = re.compile(r'\btype\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_FORMAT_RE = re.compile(r'\bdataFormatString\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)
_HEADER_TAG_RE = re.compile(r"<header\b[^>]*>", re.IGNORECASE)
_HEADER_V_RE = re.compile(r'\bv\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE)
_PERIOD_YEAR_TYPES = re.compile(r"^(?:int32|decimal)$", re.IGNORECASE)
_BOOLEAN_FIELD_TYPE = re.compile(r"^boolean$", re.IGNORECASE)
_MASK_LIST_FORMAT_RE = re.compile(
    r"^\s*(?:\*|[A-Za-z0-9]+)(?:\s*,\s*(?:\*|[A-Za-z0-9]+))+\s*$"
)
_EXTERNAL_ATTR_RE = re.compile(r'\bexternal\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE)
_READONLY_TRUE_RE = re.compile(r'(\s+)readOnly\s*=\s*(?:"true"|\'true\')', re.IGNORECASE)
_DISABLED_ATTR_RE = re.compile(r'\bdisabled\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE)
_WIDTH_ATTR_RE = re.compile(r'\s+width\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', re.IGNORECASE)


def _line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def _line_indent(text: str, idx: int) -> str:
    ls = text.rfind("\n", 0, idx) + 1
    m = re.match(r"[ \t]*", text[ls:idx])
    return m.group(0) if m else ""


def _whole_line_span(text: str, start: int, end: int) -> Tuple[int, int]:
    """Mở rộng [start,end) ra trọn dòng nếu phần tử đứng riêng dòng."""
    ls = text.rfind("\n", 0, start) + 1
    if text[ls:start].strip() == "":
        start = ls
        m = re.match(r"[ \t]*(\r?\n)?", text[end:])
        if m:
            end += m.end()
    return start, end


def _apply_edits(text: str, edits: List[Tuple[int, int, str]]) -> str:
    for s, e, rep in sorted(edits, key=lambda x: x[0], reverse=True):
        text = text[:s] + rep + text[e:]
    return text


# ---------------------------------------------------------------------------
# 1. Numeric, Boolean & Mask items
# ---------------------------------------------------------------------------


def _fix_field_items(
    text: str,
    matcher: Callable[[str], Optional[str]],
    style: str,
    action: str,
    eol: str = "\n",
    indent_unit: str = "  ",
) -> Tuple[str, List[dict]]:
    edits: List[Tuple[int, int, str]] = []
    changes: List[dict] = []
    items_tag = f'<items style="{style}"/>'
    for bm in _FIELDS_BLOCK_RE.finditer(text):
        base = bm.start()
        for fm in _FIELD_RE.finditer(bm.group(0)):
            block = fm.group(0)
            om = re.match(r"^<field\b[^>]*?(?:/)?>", block)
            open_tag = om.group(0) if om else block
            reason = matcher(open_tag)
            if not reason:
                continue
            nm = _NAME_RE.search(open_tag)
            name = nm.group(1) if nm else ""
            abs_start = base + fm.start()
            field_indent = _line_indent(text, abs_start)

            if open_tag.endswith("/>"):
                child_indent = field_indent + indent_unit
                new_open = re.sub(r"\s*/>$", ">", open_tag)
                rep = (
                    f"{new_open}{eol}{child_indent}{items_tag}{eol}"
                    f"{field_indent}</field>"
                )
                edits.append((abs_start, abs_start + len(open_tag), rep))
            else:
                body = block[len(open_tag):]
                if re.search(r"<items\b", body, re.IGNORECASE) or _ENTITY_LEFT_RE.search(body):
                    continue
                close_rel = block.rfind("</field>")
                child_m = re.search(r"\n([ \t]*)<", block[len(open_tag):close_rel])
                child_indent = child_m.group(1) if child_m else field_indent + indent_unit
                close_abs = abs_start + close_rel
                ls = text.rfind("\n", 0, close_abs) + 1
                if text[ls:close_abs].strip() == "":
                    # </field> riêng dòng: chèn dòng mới ngay trước dòng đó
                    rep = f"{child_indent}{items_tag}{eol}"
                    edits.append((ls, ls, rep))
                else:
                    rep = f"{eol}{child_indent}{items_tag}{eol}{field_indent}"
                    edits.append((close_abs, close_abs, rep))
            changes.append(
                {
                    "action": action,
                    "field": name,
                    "line": _line_of(text, abs_start),
                    "message": f'Đã thêm {items_tag} cho field "{name}" {reason}',
                }
            )
    return _apply_edits(text, edits), changes


def _match_type(type_re: re.Pattern) -> Callable[[str], Optional[str]]:
    def _fn(open_tag: str) -> Optional[str]:
        tm = _TYPE_RE.search(open_tag)
        if not tm or not type_re.match(tm.group(1).strip()):
            return None
        return f'type="{tm.group(1)}"'

    return _fn


def _match_mask_format(open_tag: str) -> Optional[str]:
    if _TYPE_RE.search(open_tag):
        return None
    fm = _FORMAT_RE.search(open_tag)
    if not fm or not _MASK_LIST_FORMAT_RE.match(fm.group(1)):
        return None
    return f'dataFormatString="{fm.group(1)}"'


def fix_numeric_items(text: str, eol: str = "\n", indent_unit: str = "  ") -> Tuple[str, List[dict]]:
    return _fix_field_items(
        text, _match_type(_NUMERIC_FIELD_TYPES), "Numeric", "add_numeric_items", eol, indent_unit
    )


def fix_boolean_items(text: str, eol: str = "\n", indent_unit: str = "  ") -> Tuple[str, List[dict]]:
    return _fix_field_items(
        text, _match_type(_BOOLEAN_FIELD_TYPE), "CheckBox", "add_checkbox_items", eol, indent_unit
    )


def fix_mask_items(text: str, eol: str = "\n", indent_unit: str = "  ") -> Tuple[str, List[dict]]:
    return _fix_field_items(
        text, _match_mask_format, "Mask", "add_mask_items", eol, indent_unit
    )


def _detect_period_year_format(open_tag: str, block: str) -> Optional[str]:
    """Trả '#0' cho field ky (Kỳ/Tháng) hoặc '###0' cho field nam (Năm) nếu thiếu dataFormatString."""
    if _FORMAT_RE.search(open_tag):
        return None
    tm = _TYPE_RE.search(open_tag)
    if not tm or not _PERIOD_YEAR_TYPES.match(tm.group(1).strip()):
        return None
    nm = _NAME_RE.search(open_tag)
    if not nm:
        return None
    field_name = nm.group(1).strip().lower()
    if field_name not in ("ky", "nam"):
        return None
    hm = _HEADER_TAG_RE.search(block)
    if not hm:
        return None
    vm = _HEADER_V_RE.search(hm.group(0))
    if not vm:
        return None
    hv = (vm.group(1) if vm.group(1) is not None else (vm.group(2) or "")).strip().lower()
    if field_name == "ky" and hv in ("kỳ", "tháng"):
        return "#0"
    if field_name == "nam" and hv == "năm":
        return "###0"
    return None


def fix_period_year_format(text: str) -> Tuple[str, List[dict]]:
    """Thêm dataFormatString="#0"/"###0" cho field ky/nam (Int32/Decimal) thiếu dataFormatString."""
    edits: List[Tuple[int, int, str]] = []
    changes: List[dict] = []
    for bm in _FIELDS_BLOCK_RE.finditer(text):
        base = bm.start()
        for fm in _FIELD_RE.finditer(bm.group(0)):
            block = fm.group(0)
            om = re.match(r"^<field\b[^>]*?(?:/)?>", block)
            open_tag = om.group(0) if om else block
            target_fmt = _detect_period_year_format(open_tag, block)
            if not target_fmt:
                continue
            nm = _NAME_RE.search(open_tag)
            name = nm.group(1) if nm else ""
            abs_start = base + fm.start()
            if open_tag.endswith("/>"):
                new_open = re.sub(r"\s*/>$", f' dataFormatString="{target_fmt}"/>', open_tag)
            else:
                new_open = open_tag[:-1] + f' dataFormatString="{target_fmt}">'
            edits.append((abs_start, abs_start + len(open_tag), new_open))
            changes.append(
                {
                    "action": "add_period_year_format",
                    "field": name,
                    "dataFormatString": target_fmt,
                    "line": _line_of(text, abs_start),
                    "message": f'Đã thêm dataFormatString="{target_fmt}" cho field "{name}"',
                }
            )
    return _apply_edits(text, edits), changes


# ---------------------------------------------------------------------------
# 2. Category
# ---------------------------------------------------------------------------


def fix_category_index(text: str, entity_contents: Dict[str, str]) -> Tuple[str, List[dict]]:
    changes: List[dict] = []
    expanded = expand_fields_views(text, entity_contents)

    cat_blocks_exp = _CATEGORIES_RE.findall(expanded)
    if not cat_blocks_exp:
        return text, changes
    categories_known = not any(_ENTITY_LEFT_RE.search(b) for b in cat_blocks_exp)
    fields_known = not any(_ENTITY_LEFT_RE.search(b) for b in _FIELDS_BLOCK_RE.findall(expanded))

    cat_indexes = {m.group(1) for b in cat_blocks_exp for m in _CAT_INDEX_RE.finditer(b)}
    used: set[str] = set()
    for f in get_field_tags(expanded):
        cm = re.search(r'\bcategoryIndex\s*=\s*"(-?\d+)"', f["tag"], re.IGNORECASE)
        if cm:
            used.add(cm.group(1))

    edits: List[Tuple[int, int, str]] = []

    # 2a. Field trỏ categoryIndex không tồn tại -> bỏ attr
    if categories_known:
        for bm in _FIELDS_BLOCK_RE.finditer(text):
            base = bm.start()
            for fm in _FIELD_RE.finditer(bm.group(0)):
                om = re.match(r"^<field\b[^>]*?(?:/)?>", fm.group(0))
                open_tag = om.group(0) if om else fm.group(0)
                am = _FIELD_CAT_ATTR_RE.search(open_tag)
                if not am or am.group(1) == "-1" or am.group(1) in cat_indexes:
                    continue
                nm = _NAME_RE.search(open_tag)
                name = nm.group(1) if nm else ""
                s = base + fm.start() + am.start()
                edits.append((s, s + len(am.group(0)), ""))
                changes.append(
                    {
                        "action": "remove_field_category_index",
                        "field": name,
                        "category_index": am.group(1),
                        "line": _line_of(text, s),
                        "message": (
                            f'Đã xóa categoryIndex="{am.group(1)}" khỏi field "{name}" '
                            f"(không có <category index=\"{am.group(1)}\">)"
                        ),
                    }
                )

    # 2b. Category không field nào trỏ tới -> xóa category / cả <categories>
    if fields_known:
        for cb in _CATEGORIES_RE.finditer(text):
            block = cb.group(0)
            cats = list(_CATEGORY_RE.finditer(block))
            removed = []
            for c in cats:
                im = _CAT_INDEX_RE.search(c.group(0))
                if im and im.group(1) not in used:
                    removed.append((c, im.group(1)))
            if not removed:
                continue
            remove_block = len(removed) == len(cats) and not _ENTITY_LEFT_RE.search(block)
            if remove_block:
                s, e = _whole_line_span(text, cb.start(), cb.end())
                edits.append((s, e, ""))
            else:
                for c, _idx in removed:
                    s, e = _whole_line_span(text, cb.start() + c.start(), cb.start() + c.end())
                    edits.append((s, e, ""))
            for c, idx in removed:
                changes.append(
                    {
                        "action": "remove_category",
                        "category_index": idx,
                        "line": _line_of(text, cb.start() + c.start()),
                        "message": (
                            f'Đã xóa <category index="{idx}"> (không field nào categoryIndex="{idx}")'
                        ),
                    }
                )
            if remove_block:
                changes.append(
                    {
                        "action": "remove_categories",
                        "line": _line_of(text, cb.start()),
                        "message": "Đã xóa cả khối <categories> vì không còn category nào được dùng",
                    }
                )

    return _apply_edits(text, edits), changes


# ---------------------------------------------------------------------------
# 3. ReadOnly -> Disabled (Dir/Filter)
# ---------------------------------------------------------------------------


def fix_readonly_to_disabled(text: str) -> Tuple[str, List[dict]]:
    """Đổi readOnly="true" thành disabled="true" khi field không có external hoặc external="false"."""
    edits: List[Tuple[int, int, str]] = []
    changes: List[dict] = []
    for bm in _FIELDS_BLOCK_RE.finditer(text):
        base = bm.start()
        for fm in _FIELD_RE.finditer(bm.group(0)):
            block = fm.group(0)
            om = re.match(r"^<field\b[^>]*?(?:/)?>", block)
            open_tag = om.group(0) if om else block

            em = _EXTERNAL_ATTR_RE.search(open_tag)
            if em:
                ext_val = (em.group(1) if em.group(1) is not None else (em.group(2) or "")).strip().lower()
                if ext_val != "false":
                    continue

            rm = _READONLY_TRUE_RE.search(open_tag)
            if not rm:
                continue

            dm = _DISABLED_ATTR_RE.search(open_tag)
            if dm:
                dis_val = (dm.group(1) if dm.group(1) is not None else (dm.group(2) or "")).strip().lower()
                if dis_val != "true":
                    continue
                rep = ""
            else:
                rep = f'{rm.group(1)}disabled="true"'

            nm = _NAME_RE.search(open_tag)
            name = nm.group(1) if nm else ""
            abs_start = base + fm.start() + rm.start()
            abs_end = base + fm.start() + rm.end()
            edits.append((abs_start, abs_end, rep))
            changes.append(
                {
                    "action": "replace_readonly_with_disabled",
                    "field": name,
                    "line": _line_of(text, abs_start),
                    "message": f'Đã đổi readOnly="true" thành disabled="true" cho field "{name}"',
                }
            )
    return _apply_edits(text, edits), changes


# ---------------------------------------------------------------------------
# 4. Field width (Dir/Filter)
# ---------------------------------------------------------------------------


def fix_field_width(text: str) -> Tuple[str, List[dict]]:
    """Xóa thuộc tính width="..." khỏi mọi <field> trong Dir/Filter (chỉ áp dụng cho Grid)."""
    edits: List[Tuple[int, int, str]] = []
    changes: List[dict] = []
    for bm in _FIELDS_BLOCK_RE.finditer(text):
        base = bm.start()
        for fm in _FIELD_RE.finditer(bm.group(0)):
            block = fm.group(0)
            om = re.match(r'^<field\b(?:[^>"\']|"[^"]*"|\'[^\']*\')*(?:/)?>', block)
            open_tag = om.group(0) if om else block

            wm = _WIDTH_ATTR_RE.search(open_tag)
            if not wm:
                continue

            width_val = wm.group(1) if wm.group(1) is not None else (wm.group(2) or "")
            nm = _NAME_RE.search(open_tag)
            name = nm.group(1) if nm else ""
            abs_start = base + fm.start() + wm.start()
            abs_end = base + fm.start() + wm.end()
            edits.append((abs_start, abs_end, ""))
            changes.append(
                {
                    "action": "remove_field_width",
                    "field": name,
                    "width": width_val,
                    "line": _line_of(text, abs_start),
                    "message": (
                        f'Đã xóa width="{width_val}" khỏi field "{name}" '
                        f"(width chỉ áp dụng cho Grid)"
                    ),
                }
            )
    return _apply_edits(text, edits), changes


def auto_fix(text: str, kind: str, entity_contents: Dict[str, str]) -> Tuple[str, List[dict]]:
    """kind: 'grid' | 'dir_filter'. Trả (text_mới, danh sách thay đổi)."""
    crlf = text.count("\r\n")
    eol = "\r\n" if crlf and crlf >= text.count("\n") - crlf else "\n"
    changes: List[dict] = []
    text, ch = fix_numeric_items(text, eol)
    changes += ch
    text, ch = fix_boolean_items(text, eol)
    changes += ch
    text, ch = fix_mask_items(text, eol)
    changes += ch
    text, ch = fix_period_year_format(text)
    changes += ch
    if kind == "dir_filter":
        text, ch = fix_field_width(text)
        changes += ch
        text, ch = fix_readonly_to_disabled(text)
        changes += ch
        text, ch = fix_category_index(text, entity_contents)
        changes += ch
    return text, changes
