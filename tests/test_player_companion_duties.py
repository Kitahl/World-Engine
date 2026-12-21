"""Public companion duty agreements over canonical paid employment."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.npc_life import NpcLifeKernel
from world_engine.player_companions import PlayerCompanionKernel


START = "2020-01-01T00:00:00+00:00"


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Companion duties", START)
    engine.upsert_location("c", "square", "Square")
    engine.upsert_location("c", "road", "Road")
    engine.save_location_link("c", "square", "road", travel_hours=0, bidirectional=True)
    engine.upsert_character("c", "hero", "Hero", location="square", hp=10, max_hp=10)
    engine.upsert_character("c", "other", "Other", location="square", hp=10, max_hp=10)
    engine.upsert_npc(
        "c", "guide", "Guide", location="square", hp=10, max_hp=10,
        stats={
            "companion_offer": {
                "version": 1, "willing": True, "fee": 0, "currency_key": "gp",
            }
        },
    )
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    with engine._write_db() as db:
        PlayerCompanionKernel.install_schema_db(db)
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 10)
    return engine


def _turn(
    engine: WorldEngine, parameters: dict, key: str, *, mode: str = "execute",
    capability: str = "player.companions.interact",
) -> dict:
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode,
        expected_revision=engine.get_campaign("c")["revision"],
        idempotency_key=key, enforce_pbem=True, pbem_policy_enabled=False,
        intents=[{"capability": capability, "parameters": parameters}],
    )


def _recruit(engine: WorldEngine) -> dict:
    result = _turn(engine, {"action": "recruit", "npc_id": "guide"}, "recruit-guide")
    assert result["status"] == "completed", result
    return result


def _author_duty(
    engine: WorldEngine, job_id: str = "watch-square", *, character_id: str = "hero",
    npc_id: str = "guide", advertisement_keys: list[str] | None = None,
    priority: float = 0,
    business_producer_id: str | None = None, consented_business_id: str | None = None,
) -> None:
    life = NpcLifeKernel(engine)
    consent = {
        "version": 1, "character_id": character_id, "npc_id": npc_id, "boundary": "noncombat",
    }
    metadata = {
        "advertisement": {
            "visibility": "actor",
            "actor_keys": advertisement_keys or [f"npc:{npc_id}"],
        },
        "companion_duty": consent,
    }
    if business_producer_id is not None:
        metadata["business_producer_id"] = business_producer_id
    if consented_business_id is not None:
        consent["business_producer_id"] = consented_business_id
    life.create_job(
        "c", job_id, "watch", f"Watch duty {job_id}", location_id="square",
        priority=priority, metadata=metadata,
    )
    life.save_employment_terms(
        "c", job_id, employer_kind="character", employer_id=character_id,
        wage_amount=2, currency_key="gp", shift_minutes=60,
        max_commute_hours=0, wage_mode="completed_shift",
    )


def _balance(engine: WorldEngine, kind: str, owner_id: str) -> float:
    with engine._db() as db:
        return EconomyKernel(engine)._balance_db(db, "c", kind, owner_id, "gp")


def _reservation(engine: WorldEngine, job_id: str = "watch-square") -> dict | None:
    with engine._db() as db:
        row = db.execute(
            """SELECT * FROM npc_job_reservations
               WHERE campaign_id='c' AND job_id=? AND npc_id='guide'""",
            (job_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def test_public_exact_duty_plan_accept_work_pay_once_replay_and_reopen(tmp_path: Path) -> None:
    path = tmp_path / "duty-loop.sqlite3"
    engine = _world(path)
    _recruit(engine)
    _author_duty(engine)

    options = _turn(
        engine, {"action": "duty_options", "npc_id": "guide"}, "duty-options",
    )
    expected_offer = {
        "job_id": "watch-square", "title": "Watch duty watch-square",
        "kind": "watch", "location_id": "square", "boundary": "noncombat",
        "payment": {"amount": 2.0, "currency_key": "gp"},
        "shift_minutes": 60, "wage_mode": "completed_shift",
    }
    assert options["steps"][0]["result"]["offers"] == [expected_offer]

    before_plan = (engine.get_campaign("c"), _balance(engine, "character", "hero"))
    planned = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "plan-duty", mode="plan",
    )
    assert planned["status"] == "planned", planned
    assert (engine.get_campaign("c"), _balance(engine, "character", "hero")) == before_plan
    assert _reservation(engine) is None

    accepted = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty",
    )
    assert accepted["status"] == "completed", accepted
    assert accepted["steps"][0]["result"]["duty"] == expected_offer
    assert _reservation(engine)["status"] == "active"
    status = _turn(engine, {"action": "status"}, "duty-status")
    companion = status["steps"][0]["result"]["companions"][0]
    assert companion["status"] == "paused"
    assert companion["pause_reason"] == "companion_duty"
    assert companion["duty"]["payment"] == expected_offer["payment"]
    assert companion["duty"]["paid_amount"] == 0
    with pytest.raises(ValueError, match="cannot change while a reservation is active"):
        NpcLifeKernel(engine).save_employment_terms(
            "c", "watch-square", employer_kind="character", employer_id="hero",
            wage_amount=9, currency_key="gp", shift_minutes=60,
            max_commute_hours=0, wage_mode="completed_shift",
        )

    moved = _turn(
        engine, {"destination": "road"}, "move-during-duty", capability="actor.move",
    )
    assert moved["status"] == "completed", moved
    assert engine.get_actor("c", "character", "hero")["location"] == "road"
    assert engine.get_actor("c", "npc", "guide")["location"] == "square"

    paid = _turn(engine, {"minutes": 1440}, "settle-duty", capability="world.advance")
    assert paid["status"] == "completed", paid
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (8, 2)
    after_paid = engine.get_campaign("c")
    replay = _turn(engine, {"minutes": 1440}, "settle-duty", capability="world.advance")
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c") == after_paid
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (8, 2)
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM events WHERE campaign_id='c' AND event_type='employment_payment'"
        ).fetchone()[0] == 1

    reopened = WorldEngine(path)
    reopened_status = _turn(reopened, {"action": "status"}, "reopened-duty-status")
    assert reopened_status["steps"][0]["result"]["companions"][0]["duty"]["paid_amount"] == 2
    accepted_replay = _turn(
        reopened,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty",
    )
    assert accepted_replay["idempotent_replay"] is True
    assert accepted_replay["steps"] == accepted["steps"]


def test_business_duty_requires_specific_agreement_and_uses_canonical_payroll(tmp_path):
    path = tmp_path / "business-duty.sqlite3"
    engine = _world(path)
    _recruit(engine)
    economy = EconomyKernel(engine)
    engine.save_item_def("c", "grain", "Grain", base_price=1)
    engine.save_item_def("c", "flour", "Flour", base_price=3)
    with engine._write_db() as db:
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','milling','craft','{"grain":2}','flour',1,
                      NULL,10,1,NULL,'{}',?)""",
            (engine._now(),),
        )
    for producer_id, location, owner, active in (
        ("local-mill", "square", "hero", True),
        ("foreign-mill", "square", "other", True),
        ("remote-mill", "road", "hero", True),
        ("paused-mill", "square", "hero", False),
    ):
        economy.save_producer("c", producer_id, location, "character", owner, "milling", active=active)

    _author_duty(engine, "plain")
    for job_id, producer_id, consent_id in (
        ("mill-duty", "local-mill", "local-mill"),
        ("no-producer-consent", "local-mill", None),
        ("wrong-producer-consent", "local-mill", "other-mill"),
        ("foreign-duty", "foreign-mill", "foreign-mill"),
        ("remote-duty", "remote-mill", "remote-mill"),
        ("paused-duty", "paused-mill", "paused-mill"),
    ):
        _author_duty(
            engine, job_id, business_producer_id=producer_id, consented_business_id=consent_id,
        )
    life = NpcLifeKernel(engine)
    with engine._db() as db:
        assert [job["id"] for job in life._employment_candidates_db(db, "c")] == ["plain"]
    with pytest.raises(ValueError, match="business duty requires a companion agreement"):
        life.reserve_job("c", "mill-duty", "guide")
    assert _reservation(engine, "mill-duty") is None

    options = _turn(engine, {"action": "duty_options", "npc_id": "guide"}, "business-options")
    offers = {offer["job_id"]: offer for offer in options["steps"][0]["result"]["offers"]}
    assert set(offers) == {"mill-duty", "plain"}
    assert offers["mill-duty"]["business_producer_id"] == "local-mill"
    assert "business_producer_id" not in offers["plain"]
    invalid = _turn(
        engine, {"action": "accept_duty", "npc_id": "guide", "job_id": "no-producer-consent"},
        "invalid-business-consent",
    )
    assert invalid["steps"][0]["status"] == "rejected_by_action_boundary"
    assert _reservation(engine, "no-producer-consent") is None
    proposal = {"action": "accept_duty", "npc_id": "guide", "job_id": "mill-duty"}
    accepted = _turn(engine, proposal, "accept-mill-duty")
    assert accepted["status"] == "completed", accepted
    assert accepted["steps"][0]["result"]["duty"] == offers["mill-duty"]
    assert _reservation(engine, "mill-duty")["status"] == "active"
    _turn(engine, {"minutes": 1440}, "settle-mill-duty", capability="world.advance")
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (8, 2)

    engine = WorldEngine(path)
    replay = _turn(engine, proposal, "accept-mill-duty")
    assert replay["idempotent_replay"] is True
    assert replay["steps"] == accepted["steps"]
    status = _turn(
        engine, {"action": "status", "producer_id": "local-mill"}, "mill-paid-status",
        capability="player.business.interact",
    )
    payroll = status["steps"][0]["result"]["business"]["operating_lifecycle"]["payroll"]
    assert (payroll["active_workers"], payroll["paid_amount"]) == (1, 2)
    companion = _turn(engine, {"action": "status"}, "linked-duty-status")
    duty = companion["steps"][0]["result"]["companions"][0]["duty"]
    assert (duty["business_producer_id"], duty["paid_amount"]) == ("local-mill", 2)

    # A stale reservation cannot pay if its agreement has disappeared.
    life = NpcLifeKernel(engine)
    with pytest.raises(ValueError, match="business duty requires a companion agreement"):
        life.reserve_job("c", "mill-duty", "guide")
    next_day = datetime.fromisoformat(START) + timedelta(days=2)
    with engine._write_db() as db:
        db.execute(
            """UPDATE player_companion_contracts SET duty_terms_json='invalid'
               WHERE campaign_id='c' AND npc_id='guide'""",
        )
        assert life.step_jobs_db(db, "c", engine._next_revision(db, "c"), next_day)["blocked"] == 1
    assert _reservation(engine, "mill-duty")["blocked_code"] == "agreement_unavailable"
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == (8, 2)


def test_end_or_dismiss_releases_only_linked_reservation_and_restores_safely(tmp_path: Path) -> None:
    engine = _world(tmp_path / "end-duty.sqlite3")
    _recruit(engine)
    _author_duty(engine)
    assert _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty",
    )["status"] == "completed"

    ended = _turn(engine, {"action": "end_duty", "npc_id": "guide"}, "end-duty")
    result = ended["steps"][0]["result"]
    assert result["reservation_released"] is True
    assert result["following_status"] == "active"
    assert _reservation(engine)["status"] == "released"
    assert "duty_job_id" not in PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"][0]
    reaccepted = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty-again",
    )
    assert reaccepted["status"] == "completed", reaccepted
    assert _reservation(engine)["status"] == "active"
    assert _turn(
        engine, {"action": "end_duty", "npc_id": "guide"}, "end-duty-again",
    )["status"] == "completed"
    assert _turn(
        engine, {"destination": "road"}, "move-after-duty", capability="actor.move",
    )["status"] == "completed"
    assert engine.get_actor("c", "npc", "guide")["location"] == "road"

    engine = _world(tmp_path / "dismiss-duty.sqlite3")
    _recruit(engine)
    _author_duty(engine)
    _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty",
    )
    dismissed = _turn(engine, {"action": "dismiss", "npc_id": "guide"}, "dismiss-duty")
    assert dismissed["status"] == "completed", dismissed
    assert _reservation(engine)["status"] == "released"
    before = (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide"))
    _turn(engine, {"minutes": 1440}, "advance-dismissed", capability="world.advance")
    assert (_balance(engine, "character", "hero"), _balance(engine, "npc", "guide")) == before


def test_interrupted_or_externally_ended_duty_never_restores_unready_following(tmp_path: Path) -> None:
    engine = _world(tmp_path / "interrupted.sqlite3")
    _recruit(engine)
    _author_duty(engine)
    _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty",
    )
    with engine._write_db() as db:
        db.execute("UPDATE npcs SET hp=0 WHERE campaign_id='c' AND id='guide'")
    _turn(engine, {"minutes": 1440}, "advance-incapacitated", capability="world.advance")
    status = _turn(engine, {"action": "status"}, "interrupted-status")
    duty = status["steps"][0]["result"]["companions"][0]["duty"]
    assert duty["status"] == "active"
    assert duty["blocked_code"] == "actor_incapacitated"
    assert duty["paid_amount"] == 0
    ended = _turn(engine, {"action": "end_duty", "npc_id": "guide"}, "end-interrupted")
    assert ended["steps"][0]["result"]["following_status"] == "paused"
    assert ended["steps"][0]["result"]["pause_reason"] == "npc_not_capable"
    assert _reservation(engine)["status"] == "released"

    engine = _world(tmp_path / "externally-ended.sqlite3")
    _recruit(engine)
    _author_duty(engine)
    _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "accept-duty",
    )
    NpcLifeKernel(engine).release_job("c", "watch-square", "guide")
    NpcLifeKernel(engine).save_employment_terms(
        "c", "watch-square", employer_kind="character", employer_id="hero",
        wage_amount=9, currency_key="gp", shift_minutes=60,
        max_commute_hours=0, wage_mode="completed_shift",
    )
    linked_status = _turn(engine, {"action": "status"}, "ended-linked-status")
    assert linked_status["steps"][0]["result"]["companions"][0]["duty"]["payment"]["amount"] == 2
    ended = _turn(engine, {"action": "end_duty", "npc_id": "guide"}, "clear-ended")
    assert ended["steps"][0]["result"]["reservation_released"] is False
    assert ended["steps"][0]["result"]["following_status"] == "active"
    assert _reservation(engine)["status"] == "released"


def test_unbound_foreign_unfunded_and_other_job_duties_fail_closed(tmp_path: Path) -> None:
    engine = _world(tmp_path / "boundaries.sqlite3")
    _recruit(engine)
    _author_duty(engine, "foreign", character_id="other")
    _author_duty(engine, "wrong-ad", advertisement_keys=["npc:someone-else"])
    life = NpcLifeKernel(engine)
    life.create_job("c", "plain", "watch", "Plain job", location_id="square")
    life.save_employment_terms(
        "c", "plain", employer_kind="character", employer_id="hero",
        wage_amount=2, currency_key="gp", shift_minutes=60,
        max_commute_hours=0, wage_mode="completed_shift",
    )

    error_codes = []
    for index, job_id in enumerate(("missing", "foreign", "wrong-ad", "plain")):
        denied = _turn(
            engine,
            {"action": "accept_duty", "npc_id": "guide", "job_id": job_id},
            f"denied-{index}",
        )
        assert denied["steps"][0]["status"] == "rejected_by_action_boundary"
        error_codes.append(denied["steps"][0]["error"]["code"])
    assert len(set(error_codes)) == 1

    _author_duty(engine, "valid")
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 1)
    unfunded = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "valid"},
        "unfunded",
    )
    assert unfunded["steps"][0]["error"]["code"] == error_codes[0]

    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "hero", "gp", 10)
    life.create_job("c", "other-job", "labor", "Other paid job", location_id="square")
    life.save_employment_terms(
        "c", "other-job", employer_kind="location", employer_id="square",
        wage_amount=0, currency_key="gp", shift_minutes=60,
        max_commute_hours=0, wage_mode="completed_shift",
    )
    life.reserve_job("c", "other-job", "guide")
    other_job = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "valid"},
        "other-job-active",
    )
    assert other_job["steps"][0]["error"]["code"] == error_codes[0]
    assert _reservation(engine, "valid") is None


def test_duty_discovery_caps_after_safe_eligibility_and_reports_true_truncation(tmp_path: Path) -> None:
    engine = _world(tmp_path / "eligible-after-prefix.sqlite3")
    _recruit(engine)
    for index in range(51):
        _author_duty(
            engine, f"a-invalid-{index:03}",
            advertisement_keys=["npc:not-guide"], priority=10,
        )
    _author_duty(engine, "z-valid", priority=0)

    options = _turn(
        engine, {"action": "duty_options", "npc_id": "guide"},
        "eligible-after-invalid-prefix",
    )["steps"][0]["result"]
    assert [offer["job_id"] for offer in options["offers"]] == ["z-valid"]
    assert options["offers_truncated"] is False

    engine = _world(tmp_path / "false-truncation.sqlite3")
    _recruit(engine)
    for index in range(50):
        _author_duty(engine, f"a-valid-{index:03}", priority=10)
    _author_duty(
        engine, "z-invalid", advertisement_keys=["npc:not-guide"], priority=0,
    )
    options = _turn(
        engine, {"action": "duty_options", "npc_id": "guide"},
        "fifty-eligible-one-invalid",
    )["steps"][0]["result"]
    assert len(options["offers"]) == 50
    assert options["offers_truncated"] is False


def test_preexisting_same_job_reservation_is_not_adopted_or_released(tmp_path: Path) -> None:
    engine = _world(tmp_path / "preexisting-reservation.sqlite3")
    _recruit(engine)
    _author_duty(engine)
    NpcLifeKernel(engine).reserve_job("c", "watch-square", "guide")

    options = _turn(
        engine, {"action": "duty_options", "npc_id": "guide"},
        "preexisting-options",
    )["steps"][0]["result"]
    assert options["offers"] == []
    denied = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "cannot-adopt-reservation",
    )
    assert denied["steps"][0]["status"] == "rejected_by_action_boundary"
    assert _reservation(engine)["status"] == "active"
    contract = PlayerCompanionKernel(engine).status_for_actor("c", "hero")["companions"][0]
    assert contract["status"] == "active"
    assert "duty_job_id" not in contract

    dismissed = _turn(
        engine, {"action": "dismiss", "npc_id": "guide"},
        "dismiss-with-foreign-reservation",
    )
    assert dismissed["status"] == "completed", dismissed
    assert _reservation(engine)["status"] == "active"


def test_accept_rollback_and_legacy_receipt_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "rollback.sqlite3"
    engine = _world(path)
    _recruit(engine)
    _author_duty(engine)
    before = (engine.get_campaign("c"), PlayerCompanionKernel(engine).status_for_actor("c", "hero"))
    original = MechanismKernel.execute_operator_db

    def fail_after_reserve(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise RuntimeError("injected after reserve")

    monkeypatch.setattr(MechanismKernel, "execute_operator_db", fail_after_reserve)
    failed = _turn(
        engine,
        {"action": "accept_duty", "npc_id": "guide", "job_id": "watch-square"},
        "rollback-duty",
    )
    assert failed["steps"][0]["status"] == "failed"
    assert _reservation(engine) is None
    assert (engine.get_campaign("c"), PlayerCompanionKernel(engine).status_for_actor("c", "hero")) == before

    legacy_path = tmp_path / "legacy.sqlite3"
    legacy = _world(legacy_path)
    with legacy._write_db() as db:
        db.execute("ALTER TABLE player_companion_commands RENAME TO player_companion_commands_new")
        db.execute(
            """CREATE TABLE player_companion_commands (
                campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, command_id TEXT NOT NULL,
                request_digest TEXT NOT NULL,
                action TEXT NOT NULL CHECK(action IN ('recruit','dismiss')),
                npc_id TEXT NOT NULL, result_json TEXT NOT NULL, revision INTEGER NOT NULL,
                world_time TEXT NOT NULL, created_at TEXT NOT NULL,
                PRIMARY KEY(campaign_id,character_id,command_id))"""
        )
        db.execute(
            """INSERT INTO player_companion_commands VALUES(
               'c','hero','legacy-command','digest','recruit','guide','{"legacy":true}',0,?,?)""",
            (START, legacy._now()),
        )
        db.execute("DROP TABLE player_companion_commands_new")
    reopened = WorldEngine(legacy_path)
    with reopened._db() as db:
        row = db.execute(
            "SELECT action,job_id,result_json FROM player_companion_commands WHERE command_id='legacy-command'"
        ).fetchone()
        schema = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='player_companion_commands'"
        ).fetchone()["sql"]
    assert tuple(row) == ("recruit", None, '{"legacy":true}')
    assert "accept_duty" in schema and "end_duty" in schema
