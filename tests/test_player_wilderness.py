from __future__ import annotations

import pytest

from world_engine import WorldEngine
from world_engine.player_wilderness import PlayerWildernessKernel, WildernessError
from world_engine.simulation import SimulationKernel


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "wilderness.sqlite3")
    engine.ensure_campaign("c", "Wilderness", "2026-01-01T00:00:00+00:00")
    engine.upsert_location("c", "woods", "Woods", tags=["wilderness", "forest"])
    engine.upsert_character("c", "hero", "Hero", location="woods", hp=10, max_hp=10)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    engine.save_item_def("c", "berries", "Berries", tags=["resource", "food"])
    engine.save_resource_node(
        "c", "berry_patch", "woods", "berries", qty=3, qty_max=5, regen_per_day=0,
        metadata={"wilderness_observable": True},
    )
    return engine


def _inventory(engine: WorldEngine) -> float:
    return next(
        (float(row["qty"]) for row in engine.get_inventory_items("c", "character", "hero") if row["item_id"] == "berries"),
        0.0,
    )


def _node_qty(engine: WorldEngine) -> float:
    with engine._db() as db:
        return float(db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='berry_patch'"
        ).fetchone()["qty"])


def _turn(
    engine: WorldEngine, parameters: dict, key: str, *, mode: str = "execute"
) -> dict:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key=key,
        mode=mode,
        intents=[{
            "intent_id": key,
            "capability": "player.wilderness.interact",
            "parameters": parameters,
        }],
    )


def _knowledge_journal(
    engine: WorldEngine, key: str, *, actor_id: str = "hero"
) -> dict:
    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
        intents=[{
            "intent_id": key,
            "capability": "player.knowledge.interact",
            "parameters": {"action": "journal"},
        }],
    )
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def test_options_are_read_only_and_observe_then_forage_transfers_real_stock(tmp_path):
    engine = _engine(tmp_path)
    wilderness = PlayerWildernessKernel(engine)
    before = engine.get_campaign("c")

    options = wilderness.options("c", actor_id="hero")
    assert options["forage_duration_minutes"] == 60
    assert options["targets"] == [{
        "target_kind": "resource_node", "target_id": "berry_patch", "item_id": "berries",
        "name": "Berries", "available_qty": 3.0, "capacity": 5.0, "methods": ["forage"],
    }]
    with engine._db() as db:
        # Schema installation may be startup-owned after shared integration;
        # options itself must not create actor knowledge.
        assert db.execute(
            "SELECT COUNT(*) FROM player_wilderness_discoveries WHERE campaign_id='c'"
        ).fetchone()[0] == 0
    assert engine.get_campaign("c") == before

    observed = wilderness.observe("c", actor_id="hero")
    discovery_id = observed["discoveries"][0]["discovery_id"]
    result = wilderness.forage("c", actor_id="hero", discovery_id=discovery_id, qty=2, execution_key="forage-one")
    assert result["duration_minutes"] == 60
    assert result["remaining_qty"] == 1.0
    assert _inventory(engine) == 2.0
    assert engine.get_campaign("c")["world_time"] == "2026-01-01T01:00:00+00:00"
    assert _node_qty(engine) == 1.0

    reopened = WorldEngine(engine.db_path)
    replay = PlayerWildernessKernel(reopened).forage(
        "c", actor_id="hero", discovery_id=discovery_id, qty=2, execution_key="forage-one"
    )
    assert replay["idempotent_replay"] is True
    assert _inventory(reopened) == 2.0
    assert _node_qty(reopened) == 1.0


def test_unavailable_stock_rolls_back_time_inventory_and_execution_receipt(tmp_path):
    engine = _engine(tmp_path)
    wilderness = PlayerWildernessKernel(engine)
    discovery_id = wilderness.observe("c", actor_id="hero")["discoveries"][0]["discovery_id"]
    before_campaign = engine.get_campaign("c")
    with pytest.raises(WildernessError, match="no longer has") as exc:
        wilderness.forage("c", actor_id="hero", discovery_id=discovery_id, qty=4, execution_key="too-much")
    assert exc.value.code == "WILDERNESS_STOCK_UNAVAILABLE"
    assert engine.get_campaign("c") == before_campaign
    assert _inventory(engine) == 0.0
    assert _node_qty(engine) == 3.0
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM player_wilderness_executions WHERE campaign_id='c'").fetchone()[0] == 0


def test_generated_resource_shape_is_eligible_without_creating_wildlife(tmp_path):
    engine = WorldEngine(tmp_path / "generated-wilderness.sqlite3")
    engine.ensure_campaign("c", "Generated", "2026-01-01T00:00:00+00:00")
    engine.upsert_location("c", "march", "Green March", tags=["procedural", "forest"])
    engine.upsert_character("c", "hero", "Hero", location="march", hp=10, max_hp=10)
    engine.save_item_def("c", "generated__item_herbs", "Medicinal Herbs", tags=["resource", "generated"])
    engine.save_resource_node(
        "c", "generated_herbs", "march", "generated__item_herbs", qty=5, qty_max=10, regen_per_day=1,
        metadata={"generated_namespace": "generated"},
    )
    options = PlayerWildernessKernel(engine).options("c", actor_id="hero")
    assert [target["target_id"] for target in options["targets"]] == ["generated_herbs"]
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM npcs WHERE campaign_id='c'").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM resource_nodes WHERE campaign_id='c'").fetchone()[0] == 1


@pytest.mark.parametrize(
    "restricted_metadata",
    [
        {"wilderness_observable": True, "visibility": "private"},
        {"wilderness_observable": True, "hidden": 1},
    ],
)
def test_explicitly_private_or_numeric_hidden_node_is_not_discovered(
    tmp_path, restricted_metadata
):
    engine = _engine(tmp_path)
    engine.save_resource_node(
        "c", "berry_patch", "woods", "berries", qty=3, qty_max=5,
        regen_per_day=0, metadata=restricted_metadata,
    )
    kernel = PlayerWildernessKernel(engine)
    assert kernel.options("c", actor_id="hero")["targets"] == []
    assert kernel.observe("c", actor_id="hero")["discoveries"] == []


def test_wildlife_observation_requires_explicit_visible_authored_creature(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "wolf", "Wolf", location="woods", stats={"wilderness_creature": True})
    engine.upsert_npc("c", "secret_wolf", "Secret Wolf", location="woods", stats={"wilderness_creature": True, "hidden": True})
    engine.upsert_npc("c", "person", "Wolf the Miller", location="woods")
    before = engine.get_campaign("c")
    assert PlayerWildernessKernel(engine).options("c", actor_id="hero")["visible_creatures"] == [
        {"npc_id": "wolf", "name": "Wolf"},
    ]
    assert engine.get_campaign("c") == before


def test_public_wildlife_observation_enters_actor_journal_and_survives_reopen(
    tmp_path,
):
    engine = _engine(tmp_path)
    engine.upsert_location("c", "marsh", "Marsh", tags=["wilderness"])
    engine.upsert_character(
        "c", "other", "Other", location="woods", hp=10, max_hp=10
    )
    engine.ensure_campaign("foreign", "Foreign", "2026-01-01T00:00:00+00:00")
    engine.upsert_location("foreign", "woods", "Foreign Woods")
    engine.upsert_npc(
        "foreign", "foreign_otter", "FOREIGN-CAMPAIGN-OTTER-CANARY",
        location="woods", stats={"wilderness_creature": True},
    )
    engine.upsert_npc(
        "c", "otter", "River Otter", location="woods",
        stats={"wilderness_creature": True, "visibility": "\tVISIBLE\n"},
    )
    engine.upsert_npc(
        "c", "hidden_otter", "HIDDEN-OTTER-CANARY", location="woods",
        stats={"wilderness_creature": True, "visibility": "public", "hidden": 1},
    )
    engine.upsert_npc(
        "c", "remote_otter", "REMOTE-OTTER-CANARY", location="marsh",
        stats={"wilderness_creature": True, "visibility": "public"},
    )
    engine.upsert_npc(
        "c", "dead_otter", "DEAD-OTTER-CANARY", location="woods", hp=0,
        max_hp=4,
        stats={"wilderness_creature": True, "visibility": "public"},
    )
    before = engine.get_campaign("c")

    options = _turn(engine, {"action": "options"}, "wildlife-options")
    assert options["steps"][0]["result"]["visible_creatures"] == [
        {"npc_id": "otter", "name": "River Otter"}
    ]
    planned = _turn(
        engine, {"action": "observe_wildlife"}, "wildlife-plan", mode="plan"
    )
    assert planned["status"] == "planned", planned
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_facts WHERE campaign_id='c' AND predicate='observed_wilderness_creature'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='wilderness_wildlife_observed'"
        ).fetchone()[0] == 0

    observed_turn = _turn(
        engine, {"action": "observe_wildlife"}, "wildlife-observe"
    )
    assert observed_turn["status"] == "completed", observed_turn
    observed = observed_turn["steps"][0]["result"]
    expected_memory = {
        "npc_id": "otter",
        "name": "River Otter",
        "location_id": "woods",
        "observed_at": before["world_time"],
    }
    assert observed["visible_creatures"] == [
        {"npc_id": "otter", "name": "River Otter"}
    ]
    assert observed["observations"] == [expected_memory]
    assert observed["observations_created"] == 1
    assert observed_turn["action_time"]["entries"][0]["applied_minutes"] == 0
    assert engine.get_campaign("c")["world_time"] == before["world_time"]
    assert engine.get_campaign("c")["revision"] == before["revision"] + 1

    journal = _knowledge_journal(engine, "wildlife-journal")
    entry = next(
        item for item in journal["entries"]
        if item["predicate"] == "observed_wilderness_creature"
    )
    assert entry["subject_key"] == "character:hero"
    assert entry["belief_value"] == expected_memory
    assert entry["acquired_world_time"] == before["world_time"]
    assert "HIDDEN-OTTER-CANARY" not in str(journal)
    assert "REMOTE-OTTER-CANARY" not in str(journal)
    assert "DEAD-OTTER-CANARY" not in str(journal)
    assert "FOREIGN-CAMPAIGN-OTTER-CANARY" not in str(journal)

    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="other", activate=True
    )
    other_journal = _knowledge_journal(
        engine, "wildlife-journal-other", actor_id="other"
    )
    assert not any(
        item["predicate"] == "observed_wilderness_creature"
        for item in other_journal["entries"]
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )

    with engine._write_db() as db:
        db.execute(
            "UPDATE npcs SET location='marsh' WHERE campaign_id='c' AND id='otter'"
        )
    historical = _knowledge_journal(engine, "wildlife-journal-after-move")
    historical_entry = next(
        item for item in historical["entries"]
        if item["predicate"] == "observed_wilderness_creature"
    )
    assert historical_entry["belief_value"] == expected_memory

    with engine._db() as db:
        claim = db.execute(
            """SELECT authority,principal_scope_type,principal_kind,principal_id,sensitivity
                 FROM knowledge_claims
                WHERE campaign_id='c' AND predicate='observed_wilderness_creature'"""
        ).fetchone()
        event = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json
                 FROM events
                WHERE campaign_id='c' AND event_type='wilderness_wildlife_observed'"""
        ).fetchone()
        assert tuple(claim) == (
            "PLAYER_KNOWLEDGE", "ENTITY", "character", "hero", "PRIVATE"
        )
        assert tuple(event)[:4] == ("PRIVATE", "ENTITY", "character", "hero")
        assert engine._loads(event["payload_json"]) == {
            "observations": [expected_memory]
        }
        assert db.execute(
            """SELECT COUNT(*) FROM knowledge_claims
                WHERE campaign_id='c' AND predicate='observed_wilderness_creature'
                  AND authority='WORLD_TRUTH'"""
        ).fetchone()[0] == 0

    reopened = WorldEngine(engine.db_path)
    reopened_journal = _knowledge_journal(reopened, "wildlife-journal-reopened")
    reopened_entries = [
        item for item in reopened_journal["entries"]
        if item["predicate"] == "observed_wilderness_creature"
    ]
    assert len(reopened_entries) == 1
    assert reopened_entries[0]["belief_value"] == expected_memory


def test_wildlife_observation_repeat_and_turn_replay_do_not_duplicate(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc(
        "c", "owl", "Owl", location="woods",
        stats={"wilderness_creature": True},
    )
    first = _turn(engine, {"action": "observe_wildlife"}, "observe-owl")
    assert first["steps"][0]["result"]["observations_created"] == 1
    after_first = engine.get_campaign("c")

    replay = _turn(engine, {"action": "observe_wildlife"}, "observe-owl")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == first["steps"][0]["result"]
    repeat = _turn(engine, {"action": "observe_wildlife"}, "observe-owl-again")
    assert repeat["steps"][0]["result"]["observations_created"] == 0
    assert repeat["steps"][0]["result"]["observations"] == []
    assert repeat["steps"][0]["result"]["revision"] is None
    assert engine.get_campaign("c") == after_first

    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_facts WHERE campaign_id='c' AND predicate='observed_wilderness_creature'"
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM we4_beliefs WHERE campaign_id='c' AND fact_id LIKE 'wildlife_seen_%'"
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM knowledge_claims WHERE campaign_id='c' AND predicate='observed_wilderness_creature'"
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='wilderness_wildlife_observed'"
        ).fetchone()[0] == 1


def test_wildlife_observation_failure_rolls_back_memory_event_and_revision(
    tmp_path, monkeypatch
):
    engine = _engine(tmp_path)
    engine.upsert_npc(
        "c", "fox", "Fox", location="woods",
        stats={"wilderness_creature": True},
    )
    from world_engine import observations

    original = observations.record_wildlife_observations_db

    def fail_after_memory(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("injected wildlife memory failure")

    monkeypatch.setattr(
        observations, "record_wildlife_observations_db", fail_after_memory
    )
    before = engine.get_campaign("c")
    failed = _turn(engine, {"action": "observe_wildlife"}, "observe-fox-fail")
    assert failed["steps"][0]["status"] == "failed"
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_facts WHERE campaign_id='c' AND predicate='observed_wilderness_creature'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM we4_beliefs WHERE campaign_id='c' AND fact_id LIKE 'wildlife_seen_%'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM knowledge_claims WHERE campaign_id='c' AND predicate='observed_wilderness_creature'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='wilderness_wildlife_observed'"
        ).fetchone()[0] == 0


@pytest.mark.parametrize(
    ("action", "item_id", "tool_id"),
    [
        ("hunt", "venison", "bow"),
        ("fish", "trout", "rod"),
        ("trap", "rabbit_pelt", "snare"),
    ],
)
def test_public_authored_hunt_fish_and_trap_use_only_finite_resource_nodes(
    tmp_path, action, item_id, tool_id,
):
    """Named wilderness verbs are fixed-method aliases, not NPC damage routes."""
    engine = _engine(tmp_path)
    engine.save_item_def("c", tool_id, tool_id.title(), tags=["tool"])
    engine.save_item_def("c", item_id, item_id.title(), tags=["resource", "food"])
    engine.save_resource_node(
        "c", f"{action}_node", "woods", item_id, qty=2, qty_max=2, regen_per_day=0,
        metadata={
            "wilderness_observable": True,
            "wilderness_methods": [action],
            "wilderness_permitted_actor_ids": ["hero"],
            "wilderness_required_tools": [tool_id],
            "wilderness_labor_minutes": 60,
        },
    )

    options = _turn(engine, {"action": "options"}, f"{action}-options")
    target = next(
        target for target in options["steps"][0]["result"]["targets"]
        if target["target_id"] == f"{action}_node"
    )
    assert target["methods"] == [action]
    observed = _turn(engine, {"action": "observe"}, f"{action}-observe")
    discovery_id = next(
        item["discovery_id"] for item in observed["steps"][0]["result"]["discoveries"]
        if item["target_id"] == f"{action}_node"
    )

    before = engine.get_campaign("c")
    without_tool = _turn(
        engine, {"action": action, "discovery_id": discovery_id, "qty": 1.0},
        f"{action}-missing-tool",
    )
    assert without_tool["steps"][0]["status"] == "failed"
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id=?", (f"{action}_node",)
        ).fetchone()["qty"] == 2.0

    engine.set_inventory_item("c", "character", "hero", tool_id, 1)
    completed = _turn(
        engine, {"action": action, "discovery_id": discovery_id, "qty": 1.0},
        f"{action}-success",
    )
    result = completed["steps"][0]["result"]
    assert result["action"] == action
    assert result["method"] == action
    assert result["item_id"] == item_id
    assert result["remaining_qty"] == 1.0
    assert result["duration_minutes"] == 60
    # Turn idempotency must not remove a second unit of the finite node.
    replay = _turn(
        engine, {"action": action, "discovery_id": discovery_id, "qty": 1.0},
        f"{action}-success",
    )
    assert replay["steps"][0]["result"] == result
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id=?", (f"{action}_node",)
        ).fetchone()["qty"] == 1.0
    assert next(
        row["qty"] for row in engine.get_inventory_items("c", "character", "hero") if row["item_id"] == item_id
    ) == 1.0
    # A discovery is actor-local: the same finite target is not usable after
    # travel, even though the old discovery row still exists in the database.
    engine.upsert_location("c", "road", "Road", tags=["wilderness"])
    engine.move_actor("c", "character", "hero", "road")
    remote = _turn(
        engine, {"action": action, "discovery_id": discovery_id, "qty": 1.0},
        f"{action}-remote",
    )
    assert remote["steps"][0]["status"] == "rejected_by_action_boundary"
    with engine._db() as db:
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id=?", (f"{action}_node",)
        ).fetchone()["qty"] == 1.0


def test_hunt_rejects_visible_wildlife_without_authored_finite_resource_state(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc(
        "c", "deer", "Deer", location="woods",
        stats={"wilderness_creature": True, "visibility": "public"},
    )
    assert _turn(engine, {"action": "observe_wildlife"}, "wildlife-observe")["status"] == "completed"
    before = engine.get_campaign("c")
    rejected = _turn(
        engine, {"action": "hunt", "discovery_id": "deer", "qty": 1.0}, "no-prey-state"
    )
    assert rejected["steps"][0]["status"] == "rejected_by_action_boundary"
    assert engine.get_campaign("c") == before


def test_wilderness_rejects_non_character_actor_before_wildlife_lookup(tmp_path):
    engine = _engine(tmp_path)
    with pytest.raises(WildernessError) as caught:
        PlayerWildernessKernel(engine).dispatch(
            "c", actor_kind="npc", actor_id="wolf", payload={"action": "observe_wildlife"}
        )
    assert caught.value.code == "WILDERNESS_CHARACTER_REQUIRED"


def test_fish_rolls_back_provider_time_stock_inventory_and_receipt_on_post_time_failure(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    engine.save_item_def("c", "trout", "Trout", tags=["resource", "food"])
    engine.save_resource_node(
        "c", "river_pool", "woods", "trout", qty=2, qty_max=2, regen_per_day=0,
        metadata={"wilderness_observable": True, "wilderness_methods": ["fish"]},
    )
    discovery_id = next(
        row["discovery_id"] for row in PlayerWildernessKernel(engine).observe("c", actor_id="hero")["discoveries"]
        if row["target_id"] == "river_pool"
    )
    before = engine.get_campaign("c")

    def move_during_time(_kernel, db, campaign_id, _minutes, **_kwargs):
        db.execute(
            "UPDATE characters SET location='elsewhere' WHERE campaign_id=? AND id='hero'",
            (campaign_id,),
        )

    monkeypatch.setattr(SimulationKernel, "advance_db", move_during_time)
    failed = _turn(
        engine, {"action": "fish", "discovery_id": discovery_id, "qty": 1.0}, "fish-post-time-move"
    )
    assert failed["steps"][0]["status"] == "failed"
    assert engine.get_campaign("c") == before
    with engine._db() as db:
        assert db.execute(
            "SELECT location FROM characters WHERE campaign_id='c' AND id='hero'"
        ).fetchone()["location"] == "woods"
        assert db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='river_pool'"
        ).fetchone()["qty"] == 2.0
        assert db.execute(
            "SELECT COUNT(*) FROM player_wilderness_executions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
    assert all(row["item_id"] != "trout" for row in engine.get_inventory_items("c", "character", "hero"))


def test_reobserve_refreshes_a_materialized_node_that_moved_with_the_actor(tmp_path):
    engine = _engine(tmp_path)
    kernel = PlayerWildernessKernel(engine)
    first = kernel.observe("c", actor_id="hero")
    discovery_id = first["discoveries"][0]["discovery_id"]
    engine.upsert_location("c", "grove", "Grove", tags=["wilderness", "forest"])
    with engine._write_db() as db:
        db.execute(
            "UPDATE characters SET location='grove' WHERE campaign_id='c' AND id='hero'"
        )
        db.execute(
            "UPDATE resource_nodes SET location_id='grove' WHERE campaign_id='c' AND id='berry_patch'"
        )
    refreshed = kernel.observe("c", actor_id="hero")
    assert refreshed["discoveries"][0]["discovery_id"] == discovery_id
    assert refreshed["discoveries_created"] == 0
    assert refreshed["discoveries_refreshed"] == 1
    with engine._db() as db:
        row = db.execute(
            "SELECT location_id FROM player_wilderness_discoveries WHERE campaign_id='c' AND id=?",
            (discovery_id,),
        ).fetchone()
        assert row["location_id"] == "grove"
    assert kernel.forage(
        "c", actor_id="hero", discovery_id=discovery_id, qty=1,
        execution_key="moved-node-forage",
    )["remaining_qty"] == 2.0


def test_post_time_method_revocation_rolls_back_elapsed_time_and_stock(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    kernel = PlayerWildernessKernel(engine)
    discovery_id = kernel.observe("c", actor_id="hero")["discoveries"][0]["discovery_id"]
    before = engine.get_campaign("c")
    original_advance = SimulationKernel.advance_db

    def revoke_after_time(self, db, campaign_id, minutes, **kwargs):
        result = original_advance(self, db, campaign_id, minutes, **kwargs)
        db.execute(
            "UPDATE resource_nodes SET metadata_json=? WHERE campaign_id=? AND id='berry_patch'",
            (engine._dumps({"wilderness_observable": True, "wilderness_methods": ["fish"]}), campaign_id),
        )
        return result

    monkeypatch.setattr(SimulationKernel, "advance_db", revoke_after_time)
    with pytest.raises(WildernessError) as caught:
        kernel.forage(
            "c", actor_id="hero", discovery_id=discovery_id, qty=1,
            execution_key="revoked-method",
        )
    assert caught.value.code == "WILDERNESS_METHOD_UNAVAILABLE"
    assert engine.get_campaign("c") == before
    assert _node_qty(engine) == 3.0
    assert _inventory(engine) == 0.0
    with engine._db() as db:
        metadata = engine._loads(db.execute(
            "SELECT metadata_json FROM resource_nodes WHERE campaign_id='c' AND id='berry_patch'"
        ).fetchone()["metadata_json"])
        assert metadata == {"wilderness_observable": True}
        assert db.execute(
            "SELECT COUNT(*) FROM player_wilderness_executions WHERE campaign_id='c'"
        ).fetchone()[0] == 0


def test_public_turn_options_observe_forage_replay_and_remote_discovery_rejection(tmp_path):
    engine = _engine(tmp_path)
    before = engine.get_campaign("c")
    options = _turn(engine, {"action": "options"}, "public-options")
    assert options["status"] == "completed"
    assert options["steps"][0]["result"]["targets"][0]["target_id"] == "berry_patch"
    assert engine.get_campaign("c") == before

    observed = _turn(engine, {"action": "observe"}, "public-observe")
    discovery_id = observed["steps"][0]["result"]["discoveries"][0]["discovery_id"]
    foraged = _turn(engine, {"action": "forage", "discovery_id": discovery_id, "qty": 2.0}, "public-forage")
    assert foraged["status"] == "completed"
    assert foraged["steps"][0]["result"]["duration_minutes"] == 60
    assert _node_qty(engine) == 1.0
    assert _inventory(engine) == 2.0
    replay = _turn(engine, {"action": "forage", "discovery_id": discovery_id, "qty": 2.0}, "public-forage")
    assert replay["status"] == "completed"
    # Turn-level replay returns the original stable turn receipt; it must not
    # execute the provider a second time.
    assert replay["steps"][0]["result"] == foraged["steps"][0]["result"]
    assert _node_qty(engine) == 1.0

    engine.upsert_location("c", "road", "Road", tags=["wilderness"])
    engine.move_actor("c", "character", "hero", "road")
    remote = _turn(engine, {"action": "forage", "discovery_id": discovery_id, "qty": 1.0}, "remote-forage")
    assert remote["steps"][0]["status"] == "rejected_by_action_boundary"
    assert _node_qty(engine) == 1.0


@pytest.mark.parametrize(
    ("method", "item_id", "tool_id"),
    [
        ("log", "timber", "axe"),
        ("mine", "ore", "pick"),
        ("quarry", "stone", "hammer"),
        ("excavate", "clay", "spade"),
    ],
)
def test_public_harvest_requires_authorized_tool_and_labor_then_persists(
    tmp_path, method, item_id, tool_id,
):
    """The generic harvesting seam supports materialized mining without a bespoke mine system."""
    engine = _engine(tmp_path)
    engine.save_item_def("c", tool_id, tool_id.title(), tags=["tool"])
    engine.save_item_def("c", item_id, item_id.title(), tags=["resource"])
    engine.save_resource_node(
        "c", "harvest_node", "woods", item_id, qty=2, qty_max=2, regen_per_day=1,
        metadata={
            "wilderness_observable": True,
            "wilderness_methods": [method],
            "wilderness_permitted_actor_ids": ["hero"],
            "wilderness_required_tools": [tool_id],
            "wilderness_labor_minutes": 60,
        },
    )
    options = _turn(engine, {"action": "options"}, "mine-options")
    target = next(t for t in options["steps"][0]["result"]["targets"] if t["target_id"] == "harvest_node")
    assert target["methods"] == [method]
    observed = _turn(engine, {"action": "observe"}, "mine-observe")
    discovery = next(
        row["discovery_id"] for row in observed["steps"][0]["result"]["discoveries"]
        if row["target_id"] == "harvest_node"
    )
    missing_tool = _turn(
        engine, {"action": "harvest", "discovery_id": discovery, "method": method, "qty": 1.0}, "harvest-missing-tool"
    )
    assert missing_tool["steps"][0]["status"] == "failed"
    assert _node_qty(engine) == 3.0  # the berry patch remains untouched; ore is checked below
    with engine._db() as db:
        assert db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='harvest_node'").fetchone()["qty"] == 2
    engine.set_inventory_item("c", "character", "hero", tool_id, 1)
    harvested = _turn(
        engine, {"action": "harvest", "discovery_id": discovery, "method": method, "qty": 1.0}, "harvest-success"
    )
    result = harvested["steps"][0]["result"]
    assert result["action"] == "harvest"
    assert result["method"] == method
    assert result["item_id"] == item_id
    assert result["remaining_qty"] == 1.0
    assert result["duration_minutes"] == 60
    reopened = WorldEngine(engine.db_path)
    replay = _turn(
        reopened, {"action": "harvest", "discovery_id": discovery, "method": method, "qty": 1.0}, "harvest-success"
    )
    assert replay["steps"][0]["result"] == result
    with reopened._db() as db:
        node = db.execute("SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='harvest_node'").fetchone()
        event = db.execute("SELECT event_type,payload_json FROM events WHERE campaign_id='c' AND event_type='player_harvest'").fetchone()
    assert node["qty"] == 1.0
    assert reopened._loads(event["payload_json"])["method"] == method


def test_public_forage_simulation_failure_rolls_back_all_wilderness_writes(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    discovery_id = _turn(engine, {"action": "observe"}, "observe-failure")["steps"][0]["result"]["discoveries"][0]["discovery_id"]
    before = engine.get_campaign("c")

    def fail_advance(*_args, **_kwargs):
        raise RuntimeError("injected simulation failure")

    monkeypatch.setattr(SimulationKernel, "advance_db", fail_advance)
    failed = _turn(engine, {"action": "forage", "discovery_id": discovery_id, "qty": 1.0}, "failure-forage")
    assert failed["steps"][0]["status"] == "failed"
    assert engine.get_campaign("c") == before
    assert _node_qty(engine) == 3.0
    assert _inventory(engine) == 0.0
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_wilderness_executions WHERE campaign_id='c'"
        ).fetchone()[0] == 0
