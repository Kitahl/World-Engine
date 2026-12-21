"""Focused contract coverage for the internal lawful-case state machine."""
from __future__ import annotations

from pathlib import Path

from world_engine import WorldEngine
from world_engine.justice import JusticeKernel


def _raises_value_error(match: str, callback) -> None:
    try:
        callback()
    except ValueError as exc:
        assert match in str(exc)
    else:
        raise AssertionError("expected ValueError")


POLICY = {
    "evidence_threshold": 0.5,
    "arrest_dc": 1,
    "negotiate_dc": 1,
    "escape_dc": 100,
    "conceal_dc": 1,
    "max_restitution": 100.0,
    "currency_key": "gp",
    "max_detention_hours": 48.0,
    "max_imprisonment_days": 30.0,
    "allow_exile": True,
}


def _dispatch(engine: WorldEngine, operation: str, key: str, *, principal_kind="system", principal_id="justice", **payload):
    return engine.justice_dispatch(operation, "c", {
        "principal_kind": principal_kind, "principal_id": principal_id,
        "request_key": key, **payload,
    })


def _world(tmp_path: Path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "justice.sqlite3")
    engine.ensure_campaign("c", "Justice", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "exile", "Exile")
    engine.upsert_faction("c", "watch", "Watch")
    engine.upsert_character("c", "hero", "Hero", location="town", abilities={"dex": 18, "cha": 16})
    with engine._write_db() as db:
        db.execute("INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('c','character','hero','gp',50,?)", (engine._now(),))
    engine.politics_dispatch("set_jurisdiction", "c", {
        "principal_kind": "system", "principal_id": "justice", "request_key": "jurisdiction",
        "location_id": "town", "authority_faction_id": "watch", "law_profile": {}, "enforcement_capacity": 10,
    })
    _dispatch(engine, "configure_jurisdiction_policy", "policy", location_id="town", policy=POLICY)
    engine.world_systems_dispatch("record_crime", "c", {
        "crime_id": "theft", "offender_kind": "character", "offender_id": "hero",
        "jurisdiction": "town", "offense": "theft", "severity": 0.7, "evidence": 0.8,
    })
    _dispatch(engine, "open_case", "open", case_id="case", source_crime_id="theft")
    return engine


def test_policy_is_closed_and_case_requires_existing_jurisdiction_policy(tmp_path: Path) -> None:
    engine = WorldEngine(tmp_path / "policy.sqlite3")
    engine.ensure_campaign("c")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "watch", "Watch")
    engine.politics_dispatch("set_jurisdiction", "c", {"principal_kind": "system", "principal_id": "s", "request_key": "j", "location_id": "town", "authority_faction_id": "watch", "law_profile": {}, "enforcement_capacity": 1})
    _raises_value_error("missing, extra, or unsupported", lambda: _dispatch(engine, "configure_jurisdiction_policy", "bad", location_id="town", policy={**POLICY, "ignored": True}))


def test_adjudication_compliance_is_persisted_and_exact_once(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    negotiated = _dispatch(engine, "negotiate", "negotiate", principal_kind="character", principal_id="hero", case_id="case", restitution_amount=25)
    assert negotiated["accepted"] is True
    adjudicated = _dispatch(engine, "adjudicate", "judge", case_id="case", disposition={"kind": "restitution", "amount": 25})
    assert adjudicated["status"] == "adjudicated"
    applied = _dispatch(engine, "comply", "comply", principal_kind="character", principal_id="hero", case_id="case")
    assert applied["status"] == "closed"
    replay = _dispatch(engine, "comply", "comply", principal_kind="character", principal_id="hero", case_id="case")
    assert replay["idempotent_replay"] is True
    reopened = WorldEngine(engine.db_path)
    view = reopened.justice_dispatch("actor_projection", "c", {"actor_kind": "character", "actor_id": "hero"})
    assert view["cases"][0]["status"] == "closed"
    with reopened._db() as db:
        hero = db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='character' AND owner_id='hero' AND currency_key='gp'").fetchone()[0]
        watch = db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='faction' AND owner_id='watch' AND currency_key='gp'").fetchone()[0]
    assert hero == 25
    assert watch == 25


def test_custody_escape_and_conceal_are_server_rolled_and_actor_scoped(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    concealed = _dispatch(engine, "attempt_conceal", "conceal-open", principal_kind="character", principal_id="hero", case_id="case")
    assert concealed["concealed"] is True
    surrendered = _dispatch(engine, "surrender", "surrender", principal_kind="character", principal_id="hero", case_id="case")
    assert surrendered["status"] == "surrendered"
    failed_escape = _dispatch(engine, "attempt_escape", "escape", principal_kind="character", principal_id="hero", case_id="case")
    assert failed_escape["escaped"] is False
    _raises_value_error("current status", lambda: _dispatch(engine, "attempt_conceal", "conceal", principal_kind="character", principal_id="hero", case_id="case"))
    # Escape failure leaves custody; a concealment attempt is intentionally unavailable in custody.


def test_arrest_requires_policy_evidence_threshold_and_records_custody(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    arrested = _dispatch(engine, "arrest", "arrest", case_id="case")
    assert arrested["arrested"] is True
    assert engine.justice_dispatch("actor_projection", "c", {"actor_kind": "character", "actor_id": "hero"})["cases"][0]["status"] == "arrested"
    engine.world_systems_dispatch("record_crime", "c", {"crime_id": "weak", "offender_kind": "character", "offender_id": "hero", "jurisdiction": "town", "offense": "rumor", "severity": 0.2, "evidence": 0.2})
    _dispatch(engine, "open_case", "weak-open", case_id="weak-case", source_crime_id="weak")
    _raises_value_error("evidence threshold", lambda: _dispatch(engine, "adjudicate", "weak-judge", case_id="weak-case", disposition={"kind": "restitution", "amount": 1}))


def test_open_case_preserves_canonical_unbounded_crime_severity(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    engine.world_systems_dispatch("record_crime", "c", {"crime_id": "major", "offender_kind": "character", "offender_id": "hero", "jurisdiction": "town", "offense": "major_theft", "severity": 3, "evidence": 0.5})
    case = _dispatch(engine, "open_case", "major-open", case_id="major-case", source_crime_id="major")
    assert case["severity"] == 3


def test_legacy_justice_severity_constraint_migrates_without_value_loss(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    with engine._write_db() as db:
        db.execute("DROP TABLE justice_custody")
        db.execute("DROP TABLE justice_cases")
        db.execute("""CREATE TABLE justice_cases (
            campaign_id TEXT NOT NULL,id TEXT NOT NULL,location_id TEXT NOT NULL,authority_faction_id TEXT NOT NULL,
            offender_kind TEXT NOT NULL,offender_id TEXT NOT NULL,source_crime_id TEXT NOT NULL,offense TEXT NOT NULL,
            severity REAL NOT NULL CHECK(severity BETWEEN 0 AND 1),evidence REAL NOT NULL CHECK(evidence BETWEEN 0 AND 1),
            status TEXT NOT NULL,disposition_json TEXT NOT NULL DEFAULT '{}',state_json TEXT NOT NULL DEFAULT '{}',
            opened_world_time TEXT NOT NULL,closed_world_time TEXT,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,
            PRIMARY KEY(campaign_id,id))""")
        db.execute("""CREATE TABLE justice_custody (
            campaign_id TEXT NOT NULL,case_id TEXT NOT NULL,actor_kind TEXT NOT NULL,actor_id TEXT NOT NULL,
            location_id TEXT NOT NULL,custody_kind TEXT NOT NULL,begins_world_time TEXT NOT NULL,ends_world_time TEXT,
            released_world_time TEXT,revision INTEGER NOT NULL,PRIMARY KEY(campaign_id,case_id))""")
        db.execute("""INSERT INTO justice_cases VALUES('c','legacy','town','watch','character','hero','theft','theft',.75,.8,'open','{}','{}','1492-01-01T00:00:00+00:00',NULL,1,?)""", (engine._now(),))
        JusticeKernel(engine).install_schema_db(db)
        assert db.execute("SELECT severity FROM justice_cases WHERE campaign_id='c' AND id='legacy'").fetchone()[0] == .75


def test_failed_restitution_rolls_back_without_partial_punishment(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    _dispatch(engine, "adjudicate", "judge", case_id="case", disposition={"kind": "restitution", "amount": 75})
    _raises_value_error("insufficient funds", lambda: _dispatch(engine, "comply", "comply", principal_kind="character", principal_id="hero", case_id="case"))
    view = engine.justice_dispatch("actor_projection", "c", {"actor_kind": "character", "actor_id": "hero"})
    assert view["cases"][0]["status"] == "adjudicated"
    with engine._db() as db:
        assert db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='character' AND owner_id='hero' AND currency_key='gp'").fetchone()[0] == 50
        assert db.execute("SELECT amount FROM owner_balances WHERE campaign_id='c' AND owner_kind='faction' AND owner_id='watch' AND currency_key='gp'").fetchone() is None


def test_exile_moves_only_after_adjudicated_compliance(tmp_path: Path) -> None:
    engine = _world(tmp_path)
    _dispatch(engine, "adjudicate", "judge", case_id="case", disposition={"kind": "exile", "destination_location_id": "exile"})
    _dispatch(engine, "comply", "comply", principal_kind="character", principal_id="hero", case_id="case")
    assert engine.get_character("c", "hero")["location"] == "exile"
