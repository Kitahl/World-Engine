"""Look for work after a real journey without giving the player priority."""

from standalone_player import PlayerSession
from test_c3_remote_start import WORK, _pick, _play, _work
from test_spatial_setup_recovery import _setup, profile


def test_reach_nearby_employer_and_keep_earned_pay(profile):
    player = PlayerSession()
    setup = _setup("forest")
    scene = player.new_game("Nearby work", "", "Rin", setup=setup, origin={"circumstance": "poor"})
    assert scene["balances"]["gp"] == 1
    home = scene["location_id"]
    _pick(scene, WORK, action="work_shift")
    roads = [item for item in scene["exits"] if item["travel_hours"] > 0]
    road = min(roads, key=lambda item: (item["travel_hours"], item["destination_id"]))
    walk = _pick(scene, "actor.move", destination=road["destination_id"], pace="walk")
    request = f"Can I go on foot to {road['destination_name']}?"
    local, = player.suggest(request)
    page = PlayerSession(bridge=True).get_state(query=request)
    assert page["options"] == [local] and local["parameters"] == walk
    assert player.get_state() == scene and not player.pending()
    travel, scene = _play(player, scene, "actor.move", walk)
    assert scene["location_id"] == road["destination_id"] != home
    before = scene["balances"]["gp"]
    work, scene = _work(player, profile, scene)
    print("Journey", travel["minutes"], "work", work, "balance", before, scene["balances"]["gp"])
    assert work["status"] == "completed"
    assert work["wage_gp"] > 0 and scene["balances"]["gp"] == before + work["wage_gp"]
    resumed = PlayerSession().resume(scene["save_slot_id"])
    for field in ("location_id", "actor_id", "balances", "world_time", "expected_revision"):
        assert resumed[field] == scene[field]
