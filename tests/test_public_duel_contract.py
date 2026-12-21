"""Public duel restrictions are visible in discovery and enforced at schema admission."""
import pytest

from world_engine.action_contracts import action_input_schema, validate_action
from world_engine.action_errors import ActionContractError


@pytest.mark.parametrize("kinds", [
    ["character", "npc"], ["npc", "character"],
    ["character", "character"], ["npc", "npc"],
    ["character", "npc", "npc"], ["character"],
])
def test_duel_participant_discovery_matches_admission(kinds):
    schema = action_input_schema("combat.start")["properties"]["participants"]
    fixture = {"combat_id": "fight", "location": "town", "participants": [
        {"kind": kind, "id": f"actor_{index}"} for index, kind in enumerate(kinds)
    ]}
    advertised = schema["minItems"] <= len(kinds) <= schema["maxItems"]
    for condition in schema["allOf"]:
        expected_kind = condition["contains"]["properties"]["kind"]["const"]
        advertised &= condition["minContains"] <= kinds.count(expected_kind) <= condition["maxContains"]
    if advertised:
        assert validate_action("combat.start", fixture) == fixture
    else:
        with pytest.raises(ActionContractError) as error:
            validate_action("combat.start", fixture)
        assert error.value.stage == "schema"


def test_combat_end_disposition_is_explicit_not_freeform_reason():
    schema = action_input_schema("combat.end")
    assert schema["properties"]["disposition"]["enum"] == ["resolved", "withdraw"]
    assert validate_action("combat.end", {"combat_id": "fight"})["disposition"] == "resolved"
    assert validate_action("combat.end", {"combat_id": "fight", "disposition": "withdraw"})["disposition"] == "withdraw"
    with pytest.raises(ActionContractError):
        validate_action("combat.end", {"combat_id": "fight", "disposition": "win"})
