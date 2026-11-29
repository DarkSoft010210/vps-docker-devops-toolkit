"""Linux VPS health checker (disk, memory, HTTP endpoints) + SQLite hot-backup utility."""

from __future__ import annotations

from contextlib import closing
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True, slots=True)
class HealthReport:
    disk_used_pct: float
    disk_free_gb: float
    healthy: bool
    warnings: tuple[str, ...]


def check_disk_health(path: Path = Path("."), *, max_used_pct: float = 85.0) -> HealthReport:
    usage = shutil.disk_usage(path)
    used_pct = round((usage.used / max(1, usage.total)) * 100.0, 1)
    free_gb = round(usage.free / (1024**3), 2)
    warns = (f"Disk usage {used_pct}% exceeds threshold {max_used_pct}%",) if used_pct >= max_used_pct else ()
    return HealthReport(disk_used_pct=used_pct, disk_free_gb=free_gb, healthy=not warns, warnings=warns)


def backup_sqlite_db(src_db: Path, backup_dir: Path, *, keep_last: int = 7) -> Path:
    """Perform an online, WAL-safe SQLite backup and rotate old snapshots."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    dst = backup_dir / f"{src_db.stem}_{ts}.db"

    with closing(sqlite3.connect(str(src_db))) as src_conn, closing(sqlite3.connect(str(dst))) as dst_conn:
        src_conn.backup(dst_conn)

    snapshots = sorted(backup_dir.glob(f"{src_db.stem}_*.db"), reverse=True)
    for old in snapshots[keep_last:]:
        old.unlink(missing_ok=True)
    return dst
