"""Public admission and replay when authority, input or the catalog changes."""

from copy import deepcopy

import pytest

from test_c1_engine_safety import _read_state
from test_registered_time_recovery import (
    _crash_before_registered_time, _pending_packet, _request, engine,
)
from world_engine.action_errors import ActionContractError
from world_engine.action_proposals import propose_actions
from world_engine.turn_router import TurnRouter


def _wait(minutes=3):
    return [{"capability": "world.advance", "parameters": {"minutes": minutes}}]


@pytest.mark.parametrize("craft", [True, False], ids=["registered", "legacy"])
def test_disable_after_commit_preserves_receipt_but_blocks_new_actions(engine, craft):
    request = _request(engine)
    if craft:
        request["expected_catalog_hash"] = engine.resolve_turn(
            "c", mode="capabilities", enforce_pbem=True
        )["catalog_hash"]
    else:
        request["intents"] = _wait()
    original = engine.resolve_turn("c", **request)
    assert original["status"] == "completed"
    capability = request["intents"][0]["capability"]
    TurnRouter(engine).set_capability_enabled("c", capability, False)
    before = _read_state(engine)
    replay = engine.resolve_turn("c", **request)
    assert replay["idempotent_replay"] and replay["turn_id"] == original["turn_id"]
    assert replay["steps"] == original["steps"]
    with pytest.raises(ActionContractError) as caught:
        engine.resolve_turn("c", **{**request, "idempotency_key": "fresh"})
    assert caught.value.code == ("ACTION_CONTRACT_STALE" if craft else "ACTION_CAPABILITY_UNAVAILABLE")
    assert _read_state(engine) == before


def test_actorless_execute_cannot_charge_a_pending_action(engine):
    first = {**_request(engine), "idempotency_key": "earlier", "intents": _wait(1)}
    committed = engine.resolve_turn("c", **first)
    assert committed["status"] == "completed"
    request = _request(engine)
    _crash_before_registered_time(engine, request)
    before = _read_state(engine)
    pending = _pending_packet(engine)
    assert engine.resolve_turn("c", **first)["steps"] == committed["steps"]
    with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
        engine.resolve_turn("c", **{**first, "intents": _wait(True)})
    assert _read_state(engine) == before
    denied = engine.resolve_turn("c", enforce_pbem=True, intents=_wait())
    assert denied["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _read_state(engine) == before
    assert _pending_packet(engine) == pending
    assert engine.resolve_turn("c", **request)["recovery"]["time_charge"] == "applied_once"


def test_wrong_save_actor_cannot_be_enumerated_through_proposals_or_turns(engine):
    engine.upsert_character("c", "other", "Other", location="camp")
    engine.ensure_campaign("foreign", "Another campaign")
    engine.upsert_character("foreign", "elsewhere", "Elsewhere")
    before = _read_state(engine)
    for actor in ("other", "elsewhere", "absent"):
        with pytest.raises(ActionContractError) as caught:
            propose_actions(engine, "c", actor, "What can I craft?")
        assert caught.value.code == "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH"
        denied = engine.resolve_turn("c", **{**_request(engine), "actor_id": actor})
        assert denied["steps"][0]["error"]["code"] == caught.value.code
        assert not denied["context_packet"]["context"]
        assert not denied["action_time"]["enabled"]
    # A campaign without a slot still needs an existing actor.
    with pytest.raises(ActionContractError) as caught:
        propose_actions(engine, "foreign", "hero")
    assert caught.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    with pytest.raises(ActionContractError) as caught:
        engine.resolve_turn("foreign", **_request(engine))
    assert caught.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _read_state(engine) == before


def test_turn_records_the_same_input_that_passed_admission(engine, monkeypatch):
    request = {**_request(engine), "intents": _wait()}
    submitted = deepcopy(request)
    normalize = TurnRouter._normalize_intents

    def change_after_validation(router, *args, **kwargs):
        admitted = normalize(router, *args, **kwargs)
        request["intents"][0]["parameters"]["minutes"] = 5
        return admitted

    monkeypatch.setattr(TurnRouter, "_normalize_intents", change_after_validation)
    original = engine.resolve_turn("c", **request)
    assert original["status"] == "completed"
    assert original["action_time"]["aggregate_applied_minutes"] == 3
    before = _read_state(engine)
    replay = engine.resolve_turn("c", **submitted)
    assert replay["idempotent_replay"] and replay["steps"] == original["steps"]
    with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
        engine.resolve_turn("c", **request)
    assert _read_state(engine) == before
