"""Check standalone civic offers against real public providers and appointments."""

from standalone_civilization import CIVIC, OFFICE, WARFARE, civilization_options
from test_major_warfare_connection import START, _generated_world, _public_action, _select_character
from test_player_organization_civics import _balance, _world as civic_world
from world_engine.agency import AgencyKernel
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VERSION,
    register_organization_office_setup_db,
)


CAPS = {CIVIC, OFFICE, WARFARE}


def _execute(engine, option, key):
    result = _public_action(
        engine, "hero", option["parameters"], key, capability=option["capability"]
    )
    assert result["status"] == "completed", result
    return result["steps"][0]["result"]


def test_civic_choices_use_only_funded_association_and_public_recipient(tmp_path):
    engine, _civic, faction = civic_world(tmp_path / "civic.sqlite3")
    before = engine.get_campaign("c")
    options = civilization_options(engine, "c", "hero", "town", CAPS)
    assert engine.get_campaign("c") == before
    assert civilization_options(engine, "c", "hero", "far", CAPS) == []
    assert civilization_options(engine, "c", "member", "town", CAPS) == []
    assert civilization_options(engine, "c", "hero", "town", {OFFICE, WARFARE}) == []
    assert {row["capability"] for row in options} == {CIVIC}
    donation = next(row for row in options if row["parameters"]["action"] == "donate_money")
    assert donation["parameters"] == {
        "action": "donate_money", "faction_id": faction, "currency_key": "gp", "amount": 1.0,
    }
    result = _execute(engine, donation, "civic-from-standalone")
    assert result["contribution"]["amount"] == 1
    assert _balance(engine, "faction", faction) == 29
    assert _balance(engine, "location", "town") == 1


def test_office_acceptance_gates_sovereign_choices_and_denies_other_actor(tmp_path):
    engine = _generated_world(tmp_path / "office-war.sqlite3")
    for character in ("hero", "pretender"):
        engine.upsert_character("c", character, character, hp=10, max_hp=10, location="home")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)

    def choices(actor="hero"):
        return civilization_options(engine, "c", actor, "home", CAPS)

    assert choices() == []
    setup = {
        "contract": ORGANIZATION_OFFICE_SETUP_VERSION,
        "policy_id": "home.offer-policy",
        "faction_id": "council",
        "role_id": "steward",
        "objective_id": "appoint.hero",
        "incumbent_npc_id": "incumbent",
        "recipient_id": "hero",
        "source_region": "home",
        "terms_summary": "Accept lawful appointment as Steward.",
        "offer_lifetime_hours": 72,
        "objective_priority": 100,
        "base_utility": 100,
    }
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        register_organization_office_setup_db(
            engine, db, "c", setup, revision=revision, world_time=START
        )
        AgencyKernel(engine).step_db(db, "c", revision, START, lambda *a, **kw: None)

    offered = choices()
    assert {option["capability"] for option in offered} == {OFFICE}
    assert {option["parameters"]["response"] for option in offered} == {"accept", "refuse"}
    assert choices("pretender") == []
    accepted = next(option for option in offered if option["parameters"]["response"] == "accept")
    assert _execute(engine, accepted, "accept-from-standalone")["status"] == "accepted"
    from world_engine import WorldEngine
    engine = WorldEngine(tmp_path / "office-war.sqlite3")
    replay = _public_action(engine, "hero", accepted["parameters"], "accept-from-standalone", capability=OFFICE)
    assert replay["idempotent_replay"] and replay["steps"][0]["result"]["status"] == "accepted"

    command, = choices()
    assert command["capability"] == WARFARE
    assert command["parameters"]["action"] == "take_command"
    assert _execute(engine, command, "take-from-standalone")["command_mode"] == "player"
    order = next(option for option in choices() if option["parameters"]["action"] == "issue_order")
    assert "Mobilize" in order["label"]
    assert _execute(engine, order, "order-from-standalone")["command"]["status"] == "started"

    _select_character(engine, "pretender")
    assert choices("pretender") == []
    assert choices("hero") == []
