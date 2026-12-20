"""Reads the structure of a SQLite database and renders it as prompt text."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    not_null: bool
    primary_key: bool


@dataclass(frozen=True)
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str


@dataclass(frozen=True)
class Table:
    name: str
    columns: list[Column]
    foreign_keys: list[ForeignKey]
    row_count: int
    sample_rows: list[tuple] = field(default_factory=list)


def quote_identifier(name: str) -> str:
    """Quote a table or column name for use inside SQL text."""
    return '"' + name.replace('"', '""') + '"'


def introspect(conn: sqlite3.Connection, sample_rows: int = 3) -> list[Table]:
    """Return every user table with its columns, foreign keys and a few rows."""
    names = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    tables = []
    for name in names:
        # PRAGMA statements cannot take a table name as a bound parameter.
        quoted = quote_identifier(name)
        columns = [
            Column(name=col[1], type=col[2] or "", not_null=bool(col[3]), primary_key=bool(col[5]))
            for col in conn.execute(f"PRAGMA table_info({quoted})")
        ]
        foreign_keys = [
            ForeignKey(column=fk[3], ref_table=fk[2], ref_column=fk[4])
            for fk in conn.execute(f"PRAGMA foreign_key_list({quoted})")
        ]
        row_count = conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
        rows = []
        if sample_rows > 0:
            rows = [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {quoted} LIMIT ?", (sample_rows,))
            ]
        tables.append(Table(name, columns, foreign_keys, row_count, rows))
    return tables


def render_schema(tables: list[Table]) -> str:
    """Render tables as compact text for the model."""
    blocks = []
    for table in tables:
        references = {fk.column: fk for fk in table.foreign_keys}
        lines = [f"TABLE {table.name} ({table.row_count} rows)"]
        for column in table.columns:
            parts = [column.name, column.type]
            if column.primary_key:
                parts.append("PRIMARY KEY")
            elif column.not_null:
                parts.append("NOT NULL")
            if column.name in references:
                fk = references[column.name]
                parts.append(f"-> {fk.ref_table}.{fk.ref_column}")
            lines.append("  " + " ".join(part for part in parts if part))
        if table.sample_rows:
            lines.append("  sample rows:")
            lines.extend(f"    {row!r}" for row in table.sample_rows)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
