"""Static check that a piece of SQL is one read-only statement."""

from __future__ import annotations

import re


class UnsafeSQLError(ValueError):
    """The SQL is not a single read-only statement."""


# REPLACE is handled separately because replace() is also an ordinary string function.
_FORBIDDEN = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "ATTACH",
    "DETACH",
    "PRAGMA",
    "VACUUM",
    "REINDEX",
    "ANALYZE",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT",
    "RELEASE",
)
_FORBIDDEN_RE = re.compile(r"\b(" + "|".join(_FORBIDDEN) + r")\b", re.IGNORECASE)
_REPLACE_INTO_RE = re.compile(r"\bREPLACE\s+INTO\b", re.IGNORECASE)
_FIRST_WORD_RE = re.compile(r"\s*([A-Za-z]+)")

_QUOTES = {"'": "'", '"': '"', "`": "`", "[": "]"}


def _split_code_and_quotes(sql: str) -> tuple[str, str]:
    """Return ``sql`` without comments, and a copy with quoted contents blanked out."""
    clean: list[str] = []
    masked: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end == -1 else end  # keep the newline itself
            continue
        if sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            if end == -1:
                raise UnsafeSQLError("unterminated /* comment")
            clean.append(" ")
            masked.append(" ")
            i = end + 2
            continue
        if ch in _QUOTES:
            closer = _QUOTES[ch]
            j = i + 1
            while True:
                j = sql.find(closer, j)
                if j == -1:
                    raise UnsafeSQLError(f"unterminated {ch} quote")
                # A doubled closing quote is an escaped quote, not the end.
                if closer != "]" and sql.startswith(closer, j + 1):
                    j += 2
                    continue
                break
            token = sql[i : j + 1]
            clean.append(token)
            masked.append(ch + " " * (len(token) - 2) + closer)
            i = j + 1
            continue
        clean.append(ch)
        masked.append(ch)
        i += 1
    return "".join(clean), "".join(masked)


def check_sql(sql: str) -> str:
    """Validate ``sql`` and return it with comments and trailing ``;`` removed."""
    clean, masked = _split_code_and_quotes(sql)

    # ``clean`` and ``masked`` have equal length, so one cut drops the same suffix from both.
    masked = masked.rstrip()
    while masked.endswith(";"):
        masked = masked[:-1].rstrip()
    clean = clean[: len(masked)].strip()
    masked = masked.strip()

    if not masked:
        raise UnsafeSQLError("empty statement")
    if ";" in masked:
        raise UnsafeSQLError("only one statement is allowed")

    first = _FIRST_WORD_RE.match(masked)
    if first is None or first.group(1).upper() not in ("SELECT", "WITH"):
        raise UnsafeSQLError("statement must start with SELECT or WITH")

    forbidden = _FORBIDDEN_RE.search(masked) or _REPLACE_INTO_RE.search(masked)
    if forbidden:
        keyword = " ".join(forbidden.group(0).upper().split())
        raise UnsafeSQLError(f"keyword {keyword} is not allowed in a read-only query")
    return clean
