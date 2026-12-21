"""Travel requests select the same quotes from the desktop and bridge."""

from standalone_player import PlayerSession
from test_action_proposals import _world
from test_commission_delivery import _desktop
from world_engine.action_proposals import propose_actions


def test_desktop_and_bridge_keep_the_requested_pace(tmp_path, monkeypatch):
    engine = _world(tmp_path / "phrasing.sqlite3")
    engine.save_location_link("c", "square", "north-gate", 1, metadata={"travel_toll_gp": 2})
    engine.upsert_location("c", "mill", "Mill")
    engine.save_location_link("c", "square", "mill", 1)
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    gate = [choice for choice in scene["options"] if choice["capability"] == "actor.move"
            and choice["parameters"]["destination"] == "north-gate"]
    assert {choice["parameters"]["pace"] for choice in gate} == {"walk", "run", "cautious"}
    assert all(choice["parameters"]["accepted_toll_gp"] == 2 for choice in gate)

    for text, pace in (
        ("Could I make my way to North Gate?", None),
        ("Head for North Gate", None),
        ("Go to North Gate", None),
        ("Walk to North Gate", "walk"),
        ("Go on foot to North Gate", "walk"),
        ("Jog to North Gate", "run"),
        ("Go cautiously to North Gate", "cautious"),
    ):
        expected = [c for c in gate if pace is None or c["parameters"]["pace"] == pace]
        page = bridge.get_state(query=text)
        assert local.suggest(text) == page["options"] == expected
        assert page["selection"]["total"] == len(expected)
        assert all(d["target"] == "North Gate" and d["cost"] == "toll 2 gp"
                   for d in page["option_details"])

    for text in ("walk to North Gate through an unknown passage", "jog to Far Harbor"):
        assert local.suggest(text) == bridge.get_state(query=text)["options"] == []
    for choices in (local.suggest("run the mill"), bridge.get_state(query="run the mill")["options"]):
        assert all(choice["capability"] != "actor.move" for choice in choices)
    (mill,) = local.suggest("run to the mill")
    assert mill["parameters"]["destination"] == "mill" and mill["parameters"]["pace"] == "run"
    assert bridge.get_state(query="run to the mill")["options"] == [mill]
    assert any(choice["capability"] == "npc.dialogue.context"
               for choice in local.suggest("talk to Mira about weather"))
    assert not local.pending() and local.get_state() == scene


def test_late_exit_uses_the_same_pace_and_does_not_fall_back_to_other_routes(tmp_path, monkeypatch):
    engine = _world(tmp_path / "late-phrasing.sqlite3")
    for i in range(24):
        engine.upsert_location("c", f"arcade-{i}", f"Arcade {i}")
        engine.save_location_link("c", "square", f"arcade-{i}", 1)
    engine.upsert_location("c", "hill", "Rose Hill")
    engine.save_location_link("c", "square", "hill", 2, metadata={"travel_toll_gp": 3})
    engine.upsert_location("c", "free-hill", "Ash Hill")
    engine.save_location_link("c", "square", "free-hill", 2)
    engine.upsert_location("c", "secret", "Hidden Lane")
    engine.save_location_link("c", "square", "secret", 1, metadata={"hidden": True})
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    assert len(scene["exits"]) == 24 and not {"hill", "free-hill", "secret"}.intersection(
        exit["destination_id"] for exit in scene["exits"]
    )

    all_paces = local.suggest("make my way to Rose Hill")
    assert len(all_paces) == 3
    assert {o["parameters"]["pace"] for o in all_paces} == {"walk", "run", "cautious"}
    assert all(o["capability"] == "actor.move" and o["parameters"]["destination"] == "hill"
               and o["parameters"]["accepted_toll_gp"] == 3 for o in all_paces)
    for text, pace in (("go on foot to Rose Hill", "walk"), ("jog to Rose Hill", "run"),
                       ("go cautiously to Rose Hill", "cautious")):
        expected = [o for o in all_paces if o["parameters"]["pace"] == pace]
        public = propose_actions(engine, "c", "hero", text, capability_id="actor.move")
        assert local.suggest(text) == public["candidates"] == expected

    free = local.suggest("head for Ash Hill")
    assert len(free) == 3 and {o["parameters"]["pace"] for o in free} == {"walk", "run", "cautious"}
    assert all(o["parameters"]["destination"] == "free-hill" and " · Ash Hill · " in o["label"] for o in free)

    for text in ("go to Rose Hill through an unknown passage", "jog to Hidden Lane", "jog to Missing Lane"):
        assert local.suggest(text) == []
    assert not local.pending() and local.get_state() == scene
