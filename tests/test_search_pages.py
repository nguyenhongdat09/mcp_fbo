"""Unit tests cho search_files(mode='pages') — phân biệt SP30+ vs SP<30."""

from __future__ import annotations

from pathlib import Path

from search_files import search_files


def _mk_sp30(tmp_path: Path) -> Path:
    proj = tmp_path / "FBISP30"
    (proj / "App_Data" / "Controllers").mkdir(parents=True)
    meta = proj / "App_Data" / "Metadata"
    meta.mkdir(parents=True)

    (proj / "App_Data" / "PageMetadata.xml").write_text(
        '<?xml version="1.0" encoding="utf-8" ?>\n'
        "<!DOCTYPE pages [\n"
        '  <!ENTITY Page.001 SYSTEM "Metadata\\Page.001.xml">\n'
        '  <!ENTITY Page.012 SYSTEM "Metadata\\Page.012.xml">\n'
        "]>\n"
        "<pages>\n"
        "  &Page.001;\n"
        "  &Page.012;\n"
        "  <!--Customize-->\n"
        '  <page id="zcbkctIFRS" v="Bảng kê chứng từ IFRS" e="IFRS Transaction List" '
        'controller="zcbkctIFRS" filterMode="true" template="Page.001"/>\n'
        "  <!--End Customize-->\n"
        "</pages>\n",
        encoding="utf-8",
    )
    (meta / "Page.012.xml").write_text(
        '<page id="arcthd1" v="Hóa đơn dịch vụ" e="Service Invoice" '
        'controller="ARTran" readOnly="true" template="Page.012"/>\n'
        '<page id="svcthd1" v="Hóa đơn bán hàng" e="Sales Invoice" '
        'controller="SVTran" readOnly="true" template="Page.012"/>\n',
        encoding="utf-8",
    )
    (meta / "Page.001.xml").write_text(
        '<page id="rpt_arcthd1" v="In hóa đơn dịch vụ" e="Print Service Invoice" '
        'controller="rptPrintARTran" filterMode="true" template="Page.001"/>\n',
        encoding="utf-8",
    )
    return proj


def _mk_legacy(tmp_path: Path) -> Path:
    proj = tmp_path / "R2SP223"
    (proj / "App_Data" / "Controllers").mkdir(parents=True)
    main = proj / "Main"
    main.mkdir(parents=True)

    (main / "arcthd1.aspx").write_text(
        '<%@ Page AutoEventWireup="false" MasterPageFile="~/Main/MasterPage.master" '
        'v="Hóa đơn dịch vụ" e="Service Invoice" %>\n'
        '<FastBusiness:ReportExtender ID="MainReport" runat="server" Controller="ARTran"/>\n',
        encoding="utf-8",
    )
    (main / "activeusers.aspx").write_text(
        '<%@ Page AutoEventWireup="false" '
        'v="Danh sách người sử dụng đang thực hiện chương trình" '
        'e="Currently Active Users List" %>\n'
        '<FastBusiness:ReportExtender ID="MainReport" runat="server" '
        'ReadOnly="true" Controller="ActiveUsers"/>\n',
        encoding="utf-8",
    )
    (main / "about.aspx").write_text(
        '<%@ Page AutoEventWireup="false" v="Thông tin sản phẩm" e="About" %>\n',
        encoding="utf-8",
    )
    return proj


def test_sp30_search_by_vi_title_and_no_accent(tmp_path: Path):
    proj = _mk_sp30(tmp_path)

    res = search_files(root=str(proj), mode="pages", pattern="hoa don dich vu")
    assert res["success"] is True
    assert res["status"] == "found"
    assert res["generation"] == "metadata"
    assert res["source_type"] == "PageMetadata.xml"
    assert len(res["pages"]) == 2
    # Exact title match đứng đầu trước "In hóa đơn dịch vụ"
    first = res["pages"][0]
    assert first["aspx"] == "arcthd1.aspx"
    assert first["link"] == "Main/arcthd1.aspx"
    assert first["controller"] == "ARTran"
    assert first["v"] == "Hóa đơn dịch vụ"
    assert "Page.012.xml" in first["source"]


def test_sp30_search_inline_customize_and_controller(tmp_path: Path):
    proj = _mk_sp30(tmp_path)

    res = search_files(root=str(proj), mode="pages", pattern="IFRS")
    assert res["success"] is True
    assert res["total_matched"] == 1
    assert res["pages"][0]["aspx"] == "zcbkctIFRS.aspx"
    assert "PageMetadata.xml" in res["pages"][0]["source"]

    res_ctrl = search_files(root=str(proj), mode="pages", pattern="SVTran")
    assert res_ctrl["pages"][0]["id"] == "svcthd1"
    assert res_ctrl["pages"][0]["aspx"] == "svcthd1.aspx"


def test_legacy_search_main_aspx(tmp_path: Path):
    proj = _mk_legacy(tmp_path)

    res = search_files(root=str(proj), mode="pages", pattern="nguoi su dung")
    assert res["success"] is True
    assert res["generation"] == "legacy"
    assert res["source_type"] == "Main/*.aspx"
    assert res["total_matched"] == 1
    item = res["pages"][0]
    assert item["aspx"] == "activeusers.aspx"
    assert item["link"] == "Main/activeusers.aspx"
    assert item["controller"] == "ActiveUsers"
    assert item["source"] == "Main/activeusers.aspx"


def test_legacy_page_without_controller(tmp_path: Path):
    proj = _mk_legacy(tmp_path)

    res = search_files(root=str(proj), mode="pages", pattern="Thong tin san pham")
    assert res["success"] is True
    assert res["total_matched"] == 1
    assert res["pages"][0]["aspx"] == "about.aspx"
    assert res["pages"][0]["controller"] == ""


def test_pages_requires_pattern_and_supports_regex(tmp_path: Path):
    proj = _mk_sp30(tmp_path)

    err = search_files(root=str(proj), mode="pages", pattern="")
    assert err["success"] is False
    assert err["error_code"] == "invalid_pattern"

    res_re = search_files(
        root=str(proj), mode="pages", pattern=r"^(ar|sv)cthd1$", regex=True
    )
    assert res_re["success"] is True
    assert {p["id"] for p in res_re["pages"]} == {"arcthd1", "svcthd1"}
