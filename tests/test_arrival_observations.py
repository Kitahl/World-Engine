"""Actual arrivals persist bounded actor knowledge; reads and plans do not."""

from world_engine import WorldEngine
from world_engine.turn_router import TurnRouter

import pytest


def world(tmp_path):
    e = WorldEngine(tmp_path / "arrival.sqlite3")
    e.ensure_campaign("c", "Arrival", "1492-07-01T05:00:00+00:00")
    for ident in ("home", "road", "secret"):
        e.upsert_location("c", ident, ident.title())
    e.save_location_link("c", "home", "road", 0.1, bidirectional=True)
    e.upsert_character("c", "hero", "Hero", location="home")
    e.upsert_character("c", "other", "Other", location="home")
    e.resolve_turn("c", mode="capabilities")
    return e


def memory(e, actor="hero"):
    return TurnRouter(e).knowledge_snapshot(
        "c", believer=f"character:{actor}", fact_view="believer"
    )


def test_public_arrival_remembered_without_other_location_or_actor_grants(tmp_path):
    e = world(tmp_path)
    router = TurnRouter(e)
    router.assert_fact("c", "location:road", "secret", "HIDDEN_CANARY")
    result = e.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        idempotency_key="arrive",
        intents=[{"type": "move", "parameters": {"destination": "road"}}],
    )
    assert result["status"] == "completed"
    snap = memory(e)
    assert len(snap["facts"]) == len(snap["beliefs"]) == 1
    assert snap["facts"][0]["predicate"] == "visited_location"
    assert snap["facts"][0]["object_value"]["location_id"] == "road"
    assert "HIDDEN_CANARY" not in str(snap)
    assert memory(e, "other")["facts"] == []
    with e._db() as db:
        rows = db.execute("SELECT viewer_id,location_id,metadata_json FROM spatial_discoveries").fetchall()
        assert [(r["viewer_id"], r["location_id"]) for r in rows] == [("hero", "road")]
        assert '"basis":"visited"' in rows[0]["metadata_json"].replace(" ", "")
        claim = db.execute("SELECT principal_id,sensitivity,principal_scope_type FROM knowledge_claims WHERE predicate='visited_location'").fetchone()
        assert tuple(claim) == ("hero", "PRIVATE", "ENTITY")


def test_public_travel_settles_time_before_recording_arrival(tmp_path, monkeypatch):
    e = world(tmp_path)
    departure_time = e.get_campaign("c")["world_time"]
    from world_engine.simulation import SimulationKernel
    original_advance = SimulationKernel.advance_db
    locations_during_advance = []

    def observe_departure_location(kernel, db, campaign_id, minutes, **kwargs):
        locations_during_advance.append(
            db.execute(
                "SELECT location FROM characters WHERE campaign_id=? AND id=?",
                (campaign_id, "hero"),
            ).fetchone()["location"]
        )
        result = original_advance(kernel, db, campaign_id, minutes, **kwargs)
        locations_during_advance.append(
            db.execute(
                "SELECT location FROM characters WHERE campaign_id=? AND id=?",
                (campaign_id, "hero"),
            ).fetchone()["location"]
        )
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", observe_departure_location)

    result = e.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        idempotency_key="timed-arrival",
        intents=[{"type": "move", "parameters": {"destination": "road"}}],
    )

    arrival_time = e.get_campaign("c")["world_time"]
    fact = memory(e)["facts"][0]
    assert result["status"] == "completed"
    assert departure_time == "1492-07-01T05:00:00+00:00"
    assert arrival_time == "1492-07-01T05:06:00+00:00"
    assert locations_during_advance == ["home", "home"]
    assert e.get_character("c", "hero")["location"] == "road"
    assert fact["object_value"]["visited_at"] == arrival_time
    with e._db() as db:
        discovery = db.execute(
            "SELECT discovered_at FROM spatial_discoveries WHERE campaign_id=? AND viewer_id=? AND location_id=?",
            ("c", "hero", "road"),
        ).fetchone()
        events = db.execute(
            """SELECT id,event_type,world_time FROM events
               WHERE campaign_id=? AND event_type IN ('world_advance','movement')
               ORDER BY id""",
            ("c",),
        ).fetchall()
    assert discovery["discovered_at"] == arrival_time
    assert [(row["event_type"], row["world_time"]) for row in events] == [
        ("world_advance", arrival_time),
        ("movement", arrival_time),
    ]


def test_plan_context_noop_and_replay_do_not_add_observations(tmp_path):
    e = world(tmp_path)
    kwargs = dict(actor_kind="character", actor_id="hero", enforce_pbem=True,
                  intents=[{"type": "move", "parameters": {"destination": "road"}}])
    e.resolve_turn("c", mode="plan", **kwargs)
    e.resolve_turn("c", mode="context_only", actor_kind="character", actor_id="hero", enforce_pbem=True)
    assert memory(e)["facts"] == []
    e.move_actor("c", "character", "hero", "home")
    assert memory(e)["facts"] == []
    e.resolve_turn("c", idempotency_key="once", **kwargs)
    first = memory(e)["facts"]
    e.resolve_turn("c", idempotency_key="once", **kwargs)
    assert memory(e)["facts"] == first
    e.move_actor("c", "character", "hero", "home")
    e.move_actor("c", "character", "hero", "road")
    facts = memory(e)["facts"]
    assert len(facts) == 2
    assert next(f for f in facts if f["object_value"]["location_id"] == "road") == first[0]


def test_observation_failure_rolls_back_the_move(tmp_path, monkeypatch):
    e = world(tmp_path)
    from world_engine import observations
    original = observations.record_arrival_db

    def fail_after_write(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("transaction failure")

    monkeypatch.setattr(observations, "record_arrival_db", fail_after_write)
    before = e.get_campaign("c")
    with pytest.raises(RuntimeError, match="transaction failure"):
        e.move_actor(
            "c", "character", "hero", "road", require_reachable=True,
            travel_minutes=6, travel_reason="test journey",
        )
    assert e.get_character("c", "hero")["location"] == "home"
    assert e.get_campaign("c")["revision"] == before["revision"]
    assert e.get_campaign("c")["world_time"] == before["world_time"]
    assert memory(e)["facts"] == []
    with e._db() as db:
        assert db.execute("SELECT COUNT(*) FROM spatial_discoveries").fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE event_type IN ('world_advance','movement')"
        ).fetchone()[0] == 0


def test_player_scene_is_protected_without_an_affordance_request(tmp_path):
    e = world(tmp_path)
    result = e.resolve_turn(
        "c", mode="context_only", actor_kind="character", actor_id="hero",
        enforce_pbem=True,
    )
    hot = result["context_packet"]["context"]["HOT"]
    scene = next(item for item in hot if item["kind"] == "player_scene")
    assert scene["mandatory"] is True
    assert scene["payload"]["location_id"] == "home"
    assert scene["payload"]["exits"][0]["destination_id"] == "road"
