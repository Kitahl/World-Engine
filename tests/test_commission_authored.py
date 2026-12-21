"""Control for the generated commission. A configured, non-generated supplier."""

from test_commission_recipes import workshop, stock
from world_engine.economy import EconomyKernel
from world_engine.player_business import PlayerBusinessKernel

CAP = "player.business.interact"


def scene(tmp_path):
    e = workshop(tmp_path)
    e.upsert_character("c", "buyer", "Fin", location="forge", hp=8, max_hp=8)
    e.upsert_npc(
        "c",
        "smith",
        "Alia",
        location="forge",
        hp=9,
        max_hp=9,
        stats={"commission_worker": True},
    )
    e.ensure_save_slot_for_campaign("c", active_character_id="buyer", activate=True)
    e.save_location_link("c", "forge", "port", 1)
    eco = EconomyKernel(e)
    eco.save_route("c", "cart", "forge", "port", travel_hours=1, capacity_qty_per_day=2)
    eco.save_market(
        "c",
        "stall",
        "forge",
        "Smith",
        state={
            "commission": dict(
                worker_id="smith",
                recipe_ids=["smelt", "finish"],
                destination_id="port",
                route_id="cart",
                fee_gp=9,
                wage_gp=3,
            )
        },
    )
    with e._write_db() as db:
        eco._set_balance_db(db, "c", "character", "buyer", "gp", 12)
        eco._set_balance_db(db, "c", "location", "forge", "gp", 6)
    return e


def test_configured_commission_discovery_and_production(tmp_path):
    e = scene(tmp_path)

    def act(cap, params, key):
        turn = e.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="buyer",
            enforce_pbem=True,
            idempotency_key=key,
            intents=[dict(capability=cap, parameters=params)],
        )
        assert turn["status"] == "completed", turn
        return turn["steps"][0]["result"]

    discovery = act(
        "player.discovery.interact",
        dict(action="actions", query="commission tools"),
        "search",
    )
    assert any(
        c["capability"] == CAP and c["parameters"] == {"action": "options"}
        for c in discovery["action_proposals"]["candidates"]
    )
    for name in ("place", "prepare", "finish", "dispatch"):
        with e._db() as db:
            if name == "place":
                assert stock(e, db) == [2, 2, 0, 0] and stock(e, db, "port") == [
                    0,
                    0,
                    0,
                    0,
                ]
        (item,) = act(CAP, {"action": "options"}, f"review-{name}")["commissions"]
        option = item["actions"][0]
        assert option["parameters"]["action"] == name + "_commission"
        result = act(CAP, option["parameters"], name)
    assert result["paid_gp"] == 6 and result["fee_gp"] == 9
    act("world.advance", dict(minutes=60), "hour")
    with e._db() as db:
        assert stock(e, db) == [0, 0, 0, 0] and stock(e, db, "port") == [0, 0, 0, 2]
        assert EconomyKernel(e)._balance_db(db, "c", "npc", "smith", "gp") == 6


def test_unavailable_terms_do_not_expose_an_order(tmp_path):
    e = scene(tmp_path)

    def visible():
        return PlayerBusinessKernel(e).options_for_actor("c", "buyer")["commissions"]

    assert visible()
    with e._write_db() as db:
        db.execute(
            "UPDATE item_defs SET metadata_json=? WHERE id='tools'",
            (e._dumps({"hidden": True}),),
        )
    assert not visible()
    with e._write_db() as db:
        db.execute("UPDATE item_defs SET metadata_json='{}' WHERE id='tools'")
        db.execute("UPDATE economy_config SET enabled=0 WHERE campaign_id='c'")
    assert not visible()
    with e._write_db() as db:
        db.execute("UPDATE economy_config SET enabled=1 WHERE campaign_id='c'")
        db.execute("DELETE FROM economy_routes WHERE id='cart'")
    assert not visible()
