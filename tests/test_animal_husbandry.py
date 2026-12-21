"""Play a finite animal-care cycle through an isolated public save."""

from test_player_wilderness import _engine, _turn
from world_engine import WorldEngine
from world_engine.simulation import SimulationKernel


def _public(engine, action, key, **params):
    result = _turn(engine, {"action": action, **params}, key)
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def _wait(engine, key):
    result = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode="execute",
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        intents=[{"capability": "world.advance", "parameters": {"minutes": 1440}}],
    )
    assert result["status"] == "completed", result


def test_domestic_husbandry_uses_finite_feed_space_and_products(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_character("c", "hero", "Hero", location="woods", hp=10, max_hp=10, abilities={"wis": 10})
    for item in ("fodder", "milk"):
        engine.save_item_def("c", item, item.title())
    engine.set_inventory_item("c", "character", "hero", "fodder", 8)
    for pasture, capacity in (("home-pasture", 3), ("unowned-pasture", 10)):
        engine.save_resource_node(
            "c", pasture, "woods", "fodder", qty=2, qty_max=6, regen_per_day=0,
            metadata={"animal_pasture": {"capacity": capacity}},
        )
    engine.save_ownership("c", "resource_node", "home-pasture", "character", "hero")
    for npc_id, sex, hidden in (("doe", "female", False), ("buck", "male", False), ("hidden", "female", True)):
        engine.upsert_npc("c", npc_id, npc_id.title(), location="woods", stats={
            "hidden": hidden, "wilderness_creature": True,
            "wildlife_ecology": {"nest_location": "woods", "nest_season": "winter"},
            "animal_husbandry": {"species": "goat", "sex": sex, "feed_item_id": "fodder", "tameable": True,
                                 "trainable": True, "gestation_days": 1, "maturity_days": 30,
                                 **({"product_item_id": "milk"} if sex == "female" else {})},
        })
    engine.save_ownership("c", "animal", "buck", "character", "hero")
    engine.upsert_npc("c", "stranger", "Stranger", location="woods")

    def inventory(item_id):
        return next((entry["qty"] for entry in engine.get_inventory_items("c", "character", "hero") if entry["item_id"] == item_id), 0)

    def pasture_stock():
        return SimulationKernel(engine).get_resource_node("c", "home-pasture")["qty"]

    before = engine.get_campaign("c")
    for key, request in (
        ("hidden-denied", {"action": "tame_animal", "npc_id": "hidden"}),
        ("unmarked-denied", {"action": "tame_animal", "npc_id": "stranger"}),
        ("unowned-denied", {"action": "house_animal", "npc_id": "buck", "resource_id": "unowned-pasture"}),
        ("training-denied", {"action": "train_animal", "npc_id": "buck"}),
    ):
        turn = _turn(engine, request, key)
        assert turn["status"] in {"failed", "rejected_by_action_boundary"}, turn
    assert engine.get_campaign("c") == before and inventory("fodder") == 8

    assert _public(engine, "tame_animal", "tame", npc_id="doe")["outcome"] == "animal_tamed"
    assert engine.get_ownership("c", "animal", "doe")["owner_id"] == "hero"
    for animal in ("doe", "buck"):
        _public(engine, "house_animal", "house-" + animal, npc_id=animal, resource_id="home-pasture")
        _public(engine, "feed_animal", "feed-" + animal, npc_id=animal)
    assert _public(engine, "train_animal", "train", npc_id="doe")["outcome"] == "animal_trained"
    bred = _public(engine, "breed_animals", "breed", npc_id="doe", mate_id="buck")
    assert bred["outcome"] == "animal_bred" and bred["due_day"] == "2026-01-02"
    maintained = _public(engine, "maintain_pasture", "maintain", resource_id="home-pasture")
    assert maintained["qty"] == 1 and pasture_stock() == 3 and inventory("fodder") == 4
    assert inventory("milk") == 0

    _wait(engine, "birth-day")
    assert pasture_stock() == 3
    status = _public(engine, "options", "after-birth")["domestic_animals"]
    child, = [animal for animal in status if animal["npc_id"].startswith("animal_")]
    assert child["pasture_id"] == "home-pasture"
    assert engine.get_ownership("c", "animal", child["npc_id"])["owner_id"] == "hero"
    doe, = [animal for animal in status if animal["npc_id"] == "doe"]
    assert (doe["training"], doe["product_qty"], doe["pregnant"]) == (1, 1, False)
    wild = _public(engine, "observe_wildlife", "wild-after-taming")
    assert all(animal["npc_id"] not in {"doe", "buck"} for animal in wild["wildlife_behavior"])
    assert all(animal["npc_id"] not in {"doe", "buck"} for animal in wild["visible_creatures"])

    result = _public(engine, "collect_animal_product", "collect", npc_id="doe")
    assert (result["item_id"], result["qty"], inventory("milk")) == ("milk", 1, 1)
    engine = WorldEngine(engine.db_path)
    replay = _turn(engine, {"action": "collect_animal_product", "npc_id": "doe"}, "collect")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == result and inventory("milk") == 1
    _wait(engine, "grazing-day")
    assert pasture_stock() == 0
    status = _public(engine, "options", "after-grazing")["domestic_animals"]
    assert {animal["npc_id"]: animal["product_qty"] for animal in status} == {"doe": 1, "buck": 0, child["npc_id"]: 0}
