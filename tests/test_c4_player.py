"""Generated saves and real desktop approvals, isolated from the user's profile."""

import json
import secrets
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

import standalone_player
from standalone_player import PlayerError, PlayerSession, _binding
from test_c3_starts import NORMAL_SEED, _choose
from test_spatial_setup_recovery import profile
from world_engine.environment import EnvironmentKernel

WILDERNESS = "player.wilderness.interact"


@pytest.fixture
def player(profile, monkeypatch):
    # Supply only the desktop seed. Preserve random session and proposal IDs.
    monkeypatch.setattr(standalone_player, "secrets", SimpleNamespace(
        token_hex=lambda n: NORMAL_SEED if n == 12 else secrets.token_hex(n)))
    return PlayerSession()


def _start(player, species="dog", *, observer=False, **traits):
    field = "wild_creature_profile" if observer else "creature_profile"
    return player.new_game("Valley", "A wooded river valley", "Reed",
                           setup={field: {"species": species, **traits}})


def _behaviors(scene):
    return {
        offer["parameters"]["behavior"]: offer for offer in scene["options"]
        if offer["capability"] == WILDERNESS and offer["parameters"].get("action") == "creature"
    }


def _decisions(engine, scene, kind="character"):
    with engine._db() as db:
        return [dict(row) for row in db.execute(
            """SELECT * FROM creature_decisions WHERE campaign_id=? AND actor_kind=?
                 AND (actor_kind='npc' OR actor_id=?) ORDER BY id""",
            (scene["campaign_id"], kind, scene["actor_id"]),
        )]


def _hour(before, after):
    assert datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(
        before["world_time"]) == timedelta(hours=1)
    assert (before["actor_id"], before["save_slot_id"]) == (after["actor_id"], after["save_slot_id"])


def _refuse(player, scene, capability, **parameters):
    # A filtered capability can fail at staging. A structurally valid action
    # on an ineligible body must still fail when it reaches the provider.
    attempt = {"capability": capability, "parameters": parameters}
    if capability not in scene["capabilities"]:
        with pytest.raises(PlayerError, match="capability"):
            _choose(player, scene, attempt)
    elif scene.get("creature"):
        with pytest.raises(PlayerError, match="creature action"):
            _choose(player, scene, attempt)
    else:
        receipt = _choose(player, scene, attempt)
        assert receipt["status"] in {"rejected", "failed"}, receipt
        assert not receipt.get("minutes")
    after = player.get_state()
    for field in ("actor_id", "world_time", "balances", "inventory", "creature"):
        assert after.get(field) == scene.get(field)
    assert not player.pending()
    return after


def test_creature_player_chooses_public_wilderness_action(profile, player):
    scene = _start(player)
    body = scene["creature"]
    assert body["alive"] and body["species"] == "dog" and not body["delegated"]
    assert not _decisions(profile, scene)
    assert any(o["capability"] == "world.advance" and o["parameters"] == {"minutes": 60}
               for o in scene["options"])
    assert not any(o["parameters"].get("action") in {"buy", "work_shift", "purchase"}
                   for o in scene["options"])
    choice = _behaviors(scene)["forage"]
    assert choice["capability"] == "player.wilderness.interact"
    assert choice["parameters"] == {"action": "creature", "behavior": "forage"}
    with profile._db() as db:
        stock = dict(db.execute("SELECT id,qty FROM resource_nodes WHERE campaign_id=? AND location_id=?",
                                (scene["campaign_id"], scene["location_id"])))
    receipt = _choose(player, scene, choice)
    assert (receipt["status"], receipt["minutes"]) == ("completed", 60), receipt
    after = player.get_state()
    _hour(scene, after)
    assert after["creature"]["hunger"] < body["hunger"]
    assert after["creature"]["age_hours"] == body["age_hours"] + 1
    event, = _decisions(profile, scene)
    assert (event["action"], event["controller"]) == ("forage", "player")
    assert json.loads(event["consequences_json"])["units"] == 1
    assert player.approve(receipt["proposal_id"]) == receipt
    assert _decisions(profile, scene) == [event]
    with profile._db() as db:
        node = db.execute(
            "SELECT qty,regen_per_day,season_mult_json FROM resource_nodes WHERE campaign_id=? AND id=?",
            (scene["campaign_id"], event["target"]),
        ).fetchone()
        season = EnvironmentKernel(profile).season_for_time_db(
            db, scene["campaign_id"], datetime.fromisoformat(after["world_time"]),
            scope_type="location", scope_id=scene["location_id"], fallback="summer",
        )
    # The server charges one hour after the meal. Local food regrows during it.
    regrowth = node["regen_per_day"] * json.loads(node["season_mult_json"]).get(season, 1) / 24
    assert node["qty"] == pytest.approx(stock[event["target"]] - 1 + regrowth)
    reopened = PlayerSession().resume(scene["save_slot_id"])
    assert reopened["creature"] == after["creature"]
    assert reopened["world_time"] == after["world_time"]


def test_watch_is_passive_until_local_delegation_and_revocation_survives_reopen(profile, player):
    scene = _start(player)
    with pytest.raises(PlayerError):
        player.set_creature_delegation(scene, True)
    with pytest.raises(PlayerError):
        PlayerSession(bridge=True).set_creature_delegation(scene, True)
    assert player.set_chatgpt_enabled(False) is False
    passive = player.watch_step(scene)
    assert passive["minutes"] == 60
    current = passive["state"]
    _hour(scene, current)
    assert current["creature"]["age_hours"] == scene["creature"]["age_hours"] + 1
    assert current["creature"]["delegated"] is False
    assert not _decisions(profile, scene) and _decisions(profile, scene, "npc")
    with pytest.raises(PlayerError):
        player.set_creature_delegation(scene, True)
    assert player.get_state() == current
    rest = _behaviors(current)["rest"]
    pending = player.stage_turn(dict(_binding(current), capability=WILDERNESS, parameters=rest["parameters"]))
    with pytest.raises(PlayerError, match="pending"):
        player.set_creature_delegation(current, True)
    assert player.pending() == [pending]
    player.reject(pending["proposal_id"])
    delegated = player.set_creature_delegation(current, True)
    assert delegated["creature"]["delegated"] and not _behaviors(delegated)
    assert delegated["world_time"] == current["world_time"]
    with pytest.raises(PlayerError):
        PlayerSession(bridge=True).set_creature_delegation(delegated, False)
    step = player.watch_step(delegated)
    assert step["minutes"] == 60
    active = step["state"]
    _hour(delegated, active)
    decision, = _decisions(profile, active)
    assert decision["controller"] == "delegate"
    assert decision["action"] == active["creature"]["last_action"]
    assert decision["reason"] == active["creature"]["reason"]
    with pytest.raises(PlayerError):
        player.set_creature_delegation(delegated, False)
    revoked = player.set_creature_delegation(active, False)
    assert not revoked["creature"]["delegated"] and _behaviors(revoked)
    assert active["world_time"] == revoked["world_time"]
    reopened = PlayerSession()
    resumed = reopened.resume(scene["save_slot_id"])
    assert resumed["creature"] == revoked["creature"]
    assert not reopened.chatgpt_enabled()
    tick = reopened.watch_step(resumed)
    _hour(resumed, tick["state"])
    assert _decisions(profile, scene) == [decision]


def test_human_observes_independent_deer_without_authority_to_control_them(profile, player):
    initial = _start(player, "deer", observer=True)
    assert not initial.get("creature") and not _behaviors(initial)
    assert any(row["species"] == "deer" for row in initial["wild_creatures"])
    assert not _decisions(profile, initial, "npc")
    player.set_chatgpt_enabled(False)
    with pytest.raises(PlayerError):
        player.set_creature_delegation(initial, True)
    before = _refuse(player, initial, WILDERNESS, action="creature", behavior="forage")
    tick = player.watch_step(before)
    assert tick["minutes"] == 60
    after = tick["state"]
    _hour(before, after)
    assert not _decisions(profile, after)
    events = _decisions(profile, after, "npc")
    assert events and all(row["controller"] == "npc" and row["reason"] for row in events)
    assert after["wild_creatures"] != before["wild_creatures"]
    assert all(set(row) == {"name", "species", "activity"} for row in after["wild_creatures"])


def test_custom_body_refuses_forged_human_and_unavailable_creature_actions(profile, player):
    scene = _start(player, "marsh_bird", body_tags=["avian"], manipulators={"beak": 1},
                   terrain=["land", "air"], diet={"accepted_item_tags": ["seeds"]},
                   carry_limit=0, cache_limit=0, pack_enabled=False, scent_range=0)
    assert scene["creature"]["species"] == "marsh_bird"
    assert "forage" in _behaviors(scene) and "carry" not in _behaviors(scene)
    scene = _refuse(player, scene, WILDERNESS, action="creature", behavior="carry")
    scene = _refuse(player, scene, WILDERNESS, action="observe")
    scene = _refuse(player, scene, "rules.check", skill="perception", dc=12)
    # Bypass presentation entirely. A direct public request still needs an
    # eligible body even when PBEM policy is switched off.
    rejected = profile.resolve_turn(
        scene["campaign_id"], actor_kind="character", actor_id=scene["actor_id"],
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key="forged-human-check",
        intents=[{"capability": "rules.check", "parameters": {"skill": "perception", "dc": 12}}],
    )
    assert rejected["steps"][0]["error"]["code"] == "ACTION_CAPABILITY_UNAVAILABLE"
    assert rejected["action_time"]["aggregate_applied_minutes"] == 0
    assert profile.get_campaign(scene["campaign_id"])["world_time"] == scene["world_time"]
    assert not _decisions(profile, scene)
    receipt = _choose(player, scene, _behaviors(scene)["rest"])
    assert (receipt["status"], receipt["minutes"]) == ("completed", 60)
    assert player.get_state()["creature"]["last_action"] == "rest"
