"""Qualify the distinction between local wildlife stock and individual sightings."""

from test_player_wilderness import _engine, _turn
from world_engine import WorldEngine


def test_public_wildlife_observation_separates_individuals_and_stocks(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_location("c", "marsh", "Marsh", tags=["wilderness"])
    engine.upsert_npc("c", "otter", "River Otter", location="woods",
                      stats={"wilderness_creature": True})
    engine.upsert_npc("c", "hidden-otter", "Hidden Otter", location="woods",
                      stats={"wilderness_creature": True, "hidden": 1})
    engine.ensure_campaign("foreign", "Foreign")
    engine.upsert_location("foreign", "woods", "Foreign Woods")

    def stock(name, *, campaign="c", location="woods", qty=3, metadata=None,
              item_metadata=None):
        item = name.lower().replace(" ", "-")
        engine.save_item_def(campaign, item, name, metadata=item_metadata)
        engine.save_resource_node(
            campaign, item, location, item, qty=qty, qty_max=10, regen_per_day=2,
            metadata={"wilderness_aggregate_wildlife": True, **(metadata or {})},
        )

    stock("Trout Stock", qty=3.5)
    stock("Mussel Stock", qty=0)
    stock("Hidden Stock", metadata={"hidden": 1, "visibility": "public"})
    stock("Private Item Stock", item_metadata={"visibility": "private"})
    stock("Numeric Marker Stock", metadata={"wilderness_aggregate_wildlife": 1})
    stock("Remote Stock", location="marsh")
    stock("Foreign Stock", campaign="foreign")
    engine.save_simulation_rule(
        "c", "trout-growth", "stock", cadence="day", target="resource_nodes.qty",
        params={"item_id": "trout-stock"},
    )

    def ecology_snapshot():
        with engine._db() as db:
            return (
                db.execute("SELECT * FROM npcs ORDER BY campaign_id,id").fetchall(),
                db.execute("SELECT * FROM resource_nodes ORDER BY campaign_id,id").fetchall(),
            )

    before = engine.get_campaign("c")
    initial_ecology = ecology_snapshot()
    intent = {"action": "observe_wildlife"}
    planned = _turn(engine, intent, "plan-wildlife", mode="plan")
    assert planned["status"] == "planned", planned
    assert engine.get_campaign("c") == before
    assert ecology_snapshot() == initial_ecology

    action = _turn(engine, intent, "observe-wildlife")
    assert action["status"] == "completed", action
    assert action["action_time"]["entries"][0]["applied_minutes"] == 0
    result = action["steps"][0]["result"]
    assert result["visible_creatures"] == [{"npc_id": "otter", "name": "River Otter"}]
    assert result["aggregate_wildlife"] == [
        {"resource_id": "mussel-stock", "name": "Mussel Stock", "qty": 0.0},
        {"resource_id": "trout-stock", "name": "Trout Stock", "qty": 3.5},
    ]
    assert len(result["observations"]) == 1
    assert result["observations"][0]["npc_id"] == "otter"
    assert ecology_snapshot() == initial_ecology
    assert engine.get_campaign("c")["world_time"] == before["world_time"]

    advanced = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key="wait-for-stock", mode="execute",
        intents=[{"capability": "world.advance", "parameters": {"minutes": 1440}}],
    )
    assert advanced["status"] == "completed", advanced
    engine = WorldEngine(tmp_path / "wilderness.sqlite3")

    replayed = _turn(engine, intent, "observe-wildlife")
    assert replayed["idempotent_replay"] is True
    assert replayed["steps"][0]["result"] == result

    changed_ecology = ecology_snapshot()
    fresh = _turn(engine, intent, "observe-wildlife-next-day")["steps"][0]["result"]
    assert fresh["visible_creatures"] == result["visible_creatures"]
    assert fresh["aggregate_wildlife"] == [
        result["aggregate_wildlife"][0],
        {"resource_id": "trout-stock", "name": "Trout Stock", "qty": 5.5},
    ]
    assert ecology_snapshot() == changed_ecology
