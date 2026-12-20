import sqlite3

import pytest

from text2sql.agent import EXECUTION_ERROR, GUARD_REJECTED, NO_SQL, TextToSQLAgent
from text2sql.llm import ScriptedLLM

from .conftest import sql_block


def test_answers_on_the_first_attempt(db_path):
    llm = ScriptedLLM([sql_block("SELECT COUNT(*) FROM customers")])
    with TextToSQLAgent(llm, db_path) as agent:
        answer = agent.ask("How many customers are there?")

    assert answer.ok
    assert answer.result.rows == [(120,)]
    assert answer.sql == "SELECT COUNT(*) FROM customers"
    assert len(answer.attempts) == 1

    system, messages = llm.calls[0]
    assert "TABLE customers (120 rows)" in system
    assert messages == [{"role": "user", "content": "How many customers are there?"}]


def test_error_is_sent_back_and_the_second_attempt_succeeds(db_path):
    llm = ScriptedLLM(
        [
            sql_block("SELECT COUNT(*) FROM clients"),
            sql_block("SELECT COUNT(*) FROM customers"),
        ]
    )
    with TextToSQLAgent(llm, db_path) as agent:
        answer = agent.ask("How many customers are there?")

    assert answer.ok
    assert [attempt.failure for attempt in answer.attempts] == [EXECUTION_ERROR, None]

    _, second_call = llm.calls[1]
    assert [message["role"] for message in second_call] == ["user", "assistant", "user"]
    assert "clients" in second_call[1]["content"]
    assert "no such table: clients" in second_call[2]["content"]


def test_gives_up_after_max_attempts(db_path):
    llm = ScriptedLLM([sql_block("SELECT * FROM nowhere")] * 3)
    with TextToSQLAgent(llm, db_path, max_attempts=3) as agent:
        answer = agent.ask("anything")

    assert not answer.ok
    assert answer.failure == EXECUTION_ERROR
    assert len(llm.calls) == 3


def test_write_statement_is_rejected_and_changes_nothing(db_path):
    llm = ScriptedLLM([sql_block("DELETE FROM customers")])
    with TextToSQLAgent(llm, db_path, max_attempts=1) as agent:
        answer = agent.ask("Remove all customers")

    assert not answer.ok
    assert answer.failure == GUARD_REJECTED
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 120
    finally:
        conn.close()


def test_reply_without_sql(db_path):
    llm = ScriptedLLM(["I am not sure what you mean."])
    with TextToSQLAgent(llm, db_path, max_attempts=1) as agent:
        answer = agent.ask("???")

    assert answer.failure == NO_SQL
    assert answer.sql is None


def test_sample_rows_setting_controls_what_reaches_the_prompt(db_path):
    with TextToSQLAgent(ScriptedLLM([]), db_path, sample_rows=0) as agent:
        assert "sample rows" not in agent.system_prompt


def test_max_attempts_must_be_positive(db_path):
    with pytest.raises(ValueError):
        TextToSQLAgent(ScriptedLLM([]), db_path, max_attempts=0)
