from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from world_engine.legacy_life_action_providers import OrganizationInteractContract
from world_engine.npc_life import NpcLifeKernel
from world_engine.organizations import OrganizationKernel
from world_engine.player_organizations import (
    PlayerOrganizationError,
    PlayerOrganizationKernel,
)
from world_engine.save_slots import SaveSlotKernel

START = datetime(1492, 1, 1, 8, tzinfo=timezone.utc)


def _dispatch(
    kernel: PlayerOrganizationKernel,
    action: str,
    *,
    actor_id: str = "hero",
    key: str | None = None,
    **parameters,
):
    payload = {"action": action, **parameters}
    if key is not None:
        payload["_server_execution_key"] = key
    return kernel.dispatch(
        "c", actor_kind="character", actor_id=actor_id, payload=payload
    )


def _world(path: Path) -> tuple[WorldEngine, PlayerOrganizationKernel, str]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Organization objectives", START.isoformat())
    engine.upsert_location("c", "town", "Town", region="heartland")
    engine.upsert_location("c", "shop", "Shop", region="heartland")
    engine.save_location_link("c", "town", "shop", 0.5, bidirectional=True)
    engine.upsert_character("c", "hero", "Hero", hp=10, max_hp=10, location="town")
    engine.upsert_character(
        "c", "member", "Member", hp=10, max_hp=10, location="town"
    )
    engine.upsert_npc(
        "c",
        "worker",
        "Worker",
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
    with engine._write_db() as db:
        kernel.install_schema_db(db)

    formed = _dispatch(
        kernel,
        "form",
        key="form",
        name="Lantern Circle",
        purpose="Keep useful work moving.",
    )
    faction_id = formed["organization"]["faction_id"]
    _dispatch(kernel, "invite", key="invite", faction_id=faction_id, npc_id="worker")
    _dispatch(
        kernel,
        "create_role",
        key="create-role",
        faction_id=faction_id,
        role_id="steward",
        title="Steward",
        rank=10,
        succession_enabled=False,
    )
    _dispatch(
        kernel,
        "assign_role",
        key="assign-role",
        faction_id=faction_id,
        role_id="steward",
        npc_id="worker",
    )

    life = NpcLifeKernel(engine)
    life.create_job(
        "c",
        "shop-shift",
        "labor",
        "Shop shift",
        location_id="shop",
        capacity=1,
        metadata={"advertisement": {"visibility": "public"}},
    )
    life.save_employment_terms(
        "c",
        "shop-shift",
        employer_kind="location",
        employer_id="shop",
        wage_amount=2,
        shift_minutes=480,
        max_commute_hours=2,
        wage_mode="completed_shift",
    )
    with engine._write_db() as db:
        life._ensure_employment_operators_db(db, "c")
        EconomyKernel(engine)._set_balance_db(
            db, "c", "location", "shop", "gp", 100
        )
    return engine, kernel, faction_id


def _objective_option(kernel: PlayerOrganizationKernel, faction_id: str) -> dict:
    result = _dispatch(
        kernel,
        "objective_options",
        faction_id=faction_id,
        role_id="steward",
    )
    assert result["availability"] == "available"
    assert result["options"] == [
        {
            "objective_option_id": "seek_paid_work",
            "objective_kind": "seek_paid_work",
            "description": "Seek currently eligible paid work.",
        }
    ]
    assert "job_id" not in repr(result)
    assert "operator" not in repr(result)
    assert "desired_state" not in repr(result)
    return result["options"][0]


def _database_dump(engine: WorldEngine) -> tuple[str, ...]:
    with engine._db() as db:
        return tuple(db.iterdump())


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


def test_closed_contract_and_current_role_authority(tmp_path: Path) -> None:
    engine, kernel, faction_id = _world(tmp_path / "world.sqlite3")
    before_options = _database_dump(engine)
    option = _objective_option(kernel, faction_id)
    assert _database_dump(engine) == before_options

    adapter = TypeAdapter(OrganizationInteractContract)
    assert adapter.validate_python(
        {
            "action": "delegate_objective",
            "faction_id": faction_id,
            "role_id": "steward",
            "objective_option_id": option["objective_option_id"],
        }
    ).objective_option_id == "seek_paid_work"
    with pytest.raises(ValidationError):
        adapter.validate_python(
            {
                "action": "delegate_objective",
                "faction_id": faction_id,
                "role_id": "steward",
                "objective_option_id": "custom_effect",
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
                "role_id": "steward",
                "objective_option_id": "seek_paid_work",
                "desired_state": {"arbitrary": True},
                "_server_execution_key": "forged-effect",
            },
        )

    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id='member' WHERE campaign_id='c'"
        )
    _dispatch(kernel, "join", key="join-member", actor_id="member", faction_id=faction_id)
    with pytest.raises(PermissionError, match="only the association leader"):
        _dispatch(
            kernel,
            "objective_options",
            actor_id="member",
            faction_id=faction_id,
            role_id="steward",
        )

    organizations = OrganizationKernel(engine)
    engine.upsert_faction("c", "foreign", "Foreign")
    organizations.save_profile("c", "foreign", kind="guild", visibility="public")
    with pytest.raises(KeyError, match="player-founded"):
        _dispatch(
            kernel,
            "objective_status",
            actor_id="member",
            faction_id="foreign",
        )


def test_delegate_persists_and_real_agency_reserves_work(tmp_path: Path) -> None:
    engine, kernel, faction_id = _world(tmp_path / "world.sqlite3")
    option = _objective_option(kernel, faction_id)
    before = engine.get_campaign("c")
    parameters = {
        "faction_id": faction_id,
        "role_id": "steward",
        "objective_option_id": option["objective_option_id"],
    }
    assert kernel.quote_duration("c", "hero", {"action": "delegate_objective", **parameters}) == 0
    delegated = _dispatch(kernel, "delegate_objective", key="delegate", **parameters)
    replay = _dispatch(kernel, "delegate_objective", key="delegate", **parameters)
    assert replay == delegated
    assert delegated["duration_minutes"] == 0
    assert delegated["objective"]["scheduler_status"] == "pending_scheduler"
    assert engine.get_campaign("c")["world_time"] == before["world_time"]

    profile = OrganizationKernel(engine).get_profile("c", faction_id)
    assert profile["state"]["agency_objectives"] == [
        {
            "id": delegated["objective"]["objective_id"],
            "role_id": "steward",
            "desired_state": {"employment_reserved": True},
            "priority": 50.0,
        }
    ]
    with pytest.raises(
        PlayerOrganizationError, match="PLAYER_ORGANIZATION_IDEMPOTENCY_CONFLICT"
    ):
        _dispatch(
            kernel,
            "withdraw_objective",
            key="delegate",
            faction_id=faction_id,
            objective_id=delegated["objective"]["objective_id"],
        )

    emitted = []
    world_time = engine.get_campaign("c")["world_time"]
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        tally = AgencyKernel(engine).step_db(
            db,
            "c",
            revision,
            world_time,
            lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
    assert tally["goals_synthesized"] == 1
    with engine._db() as db:
        goal = db.execute(
            """SELECT status,source_kind,visibility FROM agency_goals
               WHERE campaign_id='c' AND actor_kind='npc' AND actor_id='worker'"""
        ).fetchone()
        step = db.execute(
            """SELECT operator_id FROM agency_plan_steps
               WHERE campaign_id='c' ORDER BY plan_id,step_index LIMIT 1"""
        ).fetchone()
        reservation = db.execute(
            """SELECT status FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='shop-shift' AND npc_id='worker'"""
        ).fetchone()
    assert tuple(goal) == ("completed", "organization", "private")
    assert step["operator_id"] == "employment.reserve.v1"
    assert reservation["status"] == "active"
    status = _dispatch(kernel, "objective_status", faction_id=faction_id)
    assert status["objectives"][0]["scheduler_status"] == "completed"
    assert "desired_state" not in repr(status)
    assert "organization_origin" not in repr(status)
    assert "shop-shift" not in repr(status)

    withdrawn = _dispatch(
        kernel,
        "withdraw_objective",
        key="withdraw-completed",
        faction_id=faction_id,
        objective_id=delegated["objective"]["objective_id"],
    )
    assert withdrawn["scheduler_status"] == "completed"
    assert withdrawn["existing_employment_unchanged"] is True
    with engine._db() as db:
        assert db.execute(
            """SELECT status FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='shop-shift' AND npc_id='worker'"""
        ).fetchone()[0] == "active"


def test_stale_option_and_backend_failure_roll_back_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, kernel, faction_id = _world(tmp_path / "stale.sqlite3")
    option = _objective_option(kernel, faction_id)
    with engine._write_db() as db:
        db.execute(
            "UPDATE npc_jobs SET status='cancelled' WHERE campaign_id='c' AND id='shop-shift'"
        )
    with pytest.raises(PlayerOrganizationError, match="no longer available"):
        _dispatch(
            kernel,
            "delegate_objective",
            key="stale-delegate",
            faction_id=faction_id,
            role_id="steward",
            objective_option_id=option["objective_option_id"],
        )
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_commands
               WHERE campaign_id='c' AND action='delegate_objective'"""
        ).fetchone()[0] == 0
    assert OrganizationKernel(engine).get_profile("c", faction_id)["state"].get(
        "agency_objectives"
    ) in (None, [])

    engine2, kernel2, faction_id2 = _world(tmp_path / "rollback.sqlite3")
    option2 = _objective_option(kernel2, faction_id2)
    before_revision = engine2.get_campaign("c")["revision"]

    def fail(*_args, **_kwargs):
        raise RuntimeError("profile write failed")

    monkeypatch.setattr(kernel2.organizations, "_save_profile_db", fail)
    with pytest.raises(RuntimeError, match="profile write failed"):
        _dispatch(
            kernel2,
            "delegate_objective",
            key="rollback-delegate",
            faction_id=faction_id2,
            role_id="steward",
            objective_option_id=option2["objective_option_id"],
        )
    assert engine2.get_campaign("c")["revision"] == before_revision
    with engine2._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_commands
               WHERE campaign_id='c' AND action='delegate_objective'"""
        ).fetchone()[0] == 0
    assert OrganizationKernel(engine2).get_profile("c", faction_id2)["state"].get(
        "agency_objectives"
    ) in (None, [])


def test_withdraw_removes_profile_objective_and_abandons_owned_goal(
    tmp_path: Path,
) -> None:
    engine, kernel, faction_id = _world(tmp_path / "world.sqlite3")
    delegated = _dispatch(
        kernel,
        "delegate_objective",
        key="delegate",
        faction_id=faction_id,
        role_id="steward",
        objective_option_id="seek_paid_work",
    )
    objective_id = delegated["objective"]["objective_id"]
    with engine._write_db() as db:
        db.execute(
            "UPDATE npc_jobs SET status='cancelled' WHERE campaign_id='c' AND id='shop-shift'"
        )
    world_time = engine.get_campaign("c")["world_time"]
    with engine._write_db() as db:
        AgencyKernel(engine).step_db(
            db,
            "c",
            engine._next_revision(db, "c"),
            world_time,
            lambda *_args, **_kwargs: None,
        )
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c'"
        ).fetchone()[0] == "active"

    result = _dispatch(
        kernel,
        "withdraw_objective",
        key="withdraw",
        faction_id=faction_id,
        objective_id=objective_id,
    )
    assert result["duration_minutes"] == 0
    assert result["scheduler_status"] == "abandoned"
    assert _dispatch(
        kernel, "objective_status", faction_id=faction_id
    )["objectives"] == []
    profile = OrganizationKernel(engine).get_profile("c", faction_id)
    assert profile["state"]["agency_objectives"] == []
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c'"
        ).fetchone()[0] == "abandoned"


def test_schema_install_is_stable_and_preserves_receipts(tmp_path: Path) -> None:
    engine, kernel, _faction_id = _world(tmp_path / "world.sqlite3")
    with engine._db() as db:
        before = db.execute(
            """SELECT rootpage,sql FROM sqlite_master
               WHERE type='table' AND name='player_organization_commands'"""
        ).fetchone()
        receipt_count = db.execute(
            "SELECT COUNT(*) FROM player_organization_commands"
        ).fetchone()[0]
    with engine._write_db() as db:
        kernel.install_schema_db(db)
        kernel.install_schema_db(db)
    with engine._db() as db:
        after = db.execute(
            """SELECT rootpage,sql FROM sqlite_master
               WHERE type='table' AND name='player_organization_commands'"""
        ).fetchone()
        assert tuple(after) == tuple(before)
        assert db.execute(
            "SELECT COUNT(*) FROM player_organization_commands"
        ).fetchone()[0] == receipt_count


def test_public_pbem_off_turn_reaches_real_agency_reservation(tmp_path: Path) -> None:
    engine, _kernel, faction_id = _world(tmp_path / "world.sqlite3")
    options_turn = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "objective_options",
            "faction_id": faction_id,
            "role_id": "steward",
        },
        "public-objective-options",
    )
    assert options_turn["status"] == "completed", options_turn
    option = options_turn["steps"][0]["result"]["options"][0]

    delegated_turn = _public_turn(
        engine,
        "player.organizations.interact",
        {
            "action": "delegate_objective",
            "faction_id": faction_id,
            "role_id": "steward",
            "objective_option_id": option["objective_option_id"],
        },
        "public-delegate-objective",
    )
    assert delegated_turn["status"] == "completed", delegated_turn
    assert delegated_turn["pbem"]["enforced"] is False
    assert delegated_turn["steps"][0]["action_time"]["applied_minutes"] == 0
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM agency_goals WHERE campaign_id='c'"
        ).fetchone()[0] == 0

    advanced = _public_turn(
        engine, "world.advance", {"minutes": 1_440}, "public-objective-world-step"
    )
    assert advanced["status"] == "completed", advanced
    status_turn = _public_turn(
        engine,
        "player.organizations.interact",
        {"action": "objective_status", "faction_id": faction_id},
        "public-objective-status",
    )
    assert status_turn["status"] == "completed", status_turn
    assert (
        status_turn["steps"][0]["result"]["objectives"][0]["scheduler_status"]
        == "completed"
    )
    with engine._db() as db:
        goal = db.execute(
            """SELECT status,source_kind,actor_kind,actor_id FROM agency_goals
               WHERE campaign_id='c'"""
        ).fetchone()
        reservation = db.execute(
            """SELECT status FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id='shop-shift' AND npc_id='worker'"""
        ).fetchone()
        step = db.execute(
            """SELECT operator_id FROM agency_plan_steps
               WHERE campaign_id='c' ORDER BY plan_id,step_index LIMIT 1"""
        ).fetchone()
    assert tuple(goal) == ("completed", "organization", "npc", "worker")
    assert step["operator_id"] == "employment.reserve.v1"
    assert reservation["status"] == "active"
