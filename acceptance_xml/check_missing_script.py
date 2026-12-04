"""Check khai báo thẻ <script> cho các file controller Dir, Filter và Grid.

Áp dụng cho Controllers\\Dir, Controllers\\Filter và Controllers\\Grid:
- Flat toàn bộ entity bằng find_entity_by_xml.facade.expand_entity_refs trước khi kiểm tra.
- Bỏ comment XML và CDATA rồi kiểm tra sự tồn tại của thẻ <script>.
- Nếu thiếu: trả warning nhắc bổ sung <command event="Loading">, <command event="Closing">
  và <script> kèm ví dụ chuẩn (Dir/Filter theo Dir\\zccncput.xml, Grid theo Grid\\crItemGroup.xml).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from find_entity_by_xml.facade import expand_entity_refs

from .check_legacy import SEV_WARNING, _make_line_index, _set_diag, classify_path

_XML_COMMENT_RE = re.compile(r"<!--[\s\S]*?-->")
_CDATA_RE = re.compile(r"<!\[CDATA\[[\s\S]*?\]\]>")
_SCRIPT_TAG_RE = re.compile(r"<script\b", re.IGNORECASE)
_ROOT_TAG_RE = re.compile(r"<(?:dir|grid)\b", re.IGNORECASE)

_DIR_FILTER_EXAMPLE = """\
<commands>
  <command event="Loading">
    <text>
      <![CDATA[
select 'this._unit = '@@unit';load$CostEstimateForm(this);' as message
return
]]>
    </text>
  </command>
  <command event="Closing">
    <text>
      <![CDATA[
select 'close$CostEstimateForm(this);' as message
return
]]>
    </text>
  </command>
</commands>
<script>
  <text>
    <![CDATA[
function load$CostEstimateForm(f) {
  f.add_onResponseComplete(on$CostEstimateForm$ResponseComplete);
  if (f._action == 'New') f.setItemValue('ma_dvcs', f._unit);
}
function close$CostEstimateForm(f) {try {f.remove_onResponseComplete(on$CostEstimateForm$ResponseComplete)} catch (ex) {}}
function on$CostEstimateForm$ResponseComplete(sender, e) {
  var f = e.object, context = e.type.Context, result = e.type.Result;
  switch (context) {
    default:
      break;
  }
}
]]>
  </text>
</script>"""

_GRID_EXAMPLE = """\
<commands>
  <command event="Loading">
    <text>
      <![CDATA[
select 'load$ItemGroupGrid(this);' as message
return
]]>
    </text>
  </command>
  <command event="Closing">
    <text>
      <![CDATA[
select 'dispose$ItemGroupGrid(this);' as message
return
]]>
    </text>
  </command>
</commands>
<script>
  <text>
    <![CDATA[
function load$ItemGroupGrid(g) {
  g.add_onResponseComplete(on$ItemGroupGrid$ResponseComplete);
  g.add_commandEvent(on$ItemGroupGrid$ExecuteCommand);
}
function dispose$ItemGroupGrid(g) {
  try {g.remove_commandEvent(on$ItemGroupGrid$ExecuteCommand);} catch (ex) {}
  try {g.remove_onResponseComplete(on$ItemGroupGrid$ResponseComplete);} catch (ex) {}
}
function on$ItemGroupGrid$ExecuteCommand(sender, e) {
  var action = e.type.Action, g = sender;
  switch (action) {
    default:
      break;
  }
}
function on$ItemGroupGrid$ResponseComplete(sender, e) {
  var g = e.object, context = e.type.Context, result = e.type.Result;
  switch (context) {
    default:
      break;
  }
}
]]>
  </text>
</script>"""


def _controller_label(abs_path: str, kind: str) -> str:
    if kind == "grid":
        return "Grid"
    norm = "/" + str(abs_path or "").replace("\\", "/").lstrip("/").lower()
    if "/controllers/filter/" in norm:
        return "Filter"
    return "Dir"


def _build_warning_message(abs_path: str, kind: str) -> str:
    label = _controller_label(abs_path, kind)
    if kind == "grid":
        ref_file = "Grid\\crItemGroup.xml"
        example = _GRID_EXAMPLE
    else:
        ref_file = "Dir\\zccncput.xml"
        example = _DIR_FILTER_EXAMPLE

    return (
        f"File {label} chưa khai báo thẻ <script>. "
        f'Theo chuẩn FBO, luôn phải khai báo <command event="Loading">, <command event="Closing"> '
        f"và thẻ <script> (dù không cần xử lý gì trong các hàm). "
        f"Vui lòng bổ sung theo ví dụ (tham khảo {ref_file}):\n{example}"
    )


def _find_root_line(content: str, line_at) -> int:
    m = _ROOT_TAG_RE.search(content)
    return line_at(m.start()) if m else 1


def check_missing_script(abs_path: str, content: str) -> List[Dict[str, Any]]:
    """Kiểm tra file Dir/Filter/Grid đã khai báo thẻ <script> chưa."""
    kind = classify_path(abs_path)
    if kind not in ("dir_filter", "grid"):
        return []

    try:
        flat_text = expand_entity_refs(content, abs_path)
    except Exception:
        flat_text = content

    flat_clean = _CDATA_RE.sub("", _XML_COMMENT_RE.sub("", flat_text))
    if _SCRIPT_TAG_RE.search(flat_clean) is not None:
        return []

    line_at = _make_line_index(content)
    line_count = len(content.split("\n"))
    line_num = _find_root_line(content, line_at)
    msg = _build_warning_message(abs_path, kind)
    return [_set_diag(line_num, msg, line_count, SEV_WARNING)]
