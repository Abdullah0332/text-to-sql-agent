import json

from text2sql.cli import main

from .conftest import CASES_PATH


def test_build_db_then_schema(tmp_path, capsys):
    db = tmp_path / "shop.db"
    assert main(["build-db", "--db", str(db)]) == 0
    assert db.exists()

    assert main(["schema", "--db", str(db), "--sample-rows", "0"]) == 0
    assert "TABLE order_items" in capsys.readouterr().out


def test_eval_replay_writes_a_report(db_path, tmp_path, capsys):
    out = tmp_path / "reports" / "replay.json"
    code = main(["eval", "--db", str(db_path), "--cases", str(CASES_PATH), "--out", str(out)])

    assert code == 0
    printed = capsys.readouterr().out
    assert "harness self-check" in printed
    assert "28/28" in printed
    report = json.loads(out.read_text())
    assert report["llm"] == "replay"
    assert report["execution_accuracy"] == 1.0
    assert len(report["cases"]) == 28


def test_missing_database_gives_exit_code_2(tmp_path, capsys):
    assert main(["schema", "--db", str(tmp_path / "missing.db")]) == 2
    assert "cannot open database" in capsys.readouterr().err
