"""Independent regressions for civilization coordinator boundary failures."""

from __future__ import annotations

import copy
import json
import runpy
from datetime import timedelta
from pathlib import Path

import pytest

from world_engine.civilization import CivilizationKernel
from world_engine.economy import EconomyKernel
from world_engine.settlement_planning import SettlementPlanningKernel


def _helpers(name: str) -> dict:
    return runpy.run_path(str(Path(__file__).with_name(name)))


def test_procurement_financial_event_is_faction_private_and_absent_from_public_context(
    tmp_path,
) -> None:
    helpers = _helpers("test_civilization_economy.py")
    engine = helpers["_engine"](tmp_path)
    engine.upsert_character("c", "hero", "Hero", location="town")
    helpers["_configure"](
        engine,
        helpers["_policy"](
            takeover=(
                {"market_id": "town-market", "item_id": "provisions"},
            )
        ),
    )

    engine.advance_world("c", 1440, "privacy review")

    with engine._db() as db:
        event = db.execute(
            """SELECT sensitivity,scope_type,principal_kind,principal_id,payload_json
               FROM events WHERE campaign_id='c'
                 AND event_type='civilization_procurement'"""
        ).fetchone()
    assert event is not None
    assert tuple(event[key] for key in (
        "sensitivity", "scope_type", "principal_kind", "principal_id"
    )) == ("PRIVATE", "ENTITY", "faction", "council")
    private_payload = json.loads(event["payload_json"])
    assert {"location_balance", "location_stock", "market_stock"} <= set(
        private_payload
    )
    assert private_payload["perceivable"] is False

    public = engine.compile_turn_context(
        "c", actor_kind="character", actor_id="hero", location_id="town",
        max_chars=60_000
    )
    assert "civilization_procurement" not in json.dumps(public, sort_keys=True)


def test_duplicate_economy_scope_rejection_preserves_takeover_and_disable_restores(
    tmp_path,
) -> None:
    helpers = _helpers("test_civilization_economy.py")
    engine = helpers["_engine"](tmp_path)
    policy = helpers["_policy"](
        takeover=(
            {"market_id": "town-market", "item_id": "provisions"},
        )
    )
    first = helpers["_scope"](policy)
    second = {**first, "id": "town-food-second"}
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        kernel = CivilizationKernel(engine)
        kernel.configure_scope_db(
            db, "c", first, revision=revision, when=helpers["START"]
        )
        with pytest.raises(ValueError, match="one enabled economy scope"):
            kernel.configure_scope_db(
                db, "c", second, revision=revision, when=helpers["START"]
            )
        during = db.execute(
            """SELECT demand_per_day,state_json FROM economy_market_items
               WHERE campaign_id='c' AND market_id='town-market'
                 AND item_id='provisions'"""
        ).fetchone()
        scopes_during = db.execute(
            "SELECT COUNT(*) FROM civilization_scopes WHERE campaign_id='c'"
        ).fetchone()[0]
        kernel.configure_scope_db(
            db,
            "c",
            {**first, "enabled": False},
            revision=revision,
            when=helpers["START"],
        )
        after = db.execute(
            """SELECT demand_per_day,state_json FROM economy_market_items
               WHERE campaign_id='c' AND market_id='town-market'
                 AND item_id='provisions'"""
        ).fetchone()
    assert float(during["demand_per_day"]) == 0
    assert EconomyKernel(engine).e._loads(during["state_json"])[
        "civilization_economy_demand_takeover"
    ]["scope_id"] == first["id"]
    assert scopes_during == 1
    assert float(after["demand_per_day"]) == pytest.approx(1)
    assert "civilization_economy_demand_takeover" not in engine._loads(
        after["state_json"]
    )


def test_real_lower_settlement_candidate_runs_after_partial_escrow_rollback(
    tmp_path,
) -> None:
    helpers = _helpers("test_civilization_settlement_planning.py")
    engine = helpers["_fixture"](tmp_path)
    scope = helpers["_scope"]()
    guard = copy.deepcopy(scope["policy"]["blueprints"][0])
    guard["currency"]["amount"] = 7
    guard["material"]["amount"] = 1000
    guard["footprint"] = {"width": 8, "height": 8}
    healer = copy.deepcopy(guard)
    healer.update(
        {
            "id": "healer-v1",
            "service_kind": "healer",
            "name": "Infirmary",
            "currency": {"key": "gp", "amount": 5},
            "material": {
                "item_id": "timber",
                "amount": 2,
                "structural_material": "wood",
            },
            "footprint": {"width": 6, "height": 6},
            "physical": {"terrain": "wood infirmary", "terrain_hp": 30},
        }
    )
    scope["policy"]["blueprints"] = [guard, healer]
    with engine._write_db() as db:
        profile = db.execute(
            """SELECT state_json FROM settlement_profiles
               WHERE campaign_id='c' AND location_id='town'"""
        ).fetchone()
        state = engine._loads(profile["state_json"])
        state["service_requirements"] = {
            "guard": {"required_capacity": 3},
            "healer": {"required_capacity": 2},
        }
        db.execute(
            """UPDATE settlement_profiles SET state_json=?
               WHERE campaign_id='c' AND location_id='town'""",
            (engine._dumps(state),),
        )
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,operator_id,
                   inventory_json,schedule_json,state_json,updated_at)
               VALUES('c','existing-healer','town','healer','Healer',NULL,
                      '[]','{}',?,?)""",
            (engine._dumps({"capacity": 1, "active": True}), engine._now()),
        )
        revision = engine._next_revision(db, "c")
        CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {**scope, "cadence_minutes": 1440},
            revision=revision,
            when=helpers["START"],
        )

    advanced = engine.advance_world("c", 1440, "candidate fallback review")

    assert advanced["simulation"]["civilization_executed"] == 1
    with engine._db() as db:
        receipt = db.execute(
            """SELECT status,candidate_json,result_json
               FROM civilization_decisions
               WHERE campaign_id='c' AND scope_id=?""",
            (scope["id"],),
        ).fetchone()
        projects = db.execute(
            """SELECT id,metadata_json FROM politics_projects
               WHERE campaign_id='c' ORDER BY id"""
        ).fetchall()
        commitments = db.execute(
            """SELECT resource_kind,amount FROM politics_commitments
               WHERE campaign_id='c' ORDER BY id"""
        ).fetchall()
        balance = db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
               AND owner_kind='location' AND owner_id='town'
               AND currency_key='gp'"""
        ).fetchone()[0]
        timber = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='location' AND owner_id='town'
               AND item_id='timber'"""
        ).fetchone()[0]
    elected = json.loads(receipt["candidate_json"])
    result = json.loads(receipt["result_json"])
    assert receipt["status"] == "executed"
    assert elected["arguments"]["service_kind"] == "healer"
    assert result["status"] == "started"
    assert result["rejected_candidates"][0]["kind"] == "build_service"
    assert "insufficient uncommitted inventory" in result[
        "rejected_candidates"
    ][0]["reason"]
    assert len(projects) == 1
    construction = engine._loads(projects[0]["metadata_json"])["construction"]
    assert construction["service"]["kind"] == "healer"
    assert len(commitments) == 3
    assert {row["resource_kind"] for row in commitments} == {
        "currency", "inventory", "labor"
    }
    assert float(balance) == pytest.approx(95)
    assert float(timber) == pytest.approx(18)


def test_proposal_side_effects_are_rejected_and_rolled_back(tmp_path, monkeypatch) -> None:
    helpers = _helpers("test_civilization_coordinator.py")
    engine = helpers["make_world"](tmp_path / "world.db")
    helpers["configure"](engine)

    class MutatingProposal:
        def propose_db(self, db, campaign, scope, when):
            db.execute(
                """UPDATE owner_balances SET amount=amount-50
                   WHERE campaign_id=? AND owner_kind='location'
                     AND owner_id='town' AND currency_key='gp'""",
                (campaign,),
            )
            return []

        def execute_db(self, *args, **kwargs):
            raise AssertionError("mutating proposal must never execute")

    monkeypatch.setattr(
        CivilizationKernel, "_adapter", lambda self, domain: MutatingProposal()
    )
    result = engine.advance_world("c", 1440, "proposal purity review")
    assert result["simulation"]["civilization_blocked"] == 1
    with engine._db() as db:
        assert db.execute(
            """SELECT amount FROM owner_balances WHERE campaign_id='c'
               AND owner_kind='location' AND owner_id='town'"""
        ).fetchone()[0] == pytest.approx(1000)
        receipt = db.execute(
            """SELECT status,result_json FROM civilization_decisions
               WHERE campaign_id='c'"""
        ).fetchone()
    assert receipt["status"] == "blocked"
    assert "proposal must not mutate" in json.loads(receipt["result_json"])[
        "reason"
    ]
