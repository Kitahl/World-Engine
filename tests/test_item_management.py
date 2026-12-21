from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from world_engine.agency import AgencyKernel
from world_engine.engine import WorldEngine
from world_engine.item_management import ItemManagementKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.simulation import SimulationKernel

START = "2020-01-01T00:00:00+00:00"


def _option(
    item_id: str = "bread",
    *,
    need: str = "hunger",
    min_need: float = 50,
    quantity: float = 1,
    relief: float = 20,
    utility: float = 5,
) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "need": need,
        "min_need": min_need,
        "quantity": quantity,
        "relief": relief,
        "utility": utility,
    }


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Item management", START)
    engine.set_simulation_seed("c", 553)
    engine.upsert_location("c", "square", "Town Square", region="town")
    engine.upsert_npc("c", "ada", "Ada", location="square", hp=5, max_hp=5)
    engine.upsert_npc("c", "ben", "Ben", location="square", hp=5, max_hp=5)
    engine.upsert_character(
        "c", "hero", "Player", location="square", hp=5, max_hp=5
    )
    engine.upsert_faction("c", "guild", "Guild")
    engine.save_item_def("c", "bread", "Bread")
    engine.save_item_def("c", "stew", "Stew")
    engine.set_inventory_item("c", "npc", "ada", "bread", 2)
    engine.set_inventory_item("c", "npc", "ada", "stew", 2)
    engine.set_inventory_item("c", "npc", "ben", "bread", 4)
    simulation = SimulationKernel(engine)
    simulation.save_need("c", "ada", "hunger", 80, baseline=80, drift_per_day=0)
    simulation.save_need("c", "ben", "hunger", 80, baseline=80, drift_per_day=0)
    return engine


def _counts(engine: WorldEngine) -> tuple[int, int, int, int]:
    with engine._db() as db:
        return tuple(
            int(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in (
                "mechanism_operators",
                "agency_affordances",
                "agency_goals",
                "mechanism_execution_receipts",
            )
        )


def _state(engine: WorldEngine, npc_id: str = "ada") -> tuple[float, float]:
    with engine._db() as db:
        quantity = db.execute(
            """SELECT qty FROM inventories
               WHERE campaign_id='c' AND owner_kind='npc' AND owner_id=?
                 AND item_id='bread'""",
            (npc_id,),
        ).fetchone()[0]
        need = db.execute(
            """SELECT value FROM npc_needs
               WHERE campaign_id='c' AND npc_id=? AND need='hunger'""",
            (npc_id,),
        ).fetchone()[0]
    return float(quantity), float(need)


def test_registration_is_private_and_inert_then_normal_advance_consumes(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "normal.sqlite3")
    kernel = ItemManagementKernel(engine)
    before_campaign = engine.get_campaign("c")
    before_counts = _counts(engine)

    goal = kernel.request_consumption(
        "c", "normal request", "ada", options=[_option()]
    )

    assert goal["status"] == "active"
    assert goal["visibility"] == "private"
    assert engine.get_campaign("c")["world_time"] == before_campaign["world_time"]
    assert engine.get_campaign("c")["revision"] == before_campaign["revision"]
    assert _state(engine) == (2.0, 80.0)
    assert _counts(engine) == (
        before_counts[0] + 1,
        before_counts[1] + 1,
        before_counts[2] + 1,
        before_counts[3],
    )
    agency = AgencyKernel(engine)
    owned = agency.discover_affordances("c", "npc", "ada")
    assert len(owned) == 1
    assert agency.discover_affordances("c", "npc", "ben") == []
    assert agency.public_snapshot("c", "npc", "ada")["available_affordances"] == []

    advanced = engine.advance_world("c", 24 * 60, "scheduled consumption")

    assert advanced["simulation"]["agency_plan_steps"] == 1
    assert _state(engine) == (1.0, 60.0)
    assert _state(engine, "ben") == (4.0, 80.0)
    with engine._db() as db:
        stored_goal = db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
            (goal["id"],),
        ).fetchone()
        plan = db.execute(
            "SELECT status FROM agency_plans WHERE campaign_id='c' AND goal_id=?",
            (goal["id"],),
        ).fetchone()
    assert stored_goal["status"] == "completed"
    assert plan["status"] == "completed"


def test_competing_options_choose_highest_utility_without_conjuring_stock(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "competition.sqlite3")
    ItemManagementKernel(engine).request_consumption(
        "c",
        "competition",
        "ada",
        options=[
            _option("bread", relief=10, utility=1),
            _option("stew", relief=30, utility=20),
        ],
    )

    engine.advance_world("c", 24 * 60, "choose consumption")

    inventory = {
        row["item_id"]: float(row["qty"])
        for row in engine.get_inventory_items("c", "npc", "ada")
    }
    assert inventory == {"bread": 2.0, "stew": 1.0}
    assert SimulationKernel(engine).get_need("c", "ada", "hunger")["value"] == 50

    blocked = _world(tmp_path / "no-stock.sqlite3")
    blocked.set_inventory_item("c", "npc", "ada", "bread", 0)
    goal = ItemManagementKernel(blocked).request_consumption(
        "c", "out of stock", "ada", options=[_option()]
    )
    assert AgencyKernel(blocked).discover_affordances("c", "npc", "ada") == []
    blocked.advance_world("c", 24 * 60, "no stock")
    assert _state(blocked) == (0.0, 80.0)
    with blocked._db() as db:
        assert db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
            (goal["id"],),
        ).fetchone()[0] == "active"


def test_stock_removed_after_planning_denies_execution(tmp_path: Path) -> None:
    engine = _world(tmp_path / "stale-stock.sqlite3")
    goal = ItemManagementKernel(engine).request_consumption(
        "c", "stale stock", "ada", options=[_option()]
    )
    plan = AgencyKernel(engine).create_plan("c", goal["id"])
    engine.set_inventory_item("c", "npc", "ada", "bread", 0)

    engine.advance_world("c", 24 * 60, "stock removed")

    assert _state(engine) == (0.0, 80.0)
    with engine._db() as db:
        plan_row = db.execute(
            "SELECT status FROM agency_plans WHERE campaign_id='c' AND id=?",
            (plan["id"],),
        ).fetchone()
        attempts = db.execute(
            """SELECT attempts FROM agency_plan_steps
               WHERE campaign_id='c' AND plan_id=? AND step_index=0""",
            (plan["id"],),
        ).fetchone()[0]
        receipts = db.execute(
            "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id='c'"
        ).fetchone()[0]
    assert plan_row["status"] == "failed"
    assert attempts == 1
    assert receipts == 0


def test_identical_retry_preserves_completed_goal_and_changed_retry_conflicts(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "retry.sqlite3")
    kernel = ItemManagementKernel(engine)
    options = [_option()]
    original = kernel.request_consumption(
        "c", "idempotent", "ada", options=options
    )
    engine.advance_world("c", 24 * 60, "complete once")
    before = _counts(engine)
    with engine._db() as db:
        stored_before = dict(
            db.execute(
                "SELECT * FROM agency_goals WHERE campaign_id='c' AND id=?",
                (original["id"],),
            ).fetchone()
        )

    retry = kernel.request_consumption(
        "c", "idempotent", "ada", options=list(reversed(options))
    )

    assert retry["status"] == "completed"
    assert _counts(engine) == before
    with engine._db() as db:
        assert dict(
            db.execute(
                "SELECT * FROM agency_goals WHERE campaign_id='c' AND id=?",
                (original["id"],),
            ).fetchone()
        ) == stored_before
    with pytest.raises(ValueError, match="conflicts"):
        kernel.request_consumption(
            "c", "idempotent", "ada", options=[_option(relief=21)]
        )
    with pytest.raises(ValueError, match="conflicts"):
        kernel.request_consumption(
            "c", "idempotent", "ben", options=options
        )
    engine.advance_world("c", 24 * 60, "must not revive")
    assert _state(engine) == (1.0, 60.0)


@pytest.mark.parametrize(
    "bad_options",
    [
        [],
        [_option(), _option()],
        [{**_option(), "effect": "hp"}],
        [{key: value for key, value in _option().items() if key != "relief"}],
        [_option(quantity=0)],
        [_option(relief=float("inf"))],
        [_option(min_need=101)],
        [_option(utility=1001)],
        [_option() for _ in range(17)],
    ],
)
def test_invalid_request_is_atomic(tmp_path: Path, bad_options: Any) -> None:
    engine = _world(tmp_path / "invalid.sqlite3")
    before = _counts(engine)
    with pytest.raises((TypeError, ValueError)):
        ItemManagementKernel(engine).request_consumption(
            "c", "invalid", "ada", options=bad_options
        )
    assert _counts(engine) == before


def test_missing_foreign_and_unsupported_records_reject_atomically(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "foreign.sqlite3")
    kernel = ItemManagementKernel(engine)
    before = _counts(engine)
    for actor_id in ("missing", "hero", "guild"):
        with pytest.raises(KeyError, match="unknown npc"):
            kernel.request_consumption(
                "c", f"actor {actor_id}", actor_id, options=[_option()]
            )
    with pytest.raises(KeyError, match="unknown item"):
        kernel.request_consumption(
            "c", "missing item", "ada", options=[_option("missing")]
        )
    with pytest.raises(KeyError, match="unknown npc need"):
        kernel.request_consumption(
            "c", "missing need", "ada", options=[_option(need="thirst")]
        )
    assert _counts(engine) == before

    goal = kernel.request_consumption(
        "c", "actor bound", "ada", options=[_option()]
    )
    with engine._db() as db:
        operator_id = db.execute(
            """SELECT operator_id FROM agency_affordances
               WHERE campaign_id='c' AND metadata_json LIKE '%item_management.consume.v1%'"""
        ).fetchone()[0]
    evaluation = MechanismKernel(engine).evaluate_operator(
        "c", operator_id, {"actor": {"kind": "npc", "id": "ben"}}
    )
    assert not evaluation["eligible"]
    assert AgencyKernel(engine).discover_affordances("c", "npc", "ben") == []
    assert goal["actor_id"] == "ada"


def test_registration_failure_and_namespace_collision_roll_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _world(tmp_path / "rollback.sqlite3")
    kernel = ItemManagementKernel(engine)
    before = _counts(engine)
    original = kernel.agency._save_affordance_db
    calls = 0

    def fail_second(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected registration failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(kernel.agency, "_save_affordance_db", fail_second)
    with pytest.raises(RuntimeError, match="injected"):
        kernel.request_consumption(
            "c",
            "rollback",
            "ada",
            options=[_option("bread"), _option("stew", utility=6)],
        )
    assert _counts(engine) == before

    collision_kernel = ItemManagementKernel(engine)
    token = collision_kernel._request_token("collision")
    AgencyKernel(engine).save_goal(
        "c",
        f"item.consume.{token}.goal",
        "npc",
        "ada",
        {"unrelated": True},
    )
    collision_counts = _counts(engine)
    with pytest.raises(ValueError, match="conflicts"):
        collision_kernel.request_consumption(
            "c", "collision", "ada", options=[_option()]
        )
    assert _counts(engine) == collision_counts


def test_execution_failure_rolls_back_cost_and_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _world(tmp_path / "execution-rollback.sqlite3")
    original = engine._mechanism_apply_effect_db

    def fail_need(
        db: Any,
        campaign_id: str,
        effect: dict[str, Any],
        bindings: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        if kwargs["phase"] == "apply" and effect["op"] == "need.adjust":
            raise RuntimeError("injected effect failure")
        return original(db, campaign_id, effect, bindings, **kwargs)

    monkeypatch.setattr(engine, "_mechanism_apply_effect_db", fail_need)
    goal = ItemManagementKernel(engine).request_consumption(
        "c", "execution rollback", "ada", options=[_option()]
    )

    engine.advance_world("c", 24 * 60, "injected failure")

    assert _state(engine) == (2.0, 80.0)
    with engine._db() as db:
        plan = db.execute(
            "SELECT status FROM agency_plans WHERE campaign_id='c' AND goal_id=?",
            (goal["id"],),
        ).fetchone()
        receipts = db.execute(
            "SELECT COUNT(*) FROM mechanism_execution_receipts WHERE campaign_id='c'"
        ).fetchone()[0]
    assert plan["status"] == "failed"
    assert receipts == 0


def test_agency_guarded_operator_denies_direct_execution_then_schedules_once(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "direct-denied.sqlite3")
    goal = ItemManagementKernel(engine).request_consumption(
        "c", "direct denied", "ada", options=[_option()]
    )
    with engine._db() as db:
        operator = db.execute(
            """SELECT o.id,o.metadata_json
               FROM mechanism_operators o
               JOIN agency_affordances a
                 ON a.campaign_id=o.campaign_id AND a.operator_id=o.id
               WHERE o.campaign_id='c'"""
        ).fetchone()
    assert json.loads(operator["metadata_json"])["execution_policy"] == {
        "scope": "agency",
        "goal_id": goal["id"],
    }

    with pytest.raises(PermissionError, match="agency"):
        MechanismKernel(engine).execute_operator(
            "c", operator["id"], idempotency_key="direct-item-consumption"
        )
    assert _state(engine) == (2.0, 80.0)

    engine.advance_world("c", 24 * 60, "authorized scheduled consumption")
    assert _state(engine) == (1.0, 60.0)
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM mechanism_execution_receipts
               WHERE campaign_id='c' AND operator_id=?""",
            (operator["id"],),
        ).fetchone()[0] == 1


def test_incapacitated_episode_survives_reopen_and_resumes(tmp_path: Path) -> None:
    path = tmp_path / "reopen.sqlite3"
    engine = _world(path)
    engine.upsert_npc("c", "ada", "Ada", location="square", hp=0, max_hp=5)
    goal = ItemManagementKernel(engine).request_consumption(
        "c", "incapacitated", "ada", options=[_option()]
    )

    engine.advance_world("c", 24 * 60, "incapacitated")
    assert _state(engine) == (2.0, 80.0)
    reopened = WorldEngine(path)
    with reopened._db() as db:
        assert db.execute(
            "SELECT status FROM agency_goals WHERE campaign_id='c' AND id=?",
            (goal["id"],),
        ).fetchone()[0] == "active"
    reopened.upsert_npc("c", "ada", "Ada", location="square", hp=5, max_hp=5)
    reopened.advance_world("c", 24 * 60, "recovered")
    assert _state(reopened) == (1.0, 60.0)


def test_consumption_events_are_actor_private_and_request_text_never_leaks(
    tmp_path: Path,
) -> None:
    """Strict canary for the inherited MOP event-policy integration seam."""

    engine = _world(tmp_path / "privacy.sqlite3")
    private_request = "private player-authored request text"
    ItemManagementKernel(engine).request_consumption(
        "c", private_request, "ada", options=[_option()]
    )
    engine.advance_world("c", 24 * 60, "execute private episode")

    with engine._db() as db:
        rows = [
            dict(row)
            for row in db.execute(
                """SELECT event_type,summary,payload_json,sensitivity,scope_type,
                          principal_kind,principal_id
                   FROM events
                   WHERE campaign_id='c' AND event_type IN (
                       'mechanism_inventory_adjusted',
                       'mechanism_need_adjusted',
                       'mechanism_executed'
                   )
                   ORDER BY id"""
            ).fetchall()
        ]
    assert len(rows) == 3
    assert private_request not in json.dumps(rows, sort_keys=True)
    assert {
        (
            row["sensitivity"],
            row["scope_type"],
            row["principal_kind"],
            row["principal_id"],
        )
        for row in rows
    } == {("PRIVATE", "ENTITY", "npc", "ada")}
    public_types = {
        row["event_type"]
        for row in engine.get_world_context("c", location="square")["recent_events"]
    }
    assert not public_types.intersection(
        {
            "mechanism_inventory_adjusted",
            "mechanism_need_adjusted",
            "mechanism_executed",
        }
    )
