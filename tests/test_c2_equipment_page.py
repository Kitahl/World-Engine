"""Named equipment discovery uses the actor's visible inventory, across pages."""

import pytest

from standalone_player import PlayerError
from test_commission_delivery import _desktop
from test_equipment_kernel import _world
from world_engine.action_errors import ActionContractError
from world_engine.action_proposals import MAX_EQUIPMENT_CHOICES, propose_actions
from world_engine.action_references import resolve_action_references


def _add(engine, equipment, item, name, *, owner="hero", hidden=False, private=False):
    engine.save_item_def("c", item, name, metadata={"hidden": hidden})
    engine.set_inventory_item(
        "c", "character" if owner == "hero" else "npc", owner, item, 1,
        metadata={"visibility": "private"} if private else {},
    )
    equipment.define_item_profile("c", item, slot_requirements={"hands": 1})


def _query(engine, text):
    return propose_actions(engine, "c", "hero", text, capability_id="equipment.interact", limit=1)


def _reference(engine, parameters):
    return resolve_action_references(
        engine, "c", actor_kind="character", actor_id="hero",
        capability_id="equipment.interact", parameters=parameters,
    )


def test_named_gear_beyond_the_page_and_homonyms_across_pages(tmp_path, monkeypatch):
    engine, equipment = _world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    for i in range(MAX_EQUIPMENT_CHOICES):
        _add(engine, equipment, f"gear-{i:02}", f"Trainer {i}")
    _add(engine, equipment, "z-late", "Moon Sabre")
    _add(engine, equipment, "z-secret", "Moon Sabre", hidden=True)
    _add(engine, equipment, "z-foreign", "Moon Sabre", owner="ada")
    first = equipment.snapshot("c", "character", "hero", limit=MAX_EQUIPMENT_CHOICES)
    assert first["truncated"] and "z-late" not in str(first)
    before = engine.get_campaign("c"), engine.rng.getstate()
    request = "Wield the Moon Sabre"
    result = _query(engine, request)
    choice, = result["candidates"]
    assert choice["parameters"] == {"action": "equip", "item_id": "z-late"}
    assert result["limits"]["equipment_choices_truncated"]
    assert len(_query(engine, "equip")["missing_inputs"][0]["choices"]) <= MAX_EQUIPMENT_CHOICES
    assert first == equipment.snapshot("c", "character", "hero", limit=MAX_EQUIPMENT_CHOICES)
    assert (engine.get_campaign("c"), engine.rng.getstate()) == before
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    assert any(item["parameters"] == choice["parameters"] for item in local.suggest(request))
    _add(engine, equipment, "a-twin", "Moon Sabre")
    local.resume(scene["save_slot_id"])
    result = _query(engine, request)
    assert not result["candidates"]
    ambiguous, = result["ambiguous_targets"]
    assert {item["id"] for item in ambiguous["choices"]} == {"a-twin", "z-late"}
    with pytest.raises(PlayerError, match="Several targets"):
        local.suggest(request)
    assert not local.pending()


def test_hidden_foreign_and_missing_equipment_have_the_same_public_response(tmp_path):
    engine, equipment = _world(tmp_path)
    _add(engine, equipment, "secret", "Veiled Pike", hidden=True)
    _add(engine, equipment, "private", "Guarded Mace", private=True)
    _add(engine, equipment, "foreign", "Distant Bow", owner="ada")
    _add(engine, equipment, "former", "Cloud Spear")
    offered, = _query(engine, "wear Cloud Spear")["candidates"]
    assert _reference(engine, offered["parameters"]).parameters == offered["parameters"]
    engine.save_item_def("c", "former", "Cloud Spear", metadata={"visibility": "hidden"})
    before = _query(engine, "wear Missing Blade")
    for item, name in (("secret", "Veiled Pike"), ("private", "Guarded Mace"),
                       ("foreign", "Distant Bow"), ("former", "Cloud Spear"),
                       ("missing", "Missing Blade")):
        assert _query(engine, f"wear {name}") == before
        with pytest.raises(ActionContractError) as caught:
            _reference(engine, {"action": "equip", "item_id": item})
        assert caught.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    public = equipment.snapshot("c", "character", "hero",
                                public_actor_kind="character", public_actor_id="hero")
    assert {item["item_id"] for item in public["options"]} == {"sword", "wand", "potion"}


def test_take_off_uses_the_owned_unit_and_rechecks_visibility(tmp_path, monkeypatch):
    engine, equipment = _world(tmp_path)
    _add(engine, equipment, "z-glove", "Ivory Glove")
    equipment.equip("c", "sword", "character", "hero", "sword")
    glove = equipment.equip("c", "glove", "character", "hero", "z-glove")
    monkeypatch.setattr("world_engine.action_proposals.MAX_EQUIPMENT_CHOICES", 1)
    result = _query(engine, "take off the Ivory Glove")
    choice, = result["candidates"]
    assert choice["parameters"] == {"action": "unequip", "unit_id": glove["unit_id"]}
    engine.set_inventory_item("c", "character", "hero", "z-glove", 1, metadata={"hidden": True})
    assert _query(engine, "remove Ivory Glove") == _query(engine, "remove Missing Guard")
    with pytest.raises(ActionContractError) as caught:
        _reference(engine, choice["parameters"])
    assert caught.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    with engine._db() as db, pytest.raises(ActionContractError) as denied:
        equipment.snapshot_db(db, "c", "npc", "ada", public_actor_kind="character",
                              public_actor_id="hero", unit_matches=lambda *_: True)
    assert denied.value.code == "ACTION_ACTOR_MISMATCH"
