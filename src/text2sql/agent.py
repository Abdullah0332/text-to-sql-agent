"""The question-to-answer pipeline with a bounded repair loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .executor import ExecutionError, QueryResult, SafeExecutor, connect_readonly
from .guard import UnsafeSQLError
from .llm import LLMClient, Message
from .prompt import build_repair_message, build_system_prompt, extract_sql
from .schema import introspect, render_schema

NO_SQL = "no_sql"
GUARD_REJECTED = "guard_rejected"
EXECUTION_ERROR = "execution_error"


@dataclass(frozen=True)
class Attempt:
    sql: str | None
    failure: str | None = None  # a failure category constant, None on success
    error: str | None = None


@dataclass
class AgentResult:
    question: str
    attempts: list[Attempt] = field(default_factory=list)
    result: QueryResult | None = None

    @property
    def ok(self) -> bool:
        return self.result is not None

    @property
    def sql(self) -> str | None:
        """The last SQL the model produced, whether or not it ran."""
        return self.attempts[-1].sql if self.attempts else None

    @property
    def failure(self) -> str | None:
        return None if self.ok or not self.attempts else self.attempts[-1].failure


class TextToSQLAgent:
    """Answers questions about one SQLite database, with up to ``max_attempts`` tries each."""

    def __init__(
        self,
        llm: LLMClient,
        db_path: str | Path,
        max_attempts: int = 2,
        max_rows: int = 200,
        timeout_s: float = 5.0,
        sample_rows: int = 3,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.llm = llm
        self.max_attempts = max_attempts
        self.executor = SafeExecutor(db_path, max_rows=max_rows, timeout_s=timeout_s)
        # Separate connection: introspection uses PRAGMA, which the executor's authorizer denies.
        conn = connect_readonly(db_path)
        try:
            self.schema_text = render_schema(introspect(conn, sample_rows=sample_rows))
        finally:
            conn.close()
        self.system_prompt = build_system_prompt(self.schema_text)

    def ask(self, question: str) -> AgentResult:
        outcome = AgentResult(question)
        messages: list[Message] = [{"role": "user", "content": question}]

        for _ in range(self.max_attempts):
            reply = self.llm.complete(self.system_prompt, messages)
            attempt, outcome.result = self._try_reply(reply)
            outcome.attempts.append(attempt)
            if outcome.ok:
                break
            messages.append({"role": "assistant", "content": reply})
            messages.append({"role": "user", "content": build_repair_message(attempt.error)})
        return outcome

    def _try_reply(self, reply: str) -> tuple[Attempt, QueryResult | None]:
        sql = extract_sql(reply)
        if sql is None:
            return Attempt(None, NO_SQL, "the reply did not contain a SQL statement"), None
        try:
            result = self.executor.run(sql)
        except UnsafeSQLError as exc:
            return Attempt(sql, GUARD_REJECTED, str(exc)), None
        except ExecutionError as exc:
            return Attempt(sql, EXECUTION_ERROR, str(exc)), None
        return Attempt(sql), result

    def close(self) -> None:
        self.executor.close()

    def __enter__(self) -> TextToSQLAgent:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
