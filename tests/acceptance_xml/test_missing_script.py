"""Tests cho check_missing_script trong acceptance_xml."""

from __future__ import annotations

from pathlib import Path

from acceptance_xml.check_missing_script import check_missing_script
from acceptance_xml.service import acceptance_xml


def _write_ctrl(tmp_path: Path, folder: str, name: str, xml: str) -> Path:
    p = tmp_path / "App_Data" / "Controllers" / folder / f"{name}.xml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(xml, encoding="utf-8-sig")
    return p


def test_dir_missing_script_warns_with_example(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir table="zccncput" code="ky" order="ky" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ky"><header v="Kỳ" e="Period"/></field>
  </fields>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zccncput", xml)
    diags = check_missing_script(str(p), xml)
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    assert diags[0]["line"] == 2
    msg = diags[0]["message"]
    assert "File Dir chưa khai báo thẻ <script>" in msg
    assert 'event="Loading"' in msg
    assert 'event="Closing"' in msg
    assert "load$CostEstimateForm" in msg
    assert "close$CostEstimateForm" in msg
    assert "on$CostEstimateForm$ResponseComplete" in msg


def test_filter_missing_script_warns_with_example(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ky"><header v="Kỳ" e="Period"/></field>
  </fields>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcrpt", xml)
    diags = check_missing_script(str(p), xml)
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    msg = diags[0]["message"]
    assert "File Filter chưa khai báo thẻ <script>" in msg
    assert "load$CostEstimateForm" in msg


def test_grid_missing_script_warns_with_grid_example(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<grid table="crdmnhhh" code="ma_nh" order="ma_nh" xmlns="urn:schemas-fast-com:data-grid">
  <fields>
    <field name="ma_nh"><header v="Mã nhóm" e="Group Code"/></field>
  </fields>
</grid>
"""
    p = _write_ctrl(tmp_path, "Grid", "crItemGroup", xml)
    diags = check_missing_script(str(p), xml)
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    assert diags[0]["line"] == 2
    msg = diags[0]["message"]
    assert "File Grid chưa khai báo thẻ <script>" in msg
    assert 'event="Loading"' in msg
    assert 'event="Closing"' in msg
    assert "load$ItemGroupGrid" in msg
    assert "dispose$ItemGroupGrid" in msg
    assert "on$ItemGroupGrid$ExecuteCommand" in msg
    assert "on$ItemGroupGrid$ResponseComplete" in msg


def test_dir_filter_grid_with_script_ok(tmp_path: Path):
    dir_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir xmlns="urn:schemas-fast-com:data-dir">
  <script><text><![CDATA[function load$X(f) {}]]></text></script>
</dir>
"""
    grid_xml = """<?xml version="1.0" encoding="utf-8"?>
<grid xmlns="urn:schemas-fast-com:data-grid">
  <script><text><![CDATA[function load$G(g) {}]]></text></script>
</grid>
"""
    assert check_missing_script(str(_write_ctrl(tmp_path, "Dir", "a", dir_xml)), dir_xml) == []
    assert check_missing_script(str(_write_ctrl(tmp_path, "Filter", "b", dir_xml)), dir_xml) == []
    assert check_missing_script(str(_write_ctrl(tmp_path, "Grid", "c", grid_xml)), grid_xml) == []


def test_commented_script_and_client_script_still_warn(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="a">
      <clientScript><![CDATA[onchange="x(this);"]]></clientScript>
    </field>
  </fields>
  <!-- <script><text></text></script> -->
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "commented", xml)
    diags = check_missing_script(str(p), xml)
    assert len(diags) == 1
    assert "chưa khai báo thẻ <script>" in diags[0]["message"]


def test_script_from_entity_is_accepted(tmp_path: Path):
    ent_file = tmp_path / "App_Data" / "Controllers" / "Include" / "MyScript.ent"
    ent_file.parent.mkdir(parents=True, exist_ok=True)
    ent_file.write_text(
        "<script><text><![CDATA[function load$E(f) {}]]></text></script>",
        encoding="utf-8",
    )
    xml = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE dir [
  <!ENTITY MyScript SYSTEM "..\\Include\\MyScript.ent">
]>
<dir xmlns="urn:schemas-fast-com:data-dir">
  &MyScript;
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "withent", xml)
    assert check_missing_script(str(p), xml) == []


def test_other_folder_ignored(tmp_path: Path):
    xml = '<?xml version="1.0" encoding="utf-8"?><report/>'
    p = _write_ctrl(tmp_path, "Report", "r1", xml)
    assert check_missing_script(str(p), xml) == []


def test_integration_with_acceptance_xml_service(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<grid table="dmtest" code="ma" order="ma" xmlns="urn:schemas-fast-com:data-grid">
  <title v="Test" e="Test"/>
  <fields>
    <field name="ma" isPrimaryKey="true" width="100">
      <header v="Mã" e="Code"/>
    </field>
  </fields>
  <views>
    <view id="Grid">
      <field name="ma"/>
    </view>
  </views>
</grid>
"""
    p = _write_ctrl(tmp_path, "Grid", "dmtest", xml)
    res = acceptance_xml(str(p), format=False)
    assert res["success"] is True
    msgs = [d["message"] for d in res["results"][0]["diagnostics"]]
    assert any("File Grid chưa khai báo thẻ <script>" in m for m in msgs)
