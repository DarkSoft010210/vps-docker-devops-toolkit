"""Disk checks and verified online SQLite snapshots. No external monitoring or database writes."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from .snapshots import Manifest, Rejected, manifest_path


@dataclass(frozen=True, slots=True)
class HealthReport:
    disk_used_pct: float
    disk_free_gb: float
    healthy: bool
    warnings: tuple[str, ...]


def check_disk_health(path: Path = Path("."), *, max_used_pct: float = 85.0) -> HealthReport:
    if not 0 < max_used_pct <= 100:
        raise ValueError("Disk usage threshold must be in (0, 100]")
    usage = shutil.disk_usage(path)
    ratio = usage.used / max(1, usage.total) * 100
    used_pct = round(ratio, 1)
    free_gb = round(usage.free / (1024**3), 2)
    warns = (f"Disk usage reached {max_used_pct}%",) if ratio >= max_used_pct else ()
    return HealthReport(disk_used_pct=used_pct, disk_free_gb=free_gb, healthy=not warns, warnings=warns)


def _rotate(directory: Path, active: Path, manifest: Manifest, keep: int) -> None:
    stem = active.name.rsplit("_", 4)[0]
    pattern = re.compile(re.escape(stem) + r"_\d{8}_\d{6}_\d{6}_[a-f0-9]{12}\.db")
    older = []
    for path in directory.iterdir():
        if path.name >= active.name or not pattern.fullmatch(path.name):
            continue
        meta = manifest_path(path)
        if path.is_symlink() or meta.is_symlink() or not (path.is_file() and meta.is_file()):
            continue
        try:
            previous = Manifest.load(meta)
            if previous.source_id != manifest.source_id or previous.filename != path.name:
                continue
            previous.verify(path)
        except (OSError, Rejected):
            # Leave incomplete, unrecognized or damaged files for manual review.
            continue
        older.append(path)
    for old in sorted(older, reverse=True)[keep - 1 :]:
        old.unlink(missing_ok=True)
        manifest_path(old).unlink(missing_ok=True)


def backup_sqlite_db(src_db: Path, backup_dir: Path, *, keep_last: int | None = 7) -> Path:
    """Snapshot committed rows from a live source. Set keep_last=None to retain every capture."""
    if keep_last is not None and (type(keep_last) is not int or keep_last < 1):
        raise ValueError("keep_last must be a positive integer or None")
    source = src_db.resolve(strict=True)
    if not source.is_file() or source.stat().st_size == 0:
        raise Rejected("sqlite", "No SQLite data")
    source_id = hashlib.sha256(os.fsencode(os.path.normcase(str(source)))).hexdigest()
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    target = backup_dir / f"{source.stem}_{stamp}_{uuid4().hex[:12]}.db"
    deadline = time.monotonic() + 60

    def limit_time(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("Snapshot exceeded 60 seconds")

    with TemporaryDirectory(dir=backup_dir, prefix=".snapshot-") as directory:
        candidate = Path(directory) / target.name
        candidate.touch(mode=0o600, exist_ok=False)
        # A live source must see its WAL. Do not set immutable=1 on this connection.
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(candidate)) as dest:
                src.backup(dest, pages=256, progress=limit_time, sleep=0.05)
                dest.execute("PRAGMA journal_mode=DELETE").fetchone()
        info = Manifest.create(candidate, source_id)
        metadata = manifest_path(candidate)
        metadata.touch(mode=0o600, exist_ok=False)
        metadata.write_text(info.dump(), encoding="utf-8")
        os.link(candidate, target)
        try:
            os.link(metadata, manifest_path(target))
        except OSError:
            target.unlink(missing_ok=True)
            raise
    if keep_last is not None:
        _rotate(backup_dir, target, info, keep_last)
    return target
