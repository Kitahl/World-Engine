"""Independent adversarial checks for the bounded consumption episode."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from world_engine.agency import AgencyKernel
from world_engine.engine import WorldEngine
from world_engine.item_management import ItemManagementKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.simulation import SimulationKernel


def _option(*, quantity: float = 1.0) -> dict[str, float | str]:
    return {
        "item_id": "bread",
        "need": "hunger",
        "min_need": 50.0,
        "quantity": quantity,
        "relief": 20.0,
        "utility": 5.0,
    }


def _world(path: Path) -> WorldEngine:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Item review", "2020-01-01T00:00:00+00:00")
    engine.upsert_location("c", "square", "Square")
    engine.upsert_npc("c", "ada", "Ada", location="square", hp=5, max_hp=5)
    engine.save_item_def("c", "bread", "Bread")
    engine.set_inventory_item("c", "npc", "ada", "bread", 2)
    SimulationKernel(engine).save_need(
        "c", "ada", "hunger", 80, baseline=80, drift_per_day=0
    )
    return engine


def _state(engine: WorldEngine) -> tuple[float, float]:
    with engine._db() as db:
        stock = db.execute(
            """SELECT qty FROM inventories WHERE campaign_id='c'
               AND owner_kind='npc' AND owner_id='ada' AND item_id='bread'"""
        ).fetchone()[0]
        need = db.execute(
            """SELECT value FROM npc_needs WHERE campaign_id='c'
               AND npc_id='ada' AND need='hunger'"""
        ).fetchone()[0]
    return float(stock), float(need)


def test_direct_mop_execution_is_denied_then_scheduler_consumes_once(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "direct-replay.sqlite3")
    ItemManagementKernel(engine).request_consumption(
        "c", "direct-replay", "ada", options=[_option()]
    )
    with engine._db() as db:
        operator_id = db.execute(
            """SELECT operator_id FROM agency_affordances
               WHERE campaign_id='c' AND id LIKE 'item.consume.%.affordance.00'"""
        ).fetchone()[0]

    with pytest.raises(PermissionError, match="agency"):
        MechanismKernel(engine).execute_operator(
            "c", operator_id, idempotency_key="review-direct-replay"
        )
    assert _state(engine) == (2.0, 80.0)

    engine.advance_world("c", 24 * 60, "normal scheduler after denied direct execution")

    # A registered episode is one consumption commitment, with only Agency
    # allowed to invoke its generated MOP operator.
    assert _state(engine) == (1.0, 60.0)


@pytest.mark.parametrize(
    ("scope", "identity", "key", "message"),
    [
        ("campaign", "{plan_id}:0", "plan:{plan_id}:0", "requires its agency"),
        ("agency", "{plan_id}:1", "plan:{plan_id}:1", "does not match"),
        ("agency", "{plan_id}:0", "plan:forged:0", "invalid mechanism"),
    ],
)
def test_forged_agency_scope_or_step_cannot_consume(
    tmp_path: Path, scope: str, identity: str, key: str, message: str
) -> None:
    engine = _world(tmp_path / f"forged-{scope}-{key[-1]}.sqlite3")
    goal = ItemManagementKernel(engine).request_consumption(
        "c", "forged-step", "ada", options=[_option()]
    )
    plan = AgencyKernel(engine).create_plan("c", goal["id"])
    step = plan["steps"][0]
    plan_id = plan["id"]

    with engine._write_db() as db, pytest.raises(PermissionError, match=message):
        MechanismKernel(engine).execute_operator_db(
            db,
            "c",
            step["operator_id"],
            bindings=step["bindings"],
            execution_scope=scope,
            step_identity=identity.format(plan_id=plan_id),
            idempotency_key=key.format(plan_id=plan_id),
        )

    # The protected document also predicates the actor ID; a caller cannot
    # substitute any other NPC for the real plan actor and retain eligibility.
    assert _state(engine) == (2.0, 80.0)


def test_completed_agency_receipt_replays_without_second_consumption(
    tmp_path: Path,
) -> None:
    engine = _world(tmp_path / "agency-replay.sqlite3")
    goal = ItemManagementKernel(engine).request_consumption(
        "c", "receipt-replay", "ada", options=[_option()]
    )
    plan = AgencyKernel(engine).create_plan("c", goal["id"])
    step = plan["steps"][0]
    engine.advance_world("c", 24 * 60, "execute once")

    with engine._write_db() as db:
        replay = MechanismKernel(engine).execute_operator_db(
            db,
            "c",
            step["operator_id"],
            bindings=step["bindings"],
            execution_scope="agency",
            step_identity=f"{plan['id']}:0",
            idempotency_key=f"plan:{plan['id']}:0",
        )

    assert replay["idempotent_replay"] is True
    assert _state(engine) == (1.0, 60.0)


@pytest.mark.parametrize(
    "policy_key", ["event_policy", "execution_policy"]
)
def test_identical_retry_rejects_policy_metadata_stripping(
    tmp_path: Path, policy_key: str
) -> None:
    engine = _world(tmp_path / "retry-policy-tamper.sqlite3")
    kernel = ItemManagementKernel(engine)
    kernel.request_consumption("c", "retry-policy", "ada", options=[_option()])
    with engine._write_db() as db:
        row = db.execute(
            """SELECT id,metadata_json FROM mechanism_operators
               WHERE campaign_id='c' AND id LIKE 'item.consume.%.operator.00'"""
        ).fetchone()
        metadata = json.loads(row["metadata_json"])
        metadata.pop(policy_key)
        db.execute(
            """UPDATE mechanism_operators SET metadata_json=?
               WHERE campaign_id='c' AND id=?""",
            (engine._dumps(metadata), row["id"]),
        )

    with pytest.raises(ValueError, match="conflicts"):
        kernel.request_consumption("c", "retry-policy", "ada", options=[_option()])


def test_identical_retry_rejects_operator_cost_tampering(tmp_path: Path) -> None:
    engine = _world(tmp_path / "retry-cost-tamper.sqlite3")
    kernel = ItemManagementKernel(engine)
    kernel.request_consumption("c", "retry-cost", "ada", options=[_option()])
    with engine._write_db() as db:
        row = db.execute(
            """SELECT id,costs_json FROM mechanism_operators
               WHERE campaign_id='c' AND id LIKE 'item.consume.%.operator.00'"""
        ).fetchone()
        costs = json.loads(row["costs_json"])
        costs[0]["delta"] = -2.0
        db.execute(
            """UPDATE mechanism_operators SET costs_json=?
               WHERE campaign_id='c' AND id=?""",
            (engine._dumps(costs), row["id"]),
        )

    with pytest.raises(ValueError, match="conflicts"):
        kernel.request_consumption("c", "retry-cost", "ada", options=[_option()])


def test_identical_retry_rejects_goal_actor_tampering(tmp_path: Path) -> None:
    engine = _world(tmp_path / "retry-goal-tamper.sqlite3")
    kernel = ItemManagementKernel(engine)
    goal = kernel.request_consumption("c", "retry-goal", "ada", options=[_option()])
    with engine._write_db() as db:
        db.execute(
            """UPDATE agency_goals SET actor_id='other'
               WHERE campaign_id='c' AND id=?""",
            (goal["id"],),
        )

    with pytest.raises(ValueError, match="conflicts"):
        kernel.request_consumption("c", "retry-goal", "ada", options=[_option()])
