"""A timed wait and a rules rest have different consequences."""

from datetime import datetime, timedelta

from standalone_player import PlayerSession, _binding, _public_outcome
from standalone_presentation import receipt_text
from standalone_receipts import present
from test_action_proposals import _world
from test_commission_delivery import _desktop
from test_emergent_activity_interruptions import _chance_interrupt
from world_engine.action_proposals import propose_actions


def _rests(options):
    return [o for o in options if o["capability"] == "rules.generic" and o["parameters"].get("operation") == "rest"]


def _proposal(scene, option):
    return dict(_binding(scene), capability=option["capability"], parameters=option["parameters"])


def test_rest_selects_the_same_offer_by_menu_text_and_bridge_and_recovers_once(tmp_path, monkeypatch):
    engine = _world(tmp_path / "rest.sqlite3")
    engine.upsert_character("c", "hero", "Hero", location="square", hp=3, max_hp=10)
    engine.upsert_location("c", "sleep", "Sleep")
    engine.save_location_link("c", "square", "sleep", 1)
    for actor, key, policy in (("hero", "focus", "short_rest"), ("hero", "magic", "long_rest"),
                               ("hero", "spent", "never"), ("other", "private-canary", "long_rest")):
        engine.rules_dispatch("set_resource", "c", {
            "actor_kind": "character", "actor_id": actor, "resource_key": key, "current": 1,
            "maximum": 5, "recovery": policy, "recovery_amount": 2,
        })
    player, initial = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    before = engine.get_campaign("c")
    choices = _rests(initial["options"])
    short, long = choices
    for query in ("rest", "sleep", "go to sleep"):
        page = bridge.get_state(query=query, page_size=1)
        assert page["options"] == [short] and page["selection"]["total"] == 2
        assert "Ask" in page["selection"]["next_step"]
        assert bridge.get_state(query=query, page_size=1, offset=1)["options"] == [long]
        assert player.suggest(query) == choices
        assert propose_actions(engine, "c", "hero", query)["candidates"] == choices
    for query, choice, minutes in (("Could I take a short rest?", short, 60), ("long rest", long, 480)):
        assert player.suggest(query) == [choice]
        assert propose_actions(engine, "c", "hero", query)["candidates"] == [choice]
        page = bridge.get_state(query=query)
        assert page["options"] == [choice]
        detail, = page["option_details"]
        assert detail["time"] == f"{minutes} min" and detail["target"] == "Your character"
        assert "combat" in detail["prerequisites"] and "hit dice" in detail["cost"]
    for text in ("do not rest", "sleep for two hours", "take a short rest for 3 minutes"):
        assert not _rests(player.suggest(text)) and not bridge.get_state(query=text)["options"]
        assert not _rests(propose_actions(engine, "c", "hero", text)["candidates"])
    pending = bridge.stage_turn(_proposal(initial, short))
    assert player.get_state() == initial and engine.get_campaign("c") == before
    receipt = player.approve(pending["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == 60
    assert receipt == player.approve(pending["proposal_id"]) == bridge.get_receipt(pending["proposal_id"])
    assert receipt["result"]["resources_recovered"] == [{"resource": "focus", "old": 1, "new": 3}]
    assert "Short rest completed" in receipt["summary"] and player.get_state()["hp"] == 3
    final = player.play_local(_proposal(player.get_state(), long))
    assert final["status"] == "completed" and final["minutes"] == 480
    assert final["result"]["healed"] == 7 and "Recovered 7 HP" in final["summary"]
    assert final["result"]["resources_recovered"] == [
        {"resource": "focus", "old": 3, "new": 5}, {"resource": "magic", "old": 1, "new": 3},
    ]
    assert "private-canary" not in str(final) and "spent" not in str(final["result"])
    after = player.get_state()
    assert after["hp"] == 10
    assert datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(initial["world_time"]) == timedelta(hours=9)


def test_rest_is_not_offered_in_combat_or_during_interrupted_activity(tmp_path, monkeypatch):
    engine = _world(tmp_path / "blocked.sqlite3")
    _chance_interrupt(engine, region="square")
    player, scene = _desktop(engine, tmp_path, monkeypatch)
    assert len(_rests(scene["options"])) == 2
    wait, = player.suggest("wait 2 hours")
    receipt = player.play_local(_proposal(scene, wait))
    assert receipt["minutes"] == 60 and player.get_state()["watch_hold"]

    def blocked():
        assert not _rests(player.get_state()["options"])
        assert not _rests(player.suggest("short rest"))
        assert not _rests(propose_actions(engine, "c", "hero", "sleep")["candidates"])

    blocked()
    interrupted = player.get_state()
    cancel = next(o for o in interrupted["options"] if o["capability"] == "world.advance"
                  and o["parameters"]["minutes"] == 0)
    assert player.play_local(_proposal(interrupted, cancel))["status"] == "completed"
    assert len(_rests(player.get_state()["options"])) == 2
    engine.start_combat("c", "fight", "square", [{"kind": "character", "id": "hero"},
                                                     {"kind": "npc", "id": "guide"}])
    player.refresh()
    blocked()


def test_failed_recovery_keeps_elapsed_time_and_hides_internal_reactions():
    summary, minutes, detail = present(
        {"capability": "rules.generic", "parameters": {"operation": "rest", "payload": {"rest_type": "long"}}},
        {"result": {"completed": False, "rest_type": "long", "reactions": {"private": "secret"}},
         "action_time": {"applied_minutes": 480}},
        {"status": "completed"}, _public_outcome,
    )
    assert minutes == 480 and "ended without recovery" in summary and "secret" not in str(detail)
    assert receipt_text(dict(status="completed", summary=summary, result=detail)).startswith("Attempt failed")
