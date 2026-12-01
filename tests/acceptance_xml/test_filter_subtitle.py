"""Tests cho check_filter_subtitle trong acceptance_xml."""

from __future__ import annotations

from pathlib import Path

from acceptance_xml.check_filter_subtitle import check_filter_subtitle
from acceptance_xml.service import acceptance_xml


def _make_pair(tmp_path: Path, stem: str, filter_xml: str, grid_xml: str | None) -> Path:
    ctrl = tmp_path / "App_Data" / "Controllers"
    f_dir = ctrl / "Filter"
    g_dir = ctrl / "Grid"
    f_dir.mkdir(parents=True, exist_ok=True)
    g_dir.mkdir(parents=True, exist_ok=True)
    f_path = f_dir / f"{stem}.xml"
    f_path.write_text(filter_xml, encoding="utf-8-sig")
    if grid_xml is not None:
        (g_dir / f"{stem}.xml").write_text(grid_xml, encoding="utf-8-sig")
    return f_path


_GRID_WITH_D1_D2 = """<?xml version="1.0" encoding="utf-8"?>
<grid type="Report" xmlns="urn:schemas-fast-com:data-grid">
  <title v="Báo cáo" e="Report"/>
  <subTitle v="Từ ngày %d1 đến ngày %d2..." e="Date from %d1 to %d2..."></subTitle>
</grid>
"""


def test_missing_all_placeholders_warns_with_sample(tmp_path: Path):
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <commands>
    <command event="Processing">
      <text><![CDATA[exec zc_test]]></text>
    </command>
  </commands>
  <script><text><![CDATA[
function active$VoucherFilter$(sender) {}
]]></text></script>
</dir>
"""
    f_path = _make_pair(tmp_path, "zcktcthtttbill", filter_xml, _GRID_WITH_D1_D2)
    diags = check_filter_subtitle(str(f_path), filter_xml)
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    msg = diags[0]["message"]
    assert "%d1, %d2" in msg
    assert "on$Filter$ResponseComplete" in msg
    assert "g._alterTitle" in msg


def test_missing_partial_placeholder(tmp_path: Path):
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <commands>
    <command event="Processing">
      <text><![CDATA[exec zc_test]]></text>
    </command>
  </commands>
  <script><text><![CDATA[
function on$Filter$ResponseComplete(sender, e) {
  f.grid._alterTitle = [null, [['%d1', d1, true]]];
}
]]></text></script>
</dir>
"""
    f_path = _make_pair(tmp_path, "zcktcthtttbill", filter_xml, _GRID_WITH_D1_D2)
    diags = check_filter_subtitle(str(f_path), filter_xml)
    assert len(diags) == 1
    assert "%d2" in diags[0]["message"]
    assert "%d1" not in diags[0]["message"].split("theo mẫu:")[0]


def test_all_placeholders_present_ok(tmp_path: Path):
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <commands>
    <command event="Processing">
      <text><![CDATA[exec zc_test]]></text>
    </command>
  </commands>
  <script><text><![CDATA[
function on$Filter$ResponseComplete(sender, e) {
  var f = e.object, context = e.type.Context;
  switch (context) {
    case 'Checking':
      var g = f.grid, d1 = f.getItem('ngay_tu').value, d2 = f.getItem('ngay_den').value;
      g._alterTitle = [null, [['%d1', d1, true], ['%d2', d2, true]]];
      break;
  }
}
]]></text></script>
</dir>
"""
    f_path = _make_pair(tmp_path, "zcktcthtttbill", filter_xml, _GRID_WITH_D1_D2)
    assert check_filter_subtitle(str(f_path), filter_xml) == []


def test_no_processing_command_skips(tmp_path: Path):
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <commands>
    <command event="Loading"><text><![CDATA[select 1]]></text></command>
  </commands>
</dir>
"""
    f_path = _make_pair(tmp_path, "zcktcthtttbill", filter_xml, _GRID_WITH_D1_D2)
    assert check_filter_subtitle(str(f_path), filter_xml) == []


def test_not_in_filter_folder_skips(tmp_path: Path):
    dir_path = tmp_path / "App_Data" / "Controllers" / "Dir" / "zcktcthtttbill.xml"
    dir_path.parent.mkdir(parents=True, exist_ok=True)
    xml = '<dir><commands><command event="Processing"/></commands></dir>'
    dir_path.write_text(xml, encoding="utf-8-sig")
    assert check_filter_subtitle(str(dir_path), xml) == []


def test_missing_grid_file_skips(tmp_path: Path):
    filter_xml = '<dir><commands><command event="Processing"/></commands></dir>'
    f_path = _make_pair(tmp_path, "zcnogrid", filter_xml, None)
    assert check_filter_subtitle(str(f_path), filter_xml) == []


def test_percent_without_identifier_ignored(tmp_path: Path):
    grid_xml = '<grid><subTitle v="Tỷ lệ 100% doanh thu" e="100% revenue"/></grid>'
    filter_xml = '<dir><commands><command event="Processing"/></commands></dir>'
    f_path = _make_pair(tmp_path, "zcpercent", filter_xml, grid_xml)
    assert check_filter_subtitle(str(f_path), filter_xml) == []


def test_placeholder_expanded_from_filter_system_entity_ok(tmp_path: Path):
    inc_dir = tmp_path / "App_Data" / "Controllers" / "Include" / "Javascript"
    inc_dir.mkdir(parents=True, exist_ok=True)
    (inc_dir / "FilterResp.txt").write_text(
        "function on$Filter$ResponseComplete(sender, e) {\n"
        "  f.grid._alterTitle = [null, [['%d1', d1, true], ['%d2', d2, true]]];\n"
        "}\n",
        encoding="utf-8",
    )
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE dir [
  <!ENTITY FilterResp SYSTEM "..\\Include\\Javascript\\FilterResp.txt">
]>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <commands><command event="Processing"/></commands>
  <script><text>&FilterResp;</text></script>
</dir>
"""
    f_path = _make_pair(tmp_path, "zcentity", filter_xml, _GRID_WITH_D1_D2)
    assert check_filter_subtitle(str(f_path), filter_xml) == []


def test_grid_subtitle_expanded_from_entity_warns_when_missing(tmp_path: Path):
    inc_dir = tmp_path / "App_Data" / "Controllers" / "Include" / "XML"
    inc_dir.mkdir(parents=True, exist_ok=True)
    (inc_dir / "SubTitleDate.xml").write_text(
        '<subTitle v="Từ ngày %d1 đến ngày %d2..." e="Date from %d1 to %d2..."></subTitle>',
        encoding="utf-8",
    )
    grid_xml = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE grid [
  <!ENTITY SubTitleDate SYSTEM "..\\Include\\XML\\SubTitleDate.xml">
]>
<grid type="Report" xmlns="urn:schemas-fast-com:data-grid">
  <title v="Báo cáo" e="Report"/>
  &SubTitleDate;
</grid>
"""
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <commands><command event="Processing"/></commands>
</dir>
"""
    f_path = _make_pair(tmp_path, "zcgrident", filter_xml, grid_xml)
    diags = check_filter_subtitle(str(f_path), filter_xml)
    assert len(diags) == 1
    assert "%d1, %d2" in diags[0]["message"]


def test_boundary_prevents_prefix_match(tmp_path: Path):
    grid_xml = '<grid><subTitle v="Trạng thái: %s..." e="Status: %s..."/></grid>'
    filter_xml = """<dir>
  <commands><command event="Processing"/></commands>
  <script><text><![CDATA[g._alterTitle = [null, [['%s1', s1, true]]];]]></text></script>
</dir>"""
    f_path = _make_pair(tmp_path, "zcstatus", filter_xml, grid_xml)
    diags = check_filter_subtitle(str(f_path), filter_xml)
    assert len(diags) == 1
    assert "%s" in diags[0]["message"]


def test_acceptance_xml_end_to_end(tmp_path: Path):
    filter_xml = """<?xml version="1.0" encoding="utf-8"?>
<dir id="1" type="Report" xmlns="urn:schemas-fast-com:data-dir">
  <title v="Điều kiện lọc" e="Filter Condition"/>
  <fields>
    <field name="ngay_tu" type="DateTime"/>
  </fields>
  <views>
    <view id="Dir">
      <item value="120, 100, 100, 100, 130"/>
      <item value="1100: [ngay_tu].Label, [ngay_tu]"/>
    </view>
  </views>
  <commands>
    <command event="Processing">
      <text><![CDATA[exec zc_e2e]]></text>
    </command>
  </commands>
</dir>
"""
    f_path = _make_pair(tmp_path, "zce2e", filter_xml, _GRID_WITH_D1_D2)
    res = acceptance_xml(str(f_path), format=False)
    diags = res["results"][0]["diagnostics"]
    assert any(
        d["severity"] == "warning" and "on$Filter$ResponseComplete" in d["message"]
        for d in diags
    )
