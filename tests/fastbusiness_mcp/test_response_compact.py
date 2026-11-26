import json

from fastbusiness_mcp.utils.response_compact import compact_text


def test_pure_json_compact_and_prune():
    src = json.dumps({"success": True, "truncated": False, "warnings": [], "timed_out": True,
                      "items": [{"a": 1, "matched_lines": []}]}, indent=2)
    out = compact_text("search_files", src)
    assert json.loads(out) == {"success": True, "timed_out": True, "items": [{"a": 1}]}
    assert "\n" not in out


def test_rows_not_pruned_and_tool_drop():
    src = json.dumps({"rows": [{"warnings": "", "truncated": False}],
                      "objects": [{"name": "p", "create_date": "x", "modify_date": "y"}]}, indent=2)
    out = json.loads(compact_text("query_database", src))
    assert out["rows"] == [{"warnings": "", "truncated": False}]
    assert out["objects"] == [{"name": "p"}]
    out2 = json.loads(compact_text("search_files", src))
    assert out2["objects"][0]["create_date"] == "x"


def test_fenced_json_and_plain_text():
    src = "[OK] header\nFile: a\n\n```json\n{\n  \"a\": 1,\n  \"warnings\": []\n}\n```\ntail"
    assert compact_text("read_local_file", src) == "[OK] header\nFile: a\n\n```json\n{\"a\":1}\n```\ntail"
    plain = "a | b\n--|--\n1 | 2"
    assert compact_text("query_database", plain) == plain
    bad = "{not json"
    assert compact_text("x", bad) == bad
