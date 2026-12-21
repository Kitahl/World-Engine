from __future__ import annotations

import sqlite3

import pytest

from world_engine import WorldEngine
from world_engine import mechanisms
from world_engine.mechanisms import MechanismKernel, verify_mechanism_schema_db
from world_engine.sqlite_guard import (
    AuditedConnection,
    AuditedCursor,
    begin_protected_transaction,
    end_protected_transaction,
    verify_guarded_schema_once,
)


def _world(tmp_path, name: str = "audit.sqlite3") -> tuple[WorldEngine, MechanismKernel]:
    engine = WorldEngine(tmp_path / name)
    engine.ensure_campaign("c", "Audit budget", "1492-01-01T00:00:00+00:00")
    kernel = MechanismKernel(engine)
    kernel.save_operator("c", {"id": "noop"})
    return engine, kernel


def _count_full_audits(monkeypatch):
    real = mechanisms.verify_mechanism_schema_db
    calls: list[int] = []

    def counted(db):
        calls.append(id(db))
        return real(db)

    monkeypatch.setattr(mechanisms, "verify_mechanism_schema_db", counted)
    return calls


def test_agency_event_cursor_query_uses_campaign_id_range_without_temp_sort(
    tmp_path,
) -> None:
    engine, _kernel = _world(tmp_path)
    with engine._db() as db:
        plan = db.execute(
            """EXPLAIN QUERY PLAN
               SELECT * FROM events
               WHERE campaign_id=? AND id>? AND id<=? AND world_time<=?
               ORDER BY id LIMIT ?""",
            ("c", 0, 1000, "1492-01-02T00:00:00+00:00", 100),
        ).fetchall()

    details = [str(row[3]) for row in plan]
    assert any("idx_events_campaign_id" in detail for detail in details), details
    assert not any("TEMP B-TREE" in detail.upper() for detail in details), details


def test_write_transaction_runs_one_full_audit_but_reads_and_raw_connections_do_not_cache(
    tmp_path, monkeypatch,
) -> None:
    engine, kernel = _world(tmp_path)
    calls = _count_full_audits(monkeypatch)

    with engine._write_db() as db:
        for _ in range(100):
            assert kernel._get_operator_db(db, "c", "noop")["id"] == "noop"
    assert len(calls) == 1

    with engine._db() as db:
        kernel._get_operator_db(db, "c", "noop")
        kernel._get_operator_db(db, "c", "noop")
    assert len(calls) == 3

    with sqlite3.connect(engine.db_path) as raw:
        raw.row_factory = sqlite3.Row
        kernel._get_operator_db(raw, "c", "noop")
        kernel._get_operator_db(raw, "c", "noop")
    assert len(calls) == 5


def test_main_and_temp_schema_changes_invalidate_proof_and_shadowing_fails_closed(
    tmp_path, monkeypatch,
) -> None:
    engine, kernel = _world(tmp_path)
    calls = _count_full_audits(monkeypatch)

    with pytest.raises(RuntimeError, match="mechanism schema verification failed"):
        with engine._write_db() as db:
            kernel._get_operator_db(db, "c", "noop")
            db.execute("CREATE TEMP TABLE harmless(value TEXT)")
            kernel._get_operator_db(db, "c", "noop")
            db.execute("CREATE TEMP TABLE mechanism_operators(value TEXT)")
            kernel._get_operator_db(db, "c", "noop")
    assert len(calls) == 3

    with pytest.raises(RuntimeError, match="mechanism schema verification failed"):
        with engine._write_db() as db:
            kernel._get_operator_db(db, "c", "noop")
            db.execute("DROP INDEX idx_mechanism_operators_source")
            kernel._get_operator_db(db, "c", "noop")
    assert len(calls) == 5

    with engine._db() as db:
        verify_mechanism_schema_db(db)


@pytest.mark.parametrize(
    "statement",
    [
        "PRAGMA foreign_keys=OFF",
        "PRAGMA defer_foreign_keys=ON",
        "PRAGMA ignore_check_constraints=ON",
        "PRAGMA schema_version=1",
        "PRAGMA writable_schema=ON",
    ],
)
def test_guard_denies_integrity_pragma_writes_even_when_statement_is_repeated(
    tmp_path, statement,
) -> None:
    engine, _kernel = _world(tmp_path, statement.split()[1].split("=")[0] + ".sqlite3")
    with engine._write_db() as db:
        for _ in range(2):
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                db.execute(statement)
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("PRAGMA defer_foreign_keys").fetchone()[0] == 0
        assert db.execute("PRAGMA ignore_check_constraints").fetchone()[0] == 0


def test_guard_cannot_be_removed_and_fk_and_check_enforcement_remain_live(tmp_path) -> None:
    engine, _kernel = _world(tmp_path)
    with engine._write_db() as db:
        with pytest.raises(sqlite3.DatabaseError, match="cannot replace"):
            db.set_authorizer(None)
        db.execute("CREATE TABLE audit_parent(id INTEGER PRIMARY KEY)")
        db.execute(
            "CREATE TABLE audit_child(parent_id INTEGER NOT NULL REFERENCES audit_parent(id))"
        )
        db.execute("CREATE TABLE audit_checked(value INTEGER CHECK(value >= 0))")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("INSERT INTO audit_child(parent_id) VALUES(1)")
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            db.execute("INSERT INTO audit_checked(value) VALUES(-1)")


def test_manual_transaction_end_restart_and_close_invalidate_connection_local_proofs(
    tmp_path,
) -> None:
    engine, _kernel = _world(tmp_path)
    db = sqlite3.connect(
        engine.db_path,
        timeout=30,
        isolation_level=None,
        factory=AuditedConnection,
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    audits: list[int] = []

    def verifier(connection):
        audits.append(id(connection))
        verify_mechanism_schema_db(connection)

    try:
        db.execute("BEGIN IMMEDIATE")
        begin_protected_transaction(db)
        for cycle in range(3):
            verify_guarded_schema_once(db, "test", verifier)
            verify_guarded_schema_once(db, "test", verifier)
            assert len(audits) == cycle + 1
            if cycle == 0:
                returned_cursor = db.execute("COMMIT")
                assert isinstance(returned_cursor, AuditedCursor)
                returned_cursor.execute("BEGIN IMMEDIATE")
            elif cycle == 1:
                cursor = db.cursor()
                cursor.execute("ROLLBACK")
                cursor.execute("BEGIN IMMEDIATE")
        db.rollback()
        assert db._audit_proofs == {}
        end_protected_transaction(db)

        db.execute("BEGIN IMMEDIATE")
        begin_protected_transaction(db)
        verify_guarded_schema_once(db, "test", verifier)
        assert len(audits) == 4
        db.commit()
        end_protected_transaction(db)
    finally:
        db.close()
    assert db._audit_proofs == {}
    assert db._audit_guarded is False


def test_returned_cursor_reaudits_after_external_orphan_between_transactions(
    tmp_path,
) -> None:
    engine, _kernel = _world(tmp_path)
    db = sqlite3.connect(
        engine.db_path, isolation_level=None, factory=AuditedConnection,
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        db.execute("BEGIN IMMEDIATE")
        begin_protected_transaction(db)
        verify_guarded_schema_once(db, "mechanism", verify_mechanism_schema_db)
        returned_cursor = db.execute("COMMIT")
        _insert_orphan_operator(engine.db_path)
        returned_cursor.execute("BEGIN IMMEDIATE")
        with pytest.raises(RuntimeError, match="foreign-key verification failed"):
            verify_guarded_schema_once(db, "mechanism", verify_mechanism_schema_db)
        db.rollback()
        end_protected_transaction(db)
    finally:
        db.close()


def test_savepoints_keep_proof_and_guard_while_raw_cursor_factory_is_rejected(
    tmp_path, monkeypatch,
) -> None:
    engine, kernel = _world(tmp_path)
    calls = _count_full_audits(monkeypatch)
    with engine._write_db() as db:
        kernel._get_operator_db(db, "c", "noop")
        cursor = db.execute("SAVEPOINT mechanism_effect")
        assert isinstance(cursor, AuditedCursor)
        for _ in range(25):
            kernel._get_operator_db(db, "c", "noop")
        cursor.execute("RELEASE SAVEPOINT mechanism_effect")
        kernel._get_operator_db(db, "c", "noop")
        assert len(calls) == 1
        with pytest.raises(sqlite3.DatabaseError, match="AuditedCursor"):
            db.cursor(factory=sqlite3.Cursor)


def _insert_orphan_operator(path) -> None:
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=OFF")
        row = dict(
            db.execute(
                "SELECT * FROM mechanism_operators WHERE campaign_id='c' AND id='noop'"
            ).fetchone()
        )
        row["campaign_id"] = "missing-campaign"
        columns = list(row)
        db.execute(
            f"INSERT INTO mechanism_operators({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
            tuple(row[column] for column in columns),
        )


def test_preexisting_orphan_fails_first_guarded_use_and_startup_full_audit(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    _insert_orphan_operator(engine.db_path)

    with pytest.raises(RuntimeError, match="foreign-key verification failed"):
        with engine._write_db() as db:
            kernel._get_operator_db(db, "c", "noop")
    with pytest.raises(RuntimeError, match="foreign-key verification failed"):
        WorldEngine(engine.db_path)
