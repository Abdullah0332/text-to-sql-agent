"""Builds the prompts and pulls the SQL back out of the model's reply."""

from __future__ import annotations

import re

SYSTEM_TEMPLATE = """\
You translate questions into SQL for a SQLite database.

Rules:
- Answer with exactly one SQLite SELECT statement (a WITH clause is fine).
- The database is read-only. Never write INSERT, UPDATE, DELETE, PRAGMA or DDL.
- Use only the tables and columns listed in the schema below.
- Return only the columns the question asks for, in the order it mentions them.
- Dates are stored as ISO text (YYYY-MM-DD). Use strftime or string comparison.
- Put the statement in a ```sql code block and write nothing after it.

Schema:

{schema}
"""

REPAIR_TEMPLATE = """\
That query could not be used.

Error: {error}

Write a corrected SQLite SELECT statement for the same question, in a ```sql code block.
"""

_SQL_BLOCK_RE = re.compile(r"```(?:sql|sqlite)?[ \t]*\n(.*?)```", re.DOTALL | re.IGNORECASE)


def build_system_prompt(schema_text: str) -> str:
    return SYSTEM_TEMPLATE.format(schema=schema_text)


def build_repair_message(error: str) -> str:
    return REPAIR_TEMPLATE.format(error=error)


def extract_sql(reply: str) -> str | None:
    """Return the SQL in ``reply``: the last fenced block, where a final answer usually is."""
    blocks = _SQL_BLOCK_RE.findall(reply)
    if blocks:
        return blocks[-1].strip() or None
    bare = reply.strip()
    if re.match(r"(?i)(select|with)\b", bare):
        return bare
    return None
