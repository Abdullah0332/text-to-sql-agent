import sqlite3

import pytest

from text2sql.executor import ExecutionError, SafeExecutor, connect_readonly
from text2sql.guard import UnsafeSQLError

# Sent straight to the executor's connection, skipping the text check: SQLite must refuse them.
WRITES = [
    "DELETE FROM customers",
    "UPDATE products SET stock = 0",
    "INSERT INTO categories VALUES (99, 'x')",
    "DROP TABLE order_items",
    "CREATE TABLE t (x)",
    "PRAGMA journal_mode = DELETE",
    "ATTACH DATABASE ':memory:' AS other",
    "WITH x AS (SELECT 1) DELETE FROM customers",
]


def _customer_count(db_path) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
    finally:
        conn.close()


def test_select_returns_columns_and_rows(db_path):
    with SafeExecutor(db_path) as executor:
        result = executor.run("SELECT category_id, name FROM categories ORDER BY category_id")
    assert result.columns == ["category_id", "name"]
    assert result.rows[0] == (1, "Coffee")
    assert len(result.rows) == 6
    assert not result.truncated


def test_row_limit_truncates_and_reports_it(db_path):
    with SafeExecutor(db_path, max_rows=10) as executor:
        result = executor.run("SELECT * FROM orders")
    assert len(result.rows) == 10
    assert result.truncated


def test_guard_runs_before_execution(db_path):
    with SafeExecutor(db_path) as executor, pytest.raises(UnsafeSQLError):
        executor.run("DELETE FROM customers")


@pytest.mark.parametrize("sql", WRITES)
def test_authorizer_denies_writes_even_without_the_text_check(db_path, sql):
    before = _customer_count(db_path)
    with SafeExecutor(db_path) as executor:
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            executor._conn.execute(sql)
    assert _customer_count(db_path) == before


def test_connection_is_read_only_even_without_the_authorizer(db_path):
    conn = connect_readonly(db_path)
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM customers")
    finally:
        conn.close()


def test_sql_errors_become_execution_errors(db_path):
    with SafeExecutor(db_path) as executor:
        with pytest.raises(ExecutionError, match="no such column"):
            executor.run("SELECT nickname FROM customers")
        with pytest.raises(ExecutionError, match="no such table"):
            executor.run("SELECT * FROM invoices")


def test_runaway_query_is_stopped(db_path):
    endless = (
        "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT COUNT(*) FROM n"
    )
    with SafeExecutor(db_path, timeout_s=0.2) as executor:
        with pytest.raises(ExecutionError, match="time limit"):
            executor.run(endless)
        assert executor.run("SELECT 1").rows == [(1,)]


def test_missing_database_file_is_reported(tmp_path):
    with pytest.raises(ExecutionError, match="cannot open database"):
        SafeExecutor(tmp_path / "missing.db")
