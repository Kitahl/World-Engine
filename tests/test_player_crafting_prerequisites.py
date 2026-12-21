"""Qualification for canonical crafting stations, tools, and training outcomes."""

from __future__ import annotations

from datetime import datetime

import pytest

from world_engine import WorldEngine
from world_engine.equipment import EquipmentKernel
from world_engine.player_crafting import PlayerCraftingError, PlayerCraftingKernel
from world_engine.rules import RulesKernel
from world_engine.training import TrainingKernel
from world_engine.world_systems import WorldSystemsKernel

PROFILES = (
    ("food", "grain", "meal", "kitchen", "knife", "cook", "location", "profile"),
    ("medicine", "herb", "salve", "apothecary", "mortar", "herbalism", "service", "profile"),
    ("clothing", "cloth", "cloak", "tailor", "needle", "tailoring", "location", "profile"),
    ("tools", "iron", "hammer", "smithy", "tongs", "smithing", "service", "object"),
    ("furniture", "wood", "stool", "workshop", "saw", "woodworking", "location", "object"),
    ("weapons", "steel", "spear", "forge", "smith_hammer", "weaponsmith", "service", "institution"),
)


def _engine(tmp_path, name: str) -> WorldEngine:
    engine = WorldEngine(tmp_path / f"crafting-{name}.sqlite3")
    slot = engine.create_save_slot(
        f"Crafting {name}", campaign_id_hint="c", idempotency_key=f"slot-{name}"
    )
    engine.upsert_location("c", "workroom", "Workroom")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_character(
        "c", "hero", "Hero", location="workroom", hp=10, max_hp=10
    )
    engine.upsert_character(
        "c", "other", "Other", location="workroom", hp=10, max_hp=10
    )
    engine.bind_save_slot_character(slot["slot_id"], "hero")
    return engine


def _recipe(
    engine: WorldEngine,
    recipe_id: str,
    *,
    material_id: str,
    output_id: str,
    station_tag: str,
    tool_item_id: str,
    qualification_id: str,
    hours: float = 0.25,
) -> None:
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c',?,'craft',?,?,1,?,10,?,?,?,?)""",
            (
                recipe_id,
                engine._dumps({material_id: 1.0}),
                output_id,
                qualification_id,
                hours,
                station_tag,
                engine._dumps(
                    {
                        "player_craftable": True,
                        "required_tool_item_id": tool_item_id,
                    }
                ),
                engine._now(),
            ),
        )


def _qty(engine: WorldEngine, owner_id: str, item_id: str) -> float:
    return next(
        (
            float(row["qty"])
            for row in engine.get_inventory_items("c", "character", owner_id)
            if row["item_id"] == item_id
        ),
        0.0,
    )


def _option(engine: WorldEngine, recipe_id: str) -> dict:
    options = PlayerCraftingKernel(engine).options_for_actor("c", "hero")
    return next(recipe for recipe in options["recipes"] if recipe["recipe_id"] == recipe_id)


def _add_station(
    engine: WorldEngine, station_tag: str, source: str, *, location_id: str = "workroom"
) -> None:
    if source == "location":
        engine.upsert_location(
            "c", location_id, "Workroom" if location_id == "workroom" else "Remote",
            tags=[station_tag],
        )
    else:
        WorldSystemsKernel(engine).save_service(
            "c",
            f"service-{station_tag}-{location_id}",
            location_id,
            station_tag,
            f"{station_tag.title()} station",
            state={"active": True, "visibility": "public"},
        )


def _bind_tool(
    engine: WorldEngine,
    tool_item_id: str,
    *,
    owner_id: str = "hero",
    durability: int = 4,
) -> str:
    equipment = EquipmentKernel(engine)
    equipment.define_item_profile(
        "c", tool_item_id, durability_max=durability, enabled=True
    )
    engine.set_inventory_item("c", "character", owner_id, tool_item_id, 1.0)
    with engine._write_db() as db:
        profile = equipment._profile_db(db, "c", tool_item_id)
        unit, _created = equipment._bind_unit_db(
            db,
            "c",
            "character",
            owner_id,
            tool_item_id,
            f"bind-{owner_id}-{tool_item_id}",
            profile,
            None,
        )
    return str(unit["unit_id"])


def _grant_qualification(
    engine: WorldEngine, qualification_id: str, source: str
) -> None:
    rules = RulesKernel(engine)
    if source == "profile":
        rules.set_actor_profile(
            "c", "character", "hero", skill_proficiencies=[qualification_id]
        )
        return
    rules.define_object(
        "c", qualification_id, qualification_id.title(), "other"
    )
    if source == "object":
        rules.grant_object(
            "c",
            "character",
            "hero",
            qualification_id,
            source="institution_teaching",
        )
        return

    engine.upsert_npc(
        "c", "teacher", "Teacher", location="workroom", hp=10, max_hp=10
    )
    rules.grant_object(
        "c", "npc", "teacher", qualification_id, source="professional_practice"
    )
    TrainingKernel(engine).save_offering(
        "c",
        f"course-{qualification_id}",
        educator_id="teacher",
        location_id="workroom",
        rule_object_id=qualification_id,
        required_minutes=1,
        session_minutes=1,
        price=1,
        currency_key="gold",
        waiver_policy_id="craft-apprenticeship",
        waiver_source_id="guild-charter",
        waiver_reason="apprenticeship qualification",
    )
    engine.institution_interact(
        "c",
        "start_teaching",
        "character",
        "hero",
        {
            "action": "start_teaching",
            "_server_execution_key": f"start-{qualification_id}",
            "offering_id": f"course-{qualification_id}",
            "payment_mode": "waived",
        },
    )
    engine.advance_world("c", 1, reason="complete crafting qualification")


@pytest.mark.parametrize(
    (
        "category",
        "material_id",
        "output_id",
        "station_tag",
        "tool_item_id",
        "qualification_id",
        "station_source",
        "qualification_source",
    ),
    PROFILES,
)
def test_authored_product_profiles_use_real_station_tool_and_qualification_state(
    tmp_path,
    category,
    material_id,
    output_id,
    station_tag,
    tool_item_id,
    qualification_id,
    station_source,
    qualification_source,
):
    engine = _engine(tmp_path, category)
    for item_id in (material_id, output_id, tool_item_id):
        engine.save_item_def("c", item_id, item_id.replace("_", " ").title())
    _recipe(
        engine,
        f"make-{category}",
        material_id=material_id,
        output_id=output_id,
        station_tag=station_tag,
        tool_item_id=tool_item_id,
        qualification_id=qualification_id,
    )
    engine.set_inventory_item("c", "character", "hero", material_id, 1.0)

    assert _option(engine, f"make-{category}")["reason"] == "missing_station"
    _add_station(engine, station_tag, station_source)
    assert _option(engine, f"make-{category}")["reason"] == "missing_tool"
    unit_id = _bind_tool(engine, tool_item_id)
    assert _option(engine, f"make-{category}")["reason"] == "missing_qualification"
    _grant_qualification(engine, qualification_id, qualification_source)
    assert _option(engine, f"make-{category}")["available"] is True

    request = {
        "actor_kind": "character", "actor_id": "hero",
        "enforce_pbem": True, "pbem_policy_enabled": False,
        "idempotency_key": f"craft-{category}",
        "intents": [{"capability": "player.crafting.interact",
                     "parameters": {"action": "craft", "recipe_id": f"make-{category}"}}],
    }
    before_time = engine.get_campaign("c")["world_time"]
    packet = engine.resolve_turn("c", **request)
    assert packet["status"] == "completed", packet
    result = packet["steps"][0]["result"]
    after_time = engine.get_campaign("c")["world_time"]
    assert (datetime.fromisoformat(after_time) - datetime.fromisoformat(before_time)).total_seconds() == 900
    assert result["success"] is True
    assert (_qty(engine, "hero", material_id), _qty(engine, "hero", output_id)) == (
        0.0,
        1.0,
    )
    assert _qty(engine, "hero", tool_item_id) == 1.0
    with engine._db() as db:
        unit = db.execute(
            """SELECT durability_remaining FROM equipment_units
               WHERE campaign_id='c' AND unit_id=?""",
            (unit_id,),
        ).fetchone()
    assert int(unit["durability_remaining"]) == 4

    replay = engine.resolve_turn("c", **request)
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == result
    assert engine.get_campaign("c")["world_time"] == after_time
    assert (_qty(engine, "hero", material_id), _qty(engine, "hero", output_id)) == (
        0.0,
        1.0,
    )

    reopened = WorldEngine(engine.db_path)
    assert reopened.resolve_turn("c", **request)["idempotent_replay"] is True
    assert reopened.get_campaign("c")["world_time"] == after_time
    depleted = _option(reopened, f"make-{category}")
    assert depleted["available"] is False
    assert depleted["reason"] == "insufficient_inputs"
    assert _qty(reopened, "hero", tool_item_id) == 1.0


def test_foreign_private_station_and_foreign_tool_do_not_satisfy_recipe(tmp_path):
    engine = _engine(tmp_path, "foreign")
    for item_id in ("ore", "blade", "hammer"):
        engine.save_item_def("c", item_id, item_id.title())
    _recipe(
        engine,
        "blade",
        material_id="ore",
        output_id="blade",
        station_tag="forge",
        tool_item_id="hammer",
        qualification_id="smithing",
    )
    engine.set_inventory_item("c", "character", "hero", "ore", 1.0)
    _add_station(engine, "forge", "service", location_id="remote")
    WorldSystemsKernel(engine).save_service(
        "c",
        "private-forge",
        "workroom",
        "forge",
        "Private forge",
        state={
            "active": True,
            "access": "private_owner",
            "owner_kind": "character",
            "owner_id": "other",
        },
    )
    _bind_tool(engine, "hammer", owner_id="other")
    RulesKernel(engine).set_actor_profile(
        "c", "character", "hero", skill_proficiencies=["smithing"]
    )

    assert _option(engine, "blade")["reason"] == "missing_station"
    WorldSystemsKernel(engine).save_service(
        "c",
        "public-forge",
        "workroom",
        "forge",
        "Public forge",
        state={"active": True, "visibility": "public"},
    )
    assert _option(engine, "blade")["reason"] == "missing_tool"


def test_commit_revalidates_qualification_loss_after_read_only_plan_and_elapsed_time(
    tmp_path,
):
    engine = _engine(tmp_path, "revalidate")
    for item_id in ("wood", "bow", "knife"):
        engine.save_item_def("c", item_id, item_id.title())
    _recipe(
        engine,
        "bow",
        material_id="wood",
        output_id="bow",
        station_tag="workbench",
        tool_item_id="knife",
        qualification_id="bowyer",
    )
    engine.set_inventory_item("c", "character", "hero", "wood", 1.0)
    _add_station(engine, "workbench", "location")
    unit_id = _bind_tool(engine, "knife")
    _grant_qualification(engine, "bowyer", "object")
    kernel = PlayerCraftingKernel(engine)

    with engine._db() as db:
        planned = kernel.validate_references_db(
            db, "c", "hero", {"action": "craft", "recipe_id": "bow"}
        )
    assert planned["recipe"]["available"] is True
    engine.advance_world("c", 30, reason="time passes after crafting plan")
    with engine._write_db() as db:
        db.execute(
            """DELETE FROM rule_actor_objects
               WHERE campaign_id='c' AND actor_kind='character'
                 AND actor_id='hero' AND object_id='bowyer'"""
        )

    before = engine.get_campaign("c")
    with pytest.raises(PlayerCraftingError, match="recipe is unavailable"):
        kernel.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "craft",
                "recipe_id": "bow",
                "_server_execution_key": "craft-bow",
            },
        )
    assert engine.get_campaign("c") == before
    assert (_qty(engine, "hero", "wood"), _qty(engine, "hero", "bow")) == (
        1.0,
        0.0,
    )
    assert _qty(engine, "hero", "knife") == 1.0
    with engine._db() as db:
        assert db.execute(
            "SELECT durability_remaining FROM equipment_units WHERE unit_id=?",
            (unit_id,),
        ).fetchone()[0] == 4
        assert db.execute(
            """SELECT COUNT(*) FROM economy_transactions
               WHERE campaign_id='c' AND tx_key='craft-bow'"""
        ).fetchone()[0] == 0


def test_required_tool_may_be_the_authored_output_without_consuming_bound_unit(
    tmp_path,
):
    engine = _engine(tmp_path, "tool-output")
    for item_id in ("iron", "hammer"):
        engine.save_item_def("c", item_id, item_id.title())
    _recipe(
        engine,
        "make-hammer",
        material_id="iron",
        output_id="hammer",
        station_tag="smithy",
        tool_item_id="hammer",
        qualification_id="smithing",
    )
    engine.set_inventory_item("c", "character", "hero", "iron", 1.0)
    _add_station(engine, "smithy", "location")
    unit_id = _bind_tool(engine, "hammer")
    _grant_qualification(engine, "smithing", "profile")

    result = PlayerCraftingKernel(engine).dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={
            "action": "craft",
            "recipe_id": "make-hammer",
            "_server_execution_key": "craft-hammer-with-hammer",
        },
    )
    assert result["output"]["item_id"] == "hammer"
    assert (_qty(engine, "hero", "iron"), _qty(engine, "hero", "hammer")) == (
        0.0,
        2.0,
    )
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM equipment_units
               WHERE campaign_id='c' AND owner_kind='character'
                 AND owner_id='hero' AND item_id='hammer'"""
        ).fetchone()[0] == 1
        assert db.execute(
            """SELECT durability_remaining FROM equipment_units
               WHERE campaign_id='c' AND unit_id=?""",
            (unit_id,),
        ).fetchone()[0] == 4


def test_depleted_equipment_unit_is_not_a_functional_crafting_tool(tmp_path):
    engine = _engine(tmp_path, "depleted-tool")
    for item_id in ("wood", "stool", "saw"):
        engine.save_item_def("c", item_id, item_id.title())
    _recipe(
        engine,
        "stool",
        material_id="wood",
        output_id="stool",
        station_tag="workshop",
        tool_item_id="saw",
        qualification_id="woodworking",
    )
    engine.set_inventory_item("c", "character", "hero", "wood", 1.0)
    _add_station(engine, "workshop", "location")
    unit_id = _bind_tool(engine, "saw")
    _grant_qualification(engine, "woodworking", "profile")
    with engine._write_db() as db:
        db.execute(
            """UPDATE equipment_units SET durability_remaining=0
               WHERE campaign_id='c' AND unit_id=?""",
            (unit_id,),
        )

    assert _option(engine, "stool")["reason"] == "missing_tool"
    with pytest.raises(PlayerCraftingError, match="recipe is unavailable"):
        PlayerCraftingKernel(engine).dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "craft",
                "recipe_id": "stool",
                "_server_execution_key": "craft-with-depleted-saw",
            },
        )
    assert (_qty(engine, "hero", "wood"), _qty(engine, "hero", "stool")) == (
        1.0,
        0.0,
    )


def test_equipment_bound_inventory_cannot_be_consumed_as_recipe_input(tmp_path):
    engine = _engine(tmp_path, "bound-input")
    for item_id in ("component", "gadget", "hammer"):
        engine.save_item_def("c", item_id, item_id.title())
    _recipe(
        engine,
        "gadget",
        material_id="component",
        output_id="gadget",
        station_tag="workbench",
        tool_item_id="hammer",
        qualification_id="tinkering",
    )
    component_unit_id = _bind_tool(engine, "component")
    _add_station(engine, "workbench", "location")
    _bind_tool(engine, "hammer")
    _grant_qualification(engine, "tinkering", "profile")

    assert _option(engine, "gadget")["reason"] == "insufficient_inputs"
    with pytest.raises(PlayerCraftingError, match="recipe is unavailable"):
        PlayerCraftingKernel(engine).dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "craft",
                "recipe_id": "gadget",
                "_server_execution_key": "craft-with-bound-input",
            },
        )
    assert (_qty(engine, "hero", "component"), _qty(engine, "hero", "gadget")) == (
        1.0,
        0.0,
    )
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM equipment_units WHERE campaign_id='c' AND unit_id=?",
            (component_unit_id,),
        ).fetchone() is not None
