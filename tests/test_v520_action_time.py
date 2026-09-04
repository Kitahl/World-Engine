"""World Engine 5.2.0 qualification for confined-player action time."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest

from fastapi.testclient import TestClient

from scripts import headless_player_v511 as player
from world_engine import WorldEngine
from world_engine.action_time import ActionTimeError, MAX_PLAYER_TIME_ADVANCE_MINUTES
from world_engine.pbem import PBEMPolicy


def _minutes_between(before: str, after: str) -> int:
    return int((datetime.fromisoformat(after) - datetime.fromisoformat(before)).total_seconds() // 60)


@pytest.fixture()
def engine(tmp_path) -> WorldEngine:
    value = WorldEngine(tmp_path / "time.sqlite3")
    value.ensure_campaign("c", "Action Time")
    value.set_simulation_seed("c", 512)
    for location in ("a", "b", "c"):
        value.upsert_location("c", location, location.upper(), region="r")
    value.save_location_link("c", "a", "b", 1.5)
    value.save_location_link("c", "b", "c", 2.25)
    value.upsert_character(
        "c", "hero", "Hero", location="a", hp=20, max_hp=20, ac=14,
        abilities={"str": 3, "dex": 2, "wis": 1, "int": 0, "cha": 0},
        proficiency_bonus=2,
    )
    value.upsert_npc("c", "guide", "Guide", location="c", hp=10, max_hp=10, ac=10)
    # Warm the router manifests so pre-mutation revision assertions measure only
    # the submitted action, not one-time schema/default initialization.
    value.resolve_turn("c", mode="capabilities")
    return value


def _resolve(engine: WorldEngine, intents, **kwargs):
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        intents=intents,
        enforce_pbem=True,
        **kwargs,
    )


def test_headless_contract_advertises_cross_capability_estimate() -> None:
    contract = player._allowed_intents_public()
    assert contract["contract"]["intent"]["estimated_minutes"]
    assert contract["time_policy"]["estimate_field"] == "estimated_minutes"
    assert contract["time_policy"]["aggregate_turn_maximum_minutes"] == 43_200
    assert set(contract["time_policy"]["baselines"]) == set(player.PLAYER_INTENT_CAPABILITIES)
    def assert_numeric_bounds(spec):
        assert isinstance(spec["default_minutes"], int)
        assert isinstance(spec["minimum_minutes"], int)
        assert isinstance(spec["maximum_minutes"], int)
        for variant in (spec.get("variants") or {}).values():
            assert_numeric_bounds(variant)
    for baseline in contract["time_policy"]["baselines"].values():
        assert_numeric_bounds(baseline)


@pytest.mark.parametrize("bad", [True, 1.5, "5"])
def test_estimate_shape_rejects_before_mutation(engine: WorldEngine, bad) -> None:
    before = engine.get_campaign("c")
    with pytest.raises(ValueError, match="estimated_minutes must be an integer"):
        _resolve(engine, [{
            "type": "check",
            "parameters": {"ability": "str", "dc": 10},
            "estimated_minutes": bad,
        }])
    after = engine.get_campaign("c")
    assert after["revision"] == before["revision"]
    assert after["world_time"] == before["world_time"]


def test_canonical_route_default_and_idempotent_replay(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    request = [{"type": "move", "parameters": {"destination": "b"}}]
    result = _resolve(engine, request, idempotency_key="route-once")
    after = engine.get_campaign("c")["world_time"]
    assert _minutes_between(before, after) == 90
    entry = result["action_time"]["entries"][0]
    assert entry["basis"] == "location_links.travel_hours"
    assert entry["planned_minutes"] == entry["applied_minutes"] == 90
    assert entry["route"]["canonical"] is True
    projected = player._project_turn(result)
    assert "plan_entries" not in str(projected)
    assert set(projected["action_time"]) <= {
        "enabled", "version", "plan_digest", "active_combat_id",
        "aggregate_planned_minutes", "aggregate_applied_minutes",
        "maximum_minutes", "recovery_required", "entries",
    }

    replay = _resolve(engine, request, idempotency_key="route-once")
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c")["world_time"] == after

    with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
        _resolve(engine, [{
            "type": "move",
            "parameters": {"destination": "b"},
            "estimated_minutes": 100,
        }], idempotency_key="route-once")


def test_fractional_canonical_route_rounds_elapsed_time_up(engine: WorldEngine) -> None:
    engine.save_location_link("c", "a", "b", 72.88748206)
    before = engine.get_campaign("c")["world_time"]

    result = _resolve(engine, [{"type": "move", "parameters": {"destination": "b"}}])

    after = engine.get_campaign("c")["world_time"]
    entry = result["action_time"]["entries"][0]
    assert entry["default_minutes"] == 4_374
    assert entry["planned_minutes"] == entry["applied_minutes"] == 4_374
    assert _minutes_between(before, after) == 4_374


def test_llm_estimate_within_route_band_is_authorized(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    result = _resolve(engine, [{
        "type": "move",
        "parameters": {"destination": "b"},
        "estimated_minutes": 100,
    }])
    after = engine.get_campaign("c")["world_time"]
    assert _minutes_between(before, after) == 100
    assert result["action_time"]["entries"][0]["default_minutes"] == 90


def test_sequential_moves_use_planned_intermediate_location(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    result = _resolve(engine, [
        {"intent_id": "ab", "type": "move", "parameters": {"destination": "b"}},
        {"intent_id": "bc", "type": "move", "parameters": {"destination": "c"}, "depends_on": ["ab"]},
    ])
    after = engine.get_campaign("c")["world_time"]
    assert result["status"] == "completed"
    assert engine.get_character("c", "hero")["location"] == "c"
    assert _minutes_between(before, after) == 90 + 135
    assert result["action_time"]["entries"][1]["route"]["from"] == "b"


def test_one_intent_multi_hop_travel_uses_full_canonical_route(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    result = _resolve(engine, [{"type": "travel", "parameters": {"destination": "c"}}])
    after = engine.get_campaign("c")["world_time"]
    assert result["status"] == "completed"
    assert engine.get_character("c", "hero")["location"] == "c"
    assert _minutes_between(before, after) == 225
    entry = result["action_time"]["entries"][0]
    assert entry["route"]["path"] == ["a", "b", "c"]
    assert entry["route"]["hops"] == 2


def test_read_only_population_inspection_takes_zero_world_time(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    result = _resolve(engine, [{"type": "population", "parameters": {}}])
    assert result["status"] == "completed"
    assert engine.get_campaign("c")["world_time"] == before
    assert result["action_time"]["entries"][0]["status"] == "observed_no_time"


def test_short_rest_is_kernel_owned_and_counted_once(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    result = _resolve(engine, [{
        "type": "rules",
        "parameters": {"operation": "rest", "payload": {"rest_type": "short"}},
    }])
    after = engine.get_campaign("c")["world_time"]
    assert _minutes_between(before, after) == 60
    entry = result["action_time"]["entries"][0]
    assert entry["mode"] == "kernel_owned"
    assert entry["planned_minutes"] == entry["applied_minutes"] == 60
    assert entry["automatic"] is False


def test_explicit_wait_boundaries_and_aggregate_cap(engine: WorldEngine) -> None:
    policy = PBEMPolicy(engine)
    base = dict(campaign_id="c", actor_kind="character", actor_id="hero", capability_id="world.advance")
    assert policy.evaluate(**base, parameters={"minutes": 1440}).allowed is True
    assert policy.evaluate(**base, parameters={"minutes": 1441}).code == "PBEM_TIME_ADVANCE_OUT_OF_RANGE"
    assert policy.evaluate(**base, parameters={"minutes": 1441, "confirmed": True}).allowed is False
    assert policy.evaluate(**base, parameters={"minutes": True}).code == "PBEM_TIME_ADVANCE_INVALID"

    engine.save_location_link("c", "a", "b", 40.0)
    before = engine.get_campaign("c")
    with pytest.raises(ActionTimeError) as rejected:
        _resolve(engine, [
            {
                "intent_id": f"move_{index}",
                "type": "move",
                "parameters": {"destination": "b" if index % 2 == 0 else "a"},
            }
            for index in range(19)
        ])
    assert rejected.value.code == "ACTION_TIME_TURN_TOTAL_OUT_OF_RANGE"
    after = engine.get_campaign("c")
    assert after["revision"] == before["revision"]
    assert after["world_time"] == before["world_time"]


def test_active_combat_uses_round_clock_and_denies_wait(engine: WorldEngine) -> None:
    engine.start_combat(
        "c", "fight", "a",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guide"}],
    )
    before = engine.get_campaign("c")["world_time"]
    check = _resolve(engine, [{
        "type": "check",
        "parameters": {"ability": "str", "dc": 10},
        "estimated_minutes": 10,
    }])
    assert engine.get_campaign("c")["world_time"] == before
    assert check["action_time"]["entries"][0]["mode"] == "combat_clock"
    denied = _resolve(engine, [{"type": "advance_time", "parameters": {"minutes": 1}}])
    assert denied["steps"][0]["error"]["code"] == "PBEM_TIME_ADVANCE_NOT_ALLOWED_IN_COMBAT"
    assert engine.get_campaign("c")["world_time"] == before
    move = _resolve(engine, [{"type": "move", "parameters": {"destination": "b"}}])
    assert move["steps"][0]["error"]["code"] == "PBEM_WORLD_MOVE_NOT_ALLOWED_IN_COMBAT"
    assert engine.get_character("c", "hero")["location"] == "a"


def test_mixed_combat_transition_and_timed_action_rejects_before_mutation(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")
    with pytest.raises(ActionTimeError) as rejected:
        _resolve(engine, [
            {"type": "combat_start", "parameters": {
                "combat_id": "mixed", "location": "a",
                "participants": [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "guide"}],
            }},
            {"type": "check", "parameters": {"ability": "str", "dc": 10}},
        ])
    assert rejected.value.code == "ACTION_TIME_COMBAT_TRANSITION_MIXED_TURN"
    with pytest.raises(KeyError):
        engine.get_combat("c", "mixed")
    after = engine.get_campaign("c")
    assert after["revision"] == before["revision"]
    assert after["world_time"] == before["world_time"]


def test_optional_denied_move_does_not_poison_independent_travel(engine: WorldEngine) -> None:
    engine.upsert_location("c", "unreachable", "Unreachable", region="r")
    result = _resolve(engine, [
        {"intent_id": "bad", "type": "move", "parameters": {"destination": "unreachable"}, "optional": True},
        {"intent_id": "good", "type": "move", "parameters": {"destination": "b"}},
    ])
    assert result["steps"][0]["error"]["code"] == "PBEM_MOVE_ROUTE_UNREACHABLE"
    assert result["steps"][1]["status"] == "completed"
    assert engine.get_character("c", "hero")["location"] == "b"


def test_dependency_skipped_move_replans_later_independent_travel(engine: WorldEngine) -> None:
    result = _resolve(engine, [
        {"intent_id": "denied", "type": "rules", "parameters": {"operation": "define_object"}, "optional": True},
        {"intent_id": "skipped_move", "type": "move", "parameters": {"destination": "c"}, "depends_on": ["denied"]},
        {"intent_id": "good", "type": "move", "parameters": {"destination": "b"}},
    ], continue_on_error=True)
    assert result["steps"][0]["status"] == "rejected_by_pbem"
    assert result["steps"][1]["status"] == "skipped_dependency_failed"
    assert result["steps"][2]["status"] == "completed"
    assert engine.get_character("c", "hero")["location"] == "b"
    ledger = next(item for item in result["action_time"]["entries"] if item["intent_id"] == "good")
    assert ledger["replanned_from_actual_state"] is True
    assert ledger["original_planned_from"] == "c"
    assert ledger["route"]["from"] == "a"
    assert ledger["applied_minutes"] == 90


def test_successful_fpc_cannot_teleport_to_unreachable_location(engine: WorldEngine) -> None:
    engine.upsert_location("c", "unreachable", "Unreachable", region="r")
    engine.upsert_character(
        "c", "hero", "Hero", location="a", hp=20, max_hp=20, ac=14,
        abilities={"str": 20}, proficiency_bonus=6,
    )
    result = _resolve(engine, [
        {"intent_id": "fpc", "type": "check", "parameters": {
            "pbem_fpc": {"severity": "mild", "ability": "str"},
        }},
        {"intent_id": "move", "type": "move", "parameters": {"destination": "unreachable"},
         "requires_success_of": ["fpc"]},
    ], continue_on_error=True)
    assert result["steps"][1]["error"]["code"] == "PBEM_MOVE_ROUTE_UNREACHABLE"
    assert engine.get_character("c", "hero")["location"] == "a"


def test_actorless_pbem_read_remains_supported(engine: WorldEngine) -> None:
    result = engine.resolve_turn(
        "c",
        intents=[{"type": "route", "parameters": {"start": [0, 0], "goal": [0, 0]}}],
        mode="plan",
        enforce_pbem=True,
    )
    assert result["status"] == "planned"
    assert result["action_time"] == {"enabled": False, "reason": "actorless_pbem_read"}


def test_time_commit_failure_reports_partial_action_without_false_charge(engine: WorldEngine) -> None:
    before = engine.get_campaign("c")["world_time"]
    with patch.object(engine, "advance_world", side_effect=RuntimeError("injected")):
        result = _resolve(
            engine,
            [{"type": "move", "parameters": {"destination": "b"}}],
            idempotency_key="partial-time",
        )
    assert result["status"] == "partial_failed"
    assert result["steps"][0]["status"] == "failed_time_commit"
    assert result["steps"][0]["action_time"]["status"] == "failed_after_action"
    assert result["steps"][0]["action_time"]["applied_minutes"] == 0
    assert result["steps"][0]["error"]["code"] == "ACTION_TIME_COMMIT_FAILED"
    assert result["action_time"]["recovery_required"] is True
    assert result["action_time"]["recoveries"][0]["minutes_remaining"] == 90
    assert engine.get_character("c", "hero")["location"] == "b"
    assert engine.get_campaign("c")["world_time"] == before
    replay = _resolve(
        engine,
        [{"type": "move", "parameters": {"destination": "b"}}],
        idempotency_key="partial-time",
    )
    assert replay["idempotent_replay"] is True
    assert replay["retry_blocked"] is True
    assert engine.get_campaign("c")["world_time"] == before


def test_interrupted_pending_turn_fails_closed_without_reexecution(engine: WorldEngine) -> None:
    request = [{"type": "move", "parameters": {"destination": "b"}}]
    completed = _resolve(engine, request, idempotency_key="pending-recovery")
    after = engine.get_campaign("c")["world_time"]
    with engine._write_db() as db:
        db.execute(
            "UPDATE we4_turn_records SET status='pending' WHERE campaign_id=? AND turn_id=?",
            ("c", completed["turn_id"]),
        )
    recovered = _resolve(engine, request, idempotency_key="pending-recovery")
    assert recovered["status"] == "pending_recovery"
    assert recovered["retry_blocked"] is True
    assert recovered["recovery"]["code"] == "PENDING_TURN_RECONCILIATION_REQUIRED"
    assert engine.get_character("c", "hero")["location"] == "b"
    assert engine.get_campaign("c")["world_time"] == after


def test_post_charge_process_exit_persists_unknown_not_false_zero(engine: WorldEngine) -> None:
    request = [{"type": "move", "parameters": {"destination": "b"}}]
    before = engine.get_campaign("c")["world_time"]
    original = engine.advance_world

    def commit_then_exit(*args, **kwargs):
        original(*args, **kwargs)
        raise SystemExit("injected after commit")

    with patch.object(engine, "advance_world", side_effect=commit_then_exit):
        with pytest.raises(SystemExit):
            _resolve(engine, request, idempotency_key="post-charge-exit")
    after = engine.get_campaign("c")["world_time"]
    assert _minutes_between(before, after) == 90
    pending = _resolve(engine, request, idempotency_key="post-charge-exit")
    assert pending["status"] == "pending_recovery"
    ledger = pending["action_time"]["entries"][0]
    assert ledger["status"] == "time_application_unknown_if_interrupted"
    assert ledger["application_state"] == "unknown_if_interrupted"
    assert ledger["applied_minutes"] is None


@pytest.fixture()
def public_turn_api(tmp_path, monkeypatch):
    """Isolated public HTTP fixture for action-time request validation."""
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", "test-secret-0123456789-abcdef")
    import app as api

    previous_engine = api.engine
    api.engine = WorldEngine(tmp_path / "public-time.sqlite3")
    api.engine.ensure_campaign("c", "Public Action Time")
    api.engine.upsert_location("c", "a", "A", region="r")
    api.engine.upsert_character(
        "c", "hero", "Hero", location="a", hp=20, max_hp=20, ac=14,
        abilities={"str": 3}, proficiency_bonus=2,
    )
    # Warm router manifests before mutation assertions.
    api.engine.resolve_turn("c", mode="capabilities")
    client = TestClient(api.app)
    try:
        yield api, client
    finally:
        client.close()
        api.engine = previous_engine


def _public_check_payload(estimated_minutes=None):
    intent = {
        "type": "check",
        "parameters": {"ability": "str", "dc": 10},
    }
    if estimated_minutes is not None:
        intent["estimated_minutes"] = estimated_minutes
    return {
        "campaign_id": "c",
        "actor_kind": "character",
        "actor_id": "hero",
        "intents": [intent],
    }


def test_public_turn_uses_explicit_estimate_in_ledger_and_world_time(public_turn_api) -> None:
    api, client = public_turn_api
    before = api.engine.get_campaign("c")["world_time"]

    response = client.post(
        "/api/turn",
        headers={"Authorization": "Bearer test-secret-0123456789-abcdef"},
        json=_public_check_payload(estimated_minutes=7),
    )

    assert response.status_code == 200, response.text
    entry = response.json()["action_time"]["entries"][0]
    assert entry["requested_estimate_minutes"] == 7
    assert entry["planned_minutes"] == entry["applied_minutes"] == 7
    assert _minutes_between(before, api.engine.get_campaign("c")["world_time"]) == 7


def test_public_turn_omitted_estimate_uses_server_baseline(public_turn_api) -> None:
    api, client = public_turn_api
    before = api.engine.get_campaign("c")["world_time"]

    response = client.post(
        "/api/turn",
        headers={"Authorization": "Bearer test-secret-0123456789-abcdef"},
        json=_public_check_payload(),
    )

    assert response.status_code == 200, response.text
    entry = response.json()["action_time"]["entries"][0]
    assert entry["requested_estimate_minutes"] is None
    assert entry["default_minutes"] == entry["planned_minutes"] == entry["applied_minutes"] == 5
    assert _minutes_between(before, api.engine.get_campaign("c")["world_time"]) == 5


@pytest.mark.parametrize("bad_estimate", [True, "7", MAX_PLAYER_TIME_ADVANCE_MINUTES + 1])
def test_public_turn_rejects_invalid_estimates_before_mutation(public_turn_api, bad_estimate) -> None:
    api, client = public_turn_api
    before = api.engine.get_campaign("c")

    response = client.post(
        "/api/turn",
        headers={"Authorization": "Bearer test-secret-0123456789-abcdef"},
        json=_public_check_payload(estimated_minutes=bad_estimate),
    )

    assert response.status_code == 422, response.text
    assert any(
        error["loc"][-3:] == ["intents", 0, "estimated_minutes"]
        for error in response.json()["detail"]
    )
    after = api.engine.get_campaign("c")
    assert after["revision"] == before["revision"]
    assert after["world_time"] == before["world_time"]


def test_public_turn_openapi_advertises_bounded_optional_estimate(public_turn_api) -> None:
    api, _ = public_turn_api
    estimate = api.app.openapi()["components"]["schemas"]["TurnIntentRequest"]["properties"]["estimated_minutes"]
    integer_schema = next(item for item in estimate["anyOf"] if item.get("type") == "integer")
    assert integer_schema["minimum"] == 0
    assert integer_schema["maximum"] == MAX_PLAYER_TIME_ADVANCE_MINUTES
