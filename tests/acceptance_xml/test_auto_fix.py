from acceptance_xml.auto_fix import (
    auto_fix,
    fix_boolean_items,
    fix_category_index,
    fix_field_width,
    fix_mask_items,
    fix_numeric_items,
    fix_period_year_format,
    fix_readonly_to_disabled,
)


DIR_XML = """<dir>
  <fields>
    <field name="so_luong" type="Decimal" categoryIndex="1">
      <header v="SL" e="Qty"></header>
    </field>
    <field name="tien" type="Decimal"/>
    <field name="gia" type="Decimal">
      <header v="Giá" e="Price"></header>
      <items style="Numeric"/>
    </field>
    <field name="ma_kh" categoryIndex="5">
      <header v="KH" e="Cust"></header>
    </field>
    <field name="t_tien" type="Int32" categoryIndex="-1"><header v="" e=""/></field>
  </fields>
  <views>
    <view>
      <categories>
        <category index="1" columns="100">
          <header v="Chung" e="General"/>
        </category>
        <category index="2" columns="769" anchor="1">
          <header v="Chi tiết" e="Detail"/>
        </category>
      </categories>
    </view>
  </views>
</dir>
"""


def test_numeric_added():
    text, ch = fix_numeric_items(DIR_XML)
    names = {c["field"] for c in ch}
    assert names == {"so_luong", "tien", "t_tien"}
    assert '<field name="tien" type="Decimal">\n      <items style="Numeric"/>\n    </field>' in text
    assert '<header v="SL" e="Qty"></header>\n      <items style="Numeric"/>\n    </field>' in text
    assert text.count('<items style="Numeric"/>') == 4
    # chạy lại không thêm nữa
    assert fix_numeric_items(text)[1] == []


def test_boolean_checkbox_added():
    xml = """<dir>
  <fields>
    <field name="chon_yn" type="Boolean">
      <header v="Chọn" e="Select"></header>
    </field>
    <field name="flag" type="Boolean"/>
    <field name="da_co" type="Boolean">
      <header v="Đã có" e="Has"></header>
      <items style="CheckBox"/>
    </field>
    <field name="co_mask" type="Boolean">
      <header v="Mask" e="Mask"></header>
      <items style="Mask"/>
    </field>
  </fields>
</dir>
"""
    text, ch = auto_fix(xml, "dir_filter", {})
    names = {c["field"] for c in ch}
    assert names == {"chon_yn", "flag"}
    assert all(c["action"] == "add_checkbox_items" for c in ch)
    assert '<header v="Chọn" e="Select"></header>\n      <items style="CheckBox"/>\n    </field>' in text
    assert '<field name="flag" type="Boolean">\n      <items style="CheckBox"/>\n    </field>' in text
    assert text.count('<items style="CheckBox"/>') == 3
    # chạy lại không thêm nữa
    assert fix_boolean_items(text)[1] == []


def test_mask_items_added_for_list_format_without_type():
    xml = """<dir>
  <fields>
    <field name="chep_de" clientDefault="2" dataFormatString="1, 2" align="right">
      <header v="Chép đè" e="Overwrite"></header>
      <footer v="1 - Có, 2 - Không" e="1 - Yes, 2 - No"/>
    </field>
    <field name="loai" dataFormatString="*, 1, 2"/>
    <field name="da_co" dataFormatString="1, 2">
      <header v="Đã có" e="Has"/>
      <items style="Mask"/>
    </field>
    <field name="co_type" type="String" dataFormatString="1, 2">
      <header v="Có type" e="Typed"/>
    </field>
    <field name="upper" dataFormatString="@upperCaseFormat">
      <header v="Upper" e="Upper"/>
    </field>
  </fields>
</dir>
"""
    text, ch = auto_fix(xml, "dir_filter", {})
    names = {c["field"] for c in ch}
    assert names == {"chep_de", "loai"}
    assert all(c["action"] == "add_mask_items" for c in ch)
    assert '<footer v="1 - Có, 2 - Không" e="1 - Yes, 2 - No"/>\n      <items style="Mask"/>\n    </field>' in text
    assert '<field name="loai" dataFormatString="*, 1, 2">\n      <items style="Mask"/>\n    </field>' in text
    assert text.count('<items style="Mask"/>') == 3
    # chạy lại không thêm nữa
    assert fix_mask_items(text)[1] == []


def test_category_fix():
    text, ch = fix_category_index(DIR_XML, {})
    acts = sorted((c["action"], c.get("field") or c.get("category_index")) for c in ch)
    assert acts == [("remove_category", "2"), ("remove_field_category_index", "ma_kh")]
    assert 'index="2"' not in text and "Chi tiết" not in text
    assert '<field name="ma_kh">' in text
    assert 'categoryIndex="-1"' in text and '<category index="1"' in text
    assert "        </category>\n      </categories>" in text


def test_remove_whole_categories():
    xml = DIR_XML.replace('categoryIndex="1"', "")
    text, ch = fix_category_index(xml, {})
    assert "<categories>" not in text
    assert any(c["action"] == "remove_categories" for c in ch)
    assert "    <view>\n    </view>" in text


def test_skip_when_entity_unresolved():
    xml = DIR_XML.replace("</categories>", "  &ListCategory;\n      </categories>")
    text, ch = fix_category_index(xml, {})
    # categories chưa resolve -> không xóa attr categoryIndex="5"; category 2 thừa vẫn xóa
    assert [c["action"] for c in ch] == ["remove_category"]
    assert 'categoryIndex="5"' in text and "<categories>" in text
    xml2 = DIR_XML.replace("  </fields>", "    &ListField;\n  </fields>")
    text2, ch2 = fix_category_index(xml2, {})
    # fields chưa resolve -> không xóa category; categories đủ -> vẫn xóa attr thừa
    assert [c["action"] for c in ch2] == ["remove_field_category_index"]


def test_entity_category_keeps_block():
    xml = DIR_XML.replace('categoryIndex="1"', "").replace(
        "</categories>", "  &ListCategory;\n      </categories>"
    )
    text, ch = fix_category_index(xml, {"ListCategory": '<category index="9"><header v="a" e="a"/></category>'})
    assert "<categories>" in text and "&ListCategory;" in text
    assert sorted(c["category_index"] for c in ch) == ["1", "2", "5"]  # category 9 trong entity: giữ
    assert 'index="1"' not in text and 'index="2"' not in text


def test_crlf_and_grid():
    xml = "<grid>\r\n  <fields>\r\n    <field name=\"a\" type=\"Decimal\">\r\n      <header v=\"A\"/>\r\n    </field>\r\n  </fields>\r\n</grid>"
    text, ch = auto_fix(xml, "grid", {})
    assert '<header v="A"/>\r\n      <items style="Numeric"/>\r\n    </field>' in text
    assert len(ch) == 1


def test_compact_formatter():
    import json
    from acceptance_xml.formatter import format_acceptance_result
    res = {
        "success": True, "format_enabled": False,
        "summary": {"total": 2, "ok": 1, "warning": 0, "error": 1, "auto_fixed": 1},
        "invalid_files": [],
        "results": [
            {"file": r"\h\P\App_Data\Controllers\Dir\A.xml", "status": "error", "formatted": False,
             "changed": True, "bom_added": False, "title_fixed": False,
             "auto_fixed": [{"action": "add_numeric_items", "field": "x", "line": 3, "message": "m1"}],
             "diagnostics": [{"line": 7, "severity": "warning", "message": "w"}]},
            {"file": r"\h\P\App_Data\Controllers\Grid\A.xml", "status": "ok", "formatted": False,
             "changed": False, "bom_added": False, "diagnostics": []},
        ],
    }
    out = json.loads(format_acceptance_result(res))
    assert out == {
        "summary": {"total": 2, "ok": 1, "error": 1, "auto_fixed": 1},
        "root": r"\h\P\App_Data\Controllers",
        "results": [
            {"file": r"Dir\A.xml", "status": "error", "changed": True,
             "auto_fixed": ["L3 m1"], "diagnostics": ["L7 W: w"]},
            {"file": r"Grid\A.xml", "status": "ok"},
        ],
    }


def test_period_year_format_added():
    xml = """<dir>
  <fields>
    <field name="ky" isPrimaryKey="true" type="Int32" allowNulls="false">
      <header v="Kỳ" e="Period"></header>
      <items style="Numeric"/>
    </field>
    <field name="nam" isPrimaryKey="true" type="Decimal" allowNulls="false">
      <header v="Năm" e="Year"></header>
      <items style="Numeric"/>
    </field>
    <field name="so_luong" type="Int32">
      <header v="Số lượng" e="Qty"></header>
      <items style="Numeric"/>
    </field>
    <field name="ky_co_san" type="Int32" dataFormatString="#0">
      <header v="Kỳ" e="Period"></header>
      <items style="Numeric"/>
    </field>
  </fields>
</dir>
"""
    text, ch = auto_fix(xml, "dir_filter", {})
    assert [(c["action"], c["field"], c["dataFormatString"]) for c in ch] == [
        ("add_period_year_format", "ky", "#0"),
        ("add_period_year_format", "nam", "###0"),
    ]
    assert '<field name="ky" isPrimaryKey="true" type="Int32" allowNulls="false" dataFormatString="#0">' in text
    assert '<field name="nam" isPrimaryKey="true" type="Decimal" allowNulls="false" dataFormatString="###0">' in text
    # chạy lại không thêm nữa
    assert fix_period_year_format(text)[1] == []


def test_period_format_added_for_thang_header():
    xml = """<dir>
  <fields>
    <field name="ky" type="Decimal">
      <header v="Tháng" e="Month"/>
      <items style="Numeric"/>
    </field>
  </fields>
</dir>
"""
    text, ch = fix_period_year_format(xml)
    assert len(ch) == 1
    assert ch[0]["dataFormatString"] == "#0"
    assert '<field name="ky" type="Decimal" dataFormatString="#0">' in text


def test_readonly_replaced_with_disabled_in_dir_filter():
    xml = """<dir>
  <fields>
    <field name="tk_dc" clientDefault="Default" categoryIndex="1" readOnly="true">
      <header v="TK đối ứng" e="Ref. Account"/>
    </field>
    <field name="ma_kh" external="false" readOnly="true"/>
    <field name="ten_kh" external="true" readOnly="true"/>
    <field name="ghi_chu" readOnly="false"/>
    <field name="da_disabled" disabled="true" readOnly="true"/>
  </fields>
</dir>
"""
    text, ch = auto_fix(xml, "dir_filter", {})
    assert [(c["action"], c["field"]) for c in ch] == [
        ("replace_readonly_with_disabled", "tk_dc"),
        ("replace_readonly_with_disabled", "ma_kh"),
        ("replace_readonly_with_disabled", "da_disabled"),
    ]
    assert '<field name="tk_dc" clientDefault="Default" categoryIndex="1" disabled="true">' in text
    assert '<field name="ma_kh" external="false" disabled="true"/>' in text
    assert '<field name="ten_kh" external="true" readOnly="true"/>' in text
    assert '<field name="ghi_chu" readOnly="false"/>' in text
    assert '<field name="da_disabled" disabled="true"/>' in text
    # chạy lại không sửa thêm
    assert fix_readonly_to_disabled(text)[1] == []


def test_readonly_not_replaced_in_grid():
    xml = """<grid>
  <fields>
    <field name="tk_dc" readOnly="true"/>
    <field name="ma_kh" external="false" readOnly="true"/>
  </fields>
</grid>
"""
    text, ch = auto_fix(xml, "grid", {})
    assert ch == []
    assert text == xml


def test_field_width_removed_in_dir_filter():
    xml = """<dir>
  <fields>
    <field name="ma_phi" isPrimaryKey="true" width="80" clientDefault="Default">
      <header v="Mã phí" e="Expense"></header>
    </field>
    <field name="ten_tk%l" readOnly="true" external="true" clientDefault="Default" defaultValue="''" inactivate="true"  width="0">
      <header v="" e=""></header>
    </field>
    <field name="ghi_chu" width='120'/>
  </fields>
</dir>
"""
    text, ch = auto_fix(xml, "dir_filter", {})
    assert [(c["action"], c["field"], c["width"]) for c in ch] == [
        ("remove_field_width", "ma_phi", "80"),
        ("remove_field_width", "ten_tk%l", "0"),
        ("remove_field_width", "ghi_chu", "120"),
    ]
    assert 'width=' not in text
    assert '<field name="ma_phi" isPrimaryKey="true" clientDefault="Default">' in text
    assert '<field name="ten_tk%l" readOnly="true" external="true" clientDefault="Default" defaultValue="\'\'" inactivate="true">' in text
    assert '<field name="ghi_chu"/>' in text
    # chạy lại không sửa thêm
    assert fix_field_width(text)[1] == []


def test_field_width_kept_in_grid():
    xml = """<grid>
  <fields>
    <field name="ma_phi" width="80"/>
    <field name="ten_phi%l" external="true" width="0"/>
  </fields>
</grid>
"""
    text, ch = auto_fix(xml, "grid", {})
    assert ch == []
    assert text == xml
