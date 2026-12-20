from pathlib import Path

import pytest

from text2sql.evaluate import load_cases
from text2sql.sample_db import build_sample_db

CASES_PATH = Path(__file__).resolve().parent.parent / "eval" / "cases.json"


@pytest.fixture(scope="session")
def db_path(tmp_path_factory) -> Path:
    """The synthetic sample database, built once per test run."""
    return build_sample_db(tmp_path_factory.mktemp("db") / "shop.db")


@pytest.fixture(scope="session")
def cases():
    return load_cases(CASES_PATH)


def sql_block(sql: str) -> str:
    """Wrap SQL the way the prompt asks the model to."""
    return f"```sql\n{sql}\n```"
