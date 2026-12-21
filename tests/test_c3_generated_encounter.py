"""Start and play a duel using only published options in a freshly generated town."""

import json

import pytest

from standalone_player import PlayerSession
from standalone_receipts import present
from test_c3_starts import _choose
from test_living_expansion_bootstrap import setup_request
from test_spatial_setup_recovery import profile
from world_engine.rules import RulesKernel


def _attack(engine, cid, receipt, actor, target):
    # Verify the committed activity independently of the desktop's receipt text.
    with engine._db() as db:
        row, = db.execute(
            "SELECT actor_id,payload_json FROM events WHERE campaign_id=? AND event_type='rule_activity' "
            "AND revision>? AND revision<=?", (cid, receipt["revision_before"], receipt["revision_after"]),
        )
    activity = json.loads(row["payload_json"])
    assert row["actor_id"] == actor and activity["activity_type"] == "attack"
    result, = activity["results"]
    assert result["target"]["id"] == target
    assert result["spatial"]["distance_cells"] == 1
    damage = result.get("damage", {}).get("applied_total", 0)
    assert (damage > 0) == result["hit"]
    return activity["activity_id"], result["hit"], damage


def test_generated_duel_uses_owned_strikes_and_reopens(profile):
    player = PlayerSession()
    scene = player.new_game("Riverlands", "", "Ivo", setup=setup_request())
    cid, hero = scene["campaign_id"], scene["actor_id"]
    start = next(o for o in scene["options"] if o["capability"] == "combat.start"
                 and len(o["parameters"]["participants"]) == 2)
    opponent, = [p for p in start["parameters"]["participants"] if p["kind"] == "npc"]
    foe = opponent["id"]
    assert any(p["id"] == foe and p["name"] in start["label"] for p in scene["people"])
    fight = start["parameters"]["combat_id"]
    assert _choose(player, scene, start)["status"] == "completed"

    def advance():
        current = player.get_state()
        option, = [o for o in current["options"] if o["capability"] == "combat.next"
                   and o["parameters"]["combat_id"] == fight]
        receipt = _choose(player, current, option)
        assert receipt["status"] == "completed", receipt
        activity, hit, damage = _attack(profile, cid, receipt, foe, hero)
        owned = RulesKernel(profile).get_actor_rules(cid, "npc", foe)["activities"]
        assert any(row["id"] == activity and row["name"] == "Basic Unarmed Strike" for row in owned)
        response, = receipt["result"]["responses"]
        assert (response["status"], response["side"]) == ("responded", "opposition")
        assert (response["hit"], response["damage_applied"]) == (hit, damage)
        assert player.get_state()["hp"] == current["hp"] - damage
        assert profile.get_combat(cid, fight)["current_turn"]["id"] == hero
        return receipt

    # Initiative is rolled by the engine. Advance once to reach the player's
    # turn in either order, giving the opponent an opening turn if necessary.
    advance()
    current = player.get_state()
    strike, = [o for o in current["options"] if o["capability"] == "rules.generic"
               and o["parameters"].get("operation") == "resolve_activity"
               and o["parameters"]["payload"].get("targets") == [opponent]]
    assert "Basic Strike" in strike["label"]
    assert strike["parameters"]["payload"]["combat_id"] == fight
    hp = profile.get_npc(cid, foe)["hp"]
    assert hp > 8  # Even a critical hit with the starter's 1d4 leaves a reply.
    attack = _choose(player, current, strike)
    assert attack["status"] == "completed", attack
    activity, hit, damage = _attack(profile, cid, attack, hero, foe)
    assert activity == attack["result"]["activity_id"] == "living__basic_strike"
    assert attack["result"]["hit"] is hit
    if hit:
        assert attack["result"]["damage_applied"] == damage
        assert f"Your attack hit. Damage dealt · {damage}." in attack["summary"]
    else:
        assert "Your attack missed." in attack["summary"]
        assert "damage_applied" not in attack["result"]
    assert PlayerSession(bridge=True).get_receipt(attack["proposal_id"]) == attack
    assert profile.get_npc(cid, foe)["hp"] == hp - damage
    reply = advance()
    after = player.get_state()
    assert player.approve(reply["proposal_id"]) == reply
    reopened = PlayerSession().resume(scene["save_slot_id"])
    for key in ("campaign_id", "actor_id", "location_id", "hp", "world_time", "expected_revision"):
        assert reopened[key] == after[key]
    assert profile.get_npc(cid, foe)["hp"] == hp - damage
    assert strike in reopened["options"]
    assert "Combat is in progress" in reopened["scene"]


@pytest.mark.parametrize(("hit", "applied", "summary"), [
    (True, 2, "Your attack hit. Damage dealt · 2."),
    (True, 0, "Your attack hit. Damage dealt · 0."),
    (True, None, "Your attack hit."),
    (True, False, "Your attack hit."),
    (False, None, "Your attack missed."),
    (None, None, "Power resolved."),
])
def test_strike_feedback_only_uses_confirmed_public_outcomes(hit, applied, summary):
    target = {"kind": "npc", "id": "foe"}
    payload = {"activity_id": "strike", "combat_id": "duel", "targets": [target]}
    proposal = {"capability": "rules.generic", "parameters": {"operation": "resolve_activity", "payload": payload}}
    row = dict(hit=hit, target=dict(target, name="private"), attack={"natural": 17},
               damage={"applied_total": applied, "raw_total": 21, "new_hp": 4}, reactions={"private": True})
    result = dict(activity=dict(id="strike", activity_type="attack", targeting={"mode": "single"}),
                  results=[row], cancelled=False)

    def project():
        return present(proposal, {"result": result}, {"status": "completed"}, None)

    text, _, detail = project()
    assert text == summary
    assert ("hit" in detail) == (type(hit) is bool)
    assert ("damage_applied" in detail) == (type(applied) is int)
    assert not (detail.keys() - {"hit", "damage_applied", "activity_id", "healed", "effects",
                               "consumption", "cancelled"})
    assert "private" not in str(detail)
    row["target"]["id"] = "other"
    assert "hit" not in project()[2]
    row["target"]["id"] = "foe"
    result["cancelled"] = True
    assert project()[0] == "Power interrupted."
