"""Clock-only initiatives and their matched controls. All stores are disposable."""

import json
from copy import deepcopy
from datetime import timedelta

import pytest

from test_civilization_settlement_planning import START, _fixture, _scope
from world_engine import WorldEngine
from world_engine.civic_decisions import AutonomousSettlementKernel
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_polities import POLITY_CONTRACT
from world_engine.organizations import OrganizationKernel
from world_engine.politics import PoliticsKernel


def _town(path, *, kind="polity", capacity=0, holder="npc", timber=20, budget=100):
    path.mkdir(exist_ok=True)
    engine = _fixture(path, timber=timber, municipal_gp=budget)
    engine.set_simulation_seed("c", 4217)
    if holder == "npc":
        engine.upsert_npc("c", "chief", "Chief", location="town", hp=10, max_hp=10, faction_id="owner")
    else:
        engine.upsert_character("c", "chief", "Chief", location="town", hp=10, max_hp=10)
    engine.upsert_faction("c", "owner", "Owner", region="town", leader_id="chief")
    org = OrganizationKernel(engine)
    with engine._write_db() as db:
        rev = engine._next_revision(db, "c")
        stamp = {"revision": rev, "world_time": START.isoformat()}
        state = {"civilization_polity": {
            "contract": POLITY_CONTRACT, "founding_location_id": "town", "government_role_id": "chair",
        }} if kind == "polity" else {}
        org._save_profile_db(db, "c", "owner", kind=kind, state=state, **stamp)
        org._save_role_db(db, "c", "owner", "chair", title="Chair", rank=10,
                          state={"government": kind == "polity"}, **stamp)
        org._set_membership_db(db, "c", "owner", holder, "chief", eligible_role_ids=["chair"], **stamp)
        org._assign_role_db(db, "c", "owner", "chair", holder, "chief", **stamp)
        db.execute(
            """INSERT INTO town_services(campaign_id,id,location_id,kind,name,operator_id,
                   inventory_json,schedule_json,state_json,updated_at)
               VALUES('c','post','town','guard','Existing post',NULL,'[]','{}',?,?)""",
            (engine._dumps({"active": True, "capacity": capacity}), engine._now()),
        )
        CivilizationKernel(engine).configure_scope_db(
            db, "c", _scope(municipal=kind == "polity"), revision=rev, when=START,
        )
        assert not db.execute("SELECT 1 FROM agency_goals").fetchone()
        assert not db.execute("SELECT 1 FROM politics_projects").fetchone()
    return engine


def _ledger(engine):
    with engine._db() as db:
        return tuple(db.execute(query).fetchone()[0] for query in (
            "SELECT amount FROM owner_balances WHERE owner_kind='location' AND owner_id='town'",
            "SELECT amount FROM owner_balances WHERE owner_kind='faction' AND owner_id='owner'",
            "SELECT qty FROM inventories WHERE owner_kind='location' AND owner_id='town' AND item_id='timber'",
            "SELECT count(*) FROM politics_commitments WHERE status='reserved'",
        ))


def _last(engine):
    with engine._db() as db:
        row = db.execute(
            """SELECT d.status,d.candidate_json,d.result_json,s.next_due_world_time
               FROM civilization_decisions d JOIN civilization_scopes s
                 ON s.campaign_id=d.campaign_id AND s.id=d.scope_id
               WHERE d.campaign_id='c' AND s.id='town-development'
               ORDER BY d.world_time DESC LIMIT 1"""
        ).fetchone()
    return row[0], json.loads(row[1]), json.loads(row[2]), row[3]


@pytest.mark.parametrize("kind", ["polity", "guild"])
def test_no_order_service_gap_changes_real_commitments_and_service(tmp_path, kind):
    # Only the standing watch capacity differs. A scheduled purchase in both
    # worlds, or a receipt without a completed service, fails this comparison.
    town = _town(tmp_path / "gap", kind=kind)
    served = _town(tmp_path / "served", kind=kind, capacity=3)
    for world in (town, served):
        assert _ledger(world) == (100, 100, 20, 0)
        world.advance_world("c", 1440)
    status, candidate, result, due = _last(town)
    assert status == "executed" and result["reason"] == "unmet_service_need"
    assert candidate["arguments"]["service_kind"] == "guard"
    appraisal = candidate["evidence"][-1]
    assert appraisal["operator"] == {
        "id": "owner", "npc_id": "chief", "role_id": "chair",
        "kind": "government" if kind == "polity" else "organization",
        "authority": "government_role" if kind == "polity" else "resource_leader",
    }
    assert appraisal["work_days"] == 1 and appraisal["utility"] > 0
    assert appraisal["next_review"] == due == (START + timedelta(days=2)).isoformat()
    expected = (95, 100, 18, 3) if kind == "polity" else (100, 95, 18, 3)
    assert _ledger(town) == expected
    assert _last(served)[0] == "noop" and _last(served)[2]["reason"] == "no_unmet_service_need"
    assert _ledger(served) == (100, 100, 20, 0)
    town = WorldEngine(tmp_path / "gap" / "world.sqlite3")
    town.advance_world("c", 2880)
    served.advance_world("c", 2880)
    assert _ledger(town) == (*expected[:3], 0)
    assert _ledger(served) == (100, 100, 20, 0)
    with town._db() as db:
        assert [r[0] for r in db.execute("SELECT status FROM politics_projects")] == ["completed"]
        assert db.execute("SELECT gap FROM settlement_service_needs WHERE service_kind='guard'").fetchone()[0] == 0
        assert db.execute("SELECT kind FROM town_services WHERE id=?", (result["service_id"],)).fetchone()[0] == "guard"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("change, reason", [
    ({"holder": "character"}, "NPC civic officeholder"),
    ({"budget": 4}, "insufficient uncommitted currency"),
    ({"timber": 1}, "insufficient uncommitted inventory"),
])
def test_no_player_substitution_or_unfunded_project(tmp_path, change, reason):
    town = _town(tmp_path, **change)
    before = _ledger(town)
    town.advance_world("c", 1440)
    status, _, result, due = _last(town)
    assert status == "blocked" and reason in json.dumps(result)
    assert due == (START + timedelta(days=2)).isoformat()
    assert _ledger(town) == before
    with town._db() as db:
        assert not db.execute("SELECT 1 FROM politics_projects").fetchone()


def test_low_control_can_make_funded_work_not_worth_starting(tmp_path):
    town = _town(tmp_path)
    with town._write_db() as db:
        db.execute("UPDATE politics_territorial_control SET control=0.01 WHERE location_id='town'")
    town.advance_world("c", 1440)
    status, _, result, _ = _last(town)
    assert status == "noop" and result["reason"] == "cost_time_or_risk"
    assert result["declined"][0]["utility"] < 0
    assert _ledger(town) == (100, 100, 20, 0)


def test_stale_supply_between_appraisal_and_commit_has_no_partial_debit(tmp_path):
    town = _town(tmp_path)
    adapter = AutonomousSettlementKernel(town)
    with town._write_db() as db:
        before = db.total_changes
        candidate, = adapter.propose_db(db, "c", _scope(), START)
        assert db.total_changes == before
        db.execute("UPDATE inventories SET qty=1 WHERE item_id='timber'")
        with pytest.raises(ValueError, match="stale"):
            adapter.execute_db(db, "c", _scope(), candidate, revision=town._next_revision(db, "c"),
                               when=START, decision_key="stale-supply")
    assert _ledger(town) == (100, 100, 1, 0)


@pytest.mark.parametrize("cause", ["vacant", "incapacitated", "lost_control", "zero_control", "lost_stock"])
def test_interrupted_project_releases_once_and_replans_after_recovery(tmp_path, cause):
    town = _town(tmp_path)
    town.advance_world("c", 1440)
    assert _ledger(town) == (95, 100, 18, 3)
    with town._write_db() as db:
        if cause == "vacant":
            OrganizationKernel(town)._assign_role_db(
                db, "c", "owner", "chair", None, None, revision=town._next_revision(db, "c"),
                world_time=(START + timedelta(days=1)).isoformat(),
            )
        elif cause == "incapacitated":
            db.execute("UPDATE npcs SET hp=0 WHERE id='chief'")
        elif cause == "lost_control":
            db.execute("UPDATE politics_territorial_control SET controller_faction_id='other'")
        elif cause == "zero_control":
            db.execute("UPDATE politics_territorial_control SET control=0")
        else:
            timber = db.execute("SELECT id FROM politics_commitments WHERE resource_kind='inventory'").fetchone()
            PoliticsKernel(town).release_commitment_db(db, "c", timber[0])
    town = WorldEngine(tmp_path / "world.sqlite3")
    town.advance_world("c", 1440)
    assert _ledger(town) == (100, 100, 20, 0)
    with town._write_db() as db:
        row = db.execute("SELECT status,metadata_json FROM politics_projects").fetchone()
        assert row[0] == "cancelled" and json.loads(row[1])["civic_release"]["reason"]
        assert db.execute("SELECT count(*) FROM politics_commitments WHERE status='released'").fetchone()[0] == 3
        if cause == "vacant":
            OrganizationKernel(town)._assign_role_db(
                db, "c", "owner", "chair", "npc", "chief", revision=town._next_revision(db, "c"),
                world_time=(START + timedelta(days=2)).isoformat(),
            )
        elif cause == "incapacitated":
            db.execute("UPDATE npcs SET hp=10 WHERE id='chief'")
        elif cause == "lost_control":
            db.execute("UPDATE politics_territorial_control SET controller_faction_id='owner'")
        elif cause == "zero_control":
            db.execute("UPDATE politics_territorial_control SET control=1")
    town.advance_world("c", 1440)
    assert _ledger(town) == (95, 100, 18, 3)
    assert _last(town)[0] == "executed"


@pytest.mark.parametrize("slow", [False, True])
def test_same_pressure_prefers_shorter_work_then_stable_candidate_id(tmp_path, slow):
    town = _town(tmp_path)
    scope = _scope()
    guard, = scope["policy"]["blueprints"]
    healer = deepcopy(guard)
    healer.update(id="clinic", service_kind="healer", name="Clinic")
    if slow:
        guard["work_required"] *= 7
    scope["policy"]["blueprints"] = [healer, guard]
    with town._write_db() as db:
        state = {"service_requirements": {"guard": {"required_capacity": 3}, "healer": {"required_capacity": 3}}}
        db.execute("UPDATE settlement_profiles SET state_json=?", (town._dumps(state),))
        CivilizationKernel(town).configure_scope_db(
            db, "c", scope, revision=town._next_revision(db, "c"), when=START,
        )
    town.advance_world("c", 1440)
    status, choice, _, _ = _last(town)
    assert status == "executed"
    if slow:
        assert choice["arguments"]["service_kind"] == "healer"
    else:
        assert choice["id"] == min(
            AutonomousSettlementKernel._candidate_id("town", b["service_kind"], b["id"])
            for b in (healer, guard)
        )
    assert _ledger(town) == (95, 100, 18, 3)


def test_guild_cannot_rewrite_its_scope_to_charge_the_municipality(tmp_path):
    town = _town(tmp_path, kind="guild")
    with town._db() as db, pytest.raises(PermissionError, match="mandate changed"):
        AutonomousSettlementKernel(town).propose_db(db, "c", _scope(municipal=True), START)
    assert _ledger(town) == (100, 100, 20, 0)
