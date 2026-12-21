from test_social_lifecycle import _world, _turn, _inventory, CAPABILITY
from world_engine import WorldEngine
from standalone_options import local_options
import pytest


def _offer(engine, hours):
    engine.upsert_npc("c", "trader", "Trader", location="town", stats={"social_dc": 5, "social_offers": [
        {"id": "ration", "approach": "request_help", "item_id": "bread", "promise": {"due_hours": hours}},
    ]})


def _choices(engine):
    actions = local_options(engine, engine.get_active_save_slot(), [CAPABILITY], [], [])[0]
    return {o["label"].split()[0]: o["parameters"] for o in actions if o["label"].startswith(("Borrow ", "Return "))}


@pytest.mark.parametrize("late", [True, False])
def test_promise(tmp_path, late):
    e, _ = _world(tmp_path)
    e.save_item_def("c", "bread", "Bread")
    e.set_inventory_item("c", "npc", "trader", "bread", 2)
    _offer(e, True)
    assert not _choices(e)
    _offer(e, 3)
    old = _choices(e)["Borrow"]
    _offer(e, 2)
    assert _turn(e, "stale", **old)["status"] != "completed"
    borrow = _choices(e)["Borrow"]
    assert _turn(e, "plan", mode="plan", **borrow)["status"] == "planned"
    assert not _inventory(e, "character", "hero")
    for i in range(12):
        result = _turn(e, f"borrow{i}", **borrow)["steps"][0]["result"]
        if result["reaction"] == "promised":
            break
    assert result["outcome"]["promise_status"] == "promised"
    assert _inventory(e, "character", "hero") == {"bread": 1}
    assert "Borrow" not in _choices(e)
    if late:
        e.advance_world("c", 180, "Late payment")
    e = WorldEngine(e.db_path)
    repay = _choices(e)["Return"]
    assert _turn(e, "foreign", actor="other", **repay)["status"] != "completed"
    paid = _turn(e, "pay", **repay)
    assert paid["steps"][0]["result"]["reaction"] == ("returned_late" if late else "kept")
    assert _turn(e, "pay", **repay)["status"] in {"completed", "replayed"}
    assert _turn(e, "repeat", **repay)["status"] != "completed"
    assert not _inventory(e, "character", "hero")
    assert _inventory(e, "npc", "trader") == {"bread": 2}
    assert "Return" not in _choices(e)

