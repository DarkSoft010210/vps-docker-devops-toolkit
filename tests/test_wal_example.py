import json
from pathlib import Path
import subprocess
import sys

from src.wal_example import run_example


def test_structurally_valid_copy_can_omit_a_confirmed_order():
    result = run_example()
    assert result["file_only"] == {"integrity": "ok", "count": 1, "orders": ["A-01"]}
    assert result["restored_snapshot"] == {"integrity": "ok", "count": 2, "orders": ["A-01", "A-02"]}
    assert result["writer_view"] == ["A-01", "A-02", "A-03"]
    assert result["restored_snapshot"]["orders"] == result["committed"]


def test_example_runs_with_only_the_standard_library_and_has_no_arguments():
    repo = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-S", "-m", "src.wal_example"]
    report = json.loads(subprocess.check_output(command, cwd=repo, timeout=30))
    assert report["file_only"]["orders"] != report["committed"]
    assert report["restored_snapshot"]["orders"] == report["committed"]
