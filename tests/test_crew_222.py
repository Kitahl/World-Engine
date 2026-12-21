"""Crewed crossings spend agreed party supplies in the travel transaction."""

from datetime import datetime, timedelta

from standalone_options import travel_options
from test_party_logistics import _guide, _offer, _perform, _setup
from test_player_companion_duties import _balance, _turn
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.party_logistics import carried_supplies_db
from world_engine.spatial import preview_actor_travel


TERMS = _offer(id="sail", crew_ship_id="cutter", carry_items=["bread", "rope"], carry_limit=8)
SAIL = {"destination": "road", "pace": "ship", "accepted_toll_gp": 1}


def _vessel(tmp_path):
    e = _setup(tmp_path, TERMS)
    e.save_item_def("c", "cutter", "Cutter", metadata={"ship_operations": {
        "crew_min": 1, "ration_item": "bread", "equipment_item": "rope", "maintenance_item": "pitch",
    }})
    e.save_item_def("c", "rope", "Rope")
    e.save_item_def("c", "pitch", "Pitch")
    for item in ("cutter", "rope", "pitch"):
        e.set_inventory_item("c", "character", "hero", item, 1)
    e.save_location_link("c", "square", "road", 1, metadata={
        "travel_modes_only": True, "route_kind": "sea",
        "travel_modes": [{"mode": "ship", "item_id": "cutter", "fare_gp": 1}],
    })
    return e


def _share(e, item):
    params = dict(action="share_supply", npc_id="guide", item_id=item, qty=1)
    assert _turn(e, params, "give-" + item)["status"] == "completed"


def _state(e):
    with e._db() as db:
        quantities = tuple(EconomyKernel(e)._inventory_qty_db(db, "c", kind, owner, item)
                           for kind, owner, item in (("character", "hero", "pitch"),
                                                     ("npc", "guide", "bread"),
                                                     ("npc", "guide", "rope")))
        carried = carried_supplies_db(db, "c", "hero", "guide")
    return (datetime.fromisoformat(e.get_campaign("c")["world_time"]),
            e.get_character("c", "hero")["location"], e.get_actor("c", "npc", "guide")["location"],
            _balance(e, "character", "hero"), _balance(e, "npc", "guide"),
            _balance(e, "location", "road"), quantities, carried)


def _deny(e, key):
    before = _state(e)
    assert not preview_actor_travel(e, "c", "character", "hero", "road")["travel_supported"]
    assert _turn(e, SAIL, key, capability="actor.move")["status"] != "completed"
    assert _state(e) == before


def test_paid_crew_complete_crossing_and_reopen(tmp_path):
    e = _vessel(tmp_path)
    _deny(e, "no-consent")
    hired = _perform(e, "negotiate_terms", "crew")
    assert hired["wage_paid"] == 2 and hired["logistics"]["crew_ship_id"] == "cutter"
    _share(e, "rope")
    _deny(e, "no-entrusted-ration")
    _share(e, "bread")
    e.set_inventory_item("c", "character", "hero", "pitch", 0)
    _deny(e, "no-upkeep")
    e.set_inventory_item("c", "character", "hero", "pitch", 1)
    before = _state(e)
    assert before[3:7] == (8, 2, 0, (1, 4, 1))
    choice, = travel_options(e, "c", "hero", "square", [dict(destination_id="road", destination_name="Port")], [])
    assert choice["parameters"] == SAIL and "1 bread" in choice["label"] and "1 pitch" in choice["label"]
    q = preview_actor_travel(e, "c", "character", "hero", "road")
    assert _state(e) == before
    move = _turn(e, SAIL, "sail", capability="actor.move")
    assert move["status"] == "completed", move.get("steps")
    voyage = move["steps"][0]["result"]["journey"]["ship_operations"]
    assert voyage == q["pace_options"][0]["ship_operations"] == {
        "crew_count": 1, "ration_item": "bread", "rations_used": 1, "equipment_item": "rope",
        "maintenance_item": "pitch", "maintenance_used": 1,
    }
    after = (before[0] + timedelta(minutes=45), "road", "road", 7, 2, 1,
             (0, 3, 1), [{"item_id": "rope", "qty": 1}])
    e = WorldEngine(e.db_path)
    assert _state(e) == after
    assert _turn(e, SAIL, "sail", capability="actor.move")["idempotent_replay"]
    assert _state(e) == after
    assert not preview_actor_travel(e, "c", "character", "hero", "square")["travel_supported"]


def test_revoked_consent_and_lost_crew_roll_back(tmp_path, monkeypatch):
    from world_engine.player_companions import PlayerCompanionKernel

    e = _vessel(tmp_path)
    _perform(e, "negotiate_terms", "crew")
    _share(e, "bread")
    _deny(e, "missing-gear")
    _share(e, "rope")
    _guide(e, [])
    _deny(e, "revoked")
    _guide(e, [TERMS])
    assert preview_actor_travel(e, "c", "character", "hero", "road")["travel_supported"]
    before = _state(e)
    monkeypatch.setattr(PlayerCompanionKernel, "follow_actor_move_db", lambda *a, **kw: [])
    assert _turn(e, SAIL, "stranded", capability="actor.move")["status"] != "completed"
    assert _state(e) == before
