"""Runs checked SQL against SQLite with engine-level read-only enforcement."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from .guard import check_sql


class ExecutionError(RuntimeError):
    """SQLite rejected the query or it ran past the time limit."""


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[tuple]
    truncated: bool  # True if the query had more rows than max_rows


# Everything else (writes, DDL, PRAGMA, ATTACH, transactions) is denied by the authorizer.
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}
_DENIED_FUNCTIONS = {"load_extension"}


def _authorizer(action, arg1, arg2, db_name, trigger) -> int:
    """SQLite calls this while compiling a statement, once per operation."""
    if action not in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in _DENIED_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Open the database file in read-only mode. Fails if the file is missing."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    try:
        return sqlite3.connect(uri, uri=True)
    except sqlite3.OperationalError as exc:
        raise ExecutionError(f"cannot open database {db_path}: {exc}") from exc


class SafeExecutor:
    """Executes one read-only statement at a time with row and time limits."""

    # How often (in SQLite VM instructions) the time limit is checked.
    _PROGRESS_INTERVAL = 10_000

    def __init__(self, db_path: str | Path, max_rows: int = 200, timeout_s: float = 5.0) -> None:
        self.max_rows = max_rows
        self.timeout_s = timeout_s
        self._deadline = 0.0
        self._conn = connect_readonly(db_path)
        self._conn.set_authorizer(_authorizer)
        self._conn.set_progress_handler(self._out_of_time, self._PROGRESS_INTERVAL)

    def _out_of_time(self) -> int:
        # A non-zero return value makes SQLite abort the running query.
        return 1 if time.monotonic() > self._deadline else 0

    def run(self, sql: str) -> QueryResult:
        """Check and execute ``sql``; raises ``UnsafeSQLError`` or ``ExecutionError``."""
        statement = check_sql(sql)
        self._deadline = time.monotonic() + self.timeout_s
        try:
            cursor = self._conn.execute(statement)
            rows = cursor.fetchmany(self.max_rows + 1)
        except sqlite3.Error as exc:
            if "interrupted" in str(exc):
                raise ExecutionError(f"query exceeded the {self.timeout_s}s time limit") from exc
            raise ExecutionError(str(exc)) from exc
        columns = [description[0] for description in cursor.description or []]
        truncated = len(rows) > self.max_rows
        return QueryResult(columns, [tuple(row) for row in rows[: self.max_rows]], truncated)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SafeExecutor:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
