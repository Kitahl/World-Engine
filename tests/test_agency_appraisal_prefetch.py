"""Regression gates for transaction-local Agency appraisal row reuse."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.agency import MAX_EVENTS_PER_ACTOR_STEP, AgencyKernel

START = datetime(2020, 1, 1, tzinfo=UTC)


def _build(path: Path, *, campaigns: tuple[str, ...] = ("c",)) -> WorldEngine:
    engine = WorldEngine(path)
    for campaign_id in campaigns:
        engine.ensure_campaign(campaign_id, campaign_id, START.isoformat())
        engine.upsert_location(campaign_id, "local", "Local")
        engine.upsert_location(campaign_id, "remote", "Remote")
        engine.upsert_npc(campaign_id, "same", "NPC", location="local", hp=5, max_hp=5)
        engine.upsert_character(
            campaign_id, "same", "Character", location="local", hp=5, max_hp=5
        )
    return engine


def _insert_event(engine: WorldEngine, campaign_id: str = "c", **overrides) -> int:
    values = {
        "event_type": "neutral_notice",
        "summary": "notice",
        "region": "local",
        "payload": {"perceivable": True},
        "world_time_override": START.isoformat(),
        "sensitivity": "PUBLIC",
        "scope_type": "WORLD",
    }
    values.update(overrides)
    with engine._write_db() as db:
        revision = engine._next_revision(db, campaign_id)
        return engine._insert_event(db, campaign_id, revision, **values)


def _set_cursor_to_current_end(engine: WorldEngine, actor_kind: str = "npc") -> int:
    with engine._write_db() as db:
        event_id = int(
            db.execute("SELECT COALESCE(MAX(id),0) FROM events WHERE campaign_id='c'").fetchone()[0]
        )
        db.execute(
            """INSERT INTO agency_actor_state(
                   campaign_id,actor_kind,actor_id,last_appraised_event_id,
                   last_step_world_time,state_json,updated_at)
               VALUES('c',?,'same',?,NULL,'{}',?)
               ON CONFLICT(campaign_id,actor_kind,actor_id) DO UPDATE SET
                   last_appraised_event_id=excluded.last_appraised_event_id,
                   last_step_world_time=NULL,updated_at=excluded.updated_at""",
            (actor_kind, event_id, engine._now()),
        )
    return event_id


@pytest.mark.parametrize(
    ("actor_kind", "event_options", "expected_perceived"),
    [
        ("npc", {}, True),
        ("npc", {"region": "remote"}, False),
        (
            "npc",
            {
                "scope_type": "ENTITY",
                "sensitivity": "PRIVATE",
                "principal_kind": "npc",
                "principal_id": "same",
                "actor_id": "same",
            },
            True,
        ),
        (
            "character",
            {
                "scope_type": "ENTITY",
                "sensitivity": "PRIVATE",
                "principal_kind": "npc",
                "principal_id": "same",
                "actor_id": "same",
            },
            False,
        ),
        ("npc", {"sensitivity": "PRIVATE"}, False),
        ("npc", {"scope_type": "SYSTEM"}, False),
        ("npc", {"scope_type": "GM"}, False),
        ("npc", {"payload": {"perceivable": False}}, False),
        (
            "npc",
            {"region": "remote", "payload": {"visible_to": ["npc:same"]}},
            True,
        ),
    ],
)
def test_prefetched_row_helper_matches_validating_wrapper_for_visibility_matrix(
    tmp_path: Path,
    actor_kind: str,
    event_options: dict[str, object],
    expected_perceived: bool,
) -> None:
    engine = _build(tmp_path / "matrix.sqlite3")
    agency = AgencyKernel(engine)
    event_id = _insert_event(engine, **event_options)

    with engine._write_db() as db:
        actor = agency._actor_db(db, "c", actor_kind, "same")
        event = db.execute(
            "SELECT * FROM events WHERE campaign_id='c' AND id=?", (event_id,)
        ).fetchone()
        by_row = agency._appraise_event_row_db(
            db, "c", actor_kind, "same", actor, event, when=event["world_time"]
        )
        by_id = agency._appraise_event_db(
            db, "c", actor_kind, "same", event_id, when=event["world_time"]
        )

    assert by_row == by_id
    assert by_row["perceived"] is expected_perceived
    assert by_row["emotion"] is None


def test_validating_wrapper_keeps_campaign_and_actor_kind_isolation(tmp_path: Path) -> None:
    engine = _build(tmp_path / "isolation.sqlite3", campaigns=("c", "other"))
    agency = AgencyKernel(engine)
    event_id = _insert_event(
        engine,
        "other",
        scope_type="ENTITY",
        sensitivity="PRIVATE",
        principal_kind="npc",
        principal_id="same",
        actor_id="same",
    )

    with engine._write_db() as db:
        with pytest.raises(KeyError, match="unknown event"):
            agency._appraise_event_db(db, "c", "npc", "same", event_id)
        npc_result = agency._appraise_event_db(db, "other", "npc", "same", event_id)
        character_result = agency._appraise_event_db(
            db, "other", "character", "same", event_id
        )

    assert npc_result["perceived"] is True
    assert character_result["perceived"] is False


def test_prefetched_row_helper_matches_wrapper_for_emotion_and_memory_writes(
    tmp_path: Path,
) -> None:
    engine = _build(tmp_path / "emotion-parity.sqlite3")
    agency = AgencyKernel(engine)
    event_id = _insert_event(
        engine,
        event_type="damage_report",
        actor_id="same",
        payload={"perceivable": True, "valence": -0.8},
    )

    def snapshot(db) -> dict[str, list[tuple[object, ...]]]:
        return {
            "emotions": [
                tuple(row)
                for row in db.execute(
                    """SELECT actor_kind,actor_id,event_id,emotion_type,valence,arousal,
                              intensity,decay_per_day,appraisal_json,active,
                              created_world_time,last_updated_world_time
                       FROM agency_emotions WHERE campaign_id='c'
                       ORDER BY actor_kind,actor_id,event_id,emotion_type"""
                ).fetchall()
            ],
            "memories": [
                tuple(row)
                for row in db.execute(
                    """SELECT actor_kind,actor_id,event_id,importance,decay_per_day,
                              appraisal_json,created_world_time,last_recalled_world_time
                       FROM agency_memories WHERE campaign_id='c'
                       ORDER BY actor_kind,actor_id,event_id"""
                ).fetchall()
            ],
        }

    with engine._write_db() as db:
        actor = agency._actor_db(db, "c", "npc", "same")
        event = db.execute(
            "SELECT * FROM events WHERE campaign_id='c' AND id=?", (event_id,)
        ).fetchone()
        db.execute("SAVEPOINT row_helper_parity")
        by_row = agency._appraise_event_row_db(
            db, "c", "npc", "same", actor, event, when=event["world_time"]
        )
        row_state = snapshot(db)
        db.execute("ROLLBACK TO row_helper_parity")
        db.execute("RELEASE row_helper_parity")

        by_id = agency._appraise_event_db(
            db, "c", "npc", "same", event_id, when=event["world_time"]
        )
        wrapper_state = snapshot(db)

    assert by_row == by_id
    assert by_row["perceived"] is True
    assert by_row["emotion"] is not None
    assert by_row["memory_created"] is True
    assert row_state == wrapper_state


def test_rejected_prefetched_batch_has_no_per_event_actor_or_event_point_reads(
    tmp_path: Path,
) -> None:
    engine = _build(tmp_path / "queries.sqlite3")
    agency = AgencyKernel(engine)
    agency.set_personality_value("c", "npc", "same", "duty", 1)
    _set_cursor_to_current_end(engine)
    for index in range(8):
        _insert_event(
            engine,
            event_type=f"diagnostic_{index}",
            scope_type="ENTITY",
            sensitivity="PRIVATE",
            principal_kind="npc",
            principal_id="other",
            payload={"perceivable": False},
        )

    statements: list[str] = []
    with engine._write_db() as db:
        db.set_trace_callback(statements.append)
        tally = agency.step_db(
            db, "c", engine._next_revision(db, "c"), START + timedelta(days=1), lambda *_a, **_k: None
        )
        db.set_trace_callback(None)

    normalized = [" ".join(statement.lower().split()) for statement in statements]
    actor_point_reads = [
        statement
        for statement in normalized
        if statement.startswith("select * from npcs where campaign_id=")
        and " and id=" in statement
    ]
    event_point_reads = [
        statement
        for statement in normalized
        if statement.startswith("select * from events where campaign_id=")
        and " and id=" in statement
        and " id>" not in statement
    ]
    event_batch_reads = [
        statement
        for statement in normalized
        if statement.startswith("select * from events where campaign_id=") and " id>" in statement
    ]
    assert tally["events_appraised"] == 0
    assert len(actor_point_reads) == 1
    assert event_point_reads == []
    assert len(event_batch_reads) == 1


def test_prefetch_preserves_exact_hundred_event_cursor_window(tmp_path: Path) -> None:
    engine = _build(tmp_path / "cursor.sqlite3")
    agency = AgencyKernel(engine)
    agency.set_personality_value("c", "npc", "same", "duty", 1)
    _set_cursor_to_current_end(engine)
    event_ids = [
        _insert_event(
            engine,
            event_type=f"diagnostic_{index}",
            scope_type="ENTITY",
            sensitivity="PRIVATE",
            principal_kind="npc",
            principal_id="other",
            payload={"perceivable": False},
        )
        for index in range(MAX_EVENTS_PER_ACTOR_STEP + 7)
    ]

    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        agency.step_db(db, "c", revision, START + timedelta(days=1), lambda *_a, **_k: None)
        first_cursor = int(
            db.execute(
                "SELECT last_appraised_event_id FROM agency_actor_state "
                "WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='same'"
            ).fetchone()[0]
        )
        agency.step_db(db, "c", revision, START + timedelta(days=2), lambda *_a, **_k: None)
        final_cursor = int(
            db.execute(
                "SELECT last_appraised_event_id FROM agency_actor_state "
                "WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='same'"
            ).fetchone()[0]
        )

    assert first_cursor == event_ids[MAX_EVENTS_PER_ACTOR_STEP - 1]
    assert final_cursor == event_ids[-1]


@pytest.mark.parametrize("mutation", ["actor", "event"])
def test_emit_callback_invalidates_prefetched_actor_and_future_event_rows(
    tmp_path: Path, mutation: str
) -> None:
    engine = _build(tmp_path / f"callback-{mutation}.sqlite3")
    agency = AgencyKernel(engine)
    agency.set_personality_value("c", "npc", "same", "duty", 1)
    _set_cursor_to_current_end(engine)
    first_id = _insert_event(
        engine,
        event_type="damage_first",
        actor_id="same",
        payload={"perceivable": True, "valence": -1},
    )
    second_id = _insert_event(
        engine,
        event_type="damage_second",
        payload={"perceivable": True, "valence": -1},
    )

    with engine._write_db() as db:
        def mutate_after_first_appraisal(*_args, **_kwargs) -> None:
            if mutation == "actor":
                db.execute(
                    "UPDATE npcs SET location='remote' WHERE campaign_id='c' AND id='same'"
                )
            else:
                db.execute(
                    """UPDATE events SET scope_type='ENTITY',sensitivity='PRIVATE',
                           principal_kind='npc',principal_id='other' WHERE id=?""",
                    (second_id,),
                )

        tally = agency.step_db(
            db, "c", engine._next_revision(db, "c"), START + timedelta(days=1), mutate_after_first_appraisal
        )
        emotion_event_ids = [
            int(row[0])
            for row in db.execute(
                "SELECT event_id FROM agency_emotions WHERE campaign_id='c' "
                "AND actor_kind='npc' AND actor_id='same' ORDER BY event_id"
            ).fetchall()
        ]

    assert tally["events_appraised"] == 1
    assert emotion_event_ids == [first_id]
