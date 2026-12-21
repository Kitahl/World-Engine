from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from world_engine import WorldEngine
from world_engine.civilization import CivilizationKernel
from world_engine.civilization_development import CivilizationDevelopmentKernel
from world_engine.economy import EconomyKernel
from world_engine.politics import PoliticsKernel

UTC = timezone.utc
START = datetime(1492, 1, 1, tzinfo=UTC)


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "civilization-development.sqlite3")
    engine.ensure_campaign("c", "Development", START.isoformat())
    engine.upsert_location("c", "town", "Town")
    engine.upsert_location("c", "remote", "Remote")
    engine.upsert_faction("c", "council", "Council")
    engine.upsert_faction("c", "rival", "Rival")
    engine.save_item_def("c", "tools", "Tools", base_price=1)
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO recipes(
                   campaign_id,id,kind,inputs_json,output_item_id,output_qty,
                   skill,dc,hours,station_tag,metadata_json,updated_at)
               VALUES('c','toolmaking','craft','{}','tools',1,NULL,10,1,NULL,'{}',?)""",
            (now,),
        )
        db.execute(
            """INSERT INTO settlement_labor(
                   campaign_id,location_id,occupation,demand,supply,filled,
                   productivity,wage_index,state_json,updated_world_time,updated_at)
               VALUES('c','town','scholars',0,4,0,1,1,'{}',?,?)""",
            (START.isoformat(), now),
        )
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "council", "gp", 50)
        politics = PoliticsKernel(engine)
        revision = engine._next_revision(db, "c")
        politics.set_control_db(
            db,
            "c",
            "town",
            "council",
            reason="fixture authority",
            revision=revision,
            when=START,
        )
    EconomyKernel(engine).save_producer(
        "c",
        "workshop",
        "town",
        "location",
        "town",
        "toolmaking",
        batches_per_day=1,
    )
    return engine


def _program(
    *,
    program_id: str = "better-tools",
    foundational: bool = True,
    prerequisite_project_ids=(),
    prerequisite_adoption_ids=(),
    producer_ids=("workshop",),
) -> dict:
    return {
        "id": program_id,
        "foundational": foundational,
        "name": "Improved workshop methods",
        "project_kind": "research_program",
        "work_required": 4,
        "requirements": [
            {"resource_kind": "currency", "resource_key": "gp", "amount": 10},
            {
                "resource_kind": "labor",
                "resource_key": "scholars",
                "amount": 2,
            },
        ],
        "prerequisite_project_ids": list(prerequisite_project_ids),
        "prerequisite_adoption_ids": list(prerequisite_adoption_ids),
        "producer_ids": list(producer_ids),
        "rate_multiplier": 2,
        "maximum_batches_per_day": 3,
        "visibility": "public",
        "base_score": 5,
    }


def _scope(
    *, programs=None, allow_location=True, kinds=None, municipal_budget=None
) -> dict:
    policy = {
        "allowed_kinds": kinds or ["research.start", "research.adopt"],
        "allow_location_producers": allow_location,
        "programs": programs or [_program()],
    }
    if municipal_budget is not None:
        policy["municipal_budget"] = municipal_budget
    return {
        "id": "town-research",
        "domain": "research",
        "faction_id": "council",
        "location_id": "town",
        "policy": policy,
    }


def _start(engine: WorldEngine, scope: dict) -> dict:
    adapter = CivilizationDevelopmentKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, START)[0]
        return adapter.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=START,
            decision_key="start-research",
        )


def _progress(engine: WorldEngine) -> tuple[dict, dict]:
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        day_one = politics.step_db(
            db, "c", revision, START + timedelta(days=1)
        )
        day_two = politics.step_db(
            db, "c", revision, START + timedelta(days=2)
        )
    return day_one, day_two


def test_foundational_research_requires_real_funding_and_explicit_elapsed_labor(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationDevelopmentKernel(engine)
    scope = _scope()
    with engine._write_db() as db:
        db.execute(
            "UPDATE owner_balances SET amount=9 WHERE campaign_id='c' "
            "AND owner_kind='faction' AND owner_id='council' AND currency_key='gp'"
        )
        assert adapter.propose_db(db, "c", scope, START) == []
        assert db.execute("SELECT COUNT(*) FROM politics_projects").fetchone()[0] == 0
        db.execute(
            "UPDATE owner_balances SET amount=50 WHERE campaign_id='c' "
            "AND owner_kind='faction' AND owner_id='council' AND currency_key='gp'"
        )
    started = _start(engine, scope)
    assert started["status"] == "started"
    assert started["project"]["progress"] == 0
    with engine._db() as db:
        assert EconomyKernel(engine)._balance_db(
            db, "c", "faction", "council", "gp"
        ) == pytest.approx(40)
    day_one, day_two = _progress(engine)
    assert (day_one["projects_advanced"], day_one["projects_completed"]) == (1, 0)
    assert (day_two["projects_advanced"], day_two["projects_completed"]) == (1, 1)
    with engine._db() as db:
        project = db.execute(
            "SELECT status,progress FROM politics_projects WHERE campaign_id='c'"
        ).fetchone()
        commitments = db.execute(
            "SELECT resource_kind,status FROM politics_commitments "
            "WHERE campaign_id='c' ORDER BY resource_kind"
        ).fetchall()
    assert (project["status"], float(project["progress"])) == ("completed", 4)
    assert [(row["resource_kind"], row["status"]) for row in commitments] == [
        ("currency", "consumed"),
        ("labor", "released"),
    ]


def test_municipal_budget_funds_location_resources_through_normal_scheduler(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    civilization = CivilizationKernel(engine)
    scope = {
        **_scope(municipal_budget=True),
        "cadence_minutes": 1440,
        "enabled": True,
    }
    with engine._write_db() as db:
        economy = EconomyKernel(engine)
        economy._set_balance_db(db, "c", "faction", "council", "gp", 0)
        economy._set_balance_db(db, "c", "location", "town", "gp", 50)
        revision = engine._next_revision(db, "c")
        civilization.configure_scope_db(
            db, "c", scope, revision=revision, when=START
        )

    advanced = engine.advance_world(
        "c", 4 * 24 * 60, "municipal research and adoption"
    )
    assert advanced["simulation"]["civilization_executed"] == 2
    assert advanced["simulation"]["politics_projects_completed"] == 1
    with engine._db() as db:
        economy = EconomyKernel(engine)
        assert economy._balance_db(
            db, "c", "location", "town", "gp"
        ) == pytest.approx(40)
        assert economy._balance_db(
            db, "c", "faction", "council", "gp"
        ) == pytest.approx(0)
        requirement_owners = db.execute(
            "SELECT resource_kind,actor_kind,actor_id FROM politics_commitments "
            "WHERE campaign_id='c' ORDER BY resource_kind"
        ).fetchall()
        rate = db.execute(
            "SELECT batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id='workshop'"
        ).fetchone()[0]
        adoption_count = db.execute(
            "SELECT COUNT(*) FROM civilization_adoptions WHERE campaign_id='c'"
        ).fetchone()[0]
    assert [tuple(row) for row in requirement_owners] == [
        ("currency", "location", "town"),
        ("labor", "faction", "council"),
    ]
    assert float(rate) == pytest.approx(2)
    assert adoption_count == 1


def test_completed_local_research_adopts_once_and_changes_real_production_rate(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    scope = _scope()
    started = _start(engine, scope)
    _progress(engine)
    adapter = CivilizationDevelopmentKernel(engine)
    emitted: list[tuple] = []
    adoption_time = START + timedelta(days=2)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidates = adapter.propose_db(db, "c", scope, adoption_time)
        assert [item["kind"] for item in candidates] == ["research.adopt"]
        result = adapter.execute_db(
            db,
            "c",
            scope,
            candidates[0],
            revision=revision,
            when=adoption_time,
            decision_key="adopt-research",
            emit=lambda *args, **kwargs: emitted.append((args, kwargs)),
        )
        db.execute(
            "UPDATE economy_producers SET last_processed_world_time=?,work_credit=0 "
            "WHERE campaign_id='c' AND id='workshop'",
            (adoption_time.isoformat(),),
        )
        produced = EconomyKernel(engine)._producer_step_db(
            db,
            "c",
            revision,
            adoption_time + timedelta(days=1),
            None,
        )
        assert adapter.propose_db(db, "c", scope, adoption_time) == []
    assert result == {
        "status": "adopted",
        "kind": "research.adopt",
        "candidate_id": result["candidate_id"],
        "adoption_id": result["adoption_id"],
        "producer_count": 1,
    }
    assert result["adoption_id"].startswith("civadopt:")
    assert started["project"]["id"].startswith("civresearch:")
    assert produced == 2
    assert len(emitted) == 1
    assert emitted[0][0][2]["producer_count"] == 1
    assert "producer_ids" not in emitted[0][0][2]
    with engine._db() as db:
        rate = db.execute(
            "SELECT batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id='workshop'"
        ).fetchone()[0]
        output = db.execute(
            "SELECT qty FROM inventories WHERE campaign_id='c' "
            "AND owner_kind='location' AND owner_id='town' AND item_id='tools'"
        ).fetchone()[0]
        adoption = db.execute(
            "SELECT effect_kind,effect_json FROM civilization_adoptions "
            "WHERE campaign_id='c'"
        ).fetchone()
    assert float(rate) == pytest.approx(2)
    assert float(output) == pytest.approx(2)
    assert adoption["effect_kind"] == "economy.producer_rate_multiplier"


def test_location_owned_producer_requires_explicit_policy_and_effective_control(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationDevelopmentKernel(engine)
    with engine._db() as db:
        assert adapter.propose_db(
            db, "c", _scope(allow_location=False), START
        ) == []
    with engine._write_db() as db:
        db.execute(
            "UPDATE politics_territorial_control SET controller_faction_id='rival' "
            "WHERE campaign_id='c' AND location_id='town'"
        )
        assert adapter.propose_db(db, "c", _scope(), START) == []


def test_remote_cross_owner_and_partial_target_sets_do_not_receive_knowledge(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    EconomyKernel(engine).save_producer(
        "c",
        "remote-workshop",
        "remote",
        "location",
        "remote",
        "toolmaking",
    )
    EconomyKernel(engine).save_producer(
        "c",
        "rival-workshop",
        "town",
        "faction",
        "rival",
        "toolmaking",
    )
    adapter = CivilizationDevelopmentKernel(engine)
    for producer_ids in (
        ("remote-workshop",),
        ("rival-workshop",),
        ("workshop", "remote-workshop"),
        ("workshop", "missing"),
    ):
        with engine._db() as db:
            assert adapter.propose_db(
                db,
                "c",
                _scope(programs=[_program(producer_ids=producer_ids)]),
                START,
            ) == []


def test_advanced_program_needs_actual_local_completed_or_adopted_prerequisite(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    adapter = CivilizationDevelopmentKernel(engine)
    advanced = _program(
        program_id="advanced",
        foundational=False,
        prerequisite_project_ids=("remote-study",),
    )
    scope = _scope(programs=[advanced])
    with engine._write_db() as db:
        now = engine._now()
        db.execute(
            """INSERT INTO politics_projects(
                   campaign_id,id,owner_faction_id,location_id,project_kind,name,
                   status,progress,work_required,requirements_json,
                   started_world_time,completed_world_time,last_step_world_time,
                   revision,metadata_json,updated_at)
               VALUES('c','remote-study','council','remote','study','Remote study',
                   'completed',1,1,'[]',?,?,?,?, '{}',?)""",
            (
                START.isoformat(),
                START.isoformat(),
                START.isoformat(),
                1,
                now,
            ),
        )
        assert adapter.propose_db(db, "c", scope, START) == []
        db.execute(
            "UPDATE politics_projects SET location_id='town' "
            "WHERE campaign_id='c' AND id='remote-study'"
        )
        candidates = adapter.propose_db(db, "c", scope, START)
    assert [item["kind"] for item in candidates] == ["research.start"]
    assert candidates[0]["evidence"] == [
        {"kind": "politics.completed_project", "id": "remote-study"},
        {"kind": "economy.local_producer", "id": "workshop"},
    ]


def test_tampered_adoption_and_stale_rate_fail_without_partial_effect(tmp_path) -> None:
    engine = _engine(tmp_path)
    scope = _scope()
    _start(engine, scope)
    _progress(engine)
    adapter = CivilizationDevelopmentKernel(engine)
    when = START + timedelta(days=2)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, when)[0]
        forged = {
            **candidate,
            "arguments": {
                **candidate["arguments"],
                "producer_targets": [
                    {
                        **candidate["arguments"]["producer_targets"][0],
                        "new_rate": 99,
                    }
                ],
            },
        }
        with pytest.raises(ValueError, match="changed after proposal"):
            adapter.execute_db(
                db,
                "c",
                scope,
                forged,
                revision=revision,
                when=when,
                decision_key="forged-adoption",
            )
        db.execute(
            "UPDATE economy_producers SET batches_per_day=1.5 "
            "WHERE campaign_id='c' AND id='workshop'"
        )
        with pytest.raises(ValueError, match="changed after proposal"):
            adapter.execute_db(
                db,
                "c",
                scope,
                candidate,
                revision=revision,
                when=when,
                decision_key="stale-adoption",
            )
        assert db.execute("SELECT COUNT(*) FROM civilization_adoptions").fetchone()[0] == 0
        rate = db.execute(
            "SELECT batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id='workshop'"
        ).fetchone()[0]
    assert float(rate) == pytest.approx(1.5)


def test_economy_owner_helper_rejects_cross_owner_and_stale_baseline(tmp_path) -> None:
    engine = _engine(tmp_path)
    economy = EconomyKernel(engine)
    with engine._write_db() as db:
        with pytest.raises(PermissionError, match="identity changed"):
            economy._apply_civilization_producer_rate_db(
                db,
                "c",
                "workshop",
                expected_location_id="town",
                expected_owner_kind="faction",
                expected_owner_id="council",
                expected_rate=1,
                new_rate=2,
            )
        with pytest.raises(ValueError, match="rate changed"):
            economy._apply_civilization_producer_rate_db(
                db,
                "c",
                "workshop",
                expected_location_id="town",
                expected_owner_kind="location",
                expected_owner_id="town",
                expected_rate=2,
                new_rate=3,
            )
        rate = db.execute(
            "SELECT batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id='workshop'"
        ).fetchone()[0]
    assert float(rate) == pytest.approx(1)


def test_outer_rollback_removes_adoption_and_rate_change(tmp_path) -> None:
    engine = _engine(tmp_path)
    scope = _scope()
    _start(engine, scope)
    _progress(engine)
    adapter = CivilizationDevelopmentKernel(engine)
    when = START + timedelta(days=2)
    with (
        pytest.raises(RuntimeError, match="rollback probe"),
        engine._write_db() as db,
    ):
        revision = engine._next_revision(db, "c")
        candidate = adapter.propose_db(db, "c", scope, when)[0]
        adapter.execute_db(
            db,
            "c",
            scope,
            candidate,
            revision=revision,
            when=when,
            decision_key="rolled-back-adoption",
        )
        raise RuntimeError("rollback probe")
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM civilization_adoptions").fetchone()[0] == 0
        rate = db.execute(
            "SELECT batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id='workshop'"
        ).fetchone()[0]
    assert float(rate) == pytest.approx(1)


def test_coordinator_receipts_drive_start_completion_and_once_only_adoption(
    tmp_path,
) -> None:
    engine = _engine(tmp_path)
    scope = {**_scope(), "cadence_minutes": 1440, "enabled": True}
    civilization = CivilizationKernel(engine)
    politics = PoliticsKernel(engine)
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        configured = civilization.configure_scope_db(
            db, "c", scope, revision=revision, when=START
        )
    first_due = datetime.fromisoformat(configured["next_due_world_time"])

    def civilization_step(when: datetime) -> dict:
        with engine._write_db() as db:
            revision = engine._next_revision(db, "c")
            return civilization.step_db(db, "c", revision, when)

    assert civilization_step(first_due)["executed"] == 1
    # A recovered scheduler replay of the same logical boundary must use the
    # coordinator receipt rather than creating the deterministic project twice.
    with engine._write_db() as db:
        db.execute(
            "UPDATE civilization_scopes SET next_due_world_time=? "
            "WHERE campaign_id='c' AND id='town-research'",
            (first_due.isoformat(),),
        )
    assert civilization_step(first_due)["replayed"] == 1
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM politics_projects").fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM politics_action_receipts "
            "WHERE operation IN ('create_project','start_project')"
        ).fetchone()[0] == 2
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.step_db(db, "c", revision, first_due)
    assert civilization_step(first_due + timedelta(days=1))["noop"] == 1
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        politics.step_db(db, "c", revision, first_due + timedelta(days=1))
    assert civilization_step(first_due + timedelta(days=2))["noop"] == 1
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        completed = politics.step_db(
            db, "c", revision, first_due + timedelta(days=2)
        )
    assert completed["projects_completed"] == 1
    assert civilization_step(first_due + timedelta(days=3))["executed"] == 1
    assert civilization_step(first_due + timedelta(days=4))["noop"] == 1
    with engine._db() as db:
        decisions = db.execute(
            "SELECT status FROM civilization_decisions WHERE campaign_id='c' "
            "ORDER BY world_time"
        ).fetchall()
        adoptions = db.execute(
            "SELECT COUNT(*) FROM civilization_adoptions WHERE campaign_id='c'"
        ).fetchone()[0]
        rate = db.execute(
            "SELECT batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id='workshop'"
        ).fetchone()[0]
    assert [row["status"] for row in decisions] == [
        "executed",
        "noop",
        "noop",
        "executed",
        "noop",
    ]
    assert adoptions == 1
    assert float(rate) == pytest.approx(2)


def test_adoption_helper_failure_rolls_back_then_coordinator_uses_next_candidate(
    tmp_path, monkeypatch
) -> None:
    engine = _engine(tmp_path)
    economy = EconomyKernel(engine)
    economy.save_producer(
        "c",
        "second-workshop",
        "town",
        "location",
        "town",
        "toolmaking",
        batches_per_day=1,
    )
    first = _program(program_id="first", producer_ids=("workshop",))
    first["base_score"] = 10
    second = _program(program_id="second", producer_ids=("second-workshop",))
    second["base_score"] = 5
    scope = _scope(programs=[first, second])
    adapter = CivilizationDevelopmentKernel(engine)
    with engine._write_db() as db:
        now = engine._now()
        for program in (first, second):
            project_id = adapter._project_id(
                "c", "town-research", program["id"]
            )
            metadata = engine._dumps(
                {
                    "civilization_research": {
                        "scope_id": "town-research",
                        "program_id": program["id"],
                    }
                }
            )
            db.execute(
                """INSERT INTO politics_projects(
                       campaign_id,id,owner_faction_id,location_id,project_kind,name,
                       status,progress,work_required,requirements_json,
                       started_world_time,completed_world_time,last_step_world_time,
                       revision,metadata_json,updated_at)
                   VALUES('c',?,'council','town','research_program',?,
                          'completed',4,4,'[]',?,?,?,?,?,?)""",
                (
                    project_id,
                    program["name"],
                    START.isoformat(),
                    START.isoformat(),
                    START.isoformat(),
                    1,
                    metadata,
                    now,
                ),
            )
        revision = engine._next_revision(db, "c")
        configured = CivilizationKernel(engine).configure_scope_db(
            db,
            "c",
            {**scope, "cadence_minutes": 1440, "enabled": True},
            revision=revision,
            when=START,
        )
    due = datetime.fromisoformat(configured["next_due_world_time"])
    original = EconomyKernel._apply_civilization_producer_rate_db

    def reject_first(self, db, campaign_id, producer_id, **kwargs):
        if producer_id == "workshop":
            raise ValueError("review probe rejects first producer")
        return original(self, db, campaign_id, producer_id, **kwargs)

    monkeypatch.setattr(
        EconomyKernel, "_apply_civilization_producer_rate_db", reject_first
    )
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        tally = CivilizationKernel(engine).step_db(db, "c", revision, due)
    assert tally["elected"] == 2
    assert tally["executed"] == 1
    with engine._db() as db:
        rates = db.execute(
            "SELECT id,batches_per_day FROM economy_producers "
            "WHERE campaign_id='c' AND id IN ('workshop','second-workshop') ORDER BY id"
        ).fetchall()
        adoption = db.execute(
            "SELECT program_id FROM civilization_adoptions WHERE campaign_id='c'"
        ).fetchone()
        result = engine._loads(
            db.execute(
                "SELECT result_json FROM civilization_decisions WHERE campaign_id='c'"
            ).fetchone()[0]
        )
    assert [(row["id"], float(row["batches_per_day"])) for row in rates] == [
        ("second-workshop", 2),
        ("workshop", 1),
    ]
    assert adoption["program_id"] == "second"
    assert result["rejected_candidates"][0]["kind"] == "research.adopt"
