from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from src.health_monitor import backup_sqlite_db
from src.snapshots import Manifest, digest, manifest_path, restore_local


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "test database.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE example (id INTEGER PRIMARY KEY, label TEXT)")
        db.executemany("INSERT INTO example(label) VALUES (?)", ((str(i),) for i in range(1000)))
        db.commit()
    return path


def test_only_one_of_eight_restore_attempts_publishes(database, tmp_path):
    snapshot = backup_sqlite_db(database, tmp_path / "backups")
    target = tmp_path / "restored.db"

    def recover(_):
        try:
            restore_local(snapshot, target)
            return True
        except FileExistsError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(recover, range(8)))
    assert results.count(True) == 1
    assert digest(target) == digest(snapshot)
    assert not list(tmp_path.glob(".restore-*"))


def test_six_simultaneous_snapshots_stay_distinct(database, tmp_path):
    folder = tmp_path / "copies"
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: backup_sqlite_db(database, folder, keep_last=None), range(6)))
    assert len(set(results)) == 6 and len(list(folder.iterdir())) == 12
    for target in results:
        manifest = Manifest.load(manifest_path(target))
        manifest.verify(target)
        assert manifest.counts == {"example": 1000}


def test_incomplete_manifest_publication_never_rotates_existing_copy(database, monkeypatch, tmp_path):
    import os

    folder = tmp_path / "copies"
    prior = backup_sqlite_db(database, folder)
    original_link = os.link

    def stop(source, dest):
        if Path(dest).suffix == ".json":
            raise OSError("metadata write failed")
        return original_link(source, dest)

    monkeypatch.setattr("src.health_monitor.os.link", stop)
    with pytest.raises(OSError, match="metadata write failed"):
        backup_sqlite_db(database, folder, keep_last=1)
    assert set(folder.iterdir()) == {prior, manifest_path(prior)}
    Manifest.load(manifest_path(prior)).verify(prior)
