"""Disposable-db qualification for private NPC office offers and player consent."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VERSION,
    register_organization_office_setup_db,
)
from world_engine.organization_offices import OrganizationOfficeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel


START = datetime(1492, 1, 1, 12, tzinfo=timezone.utc)


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "office-consent.sqlite3")
    engine.ensure_campaign("c", "Office consent", START.isoformat())
    engine.upsert_location("c", "home", "Home")
    engine.upsert_faction(
        "c", "council", "Council", region="home", leader_id="incumbent"
    )
    engine.upsert_npc(
        "c", "incumbent", "Incumbent", hp=10, max_hp=10,
        location="home", faction_id="council",
    )
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, location="home"
    )
    engine.upsert_character(
        "c", "other", "Other", hp=10, max_hp=10, location="home"
    )
    engine.ensure_save_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    organization = OrganizationKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        organization._save_profile_db(
            db,
            "c",
            "council",
            kind="polity",
            objectives=["Protect home"],
            visibility="public",
            state={
                "civilization_polity": {
                    "contract": "WE-CIV-POLITY-1.0",
                    "founding_location_id": "home",
                    "government_role_id": "steward",
                }
            },
            revision=revision,
            world_time=START.isoformat(),
        )
        organization._save_role_db(
            db,
            "c",
            "council",
            "steward",
            title="Steward",
            rank=100,
            succession_enabled=True,
            state={"government": True},
            revision=revision,
            world_time=START.isoformat(),
        )
        organization._set_membership_db(
            db,
            "c",
            "council",
            "npc",
            "incumbent",
            eligible_role_ids=["steward"],
            state={"constituent": True},
            revision=revision,
            world_time=START.isoformat(),
        )
        organization._assign_role_db(
            db,
            "c",
            "council",
            "steward",
            "npc",
            "incumbent",
            revision=revision,
            world_time=START.isoformat(),
        )
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "home",
            "council",
            reason="existing polity authority",
            revision=revision,
            when=START,
        )
    return engine


def test_trusted_policy_drives_private_npc_offer_and_player_acceptance(tmp_path) -> None:
    engine = _world(tmp_path)
    setup = {
        "contract": ORGANIZATION_OFFICE_SETUP_VERSION,
        "policy_id": "home.steward.appointment",
        "faction_id": "council",
        "role_id": "steward",
        "objective_id": "appoint.hero",
        "incumbent_npc_id": "incumbent",
        "recipient_id": "hero",
        "source_region": "home",
        "terms_summary": "Accept the incumbent's lawful appointment as Steward.",
        "offer_lifetime_hours": 72,
        "objective_priority": 100,
        "base_utility": 100,
    }
    emitted: list[tuple] = []
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        registered = register_organization_office_setup_db(
            engine,
            db,
            "c",
            setup,
            revision=revision,
            world_time=START,
        )
        assert registered["source_created"] is True
        assert db.execute(
            "SELECT COUNT(*) FROM organization_office_offers WHERE campaign_id='c'"
        ).fetchone()[0] == 0
        tally = AgencyKernel(engine).step_db(
            db,
            "c",
            revision,
            START,
            lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
        assert tally["goals_synthesized"] == 1
        assert tally["plan_steps"] == 1

    options = OrganizationOfficeKernel(engine).options("c", "character", "hero")
    assert options["available"] is True
    assert len(options["offers"]) == 1
    offer = options["offers"][0]
    assert offer["terms_summary"] == setup["terms_summary"]
    assert offer["responses"] == ["accept", "refuse"]
    with pytest.raises(PermissionError, match="ACTOR_NOT_SELECTED_SAVE_CHARACTER"):
        OrganizationOfficeKernel(engine).options("c", "character", "other")

    accepted = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key="accept-office",
        enforce_pbem=True,
        pbem_policy_enabled=False,
        intents=[{
            "capability": "player.organization_office.interact",
            "parameters": {
                "action": "respond",
                "offer_id": offer["offer_id"],
                "response": "accept",
            },
        }],
    )
    assert accepted["status"] == "completed", accepted
    assert accepted["steps"][0]["result"]["status"] == "accepted"

    with engine._db() as db:
        role = db.execute(
            """SELECT holder_kind,holder_id FROM organization_roles
                 WHERE campaign_id='c' AND faction_id='council' AND id='steward'"""
        ).fetchone()
        faction = db.execute(
            "SELECT leader_id FROM factions WHERE campaign_id='c' AND id='council'"
        ).fetchone()
        membership = db.execute(
            """SELECT status,eligible_role_ids_json,state_json
                 FROM organization_memberships
                WHERE campaign_id='c' AND faction_id='council'
                  AND actor_kind='character' AND actor_id='hero'"""
        ).fetchone()
        stored_offer = db.execute(
            """SELECT status,visibility,transition FROM organization_office_offers
                WHERE campaign_id='c' AND offer_id=?""",
            (offer["offer_id"],),
        ).fetchone()
        assert tuple(role) == ("character", "hero")
        assert faction["leader_id"] == "hero"
        assert membership["status"] == "active"
        assert "steward" in engine._loads(membership["eligible_role_ids_json"])
        assert engine._loads(membership["state_json"])[
            "organization_office_acceptance"
        ]["offer_id"] == offer["offer_id"]
        assert tuple(stored_offer) == (
            "accepted",
            "private",
            "incumbent_appointment",
        )
        # Acceptance transfers only membership/office/faction leadership.
        assert db.execute(
            "SELECT COUNT(*) FROM owner_balances WHERE campaign_id='c' AND owner_kind='character' AND owner_id='hero'"
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM politics_territorial_control WHERE campaign_id='c' AND controller_faction_id='hero'"
        ).fetchone()[0] == 0
