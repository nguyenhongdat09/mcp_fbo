import query_database.connection as connection
import query_database.executor as executor

from acceptance_xml.check_sysfilterdeclare_query import check_sysfilterdeclare_query

PATH = "C:/p/App_Data/Controllers/Grid/SVTran.xml"

GRID_XML = """<grid>
  <fields>
    <field name="so_ct" allowFilter="&GridVoucherAllowFilter;">
      <query>&InsertCommandFilter;</query>
    </field>
    <field name="ten_kh%l">
      <query>&InsertCommandFilter;</query>
    </field>
    <field name="ghi_chu" allowFilter="true"/>
    <!-- <field name="bo_qua"><query>&InsertCommandFilter;</query></field> -->
    &Extra.Field;
  </fields>
</grid>"""

ENTITIES = {
    "InsertCommandFilter": "select 1",
    "Extra.Field": '<field name="loai_ct"><query>&InsertCommandFilter;</query></field>',
}


def _fake_db(monkeypatch, declared, has_table=True):
    calls = []

    def fake_execute(parsed, query, max_rows=100, params=None):
        calls.append(query)
        if "OBJECT_ID" in query:
            rows = [[1]] if has_table else []
        else:
            rows = [[name] for name in declared]
        return {"success": True, "result_sets": [{"rows": rows}]}

    monkeypatch.setattr(
        connection, "get_connection_config", lambda path, db: {"success": True, "parsed": {}}
    )
    monkeypatch.setattr(executor, "execute_query", fake_execute)
    return calls


def test_warns_missing_names(monkeypatch):
    _fake_db(monkeypatch, ["so_ct"])
    diags, skip = check_sysfilterdeclare_query(PATH, GRID_XML, ENTITIES)
    assert skip is None
    assert len(diags) == 1
    assert diags[0]["severity"] == "warning"
    assert diags[0]["line"] == 6
    assert "Thiếu ten_kh%2, loai_ct trong sysfilterdeclares" in diags[0]["message"]
    assert "controller = 'CBTran'" in diags[0]["message"]


def test_all_declared(monkeypatch):
    _fake_db(monkeypatch, ["SO_CT", "ten_kh%2", "loai_ct"])
    assert check_sysfilterdeclare_query(PATH, GRID_XML, ENTITIES) == ([], None)


def test_no_table(monkeypatch):
    calls = _fake_db(monkeypatch, [], has_table=False)
    assert check_sysfilterdeclare_query(PATH, GRID_XML, ENTITIES) == ([], None)
    assert len(calls) == 1


def test_no_filter_field_skips_db(monkeypatch):
    calls = _fake_db(monkeypatch, [])
    xml = '<grid><fields><field name="a"/></fields></grid>'
    assert check_sysfilterdeclare_query(PATH, xml, {}) == ([], None)
    assert calls == []
