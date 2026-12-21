"""Public-path qualification for exactly-one-batch player crafting."""

from __future__ import annotations

import importlib
from datetime import datetime

from fastapi.testclient import TestClient

from world_engine import WorldEngine
from world_engine.action_contracts import action_input_schema


def _minutes_between(before: str, after: str) -> int:
    return int(
        (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds()
        // 60
    )


def _turn(engine: WorldEngine, parameters: dict, key: str, *, actor_id: str = "hero") -> dict:
    return {
        "campaign_id": "c",
        "mode": "execute",
        "actor_kind": "character",
        "actor_id": actor_id,
        "expected_revision": engine.get_campaign("c")["revision"],
        "idempotency_key": key,
        "intents": [{"capability": "player.crafting.interact", "parameters": parameters}],
    }


def _recipe(engine: WorldEngine, recipe_id: str, *, inputs: dict, output: str = "bread", hours: float = 4.0, metadata: dict | None = None, station: str | None = None, skill: str | None = None) -> None:
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,skill,dc,hours,
                   station_tag,metadata_json,updated_at)
               VALUES('c',?,'craft',?,?,1,?,10,?,?,?,?)""",
            (
                recipe_id,
                engine._dumps(inputs),
                output,
                skill,
                hours,
                station,
                engine._dumps(metadata or {}),
                engine._now(),
            ),
        )


def _world(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "player-crafting-test-key")
    monkeypatch.delenv("WORLD_ENGINE_PBEM_ENABLED", raising=False)
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    engine = WorldEngine(tmp_path / "player-crafting.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = engine.create_save_slot("Crafting", campaign_id_hint="c", idempotency_key="slot")
    engine.upsert_location("c", "camp", "Camp")
    engine.upsert_character("c", "hero", "Hero", location="camp", hp=8, max_hp=8)
    engine.upsert_character("c", "other", "Other", location="camp", hp=8, max_hp=8)
    engine.upsert_npc("c", "foe", "Foe", location="camp", hp=8, max_hp=8)
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    for item_id, name in (("grain", "Grain"), ("flour", "Flour"), ("bread", "Bread")):
        engine.save_item_def("c", item_id, name)
    _recipe(
        engine, "bread", inputs={"grain": 2.0, "flour": 1.0},
        metadata={"player_craftable": True},
    )
    _recipe(
        engine, "too_much", inputs={"grain": 3.0}, metadata={"player_craftable": True},
    )
    _recipe(engine, "hidden", inputs={"grain": 1.0})
    _recipe(engine, "station", inputs={"grain": 1.0}, metadata={"player_craftable": True}, station="oven")
    _recipe(engine, "skill", inputs={"grain": 1.0}, metadata={"player_craftable": True}, skill="cook")
    _recipe(engine, "too_long", inputs={"grain": 1.0}, metadata={"player_craftable": True}, hours=25.0)
    engine.set_inventory_item("c", "character", "hero", "grain", 2.0)
    engine.set_inventory_item("c", "character", "hero", "flour", 1.0)
    engine.set_inventory_item("c", "character", "other", "grain", 20.0)
    return api, engine


def _qty(engine: WorldEngine, owner: str, item_id: str) -> float:
    return next(
        (float(row["qty"]) for row in engine.get_inventory_items("c", "character", owner) if row["item_id"] == item_id),
        0.0,
    )


def test_public_crafting_options_conservation_time_replay_and_actor_boundaries(tmp_path, monkeypatch):
    api, engine = _world(tmp_path, monkeypatch)
    headers = {"Authorization": "Bearer player-crafting-test-key"}

    with TestClient(api.app) as client:
        catalog = client.post(
            "/api/turn",
            headers=headers,
            json={
                "campaign_id": "c", "mode": "capabilities", "actor_kind": "character",
                "actor_id": "hero", "intents": [], "idempotency_key": "craft-catalog",
                "capability_ids": ["player.crafting.interact"],
            },
        )
        assert catalog.status_code == 200, catalog.text
        manifest = next(
            item for item in catalog.json()["capabilities"]
            if item["capability_id"] == "player.crafting.interact"
        )
        assert manifest["input_schema"] == action_input_schema("player.crafting.interact")
        assert manifest["metadata"]["combat_availability"] == "unavailable"
        assert manifest["metadata"]["time_application"] == "router"

        before_options = engine.get_campaign("c")
        options = client.post(
            "/api/turn", headers=headers, json=_turn(engine, {"action": "options"}, "craft-options")
        )
        assert options.status_code == 200, options.text
        option_result = options.json()["steps"][0]["result"]
        assert [recipe["recipe_id"] for recipe in option_result["recipes"]] == [
            "bread", "skill", "station", "too_much",
        ]
        bread = option_result["recipes"][0]
        assert bread == {
            "recipe_id": "bread",
            "inputs": [
                {"item_id": "flour", "name": "Flour", "quantity": 1.0},
                {"item_id": "grain", "name": "Grain", "quantity": 2.0},
            ],
            "output": {"item_id": "bread", "name": "Bread", "quantity": 1.0},
            "duration_minutes": 240,
            "available": True,
            "reason": None,
        }
        by_id = {recipe["recipe_id"]: recipe for recipe in option_result["recipes"]}
        assert by_id["skill"]["available"] is False
        assert by_id["skill"]["reason"] == "missing_qualification"
        assert by_id["station"]["available"] is False
        assert by_id["station"]["reason"] == "missing_station"
        assert by_id["too_much"]["available"] is False
        assert by_id["too_much"]["reason"] == "insufficient_inputs"
        assert options.json()["action_time"]["entries"][0]["applied_minutes"] == 0
        assert engine.get_campaign("c") == before_options

        before_shortage = engine.get_campaign("c")
        before_stock = (_qty(engine, "hero", "grain"), _qty(engine, "hero", "flour"), _qty(engine, "hero", "bread"))
        shortage = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "craft", "recipe_id": "too_much"}, "craft-shortage"),
        )
        assert shortage.status_code == 200, shortage.text
        assert shortage.json()["steps"][0]["error"]["stage"] == "availability"
        assert engine.get_campaign("c") == before_shortage
        assert (_qty(engine, "hero", "grain"), _qty(engine, "hero", "flour"), _qty(engine, "hero", "bread")) == before_stock

        before_craft = engine.get_campaign("c")
        request = _turn(engine, {"action": "craft", "recipe_id": "bread"}, "craft-bread")
        crafted = client.post("/api/turn", headers=headers, json=request)
        assert crafted.status_code == 200, crafted.text
        body = crafted.json()
        assert body["status"] == "completed"
        assert body["steps"][0]["result"]["output"] == {"item_id": "bread", "name": "Bread", "quantity": 1.0}
        assert body["action_time"]["entries"][0]["planned_minutes"] == 240
        assert body["action_time"]["entries"][0]["applied_minutes"] == 240
        assert _minutes_between(before_craft["world_time"], engine.get_campaign("c")["world_time"]) == 240
        assert (_qty(engine, "hero", "grain"), _qty(engine, "hero", "flour"), _qty(engine, "hero", "bread")) == (0.0, 0.0, 1.0)

        after_craft = engine.get_campaign("c")
        replay = client.post("/api/turn", headers=headers, json=request)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent_replay"] is True
        assert engine.get_campaign("c") == after_craft
        assert (_qty(engine, "hero", "grain"), _qty(engine, "hero", "flour"), _qty(engine, "hero", "bread")) == (0.0, 0.0, 1.0)

        for number, params in enumerate((
            {"action": "craft", "recipe_id": "bread", "hours": 1},
            {"action": "craft", "recipe_id": "bread", "output_qty": 999},
            {"action": "forged", "recipe_id": "bread"},
        )):
            rejected = client.post(
                "/api/turn", headers=headers, json=_turn(engine, params, f"craft-forged-{number}")
            )
            assert rejected.status_code == 422, rejected.text
            assert rejected.json()["detail"]["stage"] == "schema"

        foreign = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "options"}, "craft-foreign", actor_id="other"),
        )
        assert foreign.status_code == 200, foreign.text
        assert foreign.json()["steps"][0]["error"]["stage"] == "authorization"

        engine.start_combat("c", "craft-combat", "camp", [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "foe"}])
        combat = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "options"}, "craft-combat"),
        )
        assert combat.status_code == 200, combat.text
        assert combat.json()["steps"][0]["error"]["code"] == "ACTION_CAPABILITY_UNAVAILABLE"

    reopened = WorldEngine(tmp_path / "player-crafting.sqlite3")
    assert _qty(reopened, "hero", "bread") == 1.0
    with reopened._db() as db:
        receipt = db.execute(
            "SELECT request_fingerprint,result_json FROM economy_transactions "
            "WHERE campaign_id='c' AND actor_kind='character' AND actor_id='hero' AND kind='player_crafting'"
        ).fetchone()
    assert receipt is not None


def test_generated_bootstrap_recipe_is_explicitly_player_craftable_and_safe_to_discover(tmp_path, monkeypatch):
    api = importlib.import_module("app")
    engine = WorldEngine(tmp_path / "generated-crafting.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    request = api.ResolveTurnRequest(
        campaign_id="generated_crafting",
        mode="bootstrap",
        campaign_setup=api.CampaignBootstrapRequest(
            seed="generated-crafting-seed", namespace="generated_crafting", title="Generated Crafting",
            player_name="Craft Tester", premise="A traveller begins with provisions.",
            config=api.CampaignBootstrapConfig(location_count=3, faction_count=2, npcs_per_faction=1, resource_count=2, quest_count=1),
        ),
    )
    boot = api._bootstrap_campaign(request)
    actor_id = boot["actor_id"]
    result = engine.resolve_turn(
        "generated_crafting", actor_kind="character", actor_id=actor_id,
        intents=[{"capability": "player.crafting.interact", "parameters": {"action": "options"}}],
        idempotency_key="generated-crafting-options", enforce_pbem=True,
    )
    recipes = result["steps"][0]["result"]["recipes"]
    generated = next(recipe for recipe in recipes if recipe["recipe_id"].endswith("__recipe_provisions"))
    assert generated["duration_minutes"] == 240
    assert generated["output"]["item_id"].endswith("__item_provisions")


def test_private_recipe_prefix_cannot_starve_or_mark_public_crafting_options_truncated(tmp_path, monkeypatch):
    api, engine = _world(tmp_path, monkeypatch)
    # These sort before the real recipe but are neither player-craftable nor
    # part of the public candidate count.
    for index in range(110):
        _recipe(engine, f"a_private_{index:03d}", inputs={"grain": 1.0})
    _recipe(
        engine, "z_public", inputs={"grain": 1.0}, metadata={"player_craftable": True}
    )
    headers = {"Authorization": "Bearer player-crafting-test-key"}
    with TestClient(api.app) as client:
        options = client.post(
            "/api/turn", headers=headers,
            json=_turn(engine, {"action": "options"}, "craft-private-prefix"),
        )
    assert options.status_code == 200, options.text
    result = options.json()["steps"][0]["result"]
    ids = [recipe["recipe_id"] for recipe in result["recipes"]]
    assert "z_public" in ids
    assert not any(recipe_id.startswith("a_private_") for recipe_id in ids)
    assert result["recipes_truncated"] is False
