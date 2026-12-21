"""Adversarial review probes for bounded activity-interrupt perception."""
from __future__ import annotations

from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine.activities import ActivityKernel
from world_engine.agency import AgencyKernel


@pytest.fixture
def engine(tmp_path) -> WorldEngine:
    value = WorldEngine(tmp_path / "activity-review.sqlite3")
    value.ensure_campaign("c", "Activity review", "1492-07-01T05:00:00+00:00")
    value.upsert_location("c", "local", "Local")
    value.upsert_location("c", "remote", "Remote")
    value.upsert_character("c", "hero", "Hero", location="local")
    value.upsert_character("c", "other", "Other", location="local")
    value.set_simulation_seed("c", 613)
    value.resolve_turn("c", mode="capabilities")
    return value


def _burst(engine: WorldEngine, effects: list[dict]) -> None:
    engine.save_simulation_rule(
        "c",
        "burst_source",
        "chance",
        cadence="hour",
        params={
            "p": 1.0,
            "event_type": "burst_source",
            "summary": "A remote burst starts.",
            "region": "remote",
        },
    )
    engine.save_simulation_reaction(
        "c", "burst", "burst_source", effects, probability=1.0
    )


def _marker(region: str, event_type: str = "remote_alarm") -> dict:
    return {
        "type": "emit",
        "event_type": event_type,
        "summary": "An alarm sounds.",
        "region": region,
        "payload": {"interrupts_activity": True},
    }


def _wait(engine: WorldEngine, minutes: int, key: str) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"type": "advance_time", "parameters": {"minutes": minutes}}],
        idempotency_key=key,
        enforce_pbem=True,
    )


def test_257_unperceived_remote_markers_do_not_consume_interrupt_budget(
    engine: WorldEngine,
) -> None:
    _burst(engine, [_marker("remote") for _ in range(257)])

    result = _wait(engine, 60, "remote-only-flood")

    assert result["status"] == "completed"
    activity = result["steps"][0]["result"]["activity"]
    assert activity["status"] == "completed"
    assert activity["applied_minutes"] == 60
    assert result["steps"][0]["result"]["interruption"] is None
    assert engine.get_campaign("c")["world_time"] == "1492-07-01T06:00:00+00:00"


def test_local_marker_after_257_remote_markers_still_interrupts(
    engine: WorldEngine,
) -> None:
    _burst(
        engine,
        [*[_marker("remote") for _ in range(257)], _marker("local", "local_alarm")],
    )

    result = _wait(engine, 120, "remote-before-local")

    assert result["status"] == "completed"
    activity = result["steps"][0]["result"]["activity"]
    assert activity["status"] == "interrupted"
    assert activity["applied_minutes"] == 60
    assert activity["remaining_minutes"] == 60
    assert result["steps"][0]["result"]["interruption"]["event_type"] == "local_alarm"


@pytest.mark.parametrize(
    ("event_options", "payload", "expected"),
    [
        ({"region": "local"}, {}, True),
        ({"region": "remote"}, {}, False),
        ({"region": None}, {"visibility": "public"}, True),
        ({"region": None}, {}, False),
        ({"region": "remote", "actor_id": "hero"}, {"perceivable": False}, True),
        (
            {"region": "remote", "target_id": "character:hero"},
            {"visibility": "private"},
            True,
        ),
        (
            {"region": "remote"},
            {"visible_to": ["character:hero"], "visibility": "private"},
            True,
        ),
        ({"region": "remote"}, {"visible_to": ["other"]}, False),
        (
            {
                "region": "local",
                "sensitivity": "PRIVATE",
                "scope_type": "ENTITY",
                "principal_kind": "character",
                "principal_id": "hero",
            },
            {},
            True,
        ),
        (
            {
                "region": "local",
                "sensitivity": "PRIVATE",
                "scope_type": "ENTITY",
                "principal_kind": "character",
                "principal_id": "other",
            },
            {},
            False,
        ),
        ({"region": "local", "sensitivity": "PRIVATE"}, {}, False),
        ({"region": "local", "scope_type": "GM"}, {}, False),
        ({"region": "local", "scope_type": "SYSTEM"}, {}, False),
        ({"region": "local"}, {"perceivable": False}, False),
        ({"region": "local"}, {"visibility": None}, False),
    ],
)
def test_interrupt_prefilter_matches_canonical_agency_perception(
    engine: WorldEngine,
    event_options: dict,
    payload: dict,
    expected: bool,
) -> None:
    boundary = datetime.fromisoformat("1492-07-01T06:00:00+00:00")
    activity = ActivityKernel(engine)
    agency = AgencyKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        floor = db.execute(
            "SELECT COALESCE(MAX(id),0) FROM events WHERE campaign_id='c'"
        ).fetchone()[0]
        event_id = engine._insert_event(
            db,
            "c",
            revision,
            "alarm",
            "Alarm.",
            payload={"interrupts_activity": True, **payload},
            world_time_override=boundary.isoformat(),
            **event_options,
        )
        actor = db.execute(
            "SELECT * FROM characters WHERE campaign_id='c' AND id='hero'"
        ).fetchone()
        event = db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        canonical = agency._event_perceived_db(
            db, "c", "character", "hero", actor, event
        )
        interrupt = activity._interrupt_at_boundary_db(
            db, "c", "character", "hero", floor, boundary
        )

    assert canonical is expected
    assert (interrupt is not None) is canonical
