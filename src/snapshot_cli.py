"""Local-only command line interface. No remote storage credentials required."""

import argparse
import sqlite3
from pathlib import Path

from .health_monitor import backup_sqlite_db, check_disk_health
from .snapshots import Manifest, manifest_path, restore_local


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    capture = sub.add_parser("capture", help="Create a verified SQLite snapshot plus a separate JSON manifest")
    capture.add_argument("database", type=Path)
    capture.add_argument("directory", type=Path)
    capture.add_argument("--keep", type=int, help="Rotate verified sets for this source only. Default keeps every set.")
    verify = sub.add_parser("verify", help="Compare size, digest, SQLite integrity and table counts")
    verify.add_argument("snapshot", type=Path)
    restore = sub.add_parser("restore", help="Restore into a new local file")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("destination", type=Path)
    disk = sub.add_parser("disk", help="Report disk space in the given directory")
    disk.add_argument("directory", type=Path)
    disk.add_argument("--limit", type=float, default=85)
    args = parser.parse_args()
    try:
        if args.action == "capture":
            print(backup_sqlite_db(args.database, args.directory, keep_last=args.keep))
        elif args.action == "verify":
            info = Manifest.load(manifest_path(args.snapshot))
            if info.filename != args.snapshot.name:
                raise ValueError("Manifest belongs to another file")
            info.verify(args.snapshot)
            print(info.dump(), end="")
        elif args.action == "restore":
            print(restore_local(args.snapshot, args.destination))
        else:
            report = check_disk_health(args.directory, max_used_pct=args.limit)
            print(f"{report.disk_used_pct}% used, {report.disk_free_gb} GiB free")
            if not report.healthy:
                parser.exit(2, report.warnings[0] + "\n")
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Operation failed. {error}\n")


if __name__ == "__main__":
    main()
