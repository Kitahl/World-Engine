"""Opt-in contract check for disposable, single-player public turn fixtures.

Run with pytest -p tests.c1_turn_probe (or -p c1_turn_probe with tests on
PYTHONPATH). The extra plan creates a plan record. Use the original fixtures
separately for tests of the number of ledger rows or concurrent writers.
"""

from copy import deepcopy
from functools import wraps
from uuid import uuid4

import pytest

from scripts.action_witness import operation_id


def _state(engine):
    # Snapshot all campaigns in the disposable file. A projection cache and
    # turn ledger can change. Neither can authorize gameplay mutations.
    with engine._db() as db:
        data = {"clock": tuple(map(tuple, db.execute(
            "SELECT id,world_time,revision FROM campaigns ORDER BY id"))),
            "random": tuple(map(tuple, db.execute(
                "SELECT campaign_id,seed,rng_counter FROM sim_config ORDER BY campaign_id")))}
        present = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for name in ("inventories", "owner_balances", "economy_transactions", "resource_nodes",
                     "equipment_material_reservations", "equipment_rule_resource_reservations",
                     "player_activities", "player_job_shifts", "events", "characters", "npcs"):
            if name in present:
                data[name] = tuple(sorted(map(tuple, db.execute(f'SELECT * FROM "{name}"')), key=repr))
    return data


def _unchanged(before, engine, phase):
    after = _state(engine)
    changed = [name for name in before.keys() | after.keys() if before.get(name) != after.get(name)]
    if changed:
        pytest.fail(f"{phase} changed {sorted(changed)}", pytrace=False)


@pytest.fixture(autouse=True)
def probe_turn(monkeypatch, tmp_path, request):
    from world_engine.turn_router import TurnRouter
    resolve = TurnRouter.resolve_turn
    observed = set()

    @wraps(resolve)
    def checked(router, campaign_id, **kwargs):
        if (not kwargs.get("enforce_pbem") or kwargs.get("mode", "execute") != "execute"
                or not kwargs.get("intents") or not kwargs.get("idempotency_key")
                or not router.e.db_path.resolve().is_relative_to(tmp_path.resolve())):
            return resolve(router, campaign_id, **kwargs)
        params = deepcopy(kwargs)
        initial = _state(router.e)
        try:
            planned = resolve(router, campaign_id, **dict(deepcopy(params), mode="plan",
                              idempotency_key="preview_" + uuid4().hex))
        except (KeyError, ValueError, TypeError):
            # A negative fixture or an old receipt may no longer be plannable.
            planned = {}
        _unchanged(initial, router.e, "preview")
        result = resolve(router, campaign_id, **kwargs)
        if result.get("status") != "completed" or result.get("idempotent_replay"):
            return result
        assert planned.get("status") == "planned" and not planned["action_boundary"]["rejections"]
        assert planned["capability_plan"] == result["capability_plan"]
        committed = _state(router.e)
        again = resolve(router, campaign_id, **params)
        _unchanged(committed, router.e, "retry")
        assert again["idempotent_replay"] and again["turn_id"] == result["turn_id"]
        if again.get("succession_confirmed"):
            assert not again["steps"] and again["context_packet"] == {"context": {}}
        else:
            assert again["steps"] == result["steps"]
        for entry in result["capability_plan"]:
            action = operation_id(entry["capability_id"], entry["parameters"])
            if action:
                observed.add(action)
        return result

    monkeypatch.setattr(TurnRouter, "resolve_turn", checked)
    yield
    for action in sorted(observed):
        request.node.user_properties.append(("planned_and_replayed", action))
