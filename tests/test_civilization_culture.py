from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_culture import (
    CONTACT_QUERY,
    MAX_CONTACTS_PER_SCOPE,
    CivilizationCultureKernel,
)
from world_engine.politics import PoliticsKernel
from world_engine.population import PopulationKernel


UTC = timezone.utc
START = datetime(1492, 1, 8, tzinfo=UTC)


def _distribution(old: float, new: float) -> dict[str, float]:
    return {"new": new, "old": old}


def _faith(old: float, new: float) -> dict[str, float]:
    return {"new-faith": new, "old-faith": old}


def _policy(rate: float = 0.25) -> dict:
    return {
        "enabled": True,
        "lookback_days": 7,
        "blend_rate": rate,
        "dimensions": {
            "culture_affiliations": {
                "labels": ["old", "new"],
                "initial_distribution": _distribution(1.0, 0.0),
            },
            "public_faith_affiliations": {
                "labels": ["old-faith", "new-faith"],
                "initial_distribution": _faith(1.0, 0.0),
            },
        },
    }


def _scope(location_id: str, policy: dict | None = None) -> dict:
    return {"id": f"{location_id}-culture", "domain": "culture", "faction_id": "council", "location_id": location_id, "policy": policy or _policy()}


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "culture.sqlite3")
    for campaign in ("c", "other"):
        engine.ensure_campaign(campaign, campaign, START.isoformat())
        for location in ("town", "river", "quiet"):
            engine.upsert_location(campaign, location, location.title())
        engine.upsert_faction(campaign, "council", "Council")
        engine.save_item_def(campaign, "trade-good", "Trade good", base_price=1)
    population = PopulationKernel(engine)
    for campaign in ("c", "other"):
        population.save_cohort(
            campaign, "town-cohort", "town", count=10, culture="town-original",
            state={"public_affiliations": {"culture_affiliations": _distribution(1.0, 0.0), "public_faith_affiliations": _faith(1.0, 0.0)}, "secret_knowledge": {"private": "town-secret"}},
            replace_legacy=True,
        )
        population.save_cohort(
            campaign, "river-cohort", "river", count=10, culture="river-original",
            state={"public_affiliations": {"culture_affiliations": _distribution(0.0, 1.0), "public_faith_affiliations": _faith(0.0, 1.0)}, "secret_knowledge": {"private": "river-secret"}},
            replace_legacy=True,
        )
        population.save_cohort(
            campaign, "quiet-cohort", "quiet", count=7, culture="quiet-original",
            state={"public_affiliations": {"culture_affiliations": _distribution(1.0, 0.0), "public_faith_affiliations": _faith(1.0, 0.0)}, "secret_knowledge": {"private": "quiet-secret"}},
            replace_legacy=True,
        )
    with engine._write_db() as db:
        CivilizationCultureKernel(engine).install_schema_db(db)
    return engine


def _shipment(db, engine, campaign: str, shipment_id: str, source: str, target: str, when: datetime) -> None:
    db.execute(
        """INSERT INTO economy_shipments(
               campaign_id,id,route_id,supply_link_id,from_owner_kind,from_owner_id,to_owner_kind,to_owner_id,
               from_location_id,to_location_id,item_id,qty,currency_key,goods_value,shipping_cost,risk,status,
               depart_world_time,eta_world_time,state_json,updated_at)
           VALUES(?,?,NULL,NULL,'location',?,'location',?,?,?,?,1,'gp',0,0,0,'delivered',?,?,?,?)""",
        (campaign, shipment_id, source, target, source, target, "trade-good",
         (when - timedelta(hours=1)).isoformat(), when.isoformat(), "{}", engine._now()),
    )
    # Economy marks delivery and emits this receipt in the same delivery step;
    # culture uses its world_time rather than ETA as the contact time.
    engine._insert_event(
        db, campaign, 1, "economy_shipment_delivered", f"Shipment {shipment_id} arrived",
        region=target, payload={"shipment_id": shipment_id, "from_location_id": source, "to_location_id": target},
        world_time_override=when.isoformat(),
    )


def _migration(db, engine: WorldEngine, campaign: str, key: str, source: str, target: str, when: datetime) -> None:
    db.execute(
        """INSERT INTO population_flows(campaign_id,flow_key,kind,origin_location_id,destination_location_id,
               cohort_id,destination_cohort_id,count,reason,world_time,revision,state_json,created_at)
           VALUES(?,?, 'migration',?,?,NULL,NULL,1,'culture budget fixture',?,1,'{}',?)""",
        (campaign, key, source, target, when.isoformat(), engine._now()),
    )


def _proposal(engine: WorldEngine, scope: dict, when: datetime = START) -> dict:
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        prepared = adapter.prepare_boundary_db(db, "c", when)
        assert prepared["status"] == "prepared"
        assert adapter.prepare_boundary_db(db, "c", when)["status"] == "replayed"
        before = db.total_changes
        candidates = adapter.propose_db(db, "c", scope, when)
        assert db.total_changes == before
    assert candidates
    return candidates[0]


def _cohort(engine: WorldEngine, campaign: str, cohort_id: str) -> dict:
    with engine._db() as db:
        row = db.execute("SELECT culture,count,state_json FROM population_cohorts WHERE campaign_id=? AND id=?", (campaign, cohort_id)).fetchone()
        return {"culture": row["culture"], "count": float(row["count"]), "state": engine._loads(row["state_json"])}


def _configure_culture_scope(engine: WorldEngine, location_id: str, scope_id: str) -> None:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        PoliticsKernel(engine).set_control_db(
            db, "c", location_id, "council", control=1.0, occupation_state="controlled",
            reason="culture fixture", revision=revision, when=START,
        )
        CivilizationKernel(engine).configure_scope_db(
            db, "c", {**_scope(location_id), "id": scope_id, "cadence_minutes": 1440},
            revision=revision, when=START,
        )


def test_delivered_contact_changes_only_public_aggregate_and_preserves_cohort_identity(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        _shipment(db, engine, "c", "delivered-river-town", "river", "town", START)
    candidate = _proposal(engine, _scope("town"))
    emitted = []
    with engine._write_db() as db:
        result = adapter.execute_db(db, "c", _scope("town"), candidate, revision=42, when=START, decision_key="culture-town-1", emit=lambda *args, **kwargs: emitted.append((args, kwargs)))
    town = _cohort(engine, "c", "town-cohort")
    shares = town["state"]["public_affiliations"]["culture_affiliations"]
    faith = town["state"]["public_affiliations"]["public_faith_affiliations"]
    assert result["status"] == "adopted"
    assert shares == pytest.approx(_distribution(0.75, 0.25))
    assert faith == pytest.approx(_faith(0.75, 0.25))
    assert sum(shares.values()) == pytest.approx(1.0)
    assert town["culture"] == "town-original"
    assert town["count"] == pytest.approx(10.0)
    assert town["state"]["secret_knowledge"] == {"private": "town-secret"}
    assert emitted[0][1] == {"sensitivity": "PRIVATE", "scope_type": "ENTITY", "principal_kind": "faction", "principal_id": "council"}
    with engine._db() as db:
        receipt = db.execute("SELECT observed_json,input_digest FROM population_public_affiliation_receipts WHERE campaign_id='c' AND decision_key='culture-town-1'").fetchone()
    observed = engine._loads(receipt["observed_json"])
    assert observed["source_location_id"] == "river"
    assert set(observed["dimensions"]) == {"culture_affiliations", "public_faith_affiliations"}
    assert observed["contacts_digest"]
    assert receipt["input_digest"]


def test_disconnected_or_non_delivered_contacts_and_private_state_do_not_change_affiliations(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        # A row with a location relationship but no delivered contact is insufficient.
        db.execute(
            """INSERT INTO economy_shipments(
                   campaign_id,id,route_id,supply_link_id,from_owner_kind,from_owner_id,to_owner_kind,to_owner_id,
                   from_location_id,to_location_id,item_id,qty,currency_key,goods_value,shipping_cost,risk,status,
                   depart_world_time,eta_world_time,state_json,updated_at)
               VALUES('c','in-flight',NULL,NULL,'location','river','location','town','river','town','trade-good',1,'gp',0,0,0,'in_transit',?,?,?,?)""",
            ((START - timedelta(hours=1)).isoformat(), START.isoformat(), "{}", engine._now()),
        )
        adapter.prepare_boundary_db(db, "c", START)
        assert adapter.propose_db(db, "c", _scope("town"), START) == []
        assert adapter.propose_db(db, "c", _scope("quiet"), START) == []
    assert _cohort(engine, "c", "town-cohort")["state"]["public_affiliations"]["culture_affiliations"] == _distribution(1.0, 0.0)
    assert _cohort(engine, "c", "town-cohort")["state"]["secret_knowledge"] == {"private": "town-secret"}


def test_missing_source_dimension_is_skipped_not_fabricated_from_target_policy(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        # The river publishes culture only.  Its missing faith projection may
        # not be filled from Town's policy initial distribution.
        state = engine._loads(db.execute("SELECT state_json FROM population_cohorts WHERE campaign_id='c' AND id='river-cohort'").fetchone()[0])
        state["public_affiliations"] = {"culture_affiliations": _distribution(0.0, 1.0)}
        db.execute("UPDATE population_cohorts SET state_json=? WHERE campaign_id='c' AND id='river-cohort'", (engine._dumps(state),))
        _shipment(db, engine, "c", "source-missing-faith", "river", "town", START)
        adapter.prepare_boundary_db(db, "c", START)
        candidate = adapter.propose_db(db, "c", _scope("town"), START)[0]
        assert set(candidate["arguments"]["dimensions"]) == {"culture_affiliations"}
        assert adapter.execute_db(db, "c", _scope("town"), candidate, revision=12, when=START, decision_key="source-missing-faith")["status"] == "adopted"
    public = _cohort(engine, "c", "town-cohort")["state"]["public_affiliations"]
    assert public["culture_affiliations"] == pytest.approx(_distribution(0.75, 0.25))
    assert public["public_faith_affiliations"] == pytest.approx(_faith(1.0, 0.0))


def test_contact_uses_actual_delivery_receipt_time_and_positive_migration_count(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        _shipment(db, engine, "c", "old-receipt", "river", "town", START)
        db.execute(
            "UPDATE events SET world_time=? WHERE campaign_id='c' AND event_type='economy_shipment_delivered' AND json_extract(payload_json,'$.shipment_id')='old-receipt'",
            ((START - timedelta(days=8)).isoformat(),),
        )
        db.execute(
            """INSERT INTO population_flows(campaign_id,flow_key,kind,origin_location_id,destination_location_id,
                   cohort_id,destination_cohort_id,count,reason,world_time,revision,state_json,created_at)
               VALUES('c','zero-migration','migration','river','town',NULL,NULL,0,'fixture',?,1,'{}',?)""",
            (START.isoformat(), engine._now()),
        )
        adapter.prepare_boundary_db(db, "c", START)
        assert adapter.propose_db(db, "c", _scope("town"), START) == []
        db.execute(
            """INSERT INTO population_flows(campaign_id,flow_key,kind,origin_location_id,destination_location_id,
                   cohort_id,destination_cohort_id,count,reason,world_time,revision,state_json,created_at)
               VALUES('c','positive-migration','migration','river','town',NULL,NULL,2,'fixture',?,2,'{}',?)""",
            (START.isoformat(), engine._now()),
        )
        candidates = adapter.propose_db(db, "c", _scope("town"), START)
    assert candidates and candidates[0]["arguments"]["contact_count"] == 1


def _scheduler_pair(tmp_path, town_scope_id: str, river_scope_id: str) -> dict[str, dict[str, dict[str, float]]]:
    engine = _engine(tmp_path)
    with engine._write_db() as db:
        _shipment(db, engine, "c", "scheduler-river-town", "river", "town", START)
        _shipment(db, engine, "c", "scheduler-town-river", "town", "river", START)
    _configure_culture_scope(engine, "town", town_scope_id)
    _configure_culture_scope(engine, "river", river_scope_id)
    advanced = engine.advance_world("c", 1440, "culture scheduler fixture")
    assert advanced["simulation"]["civilization_executed"] == 2
    return {
        location: _cohort(engine, "c", f"{location}-cohort")["state"]["public_affiliations"]
        for location in ("town", "river")
    }


def test_production_scheduler_freezes_culture_before_batched_scopes_and_rejects_duplicate_location(tmp_path) -> None:
    forward = _scheduler_pair(tmp_path / "forward", "a-town", "z-river")
    reversed_order = _scheduler_pair(tmp_path / "reversed", "z-town", "a-river")
    for location in ("town", "river"):
        for dimension in ("culture_affiliations", "public_faith_affiliations"):
            assert forward[location][dimension] == pytest.approx(reversed_order[location][dimension])
    assert forward["town"]["culture_affiliations"] == pytest.approx(_distribution(0.75, 0.25))
    assert forward["town"]["public_faith_affiliations"] == pytest.approx(_faith(0.75, 0.25))

    engine = _engine(tmp_path / "duplicate")
    _configure_culture_scope(engine, "town", "first-town")
    with engine._write_db() as db, pytest.raises(ValueError, match="only one enabled culture scope"):
        CivilizationKernel(engine).configure_scope_db(
            db, "c", {**_scope("town"), "id": "second-town", "cadence_minutes": 1440},
            revision=engine._next_revision(db, "c"), when=START,
        )


def _run_pair(tmp_path, order: tuple[str, str]) -> dict[str, dict[str, float]]:
    engine = _engine(tmp_path)
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        _shipment(db, engine, "c", "river-town", "river", "town", START)
        _shipment(db, engine, "c", "town-river", "town", "river", START)
        adapter.prepare_boundary_db(db, "c", START)
        proposals = {location: adapter.propose_db(db, "c", _scope(location), START)[0] for location in ("town", "river")}
        for index, location in enumerate(order):
            result = adapter.execute_db(db, "c", _scope(location), proposals[location], revision=50 + index, when=START, decision_key=f"pair-{location}")
            assert result["status"] == "adopted"
    return {location: _cohort(engine, "c", f"{location}-cohort")["state"]["public_affiliations"]["culture_affiliations"] for location in ("town", "river")}


def test_frozen_snapshot_makes_reversed_scope_order_identical_and_campaigns_isolated(tmp_path) -> None:
    forward = _run_pair(tmp_path / "forward", ("town", "river"))
    reverse = _run_pair(tmp_path / "reverse", ("river", "town"))
    for location in ("town", "river"):
        assert forward[location] == pytest.approx(reverse[location])
    assert forward["town"] == pytest.approx(_distribution(0.75, 0.25))
    assert forward["river"] == pytest.approx(_distribution(0.25, 0.75))

    engine = _engine(tmp_path / "isolation")
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        _shipment(db, engine, "c", "only-c", "river", "town", START)
    candidate = _proposal(engine, _scope("town"))
    with engine._write_db() as db:
        assert adapter.execute_db(db, "c", _scope("town"), candidate, revision=3, when=START, decision_key="only-c")["status"] == "adopted"
    assert _cohort(engine, "other", "town-cohort")["state"]["public_affiliations"]["culture_affiliations"] == _distribution(1.0, 0.0)


def test_replay_after_reopen_is_receipt_idempotent_and_policy_requires_explicit_bounded_distribution(tmp_path) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        _shipment(db, engine, "c", "replay-contact", "river", "town", START)
    candidate = _proposal(engine, _scope("town"))
    with engine._write_db() as db:
        assert adapter.execute_db(db, "c", _scope("town"), candidate, revision=7, when=START, decision_key="replay-key")["status"] == "adopted"
    reopened = WorldEngine(engine.db_path)
    with reopened._write_db() as db:
        replayed = CivilizationCultureKernel(reopened).execute_db(db, "c", _scope("town"), candidate, revision=8, when=START, decision_key="replay-key")
        receipt_count = db.execute("SELECT COUNT(*) FROM population_public_affiliation_receipts WHERE campaign_id='c' AND decision_key='replay-key'").fetchone()[0]
    assert replayed == {"status": "adopted", "replayed": True, "distributions": {"culture_affiliations": _distribution(0.75, 0.25), "public_faith_affiliations": _faith(0.75, 0.25)}}
    assert receipt_count == 1
    with reopened._db() as db:
        assert db.execute("SELECT COUNT(DISTINCT boundary_world_time) FROM population_public_affiliation_snapshots WHERE campaign_id='c'").fetchone()[0] == 1
    with pytest.raises(ValueError):
        CivilizationCultureKernel(reopened)._policy({"dimensions": {"culture_affiliations": {"labels": ["a"]}}})
    with pytest.raises(ValueError):
        CivilizationCultureKernel(reopened)._policy({"dimensions": {"culture_affiliations": {"labels": [["unhashable"]], "initial_distribution": {"a": 1.0}}}})


def test_contact_budget_is_complete_or_blocked_and_indexed_without_cross_tenant_or_time_leakage(tmp_path) -> None:
    # Exactly the budget is a complete observed contact set and remains eligible.
    engine = _engine(tmp_path / "exact")
    adapter = CivilizationCultureKernel(engine)
    with engine._write_db() as db:
        for index in range(MAX_CONTACTS_PER_SCOPE):
            _migration(db, engine, "c", f"exact-{index}", "river", "town", START)
        # Other-campaign volume and stale local history are outside this
        # campaign/time window and may not consume Town's contact budget.
        for index in range(3):
            _migration(db, engine, "other", f"other-{index}", "river", "town", START)
            _migration(db, engine, "c", f"stale-{index}", "river", "town", START - timedelta(days=8))
        adapter.prepare_boundary_db(db, "c", START)
        candidates = adapter.propose_db(db, "c", _scope("town"), START)
        assert len(candidates) == 1
        assert candidates[0]["arguments"]["contact_count"] == MAX_CONTACTS_PER_SCOPE
        plan = db.execute(
            "EXPLAIN QUERY PLAN " + CONTACT_QUERY,
            ("town", "c", (START - timedelta(days=7)).isoformat(), START.isoformat(), "town", "town",
             "town", "c", (START - timedelta(days=7)).isoformat(), START.isoformat(), "town", "town",
             MAX_CONTACTS_PER_SCOPE + 1),
        ).fetchall()
        plan_text = "\n".join(str(row[3]) for row in plan)
        assert "idx_events_culture_shipment_contact" in plan_text
        assert "idx_population_flows_culture_contact" in plan_text
        result = adapter.execute_db(db, "c", _scope("town"), candidates[0], revision=20, when=START, decision_key="exact-budget")
    assert result["status"] == "adopted"
    assert _cohort(engine, "other", "town-cohort")["state"]["public_affiliations"]["culture_affiliations"] == _distribution(1.0, 0.0)

    # One extra contact must not be silently truncated: the production
    # coordinator stores an explicit blocked receipt, advances both due scopes,
    # and leaves Town's aggregate unchanged.
    blocked_engine = _engine(tmp_path / "over")
    with blocked_engine._write_db() as db:
        for index in range(MAX_CONTACTS_PER_SCOPE + 1):
            _migration(db, blocked_engine, "c", f"over-{index}", "river", "town", START)
    _configure_culture_scope(blocked_engine, "town", "budget-town")
    _configure_culture_scope(blocked_engine, "quiet", "budget-quiet")
    before = _cohort(blocked_engine, "c", "town-cohort")
    advanced = blocked_engine.advance_world("c", 1440, "culture contact budget")
    assert advanced["simulation"]["civilization_executed"] == 0
    after = _cohort(blocked_engine, "c", "town-cohort")
    assert after == before
    with blocked_engine._db() as db:
        decisions = db.execute(
            """SELECT s.location_id,d.status,d.candidate_json,d.result_json,s.next_due_world_time
               FROM civilization_decisions d JOIN civilization_scopes s
                 ON s.campaign_id=d.campaign_id AND s.id=d.scope_id
               WHERE d.campaign_id='c' AND s.id IN ('budget-town','budget-quiet')
               ORDER BY s.id"""
        ).fetchall()
        due_rows = db.execute(
            "SELECT id,next_due_world_time FROM civilization_scopes WHERE campaign_id='c' AND id IN ('budget-town','budget-quiet')"
        ).fetchall()
    by_location = {row["location_id"]: row for row in decisions}
    assert by_location["town"]["status"] == "blocked"
    assert blocked_engine._loads(by_location["town"]["candidate_json"]) == {}
    assert blocked_engine._loads(by_location["town"]["result_json"])["reason"] == "CIVILIZATION_CONTACT_BUDGET_EXCEEDED"
    assert by_location["quiet"]["status"] == "noop"
    assert all(datetime.fromisoformat(row["next_due_world_time"]) > START + timedelta(days=1) for row in due_rows)
