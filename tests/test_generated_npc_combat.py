from __future__ import annotations

from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.item_policies import ItemPolicyKernel
from world_engine.procedural import repair_generated_interactions_db
from world_engine.rules import RulesKernel


def _promoted_world(path: Path, namespace: str = "npcfight") -> tuple[WorldEngine, dict]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Generated NPC combat")
    engine.set_simulation_seed("c", 1701)
    staged = engine.stage_generated_world(
        "c", "generated", "npc-combat-seed", namespace=namespace,
        mode="bootstrap", expected_revision=engine.get_campaign("c")["revision"],
    )
    assert engine.author_validate("c", "generated")["valid"]
    assert engine.author_dry_run("c", "generated", days=1)["passed"]
    assert engine.author_promote("c", "generated")["status"] == "promoted"
    return engine, staged["generation"]["payload"]


def test_generated_promotion_gives_each_npc_an_owned_unarmed_baseline(tmp_path: Path) -> None:
    engine, payload = _promoted_world(tmp_path / "owned.sqlite3")
    rules = RulesKernel(engine)

    seen: set[str] = set()
    for npc in payload["npcs"]:
        actor_rules = rules.get_actor_rules("c", "npc", npc["id"])
        generated = [
            row for row in actor_rules["objects"]
            if row["grant_source"] == "generated_npc_combat"
        ]
        assert len(generated) == 1
        activity = next(
            row for row in actor_rules["activities"]
            if row["object_id"] == generated[0]["id"]
        )
        assert activity["name"] == "Basic Unarmed Strike"
        assert activity["attack"] == {"ability": "str", "proficient": False}
        assert activity["damage"] == [{"formula": "1", "type": "bludgeoning"}]
        assert activity["targeting"] == {
            "mode": "single", "max_targets": 1, "range_cells": 1,
        }
        assert "unarmed" in activity["tags"]
        assert activity["id"] not in seen
        seen.add(activity["id"])


def test_generated_npc_baseline_resolves_through_rules_without_equipment(tmp_path: Path) -> None:
    engine, payload = _promoted_world(tmp_path / "resolve.sqlite3", "resolve")
    npc_id = payload["npcs"][0]["id"]
    character_id = payload["characters"][0]["id"]
    location = engine.get_npc("c", npc_id)["location"]
    # The generated character may start elsewhere; trusted setup moves it into
    # this focused mechanics witness without granting either actor anything.
    engine.move_actor("c", "character", character_id, location)
    object_id, activity_id = RulesKernel._generated_npc_combat_ids("resolve", npc_id)
    combat = engine.start_combat(
        "c", "fight", location,
        [{"kind": "npc", "id": npc_id}, {"kind": "character", "id": character_id}],
        positions=[
            {"kind": "npc", "id": npc_id, "x": 0, "y": 0},
            {"kind": "character", "id": character_id, "x": 1, "y": 0},
        ],
    )
    if combat["current_turn"]["id"] != npc_id:
        combat = engine.next_turn("c", "fight")
    assert combat["current_turn"]["id"] == npc_id

    resolved = RulesKernel(engine).resolve_activity(
        "c", activity_id, "npc", npc_id,
        targets=[{"kind": "character", "id": character_id}], combat_id="fight",
    )
    assert resolved["activity"]["object_id"] == object_id
    assert resolved["action_economy"] == {
        "activation": "action", "spent": True, "combat_id": "fight",
    }
    assert resolved["consumption"] == []
    if resolved["results"][0]["hit"]:
        assert resolved["results"][0]["damage"]["applied_total"] == 1


def test_repair_is_idempotent_and_preserves_an_owned_custom_attack(tmp_path: Path) -> None:
    engine, payload = _promoted_world(tmp_path / "repair.sqlite3", "repair")
    npc_id = payload["npcs"][0]["id"]
    rules = RulesKernel(engine)
    with engine._write_db() as db:
        same = rules._install_generated_npc_combat_db(db, "c", npc_id, "repair")
    assert same["status"] == "unchanged"
    assert same["reason"] == "baseline_present"

    baseline_object, _ = rules._generated_npc_combat_ids("repair", npc_id)
    with engine._write_db() as db:
        db.execute(
            "DELETE FROM rule_objects WHERE campaign_id='c' AND id=?",
            (baseline_object,),
        )
    rules.define_object("c", "custom_claw", "Authored Claw", "monster_feature")
    rules.define_activity(
        "c", "custom_claw_attack", "Authored Claw", "attack",
        object_id="custom_claw", attack={"ability": "str", "proficient": False},
        damage=[{"formula": "2", "type": "slashing"}],
        targeting={"mode": "single", "range_cells": 1},
    )
    rules.grant_object("c", "npc", npc_id, "custom_claw", source="authored")
    with engine._write_db() as db:
        preserved = rules._install_generated_npc_combat_db(db, "c", npc_id, "repair")
    assert preserved == {
        "status": "unchanged",
        "reason": "owned_offensive_activity_present",
        "npc_id": npc_id,
        "activity_id": "custom_claw_attack",
    }
    assert rules.get_actor_rules("c", "npc", npc_id)["activities"][0]["id"] == "custom_claw_attack"


def test_repair_rejects_tampered_baseline_level(tmp_path: Path) -> None:
    engine, payload = _promoted_world(tmp_path / "tampered.sqlite3", "tampered")
    npc_id = payload["npcs"][0]["id"]
    rules = RulesKernel(engine)
    object_id, _ = rules._generated_npc_combat_ids("tampered", npc_id)
    with engine._write_db() as db:
        db.execute(
            "UPDATE rule_objects SET level=9 WHERE campaign_id='c' AND id=?",
            (object_id,),
        )
        with pytest.raises(ValueError, match="generated NPC combat collision"):
            rules._install_generated_npc_combat_db(db, "c", npc_id, "tampered")


def test_nested_namespace_prefix_is_not_generation_ownership(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "nested.sqlite3")
    engine.ensure_campaign("c", "Nested namespace")
    engine.upsert_npc(
        "c", "outer__inner__npc_01", "Foreign Generated NPC",
    )
    with engine._write_db() as db:
        result = RulesKernel(engine)._install_generated_npc_combat_db(
            db, "c", "outer__inner__npc_01", "outer"
        )
    assert result == {
        "status": "not_eligible",
        "reason": "generated_identity_not_proven",
        "npc_id": "outer__inner__npc_01",
    }


def test_repair_rejects_unsupported_body_plan_without_grant(tmp_path: Path) -> None:
    engine, payload = _promoted_world(tmp_path / "body.sqlite3", "body")
    npc_id = payload["npcs"][0]["id"]
    rules = RulesKernel(engine)
    object_id, _ = rules._generated_npc_combat_ids("body", npc_id)
    with engine._write_db() as db:
        db.execute("DELETE FROM rule_objects WHERE campaign_id='c' AND id=?", (object_id,))
        ItemPolicyKernel(engine).configure_actor_profile_db(
            db, "c", "npc", npc_id, body_tags=["quadruped"],
            slot_capacities={}, manipulators={"mouth": 1},
            diet={"accepted_item_tags": ["consumable"]},
        )
        result = rules._install_generated_npc_combat_db(db, "c", npc_id, "body")
    assert result == {
        "status": "not_eligible", "reason": "unsupported_body_plan", "npc_id": npc_id,
    }
    assert rules.get_actor_rules("c", "npc", npc_id)["activities"] == []


def test_generated_npc_combat_collision_aborts_promotion(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "collision.sqlite3")
    engine.ensure_campaign("c", "Collision")
    engine.set_simulation_seed("c", 1701)
    staged = engine.stage_generated_world(
        "c", "generated", "npc-combat-seed", namespace="collision",
        mode="bootstrap", expected_revision=engine.get_campaign("c")["revision"],
    )
    assert engine.author_validate("c", "generated")["valid"]
    assert engine.author_dry_run("c", "generated", days=1)["passed"]
    npc_id = staged["generation"]["payload"]["npcs"][0]["id"]
    object_id, _ = RulesKernel._generated_npc_combat_ids("collision", npc_id)
    RulesKernel(engine).define_object("c", object_id, "Occupied", "other")
    revision = engine.get_campaign("c")["revision"]

    with pytest.raises(ValueError, match="generated NPC combat collision"):
        engine.author_promote("c", "generated")

    assert engine.get_campaign("c")["revision"] == revision
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM npcs WHERE campaign_id='c'"
        ).fetchone()[0] == 0


def test_repair_profiles_only_proven_generated_humanoid_service_provider(tmp_path: Path) -> None:
    engine, payload = _promoted_world(tmp_path / "provider.sqlite3", "provider")
    donor_id = payload["npcs"][0]["id"]
    donor = engine.get_npc("c", donor_id)
    provider_id = "provider__npc_provider_01"
    with engine._write_db() as db:
        ItemPolicyKernel(engine).configure_actor_profile_db(
            db, "c", "npc", donor_id, body_tags=["humanoid"],
            slot_capacities={"feet": 2, "hands": 2, "head": 1, "torso": 1},
            manipulators={"hand": 2, "mouth": 1},
            diet={"accepted_item_tags": ["consumable"]},
        )
        # Reproduce an earlier repair-created provider: deterministic provenance,
        # but no actor profile, body-plan tag, or archetype binding.
        db.execute(
            "DELETE FROM npcs WHERE campaign_id='c' AND id=?", (provider_id,)
        )
        db.execute(
            """INSERT INTO npcs(
                   campaign_id,id,name,hp,max_hp,ac,location,faction_id,attitude,
                   stats_json,conditions_json,beliefs_json,goals_json,routine_json,
                   memory_json,importance,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "c", provider_id, "Existing Provider", 8, 8, 10,
                donor["location"], donor["faction_id"], 0,
                engine._dumps({
                    "generated_namespace": "provider",
                    "interaction_seed_version": 1,
                    "provider_roles": ["market"],
                }),
                "[]", "[]", "[]", "{}", "[]", "supporting", engine._now(),
            ),
        )

        repaired = repair_generated_interactions_db(engine, db, "c")
        installed = RulesKernel(engine)._install_generated_npc_combat_db(
            db, "c", provider_id, "provider"
        )

    assert repaired["providers_profiled"] == 1
    assert installed["status"] == "installed"
    provider = engine.get_npc("c", provider_id)
    assert provider["archetype_id"] == "provider__archetype_citizen"
    assert provider["stats"]["body_plan"] == "humanoid"
    with engine._db() as db:
        profile = ItemPolicyKernel(engine).get_item_actor_profile_db(
            db, "c", "npc", provider_id
        )
    assert profile is not None
    assert profile["body_tags"] == ["humanoid"]
