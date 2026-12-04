from acceptance_xml.check_reference_field import check_reference_field
from acceptance_xml.service import acceptance_xml

DIR_PATH = r"C:\Proj\App_Data\Controllers\Dir\TestForm.xml"
FILTER_PATH = r"C:\Proj\App_Data\Controllers\Filter\TestFilter.xml"
GRID_PATH = r"C:\Proj\App_Data\Controllers\Grid\TestGrid.xml"


def test_hidden_reference_field_warns_in_dir_and_filter():
    xml = """<dir>
  <fields>
    <field name="stt_rec" hidden="true">
      <header v="" e=""></header>
    </field>
    <field name="ma_phi" isPrimaryKey="true" clientDefault="Default">
      <items style="AutoComplete" controller="Expense" reference="ten_phi%l" key="status = '1'" check="1 = 1" information="ma_phi$dmphi.ten_phi%l"/>
      <header v="Mã phí" e="Expense"></header>
    </field>
    <field name="ten_phi%l" readOnly="true" external="true" clientDefault="Default" defaultValue="''" inactivate="true" hidden="true">
      <header v="" e=""></header>
    </field>
  </fields>
</dir>
"""
    for path in (DIR_PATH, FILTER_PATH):
        diags = check_reference_field(path, xml)
        assert len(diags) == 1
        assert diags[0]["severity"] == "warning"
        assert "ten_phi%l" in diags[0]["message"]
        assert "ma_phi" in diags[0]["message"]
        assert "Vui lòng sửa lại nếu đây là code bạn tự code ra" in diags[0]["message"]


def test_hidden_reference_field_not_warned_in_grid():
    xml = """<grid>
  <fields>
    <field name="ma_phi" width="80">
      <items style="AutoComplete" controller="Expense" reference="ten_phi%l"/>
      <header v="Mã phí" e="Expense"></header>
    </field>
    <field name="ten_phi%l" readOnly="true" external="true" hidden="true" width="0">
      <header v="" e=""></header>
    </field>
  </fields>
</grid>
"""
    assert check_reference_field(GRID_PATH, xml) == []


def test_set_item_value_on_external_ref_field_warns():
    xml = """<dir>
  <fields>
    <field name="ma_phi">
      <items style="AutoComplete" controller="Expense" reference="ten_phi%l, ma_nh"/>
      <header v="Mã phí" e="Expense"></header>
    </field>
    <field name="ten_phi%l" readOnly="true" external="true">
      <header v="" e=""></header>
    </field>
    <field name="ma_nh" external="false">
      <header v="" e=""></header>
    </field>
    <field name="ghi_chu" external="true">
      <header v="" e=""></header>
    </field>
  </fields>
  <script>
    <text>
      <![CDATA[
function test(f) {
  f.setItemValue('ten_phi%l', '');
  f.setItemValue('ten_phi', 'ABC');
  f.setItemValue("ten_phi2", 'XYZ');
  f.setItemValue('ten_phi_khac', '');
  f.setItemValue('ma_phi', '');
  f.setItemValue('ma_nh', '');
  f.setItemValue('ghi_chu', '');
  // f.setItemValue('ten_phi%l', '');
  /* f.setItemValue('ten_phi', ''); */
}
]]>
    </text>
  </script>
</dir>
"""
    diags = check_reference_field(DIR_PATH, xml)
    assert len(diags) == 3
    for d in diags:
        assert d["severity"] == "warning"
        assert ".setItemControlBehavior('ma_phi', 'value_ma_phi', 'value_ten_phi')" in d["message"]


def test_underscore_set_item_value_on_external_ref_field_warns():
    xml = """<grid>
  <fields>
    <field name="ma_phi" width="80">
      <items style="AutoComplete" controller="Expense" reference="ten_phi%l"/>
      <header v="Mã phí" e="Expense"></header>
    </field>
    <field name="ten_phi%l" readOnly="true" external="true" width="150">
      <header v="Tên phí" e="Expense Name"></header>
    </field>
  </fields>
  <script>
    <text>
      <![CDATA[
function onChange(g, o) {
  g._setItemValue(1, g._getColumnOrder('ten_phi%l'), '');
  g._setItemValue(2, g._getColumnOrder('ten_phi'), 'ABC');
  g._setItemValue(3, g._getColumnOrder('ma_phi'), 'ten_phi');
  // g._setItemValue(4, g._getColumnOrder('ten_phi%l'), '');
}
]]>
    </text>
  </script>
</grid>
"""
    diags = check_reference_field(GRID_PATH, xml)
    assert len(diags) == 2
    for d in diags:
        assert d["severity"] == "warning"
        assert "g.setItemGridBehavior(o, [" in d["message"]
        assert "['ma_phi', 'value_ma_phi', 'value_ten_phi', false]" in d["message"]


def test_acceptance_xml_end_to_end_width_autofix_and_reference_warnings(tmp_path):
    dir_folder = tmp_path / "App_Data" / "Controllers" / "Dir"
    dir_folder.mkdir(parents=True)
    xml_file = dir_folder / "SampleDir.xml"
    xml_file.write_text(
        """<dir>
  <fields>
    <field name="ma_phi" isPrimaryKey="true" width="80" clientDefault="Default">
      <items style="AutoComplete" controller="Expense" reference="ten_phi%l"/>
      <header v="Mã phí" e="Expense"></header>
    </field>
    <field name="ten_phi%l" readOnly="true" external="true" clientDefault="Default" defaultValue="''" inactivate="true" hidden="true" width="0">
      <header v="" e=""></header>
    </field>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 150, 100"/>
      <item value="110: [ma_phi].Label, [ma_phi]"/>
      <item value="110: [ten_phi%l].Label, [ten_phi%l]"/>
    </view>
  </views>
  <script>
    <text>
      <![CDATA[
function f1(f) {
  f.setItemValue('ten_phi', '');
}
]]>
    </text>
  </script>
</dir>
""",
        encoding="utf-8-sig",
    )

    res = acceptance_xml(str(xml_file), format=False)
    r = res["results"][0]
    # Auto-fix đã xóa width="80" và width="0"
    fixed_actions = [(c["action"], c["field"]) for c in r.get("auto_fixed", [])]
    assert ("remove_field_width", "ma_phi") in fixed_actions
    assert ("remove_field_width", "ten_phi%l") in fixed_actions
    assert "width=" not in xml_file.read_text(encoding="utf-8-sig")

    # Cảnh báo hidden ref và .setItemValue
    msgs = [d["message"] for d in r.get("diagnostics", [])]
    assert any("field ten_phi%l là ref từ field ma_phi" in m for m in msgs)
    assert any(".setItemControlBehavior('ma_phi', 'value_ma_phi', 'value_ten_phi')" in m for m in msgs)
