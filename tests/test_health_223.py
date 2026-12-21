from test_advanced_travel import setup_trip, turn, completed, preview, option
from world_engine import WorldEngine
from world_engine.player_survival import PlayerSurvivalKernel
from world_engine.player_health import age_years
from standalone_options import personal_status


def test_health_and_birthday(tmp_path):
    e = setup_trip(tmp_path, {})
    e.upsert_character("c", "hero", "Hero", location="home", hp=6, max_hp=10,
                       notes={"birth_date":"1955-01-02"},
                       conditions=["poisoned","diseased","lasting_injury","other"])
    PlayerSurvivalKernel(e).configure("c","hero")
    cap = "player.survival.interact"
    for kind in ("wounded","poisoned","diseased","lasting_injury"):
        e.save_item_def("c", kind, kind, metadata={"survival":{"treatment":kind}})
        e.set_inventory_item("c","character","hero",kind,2)
    assert option(preview(e,"before"),"walk")["minutes"] == 75
    status = completed(turn(e,"first",cap,action="status"))["survival"]
    assert status["age_years"] == 64 and status["fatigue_per_day"] == 18
    e.advance_world("c",1440,"birthday")
    e = WorldEngine(e.db_path)
    with e._db() as db:
        state, actions = personal_status(e,db,"c","hero")
    assert state["needs"]["age_years"] == 65 and state["needs"]["fatigue_per_day"] == 20
    assert state["needs"]["fatigue"] >= 18
    assert len(actions) == 4
    for choice in actions:
        args = choice["parameters"]
        kind = args["item_id"]
        assert turn(e, "half"+kind, cap, **dict(args,quantity=.5))["status"] != "completed"
        result = completed(turn(e, kind, cap, **args))
        assert result["treated"] == kind and result["remaining_quantity"] == 1
        e = WorldEngine(e.db_path)
        assert turn(e,kind,cap,**args)["idempotent_replay"]
        if kind != "wounded":
            assert turn(e,"again"+kind,cap,**args)["status"] != "completed"
    actor = e.get_character("c","hero")
    assert actor["hp"] == 9 and "other" in actor["conditions"]
    assert option(preview(e,"after"),"walk")["minutes"] == 60
    assert completed(turn(e,"last",cap,action="status"))["survival"]["fatigue_per_day"] == 2


def test_leap_age():
    assert age_years("2000-02-29","2021-02-28T23:00:00+00:00") == 20
    assert age_years("2000-02-29","2021-03-01T00:00:00+00:00") == 21

