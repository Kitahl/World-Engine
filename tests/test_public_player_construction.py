"""Focused construction-right tests; the provider never accepts a free-form site."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from mapwright import Settlement, Ward

from world_engine import WorldEngine
from world_engine.action_time import public_action_time_policy
from world_engine.economy import EconomyKernel
from world_engine.equipment import EquipmentKernel
from world_engine.player_construction import PlayerConstructionError, PlayerConstructionKernel
from world_engine.politics import PoliticsKernel
from world_engine.world_systems import WorldSystemsKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _blueprint() -> dict:
    return {
        "id": "small-shed", "name": "Small Shed",
        "requirements": [
            {"kind": "currency", "key": "gp", "amount": 10.0},
            {"kind": "inventory", "key": "wood", "amount": 4.0},
        ],
        "work_required": 1.0, "work_session_minutes": 60, "work_per_session": 1.0,
    }


def _contract() -> dict:
    return {
        "map_id": "local:town", "ward_id": 1,
        "footprint": [[1, 1], [4, 1], [4, 4], [1, 4]],
        "physical": {"map_id": "town-grid", "x": 2, "y": 2, "z": 0,
                     "terrain": "timber shed", "terrain_hp": 20, "material_id": "wood"},
        "service": {"kind": "storage", "name": "Small Shed", "capacity": 1.0},
    }


def _second_contract() -> dict:
    contract = _contract()
    contract["footprint"] = [[5, 5], [8, 5], [8, 8], [5, 8]]
    contract["physical"] = {**contract["physical"], "x": 6, "y": 6}
    contract["service"] = {"kind": "shelter", "name": "Field Shelter", "capacity": 1.0}
    return contract


def _world(tmp_path, *, construction: dict | None = None):
    engine = WorldEngine(tmp_path / "construction.sqlite3")
    engine.ensure_campaign("c", "Construction", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "far", "Far")
    engine.upsert_faction("c", "sponsor", "Sponsor")
    engine.upsert_faction("c", "other", "Other")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_character("c", "foreign", "Foreign", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "wood", "Wood", base_price=2, tags=["resource"])
    WorldSystemsKernel(engine).save_map("c", "town-grid", "Town", scope_type="location", scope_id="town", bounds={"min_x": 0, "max_x": 9, "min_y": 0, "max_y": 9, "min_z": 0, "max_z": 0})
    settlement = Settlement(width=100, height=100, name="Town", footprint=[(0, 0), (20, 0), (20, 20), (0, 20)], wards=[Ward(id=1, polygon=[(0, 0), (20, 0), (20, 20), (0, 20)], center=(10, 10), name="Town", kind="residential")])
    with engine._write_db() as db:
        now = engine._now()
        db.execute("""INSERT INTO spatial_atlases(campaign_id,atlas_id,contract_version,mode,name,width_units,height_units,miles_per_unit,bounds_json,terrain_json,features_json,provenance_json,semantic_digest,created_at,updated_at)
                   VALUES('c','atlas','WESPACE-1.0','original','Atlas',10,10,1,'{}','{}','[]','{}','fixture',?,?)""", (now, now))
        db.execute("""INSERT INTO spatial_local_maps(campaign_id,map_id,atlas_id,location_id,width_units,height_units,settlement_json,metadata_json,updated_at)
                   VALUES('c','local:town','atlas','town',100,100,?,?,?)""", (json.dumps(settlement.to_dict(), sort_keys=True), "{}", now))
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 50.0)
        EconomyKernel(engine)._set_inventory_qty_db(db, "c", "character", "hero", "wood", 8.0)
        politics = PoliticsKernel(engine)
        politics.seed_defaults_db(db, "c")
        politics.set_control_db(db, "c", "town", "sponsor", reason="fixture", revision=engine._next_revision(db, "c"), when=START)
    kernel = PlayerConstructionKernel(engine)
    with engine._write_db() as db:
        kernel.issue_right_db(db, "c", "hero", right_id="shed-right", sponsor_faction_id="sponsor", location_id="town", blueprint=_blueprint(), construction=construction or _contract(), revision=engine._next_revision(db, "c"), expires_world_time=START + timedelta(days=30))
    return engine, kernel


def _dispatch(kernel, action, values, key="k"):
    return kernel.dispatch("c", actor_kind="character", actor_id="hero", payload={"action": action, **values, **({"_server_execution_key": key} if action in {"start", "work"} else {})})


def _public(engine, parameters, key):
    result = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        intents=[{"capability": "player.construction.interact", "parameters": parameters}],
        enforce_pbem=True, idempotency_key=key,
    )
    assert result["status"] == "completed", result
    return result


def test_right_quote_escrow_work_completion_and_reopen(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    quote = _dispatch(kernel, "quote", {"right_id": "shed-right", "blueprint_id": "small-shed"})
    assert quote["requirements"] == [
        {"kind": "currency", "key": "gp", "required": 10.0, "available": 50.0},
        {"kind": "inventory", "key": "wood", "required": 4.0, "available": 8.0},
    ]
    started = _dispatch(kernel, "start", {"right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": quote["quote_id"]}, "start-1")
    assert "project" not in started
    assert started["structure"]["project_status"] == "active"
    with engine._db() as db:
        economy = EconomyKernel(engine)
        assert economy._balance_db(db, "c", "character", "hero", "gp") == 40
        assert economy._inventory_qty_db(db, "c", "character", "hero", "wood") == 4
    finished = _dispatch(kernel, "work", {"structure_id": started["structure"]["structure_id"]}, "work-1")
    assert finished["structure"]["status"] == "completed"
    assert finished["structure"]["project_status"] == "completed"
    interior_id = finished["structure"]["interior_location_id"]
    assert interior_id.startswith("player-construction-interior:")
    with engine._db() as db:
        assert db.execute("SELECT 1 FROM ownership WHERE campaign_id='c' AND asset_kind='player_structure'").fetchone()
        assert db.execute("SELECT 1 FROM town_services WHERE campaign_id='c' AND kind='storage'").fetchone()
        assert db.execute(
            "SELECT 1 FROM locations WHERE campaign_id='c' AND id=?",
            (interior_id,),
        ).fetchone()
    reopened = WorldEngine(engine.db_path)
    status = PlayerConstructionKernel(reopened).dispatch("c", actor_kind="character", actor_id="hero", payload={"action": "status", "structure_id": started["structure"]["structure_id"]})
    assert status["structure"]["status"] == "completed"
    assert status["structure"]["interior_location_id"] == interior_id
    reopened.move_actor("c", "character", "hero", interior_id, require_reachable=True)
    from_inside = PlayerConstructionKernel(reopened).dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "status", "structure_id": started["structure"]["structure_id"]},
    )
    assert from_inside["structure"]["interior_location_id"] == interior_id


def test_public_open_air_right_keeps_its_classification_after_completion_and_reopen(tmp_path):
    contract = _contract()
    contract["enterable"] = False
    contract["service"] = {"kind": "guard", "name": "Open Watch Platform", "capacity": 1}
    engine, _ = _world(tmp_path, construction=contract)
    quote = _public(engine, {"action": "quote", "right_id": "shed-right", "blueprint_id": "small-shed"}, "open-quote")["steps"][0]["result"]
    started = _public(engine, {"action": "start", "right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": quote["quote_id"]}, "open-start")["steps"][0]["result"]
    structure_id = started["structure"]["structure_id"]
    finished = _public(engine, {"action": "work", "structure_id": structure_id}, "open-work")["steps"][0]["result"]
    assert finished["structure"]["status"] == "completed"
    assert finished["structure"]["interior_location_id"] is None
    reopened = WorldEngine(engine.db_path)
    status = _public(reopened, {"action": "status", "structure_id": structure_id}, "open-reopen")["steps"][0]["result"]
    assert status["structure"]["interior_location_id"] is None
    with reopened._db() as db:
        assert EconomyKernel(reopened)._balance_db(db, "c", "character", "hero", "gp") == 40
        assert EconomyKernel(reopened)._inventory_qty_db(db, "c", "character", "hero", "wood") == 4
        assert db.execute("SELECT COUNT(*) FROM locations WHERE campaign_id='c' AND id LIKE '%interior:%'").fetchone()[0] == 0


def test_trusted_generic_interior_uses_server_identity_and_persistent_storage(
    tmp_path,
) -> None:
    contract = _contract()
    contract["interior"] = {
        "location_id": "caller-selected-id-must-not-survive",
        "name": "Small Shed Interior",
        "description": "A private, enclosed timber storage room.",
        "storage": {"kind": "warehouse", "label": "Shed stores"},
    }
    engine, kernel = _world(tmp_path, construction=contract)
    quote = _dispatch(
        kernel, "quote", {"right_id": "shed-right", "blueprint_id": "small-shed"}
    )
    started = _dispatch(
        kernel,
        "start",
        {
            "right_id": "shed-right",
            "blueprint_id": "small-shed",
            "quote_id": quote["quote_id"],
        },
        "interior-start",
    )
    finished = _dispatch(
        kernel,
        "work",
        {"structure_id": started["structure"]["structure_id"]},
        "interior-work",
    )
    structure = finished["structure"]
    assert structure["interior_location_id"].startswith(
        "player-construction-interior:"
    )
    assert structure["interior_location_id"] != "caller-selected-id-must-not-survive"
    assert structure["storage_id"] == structure["interior_location_id"]
    with engine._db() as db:
        row = db.execute(
            """SELECT kind,visibility,controller_character_id FROM
               player_possession_storages WHERE campaign_id='c' AND id=?""",
            (structure["storage_id"],),
        ).fetchone()
        assert tuple(row) == ("warehouse", "private", "hero")

    reopened = WorldEngine(engine.db_path)
    persisted = PlayerConstructionKernel(reopened).dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={"action": "status", "structure_id": structure["structure_id"]},
    )["structure"]
    assert persisted["interior_location_id"] == structure["interior_location_id"]
    assert persisted["storage_id"] == structure["storage_id"]


def test_registered_public_path_is_strict_and_provider_owns_exact_work_time(tmp_path) -> None:
    engine, _ = _world(tmp_path)
    options = _public(engine, {"action": "options"}, "registered-options")
    right = options["steps"][0]["result"]["rights"][0]
    quote = _public(engine, {"action": "quote", "right_id": right["right_id"], "blueprint_id": right["blueprint_id"]}, "registered-quote")
    quoted = quote["steps"][0]["result"]
    started = _public(engine, {"action": "start", "right_id": right["right_id"], "blueprint_id": right["blueprint_id"], "quote_id": quoted["quote_id"]}, "registered-start")
    structure = started["steps"][0]["result"]["structure"]
    assert "project" not in started["steps"][0]["result"]
    with engine._db() as db:
        before = str(db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()["world_time"])
    worked = _public(engine, {"action": "work", "structure_id": structure["structure_id"]}, "registered-work")
    step = worked["steps"][0]
    assert step["result"]["structure"]["status"] == "completed"
    # ActivityKernel is the sole clock writer for this provider; router must
    # record a provider-owned result rather than add a second 60-minute jump.
    assert public_action_time_policy()["registered_capabilities"]["player.construction.interact"]["application"] == "provider"
    assert step["action_time"]["planned_minutes"] == 60
    with engine._db() as db:
        after = str(db.execute("SELECT world_time FROM campaigns WHERE id='c'").fetchone()["world_time"])
    assert (datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds() == 60 * 60
    replay = _public(engine, {"action": "work", "structure_id": structure["structure_id"]}, "registered-work")
    assert replay["steps"][0]["result"] == worked["steps"][0]["result"]


def test_optional_authored_right_promotes_atomically_then_reaches_public_play(tmp_path) -> None:
    engine, _ = _world(tmp_path)
    # Bootstrap authoring happens before the Companion binds/selects a save.
    # Rights remain inert until that later player lifecycle step.
    with engine._write_db() as db:
        db.execute("DELETE FROM save_slots WHERE campaign_id='c'")
    payload = {
        "player_construction_rights": [{
            "id": "authored-shelter-right", "character_id": "hero",
            "sponsor_faction_id": "sponsor", "location_id": "town",
            "blueprint": {**_blueprint(), "id": "field-shelter", "name": "Field Shelter"},
            "construction": _second_contract(),
            "expires_world_time": (START + timedelta(days=30)).isoformat(),
        }]
    }
    engine.author_stage("c", "construction-doc", payload, mode="expansion")
    validation = engine.author_validate("c", "construction-doc")
    assert validation["valid"], validation
    dry_run = engine.author_dry_run("c", "construction-doc", days=1)
    assert dry_run["passed"], dry_run
    assert engine.author_promote("c", "construction-doc")["status"] == "promoted"
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    options = _public(engine, {"action": "options"}, "authored-options")
    right = next(item for item in options["steps"][0]["result"]["rights"] if item["right_id"] == "authored-shelter-right")
    quote = _public(engine, {"action": "quote", "right_id": right["right_id"], "blueprint_id": right["blueprint_id"]}, "authored-quote")
    started = _public(engine, {"action": "start", "right_id": right["right_id"], "blueprint_id": right["blueprint_id"], "quote_id": quote["steps"][0]["result"]["quote_id"]}, "authored-start")
    finished = _public(engine, {"action": "work", "structure_id": started["steps"][0]["result"]["structure"]["structure_id"]}, "authored-work")
    assert finished["steps"][0]["result"]["structure"]["status"] == "completed"
    reopened = WorldEngine(engine.db_path)
    assert PlayerConstructionKernel(reopened).options_for_actor("c", "hero")["structures"][0]["status"] == "completed"


def test_right_is_actor_bound_and_quote_detects_control_and_expiry(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    with pytest.raises(PermissionError):
        kernel.dispatch("c", actor_kind="character", actor_id="foreign", payload={"action": "quote", "right_id": "shed-right", "blueprint_id": "small-shed"})
    with engine._write_db() as db:
        PoliticsKernel(engine).set_control_db(db, "c", "town", "other", reason="changed", revision=engine._next_revision(db, "c"), when=START)
    with pytest.raises(ValueError):
        _dispatch(kernel, "quote", {"right_id": "shed-right", "blueprint_id": "small-shed"})
    with engine._write_db() as db:
        row = db.execute("SELECT metadata_json FROM ownership WHERE campaign_id='c' AND asset_kind='construction_right' AND asset_id='shed-right'").fetchone()
        right = engine._loads(row["metadata_json"])
        right["expires_world_time"] = (START - timedelta(minutes=1)).isoformat()
        db.execute("UPDATE ownership SET metadata_json=? WHERE campaign_id='c' AND asset_kind='construction_right' AND asset_id='shed-right'", (engine._dumps(right),))
    assert _dispatch(kernel, "options", {})["rights"] == []


def test_stale_quote_replay_and_hidden_prefix_do_not_change_public_options(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    quote = _dispatch(kernel, "quote", {"right_id": "shed-right", "blueprint_id": "small-shed"})
    with engine._write_db() as db:
        for number in range(101):
            db.execute("""INSERT INTO ownership(campaign_id,asset_kind,asset_id,owner_kind,owner_id,since,metadata_json,updated_at)
                       VALUES('c','construction_right',?,'character','hero',?,?,?)""", (f"old-{number:03}", START.isoformat(), engine._dumps({"version": "player-construction-right.v1", "status": "consumed", "location_id": "town", "expires_world_time": (START + timedelta(days=1)).isoformat()}), engine._now()))
    options = _dispatch(kernel, "options", {})
    assert [right["right_id"] for right in options["rights"]] == ["shed-right"]
    started = _dispatch(kernel, "start", {"right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": quote["quote_id"]}, "stable")
    replay = _dispatch(kernel, "start", {"right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": quote["quote_id"]}, "stable")
    assert replay == started
    with pytest.raises(PlayerConstructionError):
        _dispatch(kernel, "start", {"right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": "construction-quote:wrong"}, "new-key")


def test_bound_equipment_material_cannot_be_escrowed(tmp_path) -> None:
    engine, kernel = _world(tmp_path)
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile("c", "wood")
    with engine._write_db() as db:
        profile = equipment._profile_db(db, "c", "wood")
        for number in range(5):
            equipment._bind_unit_db(db, "c", "character", "hero", "wood", f"bound-{number}", profile, None)
    quote = _dispatch(kernel, "quote", {"right_id": "shed-right", "blueprint_id": "small-shed"})
    wood = next(item for item in quote["requirements"] if item["kind"] == "inventory")
    assert wood["available"] == 3.0
    with pytest.raises(ValueError, match="equipment"):
        _dispatch(kernel, "start", {"right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": quote["quote_id"]}, "bound-start")
