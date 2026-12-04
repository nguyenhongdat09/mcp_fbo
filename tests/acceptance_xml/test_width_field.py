"""Tests cho check_width_field trong acceptance_xml."""

from __future__ import annotations

from pathlib import Path

from acceptance_xml.check_width_field import check_width_field
from acceptance_xml.service import acceptance_xml


def _write_ctrl(tmp_path: Path, folder: str, name: str, xml: str) -> Path:
    p = tmp_path / "App_Data" / "Controllers" / folder / f"{name}.xml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(xml, encoding="utf-8-sig")
    return p


def test_user_example_ky_ok_nam_thieu_70(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ky" type="Decimal" dataFormatString="#0">
      <header v="Kỳ" e="Period"/>
    </field>
    <field name="nam" type="Decimal" dataFormatString="###0">
      <header v="Năm" e="Year"/>
    </field>
    <field name="ma_kh"><header v="Khách hàng" e="Customer"/></field>
    <field name="ma_dvcs"><header v="Đơn vị" e="Unit"/></field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11---: [ky].Label, [ky]"/>
      <item value="11---: [nam].Label, [nam]"/>
      <item value="110100: [ma_kh].Label, [ma_kh], [ten_kh%l]"/>
      <item value="11000: [ma_dvcs].Label, [ma_dvcs]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcperiod", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    msg = diags[0]["message"]
    assert "[nam]" in msg
    assert "độ rộng 30" in msg
    assert "thiếu 70" in msg
    assert "100" in msg
    assert "/fbo-ui-design-view-field" in msg


def test_ky_30_and_nam_100_via_110_ok(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ky" type="Decimal" dataFormatString="#0"/>
    <field name="nam" type="Decimal" dataFormatString="###0"/>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11---: [ky].Label, [ky]"/>
      <item value="110: [nam].Label, [nam]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcok", xml)
    assert check_width_field(str(p), xml) == []


def test_datetime_format_must_be_100(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ngay_ok" type="DateTime" dataFormatString="@datetimeFormat">
      <header v="Ngày ok" e="Date OK"/>
    </field>
    <field name="ngay_thieu" type="DateTime" dataFormatString="@datetimeFormat">
      <header v="Ngày thiếu" e="Date Short"/>
    </field>
    <field name="ngay_thua" type="DateTime" dataFormatString="@datetimeFormat">
      <header v="Ngày thừa" e="Date Long"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="110--: [ngay_ok].Label, [ngay_ok]"/>
      <item value="11---: [ngay_thieu].Label, [ngay_thieu]"/>
      <item value="1100-: [ngay_thua].Label, [ngay_thua]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcdate", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 2
    assert "[ngay_thieu]" in diags[0]["message"] and "thiếu 70" in diags[0]["message"]
    assert "[ngay_thua]" in diags[1]["message"] and "thừa 100" in diags[1]["message"]
    assert all("/fbo-ui-design-view-field" in d["message"] for d in diags)


def test_lookup_min_450(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_dvcs_ok">
      <header v="Đơn vị" e="Unit"/>
      <items style="Lookup" controller="Unit" key="status = '1'" check="1 = 1"/>
    </field>
    <field name="ma_dvcs_small">
      <header v="Đơn vị nhỏ" e="Unit Small"/>
      <items style="Lookup" controller="Unit" key="status = '1'" check="1 = 1"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 150"/>
      <item value="110000: [ma_dvcs_ok].Label, [ma_dvcs_ok]"/>
      <item value="11000-: [ma_dvcs_small].Label, [ma_dvcs_small]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zclookup", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 1
    msg = diags[0]["message"]
    assert "[ma_dvcs_small]" in msg
    assert "300" in msg
    assert "450" in msg
    assert "lookup dạng danh sách" in msg
    assert "/fbo-ui-design-view-field" in msg


def test_mask_checkbox_boolean_max_30(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="f_mask_ok"><items style="Mask"/></field>
    <field name="f_mask_wide"><items style="Mask"/></field>
    <field name="f_cb_ok"><items style="CheckBox"/></field>
    <field name="f_cb_wide"><items style="CheckBox"/></field>
    <field name="f_bool_ok" type="Boolean"/>
    <field name="f_bool_wide" type="Boolean"/>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11---: [f_mask_ok].Label, [f_mask_ok]"/>
      <item value="110--: [f_mask_wide].Label, [f_mask_wide]"/>
      <item value="11---: [f_cb_ok].Label, [f_cb_ok]"/>
      <item value="110--: [f_cb_wide].Label, [f_cb_wide]"/>
      <item value="11---: [f_bool_ok].Label, [f_bool_ok]"/>
      <item value="110--: [f_bool_wide].Label, [f_bool_wide]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zccompact", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 3
    names = [d["message"] for d in diags]
    assert "[f_mask_wide]" in names[0] and "quá dài" in names[0]
    assert "[f_cb_wide]" in names[1] and "quá dài" in names[1]
    assert "[f_bool_wide]" in names[2] and "quá dài" in names[2]
    assert all("/fbo-ui-design-view-field" in m for m in names)


def test_mask_with_uppercase_format_checks_min_100(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="so_ct" dataFormatString="@upperCaseFormat">
      <header v="Số chứng từ" e="Voucher No."/>
      <items style="Mask"></items>
    </field>
    <field name="so_ct_hep" dataFormatString="@upperCaseFormat">
      <header v="Số hẹp" e="Short"/>
      <items style="Mask"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="110--: [so_ct].Label, [so_ct]"/>
      <item value="11---: [so_ct_hep].Label, [so_ct_hep]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcmaskupper", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 1
    assert "[so_ct_hep]" in diags[0]["message"]
    assert "< 100" in diags[0]["message"]


def test_normal_field_min_100(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_ok_100"><header v="Mã 100" e="Code 100"/></field>
    <field name="ma_ok_wide"><header v="Mã rộng" e="Code Wide"/></field>
    <field name="ma_narrow"><header v="Mã hẹp" e="Code Narrow"/></field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="110--: [ma_ok_100].Label, [ma_ok_100]"/>
      <item value="11000: [ma_ok_wide].Label, [ma_ok_wide]"/>
      <item value="11---: [ma_narrow].Label, [ma_narrow]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcnormal", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 1
    msg = diags[0]["message"]
    assert "[ma_narrow]" in msg
    assert "30" in msg
    assert "< 100" in msg
    assert "/fbo-ui-design-view-field" in msg


def test_excess_width_warns_thua(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ky" type="Decimal" dataFormatString="#0"/>
    <field name="nam" type="Decimal" dataFormatString="###0"/>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11000: [ky].Label, [ky]"/>
      <item value="11000: [nam].Label, [nam]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcexcess", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 2
    assert "thừa 270" in diags[0]["message"]
    assert "thừa 200" in diags[1]["message"]
    assert all("/fbo-ui-design-view-field" in d["message"] for d in diags)


def test_category_columns_used_for_category_index(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ky" type="Decimal" dataFormatString="#0" categoryIndex="2"/>
    <field name="nam" type="Decimal" dataFormatString="###0" categoryIndex="2"/>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 100, 100, 100, 130"/>
      <item value="11---: [ky].Label, [ky]"/>
      <item value="110--: [nam].Label, [nam]"/>
      <categories>
        <category index="2" columns="120, 30, 70, 100, 230"/>
      </categories>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zccat", xml)
    assert check_width_field(str(p), xml) == []


def test_hidden_field_ignored(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="nam" type="Decimal" dataFormatString="###0" hidden="true"/>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130, 0"/>
      <item value="1100001: [a].Label, [a], [nam]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zchidden", xml)
    assert check_width_field(str(p), xml) == []


def test_handle_reference_field_ignored(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_nk">
      <header v="Quyển" e="Book"/>
      <handle reference="so_ct"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 100, 100, 100, 130, 0"/>
      <item value="11---1: [a].Label, [a], [ma_nk]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zchandle", xml)
    assert check_width_field(str(p), xml) == []


def test_ma_nt_currency_header_ignored(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_nt">
      <header v="Mã nt" e="Currency"></header>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 50, 100, 100, 180"/>
      <item value="11---: [ma_nt].Label, [ma_nt]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcmant", xml)
    assert check_width_field(str(p), xml) == []


def test_grid_file_skipped(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<grid xmlns="urn:schemas-fast-com:data-grid">
  <fields><field name="nam" type="Decimal" dataFormatString="###0"/></fields>
</grid>
"""
    p = _write_ctrl(tmp_path, "Grid", "zcgrid", xml)
    assert check_width_field(str(p), xml) == []


def test_entity_flattened_before_checking(tmp_path: Path):
    inc_dir = tmp_path / "App_Data" / "Controllers" / "Include" / "XML"
    inc_dir.mkdir(parents=True, exist_ok=True)
    (inc_dir / "NamField.xml").write_text(
        '<field name="nam" type="Decimal" dataFormatString="###0"><header v="Năm" e="Year"/></field>',
        encoding="utf-8",
    )
    xml = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE dir [
  <!ENTITY NamField SYSTEM "..\\Include\\XML\\NamField.xml">
]>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    &NamField;
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11---: [nam].Label, [nam]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcentnam", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 1
    assert "[nam]" in diags[0]["message"]
    assert "thiếu 70" in diags[0]["message"]


def test_acceptance_xml_end_to_end(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <title v="Điều kiện lọc" e="Filter Condition"/>
  <fields>
    <field name="nam" type="Decimal" dataFormatString="###0">
      <header v="Năm" e="Year"/>
      <items style="Numeric"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11---: [nam].Label, [nam]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zce2enam", xml)
    res = acceptance_xml(str(p), format=False)
    diags = res["results"][0]["diagnostics"]
    assert any(
        d["severity"] == "warning"
        and "[nam]" in d["message"]
        and "/fbo-ui-design-view-field" in d["message"]
        for d in diags
    )


def test_ky_nam_without_dataformat_warns_and_autofixes(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <title v="cập nhật chi phí" e="Update Cost"/>
  <fields>
    <field name="ky" type="Int32" allowNulls="false">
      <header v="Kỳ" e="Period"></header>
      <items style="Numeric"/>
    </field>
    <field name="nam" type="Decimal" allowNulls="false">
      <header v="Năm" e="Year"></header>
      <items style="Numeric"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 100, 330"/>
      <item value="110: [ky].Label, [ky]"/>
      <item value="110: [nam].Label, [nam]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zckynam", xml)
    # Gọi trực tiếp check_width_field (chưa auto_fix) vẫn báo lỗi width cho cả ky và nam
    direct_diags = check_width_field(str(p), xml)
    assert len(direct_diags) == 2
    assert "[ky]" in direct_diags[0]["message"] and "thừa 400" in direct_diags[0]["message"]
    assert "[nam]" in direct_diags[1]["message"] and "thừa 330" in direct_diags[1]["message"]

    # Gọi qua acceptance_xml: tự thêm dataFormatString="#0"/"###0" lên file và báo warning width
    res = acceptance_xml(str(p), format=False)
    r0 = res["results"][0]
    assert len(r0.get("auto_fixed", [])) == 2
    updated = p.read_text(encoding="utf-8-sig")
    assert 'name="ky" type="Int32" allowNulls="false" dataFormatString="#0"' in updated
    assert 'name="nam" type="Decimal" allowNulls="false" dataFormatString="###0"' in updated
    diags = r0["diagnostics"]
    assert any("[ky]" in d["message"] and "thừa 400" in d["message"] for d in diags)
    assert any("[nam]" in d["message"] and "thừa 330" in d["message"] for d in diags)


def test_int32_field_width_under_100_warns(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="so_ngay_hep" type="Int32">
      <header v="Số ngày hẹp" e="Days Narrow"/>
      <items style="Numeric"/>
    </field>
    <field name="so_ngay_ok" type="Int32">
      <header v="Số ngày ok" e="Days OK"/>
      <items style="Numeric"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11---: [so_ngay_hep].Label, [so_ngay_hep]"/>
      <item value="110--: [so_ngay_ok].Label, [so_ngay_ok]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Dir", "zcint32", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 1
    assert "[so_ngay_hep]" in diags[0]["message"]
    assert "< 100" in diags[0]["message"]


def test_autocomplete_width_range_100_to_200(tmp_path: Path):
    xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <fields>
    <field name="ma_hep">
      <header v="Mã hẹp" e="Narrow"/>
      <items style="AutoComplete" controller="Customer" reference="ten_kh%l" key="status = '1'" check="1 = 1"/>
    </field>
    <field name="ma_ok_100">
      <header v="Mã 100" e="Code 100"/>
      <items style="AutoComplete" controller="Customer" reference="ten_kh%l" key="status = '1'" check="1 = 1"/>
    </field>
    <field name="ma_ok_200">
      <header v="Mã 200" e="Code 200"/>
      <items style="AutoComplete" controller="Customer" reference="ten_kh%l" key="status = '1'" check="1 = 1"/>
    </field>
    <field name="ma_rong">
      <header v="Mã rộng" e="Wide"/>
      <items style="AutoComplete" controller="Customer" reference="ten_kh%l" key="status = '1'" check="1 = 1"/>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 30, 70, 100, 100, 130"/>
      <item value="11----: [ma_hep].Label, [ma_hep]"/>
      <item value="110---: [ma_ok_100].Label, [ma_ok_100]"/>
      <item value="1100--: [ma_ok_200].Label, [ma_ok_200]"/>
      <item value="11000-: [ma_rong].Label, [ma_rong]"/>
    </view>
  </views>
</dir>
"""
    p = _write_ctrl(tmp_path, "Filter", "zcautocomplete", xml)
    diags = check_width_field(str(p), xml)
    assert len(diags) == 2
    assert "[ma_hep]" in diags[0]["message"]
    assert "30" in diags[0]["message"]
    assert "< 100" in diags[0]["message"]
    assert 'items style="AutoComplete"' in diags[0]["message"]
    assert "[ma_rong]" in diags[1]["message"]
    assert "300" in diags[1]["message"]
    assert "> 200" in diags[1]["message"]
    assert 'items style="AutoComplete"' in diags[1]["message"]
    assert all("/fbo-ui-design-view-field" in d["message"] for d in diags)
