"""Command-line entry point: ``text2sql <command>``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent import TextToSQLAgent
from .evaluate import evaluate, gold_replay_llm, load_cases, refresh_expected
from .executor import ExecutionError, connect_readonly
from .llm import AnthropicLLM, LLMError
from .sample_db import DEFAULT_SEED, build_sample_db
from .schema import introspect, render_schema

DEFAULT_DB = "data/shop.db"
DEFAULT_CASES = "eval/cases.json"


def _print_table(columns: list[str], rows: list[tuple]) -> None:
    cells = [[str(c) for c in columns]] + [["" if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(columns))]
    for index, row in enumerate(cells):
        line = "  ".join(value.ljust(width) for value, width in zip(row, widths, strict=True))
        print(line.rstrip())
        if index == 0:
            print("  ".join("-" * width for width in widths))


def cmd_build_db(args) -> int:
    path = build_sample_db(args.db, seed=args.seed)
    print(f"wrote synthetic sample database to {path}")
    return 0


def cmd_schema(args) -> int:
    conn = connect_readonly(args.db)
    try:
        print(render_schema(introspect(conn, sample_rows=args.sample_rows)))
    finally:
        conn.close()
    return 0


def cmd_ask(args) -> int:
    with TextToSQLAgent(AnthropicLLM(), args.db, max_attempts=args.max_attempts) as agent:
        answer = agent.ask(args.question)
    for number, attempt in enumerate(answer.attempts, start=1):
        note = f" ({attempt.failure}: {attempt.error})" if attempt.failure else ""
        print(f"-- attempt {number}{note}")
        print(attempt.sql or "(no SQL in reply)")
    if not answer.ok:
        return 1
    print()
    _print_table(answer.result.columns, answer.result.rows)
    if answer.result.truncated:
        print(f"... more rows not shown (limit {agent.executor.max_rows})")
    return 0


def cmd_eval(args) -> int:
    cases = load_cases(args.cases)
    llm = gold_replay_llm(cases) if args.llm == "replay" else AnthropicLLM()
    with TextToSQLAgent(llm, args.db, max_attempts=args.max_attempts) as agent:
        report = evaluate(agent, cases)
    if args.llm == "replay":
        print("harness self-check: the reference SQL is replayed, no model is called")
    else:
        print(f"model: {llm.model} (effort {llm.effort})")
    print(report.summary())
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {"llm": args.llm, "model": getattr(llm, "model", None), **report.to_dict()}
        out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out}")
    # In replay mode anything below 100% means the harness or the data broke.
    return 1 if args.llm == "replay" and report.passed != report.total else 0


def cmd_refresh_expected(args) -> int:
    changed = refresh_expected(args.cases, args.db)
    print(f"rewrote expected rows in {args.cases}; {changed} case(s) changed")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="text2sql", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add_db(sub) -> None:
        sub.add_argument("--db", default=DEFAULT_DB, help=f"SQLite file (default {DEFAULT_DB})")

    sub = commands.add_parser("build-db", help="generate the synthetic sample database")
    add_db(sub)
    sub.add_argument("--seed", type=int, default=DEFAULT_SEED)
    sub.set_defaults(func=cmd_build_db)

    sub = commands.add_parser("schema", help="print the schema text that goes into the prompt")
    add_db(sub)
    sub.add_argument("--sample-rows", type=int, default=3)
    sub.set_defaults(func=cmd_schema)

    sub = commands.add_parser("ask", help="answer one question (calls the Anthropic API)")
    add_db(sub)
    sub.add_argument("question")
    sub.add_argument("--max-attempts", type=int, default=2)
    sub.set_defaults(func=cmd_ask)

    sub = commands.add_parser("eval", help="measure execution accuracy on the evaluation set")
    add_db(sub)
    sub.add_argument("--cases", default=DEFAULT_CASES)
    sub.add_argument(
        "--llm",
        choices=["replay", "anthropic"],
        default="replay",
        help="replay = offline harness self-check; anthropic = real model (paid API)",
    )
    sub.add_argument("--max-attempts", type=int, default=2)
    sub.add_argument("--out", help="write the full report as JSON to this path")
    sub.set_defaults(func=cmd_eval)

    sub = commands.add_parser(
        "refresh-expected", help="recompute expected rows from the reference SQL"
    )
    add_db(sub)
    sub.add_argument("--cases", default=DEFAULT_CASES)
    sub.set_defaults(func=cmd_refresh_expected)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (LLMError, ExecutionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
