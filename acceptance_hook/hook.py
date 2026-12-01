"""`fastbusiness_mcp.exe hook` — đọc JSON hook của Claude Code từ stdin.

PostToolUse: gom file FBO/FBI vừa sửa. Stop: lint cả danh sách một lần.
Chỉ in ra stdout đúng một JSON (hoặc không in gì).
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastbusiness_mcp.config_paths import get_exe_dir

PROJECT_RE = re.compile(r"\\CustomerPro\\", re.IGNORECASE)
TARGET_RES = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\\App_Data\\Controllers\\(Dir|Grid|Filter)\\.*\.xml$",
        r"\\App_Data\\Controllers\\Options\\Message\.xml$",
        r"\.aspx$",  # trang nằm ngoài App_Data
    )
]
MAX_LINES = 40

Linter = Callable[[List[str]], Dict[str, Any]]


def _norm(path: Any) -> str:
    return str(path or "").replace("/", "\\")


def in_customer_pro(path: str) -> bool:
    if PROJECT_RE.search(path):
        return True
    # Ổ map (vd Z:) không chứa tên share: đổi về UNC rồi mới xét
    try:
        return bool(PROJECT_RE.search(os.path.realpath(path)))
    except OSError:
        return False


def is_target(path: str) -> bool:
    return any(r.search(path) for r in TARGET_RES) and in_customer_pro(path)


def changed_files(data: Dict[str, Any]) -> List[str]:
    """File từ Edit/Write, hoặc danh sách file clone_things vừa copy."""
    tool_input = data.get("tool_input") or {}
    if not str(data.get("tool_name") or "").endswith("clone_things"):
        return [_norm(tool_input.get("file_path"))]

    files: List[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return
        if isinstance(value, list):
            for item in value:
                visit(item)
            return
        if not isinstance(value, dict):
            return
        root = value.get("project_target") or value.get("project_source") or value.get("project_root")
        if root and isinstance(value.get("copied"), list):
            for rel in value["copied"]:
                files.append(_norm(root).rstrip("\\") + "\\" + _norm(rel).lstrip("\\"))
        if value.get("path_to_pasted"):
            files.append(_norm(value["path_to_pasted"]))
        visit(value.get("text"))
        visit(value.get("content"))

    visit(data.get("tool_response"))
    return files


def collect(data: Dict[str, Any], base: Path) -> None:
    files = [f for f in changed_files(data) if is_target(f)]
    if files:
        with open(f"{base}.list", "a", encoding="utf-8") as fh:
            fh.write("\n".join(files) + "\n")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def run_lint(files: List[str]) -> Dict[str, Any]:
    """Gọi thẳng acceptance_xml, kết quả rút gọn giống MCP tool."""
    import yaml

    from acceptance_xml import acceptance_xml
    from acceptance_xml.formatter import compact_acceptance_result
    from fastbusiness_mcp.config_paths import resolve_config_path
    from fastbusiness_mcp.license import verify_and_enforce_license

    verify_and_enforce_license()
    cfg_path = resolve_config_path("config.yaml")
    cfg = (yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}) if cfg_path else {}
    return compact_acceptance_result(
        acceptance_xml(
            file_paths=files,
            format_in_acceptance_default=bool(cfg.get("format_in_acceptance", False)),
        )
    )


def problems(report: Dict[str, Any]) -> List[str]:
    """Chỉ giữ error, cảnh báo thiếu cột trong information, thiếu độ rộng view Dir và thiếu setReferenceKeyFilter."""
    lines: List[str] = []
    for result in report.get("results") or []:
        diags = [
            d for d in result.get("diagnostics") or []
            if re.match(r"L\S+ E:", d)
            or re.match(r"L\S+ W:.*(information=|Độ rộng đoạn|setReferenceKeyFilter)", d)
        ]
        failed = result.get("status") == "error" and result.get("message")
        if not diags and not failed:
            continue
        root = report.get("root")
        lines.append(f"{root}\\{result['file']}" if root else str(result.get("file", "")))
        if result.get("message"):
            lines.append("  " + result["message"])
        lines.extend("  " + d for d in diags)
    return lines


def lint(base: Path, linter: Linter = run_lint) -> Optional[Dict[str, Any]]:
    pending, busy, last = (Path(f"{base}.{ext}") for ext in ("list", "busy", "last"))
    # Chuyển sang .busy để file được gom trong lúc đang lint không bị mất;
    # .busy còn lại từ lần lint lỗi/bị ngắt được lint tiếp.
    queued = _read(pending)
    if queued:
        with open(busy, "a", encoding="utf-8") as fh:
            fh.write(queued)
        pending.unlink()
    unique = {f.lower(): f for f in _read(busy).split("\n") if f}
    files = [f for f in unique.values() if Path(f).is_file()]
    if not files:
        busy.unlink(missing_ok=True)
        return None
    try:
        report = linter(files)
    except (Exception, SystemExit) as e:  # SystemExit: license không hợp lệ
        return {"systemMessage": f"acceptance hook chưa lint được {len(files)} file: {e!r}"}
    busy.unlink(missing_ok=True)

    lines = problems(report)
    if not lines:
        last.unlink(missing_ok=True)
        return {"systemMessage": f"acceptance: {len(files)} file không có lỗi"}
    text = "\n".join(lines[:MAX_LINES])
    if len(lines) > MAX_LINES:
        text += f"\n... còn {len(lines) - MAX_LINES} dòng"
    # Cùng một bộ lỗi chỉ chặn một lần, tránh lặp vô hạn với lỗi không sửa được.
    if _read(last) == text:
        return {"systemMessage": "acceptance vẫn còn lỗi:\n" + text}
    last.write_text(text, encoding="utf-8")
    changed = any(r.get("changed") or r.get("bom_added") for r in report.get("results") or [])
    note = " Hook đã ghi vào file (BOM/auto-fix): đọc lại trước khi Edit." if changed else ""
    return {
        "decision": "block",
        "reason": "Hook acceptance_xml phát hiện lỗi, sửa rồi kết thúc lượt "
                  "(hook tự kiểm lại)." + note + "\n" + text,
    }


def handle(data: Dict[str, Any], state_dir: Optional[Path] = None,
           linter: Linter = run_lint) -> Optional[Dict[str, Any]]:
    session = re.sub(r"[^\w-]", "", str(data.get("session_id") or "x"))
    base = (state_dir or Path(tempfile.gettempdir())) / f"fbo-acceptance-{session}"
    event = data.get("hook_event_name")
    if event == "PostToolUse":
        collect(data, base)
    elif event == "Stop":
        return lint(base, linter)
    return None


def main() -> None:
    os.chdir(get_exe_dir())  # key.json và logs nằm cạnh exe
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        out = handle(data)
    except Exception as e:
        out = {"systemMessage": f"acceptance hook lỗi: {e}"}
    if out:
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
        sys.stdout.flush()
