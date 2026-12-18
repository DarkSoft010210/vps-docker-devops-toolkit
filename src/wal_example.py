"""Show why a valid SQLite file can still be missing committed orders. Uses only synthetic data."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .health_monitor import backup_sqlite_db
from .snapshots import inspect_db, restore_local


def orders(db: sqlite3.Connection) -> list[str]:
    return [row[0] for row in db.execute("SELECT id FROM orders ORDER BY id")]


def inspect_copy(path: Path) -> dict:
    counts = inspect_db(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        return {"integrity": "ok", "count": counts["orders"], "orders": orders(db)}


def run_example() -> dict:
    # Intentionally accepts no path. Never try the incomplete file copy on user data.
    with TemporaryDirectory() as work:
        root = Path(work).resolve()
        source = root / "orders.db"
        with closing(sqlite3.connect(source)) as live:
            if live.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise RuntimeError("The test directory must support WAL")
            live.execute("PRAGMA wal_autocheckpoint=0")
            live.execute("CREATE TABLE orders (id TEXT PRIMARY KEY)")
            with live:
                live.execute("INSERT INTO orders VALUES ('A-01')")
            if live.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise RuntimeError("Could not checkpoint the baseline")

            with live:
                live.execute("INSERT INTO orders VALUES ('A-02')")
            if not (root / "orders.db-wal").stat().st_size:
                raise RuntimeError("Expected the second commit in the WAL")

            # Only for the negative control. No process can write to this file during copy.
            single_file = root / "without-wal.db"
            shutil.copyfile(source, single_file)
            stale = inspect_copy(single_file)

            # The live connection sees its pending third order. The snapshot must not include it.
            live.execute("INSERT INTO orders VALUES ('A-03')")
            pending = orders(live)
            snapshot = backup_sqlite_db(source, root / "copies", keep_last=None)
            restored = restore_local(snapshot, root / "restored.db")
            consistent = inspect_copy(restored)
            live.rollback()
            committed = orders(live)

        if stale["orders"] != ["A-01"] or consistent["orders"] != committed or committed != ["A-01", "A-02"]:
            raise RuntimeError("The sample failed to reproduce the expected transaction boundaries")
        return {"committed": committed, "writer_view": pending, "file_only": stale, "restored_snapshot": consistent}


if __name__ == "__main__":
    print(json.dumps(run_example(), indent=2))
