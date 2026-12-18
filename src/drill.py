"""Reproduce the recovery exercise with fictional orders in a temporary directory."""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .health_monitor import backup_sqlite_db
from .snapshots import Manifest, Rejected, manifest_path, restore_local

# Times are part of the exercise, not deployment telemetry.
BATCHES = [
    ("08:40", [("A-1041", 1450), ("A-1042", 2750), ("A-1043", 8800), ("A-1044", 2650)]),
    ("09:05", [("A-1045", 4100), ("A-1046", 5800)]),
    ("09:20", [("A-1047", 3200)]),
]


def read_orders(db: sqlite3.Connection) -> list:
    return [
        {"id": reference, "status": state, "rub": rub}
        for reference, state, rub in db.execute("SELECT id, state, rub FROM orders ORDER BY id")
    ]


def restore_trial(path: Path, label: str, expected: list) -> dict:
    info = Manifest.load(manifest_path(path))
    target = path.parent / f"restore-{label.replace(':', '')}.db"
    result = {
        "time": label,
        "expected": info.size,
        "bytes": path.stat().st_size,
        "sha256": info.sha256,
        "count": info.counts["orders"],
    }
    try:
        restore_local(path, target)
    except Rejected as error:
        if target.exists():
            raise RuntimeError("Incomplete restore published") from error
        return {**result, "failure": error.step, "orders": []}
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
        orders = read_orders(db)
    if orders != expected:
        raise RuntimeError("Restored business rows do not match the capture")
    return {**result, "failure": None, "orders": orders}


def run_drill() -> dict:
    with TemporaryDirectory() as work:
        root = Path(work).resolve()
        source = root / "orders.db"
        copies = root / "copies"
        results = []
        with closing(sqlite3.connect(source)) as live:
            live.execute("PRAGMA journal_mode=WAL")
            live.execute("PRAGMA wal_autocheckpoint=0")
            live.execute("CREATE TABLE orders (id TEXT PRIMARY KEY, state TEXT NOT NULL, rub INTEGER NOT NULL)")
            for label, batch in BATCHES:
                with live:
                    if label == "09:05":
                        live.execute("UPDATE orders SET state='cancelled' WHERE id='A-1042'")
                    if label == "09:20":
                        live.execute("UPDATE orders SET state='shipped' WHERE id='A-1043'")
                    live.executemany("INSERT INTO orders VALUES (?, 'paid', ?)", batch)
                expected = read_orders(live)
                snapshot = backup_sqlite_db(source, copies, keep_last=None)
                if label == "09:20":
                    # Simulate an interrupted transfer on a separate copy. Never touch the live source or original.
                    download = root / "incomplete"
                    download.mkdir()
                    partial = download / snapshot.name
                    partial.write_bytes(snapshot.read_bytes()[: snapshot.stat().st_size // 2])
                    manifest_path(partial).write_bytes(manifest_path(snapshot).read_bytes())
                    snapshot = partial
                results.append(restore_trial(snapshot, label, expected))
                if read_orders(live) != expected:
                    raise RuntimeError("Exercise modified the live orders")
            if [r["failure"] for r in results] != [None, None, "size"]:
                raise RuntimeError("Unexpected restore outcomes")
            return {"exercise": "sqlite-orders-v1", "reference": read_orders(live), "runs": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="Write the exercise report to a new file")
    args = parser.parse_args()
    report = run_drill()
    if args.json:
        try:
            with args.json.open("x", encoding="utf-8") as file:
                json.dump(report, file, ensure_ascii=False, indent=2)
                file.write("\n")
        except OSError as error:
            parser.exit(1, f"Report was not written. {error}\n")
    for run in report["runs"]:
        outcome = f"rejected ({run['failure']})" if run["failure"] else f"{len(run['orders'])} orders restored"
        print(f"{run['time']}  {run['bytes']}/{run['expected']} bytes  {outcome}")


if __name__ == "__main__":
    main()
