"""Public witness-to-report bridge over the existing crime ledger."""

from __future__ import annotations

from world_engine.economy import EconomyKernel
from world_engine.engine import WorldEngine


def _world(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "crime-report.sqlite3")
    engine.ensure_campaign("c", "Crime reporting", "2020-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.upsert_npc("c", "thief", "Thief", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.world_systems_dispatch("record_crime", "c", {
        "crime_id": "seen-theft", "offender_kind": "npc", "offender_id": "thief",
        "jurisdiction": "town", "offense": "theft", "severity": 1, "evidence": 1,
        "witnesses": ["hero"],
    })
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "location", "town", "gp", 20)
    engine.resolve_turn("c", mode="capabilities")
    return engine


def _turn(engine, parameters, key):
    return engine.resolve_turn("c", actor_kind="character", actor_id="hero", enforce_pbem=True, idempotency_key=key, intents=[{"capability": "player.interact", "parameters": parameters}])


def test_public_witness_can_discover_report_and_persist_a_crime_consequence(tmp_path) -> None:
    engine = _world(tmp_path)
    options = _turn(engine, {"action": "options"}, "crime-options")
    assert options["steps"][0]["result"]["reportable_crimes"] == [{"id": "seen-theft", "offense": "theft", "status": "open"}]
    reported = _turn(engine, {"action": "report_crime", "crime_id": "seen-theft"}, "crime-report")
    assert reported["status"] == "completed"
    assert reported["steps"][0]["result"]["status"] == "reported"
    assert reported["steps"][0]["action_time"]["applied_minutes"] == 5
    with engine._db() as db:
        crime = db.execute("SELECT status,metadata_json FROM crimes WHERE campaign_id='c' AND id='seen-theft'").fetchone()
        event = db.execute("SELECT event_type FROM events WHERE campaign_id='c' AND event_type='crime_report'").fetchone()
    assert crime["status"] == "reported"
    assert engine._loads(crime["metadata_json"])["player_reports"] == ["hero"]
    assert event is not None
    reopened = WorldEngine(engine.db_path)
    assert _turn(reopened, {"action": "report_crime", "crime_id": "seen-theft"}, "crime-report")["idempotent_replay"] is True


def test_public_investigation_identifies_only_recorded_suspect_and_pays_real_bounty(tmp_path) -> None:
    engine = _world(tmp_path)
    assert _turn(engine, {"action": "report_crime", "crime_id": "seen-theft"}, "report-first")["status"] == "completed"
    investigated = _turn(engine, {"action": "investigate_crime", "crime_id": "seen-theft"}, "investigate")
    result = investigated["steps"][0]["result"]
    assert result["outcome"] == "suspect_identified"
    assert result["suspect_id"] == "thief"
    assert investigated["steps"][0]["action_time"]["applied_minutes"] == 30
    claimed = _turn(engine, {"action": "claim_bounty", "crime_id": "seen-theft"}, "claim")
    assert claimed["steps"][0]["result"]["outcome"] == "bounty_paid"
    assert claimed["steps"][0]["result"]["bounty"] == 10.0
    with engine._db() as db:
        hero = EconomyKernel(engine)._balance_db(db, "c", "character", "hero", "gp")
        town = EconomyKernel(engine)._balance_db(db, "c", "location", "town", "gp")
    assert (hero, town) == (10.0, 10.0)
    reopened = WorldEngine(engine.db_path)
    assert _turn(reopened, {"action": "claim_bounty", "crime_id": "seen-theft"}, "claim")["idempotent_replay"] is True


def test_public_surrender_persists_a_lawful_case_state_without_forging_penalty(tmp_path) -> None:
    engine = _world(tmp_path)
    engine.world_systems_dispatch("record_crime", "c", {
        "crime_id": "own-trespass", "offender_kind": "character", "offender_id": "hero",
        "jurisdiction": "town", "offense": "trespass", "severity": 1, "evidence": 1,
        "witnesses": ["hero"],
    })
    with engine._write_db() as db:
        db.execute("UPDATE crimes SET status='reported' WHERE campaign_id='c' AND id='own-trespass'")
    surrendered = _turn(engine, {"action": "surrender_crime", "crime_id": "own-trespass"}, "surrender")
    assert surrendered["status"] == "completed"
    assert surrendered["steps"][0]["result"]["status"] == "surrendered"
    with engine._db() as db:
        assert db.execute("SELECT status FROM crimes WHERE campaign_id='c' AND id='own-trespass'").fetchone()[0] == "surrendered"
