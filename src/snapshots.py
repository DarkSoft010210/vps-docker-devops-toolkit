"""Read-only validation and no-overwrite restore for standalone SQLite snapshots."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO


class Rejected(ValueError):
    def __init__(self, step: str, message: str):
        self.step = step
        super().__init__(message)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_db(path: Path) -> dict[str, int]:
    """Only call on a standalone file that is no longer being written."""
    if not path.is_file() or path.stat().st_size == 0:
        raise Rejected("sqlite", "No SQLite data")
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise Rejected("sqlite", "SQLite integrity check failed")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise Rejected("sqlite", "Foreign key check failed")
            tables = db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*' ORDER BY name"
            ).fetchall()
            if not tables:
                raise Rejected("sqlite", "No application tables")
            counts = {}
            for (name,) in tables:
                safe = name.replace('"', '""')
                counts[name] = db.execute(f'SELECT count(*) FROM "{safe}"').fetchone()[0]
            return counts
    except sqlite3.Error as error:
        raise Rejected("sqlite", f"Cannot read SQLite snapshot. {error}") from error


def manifest_path(snapshot: Path) -> Path:
    return snapshot.with_suffix(snapshot.suffix + ".json")


@dataclass(frozen=True)
class Manifest:
    filename: str
    source_id: str
    size: int
    sha256: str
    counts: dict[str, int]
    format: str = "sqlite-snapshot-v1"

    @classmethod
    def create(cls, path: Path, source_id: str) -> Manifest:
        return cls(path.name, source_id, path.stat().st_size, digest(path), inspect_db(path))

    def dump(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2, sort_keys=True) + "\n"

    @classmethod
    def load(cls, path: Path) -> Manifest:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            entry = cls(**raw)
            if set(raw) != set(asdict(entry)) or entry.format != cls.format:
                raise ValueError
            if type(entry.size) is not int or entry.size < 1:
                raise ValueError
            if not all(re.fullmatch("[0-9a-f]{64}", s) for s in (entry.sha256, entry.source_id)):
                raise ValueError
            if (
                not isinstance(entry.filename, str)
                or not entry.filename
                or "/" in entry.filename
                or "\\" in entry.filename
            ):
                raise ValueError
            if not isinstance(entry.counts, dict) or not entry.counts:
                raise ValueError
            if any(type(n) is not int or n < 0 for n in entry.counts.values()):
                raise ValueError
            return entry
        except (ValueError, TypeError) as error:
            raise Rejected("manifest", "Invalid snapshot manifest") from error

    def verify(self, path: Path) -> None:
        if path.stat().st_size != self.size:
            raise Rejected("size", "Snapshot length differs from manifest")
        if digest(path) != self.sha256:
            raise Rejected("hash", "SHA-256 mismatch")
        if inspect_db(path) != self.counts:
            raise Rejected("rows", "Restored table counts differ from manifest")


def require_new(out: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        if os.path.lexists(str(out) + suffix):
            raise FileExistsError(f"Choose a new SQLite destination without sidecar files. {out}")


def restore_stream(stream: BinaryIO, manifest: Manifest, out: Path) -> Path:
    """Verify a temporary copy and then link it into place without replacing an existing file."""
    require_new(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".restore-") as directory:
        candidate = Path(directory) / "copy.db"
        total = 0
        candidate.touch(mode=0o600, exist_ok=False)
        with candidate.open("wb") as file:
            while chunk := stream.read(1024 * 1024):
                total += len(chunk)
                if total > manifest.size:
                    raise Rejected("size", "Response exceeds expected size")
                file.write(chunk)
            file.flush()
            os.fsync(file.fileno())
        manifest.verify(candidate)
        require_new(out)
        os.link(candidate, out)
    return out


def restore_local(snapshot: Path, out: Path) -> Path:
    manifest = Manifest.load(manifest_path(snapshot))
    if manifest.filename != snapshot.name:
        raise Rejected("manifest", "Manifest belongs to another file")
    with snapshot.open("rb") as stream:
        return restore_stream(stream, manifest, out)
