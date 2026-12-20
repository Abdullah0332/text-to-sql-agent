from text2sql.prompt import build_repair_message, build_system_prompt, extract_sql


def test_system_prompt_contains_the_schema():
    prompt = build_system_prompt("TABLE customers (120 rows)")
    assert "TABLE customers (120 rows)" in prompt
    assert "SELECT" in prompt


def test_repair_message_contains_the_error():
    assert "no such column: nickname" in build_repair_message("no such column: nickname")


def test_extracts_sql_from_a_fenced_block():
    assert extract_sql("```sql\nSELECT 1\n```") == "SELECT 1"


def test_fence_without_language_tag():
    assert extract_sql("```\nSELECT 1\n```") == "SELECT 1"


def test_takes_the_last_block_when_the_model_shows_its_work():
    reply = "First try:\n```sql\nSELECT 1\n```\nBetter:\n```sql\nSELECT 2\n```"
    assert extract_sql(reply) == "SELECT 2"


def test_accepts_bare_sql():
    assert extract_sql("  select name from customers ") == "select name from customers"
    assert extract_sql("WITH x AS (SELECT 1) SELECT * FROM x").startswith("WITH")


def test_prose_without_sql_gives_none():
    assert extract_sql("I cannot answer that from this schema.") is None
    assert extract_sql("```sql\n\n```") is None
