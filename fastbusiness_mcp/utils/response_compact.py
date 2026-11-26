"""Nén response tool trước khi trả client (tiết kiệm token, không đổi thông tin).

- JSON (toàn bộ text, hoặc khối ```json ... ``` lồng trong text) -> dump lại
  không thụt lề.
- Bỏ các key "nhiễu" chỉ mang giá trị mặc định (truncated=false,
  warnings=[]...). Chỉ bỏ khi giá trị falsy; có giá trị thì giữ nguyên.
- Không đi vào dữ liệu dòng (rows/data/records) để tránh xóa nhầm cột DB.
- Lỗi bất kỳ -> trả nguyên bản.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional, Tuple

# key -> chỉ bỏ khi giá trị falsy (False / "" / [] / {} / None)
_NOISE_KEYS = frozenset({
    "truncated", "timed_out", "auto_extended", "truncated_reason",
    "warnings", "errors", "matched_lines",
    "expanded_for_uniqueness", "expanded_lines",
})
# Bỏ hẳn theo tool (agent hầu như không dùng)
_TOOL_DROP_KEYS = {
    "query_database": frozenset({"create_date", "modify_date"}),
}
_DATA_KEYS = frozenset({"rows", "data", "records", "result_sets", "resultsets"})
_FENCE_RE = re.compile(r"```json\s*\n([\s\S]*?)\n```")


def _prune(obj: Any, drop: frozenset) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in drop:
                continue
            if k in _NOISE_KEYS and v in (False, None, "", [], {}):
                continue
            out[k] = v if k in _DATA_KEYS else _prune(v, drop)
        return out
    if isinstance(obj, list):
        return [_prune(v, drop) for v in obj]
    return obj


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def compact_text(tool: str, text: str) -> str:
    if not text:
        return text
    drop = _TOOL_DROP_KEYS.get(tool, frozenset())
    stripped = text.strip()
    if stripped[:1] in "{[":
        try:
            return _dump(_prune(json.loads(stripped), drop))
        except Exception:
            pass  # vd "[OK] header..." -> thử khối ```json bên dưới

    def _sub(m: "re.Match[str]") -> str:
        try:
            return "```json\n" + _dump(_prune(json.loads(m.group(1)), drop)) + "\n```"
        except Exception:
            return m.group(0)

    return _FENCE_RE.sub(_sub, text) if "```json" in text else text


def apply(tool: str, result: Any, text: Optional[str]) -> Tuple[Any, Optional[str]]:
    """Trả (result_mới, text_mới). Chỉ đụng TextContent của CallToolResult/str."""
    if not text:
        return result, text
    try:
        new_text = compact_text(tool, text)
        if new_text == text:
            return result, text
        if isinstance(result, str):
            return new_text, new_text
        content = getattr(result, "content", None)
        if not content:
            return result, text
        texts = [c for c in content if isinstance(getattr(c, "text", None), str)]
        if len(texts) != 1:
            return result, text
        from mcp.types import TextContent

        new_content = [
            TextContent(type="text", text=new_text) if c is texts[0] else c for c in content
        ]
        if hasattr(result, "model_copy"):
            return result.model_copy(update={"content": new_content}), new_text
        result.content = new_content
        return result, new_text
    except Exception:
        return result, text
