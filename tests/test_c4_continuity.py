"""Compare one explicit body across creation, player control and independent decisions."""

import json
from datetime import datetime, timedelta, timezone

import pytest
import test_c4_player
import test_spatial_setup_recovery
from test_c3_starts import _choose
from test_c4_player import WILDERNESS, _behaviors, _start

import app as api
from standalone_player import PlayerSession
from world_engine import WorldEngine
from world_engine.creature_policy import bind_db, validate_profile, view_db
from world_engine.item_policies import ItemPolicyKernel

profile = test_spatial_setup_recovery.profile
player = test_c4_player.player

CRAB = {
    "species": "reed_crab",
    "body_tags": ["crustacean"],
    "manipulators": {"claw": 2},
    "slot_capacities": {"shell": 1},
    "terrain": ["water"],
    "shelter_tags": ["crevice"],
    "diet": {"accepted_item_tags": ["algae"]},
    "carry_limit": 2,
    "cache_limit": 1,
    "thermal_tolerance": 100,
    "scent_range": 0,
    "pack_enabled": False,
    "reproduce": False,
    "age_hours": 500,
    "wean_hours": 48,
    "mature_hours": 215,
    "old_hours": 5400,
    "lifespan_hours": 6200,
    "gestation_hours": 80,
    "hunger": 80,
    "thirst": 15,
    "fatigue": 7,
}
START = datetime(2020, 1, 1, tzinfo=timezone.utc)
ACTORS = (("character", "hero"), ("npc", "wild"))


def _read(engine, cid, kind, aid):
    with engine._db() as db:
        key = (cid, kind, aid)
        raw = db.execute("""SELECT profile_json FROM creature_state
                           WHERE campaign_id=? AND actor_kind=? AND actor_id=?""", key).fetchone()
        assert json.loads(raw[0]) == validate_profile(CRAB)
        items = ItemPolicyKernel(engine).get_item_actor_profile_db(db, *key)
        assert items["enabled"]
        for field in ("body_tags", "diet", "manipulators", "slot_capacities"):
            assert items[field] == CRAB[field]
        return view_db(engine, db, *key)


def test_generated_custom_profile_follows_selected_save(profile, player):
    playable = _start(player, **CRAB)
    first = _read(profile, playable["campaign_id"], "character", playable["actor_id"])
    assert not playable["balances"] and not playable["inventory"]
    observed = _start(player, observer=True, **CRAB)
    assert observed["save_slot_id"] != playable["save_slot_id"]
    assert "creature" not in observed and not _behaviors(observed)
    wild = _read(profile, observed["campaign_id"], "npc", "adventure__creature_1")
    for field in ("species", "stage", "age_hours", "carry_limit", "cache_limit", "hunger", "thirst", "fatigue"):
        assert first[field] == wild[field]
    assert not first["delegated"] and not wild["delegated"]
    for view in (first, wild):
        assert {"forage", "drink", "carry", "shelter"} <= {c["action"] for c in view["choices"]}
    resumed = PlayerSession().resume(playable["save_slot_id"])
    assert resumed["creature"] == first
    assert resumed["actor_id"] == playable["actor_id"]
    assert resumed["world_time"] == playable["world_time"]


def test_pre_creature_save_migration_does_not_promote_labels(tmp_path):
    """Synthetic older save with ordinary actor rows and no individual-creature tables."""
    path = tmp_path / "pre-creature.sqlite3"
    old = WorldEngine(path)
    old.ensure_campaign("c", "Earlier campaign", START.isoformat())
    old.upsert_location("c", "pool", "Pool")
    old.upsert_character("c", "hero", "Traveler", location="pool", notes={"ancestry": "dog"})
    old.upsert_npc("c", "wild", "Dog", location="pool", stats={"wilderness_creature": True})
    slot = old.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    before = [old.get_actor("c", *actor) for actor in ACTORS]
    with old._write_db() as db:
        assert not db.execute("SELECT 1 FROM creature_state").fetchone()
        db.execute("DROP TABLE creature_decisions")
        db.execute("DROP TABLE creature_cache")
        db.execute("DROP TABLE creature_signs")
        db.execute("DROP TABLE creature_state")
        db.execute("PRAGMA user_version=31")
    restored = WorldEngine(path)
    assert restored.get_active_save_slot()["slot_id"] == slot["slot_id"]
    assert [restored.get_actor("c", *actor) for actor in ACTORS] == before
    with restored._db() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == restored.SCHEMA_VERSION
        assert all(view_db(restored, db, "c", *actor) is None for actor in ACTORS)
    restored.advance_world("c", 60, "Ordinary time")
    with restored._db() as db:
        assert not db.execute("SELECT 1 FROM creature_decisions").fetchone()


def _pair(engine):
    engine.ensure_campaign("c", "Reed pools", START.isoformat())
    engine.set_simulation_seed("c", 817)
    for place in ("pool", "lake"):
        engine.upsert_location("c", place, place, state={"creature_terrain": "water"})
    engine.save_location_link("c", "pool", "lake", 2.25, metadata={"creature_terrain": "water"})
    engine.upsert_character("c", "hero", "A", location="pool", hp=8, max_hp=8)
    engine.upsert_npc("c", "wild", "B", location="pool", hp=8, max_hp=8)
    with engine._write_db() as db:
        for kind, aid in ACTORS:
            bind_db(engine, db, "c", kind, aid, CRAB)
    return engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)["slot_id"]


def _migrate(engine, tmp_path, monkeypatch):
    """Exercise the real additive profile migration on a synthetic partial upgrade."""
    assert engine.db_path.parent == tmp_path
    with engine._write_db() as db:
        assert not db.execute("SELECT 1 FROM item_actor_profiles WHERE carrying_capacity_l IS NOT NULL").fetchone()
        db.execute("ALTER TABLE item_actor_profiles DROP COLUMN carrying_capacity_l")
        db.execute("PRAGMA user_version=31")
        assert "carrying_capacity_l" not in {r[1] for r in db.execute("PRAGMA table_info(item_actor_profiles)")}
    restored = WorldEngine(engine.db_path)
    monkeypatch.setattr(api, "engine", restored)
    with restored._db() as db:
        assert "carrying_capacity_l" in {r[1] for r in db.execute("PRAGMA table_info(item_actor_profiles)")}
        assert db.execute("PRAGMA user_version").fetchone()[0] == restored.SCHEMA_VERSION
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    return restored


def _assert_matched(engine, elapsed, place, remaining):
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) == START + timedelta(hours=elapsed)
    for kind, aid in ACTORS:
        body = _read(engine, "c", kind, aid)
        assert engine.get_actor("c", kind, aid)["location"] == place
        assert body["age_hours"] == CRAB["age_hours"] + elapsed
        assert body["hunger"] == CRAB["hunger"] + elapsed * 2
        assert body["thirst"] == CRAB["thirst"] + elapsed * 3
        assert body["fatigue"] == CRAB["fatigue"] + elapsed * 2 + (3 if place == "lake" else 0)
        expected = {"action": "explore", "remaining_hours": remaining} if remaining else None
        assert body["travel"] == expected


@pytest.mark.parametrize("controller", ["desktop", "delegate", "public"])
@pytest.mark.parametrize("changed", [False, True], ids=["arrive", "interrupt"])
def test_same_route_charge_and_invalidation(profile, player, tmp_path, monkeypatch, controller, changed):
    slot = _pair(profile)
    scene = player.resume(slot)
    choice = _behaviors(scene)["explore"]
    if controller == "delegate":
        player.set_chatgpt_enabled(False)
        delegated = player.set_creature_delegation(scene, True)
        assert player.watch_step(delegated)["minutes"] == 60
    elif controller == "desktop":
        receipt = _choose(player, scene, choice)
        assert (receipt["status"], receipt["minutes"]) == ("completed", 60)
    else:
        request = {"capability": WILDERNESS, "parameters": choice["parameters"]}
        turn = profile.resolve_turn("c", actor_kind="character", actor_id="hero",
                                    intents=[request], enforce_pbem=True, idempotency_key="start-travel")
        assert turn["status"] == "completed", turn
        assert turn["steps"][0]["action_time"]["applied_minutes"] == 60
    _assert_matched(profile, 1, "pool", 2)
    engine = _migrate(profile, tmp_path, monkeypatch)
    _assert_matched(engine, 1, "pool", 2)
    with engine._db() as db:
        decisions = db.execute("SELECT actor_id,controller,action,target FROM creature_decisions ORDER BY actor_id")
        assert [tuple(r) for r in decisions] == [
            ("hero", "delegate" if controller == "delegate" else "player", "explore", "lake"),
            ("wild", "npc", "explore", "lake"),
        ]
    if changed:
        # Same endpoints and same rounded hour count. Exact link cost changed.
        engine.save_location_link("c", "pool", "lake", 2.75, metadata={"creature_terrain": "water"})
    reopened = PlayerSession()
    reopened.set_chatgpt_enabled(False)
    again = reopened.resume(slot)
    assert again["creature"]["delegated"] == (controller == "delegate")
    step = reopened.watch_step(again)
    assert step["minutes"] == 60
    if changed:
        _assert_matched(engine, 2, "pool", 0)
        for kind, aid in ACTORS:
            assert _read(engine, "c", kind, aid)["last_action"] == "interrupted"
    else:
        _assert_matched(engine, 2, "pool", 1)
        assert reopened.watch_step(step["state"])["minutes"] == 60
        _assert_matched(engine, 3, "lake", 0)
