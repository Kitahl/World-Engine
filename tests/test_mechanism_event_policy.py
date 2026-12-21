from copy import deepcopy

import pytest

from world_engine.mechanism_event_policy import resolve_event_policy, validate_event_policy


POLICY = {"event_policy": {
    "sensitivity": "PRIVATE", "scope_type": "ENTITY", "principal_binding": "actor"
}}
SPECS = {"actor": {"required": True, "kinds": ["npc"]}}


def test_absent_policy_preserves_legacy_semantics():
    assert resolve_event_policy({}, {}, {}) == {}


def test_policy_uses_engine_bound_actor_not_literal_principal():
    metadata, specs = deepcopy(POLICY), deepcopy(SPECS)
    assert resolve_event_policy(metadata, specs, {"actor": {"kind": "npc", "id": "ada"}}) == {
        "sensitivity": "PRIVATE", "scope_type": "ENTITY",
        "principal_kind": "npc", "principal_id": "ada"
    }
    assert metadata == POLICY and specs == SPECS


@pytest.mark.parametrize("policy", [None, [], {},
    {**POLICY["event_policy"], "principal_id": "other"},
    {**POLICY["event_policy"], "sensitivity": "PUBLIC"},
    {**POLICY["event_policy"], "scope_type": "WORLD"},
    {**POLICY["event_policy"], "principal_binding": "missing"},
    {**POLICY["event_policy"], "principal_binding": []},
])
def test_invalid_or_widening_policy_fails_closed(policy):
    with pytest.raises(ValueError):
        validate_event_policy({"event_policy": policy}, SPECS)


@pytest.mark.parametrize("spec", [
    {"required": False, "kinds": ["npc"]},
    {"kinds": ["location"]}, {"kinds": ["npc", "faction"]},
    {"kinds": "npc"}, {"kinds": []}, {"kinds": [[]]},
])
def test_principal_must_be_a_required_actor(spec):
    with pytest.raises(ValueError):
        validate_event_policy(POLICY, {"actor": spec})


@pytest.mark.parametrize("principal", [None, {},
    {"kind": "character", "id": "ada"},
    {"kind": "npc", "id": ""}, {"kind": "npc", "id": "../ada"},
])
def test_invalid_runtime_principal_fails_closed(principal):
    with pytest.raises(ValueError):
        resolve_event_policy(POLICY, SPECS, {"actor": principal})
