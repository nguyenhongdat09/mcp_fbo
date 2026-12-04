"""Tests for query_database executor helpers."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import query_database.executor as executor_mod
from query_database.executor import (
    _RPC_EXEC_SQL,
    check_sql_batches,
    collect_cursor_messages,
    execute_query,
    execute_sql_batches,
    format_pyodbc_error,
)


class TestExecutorHelpers(unittest.TestCase):
    def test_collect_cursor_messages(self):
        cursor = SimpleNamespace(
            messages=[
                (None, "[SQL Server]debug step 1"),
                (None, "[SQL Server]debug step 2"),
                (None, "[SQL Server]debug step 1"),
            ]
        )
        self.assertEqual(
            collect_cursor_messages(cursor),
            [
                "[SQL Server]debug step 1",
                "[SQL Server]debug step 2",
            ],
        )

    def test_collect_cursor_messages_empty(self):
        cursor = SimpleNamespace(messages=[])
        self.assertEqual(collect_cursor_messages(cursor), [])

    def test_format_pyodbc_error(self):
        exc = Exception(
            "('42000', '[42000] [Microsoft][ODBC Driver 17 for SQL Server]"
            "[SQL Server]Invalid column name \\'foo\\'. (207) (SQLExecDirectW)')",
        )
        text = format_pyodbc_error(exc)
        self.assertIn("Invalid column name", text)

    def test_format_pyodbc_error_with_message_list(self):
        class FakeError(Exception):
            args = (
                "main error",
                [
                    ("42000", "[SQL Server]Line 5: syntax error"),
                    ("01000", "[SQL Server]PRINT debug info"),
                ],
            )

        text = format_pyodbc_error(FakeError())
        self.assertIn("main error", text)
        self.assertIn("syntax error", text)
        self.assertIn("PRINT debug info", text)


class _FakeCursor:
    def __init__(self, executed: list, rows_per_call: list | None = None):
        self._executed = executed
        self._rows = list(rows_per_call or [])
        self.description = None
        self.messages = []
        self.rowcount = -1

    def execute(self, sql, *args):
        self._executed.append((sql, args))
        if self._rows:
            self.description = [("col1",)]
        else:
            self.description = None

    def fetchmany(self, size):
        if not self._rows:
            return []
        chunk = self._rows[:size]
        self._rows = self._rows[size:]
        return chunk

    def nextset(self):
        return False

    def close(self):
        pass


class _FakeConnection:
    def __init__(self, executed: list, rows_per_call: list | None = None):
        self._executed = executed
        self._rows = rows_per_call
        self.autocommit = False
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True
        return False

    def cursor(self):
        return _FakeCursor(self._executed, self._rows)

    def close(self):
        self.closed = True


class TestRpcExecution(unittest.TestCase):
    def setUp(self):
        self._parsed = {"server": "localhost", "database": "TestDB", "user": "sa", "password": "pw"}
        executor_mod._RESOLVED_DRIVER = None

    def test_execute_query_without_params_uses_rpc_and_single_connect(self):
        executed = []
        connect_calls = []

        def fake_connect(conn_str, timeout=30):
            connect_calls.append((conn_str, timeout))
            return _FakeConnection(executed, rows_per_call=[(1,)])

        fake_pyodbc = SimpleNamespace(connect=fake_connect)
        with patch.dict("sys.modules", {"pyodbc": fake_pyodbc}):
            res = execute_query(self._parsed, "SELECT 1")

        self.assertTrue(res["success"])
        self.assertEqual(len(connect_calls), 1)
        self.assertIn("APP=FSD Profiler;", connect_calls[0][0])
        self.assertEqual(executed, [(_RPC_EXEC_SQL, ("SELECT 1",))])
        self.assertEqual(res["result_sets"][0]["rows"], [[1]])

    def test_execute_query_with_params_keeps_parameterized_execute(self):
        executed = []
        fake_pyodbc = SimpleNamespace(connect=lambda *a, **kw: _FakeConnection(executed))
        with patch.dict("sys.modules", {"pyodbc": fake_pyodbc}):
            res = execute_query(self._parsed, "SELECT * FROM t WHERE id = ?", params=[42])

        self.assertTrue(res["success"])
        self.assertEqual(executed, [("SELECT * FROM t WHERE id = ?", (42,))])

    def test_execute_sql_batches_uses_rpc_per_go_batch(self):
        executed = []
        fake_pyodbc = SimpleNamespace(connect=lambda *a, **kw: _FakeConnection(executed))
        script = "SELECT 1\nGO\nSELECT 2"
        with patch.dict("sys.modules", {"pyodbc": fake_pyodbc}):
            res = execute_sql_batches(self._parsed, script)

        self.assertTrue(res["success"])
        self.assertEqual(res["batch_count"], 2)
        self.assertEqual(
            executed,
            [
                (_RPC_EXEC_SQL, ("SELECT 1",)),
                (_RPC_EXEC_SQL, ("SELECT 2",)),
            ],
        )

    def test_check_sql_batches_keeps_direct_parseonly_batches(self):
        executed = []
        fake_pyodbc = SimpleNamespace(connect=lambda *a, **kw: _FakeConnection(executed))
        with patch.dict("sys.modules", {"pyodbc": fake_pyodbc}):
            res = check_sql_batches(self._parsed, "SELECT 1")

        self.assertTrue(res["success"])
        self.assertEqual(
            executed,
            [
                ("SET PARSEONLY ON", ()),
                ("SELECT 1", ()),
                ("SET PARSEONLY OFF", ()),
            ],
        )


if __name__ == "__main__":
    unittest.main()
