"""Follow two pieces of timber from a finite stand to a player's sawmill."""

from datetime import datetime, timedelta

from world_engine import WorldEngine


WILDERNESS = "player.wilderness.interact"
STORAGE = "player.possessions.interact"
CRAFT = "player.crafting.interact"


def _world(path):
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Mill Creek", "1492-06-01T08:00:00+00:00")
    engine.upsert_location("c", "woods", "Pine Stand", tags=["forest", "wilderness"])
    engine.upsert_location("c", "mill", "Creek Sawmill", tags=["sawmill"])
    engine.save_location_link(
        "c", "woods", "mill", travel_hours=0.5, metadata={"route_kind": "trail"}
    )
    engine.upsert_character("c", "hero", "Robin", location="woods")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.save_item_def("c", "axe", "Axe", tags=["tool"], metadata={"mass_kg": 2})
    engine.save_item_def(
        "c", "timber", "Pine timber", tags=["resource"], metadata={"mass_kg": 5}
    )
    engine.save_item_def(
        "c", "board", "Pine board", tags=["crafted"], metadata={"mass_kg": 2.5}
    )
    engine.set_inventory_item("c", "character", "hero", "axe", 1)
    engine.save_resource_node(
        "c",
        "pines",
        "woods",
        "timber",
        qty=2,
        qty_max=2,
        regen_per_day=0,
        metadata={
            "wilderness_observable": True,
            "wilderness_methods": ["log"],
            "wilderness_permitted_actor_ids": ["hero"],
            "wilderness_required_tools": ["axe"],
            "wilderness_labor_minutes": 60,
        },
    )
    engine.save_possession_storage(
        "c",
        "mill",
        location_id="mill",
        kind="warehouse",
        label="Timber shed",
        visibility="private",
        controller_character_id="hero",
    )
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(campaign_id,id,kind,inputs_json,output_item_id,
                   output_qty,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','saw-boards','craft',?,'board',4,10,0.5,'sawmill',?,?)""",
            (
                engine._dumps({"timber": 2}),
                engine._dumps({"player_craftable": True}),
                engine._now(),
            ),
        )
    return engine


def _stock(engine):
    """Count all holders so a duplicate or misplaced batch cannot pass."""
    with engine._db() as db:
        standing = db.execute(
            "SELECT qty FROM resource_nodes WHERE campaign_id='c' AND id='pines'"
        ).fetchone()[0]
        inventory = {
            (kind, owner, item): qty
            for kind, owner, item, qty in db.execute(
                """SELECT owner_kind,owner_id,item_id,qty FROM inventories
                   WHERE campaign_id='c' AND qty<>0 AND item_id IN ('timber','board')"""
            )
        }
    return standing, inventory


def test_log_carry_store_retrieve_and_saw_one_finite_batch(tmp_path):
    path = tmp_path / "mill.sqlite3"
    engine = _world(path)
    start = datetime.fromisoformat(engine.get_campaign("c")["world_time"])

    def turn(key, capability, **parameters):
        return engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="hero",
            mode="execute",
            enforce_pbem=True,
            pbem_policy_enabled=False,
            idempotency_key=key,
            intents=[{"capability": capability, "parameters": parameters}],
        )

    def play(key, capability, **parameters):
        packet = turn(key, capability, **parameters)
        assert packet["status"] == "completed", packet
        return packet["steps"][0]["result"]

    assert _stock(engine) == (2, {})
    (stand,) = play("find", WILDERNESS, action="observe")["discoveries"]
    cut = play(
        "fell",
        WILDERNESS,
        action="harvest",
        method="log",
        qty=2,
        discovery_id=stand["discovery_id"],
    )
    assert (cut["resource_node_id"], cut["item_id"], cut["remaining_qty"]) == (
        "pines",
        "timber",
        0,
    )
    carried = (0, {("character", "hero", "timber"): 2})
    assert _stock(engine) == carried
    transfer = {"storage_id": "mill", "item_id": "timber", "qty": 2}
    before = engine.get_campaign("c")
    assert turn("remote", STORAGE, action="store", **transfer)["status"] == "failed"
    assert engine.get_campaign("c") == before and _stock(engine) == carried

    route = play("trail", "space.route", mode="travel", destination="mill")
    assert route["load_ratio"] == 12 / 30  # Axe and both pieces of timber.
    assert route["default_minutes"] == 30
    play("carry", "actor.move", destination="mill", pace="walk")
    assert engine.get_character("c", "hero")["location"] == "mill"
    assert _stock(engine) == carried
    play("deposit", STORAGE, action="store", **transfer)
    stored = (0, {("location", "mill", "timber"): 2})
    assert _stock(engine) == stored

    engine = WorldEngine(path)
    (shed,) = play("check-shed", STORAGE, action="options")["storages"]
    assert shed["storage_id"] == "mill"
    assert [(row["item_id"], row["qty"]) for row in shed["items"]] == [("timber", 2)]
    (recipe,) = play("before-retrieval", CRAFT, action="options")["recipes"]
    assert recipe["reason"] == "insufficient_inputs"
    craft = {"action": "craft", "recipe_id": recipe["recipe_id"]}
    before = engine.get_campaign("c")
    assert turn("unavailable", CRAFT, **craft)["status"] == "failed"
    assert engine.get_campaign("c") == before and _stock(engine) == stored
    play("withdraw", STORAGE, action="retrieve", **transfer)
    assert _stock(engine) == carried
    result = play("saw", CRAFT, **craft)
    assert result["success"] and result["duration_minutes"] == 30
    assert [(row["item_id"], row["quantity"]) for row in result["inputs"]] == [
        ("timber", 2)
    ]
    assert (result["output"]["item_id"], result["output"]["quantity"]) == ("board", 4)
    final = engine.get_campaign("c")
    assert datetime.fromisoformat(final["world_time"]) - start == timedelta(
        minutes=60 + 30 + 1 + 1 + 30
    )
    engine = WorldEngine(path)
    assert turn("saw", CRAFT, **craft)["idempotent_replay"] is True
    assert engine.get_campaign("c") == final
    assert _stock(engine) == (0, {("character", "hero", "board"): 4})
