"""Visible owned survival stock must pass the same guard at reference and write."""

from fastapi.testclient import TestClient
import pytest

from test_public_registered_survival import _turn, _world
from world_engine.action_contracts import validate_action
from world_engine.action_errors import ActionContractError
from world_engine.action_references import resolve_action_references
from world_engine.player_survival import PlayerSurvivalKernel


CAPABILITY = "player.survival.interact"


def _consume_reference(engine, item_id):
    parameters = validate_action(CAPABILITY, {"action": "consume", "item_id": item_id})
    return resolve_action_references(
        engine, "c", actor_kind="character", actor_id="hero",
        capability_id=CAPABILITY, parameters=parameters,
    )


def _survival_state(engine):
    return (
        engine.get_campaign("c"),
        engine.get_inventory_items("c", "character", "hero"),
        PlayerSurvivalKernel(engine).status_for_actor("c", actor_kind="character", actor_id="hero"),
    )


def test_survival_public_denial_matches_for_hidden_private_foreign_and_missing_stock(tmp_path, monkeypatch):
    api, engine = _world(tmp_path, monkeypatch)
    for item_id, definition, stack in (
        ("hidden-stack", {}, {"hidden": True}),
        ("private-stack", {}, {"visibility": "private"}),
        ("hidden-definition", {"hidden": True}, {}),
    ):
        engine.save_item_def("c", item_id, item_id, metadata={**definition, "survival": {"nutrition": 20}})
        engine.set_inventory_item("c", "character", "hero", item_id, 1, metadata=stack)

    before = _survival_state(engine)
    errors = []
    headers = {"Authorization": "Bearer registered-survival-test-key"}
    with TestClient(api.app) as client:
        for index, item_id in enumerate((
            "hidden-stack", "private-stack", "hidden-definition", "foreign-ration", "missing-ration",
        )):
            with pytest.raises(ActionContractError) as denied:
                _consume_reference(engine, item_id)
            assert denied.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
            response = client.post("/api/turn", headers=headers, json=_turn(
                engine, {"action": "consume", "item_id": item_id}, f"survival-visibility-{index}",
            ))
            assert response.status_code == 200, response.text
            step, = response.json()["steps"]
            assert step["status"] == "rejected_by_action_boundary"
            assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
            errors.append(step["error"])
        assert all(error == errors[0] for error in errors)
        assert _survival_state(engine) == before

        permitted = client.post("/api/turn", headers=headers, json=_turn(
            engine, {"action": "consume", "item_id": "ration"}, "survival-visible",
        ))
        assert permitted.status_code == 200, permitted.text
        body = permitted.json()
        assert body["status"] == "completed"
        assert body["steps"][0]["result"]["remaining_quantity"] == 1
        assert body["action_time"]["entries"][0]["applied_minutes"] == 1


def test_survival_write_rechecks_visibility_after_a_successful_reference(tmp_path, monkeypatch):
    _, engine = _world(tmp_path, monkeypatch)
    assert _consume_reference(engine, "ration").parameters["item_id"] == "ration"
    engine.set_inventory_item("c", "character", "hero", "ration", 2, metadata={"visibility": "private"})
    before = _survival_state(engine)
    with pytest.raises(ValueError, match="insufficient canonical inventory quantity"):
        PlayerSurvivalKernel(engine).consume_for_actor(
            "c", actor_kind="character", actor_id="hero", item_id="ration", quantity=1,
            operation_id="visibility-changed-before-consume",
        )
    assert _survival_state(engine) == before
