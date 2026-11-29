from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.health_monitor import backup_sqlite_db, check_disk_health


def test_disk_health_and_sqlite_backup_rotation(tmp_path: Path) -> None:
    rep = check_disk_health(tmp_path, max_used_pct=99.9)
    assert rep.healthy is True and rep.disk_free_gb >= 0.0

    src_db = tmp_path / "app.db"
    conn = sqlite3.connect(str(src_db))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO items (name) VALUES ('ok')")
        conn.commit()
    finally:
        conn.close()

    bdir = tmp_path / "backups"
    last_backup = None
    for _ in range(4):
        last_backup = backup_sqlite_db(src_db, bdir, keep_last=2)

    assert last_backup is not None and last_backup.exists()
    assert len(list(bdir.glob("app_*.db"))) == 2
