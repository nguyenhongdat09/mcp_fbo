"""Open editor helper for clone_things on Windows/Linux."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlparse


def _resolve_editor_path(cmd_name: str) -> str | None:
    """Resolve executable path from PATH, env var overrides, or default install locations."""
    env_var_map = {
        "cursor": "FBO_CURSOR_PATH",
        "code": "FBO_VSCODE_PATH",
        "antigravity": "FBO_ANTIGRAVITY_PATH",
        "antigravity-ide": "FBO_ANTIGRAVITY_PATH",
    }
    env_var = env_var_map.get(cmd_name.lower())
    if env_var:
        env_path = os.environ.get(env_var)
        if env_path and Path(env_path).exists():
            return str(Path(env_path))

    found = shutil.which(cmd_name)
    if found:
        return found

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates = {
            "cursor": [
                Path(local_app_data) / "Programs" / "cursor" / "resources" / "app" / "bin" / "cursor.cmd",
                Path(local_app_data) / "Programs" / "cursor" / "Cursor.exe",
            ],
            "code": [
                Path(local_app_data) / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd",
                Path(local_app_data) / "Programs" / "Microsoft VS Code" / "Code.exe",
            ],
            "antigravity": [
                Path(r"E:\Antigravity IDE\bin\antigravity-ide.cmd"),
                Path(r"E:\Antigravity IDE\Antigravity IDE.exe"),
            ],
            "antigravity-ide": [
                Path(r"E:\Antigravity IDE\bin\antigravity-ide.cmd"),
                Path(r"E:\Antigravity IDE\Antigravity IDE.exe"),
            ],
        }
        for path_obj in candidates.get(cmd_name.lower(), []):
            if path_obj.exists():
                return str(path_obj)

    # Extra common portable / custom installs (this machine)
    extra = {
        "cursor": [
            Path(r"E:\cursor\resources\app\bin\cursor.CMD"),
            Path(r"E:\cursor\resources\app\bin\cursor.cmd"),
            Path(r"E:\cursor\Cursor.exe"),
        ],
        "code": [
            Path(r"E:\Microsoft VS Code\bin\code.CMD"),
            Path(r"E:\Microsoft VS Code\bin\code.cmd"),
            Path(r"E:\Microsoft VS Code\Code.exe"),
        ],
        "antigravity": [
            Path(r"E:\Antigravity IDE\bin\antigravity-ide.cmd"),
            Path(r"E:\Antigravity IDE\bin\antigravity-ide.CMD"),
            Path(r"E:\Antigravity IDE\Antigravity IDE.exe"),
        ],
        "antigravity-ide": [
            Path(r"E:\Antigravity IDE\bin\antigravity-ide.cmd"),
            Path(r"E:\Antigravity IDE\bin\antigravity-ide.CMD"),
            Path(r"E:\Antigravity IDE\Antigravity IDE.exe"),
        ],
    }
    for path_obj in extra.get(cmd_name.lower(), []):
        if path_obj.exists():
            return str(path_obj)

    return None


def _is_agent_scratchpad(abs_path: str) -> bool:
    """File nằm trong scratchpad của agent (%TEMP%\\...\\scratchpad\\...).

    File này là workspace của agent (agent tự đọc/ghi), không cần bật editor —
    tránh popup sang cửa sổ đang focus khi user mở nhiều window.
    """
    try:
        p = Path(abs_path).resolve()
    except Exception:
        p = Path(abs_path)
    if "scratchpad" not in {part.lower() for part in p.parts}:
        return False
    for var in ("TEMP", "TMP"):
        temp = os.environ.get(var, "").strip()
        if not temp:
            continue
        try:
            p.relative_to(Path(temp).resolve())
            return True
        except Exception:
            continue
    return True


# ---------------------------------------------------------------------------
# Path normalization — UNC và ổ map coi là một
# ---------------------------------------------------------------------------


def _to_unc(path: str) -> str:
    """Ổ map (Z:\\...) → UNC (\\\\server\\share\\...) trên Windows.

    WNetGetUniversalNameW trả UNC đầy đủ cho cả path; fallback QueryDosDeviceW
    đọc \\Device\\LanmanRedirector khi WNet thất bại. Không phải drive-letter
    path (đã UNC, linux path) → giữ nguyên.
    """
    if os.name != "nt":
        return path
    p = str(path)
    drive, sep, tail = p.partition(":")
    if not (len(drive) == 1 and drive.isalpha() and sep and tail.startswith(("\\", "/"))):
        return p
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_int(len(buf))
        rc = ctypes.windll.mpr.WNetGetUniversalNameW(p, 1, buf, ctypes.byref(size))
        if rc == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        rc = ctypes.windll.kernel32.QueryDosDeviceW(drive + ":", buf, len(buf))
        if rc:
            raw = buf.value
            m = re.search(r"LanmanRedirector\\;[A-Za-z]:[0-9a-fA-F]*\\", raw)
            if m:
                unc_base = "\\\\" + raw[m.end():].lstrip("\\")
                return unc_base + tail
    except Exception:
        pass
    return p


def _norm_for_compare(path: str | Path | None) -> str:
    """Chuẩn hóa path để so sánh: quy UNC cho ổ map, '/' separator, bỏ trailing, lower."""
    if not path:
        return ""
    p = _to_unc(str(path).strip().strip('"'))
    p = p.replace("\\", "/")
    if p.startswith("//?/"):
        p = p[4:]
    return p.rstrip("/").lower()


# ---------------------------------------------------------------------------
# Project root — gốc chứa App_Data / Web.config
# ---------------------------------------------------------------------------


def _canonical_project_root(path: str) -> str:
    """Quy về project root thật (cắt tại App_Data, walk Web.config)."""
    try:
        from find_connect_by_path.path_resolver import get_project_root_from_path

        root = get_project_root_from_path(str(path))
        if root:
            return str(root)
    except Exception:
        pass
    return str(path)


def _project_root_hint(file_path: str, folder_hint: str | None = None) -> str | None:
    """Project root để match cửa sổ editor.

    Thứ tự: folder_hint truyền vào -> project root chứa file -> sticky
    project context (_LAST_PROJECT_ROOT). None khi không xác định được.
    """
    hint = (folder_hint or "").strip()
    if hint:
        return _canonical_project_root(hint)
    try:
        from find_connect_by_path.path_resolver import get_project_root_from_path

        root = get_project_root_from_path(file_path)
        if root:
            return str(root)
    except Exception:
        pass
    try:
        from xml_fbograph.utils.any_path import last_project_root

        root = last_project_root()
        if root:
            return str(root)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Open-window workspace detection — đọc Backups/*/workspaces.json của editor
# ---------------------------------------------------------------------------

# Tên thư mục %APPDATA% tương ứng từng editor họ VS Code
_EDITOR_APPDATA = {
    "code": ("Code", "Code - Insiders"),
    "cursor": ("Cursor",),
    "antigravity": ("Antigravity", "Antigravity IDE"),
    "antigravity-ide": ("Antigravity", "Antigravity IDE"),
}


def _uri_to_path(uri: str) -> str | None:
    """file:///e:/a/b hoặc file://server/share/b → local path."""
    if not uri or not uri.lower().startswith("file:"):
        return None
    try:
        parsed = urlparse(uri)
    except Exception:
        return None
    netloc = unquote(parsed.netloc or "")
    path = unquote(parsed.path or "")
    if netloc:
        return "\\\\" + netloc + path.replace("/", "\\")
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
        path = path.lstrip("/")
    return path or None


def _workspace_file_folders(config_path: str | None, add) -> None:
    """.code-workspace → folders[].path (relative theo thư mục file)."""
    if not config_path:
        return
    try:
        ws_file = Path(config_path)
        data = json.loads(ws_file.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception:
        return
    for entry in (data.get("folders") or []):
        p = str((entry or {}).get("path") or "").strip()
        if not p:
            continue
        p = _uri_to_path(p) or p
        pp = Path(p)
        if not pp.is_absolute():
            pp = ws_file.parent / pp
        add(str(pp))


def _open_window_folders(editor_name: str) -> list[str]:
    """Workspace folders của các cửa sổ editor đang mở.

    VS Code-family ghi %APPDATA%/<Product>/Backups/<window_id>/workspaces.json
    cho MỖI cửa sổ đang mở (dọn khi window đóng sạch): chứa "folder" URI cho
    single-folder workspace hoặc "workspace.configPath" trỏ .code-workspace.
    """
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return []
    folders: list[str] = []
    seen: set[str] = set()

    def _add(p: str | None) -> None:
        if not p:
            return
        norm = _norm_for_compare(p)
        if norm and norm not in seen:
            seen.add(norm)
            folders.append(p)

    for prod in _EDITOR_APPDATA.get(editor_name, ()):
        bdir = Path(appdata) / prod / "Backups"
        if not bdir.is_dir():
            continue
        try:
            backups = sorted(bdir.iterdir())
        except OSError:
            continue
        for entry in backups:
            wj = entry / "workspaces.json"
            if not wj.is_file():
                continue
            try:
                data = json.loads(wj.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            _add(_uri_to_path(str(data.get("folder") or "")))
            ws = data.get("workspace") or {}
            cfg_path = _uri_to_path(str(ws.get("configPath") or ""))
            _workspace_file_folders(cfg_path, _add)
    return folders


def _find_window_folder(editor_name: str, project_root: str | None) -> str | None:
    """Folder workspace đang mở là ancestor-or-equal của project_root.

    Chọn match sâu nhất (workspace gần project nhất). None khi không có
    cửa sổ nào match hoặc chưa biết project_root.
    """
    if not project_root:
        return None
    root_norm = _norm_for_compare(project_root)
    if not root_norm:
        return None
    best: tuple[int, str] | None = None
    for ws in _open_window_folders(editor_name):
        wn = _norm_for_compare(ws)
        if not wn:
            continue
        if root_norm == wn or root_norm.startswith(wn + "/"):
            depth = wn.count("/")
            if best is None or depth > best[0]:
                best = (depth, ws)
    return best[1] if best else None


# ---------------------------------------------------------------------------
# Spawn
# ---------------------------------------------------------------------------

# Editor họ VS Code (cùng CLI semantics):
#   `exe <folder> <file>` → mở file trong cửa sổ ĐANG mở <folder>
#     (folder chỉ được truyền khi detect được cửa sổ đang mở nó —
#      truyền folder không có cửa sổ nào → VS Code BẬT CỬA SỔ MỚI)
#   `exe --reuse-window --goto <file>` → mở vào cửa sổ active gần nhất,
#     không bao giờ tạo cửa sổ mới khi đã có cửa sổ.
_VSCODE_FAMILY = {"code", "cursor", "antigravity", "antigravity-ide"}


def _spawn_editor(
    exe: str,
    file_path: str,
    folder: str | None = None,
    reuse_window: bool = False,
) -> bool:
    """
    Non-blocking spawn. Critical on Windows:
    - path may contain spaces / parentheses (e.g. E:\\SQL Temp\\vlotus_sp228 (4).sql)
    - .cmd/.bat must go through cmd.exe /c
    - do NOT use shell=True with unquoted paths (silent no-open)
    - folder (workspace đang mở trong 1 cửa sổ) được truyền TRƯỚC file để
      VS Code-fork mở file trong cửa sổ đó — chỉ dùng khi đã detect được
      cửa sổ, nếu không sẽ bật cửa sổ mới.
    - reuse_window: thêm --reuse-window --goto → file vào cửa sổ active
      gần nhất thay vì cửa sổ mới.
    """
    abs_path = str(Path(file_path).resolve())
    exe_lower = exe.lower()
    if folder:
        tail = [folder, abs_path]
    elif reuse_window:
        tail = ["--reuse-window", "--goto", abs_path]
    else:
        tail = [abs_path]

    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(
            subprocess, "DETACHED_PROCESS", 0x00000008
        )
        if exe_lower.endswith((".cmd", ".bat")):
            args = ["cmd.exe", "/c", exe] + tail
        else:
            args = [exe] + tail
        try:
            subprocess.Popen(
                args,
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                close_fds=True,
            )
            return True
        except Exception:
            return False

    try:
        subprocess.Popen(
            [exe] + tail,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False


def open_file_for_user(
    file_path: str,
    open_editor_cmd: str = "auto",
    open_file: bool = True,
    folder_hint: str | None = None,
) -> tuple[bool, str | None]:
    """
    Open file in editor for user visibility.
    Returns (opened, reason) — reason mô tả rõ kết quả cả khi thành công
    (đã mở vào cửa sổ nào) lẫn khi không mở (tắt bởi config / lỗi).

    Editor họ VS Code:
    - Có cửa sổ đang mở workspace là ancestor của project root →
      `exe <workspace> <file>` (file vào đúng cửa sổ project).
    - Không detect được cửa sổ phù hợp → `exe --reuse-window --goto <file>`
      (cửa sổ active gần nhất) — KHÔNG bao giờ bật cửa sổ mới.
    - File trong scratchpad của agent (%TEMP%\\...\\scratchpad) → không mở.
    """
    if not open_file:
        return False, "open_file_disabled: open_file=false (param/config)"
    if str(open_editor_cmd or "").lower() == "none":
        return False, "open_file_disabled: open_editor_cmd=none"

    cmd_mode = str(open_editor_cmd or "auto").lower().strip()
    abs_path = str(Path(file_path).resolve())
    if not Path(abs_path).exists():
        return False, f"open_file_failed: file does not exist: {abs_path}"

    if _is_agent_scratchpad(abs_path):
        return False, f"open_file_skipped: file trong agent scratchpad, chỉ trả path: {abs_path}"

    project_root = _project_root_hint(abs_path, folder_hint)

    tried: list[str] = []
    spawned_reason: str | None = None

    def _try(name: str) -> bool:
        nonlocal spawned_reason
        exe = _resolve_editor_path(name)
        if not exe:
            tried.append(f"{name}=not_found")
            return False
        if name in _VSCODE_FAMILY:
            ws = _find_window_folder(name, project_root)
            if ws:
                ok = _spawn_editor(exe, abs_path, folder=ws)
                tried.append(f"{name}={'ok' if ok else 'spawn_failed'}:{exe}")
                if ok:
                    spawned_reason = f"opened via {name}: window '{ws}' (workspace chứa project root)"
                return ok
            ok = _spawn_editor(exe, abs_path, reuse_window=True)
            tried.append(f"{name}={'ok' if ok else 'spawn_failed'}:{exe}")
            if ok:
                spawned_reason = (
                    f"opened via {name} --reuse-window (last active window"
                    + (", no window matched project root" if project_root else ", no project context")
                    + ")"
                )
            return ok
        ok = _spawn_editor(exe, abs_path)
        tried.append(f"{name}={'ok' if ok else 'spawn_failed'}:{exe}")
        if ok:
            spawned_reason = f"opened via {name}"
        return ok

    spawned = False
    if cmd_mode == "cursor":
        spawned = _try("cursor")
    elif cmd_mode == "code":
        spawned = _try("code")
    elif cmd_mode in ("antigravity", "antigravity-ide"):
        spawned = _try("antigravity-ide") or _try("antigravity")
    elif cmd_mode == "os":
        spawned = False
    elif cmd_mode == "auto":
        from .file_manager import is_antigravity_ide
        if is_antigravity_ide():
            spawned = _try("antigravity-ide") or _try("antigravity") or _try("cursor") or _try("code")
        else:
            spawned = _try("cursor") or _try("code") or _try("antigravity-ide")
    else:
        spawned = _try(cmd_mode)

    if spawned:
        return True, spawned_reason

    if hasattr(os, "startfile"):
        try:
            os.startfile(abs_path)  # type: ignore[attr-defined]
            return True, "opened via os.startfile"
        except Exception as e:
            detail = "; ".join(tried) if tried else "no editor tried"
            return False, f"open_file_failed: startfile={e}; tried={detail}"

    detail = "; ".join(tried) if tried else f"cmd={open_editor_cmd}"
    return False, f"open_file_failed: could not open editor; tried={detail}"
