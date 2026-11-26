"""`install-hook` / `uninstall-hook`: sửa settings.json của Claude Code và
công tắc acceptance_via_hook trong config_path.yaml."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict

from fastbusiness_mcp.config_paths import get_exe_dir, resolve_config_path_local

POST_MATCHER = "Edit|Write|MultiEdit|mcp__fastbusiness-mcp__clone_things"
# Nhận diện hook đã cài (cả bản script fbo-acceptance.js) để thay/gỡ.
_OWN_RE = re.compile(
    r"fbo-acceptance\.js|(fastbusiness_mcp\.exe|run_server\.py)\"?\s+hook\b", re.IGNORECASE
)
_FLAG_RE = re.compile(r"^acceptance_via_hook\s*:.*$", re.MULTILINE)


def settings_path() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "settings.json"


def hook_command() -> str:
    # Dấu "/" chạy được ở cả Git Bash lẫn cmd
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve().as_posix()}" hook'
    script = (get_exe_dir() / "run_server.py").as_posix()
    return f'"{Path(sys.executable).as_posix()}" "{script}" hook'


def remove_hooks(settings: Dict[str, Any]) -> None:
    """Bỏ hook của tool này, giữ nguyên mọi hook khác."""
    hooks = settings.get("hooks") or {}
    for event in list(hooks):
        groups = []
        for group in hooks[event]:
            items = group.get("hooks") or []
            kept = [h for h in items if not _OWN_RE.search(str(h.get("command", "")))]
            if len(kept) == len(items):
                groups.append(group)
            elif kept:
                groups.append({**group, "hooks": kept})
        if groups:
            hooks[event] = groups
        else:
            del hooks[event]


def add_hooks(settings: Dict[str, Any], command: str) -> None:
    remove_hooks(settings)
    hooks = settings.setdefault("hooks", {})
    hooks.setdefault("PostToolUse", []).append({
        "matcher": POST_MATCHER,
        "hooks": [{"type": "command", "command": command, "timeout": 30}],
    })
    hooks.setdefault("Stop", []).append({
        "matcher": "",
        "hooks": [{"type": "command", "command": command, "timeout": 120,
                   "statusMessage": "Đang chạy acceptance_xml"}],
    })


def set_flag(path: Path, enabled: bool) -> None:
    """Ghi acceptance_via_hook, giữ nguyên nội dung và comment khác."""
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    line = f"acceptance_via_hook: {'true' if enabled else 'false'}"
    if _FLAG_RE.search(text):
        text = _FLAG_RE.sub(line, text)
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        text += line + "\n"
    path.write_text(text, encoding="utf-8")


def run(enable: bool) -> int:
    path = settings_path()
    try:
        raw = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
        settings = json.loads(raw) if raw.strip() else {}
        if not isinstance(settings, dict):
            raise ValueError("nội dung không phải JSON object")
    except (OSError, ValueError) as e:
        print(f"[LỖI] Không đọc được {path}: {e}. Chưa thay đổi gì.", file=sys.stderr)
        return 1

    if enable:
        add_hooks(settings, hook_command())
    else:
        remove_hooks(settings)

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        backup = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        print(f"Đã sao lưu: {backup}", file=sys.stderr)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    config = resolve_config_path_local("config_path.yaml") or get_exe_dir() / "config_path.yaml"
    set_flag(config, enable)

    action = "Đã cài" if enable else "Đã gỡ"
    print(f"{action} hook acceptance trong {path}", file=sys.stderr)
    print(f"acceptance_via_hook = {str(enable).lower()} trong {config}", file=sys.stderr)
    print("Khởi động lại Claude Code để áp dụng.", file=sys.stderr)
    return 0
