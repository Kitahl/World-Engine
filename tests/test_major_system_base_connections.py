"""Focused disposable-DB regressions for the major-system connection seams.

These tests intentionally cover the shared connection, not the full feature
surface of environment simulation, quests, combat, or justice.
"""
from __future__ import annotations

from pathlib import Path

from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.quests import MAX_EVENTS_PER_STEP, QuestRuntimeKernel
from world_engine.rules import RulesKernel


def _environment_activation_world(path: Path, *, initially_active: bool = False) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Dynamic environment", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "yard", "Yard")
    if initially_active:
        engine.environment_dispatch(
            "apply_effect",
            "c",
            {
                "effect_type": "smoke",
                "target": {"type": "location", "id": "yard"},
                "intensity": 0.2,
                "amount": 1.0,
            },
        )
    engine.save_simulation_rule(
        "c",
        "hourly_ignition",
        "chance",
        cadence="hour",
        params={
            "p": 1.0,
            "event_type": "ignition",
            "summary": "A fire starts.",
        },
    )
    engine.save_simulation_reaction(
        "c",
        "ignite_yard",
        "ignition",
        [
            {
                "type": "environment_effect",
                "effect_type": "fire",
                "target": {"type": "location", "id": "yard"},
                "intensity": 0.8,
                "amount": 2.0,
            }
        ],
    )
    return engine


def test_mid_advance_environment_activation_starts_at_next_canonical_hour(tmp_path: Path) -> None:
    engine = _environment_activation_world(tmp_path / "dynamic.sqlite3")

    result = engine.advance_world("c", 120, "two-hour activation window")["simulation"]

    assert result["environment_dynamic_activations"] == 1
    assert result["environment_dynamic_boundaries"] == 1
    assert result["environment_effects"] >= 1
    with engine._db() as db:
        fire = db.execute(
            """SELECT last_world_time FROM environment_effects
               WHERE campaign_id='c' AND effect_type='fire' AND target_key='location:yard'"""
        ).fetchone()
    assert fire is not None
    assert fire["last_world_time"] == "1492-01-01T02:00:00+00:00"


def test_environment_activation_at_horizon_is_deferred_and_static_schedule_is_not_duplicated(
    tmp_path: Path,
) -> None:
    deferred = _environment_activation_world(tmp_path / "deferred.sqlite3")
    first = deferred.advance_world("c", 60, "effect appears at request horizon")["simulation"]
    assert first["environment_dynamic_boundaries"] == 0
    assert first["environment_effects"] == 0
    second = deferred.advance_world("c", 60, "next canonical boundary")["simulation"]
    assert second["environment_effects"] >= 1

    static = _environment_activation_world(
        tmp_path / "static.sqlite3", initially_active=True
    )
    static_result = static.advance_world("c", 120, "already scheduled")["simulation"]
    assert static_result["environment_dynamic_activations"] == 0
    assert static_result["environment_dynamic_boundaries"] == 0


def test_first_quest_created_by_owner_mid_advance_runs_next_daily_tick_once(
    tmp_path: Path, monkeypatch
) -> None:
    def build(path: Path) -> WorldEngine:
        engine = WorldEngine(path)
        engine.ensure_campaign("c", "Dynamic quest", "2020-01-01T00:00:00+00:00")
        engine.upsert_location("c", "town", "Town")
        engine.upsert_character("c", "hero", "Hero", location="town")
        engine.upsert_npc("c", "clerk", "Clerk", location="town")
        AgencyKernel(engine).set_personality_value("c", "npc", "clerk", "duty", 1)
        return engine

    def owner_step(self, db, campaign_id, revision, when, *, emit=None):
        if not db.execute(
            "SELECT 1 FROM quests WHERE campaign_id=? AND id='owner-created'",
            (campaign_id,),
        ).fetchone():
            QuestRuntimeKernel(self.e).bind_template_db(
                db,
                campaign_id,
                {
                    "template_id": "owner-created",
                    "visibility": "private",
                    "bindings": {},
                    "quest": {
                        "id": "owner-created",
                        "title": "Owner-created quest",
                        "owner_id": "hero",
                        "region": "town",
                        "objectives": ["Reach the next daily boundary"],
                    },
                    "nodes": [
                        {
                            "id": "wait",
                            "status": "active",
                            "deadline_world_time": "2020-01-03T00:00:00+00:00",
                        }
                    ],
                    "edges": [],
                },
                {},
                revision=revision,
                when=when,
                emit=emit,
            )
        return {}

    quest_ticks: dict[str, list[str]] = {}
    original_quest_step = QuestRuntimeKernel.step_db

    def observe_quest_step(self, db, campaign_id, revision, when, emit):
        quest_ticks.setdefault(str(self.e.db_path), []).append(when.isoformat())
        return original_quest_step(self, db, campaign_id, revision, when, emit)

    monkeypatch.setattr(AgencyKernel, "step_db", owner_step)
    monkeypatch.setattr(QuestRuntimeKernel, "step_db", observe_quest_step)
    whole = build(tmp_path / "whole-quest.sqlite3")
    chunked = build(tmp_path / "chunked-quest.sqlite3")

    whole_result = whole.advance_world("c", 2 * 1440, "one-shot owner quest")
    first_chunk = chunked.advance_world("c", 1440, "owner creates quest at horizon")
    second_chunk = chunked.advance_world("c", 1440, "static next quest tick")

    assert whole_result["simulation"]["domain_dynamic_activations"] == 1
    assert whole_result["simulation"]["domain_dynamic_boundaries"] == 1
    assert first_chunk["simulation"]["domain_dynamic_boundaries"] == 0
    assert second_chunk["simulation"]["domain_dynamic_boundaries"] == 0
    assert quest_ticks[str(whole.db_path)] == ["2020-01-03T00:00:00+00:00"]
    assert quest_ticks[str(chunked.db_path)] == ["2020-01-03T00:00:00+00:00"]
    with whole._db() as db:
        whole_status = db.execute(
            "SELECT status FROM quests WHERE campaign_id='c' AND id='owner-created'"
        ).fetchone()["status"]
    with chunked._db() as db:
        chunked_status = db.execute(
            "SELECT status FROM quests WHERE campaign_id='c' AND id='owner-created'"
        ).fetchone()["status"]
    assert whole_status == chunked_status == "failed"


def _quest_world(path: Path, *, deadline: str) -> tuple[WorldEngine, QuestRuntimeKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Sparse quest", "1492-01-01T08:00:00+00:00")
    engine.upsert_location("c", "village", "Village")
    engine.upsert_character("c", "hero", "Hero", location="village")
    kernel = QuestRuntimeKernel(engine)
    kernel.bind_template(
        "c",
        {
            "template_id": "sparse",
            "visibility": "private",
            "bindings": {"owner": {"kind": "character"}},
            "quest": {
                "id": "sparse",
                "title": "Sparse ordering",
                "owner_id": "$owner.id",
                "region": "village",
                "objectives": ["Finish in time"],
            },
            "nodes": [
                {
                    "id": "objective",
                    "status": "active",
                    "success": {"event": {"event_type": "objective_done"}},
                    "deadline_world_time": deadline,
                    "state": {"terminal": True},
                }
            ],
            "edges": [],
        },
        {"owner": "character:hero"},
        dry_run=False,
    )
    return engine, kernel


def _insert_event(engine: WorldEngine, event_type: str, world_time: str) -> int:
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        return engine._insert_event(
            db,
            "c",
            revision,
            event_type,
            event_type,
            region="village",
            world_time_override=world_time,
        )


def _quest_status(engine: WorldEngine) -> str:
    with engine._db() as db:
        return str(
            db.execute(
                "SELECT status FROM quests WHERE campaign_id='c' AND id='sparse'"
            ).fetchone()["status"]
        )


def test_sparse_quest_consumption_does_not_let_future_lower_id_hide_due_success(
    tmp_path: Path,
) -> None:
    engine, kernel = _quest_world(
        tmp_path / "future-gap.sqlite3", deadline="1492-01-02T08:00:00+00:00"
    )
    future_id = _insert_event(engine, "future_noise", "1492-01-03T08:00:00+00:00")
    due_id = _insert_event(engine, "objective_done", "1492-01-02T08:00:00+00:00")
    assert future_id < due_id

    result = kernel.step_if_active(
        "c", when="1492-01-02T08:00:00+00:00", max_batches=4
    )

    assert _quest_status(engine) == "completed"
    assert result["processed_events"] >= 1
    assert not any(receipt["transition_kind"] == "deadline" for receipt in result["receipts"])
    with engine._db() as db:
        cursor = int(
            db.execute(
                "SELECT last_event_id FROM quest_event_cursors WHERE campaign_id='c'"
            ).fetchone()["last_event_id"]
        )
        consumed = db.execute(
            """SELECT 1 FROM quest_event_consumptions
               WHERE campaign_id='c' AND event_id=?""",
            (due_id,),
        ).fetchone()
    assert cursor < future_id
    assert consumed is not None


def test_quest_deadline_waits_for_bounded_due_backlog(tmp_path: Path) -> None:
    deadline = "1492-01-02T08:00:00+00:00"
    engine, kernel = _quest_world(tmp_path / "bounded.sqlite3", deadline=deadline)
    for _ in range(MAX_EVENTS_PER_STEP):
        _insert_event(engine, "unrelated", deadline)
    _insert_event(engine, "objective_done", deadline)

    first = kernel.step_if_active("c", when=deadline, max_batches=1)

    assert first["processed_events"] == MAX_EVENTS_PER_STEP
    assert first["more_events"] is True
    assert first["boundary_deferred"] is True
    assert _quest_status(engine) == "active"

    second = kernel.step_if_active("c", when=deadline, max_batches=4)

    assert _quest_status(engine) == "completed"
    assert not any(receipt["transition_kind"] == "deadline" for receipt in second["receipts"])
    assert second["more_events"] is False
    assert second["boundary_deferred"] is False


JUSTICE_POLICY = {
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


def _violence_policy(*, excluded: bool = False) -> dict[str, object]:
    return {
        "enabled": True,
        "protect_all_npcs": True,
        "protected_npc_ids": [],
        "protected_faction_ids": [],
        "excluded_npc_ids": ["local"] if excluded else [],
        "excluded_faction_ids": [],
        "assault_severity": 2.0,
        "homicide_severity": 5.0,
        "evidence_confidence": 0.9,
    }


def _combat_world(path: Path) -> tuple[WorldEngine, RulesKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Combat allegation", "1492-01-01T08:00:00+00:00")
    engine.set_simulation_seed("c", 8128)
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "watch", "Watch")
    engine.upsert_character(
        "c", "hero", "Hero", location="town", hp=20, max_hp=20,
        abilities={"str": 3}, proficiency_bonus=2,
    )
    engine.upsert_npc("c", "local", "Local", location="town", hp=20, max_hp=20)
    engine.politics_dispatch(
        "set_jurisdiction",
        "c",
        {
            "principal_kind": "system",
            "principal_id": "test",
            "request_key": "jurisdiction",
            "location_id": "town",
            "authority_faction_id": "watch",
            "law_profile": {},
            "enforcement_capacity": 1,
        },
    )
    rules = RulesKernel(engine)
    rules.define_object("c", "blade", "Blade", "other")
    rules.define_activity(
        "c",
        "strike",
        "Strike",
        "attack",
        object_id="blade",
        attack={"ability": "str", "proficient": True, "bonus": 30},
        damage=[{"formula": "1", "type": "force"}],
        targeting={"mode": "single"},
    )
    rules.grant_object("c", "character", "hero", "blade", source="test")
    return engine, rules


def _public_strike(rules: RulesKernel) -> dict:
    return rules.dispatch(
        "resolve_activity",
        "c",
        {
            "activity_id": "strike",
            "actor_kind": "character",
            "actor_id": "hero",
            "targets": [{"kind": "npc", "id": "local"}],
        },
        public_actor_kind="character",
        public_actor_id="hero",
    )


def test_public_damage_is_legally_neutral_without_explicit_violence_policy(
    tmp_path: Path,
) -> None:
    engine, rules = _combat_world(tmp_path / "neutral.sqlite3")

    damage = _public_strike(rules)["results"][0]["damage"]

    assert damage["new_hp"] == 19
    assert "justice_allegation" not in damage
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM crimes WHERE campaign_id='c'").fetchone()[0] == 0


def test_opted_in_protected_victim_damage_creates_one_allegation_and_case(
    tmp_path: Path,
) -> None:
    engine, rules = _combat_world(tmp_path / "reported.sqlite3")
    engine.justice_dispatch(
        "configure_jurisdiction_policy",
        "c",
        {
            "principal_kind": "system",
            "principal_id": "test",
            "request_key": "case-policy",
            "location_id": "town",
            "policy": JUSTICE_POLICY,
        },
    )
    engine.justice_dispatch(
        "configure_violence_reporting_policy",
        "c",
        {
            "principal_kind": "system",
            "principal_id": "test",
            "request_key": "violence-policy",
            "location_id": "town",
            "policy": _violence_policy(),
        },
    )

    damage = _public_strike(rules)["results"][0]["damage"]

    allegation = damage["justice_allegation"]
    assert allegation["offense"] == "assault"
    assert allegation["fatal"] is False
    assert allegation["idempotent_replay"] is False
    with engine._db() as db:
        crime = db.execute(
            """SELECT id,status,witnesses_json,metadata_json FROM crimes
               WHERE campaign_id='c'"""
        ).fetchone()
        cases = int(
            db.execute(
                "SELECT COUNT(*) FROM justice_cases WHERE campaign_id='c' AND source_crime_id=?",
                (allegation["crime_id"],),
            ).fetchone()[0]
        )
    assert crime["id"] == allegation["crime_id"]
    assert crime["status"] == "open"
    assert engine._loads(crime["witnesses_json"]) == ["local"]
    assert engine._loads(crime["metadata_json"])["contract"] == "justice.combat-violence.v1"
    assert cases == 1


def test_violence_policy_exclusion_wins_over_protect_all(tmp_path: Path) -> None:
    engine, rules = _combat_world(tmp_path / "excluded.sqlite3")
    engine.justice_dispatch(
        "configure_violence_reporting_policy",
        "c",
        {
            "principal_kind": "system",
            "principal_id": "test",
            "request_key": "violence-policy",
            "location_id": "town",
            "policy": _violence_policy(excluded=True),
        },
    )

    damage = _public_strike(rules)["results"][0]["damage"]

    assert damage["new_hp"] == 19
    assert "justice_allegation" not in damage
    with engine._db() as db:
        assert db.execute("SELECT COUNT(*) FROM crimes WHERE campaign_id='c'").fetchone()[0] == 0
