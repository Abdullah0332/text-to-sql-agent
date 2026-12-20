import sqlite3

from text2sql.sample_db import LAST_ORDERING_CUSTOMER, N_CUSTOMERS, N_ORDERS, build_sample_db


def _dump(path) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


def test_same_seed_gives_identical_database(tmp_path):
    first = build_sample_db(tmp_path / "a.db", seed=7)
    second = build_sample_db(tmp_path / "b.db", seed=7)
    assert _dump(first) == _dump(second)


def test_different_seed_gives_different_data(tmp_path):
    first = build_sample_db(tmp_path / "a.db", seed=7)
    second = build_sample_db(tmp_path / "b.db", seed=8)
    assert _dump(first) != _dump(second)


def test_row_counts_and_integrity(db_path):
    conn = sqlite3.connect(db_path)
    try:

        def count(table: str) -> int:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        assert count("categories") == 6
        assert count("products") == 40
        assert count("customers") == N_CUSTOMERS
        assert count("orders") == N_ORDERS
        assert count("order_items") >= N_ORDERS
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        orders_without_items = conn.execute(
            "SELECT COUNT(*) FROM orders o "
            "WHERE NOT EXISTS (SELECT 1 FROM order_items oi WHERE oi.order_id = o.order_id)"
        ).fetchone()[0]
        assert orders_without_items == 0
    finally:
        conn.close()


def test_some_customers_have_no_orders(db_path):
    conn = sqlite3.connect(db_path)
    try:
        never_ordered = conn.execute(
            "SELECT COUNT(*) FROM customers "
            "WHERE customer_id NOT IN (SELECT customer_id FROM orders)"
        ).fetchone()[0]
    finally:
        conn.close()
    assert never_ordered >= N_CUSTOMERS - LAST_ORDERING_CUSTOMER


def test_rebuild_replaces_existing_file(tmp_path):
    path = tmp_path / "shop.db"
    build_sample_db(path)
    build_sample_db(path)  # would raise "table already exists" if the file were kept
    assert path.exists()
