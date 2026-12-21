"""Workshop material conservation, including failures caught inside an order."""

import pytest

from world_engine import WorldEngine
from world_engine.commission_recipes import describe_db, run_stage_db
from world_engine.economy import EconomyKernel


ORDER = dict(
    recipe_ids=["smelt", "finish"],
    owner_kind="location",
    owner_id="forge",
    location_id="forge",
)
ITEMS = ("ore", "timber", "heads", "tools")


def workshop(tmp_path):
    e = WorldEngine(tmp_path / "workshop.db")
    e.ensure_campaign("c", "Workshop", "2020-01-01T08:00:00+00:00")
    for location in ("forge", "port"):
        e.upsert_location("c", location, location.title())
    for item in ITEMS:
        e.save_item_def("c", item, item.title(), metadata={"unit_increment": 1})
    with e._write_db() as db:
        for stage, (inputs, output) in enumerate(
            [({"ore": 2, "timber": 2}, "heads"), ({"heads": 2}, "tools")], 1
        ):
            db.execute(
                """INSERT INTO recipes(campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                          hours,metadata_json,updated_at) VALUES('c',?,'craft',?,?,2,0.5,?,?)""",
                (
                    ORDER["recipe_ids"][stage - 1],
                    e._dumps(inputs),
                    output,
                    e._dumps({"public_commission": True, "commission_stage": stage}),
                    e._now(),
                ),
            )
        for item in ITEMS[:2]:
            EconomyKernel(e)._set_inventory_qty_db(
                db, "c", "location", "forge", item, 2
            )
    return e


def stock(e, db, owner="forge"):
    return [
        EconomyKernel(e)._inventory_qty_db(db, "c", "location", owner, item)
        for item in ITEMS
    ]


def test_two_batches_reopen_and_recheck_local_owner(tmp_path):
    e = workshop(tmp_path)
    with e._write_db() as db:
        assert describe_db(e, db, "c", ORDER) == {
            "output_item_id": "tools",
            "name": "Tools",
            "quantity": 2,
            "minutes": [30, 30],
            "first_inputs": {"ore": 2, "timber": 2},
            "intermediate_item_id": "heads",
            "intermediate_qty": 2,
        }
        assert stock(e, db) == [2, 2, 0, 0]
        with pytest.raises(ValueError):
            run_stage_db(e, db, "c", ORDER, 1)
        assert run_stage_db(e, db, "c", ORDER, 0)["output_item_id"] == "heads"
        assert stock(e, db) == [0, 0, 2, 0]
    e = WorldEngine(tmp_path / "workshop.db")
    with e._write_db() as db:
        for order in (
            dict(ORDER, owner_id="port"),
            dict(ORDER, owner_id="port", location_id="port"),
        ):
            with pytest.raises(ValueError):
                run_stage_db(e, db, "c", order, 1)
        assert stock(e, db, "port") == [0, 0, 0, 0]
        assert run_stage_db(e, db, "c", ORDER, 1) == {
            "recipe_id": "finish",
            "inputs": {"heads": 2},
            "output_item_id": "tools",
            "output_qty": 2,
        }
        for index in (0, 1, -1, True):
            with pytest.raises(ValueError):
                run_stage_db(e, db, "c", ORDER, index)
        assert stock(e, db) == [0, 0, 0, 2]


def test_no_private_gated_partial_or_cyclic_substitution(tmp_path):
    e = workshop(tmp_path)
    with e._write_db() as db:
        public = {"public_commission": True, "commission_stage": 2}
        for meta in (
            {},
            {"player_craftable": True},
            dict(public, public_commission=1),
            dict(public, commission_stage=1),
            dict(public, required_tool_item_id="hammer"),
            dict(public, knowledge_rule_object_id="smithing"),
            dict(public, craft_grades={}),
        ):
            db.execute(
                "UPDATE recipes SET metadata_json=? WHERE id='finish'",
                (e._dumps(meta),),
            )
            with pytest.raises(ValueError):
                run_stage_db(e, db, "c", ORDER, 0)
        db.execute(
            "UPDATE recipes SET metadata_json=? WHERE id='finish'", (e._dumps(public),)
        )
        for field, bad in [
            ("inputs_json", '{"heads":1}'),
            ("inputs_json", '{"heads":2,"ore":1}'),
            ("inputs_json", '{"heads":true}'),
            ("hours", 0),
            ("station_tag", "anvil"),
            ("skill", "smithing"),
            ("output_item_id", "ore"),
            ("output_item_id", "absent"),
            ("output_qty", 1.5),
        ]:
            db.execute("SAVEPOINT bad_recipe")
            db.execute(f"UPDATE recipes SET {field}=? WHERE id='finish'", (bad,))
            with pytest.raises(ValueError):
                describe_db(e, db, "c", ORDER)
            db.execute("ROLLBACK TO bad_recipe")
            db.execute("RELEASE bad_recipe")
        assert stock(e, db) == [2, 2, 0, 0]


def test_output_overflow_rolls_back_all_inputs(tmp_path):
    e = workshop(tmp_path)
    with e._write_db() as db:
        eco = EconomyKernel(e)
        eco._set_inventory_qty_db(
            db, "c", "location", "forge", "heads", eco.MAX_QUANTITY
        )
        with pytest.raises(ValueError):
            run_stage_db(e, db, "c", ORDER, 0)
        assert stock(e, db) == [2, 2, eco.MAX_QUANTITY, 0]
