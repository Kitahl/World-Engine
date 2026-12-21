"""Application-private SQLite loading and WAL-reset safety policy.

No download, system-library replacement, or process-wide search-path changes.
The pinned Windows binary is loaded before CPython's sqlite module when possible.
Already-loaded or non-Windows SQLite is supported with rollback journaling when
its version predates the upstream WAL-reset fix.
"""
from __future__ import annotations

import hashlib
import platform
import sys
from pathlib import Path
from typing import Any

PINNED_VERSION = "3.53.4"
PINNED_DLL_SHA256 = "ab57d0437795ecc757cb693f32ea224173fa9856594d95cfa6b5033e645cd1ec"
_DLL_HANDLE: Any = None


def wal_reset_fixed(version: tuple[int, ...]) -> bool:
    """Upstream fixed branches, not a lexicographic version-string comparison."""
    major, minor, patch = tuple(version[:3])
    return ((major, minor, patch) >= (3, 51, 3)
            or (major, minor) == (3, 50) and patch >= 7
            or (major, minor) == (3, 44) and patch >= 6)


def preload_private_sqlite() -> bool:
    global _DLL_HANDLE
    if _DLL_HANDLE is not None:
        return True
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"} or sys.maxsize <= 2**32:
        return False
    # Never attempt to hot-swap a library already used by this process.
    if "sqlite3" in sys.modules or "_sqlite3" in sys.modules:
        return False
    binary = Path(__file__).resolve().parent / "vendor" / "sqlite" / "windows-x64" / "sqlite3.dll"
    if not binary.is_file():
        return False
    if hashlib.sha256(binary.read_bytes()).hexdigest() != PINNED_DLL_SHA256:
        raise RuntimeError("World Engine's private SQLite library failed its integrity check; re-extract the complete package.")
    import ctypes
    _DLL_HANDLE = ctypes.WinDLL(str(binary))
    import sqlite3
    if sqlite3.sqlite_version != PINNED_VERSION:
        raise RuntimeError("The private SQLite runtime could not be selected; restart World Engine in a fresh process.")
    return True


def configure_journal(db: Any) -> str:
    import sqlite3
    target = "wal" if wal_reset_fixed(sqlite3.sqlite_version_info) else "delete"
    current = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    if current != target:
        actual = str(db.execute(f"PRAGMA journal_mode={target}").fetchone()[0]).lower()
        if actual != target:
            raise RuntimeError(f"Could not select safe SQLite journal mode {target}; close other World Engine processes and retry.")
    # Rollback-journal FULL retains durability; WAL matches the existing policy.
    db.execute("PRAGMA synchronous=" + ("NORMAL" if target == "wal" else "FULL"))
    return target


def runtime_status() -> dict[str, Any]:
    import sqlite3
    fixed = wal_reset_fixed(sqlite3.sqlite_version_info)
    return {"sqlite_version": sqlite3.sqlite_version, "wal_reset_fixed": fixed,
            "journal_policy": "wal" if fixed else "delete",
            "private_runtime_loaded": _DLL_HANDLE is not None}
