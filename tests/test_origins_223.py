"""Opt-in origins use the public new-game and bootstrap path."""
import pytest
from pydantic import ValidationError

import app as api
from test_custom_setting_bootstrap import brief
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.justice import JusticeKernel


def start(tmp_path, monkeypatch, circumstance):
    path = tmp_path / "origins.sqlite3"
    engine = WorldEngine(path)
    monkeypatch.setattr(api, "engine", engine)
    slot = api.resolve_turn(api.ResolveTurnRequest(mode="new_game", save_name="Origins"))
    setup = brief()
    setup["origin"] = dict(background="artisan", circumstance=circumstance,
                           abilities=["cha", "int", "wis"], equipment="supplies")
    req = api.ResolveTurnRequest(mode="bootstrap", campaign_id=slot["campaign_id"],
                                 save_slot_id=slot["save_slot_id"], campaign_setup=setup)
    game = api.resolve_turn(req)
    assert game["status"] == "ready"
    assert api.resolve_turn(req)["origin"] == game["origin"]
    reopened = WorldEngine(path)
    monkeypatch.setattr(api, "engine", reopened)
    return reopened, req, "naruto__character_start"


def turn(engine, cid, aid, capability, key, **params):
    return engine.resolve_turn(cid, mode="execute", actor_kind="character", actor_id=aid,
        enforce_pbem=True, idempotency_key=key, intents=[{"capability": capability, "parameters": params}])


@pytest.mark.parametrize("circumstance,cash", [("poor", 1), ("wealthy", 80), ("indebted", 2),
                                              ("employed", 10), ("imprisoned", 0), ("politically_connected", 10)])
def test_start_and_reopen(tmp_path, monkeypatch, circumstance, cash):
    engine, req, aid = start(tmp_path, monkeypatch, circumstance)
    cid = req.campaign_id
    actor = engine.get_character_sheet(cid, aid)
    assert actor["notes"]["origin"]["circumstance"] == circumstance
    assert actor["abilities"] == dict(str=0, dex=0, con=0, int=1, wis=1, cha=1)
    with engine._db() as db:
        eco = EconomyKernel(engine)
        assert eco._balance_db(db, cid, "character", aid, "gp") == cash
        assert eco._inventory_qty_db(db, cid, "character", aid, "naruto__item_timber") >= 2
        assert eco._inventory_qty_db(db, cid, "character", aid, "naruto__item_ore") >= 1
        if circumstance == "politically_connected":
            from world_engine.social_lifecycle import introduction_db
            leader = db.execute("SELECT leader_id FROM factions WHERE campaign_id=? ORDER BY id LIMIT 1", (cid,)).fetchone()[0]
            assert introduction_db(engine, db, cid, aid, leader)
            trust, respect = db.execute("SELECT trust,respect FROM relationships WHERE campaign_id=? AND source_id=? AND target_id=?",
                                        (cid, leader, aid)).fetchone()
            assert trust >= 10 and respect >= 5
            assert db.execute("SELECT reputation FROM factions WHERE campaign_id=? ORDER BY id", (cid,)).fetchone()[0] >= 4
    if circumstance == "employed":
        result = turn(engine, cid, aid, "institutions.interact", "shift", action="work_shift", job_id="origin_clerk")
        assert result["status"] == "completed", result
        with engine._db() as db:
            assert eco._balance_db(db, cid, "character", aid, "gp") == cash + 2
    if circumstance == "imprisoned":
        assert JusticeKernel(engine).actor_restrictions(cid, actor_kind="character", actor_id=aid)["in_custody"]
        assert turn(engine, cid, aid, "economy.interact", "blocked", action="finances")["status"] != "completed"
    req.campaign_setup.origin.background = "scholar"
    with pytest.raises(api.HTTPException) as exc:
        api.resolve_turn(req)
    assert exc.value.status_code == 409


@pytest.mark.parametrize("forged", [{"abilities": ["wis"] * 3}, {"cash": 999}, {"equipment": "crown"}])
def test_closed_choices(forged):
    with pytest.raises(ValidationError):
        api.CampaignBootstrapRequest.model_validate(dict(brief(), origin={"circumstance": "poor", **forged}))
