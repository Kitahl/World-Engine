"""A completed turn is distinct from a successful attempt to escape custody."""
import json

from standalone_player import PlayerSession, _binding
from standalone_presentation import receipt_text
from test_commission_delivery import _desktop
from test_public_registered_justice import _world


def test_attempt_outcomes_are_visible_without_private_rolls(tmp_path, monkeypatch):
    _, engine = _world(tmp_path, monkeypatch)
    local, _ = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    cap = "player.justice.interact"
    for query, success in (("conceal", True), ("surrender", None), ("escape", False)):
        state = bridge.get_state(cap, query=query)
        choice, = state["options"]
        assert choice["parameters"]["case_id"] == "hero-case"
        assert "hero-case" not in choice["label"]
        pending = bridge.stage_turn(dict(_binding(state), capability=cap, parameters=choice["parameters"]))
        receipt = local.approve(pending["proposal_id"])
        assert receipt["status"] == "completed" and receipt["minutes"] == 5, receipt
        assert receipt["result"].get("success") is success
        assert bridge.get_receipt(pending["proposal_id"]) == receipt
        assert all(key not in json.dumps(receipt) for key in ("other-case", "witnesses", "d20_rolls", "escape_dc"))
    assert "Attempt failed" in receipt_text(receipt)
    assert receipt["result"]["case_status"] == "surrendered"
    assert not bridge.get_state(cap, query="conceal")["options"]
