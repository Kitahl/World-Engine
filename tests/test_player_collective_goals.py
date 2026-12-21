from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from world_engine.institutions import InstitutionKernel
from world_engine.legacy_life_action_providers import OrganizationInteractContract
from world_engine.organizations import OrganizationKernel
from world_engine.player_organizations import (
    PlayerOrganizationError,
    PlayerOrganizationKernel,
)
from world_engine.save_slots import SaveSlotKernel

START = datetime(1492, 1, 1, 8, tzinfo=timezone.utc)
POLICY_ID = "local_repair"


def _dispatch(
    kernel: PlayerOrganizationKernel,
    action: str,
    *,
    key: str | None = None,
    actor_id: str = "hero",
    **parameters,
) -> dict:
    payload = {"action": action, **parameters}
    if key is not None:
        payload["_server_execution_key"] = key
    return kernel.dispatch(
        "c", actor_kind="character", actor_id=actor_id, payload=payload
    )


def _public_turn(
    engine: WorldEngine, capability: str, parameters: dict, key: str
) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=[{"capability": capability, "parameters": parameters}],
        idempotency_key=key,
        enforce_pbem=True,
        pbem_policy_enabled=False,
    )


def _database_dump(engine: WorldEngine) -> tuple[str, ...]:
    with engine._db() as db:
        return tuple(db.iterdump())


def _world(path: Path) -> tuple[WorldEngine, PlayerOrganizationKernel, str]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Collective goals", START.isoformat())
    engine.upsert_location("c", "town", "Town", region="heartland")
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_character(
        "c", "member", "Member", hp=10, max_hp=10, location="town"
    )
    engine.upsert_npc(
        "c",
        "steward",
        "Steward",
        hp=8,
        max_hp=8,
        location="town",
        stats={
            "player_organization_willingness": {
                "version": 1,
                "status": "willing",
            }
        },
    )
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    kernel = PlayerOrganizationKernel(engine)
    formed = _dispatch(
        kernel,
        "form",
        key="form",
        name="Lantern Circle",
        purpose="Commission repairs for observed public needs.",
    )
    faction_id = formed["organization"]["faction_id"]
    # Trusted campaign authoring explicitly establishes allegiance. Public
    # organization membership and role assignment do not control NPC faction.
    with engine._write_db() as db:
        db.execute(
            "UPDATE npcs SET faction_id=? WHERE campaign_id='c' AND id='steward'",
            (faction_id,),
        )
    _dispatch(kernel, "invite", key="invite", faction_id=faction_id, npc_id="steward")
    _dispatch(
        kernel,
        "create_role",
        key="create-role",
        faction_id=faction_id,
        role_id="mission_steward",
        title="Mission steward",
        rank=10,
        succession_enabled=False,
    )
    _dispatch(
        kernel,
        "assign_role",
        key="assign-role",
        faction_id=faction_id,
        role_id="mission_steward",
        npc_id="steward",
    )

    organizations = OrganizationKernel(engine)
    profile = organizations.get_profile("c", faction_id)
    objective_id = kernel.preauthorized_mission_objective_id(
        "c", faction_id, "mission_steward", POLICY_ID
    )
    authored_objective = {
        "id": objective_id,
        "role_id": "mission_steward",
        "desired_state": {f"institution_mission.{POLICY_ID}": True},
        "priority": 50.0,
    }
    organizations.save_profile(
        "c",
        faction_id,
        kind=str(profile["kind"]),
        objectives=profile["objectives"],
        visibility=str(profile["visibility"]),
        state={**profile["state"], "agency_objectives": [authored_objective]},
    )
    template = {
        "template_id": "public_repair",
        "visibility": "public",
        "bindings": {"patron": {"kind": "faction"}},
        "quest": {
            "id": "public_repair",
            "title": "Repair the town well",
            "status": "inactive",
            "owner_id": "$patron.id",
            "region": "town",
            "objectives": ["Repair the observed damage"],
        },
        "nodes": [
            {
                "id": "done",
                "status": "active",
                "state": {"terminal": True},
                "success": {
                    "event": {
                        "event_type": "repair_completed",
                        "sensitivity": "PUBLIC",
                        "scope_type": "WORLD",
                    }
                },
            }
        ],
        "edges": [],
    }
    with engine._write_db() as db:
        InstitutionKernel(engine).register_mission_template_db(
            db,
            "c",
            "public_repair",
            template,
            condition_event_type="repair_needed",
        )
        AgencyKernel(engine).register_institution_mission_policy_db(
            db,
            "c",
            POLICY_ID,
            faction_id=faction_id,
            role_id="mission_steward",
            objective_id=objective_id,
            source_event_type="repair_needed",
            source_region="town",
            template_id="public_repair",
            currency_key="gp",
            amount=10,
            max_attempts=2,
            base_utility=5,
        )
        EconomyKernel(engine)._set_balance_db(
            db, "c", "character", "hero", "gp", 20
        )
    profile = organizations.get_profile("c", faction_id)
    organizations.save_profile(
        "c",
        faction_id,
        kind=str(profile["kind"]),
        objectives=profile["objectives"],
        visibility=str(profile["visibility"]),
        state={**profile["state"], "agency_objectives": []},
    )
    _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "set_resource_policy",
            "faction_id": faction_id,
            "currency_key": "gp",
            "max_money_contribution": 20,
            "max_item_contribution_qty": 10,
            "max_labor_minutes": 60,
            "max_money_benefit": 20,
            "max_item_benefit_qty": 10,
        },
        "resource-policy",
    )
    contributed = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "contribute_money",
            "faction_id": faction_id,
            "currency_key": "gp",
            "amount": 20,
        },
        "fund-mission",
    )
    assert contributed["status"] == "completed", contributed
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        engine._insert_event(
            db,
            "c",
            revision,
            "repair_needed",
            "The town well needs repair.",
            region="town",
            sensitivity="PUBLIC",
            scope_type="WORLD",
        )
    return engine, kernel, faction_id


def test_mission_goal_option_is_closed_pure_and_revalidated(tmp_path: Path) -> None:
    engine, kernel, faction_id = _world(tmp_path / "closed.sqlite3")
    before = _database_dump(engine)
    options = _dispatch(
        kernel,
        "objective_options",
        faction_id=faction_id,
        role_id="mission_steward",
    )
    assert _database_dump(engine) == before
    assert options["options"] == [
        {
            "objective_option_id": f"publish_institution_mission:{POLICY_ID}",
            "objective_kind": "publish_institution_mission",
            "description": (
                "Publish one preauthorized, faction-funded public mission "
                "for a currently observed local need."
            ),
        }
    ]
    serialized = repr(options)
    for hidden in (
        "public_repair",
        "repair_needed",
        "institution_mission.",
        "desired_state",
        "operator_id",
        "amount",
    ):
        assert hidden not in serialized

    adapter = TypeAdapter(OrganizationInteractContract)
    validated = adapter.validate_python(
        {
            "action": "delegate_objective",
            "faction_id": faction_id,
            "role_id": "mission_steward",
            "objective_option_id": f"publish_institution_mission:{POLICY_ID}",
        }
    )
    assert validated.objective_option_id.endswith(POLICY_ID)
    with pytest.raises(ValidationError):
        adapter.validate_python(
            {
                "action": "delegate_objective",
                "faction_id": faction_id,
                "role_id": "mission_steward",
                "objective_option_id": "custom_collective_effect",
            }
        )
    with pytest.raises(PlayerOrganizationError, match="parameters are not exact"):
        kernel.dispatch(
            "c",
            actor_kind="character",
            actor_id="hero",
            payload={
                "action": "delegate_objective",
                "faction_id": faction_id,
                "role_id": "mission_steward",
                "objective_option_id": f"publish_institution_mission:{POLICY_ID}",
                "desired_state": {"arbitrary": True},
                "_server_execution_key": "forged",
            },
        )

    with engine._write_db() as db:
        db.execute(
            """UPDATE owner_balances SET amount=0
               WHERE campaign_id='c' AND owner_kind='faction'
                 AND owner_id=? AND currency_key='gp'""",
            (faction_id,),
        )
    with pytest.raises(PlayerOrganizationError, match="no longer available"):
        _dispatch(
            kernel,
            "delegate_objective",
            key="stale-mission",
            faction_id=faction_id,
            role_id="mission_steward",
            objective_option_id=f"publish_institution_mission:{POLICY_ID}",
        )
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_commands
               WHERE campaign_id='c' AND command_id LIKE 'player-organization:%'
                 AND action='delegate_objective'"""
        ).fetchone()[0] == 0


def test_mission_goal_backend_failure_rolls_back(tmp_path: Path, monkeypatch) -> None:
    engine, kernel, faction_id = _world(tmp_path / "rollback.sqlite3")
    before_revision = engine.get_campaign("c")["revision"]

    def fail(*_args, **_kwargs):
        raise RuntimeError("profile write failed")

    monkeypatch.setattr(kernel.organizations, "_save_profile_db", fail)
    with pytest.raises(RuntimeError, match="profile write failed"):
        _dispatch(
            kernel,
            "delegate_objective",
            key="rollback-mission",
            faction_id=faction_id,
            role_id="mission_steward",
            objective_option_id=f"publish_institution_mission:{POLICY_ID}",
        )
    assert engine.get_campaign("c")["revision"] == before_revision
    profile = OrganizationKernel(engine).get_profile("c", faction_id)
    assert profile["state"]["agency_objectives"] == []
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_commands
               WHERE campaign_id='c' AND action='delegate_objective'"""
        ).fetchone()[0] == 0


def test_public_collective_goal_publishes_real_funded_mission(tmp_path: Path) -> None:
    engine, _kernel, faction_id = _world(tmp_path / "public.sqlite3")
    options_turn = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "objective_options",
            "faction_id": faction_id,
            "role_id": "mission_steward",
        },
        "mission-options",
    )
    assert options_turn["status"] == "completed", options_turn
    option = options_turn["steps"][0]["result"]["options"][0]
    delegated = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "delegate_objective",
            "faction_id": faction_id,
            "role_id": "mission_steward",
            "objective_option_id": option["objective_option_id"],
        },
        "delegate-mission",
    )
    assert delegated["status"] == "completed", delegated
    assert delegated["pbem"]["enforced"] is False
    assert delegated["steps"][0]["action_time"]["applied_minutes"] == 0
    assert delegated["steps"][0]["result"]["objective"]["objective_kind"] == (
        "publish_institution_mission"
    )
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    advanced = _public_turn(
        engine, "world.advance", {"minutes": 1_440}, "advance-mission-agency"
    )
    assert advanced["status"] == "completed", advanced
    status = _public_turn(
        engine,
        "player.organizations.interact",
        {"action": "objective_status", "faction_id": faction_id},
        "mission-status",
    )
    assert status["status"] == "completed", status
    public_objective = status["steps"][0]["result"]["objectives"][0]
    assert public_objective["objective_kind"] == "publish_institution_mission"
    assert public_objective["scheduler_status"] == "completed"
    assert POLICY_ID not in repr(public_objective)

    mission_offers = _public_turn(
        engine,
        "institutions.interact",
        {"action": "mission_offers"},
        "read-mission-offers",
    )
    assert mission_offers["status"] == "completed", mission_offers
    assert len(mission_offers["steps"][0]["result"]["missions"]) == 1
    with engine._db() as db:
        goal = db.execute(
            """SELECT status,source_kind,actor_kind,actor_id FROM agency_goals
               WHERE campaign_id='c'"""
        ).fetchone()
        step = db.execute(
            """SELECT operator_id FROM agency_plan_steps
               WHERE campaign_id='c' ORDER BY plan_id,step_index LIMIT 1"""
        ).fetchone()
        proposal = db.execute(
            """SELECT status,recipient_id,quest_id FROM institution_mission_proposals
               WHERE campaign_id='c'"""
        ).fetchone()
        quest = db.execute(
            "SELECT status FROM quests WHERE campaign_id='c' AND id=?",
            (proposal["quest_id"],),
        ).fetchone()
        balance = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind='faction'
                 AND owner_id=? AND currency_key='gp'""",
            (faction_id,),
        ).fetchone()
        receipt = db.execute(
            """SELECT idempotency_key FROM mechanism_execution_receipts
               WHERE campaign_id='c' AND idempotency_key LIKE 'agency:%'"""
        ).fetchone()
    assert tuple(goal) == ("completed", "organization", "npc", "steward")
    assert step["operator_id"].startswith("imop_")
    assert tuple(proposal)[:2] == ("offered", None)
    assert quest["status"] == "inactive"
    assert float(balance["amount"]) == 10.0
    assert receipt is not None

    withdrawn = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "withdraw_objective",
            "faction_id": faction_id,
            "objective_id": public_objective["objective_id"],
        },
        "withdraw-published-mission",
    )
    result = withdrawn["steps"][0]["result"]
    assert result["scheduler_status"] == "completed"
    assert result["existing_mission_offer_unchanged"] is True
    with engine._db() as db:
        assert db.execute(
            """SELECT status FROM institution_mission_proposals
               WHERE campaign_id='c'"""
        ).fetchone()[0] == "offered"


def test_faction_change_after_delegation_cannot_spend_former_faction_funds(
    tmp_path: Path,
) -> None:
    engine, _kernel, faction_id = _world(tmp_path / "stale-faction.sqlite3")
    option = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "objective_options",
            "faction_id": faction_id,
            "role_id": "mission_steward",
        },
        "stale-faction-options",
    )["steps"][0]["result"]["options"][0]
    delegated = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "delegate_objective",
            "faction_id": faction_id,
            "role_id": "mission_steward",
            "objective_option_id": option["objective_option_id"],
        },
        "stale-faction-delegate",
    )
    assert delegated["status"] == "completed", delegated

    engine.upsert_faction("c", "outsiders", "Outsiders")
    with engine._write_db() as db:
        db.execute(
            """UPDATE npcs SET faction_id='outsiders'
               WHERE campaign_id='c' AND id='steward'"""
        )
        policy = db.execute(
            """SELECT * FROM agency_institution_mission_policies
               WHERE campaign_id='c' AND id=?""",
            (POLICY_ID,),
        ).fetchone()
        agency = AgencyKernel(engine)
        allowed, reason = agency._institution_mission_actor_allowed_db(
            db, "c", policy, "steward"
        )
        assert (allowed, reason) == (False, "actor_faction_not_authorized")
        preflight = agency._institution_mission_effect_db(
            db,
            "c",
            {
                "op": "institution.mission.propose",
                "binding": "actor",
                "policy_id": POLICY_ID,
            },
            {"actor": {"kind": "npc", "id": "steward"}},
            phase="preflight",
            revision=None,
            world_time=engine.get_campaign("c")["world_time"],
        )
        assert preflight == {
            "passed": False,
            "reason_code": "actor_faction_not_authorized",
        }

    advanced = _public_turn(
        engine,
        "world.advance",
        {"minutes": 1_440},
        "stale-faction-advance",
    )
    assert advanced["status"] == "completed", advanced
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM institution_mission_proposals
               WHERE campaign_id='c'"""
        ).fetchone()[0] == 0
        balance = db.execute(
            """SELECT amount FROM owner_balances
               WHERE campaign_id='c' AND owner_kind='faction'
                 AND owner_id=? AND currency_key='gp'""",
            (faction_id,),
        ).fetchone()
        assert float(balance["amount"]) == 20.0
