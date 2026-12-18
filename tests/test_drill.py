from contextlib import closing
import json
import sqlite3
import sys

import pytest

from src import drill, snapshot_cli
from src.snapshots import manifest_path


def test_drill_reconciles_every_order_and_rejects_truncation():
    result = drill.run_drill()
    first, second, last = result["runs"]
    assert last["bytes"] == last["expected"] // 2
    assert [r["failure"] for r in result["runs"]] == [None, None, "size"]
    assert [len(r["orders"]) for r in result["runs"]] == [4, 6, 0]
    assert [r["count"] for r in result["runs"]] == [4, 6, 7]
    assert first["orders"][1]["status"] == "paid"
    assert second["orders"][1]["status"] == "cancelled"
    assert second["orders"][2]["status"] == "paid"
    assert [r["id"] for r in result["reference"] if r not in second["orders"]] == ["A-1043", "A-1047"]
    assert sum(r["rub"] for r in second["orders"] if r["status"] != "cancelled") == 22_800


def test_drill_refuses_overwrite(monkeypatch, tmp_path):
    output = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["drill", "--json", str(output)])
    drill.main()
    before = output.read_bytes()
    with pytest.raises(SystemExit) as exit_code:
        drill.main()
    assert exit_code.value.code == 1
    assert before == output.read_bytes()


def test_cli_capture_verify_and_restore(tmp_path, monkeypatch, capsys):
    db = tmp_path / "source.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript("CREATE TABLE x(id); INSERT INTO x VALUES (7);")

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["cmd", *map(str, args)])
        snapshot_cli.main()
        return capsys.readouterr().out.strip()

    dest = tmp_path / "backup"
    assert run("capture", db, dest)
    snapshot = next(dest.glob("*.db"))
    assert manifest_path(snapshot).is_file()
    assert json.loads(run("verify", snapshot))["counts"] == {"x": 1}
    new = tmp_path / "new.db"
    assert run("restore", snapshot, new) == str(new)
    with closing(sqlite3.connect(new)) as conn:
        assert conn.execute("SELECT * FROM x").fetchall() == [(7,)]
    with pytest.raises(SystemExit) as failed:
        run("restore", snapshot, db)
    assert failed.value.code == 1
