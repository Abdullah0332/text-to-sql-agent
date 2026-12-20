import sqlite3

from text2sql.executor import connect_readonly
from text2sql.schema import ForeignKey, introspect, quote_identifier, render_schema


def test_introspect_finds_tables_columns_and_foreign_keys(db_path):
    conn = connect_readonly(db_path)
    try:
        tables = {table.name: table for table in introspect(conn)}
    finally:
        conn.close()

    assert sorted(tables) == ["categories", "customers", "order_items", "orders", "products"]
    orders = tables["orders"]
    assert [column.name for column in orders.columns] == [
        "order_id",
        "customer_id",
        "order_date",
        "status",
    ]
    assert orders.columns[0].primary_key
    assert orders.foreign_keys == [ForeignKey("customer_id", "customers", "customer_id")]
    assert orders.row_count == 600
    assert len(orders.sample_rows) == 3


def test_render_schema_shows_types_keys_and_references(db_path):
    conn = connect_readonly(db_path)
    try:
        text = render_schema(introspect(conn))
    finally:
        conn.close()

    assert "TABLE orders (600 rows)" in text
    assert "order_id INTEGER PRIMARY KEY" in text
    assert "customer_id INTEGER NOT NULL -> customers.customer_id" in text
    assert "sample rows:" in text


def test_sample_rows_can_be_left_out(db_path):
    conn = connect_readonly(db_path)
    try:
        text = render_schema(introspect(conn, sample_rows=0))
    finally:
        conn.close()
    assert "sample rows" not in text


def test_table_names_that_need_quoting():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE "order details" ("unit price" REAL)')
    conn.execute('INSERT INTO "order details" VALUES (1.5)')
    (table,) = introspect(conn)
    conn.close()
    assert table.name == "order details"
    assert table.columns[0].name == "unit price"
    assert table.row_count == 1


def test_quote_identifier_escapes_double_quotes():
    assert quote_identifier('we"ird') == '"we""ird"'
