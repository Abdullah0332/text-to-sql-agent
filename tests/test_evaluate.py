from text2sql.agent import EXECUTION_ERROR, TextToSQLAgent
from text2sql.evaluate import (
    LLM_ERROR,
    WRONG_RESULT,
    evaluate,
    gold_replay_llm,
    refresh_expected,
    results_match,
)
from text2sql.llm import LLMError, ScriptedLLM

from .conftest import CASES_PATH, sql_block


def test_row_order_is_ignored_unless_the_case_is_ordered():
    assert results_match([(1,), (2,)], [(2,), (1,)], ordered=False)
    assert not results_match([(1,), (2,)], [(2,), (1,)], ordered=True)


def test_numbers_are_compared_after_rounding():
    assert results_match([(3,)], [(3.0,)], ordered=True)
    assert results_match([(12.5000001,)], [(12.5,)], ordered=True)
    assert not results_match([(12.51,)], [(12.5,)], ordered=True)


def test_duplicates_nulls_and_column_order_count():
    assert not results_match([(1,), (1,)], [(1,)], ordered=False)
    assert results_match([(None, "a"), (1, "b")], [(1, "b"), (None, "a")], ordered=False)
    assert not results_match([("a", 1)], [(1, "a")], ordered=False)


def test_case_file_is_well_formed(cases):
    assert len(cases) == 28
    assert len({case.id for case in cases}) == len(cases)
    assert {case.difficulty for case in cases} == {"easy", "medium", "hard"}
    assert all(case.expected for case in cases)


def test_reference_sql_reproduces_the_stored_expected_rows(db_path, cases):
    """Guards the committed expected rows against drift in the data or the gold SQL."""
    with TextToSQLAgent(gold_replay_llm(cases), db_path) as agent:
        report = evaluate(agent, cases)
    assert report.failure_counts() == {}
    assert report.passed == report.total == 28
    assert report.accuracy == 1.0


def test_wrong_answers_and_errors_are_scored_as_failures(db_path, cases):
    subset = cases[:4]
    replies = {
        subset[0].question: sql_block(subset[0].gold_sql),  # correct
        subset[1].question: sql_block("SELECT name FROM categories LIMIT 2"),  # runs, wrong rows
        subset[2].question: sql_block("SELECT COUNT(*) FROM stockroom"),  # does not run
    }

    def reply(system, messages):
        question = messages[0]["content"]
        if question not in replies:
            raise LLMError("simulated outage")
        return replies[question]

    with TextToSQLAgent(ScriptedLLM(reply), db_path) as agent:
        report = evaluate(agent, subset)

    assert [outcome.passed for outcome in report.outcomes] == [True, False, False, False]
    assert [outcome.failure for outcome in report.outcomes] == [
        None,
        WRONG_RESULT,
        EXECUTION_ERROR,
        LLM_ERROR,
    ]
    assert report.outcomes[2].attempts == 2
    assert report.accuracy == 0.25

    summary = report.to_dict()
    assert summary["passed"] == 1
    assert summary["failures"] == {WRONG_RESULT: 1, EXECUTION_ERROR: 1, LLM_ERROR: 1}
    assert "1/4" in report.summary()


def test_refresh_expected_is_a_no_op_on_the_committed_file(db_path, tmp_path):
    copy = tmp_path / "cases.json"
    copy.write_text(CASES_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    assert refresh_expected(copy, db_path) == 0
