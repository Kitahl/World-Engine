"""Public offer boundaries, pagination, invalidation and recovery on a disposable market."""
import json

import pytest

from standalone_player import PlayerError, PlayerSession, _binding, _public_outcome
from standalone_receipts import present
from test_action_proposals import _world
from test_commission_delivery import _desktop
from world_engine.action_errors import ActionContractError
from world_engine.action_references import resolve_action_references
from world_engine.choice_discovery import rank_choices
from world_engine.economy import EconomyKernel


def test_late_market_choice_refresh_and_hidden_goods(tmp_path, monkeypatch):
    engine = _world(tmp_path / "orders.sqlite3")
    economy = EconomyKernel(engine)
    for i in range(22):
        key = f"berry-{i:02d}"
        engine.save_item_def("c", key, "Bilberry" if i == 21 else f"Sample {i}", base_price=2)
        economy.set_market_item("c", "open-stall", key, target_stock=0)
        engine.set_inventory_item("c", "npc", "merchant", key, 5)
    engine.save_item_def("c", "aaa", "Hidden berry", metadata={"visibility": "private"}, base_price=2)
    economy.set_market_item("c", "open-stall", "aaa")
    engine.set_inventory_item("c", "npc", "merchant", "aaa", 1)
    with engine._write_db() as db:
        economy._set_balance_db(db, "c", "character", "hero", "gp", 50)
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    remote = PlayerSession(bridge=True)
    assert "Hidden berry" not in json.dumps(scene)
    snap = economy.public_snapshot("c", market_id="open-stall")
    assert snap["markets"][0]["item_count"] == 23
    assert "aaa" not in {q["item_id"] for q in snap["quotes"]}
    for item in ("aaa", "nonexistent"):
        with pytest.raises(ActionContractError) as exc:
            resolve_action_references(engine, "c", actor_kind="character", actor_id="hero",
                capability_id="economy.interact", parameters=dict(action="quote", market_id="open-stall", item_id=item))
        assert exc.value.code == "ACTION_REFERENCE_NOT_AVAILABLE"
    before = engine.get_campaign("c")
    first = remote.get_state(query="purchase", page_size=16)
    assert first["selection"]["next_offset"] == 16
    second = remote.get_state(query="purchase", page_size=16, offset=16)
    text = "Could I purchase one Bilberry?"
    choice, = remote.get_state(query=text)["options"]
    assert choice in second["options"] and choice in local.suggest(text)
    assert choice["parameters"]["item_id"] == "berry-21"
    assert "Open Stall" in choice["label"]
    assert not remote.get_state(query="buy three Bilberry")["options"]
    assert not local.suggest("buy three Bilberry")
    proposal = dict(_binding(scene), capability=choice["capability"], parameters=choice["parameters"])
    pending = remote.stage_turn(proposal)
    assert local.refresh() == scene
    assert local.pending() == [pending]
    assert engine.get_campaign("c") == before
    with pytest.raises(PlayerError):
        remote.refresh()
    engine.set_inventory_item("c", "npc", "merchant", "berry-21", 0)
    fresh = local.refresh()
    assert fresh["session"] != scene["session"] and not local.pending()
    assert remote.get_receipt(pending["proposal_id"])["status"] == "stale"
    with pytest.raises(PlayerError):
        remote.stage_turn(proposal)
    assert remote.get_state(query=text)["options"] == []
    engine.set_inventory_item("c", "npc", "merchant", "berry-21", 5)
    local.refresh()
    updated = remote.get_state(query=text)
    staged = remote.stage_turn(dict(proposal, **_binding(updated)))
    receipt = local.approve(staged["proposal_id"])
    assert receipt["status"] == "completed"
    assert receipt == local.approve(staged["proposal_id"]) == remote.get_receipt(staged["proposal_id"])
    assert next(row for row in local.get_state()["inventory"] if row["item_id"] == "berry-21")["qty"] == 1


@pytest.mark.parametrize(("query", "label"), [
    ("Please mend the gate", "Repair gate"), ("Can I learn archery?", "Study Archery"),
    ("I want to hire Mira", "Recruit Mira"), ("Could I flee?", "Withdraw"),
    ("I would like to examine the stone", "Inspect stone"), ("Reap wheat", "Harvest wheat"),
    ("refuse quest", "Refuse mission"), ("fix boots", "Repair boots"),
])
def test_synonyms_preserve_all_matches_and_reject_unmentioned_targets(query, label):
    choices = [dict(label=label, parameters={"target_id": i}) for i in range(3)]
    assert rank_choices(query, choices) == choices
    assert rank_choices(query + " nowhere", choices) == []


def test_receipt_separates_private_state_from_display():
    summary, elapsed, detail = present(
        dict(capability="population.inspect", parameters={}),
        dict(result={"settlement": {"food": "scarce", "name": "unknown"}, "amount": 123}),
        dict(status="completed"), _public_outcome,
    )
    assert detail == {"settlement": {"food": "scarce"}} and elapsed == 0
    assert "scarce" in summary and "unknown" not in summary
    summary, elapsed, detail = present(
        dict(capability="player.crafting.interact", parameters={"action": "craft"}),
        dict(result={"quality": "scrap", "output": {"quantity": 2, "name": "shavings"}},
             action_time={"applied_minutes": 20}), dict(status="completed"), _public_outcome,
    )
    assert "Batch failed" in summary and "Recovered" in summary and elapsed == 20
