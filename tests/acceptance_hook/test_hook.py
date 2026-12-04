import json

import pytest

from acceptance_hook import hook, install
from acceptance_xml.check_view_width import check_view_dir_width


@pytest.mark.parametrize("path, expected", [
    (r"\\172.168.5.14\CustomerPro\FBO\MesserHP-SP225\SP225\App_Data\Controllers\Grid\SVTran.xml", True),
    (r"\\172.168.5.14\CustomerPro\FAW\A\App_Data\Controllers\Dir\x.xml", True),
    (r"Y:\FAW\A\App_Data\Controllers\Options\Message.xml", True),
    (r"Y:\FBO\A\Main\SV.aspx", True),
    (r"Y:\FBO\A\App_Data\Controllers\Include\a.xml", False),
    (r"Y:\FBO\A\App_Data\Controllers\Dir\a.txt", False),
    (r"Y:\FBO\A\Controllers\Dir\a.xml", False),
    (r"E:\x\App_Data\Controllers\Dir\a.xml", False),
])
def test_is_target(path, expected, monkeypatch):
    # Giả lập ổ Y: map tới share CustomerPro
    monkeypatch.setattr(
        hook.os.path, "realpath",
        lambda p: p.replace("Y:", r"\\172.168.5.14\CustomerPro"),
    )
    assert hook.is_target(path) is expected


def test_changed_files_from_clone_things():
    data = {
        "tool_name": "mcp__fastbusiness-mcp__clone_things",
        "tool_response": [{"type": "text", "text": json.dumps({
            "project_target": "Z:/FBO/A", "copied": ["App_Data/Controllers/Dir/KL.xml"],
        })}],
    }
    assert hook.changed_files(data) == [r"Z:\FBO\A\App_Data\Controllers\Dir\KL.xml"]


@pytest.fixture
def session(tmp_path, monkeypatch):
    target = tmp_path / "Controllers" / "Dir" / "A.xml"
    target.parent.mkdir(parents=True)
    target.write_text("<dir/>", encoding="utf-8")
    monkeypatch.setattr(hook, "is_target", lambda f: f.endswith(".xml"))

    def edit():
        hook.handle({"session_id": "s", "hook_event_name": "PostToolUse", "tool_name": "Edit",
                     "tool_input": {"file_path": str(target)}}, tmp_path)

    def stop(linter):
        return hook.handle({"session_id": "s", "hook_event_name": "Stop"}, tmp_path, linter)

    return edit, stop


def _report(*diags):
    return lambda files: {"results": [{"file": files[0], "status": "error", "diagnostics": list(diags)}]}


def test_stop_without_edit_is_silent(session):
    _, stop = session
    assert stop(_report("L1 E: x")) is None


def test_same_errors_block_only_once(session):
    edit, stop = session
    edit()
    edit()
    first = stop(_report("L1 E: loi", "L2 W: khac"))
    assert first["decision"] == "block"
    assert "L1 E: loi" in first["reason"]
    assert "L2 W: khac" in first["reason"]
    assert stop(_report("L1 E: loi", "L2 W: khac")) is None
    edit()
    assert "decision" not in stop(_report("L1 E: loi", "L2 W: khac"))


def test_any_warning_blocks(session):
    edit, stop = session
    edit()
    assert stop(_report("L2 W: khac"))["decision"] == "block"
    edit()
    assert stop(_report('L3 W: Field "a": information="x" thiếu cột'))["decision"] == "block"


def test_view_width_warning_blocks(session):
    edit, stop = session
    edit()
    diags = check_view_dir_width('<view id="Dir">\n<item value="100, 100, 300"/>\n</view>')
    line = f'L2 W: {diags[0]["message"]}'
    result = stop(_report(line))
    assert result["decision"] == "block"
    assert line in result["reason"]


def test_reference_key_filter_warning_blocks(session):
    edit, stop = session
    edit()
    line = (
        "L10 W: Trường ma_td1 cần được reload lại khi các trường tham chiếu đến nó (ma_vv, ma_hd) "
        "thay đổi value nên cần setReferenceKeyFilter('ma_td1')."
    )
    result = stop(_report(line))
    assert result["decision"] == "block"
    assert "setReferenceKeyFilter('ma_td1')" in result["reason"]


def test_missing_script_warning_blocks(session):
    edit, stop = session
    edit()
    line = (
        "L2 W: File Dir chưa khai báo thẻ <script>. "
        'Theo chuẩn FBO, luôn phải khai báo <command event="Loading">, <command event="Closing"> '
        "và thẻ <script>.\n<script></script>"
    )
    result = stop(_report(line))
    assert result["decision"] == "block"
    assert "chưa khai báo thẻ <script>" in result["reason"]


def test_failed_lint_is_retried(session):
    edit, stop = session
    edit()

    def broken(files):
        raise SystemExit(1)

    assert "chưa lint được" in stop(broken)["systemMessage"]
    assert stop(_report("L1 E: loi"))["decision"] == "block"


def test_install_keeps_other_hooks_and_replaces_old_ones():
    settings = {"hooks": {
        "Stop": [{"matcher": "", "hooks": [{"command": 'node "C:/x/fbo-acceptance.js"'}]}],
        "PostToolUse": [{"matcher": "Edit", "hooks": [{"command": "node other.js"}]}],
    }}
    command = '"E:/m/fastbusiness_mcp.exe" hook'
    install.add_hooks(settings, command)
    install.add_hooks(settings, command)
    assert [h["command"] for g in settings["hooks"]["Stop"] for h in g["hooks"]] == [command]
    assert len(settings["hooks"]["PostToolUse"]) == 2
    install.remove_hooks(settings)
    assert settings["hooks"] == {"PostToolUse": [{"matcher": "Edit", "hooks": [{"command": "node other.js"}]}]}


def test_set_flag_preserves_content(tmp_path):
    config = tmp_path / "config_path.yaml"
    config.write_text('# ghi chú\nuser_name: "A"\n', encoding="utf-8")
    install.set_flag(config, True)
    install.set_flag(config, False)
    assert config.read_text(encoding="utf-8") == '# ghi chú\nuser_name: "A"\nacceptance_via_hook: false\n'
