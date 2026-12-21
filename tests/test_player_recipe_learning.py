"""Public recipe knowledge converges on the existing Rules ownership ledger."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel
from world_engine.turn_router import TurnRouter

START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _turn(
    engine: WorldEngine,
    capability: str,
    parameters: dict[str, Any],
    key: str,
    *,
    actor_id: str = "hero",
    mode: str = "execute",
) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        mode=mode,
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Recipe learning", START.isoformat())
    engine.upsert_location("c", "library", "Library")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="library")
    engine.upsert_character("c", "other", "Other", hp=10, max_hp=10, location="library")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    for item_id in ("grain", "bread", "porridge", "secret"):
        engine.save_item_def("c", item_id, item_id.title())
    with engine._write_db() as db:
        EconomyKernel(engine)._set_inventory_qty_db(
            db, "c", "character", "hero", "grain", 4
        )
    _recipe(
        engine,
        "bread",
        output_id="bread",
        player_craftable=True,
        knowledge_rule_object_id="knowledge-bread",
    )
    _recipe(engine, "porridge", output_id="porridge", player_craftable=True)
    _recipe(
        engine,
        "secret",
        output_id="secret",
        player_craftable=False,
        knowledge_rule_object_id="knowledge-secret",
    )
    _fact(engine, "fact.bread")
    rules = RulesKernel(engine)
    rules.define_object(
        "c",
        "knowledge-bread",
        "Bread recipe",
        "other",
        source="authored_recipe_knowledge",
        source_ref="fact.bread",
        tags=["recipe_knowledge", "recipe:bread"],
    )
    rules.define_object(
        "c",
        "knowledge-secret",
        "Secret recipe",
        "other",
        source="authored_recipe_knowledge",
        source_ref="fact.bread",
        tags=["recipe_knowledge", "recipe:secret"],
    )
    _book(engine, "bread-book", "fact.bread")
    return engine


def _recipe(
    engine: WorldEngine,
    recipe_id: str,
    *,
    output_id: str,
    player_craftable: bool,
    knowledge_rule_object_id: str | None = None,
) -> None:
    metadata: dict[str, Any] = {"player_craftable": player_craftable}
    if knowledge_rule_object_id is not None:
        metadata["knowledge_rule_object_id"] = knowledge_rule_object_id
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c',?,'craft','{"grain":1}',?,1,NULL,10,0.25,NULL,?,?)""",
            (
                recipe_id,
                output_id,
                engine._dumps(metadata),
                engine._now(),
            ),
        )


def _fact(engine: WorldEngine, fact_id: str) -> None:
    with engine._write_db() as db:
        router = TurnRouter(engine)
        router._upsert_entity_db(
            db,
            "c",
            "location",
            "library",
            "Library",
            source_table="locations",
        )
        now = engine._now()
        db.execute(
            """INSERT INTO we4_facts(
                   campaign_id,fact_id,subject_key,predicate,object_type,
                   object_value_json,confidence,status,provenance_json,
                   created_at,updated_at)
               VALUES('c',?,'location:library','contains_recipe','literal',
                      '{"value":"bread"}',1,'active','{}',?,?)""",
            (fact_id, now, now),
        )


def _book(
    engine: WorldEngine,
    target_id: str,
    fact_id: str,
    *,
    belief_status: str = "believes",
) -> None:
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO player_discovery_targets(
                   campaign_id,id,location_id,target_kind,availability,
                   actions_json,public_title,public_summary,readable_text,
                   check_policy_json,linked_fact_id,belief_status,
                   belief_confidence,claim_kind,created_at,updated_at)
               VALUES('c',?,'library','document','public','["read"]',
                      'Cookbook','A readable cookbook.','Mix and bake.',
                      '{}',?,?,1,'recipe_source',?,?)""",
            (target_id, fact_id, belief_status, engine._now(), engine._now()),
        )


def _recipe_option(
    engine: WorldEngine,
    recipe_id: str,
    key: str,
    *,
    actor_id: str = "hero",
) -> dict[str, Any]:
    result = _turn(
        engine,
        "player.crafting.interact",
        {"action": "options"},
        key,
        actor_id=actor_id,
    )
    return next(
        row
        for row in result["steps"][0]["result"]["recipes"]
        if row["recipe_id"] == recipe_id
    )


def _owns(engine: WorldEngine, actor_id: str, object_id: str) -> dict[str, Any] | None:
    with engine._db() as db:
        row = db.execute(
            """SELECT source,metadata_json,granted_at FROM rule_actor_objects
               WHERE campaign_id='c' AND actor_kind='character'
                 AND actor_id=? AND object_id=?""",
            (actor_id, object_id),
        ).fetchone()
        return dict(row) if row is not None else None


def _qty(engine: WorldEngine, actor_id: str, item_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._inventory_qty_db(
            db, "c", "character", actor_id, item_id
        )


def test_public_book_read_learns_only_authored_public_recipe_and_survives_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "book-recipe.sqlite3"
    engine = _world(path)

    gated = _recipe_option(engine, "bread", "options-before-read")
    assert gated["available"] is False
    assert gated["reason"] == "missing_recipe_knowledge"
    assert gated["knowledge_required"] is True
    assert gated["knowledge_learned"] is False
    assert _recipe_option(engine, "porridge", "legacy-ungated")["available"] is True

    before_plan = engine.get_campaign("c")
    planned = _turn(
        engine,
        "player.discovery.interact",
        {"action": "read", "target_id": "bread-book"},
        "plan-book",
        mode="plan",
    )
    assert planned["status"] == "planned"
    assert engine.get_campaign("c") == before_plan
    assert _owns(engine, "hero", "knowledge-bread") is None

    read = _turn(
        engine,
        "player.discovery.interact",
        {"action": "read", "target_id": "bread-book"},
        "read-book",
    )
    assert read["status"] == "completed", read
    read_result = read["steps"][0]["result"]
    assert read_result["learned_recipe_ids"] == ["bread"]
    assert read_result["duration_minutes"] == 0
    assert read["action_time"]["entries"][0]["applied_minutes"] == 0
    assert engine.get_campaign("c")["world_time"] == before_plan["world_time"]
    grant = _owns(engine, "hero", "knowledge-bread")
    assert grant is not None
    assert grant["source"] == "player_discovery_read"
    assert _owns(engine, "hero", "knowledge-secret") is None

    reopened = WorldEngine(path)
    replay = _turn(
        reopened,
        "player.discovery.interact",
        {"action": "read", "target_id": "bread-book"},
        "read-book",
    )
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"]["learned_recipe_ids"] == ["bread"]
    assert _recipe_option(reopened, "bread", "options-after-read")["available"] is True
    option_ids = {
        row["recipe_id"]
        for row in _turn(
            reopened,
            "player.crafting.interact",
            {"action": "options"},
            "public-recipes-only",
        )["steps"][0]["result"]["recipes"]
    }
    assert option_ids == {"bread", "porridge"}

    # Learning does not bypass the existing physical workshop/tool gates.
    with reopened._write_db() as db:
        row = db.execute(
            "SELECT metadata_json FROM recipes WHERE campaign_id='c' AND id='bread'"
        ).fetchone()
        metadata = reopened._loads(row["metadata_json"])
        metadata["required_tool_item_id"] = "knife"
        db.execute(
            "UPDATE recipes SET station_tag='kitchen',metadata_json=? WHERE campaign_id='c' AND id='bread'",
            (reopened._dumps(metadata),),
        )
    assert _recipe_option(reopened, "bread", "needs-station")["available"] is False
    reopened.upsert_location("c", "library", "Library kitchen", tags=["kitchen"])
    assert _recipe_option(reopened, "bread", "needs-tool")["available"] is False
    reopened.save_item_def("c", "knife", "Kitchen knife")
    from world_engine.equipment import EquipmentKernel

    equipment = EquipmentKernel(reopened)
    equipment.define_item_profile("c", "knife", durability_max=4, enabled=True)
    reopened.set_inventory_item("c", "character", "hero", "knife", 1)
    with reopened._write_db() as db:
        equipment._bind_unit_db(
            db,
            "c",
            "character",
            "hero",
            "knife",
            "recipe-knife",
            equipment._profile_db(db, "c", "knife"),
            None,
        )
    assert _recipe_option(reopened, "bread", "ready-to-cook")["available"] is True

    before_craft = datetime.fromisoformat(reopened.get_campaign("c")["world_time"])
    crafted = _turn(
        reopened,
        "player.crafting.interact",
        {"action": "craft", "recipe_id": "bread"},
        "craft-learned-bread",
    )
    assert crafted["status"] == "completed", crafted
    assert crafted["steps"][0]["result"]["recipe_id"] == "bread"
    assert datetime.fromisoformat(reopened.get_campaign("c")["world_time"]) == (
        before_craft + timedelta(minutes=15)
    )
    assert (_qty(reopened, "hero", "grain"), _qty(reopened, "hero", "bread")) == (
        3.0,
        1.0,
    )

    with reopened._write_db() as db:
        db.execute(
            """UPDATE save_slots SET active_character_id='other'
               WHERE campaign_id='c' AND status='active'"""
        )
    other = _recipe_option(reopened, "bread", "other-options", actor_id="other")
    assert other["available"] is False
    assert other["reason"] == "missing_recipe_knowledge"
    assert _owns(reopened, "other", "knowledge-bread") is None


def test_existing_public_teaching_unlocks_same_recipe_gate_without_source_overwrite(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "teacher-recipe.sqlite3")
    engine.upsert_npc("c", "teacher", "Teacher", hp=10, max_hp=10, location="library")
    rules = RulesKernel(engine)
    rules.grant_object(
        "c",
        "npc",
        "teacher",
        "knowledge-bread",
        source="professional_practice",
    )
    TrainingKernel(engine).save_offering(
        "c",
        "bread-lesson",
        educator_id="teacher",
        location_id="library",
        rule_object_id="knowledge-bread",
        required_minutes=1,
        session_minutes=1,
        currency_key="gold",
        price=1,
        waiver_policy_id="library-lesson",
        waiver_source_id="library-charter",
        waiver_reason="public recipe instruction",
    )

    offers = _turn(
        engine,
        "institutions.interact",
        {"action": "training_offerings"},
        "recipe-lessons",
    )
    assert [
        row["rule_object_id"] for row in offers["steps"][0]["result"]["offerings"]
    ] == ["knowledge-bread"]
    started = _turn(
        engine,
        "institutions.interact",
        {
            "action": "start_teaching",
            "offering_id": "bread-lesson",
            "payment_mode": "waived",
        },
        "start-recipe-lesson",
    )
    assert started["status"] == "completed", started
    advanced = _turn(
        engine,
        "world.advance",
        {"minutes": 1},
        "complete-recipe-lesson",
    )
    assert advanced["status"] == "completed", advanced
    grant_before_read = _owns(engine, "hero", "knowledge-bread")
    assert grant_before_read is not None
    assert grant_before_read["source"] == "institution_teaching"
    assert _recipe_option(engine, "bread", "options-after-teacher")["available"] is True

    read = _turn(
        engine,
        "player.discovery.interact",
        {"action": "read", "target_id": "bread-book"},
        "read-after-teacher",
    )
    assert read["status"] == "completed", read
    assert "learned_recipe_ids" not in read["steps"][0]["result"]
    assert _owns(engine, "hero", "knowledge-bread") == grant_before_read


def test_retracted_or_doubted_book_fact_never_grants_recipe_knowledge(
    tmp_path: Path,
) -> None:
    retracted = _world(tmp_path / "retracted-recipe.sqlite3")
    with retracted._write_db() as db:
        db.execute(
            "UPDATE we4_facts SET status='retracted' WHERE campaign_id='c' AND fact_id='fact.bread'"
        )
    read_retracted = _turn(
        retracted,
        "player.discovery.interact",
        {"action": "read", "target_id": "bread-book"},
        "read-retracted-book",
    )
    assert read_retracted["status"] == "completed", read_retracted
    assert "learned_recipe_ids" not in read_retracted["steps"][0]["result"]
    assert _owns(retracted, "hero", "knowledge-bread") is None

    doubted = _world(tmp_path / "doubted-recipe.sqlite3")
    with doubted._write_db() as db:
        db.execute(
            """UPDATE player_discovery_targets SET belief_status='doubts'
               WHERE campaign_id='c' AND id='bread-book'"""
        )
    read_doubted = _turn(
        doubted,
        "player.discovery.interact",
        {"action": "read", "target_id": "bread-book"},
        "read-doubted-book",
    )
    assert read_doubted["status"] == "completed", read_doubted
    assert "learned_recipe_ids" not in read_doubted["steps"][0]["result"]
    assert _owns(doubted, "hero", "knowledge-bread") is None


def test_deleted_or_retagged_recipe_knowledge_gate_fails_closed(
    tmp_path: Path,
) -> None:
    for mutation in ("delete", "retag"):
        engine = _world(tmp_path / f"{mutation}-knowledge.sqlite3")
        RulesKernel(engine).grant_object(
            "c",
            "character",
            "hero",
            "knowledge-bread",
            source="test_authored_knowledge",
        )
        assert (
            _recipe_option(engine, "bread", f"{mutation}-options-before")["available"]
            is True
        )
        before = engine.get_campaign("c")
        before_stock = (_qty(engine, "hero", "grain"), _qty(engine, "hero", "bread"))

        with engine._write_db() as db:
            if mutation == "delete":
                db.execute(
                    "DELETE FROM rule_objects WHERE campaign_id='c' AND id='knowledge-bread'"
                )
            else:
                db.execute(
                    """UPDATE rule_objects SET tags_json='[\"recipe_knowledge\"]'
                       WHERE campaign_id='c' AND id='knowledge-bread'"""
                )

        options = _turn(
            engine,
            "player.crafting.interact",
            {"action": "options"},
            f"{mutation}-options-after",
        )
        assert "bread" not in {
            row["recipe_id"] for row in options["steps"][0]["result"]["recipes"]
        }
        denied = _turn(
            engine,
            "player.crafting.interact",
            {"action": "craft", "recipe_id": "bread"},
            f"{mutation}-craft",
        )
        assert denied["steps"][0]["error"]["stage"] == "availability"
        assert engine.get_campaign("c") == before
        assert (_qty(engine, "hero", "grain"), _qty(engine, "hero", "bread")) == (
            before_stock
        )
