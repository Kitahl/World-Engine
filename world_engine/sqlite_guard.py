from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any


_INTEGRITY_PRAGMAS = frozenset(
    {
        "foreign_keys",
        "defer_foreign_keys",
        "ignore_check_constraints",
        "schema_version",
        "writable_schema",
    }
)


class AuditedCursor(sqlite3.Cursor):
    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        connection = self.connection
        before = connection.in_transaction
        try:
            return super().execute(sql, parameters)
        finally:
            if before != connection.in_transaction and isinstance(connection, AuditedConnection):
                connection._audit_proofs.clear()

    def executemany(self, sql: str, seq_of_parameters: Any, /) -> sqlite3.Cursor:
        connection = self.connection
        before = connection.in_transaction
        try:
            return super().executemany(sql, seq_of_parameters)
        finally:
            if before != connection.in_transaction and isinstance(connection, AuditedConnection):
                connection._audit_proofs.clear()

    def executescript(self, sql_script: str, /) -> sqlite3.Cursor:
        connection = self.connection
        if isinstance(connection, AuditedConnection):
            connection._audit_proofs.clear()
        try:
            return super().executescript(sql_script)
        finally:
            if isinstance(connection, AuditedConnection):
                connection._audit_proofs.clear()


class AuditedConnection(sqlite3.Connection):
    """Connection-local proof cache for one engine-owned write transaction."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._audit_guarded = False
        self._audit_internal_authorizer_change = False
        self._audit_proofs: dict[str, tuple[int, int]] = {}

    def _audit_authorizer(
        self,
        action: int,
        arg1: str | None,
        arg2: str | None,
        _database: str | None,
        _trigger: str | None,
    ) -> int:
        pragma = str(arg1 or "").lower()
        if (
            self._audit_guarded
            and action == sqlite3.SQLITE_TRANSACTION
            and pragma in {"begin", "commit", "rollback"}
        ):
            self._audit_proofs.clear()
        if (
            self._audit_guarded
            and action == sqlite3.SQLITE_PRAGMA
            and pragma in _INTEGRITY_PRAGMAS
            and arg2 is not None
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def set_authorizer(self, authorizer_callback: Any, /) -> None:
        if self._audit_guarded and not self._audit_internal_authorizer_change:
            raise sqlite3.DatabaseError(
                "cannot replace the authorizer during a protected transaction"
            )
        super().set_authorizer(authorizer_callback)

    def _set_guard_authorizer(self, callback: Any) -> None:
        self._audit_internal_authorizer_change = True
        try:
            super().set_authorizer(callback)
        finally:
            self._audit_internal_authorizer_change = False

    def cursor(self, factory: Any = AuditedCursor) -> sqlite3.Cursor:
        cursor = super().cursor(factory)
        if self._audit_guarded and not isinstance(cursor, AuditedCursor):
            cursor.close()
            raise sqlite3.DatabaseError(
                "protected transactions require AuditedCursor"
            )
        return cursor

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql: str, seq_of_parameters: Any, /) -> sqlite3.Cursor:
        return self.cursor().executemany(sql, seq_of_parameters)

    def executescript(self, sql_script: str, /) -> sqlite3.Cursor:
        return self.cursor().executescript(sql_script)

    def commit(self) -> None:
        self._audit_proofs.clear()
        super().commit()

    def rollback(self) -> None:
        self._audit_proofs.clear()
        super().rollback()

    def close(self) -> None:
        if self._audit_guarded:
            self._audit_guarded = False
            self._audit_proofs.clear()
            self._set_guard_authorizer(None)
        super().close()


def _pragma_flag(db: sqlite3.Connection, name: str) -> int:
    row = db.execute(f"PRAGMA {name}").fetchone()
    if row is None:
        raise RuntimeError(f"SQLite does not expose PRAGMA {name}")
    return int(row[0])


def _schema_token(db: sqlite3.Connection) -> tuple[int, int]:
    return (
        _pragma_flag(db, "main.schema_version"),
        _pragma_flag(db, "temp.schema_version"),
    )


def begin_protected_transaction(db: sqlite3.Connection) -> None:
    """Protect one already-open serialized transaction and clear old proofs."""

    if not isinstance(db, AuditedConnection):
        raise TypeError("protected transactions require AuditedConnection")
    if not db.in_transaction:
        raise RuntimeError("protected transaction must begin after BEGIN IMMEDIATE")
    if db._audit_guarded:
        raise RuntimeError("connection already has a protected transaction")
    if _pragma_flag(db, "foreign_keys") != 1:
        raise RuntimeError("protected transaction requires foreign_keys=ON")
    if _pragma_flag(db, "defer_foreign_keys") != 0:
        raise RuntimeError("protected transaction requires defer_foreign_keys=OFF")
    if _pragma_flag(db, "ignore_check_constraints") != 0:
        raise RuntimeError("protected transaction requires CHECK enforcement")
    db._audit_proofs.clear()
    db._audit_guarded = True
    try:
        db._set_guard_authorizer(db._audit_authorizer)
    except Exception:
        db._audit_guarded = False
        db._audit_proofs.clear()
        raise


def end_protected_transaction(db: sqlite3.Connection) -> None:
    """Remove the transaction guard and invalidate every cached proof."""

    if not isinstance(db, AuditedConnection):
        raise TypeError("protected transactions require AuditedConnection")
    db._audit_guarded = False
    db._audit_proofs.clear()
    db._set_guard_authorizer(None)


def verify_guarded_schema_once(
    db: sqlite3.Connection,
    proof_key: str,
    verifier: Callable[[sqlite3.Connection], None],
) -> None:
    """Run a full proof once per schema version in one protected transaction.

    Raw connections, engine read connections, and connections outside an active
    transaction retain the original full verification behavior.
    """

    if (
        not isinstance(db, AuditedConnection)
        or not db._audit_guarded
        or not db.in_transaction
    ):
        verifier(db)
        return
    schema_token = _schema_token(db)
    if db._audit_proofs.get(proof_key) == schema_token:
        return
    verifier(db)
    verified_token = _schema_token(db)
    if verified_token != schema_token:
        raise RuntimeError("schema changed during verification")
    db._audit_proofs[proof_key] = verified_token


__all__ = [
    "AuditedConnection",
    "AuditedCursor",
    "begin_protected_transaction",
    "end_protected_transaction",
    "verify_guarded_schema_once",
]
