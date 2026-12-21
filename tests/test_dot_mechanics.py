"""Regression checks for combat, vacancy succession, and business recovery."""

from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest

from test_organization_office_consent import START as OFFICE_START
from test_organization_office_consent import _world as _office_world
from test_player_business_controls import START as BUSINESS_START
from test_player_business_controls import _world as _business_world
from test_public_npc_combat import _grant_attack, _world as _combat_world
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.business_operating_costs import (
    BUSINESS_EMPLOYMENT_PRODUCER_KEY,
    BUSINESS_OPERATING_COST_KEY,
    BusinessOperatingCostError,
    BusinessOperatingCostKernel,
)
from world_engine.economy import EconomyKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.organization_office_authoring import (
    ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION,
    register_organization_office_setup_db,
)


@pytest.mark.parametrize("case", ["lone", "companion", "missing_position", "missing_action"])
def test_downed_character_keeps_valid_npc_turns_and_rejects_broken_turns(tmp_path, case):
    engine, rules = _combat_world(tmp_path / "combat.sqlite3")
    engine.upsert_character("c", "hero", "Hero", hp=1, max_hp=20, ac=10, location="square")
    engine.upsert_npc("c", "second", "Second", hp=20, max_hp=20, location="square")
    _grant_attack(rules, "strike", range_cells=3)
    if case != "missing_action":
        rules.grant_object("c", "npc", "second", "strike_object", source="test")
    order = [("character", "hero", 2, 2), ("npc", "foe", 2, 3), ("npc", "second", 3, 2)]
    if case == "companion":
        engine.upsert_npc("c", "companion", "Companion", hp=20, max_hp=20, location="square")
        rules.grant_object("c", "npc", "companion", "strike_object", source="test")
        order.append(("npc", "companion", 4, 2))
    world_time = engine.get_campaign("c")["world_time"]
    engine.start_combat(
        "c", "duel", "square", [{"kind": kind, "id": actor_id} for kind, actor_id, _, _ in order],
        positions=[{"kind": kind, "id": actor_id, "x": x, "y": y} for kind, actor_id, x, y in order],
    )
    with engine._write_db() as db:
        combat = engine._get_combat_db(db, "c", "duel")
        by_id = {item["id"]: item for item in combat["initiative"]}
        participants = [
            {**item, "public_side": "player" if item["id"] in {"hero", "companion"} else "opposition"}
            for item in combat["participants"]
        ]
        db.execute(
            """UPDATE combats SET participants_json=?,initiative_json=?
               WHERE campaign_id='c' AND id='duel'""",
            (engine._dumps(participants), engine._dumps([by_id[actor_id] for _, actor_id, _, _ in order])),
        )
        if case == "companion":
            db.execute(
                """INSERT INTO player_companion_contracts(
                       campaign_id,npc_id,character_id,status,fee_amount,fee_currency,
                       accepted_world_time,combat_role,updated_at)
                   VALUES('c','companion','hero','active',0,'gp',?,'player_side',?)""",
                (world_time, engine._now()),
            )
        if case == "missing_position":
            db.execute(
                """DELETE FROM combat_positions WHERE campaign_id='c'
                   AND combat_id='duel' AND actor_id='second'"""
            )

    if case in {"missing_position", "missing_action"}:
        with pytest.raises(ActionContractError, match="PUBLIC_NPC_RESPONSE_UNSUPPORTED"):
            engine.next_turn("c", "duel", require_player_authority=True, controlled_actor_id="hero")
        assert engine.get_character("c", "hero")["hp"] == 1
        assert engine.get_combat("c", "duel")["current_turn"]["id"] == "hero"
    else:
        result = engine.next_turn("c", "duel", require_player_authority=True, controlled_actor_id="hero")
        assert result["npc_responses"][0]["actor"]["id"] == "foe"
        assert result["npc_responses"][0]["hit"] is True
        assert result["current_turn"]["id"] == "hero"
        assert "automatic_death_save" in result
        second = result["npc_responses"][1]
        if case == "companion":
            assert second["status"] == "responded"
            assert second["target"] == {"kind": "npc", "id": "companion"}
        else:
            assert second["status"] == "skipped"
            assert second["reason"] == "party_awaiting_death_save"

    with engine._db() as db:
        attacks = db.execute(
            """SELECT payload_json FROM events WHERE campaign_id='c'
               AND event_type='rule_activity' AND actor_id='foe'"""
        ).fetchall()
        if case in {"missing_position", "missing_action"}:
            assert not attacks
        else:
            assert len(attacks) == 1
            damage = engine._loads(attacks[0]["payload_json"])["results"][0]["damage"]
            assert damage["new_hp"] == 0


@pytest.mark.parametrize("condition", ["eligible", "lost_control", "future_source", "storage_failure"])
def test_death_triggers_a_vacancy_with_an_offer_only_while_eligible(tmp_path, condition):
    engine = _office_world(tmp_path)
    life = NpcLifeKernel(engine)
    life.create_job("c", "work", "labor", "Work", location_id="home")
    life.reserve_job("c", "work", "incumbent")
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        registration = register_organization_office_setup_db(
            engine, db, "c", {
                "contract": ORGANIZATION_OFFICE_SETUP_VACANCY_VERSION,
                "vacancy_succession_enabled": True,
                "policy_id": "home.steward.appointment",
                "faction_id": "council",
                "role_id": "steward",
                "objective_id": "appoint.hero",
                "incumbent_npc_id": "incumbent",
                "recipient_id": "hero",
                "source_region": "home",
                "terms_summary": "Accept the vacant office of Steward.",
                "offer_lifetime_hours": 72,
                "objective_priority": 100,
                "base_utility": 100,
            }, revision=revision, world_time=OFFICE_START,
        )
        if condition == "lost_control":
            db.execute(
                """UPDATE politics_territorial_control SET occupation_state='contested'
                   WHERE campaign_id='c' AND location_id='home'"""
            )
        elif condition == "future_source":
            db.execute(
                "UPDATE events SET world_time=? WHERE campaign_id='c' AND event_type=?",
                ((OFFICE_START + timedelta(hours=1)).isoformat(), registration["source_event_type"]),
            )
        elif condition == "storage_failure":
            db.execute(
                """CREATE TRIGGER fail_office_insert BEFORE INSERT ON organization_office_vacancy_offers
                   BEGIN SELECT RAISE(ABORT, 'office storage failure'); END"""
            )

    def mark_dead():
        with engine._write_db() as db:
            engine._mark_npc_dead_db(
                db, "c", "incumbent", revision=engine._next_revision(db, "c"),
                world_time=OFFICE_START.isoformat(), cause="regression",
            )

    if condition == "storage_failure":
        with pytest.raises(sqlite3.IntegrityError, match="office storage failure"):
            mark_dead()
        assert engine.get_npc("c", "incumbent")["status"] == "alive"
        assert life.get_job("c", "work")["active_reservations"] == 1
        return

    mark_dead()
    assert engine.get_npc("c", "incumbent")["status"] == "dead"
    assert life.get_job("c", "work")["active_reservations"] == 0
    with engine._db() as db:
        vacancy = db.execute("SELECT * FROM political_vacancies WHERE campaign_id='c'").fetchone()
        offer = db.execute(
            "SELECT * FROM organization_office_vacancy_offers WHERE campaign_id='c'"
        ).fetchone()
        membership = db.execute(
            """SELECT status FROM organization_memberships WHERE campaign_id='c'
               AND actor_kind='npc' AND actor_id='incumbent' AND faction_id='council'"""
        ).fetchone()
        role = db.execute(
            """SELECT holder_id FROM organization_roles WHERE campaign_id='c'
               AND faction_id='council' AND id='steward'"""
        ).fetchone()
    assert membership["status"] == "ended"
    assert role["holder_id"] is None
    if condition == "eligible":
        assert vacancy["status"] == "offered"
        assert vacancy["office_offer_id"] == offer["offer_id"]
        assert offer["visibility"] == "private" and offer["recipient_id"] == "hero"
    else:
        assert vacancy["status"] == "unfilled"
        assert engine._loads(vacancy["candidate_keys_json"]) == []
        assert offer is None


@pytest.mark.parametrize(
    "pause_hour,has_overhead,legacy,expected_periods",
    [(23, True, False, 0), (24, True, False, 1), (24, False, False, 0),
     (24, True, True, 1), (73, True, False, 3)],
)
def test_payroll_pause_preserves_only_matured_overhead(
    tmp_path, pause_hour, has_overhead, legacy, expected_periods,
):
    path = tmp_path / "business.sqlite3"
    engine, _ = _business_world(path)
    economy = EconomyKernel(engine)
    terms = {
        "cadence_hours": 24, "currency_key": "gp", "max_catch_up_periods": 1,
        "overhead": [
            {"line_id": "rent", "label": "Rent", "payee_kind": "character", "payee_id": "member", "amount": 10}
        ] if has_overhead else [],
    }
    economy.save_producer(
        "c", "hero-mill", "town", "character", "hero", "milling",
        state={BUSINESS_OPERATING_COST_KEY: terms},
    )
    engine.upsert_npc("c", "worker", "Worker", hp=5, max_hp=5, location="town")
    life = NpcLifeKernel(engine)
    life.create_job(
        "c", "mill-job", "labor", "Mill work", location_id="town",
        metadata={BUSINESS_EMPLOYMENT_PRODUCER_KEY: "hero-mill"},
    )
    life.save_employment_terms(
        "c", "mill-job", employer_kind="character", employer_id="hero",
        wage_amount=1, wage_mode="completed_shift",
    )
    life.reserve_job("c", "mill-job", "worker")
    costs = BusinessOperatingCostKernel(engine, economy)
    pause = BUSINESS_START + timedelta(hours=pause_hour)
    resume = pause + timedelta(hours=31)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 0)
        costs.enable_db(db, "c", "hero-mill")
        db.execute("UPDATE campaigns SET world_time=? WHERE id='c'", (pause.isoformat(),))
        assert life.step_jobs_db(db, "c", engine._next_revision(db, "c"), pause)["blocked"] == 1
        producer = costs._producer_db(db, "c", "hero-mill")
        assert not costs.ensure_due_before_production_db(db, "c", 0, pause, producer, None)
        if legacy:
            db.execute(
                """UPDATE economy_business_cost_receipts SET result_json='{"pending_periods":0}'
                   WHERE campaign_id='c' AND producer_id='hero-mill'"""
            )
        db.execute("UPDATE campaigns SET world_time=? WHERE id='c'", (resume.isoformat(),))
        economy._set_balance_db(db, "c", "character", "hero", "gp", 100)
        assert life.step_jobs_db(
            db, "c", engine._next_revision(db, "c"), pause + timedelta(hours=8),
        )["payments"] == 1
    recovered_periods = 0
    for _ in range(max(1, expected_periods)):
        engine = WorldEngine(path)
        economy = EconomyKernel(engine)
        costs = BusinessOperatingCostKernel(engine, economy)
        with engine._write_db() as db:
            producer = costs._producer_db(db, "c", "hero-mill")
            assert costs.projection_db(db, "c", producer)["pending_periods"] == expected_periods - recovered_periods
            result = costs.recover_db(db, "c", "hero-mill")
            recovered_periods += int(result["charged"] / 10)
            assert result["production_resumed"] == (recovered_periods == expected_periods)

    assert recovered_periods == expected_periods
    with pytest.raises(BusinessOperatingCostError, match="does not require recovery"):
        with engine._write_db() as db:
            costs.recover_db(db, "c", "hero-mill")
    with engine._db() as db:
        owner = economy._balance_db(db, "c", "character", "hero", "gp")
        payee = economy._balance_db(db, "c", "character", "member", "gp")
        assert (owner, payee) == (99 - 10 * expected_periods, 10 * expected_periods)
        assert economy._balance_db(db, "c", "npc", "worker", "gp") == 1
        receipts = db.execute(
            """SELECT due_world_time FROM economy_business_cost_receipts
               WHERE campaign_id='c' AND producer_id='hero-mill' AND status='settled'
               ORDER BY due_world_time"""
        ).fetchall()
        assert [row["due_world_time"] for row in receipts] == [
            (BUSINESS_START + timedelta(hours=24 * period)).isoformat()
            for period in range(1, expected_periods + 1)
        ]
        producer = costs._producer_db(db, "c", "hero-mill")
        cursor = costs.projection_db(db, "c", producer)["last_settled_world_time"]
        expected_cursor = (
            BUSINESS_START + timedelta(hours=24 * expected_periods + 31) if has_overhead else resume
        )
        assert cursor == expected_cursor.isoformat()
