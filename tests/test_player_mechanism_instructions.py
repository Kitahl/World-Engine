import json
from pathlib import Path


def test_current_instructions_fit_and_match_new_player_contracts():
    root = Path(__file__).resolve().parents[1]
    instructions = (root / "CUSTOM_GPT_INSTRUCTIONS_V570.txt").read_text(encoding="utf-8")
    assert len(instructions) <= 8000
    assert len(instructions.encode("utf-8")) <= 8000
    assert "PBEM is mandatory" not in instructions
    for capability in (
        "player.wilderness.interact", "player.housing.interact", "player.organizations.interact",
    ):
        assert capability in instructions
    assert "recover_current=true" in instructions
    assert "Available locations and actions" in instructions
    assert "without regenerating" in instructions
    assert 'player.discovery.interact action="actions"' in instructions
    assert "empty-intent plan" not in instructions
    assert "Read gear via context_only" not in instructions


def test_active_instructions_release_verifier_and_exports_share_contract():
    from scripts.release_verify_v570 import ACTION_CONTRACT_VERSION_EXPECTED
    from world_engine.action_contracts import ACTION_CONTRACT_VERSION

    root = Path(__file__).resolve().parents[1]
    assert ACTION_CONTRACT_VERSION_EXPECTED == ACTION_CONTRACT_VERSION
    for filename in ("CUSTOM_GPT_INSTRUCTIONS_V570.txt", "GPT_INSTRUCTIONS.md"):
        text = (root / filename).read_text(encoding="utf-8")
        assert ACTION_CONTRACT_VERSION in text
        assert "enable_starter_farm=true" in text
        assert "enable_institution_favor=true" in text
        assert "enable_starter_business_offer=true" in text
    for filename in ("openapi_actions.json", "openapi_actions_PERMANENT.json"):
        schema = json.loads((root / filename).read_text(encoding="utf-8"))
        assert schema["info"]["x-action-contract-version"] == ACTION_CONTRACT_VERSION
        for name in ("enable_starter_farm", "enable_institution_favor", "enable_starter_business_offer"):
            field = schema["components"]["schemas"]["CampaignBootstrapRequest"]["properties"][name]
            assert field["type"] == "boolean"
            assert field["default"] is False
