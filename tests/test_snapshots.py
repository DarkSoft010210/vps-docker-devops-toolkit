from contextlib import closing
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import sqlite3

import pytest

from src.health_monitor import backup_sqlite_db, check_disk_health
from src.snapshots import Manifest, Rejected, digest, manifest_path, restore_local, restore_stream


def populate(path: Path):
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE "line ""items" (id INTEGER PRIMARY KEY)')
        db.executemany('INSERT INTO "line ""items" VALUES (?)', [(1,), (2,)])
        db.commit()


@pytest.fixture
def snapshot(tmp_path):
    source = tmp_path / "source #1.db"
    populate(source)
    return backup_sqlite_db(source, tmp_path / "backups")


def test_wal_keeps_committed_rows_and_excludes_other_transactions(tmp_path):
    source = tmp_path / "live.db"
    with closing(sqlite3.connect(source)) as live:
        assert live.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        live.execute("PRAGMA wal_autocheckpoint=0")
        live.execute("CREATE TABLE orders (id PRIMARY KEY)")
        live.execute("INSERT INTO orders VALUES (1)")
        live.commit()
        live.execute("INSERT INTO orders VALUES (2)")
        assert source.with_name("live.db-wal").stat().st_size
        snap = backup_sqlite_db(source, tmp_path / "backups")
        restored = restore_local(snap, tmp_path / "restore" / "orders.db")
        with closing(sqlite3.connect(restored)) as copy:
            assert copy.execute("SELECT id FROM orders").fetchall() == [(1,)]
        assert live.execute("SELECT id FROM orders ORDER BY id").fetchall() == [(1,), (2,)]
        live.rollback()


@pytest.mark.parametrize("keep", [0, -1, 0.5, True])
def test_bad_limit_rejected_before_touching_disk(tmp_path, keep):
    with pytest.raises(ValueError, match="keep_last"):
        backup_sqlite_db(tmp_path / "missing.db", tmp_path / "dest", keep_last=keep)
    assert not list(tmp_path.iterdir())


def test_missing_source_cannot_be_silently_created(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_sqlite_db(tmp_path / "missing", tmp_path / "dest")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("content", [b"", b"not a database"])
def test_corrupt_source_leaves_old_snapshot_intact(snapshot, content):
    path = snapshot.parent.parent / "source #1.db"
    path.write_bytes(content)
    with pytest.raises((Rejected, sqlite3.Error)):
        backup_sqlite_db(path, snapshot.parent, keep_last=1)
    assert set(snapshot.parent.iterdir()) == {snapshot, manifest_path(snapshot)}


def test_manifests_track_named_tables_and_hashes(snapshot):
    meta = Manifest.load(manifest_path(snapshot))
    assert meta.filename == snapshot.name
    assert meta.counts == {'line "items': 2}
    assert meta.sha256 == digest(snapshot)
    assert meta.size == snapshot.stat().st_size
    meta.verify(snapshot)


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal"])
def test_restore_never_replaces_files_or_sidecars(snapshot, suffix):
    target = snapshot.parent / "existing.db"
    prior = target.with_name(target.name + suffix)
    prior.write_bytes(b"untouched")
    with pytest.raises(FileExistsError):
        restore_local(snapshot, target)
    assert prior.read_bytes() == b"untouched"


@pytest.mark.parametrize("failure", ["size", "hash", "rows", "manifest"])
def test_failed_validation_never_publishes(snapshot, failure):
    side = manifest_path(snapshot)
    meta = Manifest.load(side)
    if failure == "size":
        snapshot.write_bytes(snapshot.read_bytes()[:-30])
    elif failure == "hash":
        data = bytearray(snapshot.read_bytes())
        data[-1] ^= 1
        snapshot.write_bytes(data)
    elif failure == "rows":
        side.write_text(replace(meta, counts={"orders": 999}).dump(), encoding="utf-8")
    else:
        side.write_text("{}", encoding="utf-8")
    output = snapshot.parent / "new.db"
    with pytest.raises(Rejected) as error:
        restore_local(snapshot, output)
    assert error.value.step == failure
    assert not output.exists()
    assert set(snapshot.parent.iterdir()) == {snapshot, side}


def test_rejects_longer_stream(snapshot):
    meta = Manifest.load(manifest_path(snapshot))
    with pytest.raises(Rejected, match="exceeds"):
        restore_stream(BytesIO(snapshot.read_bytes() + b"x"), meta, snapshot.parent / "new.db")


def test_dangling_foreign_key_stops_snapshot(tmp_path):
    path = tmp_path / "orders.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.executescript(
            "CREATE TABLE orders(id INTEGER PRIMARY KEY);"
            "CREATE TABLE lines(order_id INTEGER REFERENCES orders(id));"
            "INSERT INTO lines VALUES (42);"
        )
    with pytest.raises(Rejected, match="Foreign key"):
        backup_sqlite_db(path, tmp_path / "new")
    assert not list((tmp_path / "new").iterdir())


def test_rotation_skips_unmanaged_damaged_and_other_sources(snapshot):
    directory = snapshot.parent
    source = directory.parent / "source #1.db"
    unrelated = directory / "source #1_notes.db"
    unrelated.write_bytes(b"mine")
    other = directory.parent / "elsewhere" / source.name
    other.parent.mkdir()
    populate(other)
    foreign = backup_sqlite_db(other, directory, keep_last=1)
    damaged = backup_sqlite_db(source, directory, keep_last=None)
    damaged.write_bytes(b"partial")
    new = backup_sqlite_db(source, directory, keep_last=1)
    assert not snapshot.exists() and not manifest_path(snapshot).exists()
    assert unrelated.read_bytes() == b"mine"
    for path in (foreign, damaged, new):
        assert path.is_file() and manifest_path(path).is_file()


def test_disk_threshold_uses_unrounded_fraction(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(
        "src.health_monitor.shutil.disk_usage", lambda path: SimpleNamespace(used=8499, total=10000, free=1501)
    )
    assert check_disk_health(tmp_path).healthy
    assert not check_disk_health(tmp_path, max_used_pct=84.99).healthy
    with pytest.raises(ValueError, match="threshold"):
        check_disk_health(tmp_path, max_used_pct=0)
