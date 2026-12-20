import pytest

from text2sql.guard import UnsafeSQLError, check_sql

ALLOWED = [
    "SELECT 1",
    "select name from customers",
    "  SELECT COUNT(*) FROM orders;  ",
    "WITH big AS (SELECT * FROM orders) SELECT COUNT(*) FROM big",
    # Keywords and semicolons inside literals or quoted names are data, not code.
    "SELECT 'drop table customers; --' AS note",
    "SELECT * FROM customers WHERE name = 'O''Brien; DELETE'",
    'SELECT "update" FROM t',
    "SELECT [delete] FROM t",
    # replace() is a normal string function.
    "SELECT REPLACE(name, 'a', 'b') FROM customers",
    # Words that merely contain a forbidden keyword.
    "SELECT created_at, updated_by FROM audit",
]

REJECTED = [
    ("", "empty"),
    ("   ;  ", "empty"),
    ("-- nothing here", "empty"),
    ("SELECT 1; SELECT 2", "one statement"),
    ("SELECT 1; DROP TABLE customers", "one statement"),
    ("DELETE FROM customers", "must start with"),
    ("UPDATE products SET stock = 0", "must start with"),
    ("INSERT INTO categories VALUES (9, 'x')", "must start with"),
    ("DROP TABLE orders", "must start with"),
    ("PRAGMA table_info(customers)", "must start with"),
    ("ATTACH DATABASE 'other.db' AS other", "must start with"),
    ("EXPLAIN SELECT 1", "must start with"),
    # A CTE can legally prefix a write in SQLite.
    ("WITH x AS (SELECT 1) DELETE FROM customers", "DELETE"),
    ("WITH x AS (SELECT 1) INSERT INTO categories SELECT 9, 'x'", "INSERT"),
    ("WITH x AS (SELECT 1) REPLACE INTO categories SELECT 9, 'x'", "REPLACE INTO"),
    # A comment must not be able to hide the second statement from the check.
    ("SELECT 1 /* ; */ ; DELETE FROM customers", "one statement"),
    ("SELECT 'unterminated", "unterminated"),
    ("SELECT 1 /* never closed", "unterminated"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_read_only_statements_pass(sql):
    assert check_sql(sql)


@pytest.mark.parametrize(("sql", "reason"), REJECTED)
def test_unsafe_statements_are_rejected(sql, reason):
    with pytest.raises(UnsafeSQLError, match=reason):
        check_sql(sql)


def test_returns_sql_without_comments_or_trailing_semicolon():
    sql = "SELECT name -- the customer\nFROM customers /* all of them */ ;"
    assert check_sql(sql).split() == ["SELECT", "name", "FROM", "customers"]


def test_comment_markers_inside_a_string_are_kept():
    assert check_sql("SELECT '-- not a comment' AS s") == "SELECT '-- not a comment' AS s"
