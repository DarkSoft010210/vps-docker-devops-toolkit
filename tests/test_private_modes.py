"""Exercise published file modes through the same CLI used by cron."""

import os
import sqlite3
import stat
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


@unittest.skipUnless(os.name == "posix", "POSIX permission bits")
class PrivateSnapshotFiles(unittest.TestCase):
    def test_only_owner_can_read_new_outputs(self):
        for mask in (0o000, 0o022, 0o077):
            with self.subTest(umask=oct(mask)), TemporaryDirectory() as temp:
                root = Path(temp)
                source = root / "orders.db"
                with closing(sqlite3.connect(source)) as db:
                    db.executescript("CREATE TABLE orders(id INTEGER); INSERT INTO orders VALUES(1);")
                original_mode = stat.S_IMODE(source.stat().st_mode)

                def cli(*args):
                    return subprocess.check_output(
                        [sys.executable, "-m", "src.snapshot_cli", *args],
                        cwd=Path(__file__).resolve().parents[1], text=True, umask=mask,
                    ).strip()

                snapshot = Path(cli("capture", source, root / "backups"))
                cli("verify", snapshot)
                restored = root / "restored.db"
                cli("restore", snapshot, restored)
                for path in (snapshot, snapshot.with_suffix(".db.json"), restored):
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, str(path))
                self.assertEqual(stat.S_IMODE(source.stat().st_mode), original_mode)
                with closing(sqlite3.connect(restored)) as db:
                    self.assertEqual(db.execute("SELECT id FROM orders").fetchall(), [(1,)])


if __name__ == "__main__":
    unittest.main()
