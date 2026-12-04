"""Tests cho check_reference_key_filter trong acceptance_xml."""

from __future__ import annotations

from pathlib import Path

from acceptance_xml.check_reference_key_filter import check_reference_key_filter
from acceptance_xml.service import acceptance_xml


def _write_ctrl(tmp_path: Path, folder: str, name: str, xml: str) -> Path:
    p = tmp_path / "App_Data" / "Controllers" / folder / f"{name}.xml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(xml, encoding="utf-8-sig")
    return p


def test_user_example_missing_set_reference_key_filter(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_hd" categoryIndex="1">
      <header v="Mã hợp đồng" e="Contract"></header>
      <items style="AutoComplete" controller="Contract" reference="ten_hd%l" key="status = '1'" check="1 = 1"/>
      <clientScript><![CDATA[onchange="onChange$Filter$ma_hd(this);"]]></clientScript>
    </field>
    <field name="ten_hd%l" readOnly="true" external="true" defaultValue="''" categoryIndex="1">
      <header v="" e=""></header>
    </field>
    <field name="ma_vv" categoryIndex="1">
      <header v="Mã dự án" e="Project"></header>
      <items style="AutoComplete" controller="Job" reference="ten_vv%l" key="status = '1' and ('{$%c[ma_hd]}' = '' or ma_vv in (select rtrim(ma_vv_hd) from dmhd where ma_hd = '{$%c[ma_hd]}'))" check="('{$%c[ma_hd]}' = '' or ma_vv in (select rtrim(ma_vv_hd) from dmhd where ma_hd = '{$%c[ma_hd]}'))"/>
      <clientScript><![CDATA[onchange="onChange$Filter$ma_vv(this);"]]></clientScript>
    </field>
    <field name="ten_vv%l" readOnly="true" external="true" defaultValue="''" categoryIndex="1">
      <header v="" e=""></header>
    </field>
    <field name="ma_td1" categoryIndex="1">
      <header v="Mã ngành" e="Business Line"></header>
      <items style="AutoComplete" controller="ManagementObject1" reference="ten_td1%l" key="status = '1' and (('{$%c[ma_vv]}' &lt;&gt; '' and ma_dtqt in (select rtrim(ma_td1_vv) from dmvv where ma_vv = '{$%c[ma_vv]}')) or ('{$%c[ma_vv]}' = '' and ('{$%c[ma_hd]}' = '' or ma_dtqt in (select rtrim(ma_td1_hd) from dmhd where ma_hd = '{$%c[ma_hd]}'))))" check="(('{$%c[ma_vv]}' &lt;&gt; '' and ma_dtqt in (select rtrim(ma_td1_vv) from dmvv where ma_vv = '{$%c[ma_vv]}')) or ('{$%c[ma_vv]}' = '' and ('{$%c[ma_hd]}' = '' or ma_dtqt in (select rtrim(ma_td1_hd) from dmhd where ma_hd = '{$%c[ma_hd]}'))))"/>
    </field>
    <field name="ten_td1%l" readOnly="true" external="true" defaultValue="''" categoryIndex="1">
      <header v="" e=""></header>
    </field>
  </fields>
  <script>
    <text>
      <![CDATA[
function onChange$Filter$ma_hd(o) {
  var f = o.parentForm;
  f.setReferenceKeyFilter('ma_vv');
}
]]>
    </text>
  </script>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcreftest", xml)
    diags = check_reference_key_filter(str(p), xml)
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    msg = diags[0]["message"]
    assert "ma_td1" in msg
    assert "ma_vv, ma_hd" in msg
    assert "setReferenceKeyFilter('ma_td1')" in msg
    assert "function onChange$Form$FieldRefName(o)" in msg
    # Line should point to <field name="ma_td1" ...>
    assert diags[0]["line"] == 20


def test_all_declared_ok_for_dir_and_lookup(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_bp">
      <header v="Bộ phận" e="Department"/>
      <items style="AutoComplete" controller="Department" reference="ten_bp%l" key="status = '1'" check="1 = 1"/>
    </field>
    <field name="ds_kho">
      <header v="Kho" e="Site"/>
      <items style="Lookup" controller="Site" key="status = '1'" check="ma_bp = '{$%c[ma_bp]}'"/>
    </field>
  </fields>
  <script>
    <text>
      <![CDATA[
function onChange$Dir$ma_bp(o) {
  var f = o.parentForm;
  f.setReferenceKeyFilter("ds_kho");
}
]]>
    </text>
  </script>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcdirok", xml)
    assert check_reference_key_filter(str(p), xml) == []


def test_lookup_missing_warns_in_dir(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ds_kho">
      <header v="Kho" e="Site"/>
      <items style="Lookup" controller="Site" key="status = '1'" check="ma_bp = '{$%c[ma_bp]}'"/>
    </field>
  </fields>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcdirwarn", xml)
    diags = check_reference_key_filter(str(p), xml)
    assert len(diags) == 1
    assert "ds_kho" in diags[0]["message"]
    assert "ma_bp" in diags[0]["message"]


def test_commented_out_set_reference_key_filter_still_warns(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_vv">
      <header v="Dự án" e="Project"/>
      <items style="AutoComplete" controller="Job" key="ma_hd = '{$%c[ma_hd]}'" check="1 = 1"/>
    </field>
  </fields>
  <!-- f.setReferenceKeyFilter('ma_vv'); -->
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zccomment", xml)
    diags = check_reference_key_filter(str(p), xml)
    assert len(diags) == 1
    assert "ma_vv" in diags[0]["message"]


def test_grid_and_non_target_styles_and_self_ref_ignored(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_kh">
      <header v="Khách hàng" e="Customer"/>
      <items style="AutoComplete" controller="Customer" key="ma_kh = '{$%c[ma_kh]}'" check="1 = 1"/>
    </field>
    <field name="loai">
      <header v="Loại" e="Type"/>
      <items style="DropDownList" key="x = '{$%c[ma_kh]}'"/>
    </field>
  </fields>
</dir>
"""
    p_filter = _write_ctrl(tmp_path, "Filter", "zcignore", xml)
    assert check_reference_key_filter(str(p_filter), xml) == []

    p_grid = _write_ctrl(tmp_path, "Grid", "zcgrid", xml.replace("{$%c[ma_kh]}", "{$%c[ma_hd]}"))
    assert check_reference_key_filter(str(p_grid), xml.replace("{$%c[ma_kh]}", "{$%c[ma_hd]}")) == []


def test_integration_with_acceptance_xml_service(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_hd">
      <header v="Mã hợp đồng" e="Contract"/>
      <items style="AutoComplete" controller="Contract" reference="ten_hd%l" key="status = '1'" check="1 = 1"/>
    </field>
    <field name="ma_vv">
      <header v="Mã dự án" e="Project"/>
      <items style="AutoComplete" controller="Job" reference="ten_vv%l" key="ma_hd = '{$%c[ma_hd]}'" check="1 = 1"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 100, 350"/>
      <item value="110: [ma_hd].Label, [ma_hd]"/>
      <item value="110: [ma_vv].Label, [ma_vv]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcsvc", xml)
    res = acceptance_xml(str(p), format=False)
    assert res["success"] is True
    file_res = res["results"][0]
    msgs = [d["message"] for d in file_res["diagnostics"]]
    assert any("setReferenceKeyFilter('ma_vv')" in m for m in msgs)


def test_hidden_referenced_field_ignored(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="form" categoryIndex="1">
      <header v="Mẫu báo cáo" e="Report Form"></header>
      <items style="AutoComplete" controller="ReportForm" reference="ten_form%l" key="ma_maubc = '{$%c[ma_maubc]}'" check="ma_maubc = '{$%c[ma_maubc]}'"/>
    </field>
    <field name="ma_maubc" isPrimaryKey="true" categoryIndex="1" allowNulls="false" defaultValue="'zctmutdtxtt'" clientDefault="'zctmutdtxtt'" hidden="true" readOnly="true">
      <header v="Mã mẫu báo cáo" e="Report Code"></header>
    </field>
  </fields>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zctmutdtxtt", xml)
    assert check_reference_key_filter(str(p), xml) == []


def test_hidden_and_visible_ref_fields_only_warns_visible(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_maubc" hidden="true" readOnly="true">
      <header v="Mã mẫu báo cáo" e="Report Code"></header>
    </field>
    <field name="ma_hd">
      <header v="Mã hợp đồng" e="Contract"></header>
    </field>
    <field name="form">
      <header v="Mẫu báo cáo" e="Report Form"></header>
      <items style="AutoComplete" controller="ReportForm" key="ma_maubc = '{$%c[ma_maubc]}' and ma_hd = '{$%c[ma_hd]}'" check="1 = 1"/>
    </field>
  </fields>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcmixedhidden", xml)
    diags = check_reference_key_filter(str(p), xml)
    assert len(diags) == 1
    msg = diags[0]["message"]
    assert "(ma_hd)" in msg
    assert "ma_maubc" not in msg


def test_hidden_main_field_ignored(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_hd">
      <header v="Mã hợp đồng" e="Contract"></header>
    </field>
    <field name="ma_vv" hidden="true">
      <header v="Mã dự án" e="Project"></header>
      <items style="AutoComplete" controller="Job" key="ma_hd = '{$%c[ma_hd]}'" check="1 = 1"/>
    </field>
  </fields>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zchiddenmain", xml)
    assert check_reference_key_filter(str(p), xml) == []
