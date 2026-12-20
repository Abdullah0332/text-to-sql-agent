# text-to-sql-agent

Ask a question in English, get the answer from a SQLite database. A language model writes the SQL; this project is everything around that call: reading the schema, building the prompt, checking that the SQL is a single read-only statement, running it with limits, and measuring how often the returned rows are correct.

It addresses two problems that appear as soon as a model is allowed to write queries:

1. The model's output is untrusted input. A reply of `DROP TABLE orders` must not reach the database, and "we told it not to in the prompt" is not a control.
2. Generated SQL cannot be judged by reading it or by comparing strings. Many different queries are correct for one question. The only useful check is to run the query and compare the rows.

The database is a small shop (categories, products, customers, orders, order items). All of its data is synthetic, generated from a fixed seed. Nothing in this repository describes a real business.

## How it works

```mermaid
flowchart LR
    Q[question] --> P[prompt builder]
    S[schema introspection] --> P
    P --> L[LLMClient]
    L --> X[extract SQL]
    X --> G["guard: static check"]
    G --> E["executor: read-only connection + authorizer"]
    E --> R[rows]
    G -. error text .-> L
    E -. error text .-> L
```

| Module | What it does |
| --- | --- |
| `sample_db.py` | Generates the synthetic shop database from a seed. |
| `schema.py` | Reads tables, columns, foreign keys, row counts and a few sample rows with `PRAGMA` calls, and renders them as text for the prompt. |
| `prompt.py` | System prompt (rules plus schema), the repair message, and extraction of the SQL from a reply. |
| `llm.py` | `LLMClient` protocol with one method. `ScriptedLLM` returns replies you give it and makes no network calls. `AnthropicLLM` calls Claude through the official SDK. |
| `guard.py` | Static check on the SQL text. |
| `executor.py` | Runs the statement on a read-only connection with an authorizer, a row limit and a time limit. |
| `agent.py` | Ties the steps together. If a step fails, the error goes back to the model for one more attempt (`max_attempts`, default 2). |
| `evaluate.py` | Runs the evaluation set and reports execution accuracy. |

The core package uses only the Python standard library. The `anthropic` SDK is an optional extra.

### The safety guard

There are three layers and each one works without the others.

`guard.check_sql` looks at the text. It removes comments, blanks out the contents of string literals and quoted identifiers, and then requires one statement that starts with `SELECT` or `WITH` and contains no write or DDL keyword. Masking the literals first is what lets `SELECT 'a; DROP TABLE x'` through while `SELECT 1; DROP TABLE x` is rejected. This layer exists mostly for its error messages: "only one statement is allowed" is something the model can act on in the repair attempt.

The connection is opened with `mode=ro`, so SQLite refuses writes to the file.

A SQLite authorizer callback allows four operations (`SELECT`, column reads, function calls, recursive CTEs) and denies the rest, including `PRAGMA`, `ATTACH` and anything inside a `WITH ... DELETE`. The authorizer runs when SQLite compiles the statement, so it sees what the statement really does and does not depend on the keyword list being complete.

The tests send write statements straight to the executor's connection, skipping the text check, and assert that SQLite rejects each one and the row count does not change.

A progress handler stops any query that runs longer than the time limit (5 seconds by default), and results are cut at `max_rows` (200 by default).

### The evaluation

`eval/cases.json` holds 28 questions (8 easy, 10 medium, 10 hard). Each has the rows a correct query returns, a flag for whether row order matters, and a reference query. A case passes if the agent's rows equal the expected rows after normalisation: numbers are rounded to 2 decimals so `3` equals `3.0`, and rows are sorted unless the question asks for an order. Column names are ignored. Column order is not.

The expected rows are stored as literals. `text2sql refresh-expected` regenerates them from the reference SQL, and a test fails if the committed rows and the reference SQL ever disagree.

Failures are reported by category: `no_sql`, `guard_rejected`, `execution_error`, `wrong_result`, `llm_error`.

## How to run

Requires Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

text2sql build-db          # writes data/shop.db (synthetic)
text2sql schema            # prints the schema text that goes into the prompt
text2sql eval              # offline harness self-check, no model involved
```

To use a real model, install the SDK extra and provide credentials:

```bash
pip install -e ".[anthropic]"
cp .env.example .env       # add the API key
set -a; source .env; set +a

text2sql ask "Which five products sold the most units in completed orders?"
text2sql eval --llm anthropic --out reports/anthropic.json
```

`text2sql ask` and `text2sql eval --llm anthropic` call a paid API. The model defaults to `claude-opus-5-5` and can be changed with `TEXT2SQL_MODEL`. The request opts into the API's server-side refusal fallback, which is a beta feature; `TEXT2SQL_REFUSAL_FALLBACK=0` sends a plain request.

From Python:

```python
from text2sql.agent import TextToSQLAgent
from text2sql.llm import AnthropicLLM

with TextToSQLAgent(AnthropicLLM(), "data/shop.db") as agent:
    answer = agent.ask("How many customers live in Germany?")
    print(answer.sql, answer.result.rows)
```

To support another provider, write a class with a `complete(system, messages) -> str` method and pass it in.

## Tests

```bash
pytest -q
```

The suite needs no API key and no network. It covers the data generator (same seed gives the same database), schema introspection, the guard (accepted and rejected statements), the executor (authorizer, read-only mode, row limit, time limit), the retry loop, the scoring rules and the CLI. The `AnthropicLLM` tests inject a fake client and check the request that would be sent; they are skipped if the SDK is not installed.

The GitHub Actions workflow in `.github/workflows/tests.yml` runs the linter, the tests and the offline evaluation self-check on Python 3.10, 3.12 and 3.13.

## Results

These are the only things that were run, on macOS with Python 3.13.9 and SQLite 3.50.4.

`pytest -q`, with `pip install -e ".[dev,anthropic]"`:

```
86 passed in 1.73s
```

With `pip install -e ".[dev]"` only, in a fresh virtual environment, the five `AnthropicLLM` tests are skipped:

```
81 passed, 5 skipped in 0.37s
```

`text2sql build-db && text2sql eval`:

```
harness self-check: the reference SQL is replayed, no model is called
execution accuracy: 28/28 (100.0%)
  easy    8/8
  medium  10/10
  hard    10/10
```

The 28/28 is not a model score. In replay mode the "model" answers every question with the reference query, so 100% is the only acceptable outcome. It shows that the pipeline, the guard, the executor and the stored expected rows agree with each other. A separate test feeds the harness a wrong answer, a query that does not run and a simulated API failure, and checks that each is counted as a failure in the right category.

There is no accuracy number for a real model in this repository yet.

## Not run yet

| What | Needs |
| --- | --- |
| `text2sql eval --llm anthropic` (execution accuracy of a real model) | An Anthropic API key or an `ant auth login` profile. At most 56 API calls: 28 questions, up to 2 attempts each. The token cost has not been measured. |
| `text2sql ask "..."` | Same credentials. |
| `AnthropicLLM` against the live API | Same credentials. Its request shape is unit-tested with a fake client, but no real request has been sent, so the model id, the `output_config` effort setting and the refusal-fallback beta parameters are untested against the service. |
| The GitHub Actions workflow | A push to GitHub. It has not run. The tests were run locally on Python 3.13 only, not on 3.10 or 3.12. |

## Limitations

- SQLite only. The guard's tokenizer and the authorizer are SQLite-specific. Postgres would need a read-only role and a statement timeout in place of the authorizer.
- The text check is a keyword scan, not a parser. It can reject a valid query that uses an unquoted column named `update` or `release`. It cannot let a write through, because the authorizer and the read-only connection do not depend on it.
- The evaluation set is small, written by one person, and tied to one schema with five tables. A score on it says little about other databases. The reference queries were not reviewed by a second person.
- Execution accuracy can pass a wrong query that happens to return the right rows on this data, and it fails a correct query that returns the columns in a different order than the question lists them.
- Questions that depend on ties (for example "top 5" where places 5 and 6 are equal) would be ambiguous. The current cases have no tie at a `LIMIT` boundary and no tie in an ordering key that lacks a tie-breaker, checked against the seed 7 database. No test enforces this for new cases.
- The whole schema goes into every prompt. That is fine for five tables and will not work for five hundred.
- By default three sample rows per table are sent to the model. On a database with personal data, set `sample_rows=0`.
- The read-only connection stops writes. It does not stop the model from reading any table in the file, so there is no row-level or column-level access control.
- One question, one answer. There is no conversation memory and no follow-up questions.

## Next steps

- Run the evaluation against a real model and publish the per-category failures, then compare `max_attempts=1` with `max_attempts=2` to see what the repair loop is worth.
- Compare prompt variants on the same set: schema with and without sample rows, with and without foreign keys.
- Replace the keyword scan with a real SQL parser (for example `sqlglot`) to remove the false positives and to check table and column names before execution.
- Pick relevant tables per question for larger schemas.
- Add a second database with a different shape, so the evaluation is not tuned to one schema.

## License

MIT. See `LICENSE`.
