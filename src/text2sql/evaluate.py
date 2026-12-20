"""Execution accuracy: does the generated SQL return the expected rows?"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from .agent import TextToSQLAgent
from .executor import SafeExecutor
from .llm import LLMError, Message, ScriptedLLM

WRONG_RESULT = "wrong_result"
LLM_ERROR = "llm_error"

# Rounding lets 12.5 match 12.50000001 and an integer 3 match a float 3.0.
FLOAT_DECIMALS = 2

_DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}


@dataclass(frozen=True)
class EvalCase:
    id: str
    question: str
    difficulty: str
    ordered: bool  # True if the question asks for a specific row order
    gold_sql: str
    expected: list[tuple]


@dataclass(frozen=True)
class CaseOutcome:
    case_id: str
    difficulty: str
    passed: bool
    failure: str | None
    attempts: int
    sql: str | None
    error: str | None


def load_cases(path: str | Path) -> list[EvalCase]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        EvalCase(
            id=case["id"],
            question=case["question"],
            difficulty=case["difficulty"],
            ordered=case["ordered"],
            gold_sql=case["gold_sql"],
            expected=[tuple(row) for row in case["expected"]],
        )
        for case in data["cases"]
    ]


def _normalise_cell(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), FLOAT_DECIMALS) + 0.0  # "+ 0.0" turns -0.0 into 0.0
    return value


def normalise_rows(rows, ordered: bool) -> list[tuple]:
    """Round numbers and, unless ``ordered``, sort rows so result sets compare with ``==``."""
    normalised = [tuple(_normalise_cell(value) for value in row) for row in rows]
    return normalised if ordered else sorted(normalised, key=repr)


def results_match(actual, expected, ordered: bool) -> bool:
    return normalise_rows(actual, ordered) == normalise_rows(expected, ordered)


@dataclass
class EvalReport:
    outcomes: list[CaseOutcome]

    @property
    def total(self) -> int:
        return len(self.outcomes)

    @property
    def passed(self) -> int:
        return sum(outcome.passed for outcome in self.outcomes)

    @property
    def accuracy(self) -> float:
        return self.passed / self.total if self.total else 0.0

    def by_difficulty(self) -> dict[str, tuple[int, int]]:
        """Map difficulty -> (passed, total)."""
        totals = Counter(outcome.difficulty for outcome in self.outcomes)
        passes = Counter(outcome.difficulty for outcome in self.outcomes if outcome.passed)
        levels = sorted(totals, key=lambda level: (_DIFFICULTY_ORDER.get(level, 99), level))
        return {level: (passes[level], totals[level]) for level in levels}

    def failure_counts(self) -> dict[str, int]:
        return dict(Counter(o.failure for o in self.outcomes if o.failure is not None))

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "passed": self.passed,
            "execution_accuracy": round(self.accuracy, 4),
            "by_difficulty": {
                level: {"passed": p, "total": t} for level, (p, t) in self.by_difficulty().items()
            },
            "failures": self.failure_counts(),
            "cases": [asdict(outcome) for outcome in self.outcomes],
        }

    def summary(self) -> str:
        lines = [f"execution accuracy: {self.passed}/{self.total} ({self.accuracy:.1%})"]
        for level, (passed, total) in self.by_difficulty().items():
            lines.append(f"  {level:<7} {passed}/{total}")
        for failure, count in sorted(self.failure_counts().items()):
            lines.append(f"  failed with {failure}: {count}")
        for outcome in self.outcomes:
            if not outcome.passed:
                lines.append(f"  FAIL {outcome.case_id} [{outcome.failure}] {outcome.error or ''}")
        return "\n".join(lines)


def evaluate(agent: TextToSQLAgent, cases: list[EvalCase]) -> EvalReport:
    """Ask the agent every question and score the rows it returns."""
    outcomes = []
    for case in cases:
        try:
            answer = agent.ask(case.question)
        except LLMError as exc:
            outcomes.append(
                CaseOutcome(case.id, case.difficulty, False, LLM_ERROR, 0, None, str(exc))
            )
            continue

        failure, error = answer.failure, None
        if answer.ok:
            if not results_match(answer.result.rows, case.expected, case.ordered):
                failure = WRONG_RESULT
                error = (
                    f"expected {len(case.expected)} row(s), "
                    f"got {len(answer.result.rows)} or different values"
                )
        else:
            error = answer.attempts[-1].error
        outcomes.append(
            CaseOutcome(
                case_id=case.id,
                difficulty=case.difficulty,
                passed=failure is None,
                failure=failure,
                attempts=len(answer.attempts),
                sql=answer.sql,
                error=error,
            )
        )
    return EvalReport(outcomes)


def gold_replay_llm(cases: list[EvalCase]) -> ScriptedLLM:
    """Stand-in "model" that replays the reference SQL, so its score is 100% by construction."""
    gold = {case.question: case.gold_sql for case in cases}

    def reply(system: str, messages: list[Message]) -> str:
        question = messages[0]["content"]
        return f"```sql\n{gold[question]}\n```"

    return ScriptedLLM(reply)


def refresh_expected(cases_path: str | Path, db_path: str | Path) -> int:
    """Re-run every ``gold_sql``, rewrite ``expected`` and return how many cases changed."""
    path = Path(cases_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    with SafeExecutor(db_path, max_rows=1000) as executor:
        for case in data["cases"]:
            rows = [list(row) for row in executor.run(case["gold_sql"]).rows]
            if rows != case.get("expected"):
                changed += 1
            case["expected"] = rows
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return changed
