"""Simulation intake coverage for canonical crime records and JusticeKernel."""
from __future__ import annotations

from world_engine import WorldEngine
from world_engine.justice import JusticeKernel
from world_engine.player_interactions import PlayerInteractionKernel
from world_engine.player_justice import PlayerJusticeKernel

POLICY = {
    "evidence_threshold": 0.5,
    "arrest_dc": 10,
    "negotiate_dc": 10,
    "escape_dc": 10,
    "conceal_dc": 10,
    "max_restitution": 100.0,
    "currency_key": "gp",
    "max_detention_hours": 48.0,
    "max_imprisonment_days": 30.0,
    "allow_exile": True,
}


def _world(tmp_path, *, jurisdiction: bool = True, policy: bool = True) -> WorldEngine:
    engine = WorldEngine(tmp_path / "justice-intake.sqlite3")
    engine.ensure_campaign("c", "Justice intake", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "watch", "Watch")
    engine.upsert_character("c", "hero", "Hero", location="town", abilities={"dex": 10})
    engine.upsert_character("c", "other", "Other", location="town")
    engine.upsert_npc("c", "witness", "Witness", location="town")
    if jurisdiction:
        engine.politics_dispatch("set_jurisdiction", "c", {
            "principal_kind": "system", "principal_id": "test", "request_key": "jurisdiction",
            "location_id": "town", "authority_faction_id": "watch",
            "law_profile": {}, "enforcement_capacity": 1,
        })
    if policy:
        engine.justice_dispatch("configure_jurisdiction_policy", "c", {
            "principal_kind": "system", "principal_id": "test", "request_key": "policy",
            "location_id": "town", "policy": POLICY,
        })
    return engine


def _crime(engine: WorldEngine, crime_id: str, *, offender_id: str = "hero", evidence: float = 1.0, witnesses=None, status: str = "open") -> None:
    engine.world_systems_dispatch("record_crime", "c", {
        "crime_id": crime_id,
        "offender_kind": "character",
        "offender_id": offender_id,
        "jurisdiction": "town",
        "offense": "theft",
        "severity": 1,
        "evidence": evidence,
        "witnesses": ["witness"] if witnesses is None else witnesses,
    })
    if status != "open":
        with engine._write_db() as db:
            db.execute(
                "UPDATE crimes SET status=? WHERE campaign_id='c' AND id=?",
                (status, crime_id),
            )


def _case_sources(engine: WorldEngine) -> list[str]:
    with engine._db() as db:
        return [str(row["source_crime_id"]) for row in db.execute(
            "SELECT source_crime_id FROM justice_cases WHERE campaign_id='c' ORDER BY source_crime_id"
        )]


def test_detected_pickpocket_intakes_to_actor_owned_public_options(tmp_path, monkeypatch) -> None:
    engine = _world(tmp_path)
    interactions = PlayerInteractionKernel(engine)
    monkeypatch.setattr(
        interactions, "_opposed_stealth_db", lambda *args, **kwargs: ({"total": 1}, True)
    )
    detected = interactions.dispatch(
        "c", actor_kind="character", actor_id="hero", payload={"action": "pickpocket", "npc_id": "witness"}
    )
    advanced = engine.advance_world("c", 1)

    case_id = JusticeKernel._intake_case_id("c", str(detected["crime_id"]))
    options = PlayerJusticeKernel(engine).options("c", actor_id="hero")
    assert advanced["simulation"]["justice_cases_opened"] == 1
    assert [(case["id"], case["operations"]) for case in options["cases"]] == [
        (case_id, ["surrender", "negotiate", "attempt_conceal"])
    ]
    with engine._db() as db:
        event = db.execute(
            "SELECT sensitivity,scope_type,payload_json FROM events WHERE campaign_id='c' AND event_type='justice_case_intake'"
        ).fetchone()
    assert event is not None
    assert (event["sensitivity"], event["scope_type"]) == ("PRIVATE", "SYSTEM")
    assert "witness" not in event["payload_json"]


def test_direct_witnessed_crime_is_idempotent_and_never_exposes_foreign_case(tmp_path) -> None:
    engine = _world(tmp_path)
    _crime(engine, "hero-crime")
    _crime(engine, "other-crime", offender_id="other", status="reported")

    first = engine.advance_world("c", 10)
    second = engine.advance_world("c", 10)
    reopened = WorldEngine(engine.db_path)
    options = PlayerJusticeKernel(reopened).options("c", actor_id="hero")

    assert first["simulation"]["justice_cases_opened"] == 2
    assert second["simulation"]["justice_cases_opened"] == 0
    assert _case_sources(reopened) == ["hero-crime", "other-crime"]
    assert [case["id"] for case in options["cases"]] == [
        JusticeKernel._intake_case_id("c", "hero-crime")
    ]


def test_intake_requires_authored_jurisdiction_policy_and_positive_policy_grade_evidence(tmp_path) -> None:
    no_jurisdiction = _world(tmp_path, jurisdiction=False, policy=False)
    _crime(no_jurisdiction, "no-jurisdiction")
    assert no_jurisdiction.advance_world("c", 1)["simulation"]["justice_cases_opened"] == 0

    no_policy_root = tmp_path / "no-policy"
    no_policy_root.mkdir()
    no_policy = _world(no_policy_root, jurisdiction=True, policy=False)
    _crime(no_policy, "no-policy")
    assert no_policy.advance_world("c", 1)["simulation"]["justice_cases_opened"] == 0

    weak_root = tmp_path / "weak"
    weak_root.mkdir()
    weak = _world(weak_root)
    _crime(weak, "zero-evidence", evidence=0, status="reported")
    _crime(weak, "below-threshold", evidence=0.49, status="investigated")
    assert weak.advance_world("c", 1)["simulation"]["justice_cases_opened"] == 0
    assert _case_sources(weak) == []


def test_witness_detection_requires_distinct_living_local_actor(tmp_path) -> None:
    """Open-status crimes rely on a real witness, never just a known id."""
    engine = _world(tmp_path)
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_npc("c", "remote-witness", "Remote witness", location="remote")
    engine.upsert_npc("c", "dead-witness", "Dead witness", location="town")
    with engine._write_db() as db:
        db.execute(
            "UPDATE npcs SET status='dead',hp=0 WHERE campaign_id='c' AND id='dead-witness'"
        )

    _crime(engine, "self", witnesses=["hero"])
    _crime(engine, "remote", witnesses=["remote-witness"])
    _crime(engine, "dead", witnesses=["dead-witness"])
    _crime(engine, "local", witnesses=["witness"])

    result = engine.advance_world("c", 1)["simulation"]

    assert result["justice_cases_opened"] == 1
    assert _case_sources(engine) == ["local"]


def test_intake_is_inert_without_configured_policy_and_uses_campaign_indexes(tmp_path) -> None:
    """A no-law campaign must not scan its crime history every simulation tick."""
    engine = _world(tmp_path, jurisdiction=False, policy=False)
    _crime(engine, "old-crime")
    statements: list[str] = []
    with engine._write_db() as db:
        db.set_trace_callback(statements.append)
        result = JusticeKernel(engine).intake_crimes_db(db, "c", revision=0)
        db.set_trace_callback(None)
    assert result == {"examined": 0, "created": 0, "skipped": 0, "deferred": False}
    assert not any("from crimes" in statement.lower() for statement in statements)

    indexed = _world(tmp_path / "indexed")
    _crime(indexed, "candidate")
    with indexed._db() as db:
        plan = db.execute(
            """EXPLAIN QUERY PLAN
               SELECT * FROM crimes AS crime
                WHERE crime.campaign_id=?
                  AND NOT EXISTS(
                      SELECT 1 FROM justice_cases AS existing
                       WHERE existing.campaign_id=crime.campaign_id
                         AND existing.source_crime_id=crime.id
                  )
                  AND (crime.world_time>? OR (crime.world_time=? AND crime.id>?))
                ORDER BY crime.world_time,crime.id LIMIT ?""",
            ("c", "", "", "", 4),
        ).fetchall()
    details = "\n".join(str(row[3]) for row in plan).lower()
    assert "idx_crimes_campaign_world_time_id" in details
    assert "idx_justice_cases_campaign_source" in details


def test_malformed_crime_is_skipped_without_blocking_an_eligible_crime(tmp_path) -> None:
    engine = _world(tmp_path)
    _crime(engine, "bad", offender_id="hero")
    _crime(engine, "good", offender_id="hero")
    with engine._write_db() as db:
        db.execute(
            "UPDATE crimes SET offender_id=?,witnesses_json=? WHERE campaign_id='c' AND id='bad'",
            ("missing-offender", "{not-json"),
        )

    simulation = engine.advance_world("c", 1)["simulation"]

    assert (simulation["justice_crimes_examined"], simulation["justice_cases_opened"]) == (2, 1)
    assert simulation["justice_crimes_skipped"] == 1
    assert _case_sources(engine) == ["good"]


def test_intake_has_same_case_identity_and_open_time_for_long_or_chunked_advance(tmp_path) -> None:
    long_root = tmp_path / "long"
    chunked_root = tmp_path / "chunked"
    long_root.mkdir()
    chunked_root.mkdir()
    long = _world(long_root)
    chunked = _world(chunked_root)
    _crime(long, "same-crime")
    _crime(chunked, "same-crime")

    long.advance_world("c", 20)
    chunked.advance_world("c", 10)
    chunked.advance_world("c", 10)
    with long._db() as db:
        long_case = tuple(db.execute(
            "SELECT id,source_crime_id,opened_world_time,status,revision FROM justice_cases WHERE campaign_id='c'"
        ).fetchone())
    with chunked._db() as db:
        chunked_case = tuple(db.execute(
            "SELECT id,source_crime_id,opened_world_time,status,revision FROM justice_cases WHERE campaign_id='c'"
        ).fetchone())
    assert long_case == chunked_case


def test_intake_bounds_examined_and_created_work_without_duplicates(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(JusticeKernel, "MAX_CRIME_INTAKE_EXAMINED", 3)
    monkeypatch.setattr(JusticeKernel, "MAX_CRIME_INTAKE_CREATED", 2)
    engine = _world(tmp_path)
    for number in range(5):
        _crime(engine, f"crime-{number}")

    first = engine.advance_world("c", 1)["simulation"]
    second = engine.advance_world("c", 1)["simulation"]
    third = engine.advance_world("c", 1)["simulation"]

    assert (first["justice_crimes_examined"], first["justice_cases_opened"], first["justice_intake_deferred"]) == (2, 2, 1)
    assert (second["justice_crimes_examined"], second["justice_cases_opened"], second["justice_intake_deferred"]) == (2, 2, 1)
    assert (third["justice_crimes_examined"], third["justice_cases_opened"]) == (1, 1)
    assert _case_sources(engine) == [f"crime-{number}" for number in range(5)]


def test_intake_cursor_reaches_eligible_crime_past_an_ineligible_prefix(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(JusticeKernel, "MAX_CRIME_INTAKE_EXAMINED", 2)
    monkeypatch.setattr(JusticeKernel, "MAX_CRIME_INTAKE_CREATED", 2)
    engine = _world(tmp_path)
    for number in range(5):
        _crime(engine, f"bad-{number}", evidence=0, witnesses=[])
    _crime(engine, "eligible")
    with engine._write_db() as db:
        db.execute(
            "UPDATE crimes SET offender_id=? WHERE campaign_id='c' AND id='bad-0'",
            ("missing-offender",),
        )

    first = engine.advance_world("c", 1)["simulation"]
    second = engine.advance_world("c", 1)["simulation"]
    third = engine.advance_world("c", 1)["simulation"]
    with engine._write_db() as db:
        db.execute(
            """UPDATE crimes SET offender_id=?,evidence=?,witnesses_json=?
               WHERE campaign_id='c' AND id='bad-0'""",
            ("hero", 1, engine._dumps(["witness"])),
        )
    fourth = engine.advance_world("c", 1)["simulation"]

    assert [first["justice_cases_opened"], second["justice_cases_opened"], third["justice_cases_opened"]] == [0, 0, 1]
    assert fourth["justice_cases_opened"] == 1
    assert _case_sources(engine) == ["bad-0", "eligible"]
    with engine._db() as db:
        cursor = db.execute(
            "SELECT last_crime_id FROM justice_crime_intake_cursors WHERE campaign_id='c'"
        ).fetchone()
    assert cursor is not None
    assert cursor["last_crime_id"] == "bad-1"
