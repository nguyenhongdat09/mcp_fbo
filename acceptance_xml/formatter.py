"""Formatter kết quả acceptance_xml -> JSON string gọn cho MCP response.

Rút gọn để tiết kiệm token (dict gốc từ service giữ nguyên cho test/caller khác):
- Bỏ key mặc định: success=true, format_enabled=false, summary = 0,
  invalid_files (đã có trong results với status "invalid").
- Path: "root" = thư mục chung, mỗi file chỉ còn path tương đối so với root.
- Per file chỉ giữ key có giá trị (bỏ false / [] / "").
- diagnostics -> chuỗi "L<line> <E|W|I|H>: <message>".
- auto_fixed -> chuỗi "L<line> <message>".
- JSON không thụt lề.
"""

from __future__ import annotations

import json
import ntpath
from typing import Any, Dict, List

_SEV_SHORT = {"error": "E", "warning": "W", "information": "I", "hint": "H"}


def _common_root(paths: List[str]) -> str:
    """Thư mục cha chung của các file (so không phân biệt hoa thường)."""
    dirs = [ntpath.dirname(p.replace("/", "\\")) for p in paths if p]
    if not dirs:
        return ""
    parts = [d.split("\\") for d in dirs]
    common: List[str] = []
    for segs in zip(*parts):
        if len({s.lower() for s in segs}) != 1:
            break
        common.append(segs[0])
    root = "\\".join(common)
    # Giữ tới Controllers để path còn lại dạng Dir\x.xml / Grid\x.xml dễ đọc
    low = root.lower()
    idx = low.rfind("\\controllers")
    if idx != -1:
        root = root[: idx + len("\\controllers")]
    return root if root.strip("\\") else ""


def _rel(path: str, root: str) -> str:
    p = path.replace("/", "\\")
    if root and p.lower().startswith(root.lower() + "\\"):
        return p[len(root) + 1:]
    return path


def _compact_file(r: Dict[str, Any], root: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"file": _rel(str(r.get("file", "")), root), "status": r.get("status")}
    for k, v in r.items():
        if k in ("file", "status", "diagnostics", "auto_fixed"):
            continue
        if v in (False, None, "", [], {}):
            continue
        out[k] = v
    if r.get("auto_fixed"):
        out["auto_fixed"] = [f'L{c.get("line", "?")} {c.get("message", "")}' for c in r["auto_fixed"]]
    if r.get("diagnostics"):
        out["diagnostics"] = [
            f'L{d.get("line", "?")} {_SEV_SHORT.get(d.get("severity", "error"), "E")}: {d.get("message", "")}'
            for d in r["diagnostics"]
        ]
    return out


def compact_acceptance_result(result: Dict[str, Any]) -> Dict[str, Any]:
    results = result.get("results") or []
    root = _common_root([str(r.get("file", "")) for r in results if r.get("status") != "invalid"])
    out: Dict[str, Any] = {}
    if result.get("success") is False:
        out["success"] = False
    if result.get("format_enabled"):
        out["format_enabled"] = True
    out["summary"] = {k: v for k, v in (result.get("summary") or {}).items() if v}
    if root and len(results) > 1:
        out["root"] = root
    else:
        root = ""
    out["results"] = [_compact_file(r, root) for r in results]
    for k, v in result.items():
        if k not in ("success", "format_enabled", "summary", "results", "invalid_files") and v:
            out[k] = v
    return out


def format_acceptance_result(result: Dict[str, Any]) -> str:
    return json.dumps(compact_acceptance_result(result), ensure_ascii=False, separators=(",", ":"))
