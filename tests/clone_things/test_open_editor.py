"""Unit tests for open_editor helper (TC-FILE-*)."""

import os
from pathlib import Path
from unittest.mock import patch
from clone_things.open_editor import (
    open_file_for_user,
    _spawn_editor,
    _is_agent_scratchpad,
    _norm_for_compare,
    _find_window_folder,
)
from xml_fbograph.utils.any_path import reset_sticky_context


def test_open_file_disabled(tmp_path):
    f = tmp_path / "x.sql"
    f.write_text("--", encoding="utf-8")
    ok, reason = open_file_for_user(str(f), open_file=False)
    assert ok is False
    assert reason is not None and "open_file_disabled" in reason

    ok, reason = open_file_for_user(str(f), open_editor_cmd="none")
    assert ok is False
    assert reason is not None and "open_file_disabled" in reason


def test_open_file_spawn_success(tmp_path):
    """Không detect được cửa sổ project → code -r -g <file> (cửa sổ active gần nhất)."""
    f = tmp_path / "vlotus_sp228 (4).sql"
    f.write_text("--", encoding="utf-8")
    with patch("clone_things.open_editor._resolve_editor_path", return_value="C:\\dummy\\cursor.cmd"), \
         patch("clone_things.open_editor._open_window_folders", return_value=[]), \
         patch("subprocess.Popen") as mock_popen:
        mock_popen.return_value = None
        ok, reason = open_file_for_user(str(f), open_editor_cmd="cursor")
        assert ok is True
        assert reason is not None and "--reuse-window" in reason
        mock_popen.assert_called_once()
        args = mock_popen.call_args[0][0]
        # .cmd must go through cmd.exe /c; -r -g trước path file
        assert args[0].lower() == "cmd.exe"
        assert args[1].lower() == "/c"
        assert args[2].endswith("cursor.cmd")
        assert args[3] == "--reuse-window"
        assert args[4] == "--goto"
        assert args[5] == str(f.resolve())


def test_spawn_editor_quotes_spaces_via_argv(tmp_path):
    f = tmp_path / "SQL Temp"
    f.mkdir()
    sql = f / "vlotus_sp228 (4).sql"
    sql.write_text("GO\n", encoding="utf-8")
    with patch("subprocess.Popen") as mock_popen:
        mock_popen.return_value = None
        assert _spawn_editor(r"E:\cursor\resources\app\bin\cursor.CMD", str(sql)) is True
        args = mock_popen.call_args[0][0]
        assert " " in args[3] or "(" in args[3]


def test_open_file_fallback_soft_fail(tmp_path):
    f = tmp_path / "x.sql"
    f.write_text("--", encoding="utf-8")
    with patch("clone_things.open_editor._resolve_editor_path", return_value=None), \
         patch("clone_things.open_editor._open_window_folders", return_value=[]), \
         patch("os.startfile", side_effect=OSError("No association")):
        ok, reason = open_file_for_user(str(f), open_editor_cmd="cursor")
        assert ok is False
        assert reason is not None
        assert "open_file_failed" in reason


# ---------------------------------------------------------------------------
# Window targeting — chỉ truyền folder khi detect được cửa sổ đang mở nó
# ---------------------------------------------------------------------------


def test_spawn_editor_folder_before_file(tmp_path):
    """folder workspace (đã detect) được truyền trước file."""
    f = tmp_path / "x.sql"
    f.write_text("--", encoding="utf-8")
    proj = tmp_path / "PROJ"
    proj.mkdir()
    with patch("subprocess.Popen") as mock_popen:
        mock_popen.return_value = None
        assert _spawn_editor(
            r"E:\Microsoft VS Code\bin\code.cmd", str(f), folder=str(proj)
        ) is True
        args = mock_popen.call_args[0][0]
        assert args[0].lower() == "cmd.exe" and args[1].lower() == "/c"
        assert args[2].endswith("code.cmd")
        assert args[3] == str(proj.resolve())
        assert args[4] == str(f.resolve())


def test_spawn_editor_reuse_window(tmp_path):
    """reuse_window → --reuse-window --goto trước file, không kèm folder."""
    f = tmp_path / "x.sql"
    f.write_text("--", encoding="utf-8")
    with patch("subprocess.Popen") as mock_popen:
        mock_popen.return_value = None
        assert _spawn_editor(
            r"E:\Microsoft VS Code\bin\code.cmd", str(f), reuse_window=True
        ) is True
        args = mock_popen.call_args[0][0]
        assert args[3] == "--reuse-window"
        assert args[4] == "--goto"
        assert args[5] == str(f.resolve())


def test_open_file_window_matched(tmp_path):
    """Cửa sổ đang mở workspace là cha của project root → exe <ws> <file>."""
    f = tmp_path / "x.sql"
    f.write_text("--", encoding="utf-8")
    ws = tmp_path / "HOATP"
    proj = ws / "FBISP2421"
    proj.mkdir(parents=True)
    with patch("clone_things.open_editor._resolve_editor_path", return_value="C:\\dummy\\code.cmd"), \
         patch("clone_things.open_editor._open_window_folders", return_value=[str(ws)]), \
         patch("subprocess.Popen") as mock_popen:
        mock_popen.return_value = None
        ok, reason = open_file_for_user(
            str(f), open_editor_cmd="code", folder_hint=str(proj)
        )
        assert ok is True
        assert reason is not None and str(ws) in reason
        args = mock_popen.call_args[0][0]
        assert args[3] == str(ws)
        assert args[4] == str(f.resolve())


def test_open_file_no_context_reuse_window(tmp_path):
    """Không có folder_hint/project context → vẫn mở bằng -r -g (không skip)."""
    reset_sticky_context()
    try:
        f = tmp_path / "x.sql"
        f.write_text("--", encoding="utf-8")
        with patch("clone_things.open_editor._resolve_editor_path", return_value="C:\\dummy\\code.cmd"), \
             patch("clone_things.open_editor._open_window_folders", return_value=[]), \
             patch("subprocess.Popen") as mock_popen:
            mock_popen.return_value = None
            ok, reason = open_file_for_user(str(f), open_editor_cmd="code")
            assert ok is True
            assert reason is not None and "--reuse-window" in reason
            args = mock_popen.call_args[0][0]
            assert args[3] == "--reuse-window"
            assert args[4] == "--goto"
            assert args[5] == str(f.resolve())
    finally:
        reset_sticky_context()


def test_open_file_scratchpad_skipped(tmp_path, monkeypatch):
    """File trong %TEMP%\\...\\scratchpad → không tự mở."""
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.delenv("TMP", raising=False)
    scratch = tmp_path / "claude" / "session-1" / "scratchpad"
    scratch.mkdir(parents=True)
    f = scratch / "binhdien_3proc.sql"
    f.write_text("GO\n", encoding="utf-8")

    assert _is_agent_scratchpad(str(f)) is True
    assert _is_agent_scratchpad(str(tmp_path / "x.sql")) is False

    with patch("clone_things.open_editor._resolve_editor_path", return_value="C:\\dummy\\code.cmd"), \
         patch("subprocess.Popen") as mock_popen:
        ok, reason = open_file_for_user(
            str(f), open_editor_cmd="code", folder_hint=str(tmp_path)
        )
        assert ok is False
        assert reason is not None
        assert "open_file_skipped" in reason
        assert "scratchpad" in reason
        mock_popen.assert_not_called()


# ---------------------------------------------------------------------------
# Path normalization + window matching
# ---------------------------------------------------------------------------


def test_norm_for_compare_basic():
    assert _norm_for_compare("E:\\FBO\\HOATP\\") == "e:/fbo/hoatp"
    assert _norm_for_compare("e:/fbo/hoatp") == "e:/fbo/hoatp"
    assert _norm_for_compare("\\\\SRV\\share\\P\\") == "//srv/share/p"
    assert _norm_for_compare("") == ""
    assert _norm_for_compare(None) == ""


def test_find_window_folder_ancestor(tmp_path):
    """Workspace là cha của project root → match; không liên quan → None."""
    proj = "\\\\172.168.5.14\\CustomerPro\\FBI\\HOATP\\FBISP2421"
    windows = [
        "E:\\PythonProject\\mcp_fbo",
        "\\\\172.168.5.14\\CustomerPro\\FBI\\HOATP",
        "\\\\172.168.5.14\\CustomerPro",
    ]
    with patch(
        "clone_things.open_editor._open_window_folders", return_value=windows
    ):
        # match sâu nhất = HOATP (cha gần nhất của project root)
        assert _find_window_folder("code", proj) == "\\\\172.168.5.14\\CustomerPro\\FBI\\HOATP"
        # project chính là workspace → match chính nó
        assert _find_window_folder("code", windows[1]) == windows[1]
        # project không thuộc workspace nào → None
        assert _find_window_folder("code", "D:\\Other\\Proj") is None
        assert _find_window_folder("code", None) is None


def test_uri_to_path_and_workspace_file(tmp_path):
    from clone_things.open_editor import _uri_to_path

    assert _uri_to_path("file:///e%3A/PythonProject/mcp_fbo") == "e:/PythonProject/mcp_fbo"
    assert _uri_to_path("file://172.168.5.14/CustomerPro/FBI/HOATP") == "\\\\172.168.5.14\\CustomerPro\\FBI\\HOATP"
    assert _uri_to_path("not-a-uri") is None
