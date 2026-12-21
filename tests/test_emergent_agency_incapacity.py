from __future__ import annotations

import json
from pathlib import Path

from world_engine.agency import AgencyKernel
from world_engine.engine import WorldEngine
from world_engine.mechanisms import MechanismKernel


START = "2020-01-01T00:00:00+00:00"


def _build_world(path: Path) -> tuple[WorldEngine, AgencyKernel, MechanismKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Agency incapacity", START)
    engine.set_simulation_seed("c", 553)
    engine.upsert_location("c", "square", "Town Square", region="town")
    engine.upsert_npc("c", "ada", "Ada", location="square", hp=5, max_hp=5)
    engine.upsert_npc("c", "ben", "Ben", location="square", hp=5, max_hp=5)
    return engine, AgencyKernel(engine), MechanismKernel(engine)


def _save_action(
    engine: WorldEngine,
    agency: AgencyKernel,
    mechanisms: MechanismKernel,
    *,
    actor_id: str,
    actor_kind: str = "npc",
) -> str:
    item_id = f"token-{actor_id}"
    state_key = f"done-{actor_id}"
    operator_id = f"finish.{actor_id}"
    affordance_id = f"finish-{actor_id}"
    engine.save_item_def("c", item_id, f"Token for {actor_id}")
    engine.set_inventory_item("c", actor_kind, actor_id, item_id, 1)
    mechanisms.save_operator(
        "c",
        {
            "id": operator_id,
            "bindings": {"actor": {"required": True, "kinds": [actor_kind]}},
            "effects": [
                {
                    "op": "inventory.adjust",
                    "binding": "actor",
                    "item_id": item_id,
                    "delta": 1,
                },
                {
                    "op": "world_state.set",
                    "key": state_key,
                    "value": True,
                    "reason": "incapacity regression",
                },
            ],
            "planning_effects": {state_key: True},
        },
    )
    agency.save_affordance(
        "c",
        affordance_id,
        operator_id,
        source_kind="location",
        source_id="square",
        location_id="square",
        actor_kinds=[actor_kind],
        bindings={"actor": {"kind": actor_kind, "id": actor_id}},
    )
    agency.save_goal(
        "c",
        f"goal-{actor_id}",
        actor_kind,
        actor_id,
        {state_key: True},
    )
    return agency.create_plan("c", f"goal-{actor_id}")["id"]


def _save_two_step_action(
    engine: WorldEngine,
    agency: AgencyKernel,
    mechanisms: MechanismKernel,
    actor_id: str,
) -> str:
    engine.save_item_def("c", f"token-{actor_id}", f"Token for {actor_id}")
    engine.set_inventory_item("c", "npc", actor_id, f"token-{actor_id}", 1)
    for phase, planning_preconditions, planning_effects in (
        ("prepare", {}, {f"ready-{actor_id}": True}),
        (
            "finish",
            {f"ready-{actor_id}": True},
            {f"done-{actor_id}": True},
        ),
    ):
        state_key = next(iter(planning_effects))
        operator_id = f"{phase}.{actor_id}"
        mechanisms.save_operator(
            "c",
            {
                "id": operator_id,
                "bindings": {"actor": {"required": True, "kinds": ["npc"]}},
                "effects": [
                    {
                        "op": "inventory.adjust",
                        "binding": "actor",
                        "item_id": f"token-{actor_id}",
                        "delta": 1,
                    },
                    {
                        "op": "world_state.set",
                        "key": state_key,
                        "value": True,
                        "reason": "mid-plan incapacity regression",
                    },
                ],
                "planning_preconditions": planning_preconditions,
                "planning_effects": planning_effects,
            },
        )
        agency.save_affordance(
            "c",
            f"{phase}-{actor_id}",
            operator_id,
            source_kind="location",
            source_id="square",
            location_id="square",
            actor_kinds=["npc"],
            bindings={"actor": {"kind": "npc", "id": actor_id}},
        )
    agency.save_goal(
        "c",
        f"goal-{actor_id}",
        "npc",
        actor_id,
        {f"done-{actor_id}": True},
    )
    return agency.create_plan("c", f"goal-{actor_id}")["id"]


def _plan_state(engine: WorldEngine, plan_id: str) -> tuple[str, int, str, int]:
    with engine._db() as db:
        plan = db.execute(
            "SELECT status,current_step FROM agency_plans WHERE campaign_id='c' AND id=?",
            (plan_id,),
        ).fetchone()
        step = db.execute(
            """SELECT status,attempts FROM agency_plan_steps
               WHERE campaign_id='c' AND plan_id=? AND step_index=0""",
            (plan_id,),
        ).fetchone()
    return plan["status"], int(plan["current_step"]), step["status"], int(step["attempts"])


def _effect_state(engine: WorldEngine, actor_kind: str, actor_id: str) -> tuple[int, object, int]:
    item_id = f"token-{actor_id}"
    state_key = f"done-{actor_id}"
    with engine._db() as db:
        inventory = db.execute(
            """SELECT qty FROM inventories
               WHERE campaign_id='c' AND owner_kind=? AND owner_id=? AND item_id=?""",
            (actor_kind, actor_id, item_id),
        ).fetchone()
        world_state = db.execute(
            """SELECT value_json FROM world_state
               WHERE campaign_id='c' AND scope_type='world' AND scope_id='global'
                 AND state_key=?""",
            (state_key,),
        ).fetchone()
        receipts = int(
            db.execute(
                """SELECT COUNT(*) FROM mechanism_execution_receipts
                   WHERE campaign_id='c' AND operator_id IN (?,?)""",
                (f"prepare.{actor_id}", f"finish.{actor_id}"),
            ).fetchone()[0]
        )
    value = None if world_state is None else json.loads(world_state["value_json"])
    return int(inventory["qty"]), value, receipts


def test_active_zero_hp_npc_plan_waits_without_effects_then_resumes(
    tmp_path: Path,
) -> None:
    engine, agency, mechanisms = _build_world(tmp_path / "incapacitated.sqlite3")
    ada_plan = _save_action(
        engine, agency, mechanisms, actor_id="ada"
    )
    ben_plan = _save_action(
        engine, agency, mechanisms, actor_id="ben"
    )
    engine.upsert_npc("c", "ada", "Ada", location="square", hp=0, max_hp=5)

    engine.advance_world("c", 24 * 60, "incapacitated boundary")

    assert _plan_state(engine, ada_plan) == ("active", 0, "pending", 0)
    assert _effect_state(engine, "npc", "ada") == (1, None, 0)
    assert _plan_state(engine, ben_plan) == ("completed", 1, "completed", 1)
    assert _effect_state(engine, "npc", "ben") == (2, True, 1)
    with engine._write_db() as db:
        boundary = db.execute(
            "SELECT world_time FROM campaigns WHERE id='c'"
        ).fetchone()["world_time"]
        revision = int(
            db.execute("SELECT revision FROM campaigns WHERE id='c'").fetchone()[0]
        )
        emitted: list[tuple] = []
        replay = agency.step_db(
            db,
            "c",
            revision,
            boundary,
            lambda *args, **_kwargs: emitted.append(args),
        )
    assert replay["plan_steps"] == 0
    assert emitted == []
    assert _plan_state(engine, ada_plan) == ("active", 0, "pending", 0)

    engine.upsert_npc("c", "ada", "Ada", location="square", hp=5, max_hp=5)
    engine.advance_world("c", 24 * 60, "recovered boundary")

    assert _plan_state(engine, ada_plan) == ("completed", 1, "completed", 1)
    assert _effect_state(engine, "npc", "ada") == (2, True, 1)


def test_zero_hp_character_explicit_plan_remains_executable(tmp_path: Path) -> None:
    engine, agency, mechanisms = _build_world(tmp_path / "character.sqlite3")
    engine.upsert_character(
        "c", "hero", "Player", location="square", hp=5, max_hp=5
    )
    plan_id = _save_action(
        engine, agency, mechanisms, actor_id="hero", actor_kind="character"
    )
    engine.upsert_character(
        "c", "hero", "Player", location="square", hp=0, max_hp=5
    )

    engine.advance_world("c", 24 * 60, "explicit character plan")

    assert _plan_state(engine, plan_id) == ("completed", 1, "completed", 1)
    assert _effect_state(engine, "character", "hero") == (2, True, 1)


def test_mid_plan_incapacity_survives_reopen_and_repeated_boundaries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "mid-plan.sqlite3"
    engine, agency, mechanisms = _build_world(path)
    plan_id = _save_two_step_action(engine, agency, mechanisms, "ada")

    first = engine.advance_world("c", 24 * 60, "first plan step")
    assert first["world_time"] == "2020-01-02T00:00:00+00:00"
    assert first["simulation"]["agency_plan_steps"] == 1
    assert _plan_state(engine, plan_id) == ("active", 1, "completed", 1)
    assert _effect_state(engine, "npc", "ada") == (2, None, 1)

    engine.upsert_npc("c", "ada", "Ada", location="square", hp=0, max_hp=5)
    engine = WorldEngine(path)
    second = engine.advance_world("c", 24 * 60, "incapacitated day one")
    third = engine.advance_world("c", 24 * 60, "incapacitated day two")

    assert second["world_time"] == "2020-01-03T00:00:00+00:00"
    assert third["world_time"] == "2020-01-04T00:00:00+00:00"
    assert second["simulation"]["agency_plan_steps"] == 0
    assert third["simulation"]["agency_plan_steps"] == 0
    with engine._db() as db:
        plan = db.execute(
            """SELECT id,status,current_step,replan_count FROM agency_plans
               WHERE campaign_id='c' AND goal_id='goal-ada'"""
        ).fetchall()
        steps = db.execute(
            """SELECT step_index,status,attempts FROM agency_plan_steps
               WHERE campaign_id='c' AND plan_id=? ORDER BY step_index""",
            (plan_id,),
        ).fetchall()
    assert [tuple(row) for row in plan] == [(plan_id, "active", 1, 0)]
    assert [tuple(row) for row in steps] == [
        (0, "completed", 1),
        (1, "pending", 0),
    ]
    assert _effect_state(engine, "npc", "ada") == (2, None, 1)

    engine.upsert_npc("c", "ada", "Ada", location="square", hp=5, max_hp=5)
    recovered = engine.advance_world("c", 24 * 60, "recovered residual step")

    assert recovered["world_time"] == "2020-01-05T00:00:00+00:00"
    assert recovered["simulation"]["agency_plan_steps"] == 1
    with engine._db() as db:
        steps = db.execute(
            """SELECT step_index,status,attempts FROM agency_plan_steps
               WHERE campaign_id='c' AND plan_id=? ORDER BY step_index""",
            (plan_id,),
        ).fetchall()
    assert [tuple(row) for row in steps] == [
        (0, "completed", 1),
        (1, "completed", 1),
    ]
    assert _effect_state(engine, "npc", "ada") == (3, True, 2)


def test_dead_npc_active_plan_keeps_existing_failure_contract(tmp_path: Path) -> None:
    engine, agency, mechanisms = _build_world(tmp_path / "dead.sqlite3")
    plan_id = _save_action(engine, agency, mechanisms, actor_id="ada")
    with engine._write_db() as db:
        db.execute(
            "UPDATE npcs SET status='dead' WHERE campaign_id='c' AND id='ada'"
        )

    engine.advance_world("c", 24 * 60, "dead plan boundary")

    assert _plan_state(engine, plan_id) == ("failed", 0, "failed", 1)
    assert _effect_state(engine, "npc", "ada") == (1, None, 0)
