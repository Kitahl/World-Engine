"""A public institution favor may name only eligible people and public goods."""

import pytest

import test_institution_favor_bootstrap as favor
from standalone_trade_offers import mission_choices
from world_engine.choice_discovery import rank_choices
from world_engine.economy import EconomyKernel
from world_engine.institution_mission_setup import (
    INSTITUTION_FAVOR_SOURCE_EVENT,
    InstitutionFavorSetupError,
    register_institution_favor_setup_db,
)
from world_engine.interaction_offers import interaction_offers
from world_engine.player_interactions import PlayerInteractionKernel
from world_engine.public_institutions import PublicInstitutionKernel


@pytest.fixture
def unregistered_world(tmp_path, monkeypatch):
    with monkeypatch.context() as setup:
        setup.setattr(favor, "register_institution_favor_setup_db", lambda *args: None)
        engine, _ = favor._world(tmp_path)
    return engine


def _registration_state(engine):
    with engine._db() as db:
        return (
            tuple(db.execute("SELECT revision,world_time FROM campaigns WHERE id='c'").fetchone()),
            db.execute("SELECT COUNT(*) FROM events WHERE campaign_id='c'").fetchone()[0],
            db.execute("SELECT COUNT(*) FROM institution_mission_templates WHERE campaign_id='c'").fetchone()[0],
            db.execute("SELECT COUNT(*) FROM agency_institution_mission_policies WHERE campaign_id='c'").fetchone()[0],
            db.execute("SELECT COUNT(*) FROM institution_mission_proposals WHERE campaign_id='c'").fetchone()[0],
            db.execute("SELECT COUNT(*) FROM politics_commitments WHERE campaign_id='c'").fetchone()[0],
            EconomyKernel(engine)._balance_db(db, "c", "faction", "council", "gp"),
        )


@pytest.mark.parametrize(("invalidate", "message"), [
    ("UPDATE economy_markets SET visibility='private'", "public local market stock"),
    ("""UPDATE economy_markets SET state_json='{"hidden":true}'""", "public local market stock"),
    ("""UPDATE economy_market_items SET state_json='{"visibility":"secret"}'""", "public local market stock"),
    ("""UPDATE item_defs SET metadata_json='{"visibility":"private"}'""", "public local market stock"),
    ("""UPDATE inventories SET metadata_json='{"hidden":true}'""", "public local market stock"),
    ("UPDATE inventories SET qty=0.9999999", "public local market stock"),
    ("""UPDATE npcs SET stats_json='{"hidden":true}' WHERE id='beneficiary'""", "public local interaction"),
    ("""UPDATE npcs SET stats_json='{"wilderness_creature":true}' WHERE id='beneficiary'""", "public local interaction"),
    ("""UPDATE npcs SET stats_json='{"visibility":"secret"}' WHERE id='clerk'""", "public local interaction"),
    ("""UPDATE npcs SET stats_json='{"animal_husbandry":{}}' WHERE id='clerk'""", "public local interaction"),
    ("UPDATE organization_memberships SET visibility='private'", "assigned capable local NPC"),
    ("UPDATE organization_profiles SET visibility='private'", "active public organization"),
], ids=[
    "private-market", "hidden-market-state", "hidden-listing", "private-item", "hidden-market-stack",
    "fraction-short-of-one", "hidden-beneficiary", "animal-beneficiary",
    "hidden-operator", "animal-operator", "private-membership", "private-organization",
])
def test_invalid_favor_leaves_no_public_request_or_commitment(unregistered_world, invalidate, message):
    engine = unregistered_world
    with engine._write_db() as db:
        db.execute(invalidate)
    before = _registration_state(engine)
    assert before[2:6] == (0, 0, 0, 0)

    with pytest.raises(InstitutionFavorSetupError, match=message):
        with engine._write_db() as db:
            register_institution_favor_setup_db(engine, db, "c", favor._setup())

    assert _registration_state(engine) == before
    with engine._db() as db:
        assert not db.execute("SELECT 1 FROM events WHERE campaign_id='c' AND event_type=?",
                              (INSTITUTION_FAVOR_SOURCE_EVENT,)).fetchone()


def test_public_favor_keeps_full_supported_names_in_mission_and_gift_search(unregistered_world):
    engine = unregistered_world
    beneficiary = "Mara " + "b" * 195
    item = "Red Apple " + "a" * 190
    objective = f"Give 1 {item} to {beneficiary}."
    assert len(beneficiary) == len(item) == 200
    assert len(objective) == 412
    setup = favor._setup()
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET name=? WHERE campaign_id='c' AND id='beneficiary'", (beneficiary,))
        db.execute("UPDATE item_defs SET name=? WHERE campaign_id='c' AND id='apple'", (item,))
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 20)
        registered = register_institution_favor_setup_db(engine, db, "c", setup)
        assert register_institution_favor_setup_db(engine, db, "c", setup) == registered
    assert registered["template"]["template"]["quest"]["objectives"] == [objective]
    with engine._db() as db:
        request, = db.execute(
            """SELECT summary,actor_id,target_id,sensitivity,scope_type FROM events
               WHERE campaign_id='c' AND event_type=?""", (INSTITUTION_FAVOR_SOURCE_EVENT,),
        ).fetchall()
    assert tuple(request) == (f"{beneficiary} needs 1 {item}.", "clerk", "beneficiary", "PUBLIC", "WORLD")

    proposal = favor._offer(engine)
    listing = PublicInstitutionKernel(engine).interact("c", "mission_offers", "character", "hero", {})
    mission, = listing["missions"]
    assert mission["proposal_id"] == proposal["id"]
    assert mission["objectives"] == [objective]
    accept, = [choice for choice in mission_choices(listing)
               if choice["parameters"]["action"] == "accept_mission"]
    assert objective in accept["label"]

    purchased = engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", enforce_pbem=True, pbem_policy_enabled=False,
        idempotency_key="favor-visibility-purchase",
        intents=[{"capability": "economy.interact",
                  "parameters": {"action": "buy", "item_id": "apple", "market_id": "town_market", "qty": 1}}],
    )
    assert purchased["status"] == "completed", purchased
    with engine._db() as db:
        interactions = PlayerInteractionKernel(engine)
        actor = interactions._character_db(db, "c", "hero")
        offers = list(interaction_offers(interactions._options_db(db, "c", actor, expanded=True)))
    gift, = rank_choices(objective.removesuffix("."), offers)
    assert gift["label"] + "." == objective
    assert gift["parameters"] == {"action": "gift", "npc_id": "beneficiary", "item_id": "apple", "qty": 1}


def test_replay_preserves_a_previously_registered_short_objective(unregistered_world):
    engine = unregistered_world
    setup = favor._setup()
    name = "M" * 100
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET name=? WHERE campaign_id='c' AND id='beneficiary'", (name,))
        prior = register_institution_favor_setup_db(engine, db, "c", setup)
        db.execute("UPDATE npcs SET name=? WHERE campaign_id='c' AND id='beneficiary'", (name + " extended",))
        repeated = register_institution_favor_setup_db(engine, db, "c", setup)
    assert repeated == prior
