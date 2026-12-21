"""Player context must not publish private stock or another character's ledger."""

import json

import pytest

from test_action_proposals import _world
from world_engine.desktop import DesktopProjectionKernel
from world_engine.player_discovery import PlayerDiscoveryError, PlayerDiscoveryKernel


def test_public_ledger_filters_before_actor_and_local_character_context(tmp_path, monkeypatch):
    engine = _world(tmp_path / "ledger.sqlite3")
    engine.upsert_character("c", "neighbor", "Neighbor", location="square")
    for item, owner, definition, stock in (
        ("visible-bread", "hero", {}, {"private_note": "author-only"}),
        ("secret-definition", "hero", {"visibility": "private"}, {}),
        ("secret-stock", "hero", {}, {"hidden": True}),
        ("neighbor-stock", "neighbor", {}, {}),
    ):
        engine.save_item_def("c", item, item.title(), metadata=definition)
        engine.set_inventory_item("c", "character", owner, item, 2, metadata=stock)

    def trusted():
        return {c["id"]: c["inventory_ledger"] for c in engine.get_world_context("c", "square")["characters"]}

    before = trusted()
    assert {i["item_id"] for i in before["hero"]} == {"visible-bread", "secret-definition", "secret-stock"}
    assert before["neighbor"][0]["item_id"] == "neighbor-stock"
    response = engine.resolve_turn(
        "c", mode="context_only", actor_kind="character", actor_id="hero",
        enforce_pbem=True, max_context_chars=60000,
    )
    context = response["context_packet"]["context"]
    payloads = {row["kind"]: row["payload"] for tier in context.values() for row in tier}
    local = {c["id"]: c for c in payloads["local_characters"]}
    for character in (payloads["actor"], local["hero"]):
        assert [(i["item_id"], i["qty"]) for i in character["inventory_ledger"]] == [("visible-bread", 2)]
    assert not local["neighbor"].get("inventory_ledger") and not local["neighbor"].get("balances")
    packet = json.dumps(response).lower()
    markers = ("secret-definition", "secret-stock", "neighbor-stock", "author-only")
    leaks = [(row["item_id"], token) for tier in context.values() for row in tier
             for token in markers if token in str(row).lower()]
    assert not leaks, leaks
    assert all(token not in packet for token in markers)

    # Both hidden entries precede bread alphabetically. Only visible items count toward the limit.
    monkeypatch.setattr("world_engine.player_discovery.MAX_CANONICAL_OBSERVATIONS", 1)
    discovery = PlayerDiscoveryKernel(engine)
    targets = discovery.options("c", actor_id="hero")["targets"]
    assert "canonical:owned_item:visible-bread" in {row["target_id"] for row in targets}
    with engine._db() as db:
        for item in ("secret-definition", "secret-stock", "neighbor-stock", "missing"):
            with pytest.raises(PlayerDiscoveryError, match="^discovery target is unavailable$"):
                discovery.validate_references_db(db, "c", "hero", {
                    "action": "inspect", "target_id": f"canonical:owned_item:{item}",
                })
    assert trusted() == before and engine.get_character_sheet("c", "hero")["inventory_ledger"] == before["hero"]


def test_desktop_ledger_filters_names_before_projection_and_keeps_visible_stock(tmp_path):
    engine = _world(tmp_path / "desktop.sqlite3")
    engine.save_item_def("c", "secret-token", "Hidden Name", metadata={"hidden": True})
    engine.set_inventory_item("c", "character", "hero", "secret-token", 1)
    engine.save_item_def("c", "rope", "Rope")
    engine.set_inventory_item("c", "character", "hero", "rope", 2)
    desktop = DesktopProjectionKernel(engine, "c", "hero").snapshot()
    assert "Hidden Name" not in json.dumps(desktop) and "secret-token" not in json.dumps(desktop)
    assert desktop["inventory"] == [{"item_id": "rope", "name": "Rope", "qty": 2}]
