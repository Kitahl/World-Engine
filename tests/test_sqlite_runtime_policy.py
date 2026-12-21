from __future__ import annotations

import json
import os
import platform
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.sqlite_runtime import configure_journal, runtime_status, wal_reset_fixed


@pytest.mark.parametrize("version,fixed", [
    ((3, 44, 5), False), ((3, 44, 6), True), ((3, 45, 0), False),
    ((3, 49, 9), False), ((3, 50, 4), False), ((3, 50, 7), True),
    ((3, 51, 0), False), ((3, 51, 2), False), ((3, 51, 3), True),
    ((3, 53, 4), True), ((3, 9, 0), False),
])
def test_upstream_fixed_version_branches(version, fixed):
    assert wal_reset_fixed(version) is fixed


def test_old_runtime_exits_persistent_wal_without_dropping_data(tmp_path, monkeypatch):
    with sqlite3.connect(tmp_path / "journal.db") as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE kept(id INTEGER PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO kept VALUES(1,'saved')")
        db.commit()
        monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 50, 4))
        assert configure_journal(db) == "delete"
        assert db.execute("SELECT value FROM kept").fetchone()[0] == "saved"
        assert db.execute("PRAGMA synchronous").fetchone()[0] == 2
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_engine_connections_follow_safe_policy(tmp_path):
    engine = WorldEngine(tmp_path / "engine.db")
    for factory in (engine._db, engine._write_db):
        with factory() as db:
            assert db.execute("PRAGMA journal_mode").fetchone()[0] == runtime_status()["journal_policy"]
            assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1


@pytest.mark.skipif(sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize <= 2**32, reason="private binary is Windows x64")
def test_fresh_process_loads_hash_pinned_private_runtime():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-c", "import world_engine; from world_engine.sqlite_runtime import runtime_status; import json; print(json.dumps(runtime_status()))"],
        cwd=root, env=dict(os.environ), capture_output=True, text=True, timeout=30, check=True,
    )
    report = json.loads(result.stdout)
    assert report["sqlite_version"] == "3.53.4"
    assert report["private_runtime_loaded"] is True
    assert report["wal_reset_fixed"] is True
