"""Player social household and succession commands use real selected saves."""
from datetime import datetime, timedelta

import pytest

from standalone_options import local_options
from test_social_lifecycle import CAPABILITY, _turn, _world
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.economy import EconomyKernel


def _family(tmp_path):
    engine, slot = _world(tmp_path)
    engine.upsert_character("c", "hero", "Hero", location="town", notes={
        "birth_date": "1465-01-01", "successor_id": "other"})
    engine.upsert_character("c", "other", "Other", location="town", notes={
        "birth_date": "1474-01-01", "accepts_succession_from": "hero"})
    with engine._write_db() as db:
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "character", "hero", "gp", 8)
        economy._set_balance_db(db, "c", "character", "other", "gp", 2)
    return engine, slot


def _npc(engine, name, *, year=1460, day=1, hidden=False, **consent):
    engine.upsert_npc("c", name, name.title(), location="town", stats={
        "hidden": hidden, "household_consent": {"character_id": "hero", **consent}})
    engine.save_npc_lifecycle("c", name, birth_year=year, birth_date=f"{year}-01-{day:02d}")


def _result(turn):
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _menu(engine):
    return local_options(engine, engine.get_active_save_slot(), [CAPABILITY], [], [])


@pytest.mark.parametrize("cause", ["retire", "continue_successor"])
def test_real_succession_preserves_assets_and_selected_slot(tmp_path, cause):
    engine, slot = _family(tmp_path)
    engine.save_item_def("c", "grain", "Grain", base_price=1)
    for owner, qty in (("hero", 5), ("other", 3)):
        engine.set_inventory_item("c", "character", owner, "grain", qty)
    if cause == "continue_successor":
        engine.set_actor_status("c", "character", "hero", "dead")
    options = _result(_turn(engine, "succession-options", action="options"))
    choice = next(o for o in options["social_actions"] if o["parameters"]["action"] == cause)
    assert choice["parameters"] == {"action": cause, "successor_id": "other"}
    before = engine.get_campaign("c")["world_time"]
    result = _result(_turn(engine, "handoff", **choice["parameters"]))
    assert result["inherited_balances"] == [{"currency_key": "gp", "amount": 8}]
    assert result["inherited_items"] == [{"item_id": "grain", "qty": 5}]
    engine = WorldEngine(engine.db_path)
    replay = _turn(engine, "handoff", **choice["parameters"])
    assert replay["idempotent_replay"] and replay["succession_confirmed"]
    assert replay["steps"] == [] and replay["context_packet"] == {"context": {}}
    assert "inherited" not in str(replay) and "render_packet" not in replay
    for key, params in (("handoff", {"action": cause, "successor_id": "unrelated"}),
                        ("succession-options", {"action": "options"})):
        with pytest.raises(ActionContractError, match="ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"):
            _turn(engine, key, **params)
    assert engine.get_campaign("c")["world_time"] == before
    selected = engine.get_active_save_slot()
    assert selected["slot_id"] == slot and selected["active_character"]["id"] == "other"
    assert _turn(engine, "old-actor", action="options")["status"] == "failed"
    assert _result(_turn(engine, "new-actor", actor="other", action="options"))["location_id"] == "town"
    with engine._db() as db:
        economy = EconomyKernel(engine)
        assert [economy._balance_db(db, "c", "character", who, "gp") for who in ("hero", "other")] == [0, 10]
        assert [economy._inventory_qty_db(db, "c", "character", who, "grain") for who in ("hero", "other")] == [0, 8]
        assert db.execute("SELECT count(*) FROM player_successions WHERE campaign_id='c'").fetchone()[0] == 1
        assert db.execute("SELECT status FROM characters WHERE campaign_id='c' AND id='hero'").fetchone()[0] == (
            "dead" if cause == "continue_successor" else "alive")


def test_handoff_api_confirms_only_the_transfer_and_never_narrates_the_previous_actor(tmp_path, monkeypatch):
    import app

    engine, slot = _family(tmp_path)
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(app, "_pbem_policy_enabled", lambda: False)
    calls = []
    monkeypatch.setattr(engine, "build_narrative_packet", lambda *a, **k: calls.append("private"))
    with engine._write_db() as db:
        db.execute("UPDATE save_slots SET last_played_at='old' WHERE slot_id=?", (slot,))
    request = app.ResolveTurnRequest(
        campaign_id="c", mode="execute", actor_kind="character", actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"], idempotency_key="public-transfer",
        intents=[{"capability": CAPABILITY, "parameters": {"action": "retire", "successor_id": "other"}}],
    )
    first = app.resolve_turn(request)
    assert first["status"] == "completed" and not first["idempotent_replay"]
    with engine._db() as db:
        stamp = db.execute("SELECT last_played_at FROM save_slots WHERE slot_id=?", (slot,)).fetchone()[0]
        assert stamp and stamp != "old"
    replay = app.resolve_turn(request)
    assert replay["succession_confirmed"] and replay["idempotent_replay"]
    assert replay["turn_id"] == first["turn_id"] and replay["recovery"] == {"action": "resume"}
    assert not calls
    for response in (first, replay):
        assert "context_packet" not in response and "inherited_items" not in str(response)
        assert "render_packet" not in response and "capability_plan" not in response
    with engine._db() as db:
        assert db.execute("SELECT last_played_at FROM save_slots WHERE slot_id=?", (slot,)).fetchone()[0] == stamp


def test_consent_age_family_support_and_separation(tmp_path):
    engine, _ = _family(tmp_path)
    _npc(engine, "ada", court=True, marry=True, form_household=True)
    _npc(engine, "sibling", accept_dependent=True)
    _npc(engine, "young", year=1474, day=2, court=True)
    _npc(engine, "private", hidden=True, court=True)
    _npc(engine, "refused", court=False)
    options = _result(_turn(engine, "initial", action="options"))
    assert "private" not in repr(options)
    assert [c["parameters"]["npc_id"] for c in options["social_actions"] if c["parameters"]["action"] == "court"] == ["ada"]
    for npc in ("private", "young", "refused", "witness"):
        assert _turn(engine, f"deny-{npc}", action="court", npc_id=npc)["status"] == "failed"
    assert _turn(engine, "skip-court", action="marry", npc_id="ada")["status"] == "failed"
    before = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    for action, status, npc in (("court", "courting", "ada"), ("marry", "married", "ada"),
                                ("form_household", "spouse", "ada"), ("accept_dependent", "dependent", "sibling"),
                                ("support_dependent", "dependent", "sibling")):
        menu = _menu(engine)[0]
        choice = next(o for o in menu if o["parameters"] == {"action": action, "npc_id": npc})
        result = _result(_turn(engine, action, **choice["parameters"]))
        assert result["status"] == status
        assert _turn(engine, action, **choice["parameters"])["idempotent_replay"]
    assert result["household_size"] == 3
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) == before + timedelta(minutes=25)
    engine = WorldEngine(engine.db_path)
    assert "Family · Ada · spouse" in _menu(engine)[2]
    with engine._db() as db:
        economy = EconomyKernel(engine)
        assert economy._balance_db(db, "c", "character", "hero", "gp") == 6
        assert economy._balance_db(db, "c", "npc", "sibling", "gp") == 2
    _npc(engine, "ada", court=False, marry=False)
    separated = _result(_turn(engine, "separate", action="separate", npc_id="ada"))
    assert separated["status"] == "separated" and separated["household_size"] == 2
    assert _turn(engine, "no-recourt", action="court", npc_id="ada")["status"] == "failed"


def test_withdrawn_consent_and_unaccepted_heir_fail_without_spending(tmp_path):
    engine, _ = _family(tmp_path)
    _npc(engine, "ada", court=True, marry=True)
    _result(_turn(engine, "court", action="court", npc_id="ada"))
    _npc(engine, "ada", marry=False)
    engine.upsert_character("c", "other", "Other", location="town", notes={"birth_date": "1460-01-01"})
    before = engine.get_campaign("c")
    assert _turn(engine, "withdrawn", action="marry", npc_id="ada")["status"] == "failed"
    assert _turn(engine, "unaccepted", action="retire", successor_id="other")["status"] == "failed"
    assert _turn(engine, "living", action="continue_successor", successor_id="other")["status"] == "failed"
    with pytest.raises(ActionContractError):
        _turn(engine, "forged", action="marry", npc_id="ada", consent=True)
    assert engine.get_campaign("c") == before
    assert engine.get_active_save_slot()["active_character"]["id"] == "hero"


def test_desktop_death_continues_as_heir_and_refreshes_identity(tmp_path, monkeypatch):
    from standalone_player import PlayerError, _binding
    from test_desktop_civic_and_hiring import session

    engine, slot = _family(tmp_path)
    engine.set_actor_status("c", "character", "hero", "dead")
    player = session(engine, tmp_path, monkeypatch)
    state = player.get_state()
    assert state["actor_id"] == "hero"
    assert [row["parameters"] for row in state["options"]] == [{"action": "continue_successor", "successor_id": "other"}]
    proposal = player.stage_turn(dict(_binding(state), capability=CAPABILITY, parameters=state["options"][0]["parameters"]))
    assert player.approve(proposal["proposal_id"])["status"] == "completed"
    # A different selected character may not inspect the predecessor's private receipt.
    with pytest.raises(PlayerError, match="unavailable for this player"):
        player.approve(proposal["proposal_id"])
    state = player.get_state()
    assert state["actor_id"] == "other"
    assert state["balances"]["gp"] == 10
    assert all(row["parameters"].get("action") != "continue_successor" for row in state["options"])
    assert engine.get_active_save_slot()["slot_id"] == slot
    assert session(WorldEngine(engine.db_path), tmp_path, monkeypatch).get_state()["actor_id"] == "other"


def test_succession_settles_obligations_and_excludes_disputed_stock(tmp_path):
    engine, _ = _family(tmp_path)
    engine.save_item_def("c", "tool", "Disputed tool", base_price=1)
    engine.set_inventory_item("c", "character", "hero", "tool", 1)
    with engine._write_db() as db:
        db.execute("""INSERT INTO personal_accounts(campaign_id,actor_id,location_id,debt,tax_due,credit)
                      VALUES('c','hero','town',3,2,4)""")
        db.execute("""INSERT INTO player_property_holds(campaign_id,character_id,npc_id,item_id,state,qty)
                      VALUES('c','hero','witness','tool','stolen',1)""")
    result = _result(_turn(engine, "retire-liabilities", action="retire", successor_id="other"))
    assert (result["debt_paid"], result["tax_paid"]) == (3, 2)
    assert result["credit_collected"] == 4
    assert result["inherited_items"] == [] and result["inherited_balances"] == [{"currency_key": "gp", "amount": 7}]
    with engine._db() as db:
        economy = EconomyKernel(engine)
        assert [economy._balance_db(db, "c", kind, who, "gp") for kind, who in
                (("character", "hero"), ("character", "other"), ("location", "town"))] == [0, 9, 1]
        assert [economy._inventory_qty_db(db, "c", "character", who, "tool") for who in ("hero", "other")] == [1, 0]
        assert db.execute("SELECT debt,tax_due,credit,serial FROM personal_accounts WHERE actor_id='hero'").fetchone()[:] == (0, 0, 0, 1)

