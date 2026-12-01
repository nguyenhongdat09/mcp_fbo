from acceptance_xml.auto_fix import auto_fix, fix_boolean_items, fix_category_index, fix_mask_items, fix_numeric_items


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
