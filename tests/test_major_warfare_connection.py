"""Public connection evidence for generated polity military command."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_polities import POLITY_CONTRACT
from world_engine.economy import EconomyKernel
from world_engine.generated_military_policy import (
    MILITARY_PROFILE,
    generated_military_policy_db,
)
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VERSION,
    register_organization_office_setup_db,
)
from world_engine.organization_offices import OrganizationOfficeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel
from world_engine.save_slots import SaveSlotKernel


START = datetime(1492, 1, 1, tzinfo=timezone.utc)


def _public_action(
    engine: WorldEngine,
    actor_id: str,
    parameters: dict[str, Any],
    key: str,
    *,
    capability: str = "player.organization_warfare.interact",
) -> dict[str, Any]:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id=actor_id,
        mode="execute",
        intents=[{"capability": capability, "parameters": parameters}],
        enforce_pbem=True,
        pbem_policy_enabled=False,
        idempotency_key=key,
    )


def _generated_world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Generated sovereign warfare", START.isoformat())
    engine.upsert_location("c", "home", "Home")
    engine.upsert_faction(
        "c", "council", "Council", region="home", leader_id="incumbent"
    )
    engine.upsert_npc(
        "c",
        "incumbent",
        "Incumbent",
        hp=10,
        max_hp=10,
        location="home",
        faction_id="council",
    )
    engine.save_item_def("c", "rations", "Rations", base_price=1)
    organization = OrganizationKernel(engine)
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO population_cohorts(
                   campaign_id,id,location_id,species,culture,faction_id,age_band,
                   livelihood,count,birth_rate_annual,death_rate_annual,
                   labor_participation,migration_affinity,health,wealth,
                   transition_rate_annual,state_json,last_processed_world_time,updated_at)
               VALUES('c','generated-levy','home','human','local','council',
                      'adult','civic_levy',12,0,0,.5,1,.8,.5,0,?,?,?)""",
            (
                json.dumps(
                    {
                        "civilization_civic_levy": {
                            "contract": MILITARY_PROFILE,
                            "source_cohort_id": "generated-civilians",
                            "controller_faction_id": "council",
                            "allocated_manpower": 12.0,
                        }
                    }
                ),
                START.isoformat(),
                now,
            ),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "council", "gp", 100)
        economy._set_inventory_qty_db(
            db, "c", "faction", "council", "rations", 5
        )
        db.execute(
            """UPDATE inventories SET metadata_json=?
                 WHERE campaign_id='c' AND owner_kind='faction'
                   AND owner_id='council' AND item_id='rations'""",
            (json.dumps({"civilization_civic_levy": "generated-levy"}),),
        )
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_control_db(
            db,
            "c",
            "home",
            "council",
            reason="generated fixture authority",
            revision=revision,
            when=START,
        )
        organization._save_profile_db(
            db,
            "c",
            "council",
            kind="polity",
            objectives=["Protect home"],
            visibility="public",
            state={
                "civilization_polity": {
                    "contract": POLITY_CONTRACT,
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
        military_policy = generated_military_policy_db(
            engine,
            db,
            "c",
            faction_id="council",
            location_id="home",
            profile=MILITARY_PROFILE,
        )
        assert military_policy is not None
        configured = CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {
                "id": "home-polity",
                "domain": "strategy",
                "faction_id": "council",
                "location_id": "home",
                "policy": {"polity": military_policy},
            },
            revision=revision,
            when=START,
        )
        assert configured["status"] == "configured"
    return engine


def _select_character(engine: WorldEngine, character_id: str) -> None:
    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id=? WHERE campaign_id='c'",
            (character_id,),
        )


def test_generated_policy_public_sovereign_command_mobilizes_real_resources(
    tmp_path: Path,
) -> None:
    engine = _generated_world(tmp_path / "warfare-connection.sqlite3")

    with engine._db() as db:
        row = db.execute(
            """SELECT s.id,s.faction_id,s.location_id,s.policy_json,
                      p.state_json AS profile_state_json,f.leader_id
                 FROM civilization_scopes AS s
                 JOIN organization_profiles AS p
                   ON p.campaign_id=s.campaign_id AND p.faction_id=s.faction_id
                  AND p.kind='polity' AND p.status='active'
                 JOIN factions AS f
                   ON f.campaign_id=s.campaign_id AND f.id=s.faction_id
                WHERE s.campaign_id='c' AND s.domain='strategy'
                  AND s.policy_json LIKE '%polity.force.mobilize%'
                ORDER BY s.id LIMIT 1"""
        ).fetchone()
        assert row is not None
        policy_document = engine._loads(row["policy_json"])
        polity_policy = policy_document["polity"]
        assert polity_policy.get("command_mode", "autonomous") == "autonomous"
        assert polity_policy["allowed_kinds"] == ["polity.force.mobilize"]
        mobilization = polity_policy["mobilizations"][0]
        polity_state = engine._loads(row["profile_state_json"])[
            "civilization_polity"
        ]
        scope_id = str(row["id"])
        faction_id = str(row["faction_id"])
        location_id = str(row["location_id"])
        incumbent_id = str(row["leader_id"])
        role_id = str(polity_state["government_role_id"])

        levy = db.execute(
            """SELECT count,state_json FROM population_cohorts
                 WHERE campaign_id='c' AND id=?""",
            (mobilization["source_cohort_id"],),
        ).fetchone()
        supply = db.execute(
            """SELECT qty,metadata_json FROM inventories
                 WHERE campaign_id='c' AND owner_kind='faction'
                   AND owner_id=? AND item_id=?""",
            (faction_id, mobilization["supply_item_id"]),
        ).fetchone()
        assert levy is not None and supply is not None
        assert engine._loads(levy["state_json"])["civilization_civic_levy"][
            "controller_faction_id"
        ] == faction_id
        assert engine._loads(supply["metadata_json"])[
            "civilization_civic_levy"
        ] == mobilization["source_cohort_id"]

    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, location=location_id
    )
    engine.upsert_character(
        "c", "pretender", "Pretender", hp=10, max_hp=10, location=location_id
    )
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )

    now = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    setup = {
        "contract": ORGANIZATION_OFFICE_SETUP_VERSION,
        "policy_id": f"{scope_id}.appoint-hero",
        "faction_id": faction_id,
        "role_id": role_id,
        "objective_id": f"{scope_id}.appoint-hero.objective",
        "incumbent_npc_id": incumbent_id,
        "recipient_id": "hero",
        "source_region": location_id,
        "terms_summary": "Accept lawful command of the generated polity.",
        "offer_lifetime_hours": 72,
        "objective_priority": 100,
        "base_utility": 100,
    }
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        registered = register_organization_office_setup_db(
            engine,
            db,
            "c",
            setup,
            revision=revision,
            world_time=now,
        )
        assert registered["source_created"] is True
        AgencyKernel(engine).step_db(
            db, "c", revision, now, lambda *args, **kwargs: None
        )

    office_options = OrganizationOfficeKernel(engine).options(
        "c", "character", "hero"
    )
    offer = next(
        item
        for item in office_options["offers"]
        if item["faction"]["id"] == faction_id and item["role"]["id"] == role_id
    )
    accepted = _public_action(
        engine,
        "hero",
        {"action": "respond", "offer_id": offer["offer_id"], "response": "accept"},
        "accept-generated-sovereignty",
        capability="player.organization_office.interact",
    )
    assert accepted["status"] == "completed", accepted
    assert accepted["steps"][0]["result"]["status"] == "accepted"

    with engine._db() as db:
        role = db.execute(
            """SELECT holder_kind,holder_id FROM organization_roles
                 WHERE campaign_id='c' AND faction_id=? AND id=?""",
            (faction_id, role_id),
        ).fetchone()
        leader = db.execute(
            "SELECT leader_id FROM factions WHERE campaign_id='c' AND id=?",
            (faction_id,),
        ).fetchone()
        assert tuple(role) == ("character", "hero")
        assert leader["leader_id"] == "hero"

    _select_character(engine, "pretender")
    wrong_actor = _public_action(
        engine,
        "pretender",
        {"action": "take_command", "scope_id": scope_id},
        "pretender-take-command",
    )
    assert wrong_actor["status"] == "failed", wrong_actor
    assert (
        wrong_actor["steps"][0]["error"]["code"]
        == "ACTION_REFERENCE_NOT_AVAILABLE"
    )
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_warfare_commands
                 WHERE campaign_id='c'"""
        ).fetchone()[0] == 0

    _select_character(engine, "hero")
    taken = _public_action(
        engine,
        "hero",
        {"action": "take_command", "scope_id": scope_id},
        "hero-take-command",
    )
    assert taken["status"] == "completed", taken
    assert taken["steps"][0]["result"]["command_mode"] == "player"

    options = _public_action(
        engine, "hero", {"action": "options"}, "hero-warfare-options"
    )
    assert options["status"] == "completed", options
    scope = next(
        item
        for item in options["steps"][0]["result"]["scopes"]
        if item["scope_id"] == scope_id
    )
    assert scope["command_mode"] == "player"
    assert scope["available_actions"] == ["release_command", "issue_order"]
    assert len(scope["candidates"]) == 1
    candidate = scope["candidates"][0]
    assert candidate["kind"] == "polity.force.mobilize"
    assert candidate["details"] == {
        key: mobilization[key]
        for key in (
            "force_id",
            "name",
            "source_cohort_id",
            "manpower",
            "force_type",
            "readiness",
            "morale",
            "currency_key",
            "currency_cost",
            "supply_item_id",
            "supply_qty",
        )
    } | {"location_id": location_id}

    with engine._db() as db:
        economy = EconomyKernel(engine)
        balance_before = economy._balance_db(
            db, "c", "faction", faction_id, mobilization["currency_key"]
        )
        supply_before = economy._inventory_qty_db(
            db,
            "c",
            "faction",
            faction_id,
            mobilization["supply_item_id"],
        )
        population_before = float(
            db.execute(
                """SELECT count FROM population_cohorts
                     WHERE campaign_id='c' AND id=?""",
                (mobilization["source_cohort_id"],),
            ).fetchone()[0]
        )

    ordered = _public_action(
        engine,
        "hero",
        {
            "action": "issue_order",
            "scope_id": scope_id,
            "candidate_id": candidate["candidate_id"],
        },
        "hero-mobilize-generated-levy",
    )
    assert ordered["status"] == "completed", ordered
    command = ordered["steps"][0]["result"]["command"]
    assert command["status"] == "started"
    assert command["kind"] == "polity.force.mobilize"
    assert command["politics"]["id"] == mobilization["force_id"]
    assert command["politics"]["status"] == "mobilized"

    with engine._db() as db:
        economy = EconomyKernel(engine)
        force = db.execute(
            """SELECT faction_id,source_cohort_id,manpower,status,
                      supply_item_id,supply_remaining,manpower_commitment_id
                 FROM politics_forces WHERE campaign_id='c' AND id=?""",
            (mobilization["force_id"],),
        ).fetchone()
        commitment = db.execute(
            """SELECT resource_kind,resource_key,amount,status
                 FROM politics_commitments WHERE campaign_id='c' AND id=?""",
            (force["manpower_commitment_id"],),
        ).fetchone()
        assert (
            force["faction_id"],
            force["source_cohort_id"],
            float(force["manpower"]),
            force["status"],
            force["supply_item_id"],
            float(force["supply_remaining"]),
        ) == (
            faction_id,
            mobilization["source_cohort_id"],
            pytest.approx(mobilization["manpower"]),
            "mobilized",
            mobilization["supply_item_id"],
            pytest.approx(mobilization["supply_qty"]),
        )
        assert tuple(commitment) == (
            "manpower",
            mobilization["source_cohort_id"],
            pytest.approx(mobilization["manpower"]),
            "reserved",
        )
        assert economy._balance_db(
            db, "c", "faction", faction_id, mobilization["currency_key"]
        ) == pytest.approx(balance_before - mobilization["currency_cost"])
        assert economy._inventory_qty_db(
            db,
            "c",
            "faction",
            faction_id,
            mobilization["supply_item_id"],
        ) == pytest.approx(supply_before - mobilization["supply_qty"])
        assert db.execute(
            """SELECT count FROM population_cohorts
                 WHERE campaign_id='c' AND id=?""",
            (mobilization["source_cohort_id"],),
        ).fetchone()[0] == pytest.approx(population_before)
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_warfare_commands
                 WHERE campaign_id='c'"""
        ).fetchone()[0] == 2
