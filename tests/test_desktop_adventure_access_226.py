"""Exercise published adventure choices through local desktop approval."""

import json

from fastapi.testclient import TestClient

import app as api
from standalone_player import PlayerSession, _binding
from test_c2_combat_discovery import _turn_result
from test_commission_delivery import _desktop
from test_equipment_kernel import _world as equipment_world
from test_player_equipment_lifecycle import _world as maintenance_world
from test_player_wilderness import _engine as wilderness_world
from world_engine.equipment import EquipmentKernel
from world_engine.world_systems import WorldSystemsKernel


def _engine(tmp_path):
    engine = wilderness_world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    return engine


def _published(session, capability, **selectors):
    return [row for row in session.get_state()["options"] if row["capability"] == capability
            and all(row["parameters"].get(key) == value for key, value in selectors.items())]


def _proposal(session, option):
    return dict(_binding(session.get_state()), capability=option["capability"], parameters=option["parameters"])


def _play(session, option):
    receipt = session.play_local(_proposal(session, option))
    assert receipt["status"] == "completed", receipt
    return receipt


def test_desktop_tactical_move_is_visible_legal_and_approved_once(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "opponent", "Opponent", location="woods", hp=10, max_hp=10, stats={"dex_mod": -20})
    engine.start_combat(
        "c", "grid", "woods", [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "opponent"}],
        positions=[{"kind": "character", "id": "hero", "x": 0, "y": 0},
                   {"kind": "npc", "id": "opponent", "x": 1, "y": 1}],
        terrain=[{"x": 1, "y": 0, "kind": "mud", "difficult": True},
                 {"x": 0, "y": 1, "kind": "wall", "blocks_los": True}],
    )
    before = engine.get_campaign("c")
    session, _ = _desktop(engine, tmp_path, monkeypatch)
    move, = _published(session, "rules.generic", operation="move")
    assert move["parameters"]["payload"] == {"combat_id": "grid", "path": [{"x": 1, "y": 0}]}
    assert "2 movement" in move["label"]
    bridge = PlayerSession(bridge=True)
    pending = bridge.stage_turn(_proposal(session, move))
    assert engine.get_campaign("c") == before
    receipt = session.approve(pending["proposal_id"])
    assert receipt["status"] == "completed" and receipt["minutes"] == 0
    assert session.approve(pending["proposal_id"]) == receipt
    assert bridge.get_receipt(pending["proposal_id"]) == receipt
    with engine._db() as db:
        movement = db.execute("SELECT movement_remaining FROM rule_turn_state WHERE campaign_id='c' "
                              "AND combat_id='grid' AND actor_kind='character' AND actor_id='hero'").fetchone()[0]
    assert movement == 4
    assert engine.get_campaign("c")["world_time"] == before["world_time"]


def test_desktop_death_save_uses_only_the_downed_controlled_character(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    engine.set_simulation_seed("c", 700)
    engine.apply_hp_delta("c", "character", "hero", -10, "isolated death save setup")
    session, _ = _desktop(engine, tmp_path, monkeypatch)
    save, = _published(session, "rules.generic", operation="death_save")
    assert set(save["parameters"]) == {"operation", "payload"}
    receipt = _play(session, save)
    assert receipt["minutes"] == 0
    assert sum(event["event_type"] == "death_save" for event in engine.recent_events("c", 30)) == 1


def test_desktop_reaches_owned_equipment_and_tracks_use_and_maintenance(tmp_path, monkeypatch):
    engine = maintenance_world(tmp_path)
    equipment = EquipmentKernel(engine)
    for item in ("device", "repair-kit", "energy-cell"):
        engine.set_inventory_item("c", "character", "hero", item, 1)
    engine.save_item_def("c", "hidden-gear", "Secret Gear", metadata={"hidden": True})
    engine.set_inventory_item("c", "character", "hero", "hidden-gear", 1)
    equipment.define_item_profile("c", "hidden-gear", slot_requirements={"hands": 1})
    session, _ = _desktop(engine, tmp_path, monkeypatch)
    equip, = _published(session, "equipment.interact", action="equip", item_id="device")
    assert "hidden-gear" not in json.dumps(_published(session, "equipment.interact"))
    assert not _published(session, "equipment.interact", action="use")
    _play(session, equip)
    use, = _published(session, "equipment.interact", action="use", item_id="device")
    _play(session, use)
    unequip, = _published(session, "equipment.interact", action="unequip")
    _play(session, unequip)
    repair, = _published(session, "equipment.interact", action="repair")
    assert repair["parameters"]["service_id"] == "smithy"
    assert "5 min" in repair["label"]
    assert _published(session, "equipment.interact", action="recharge")
    _play(session, repair)
    cancel, = _published(session, "equipment.interact", action="cancel_maintenance")
    _play(session, cancel)
    assert not _published(session, "equipment.interact", action="cancel_maintenance")


def test_desktop_previews_visible_map_portals_and_commits_only_visible_environment_targets(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    for map_id, metadata in [("camp", {}), ("meadow", {}), ("hidden-map", {"visibility": "secret"})]:
        engine.world_systems_dispatch("save_map", "c", {
            "map_id": map_id, "name": map_id.title(), "scope_type": "location", "scope_id": "woods",
            "bounds": {"min_x": 0, "max_x": 2, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0},
            "default_walkable": True, "metadata": metadata,
        })
    maps = WorldSystemsKernel(engine)
    maps.save_portal("c", "trail", "camp", (2, 0, 0), "meadow", (0, 0, 0), bidirectional=False)
    maps.save_portal("c", "hidden-trail", "camp", (1, 0, 0), "hidden-map", (0, 0, 0))
    for x, terrain, state in [(0, "dry hay", {}), (1, "hidden hay", {"visibility": "secret"})]:
        engine.world_systems_dispatch("save_tile", "c", {
            "map_id": "camp", "x": x, "y": 0, "z": 0, "terrain": terrain,
            "walkable": True, "terrain_hp": 25, "state": state,
        })
    for item in ("torch", "water_bucket"):
        engine.save_item_def("c", item, item.title(), tags=["tool"])
        engine.set_inventory_item("c", "character", "hero", item, 1)
    session, _ = _desktop(engine, tmp_path, monkeypatch)
    preview, = _published(session, "space.route", mode="map")
    assert preview["parameters"]["start"]["x"] == 2 and preview["parameters"]["goal"]["map_id"] == "meadow"
    assert _play(session, preview)["minutes"] == 0
    assert engine.get_character("c", "hero")["location"] == "woods"
    ignite, = _published(session, "environment.interact", action="ignite")
    assert ignite["parameters"]["target"]["x"] == 0 and ignite["parameters"]["source"]["item_id"] == "torch"
    assert _play(session, ignite)["minutes"] == 10
    douse, = _published(session, "environment.interact", action="douse")
    assert douse["parameters"]["target"] == ignite["parameters"]["target"]
    assert _play(session, douse)["minutes"] == 10


def test_desktop_visual_reference_names_only_current_visible_subjects(tmp_path, monkeypatch):
    engine, _ = equipment_world(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.upsert_npc("c", "visitor", "Visitor", location="home", importance="major")
    engine.upsert_npc("c", "canary", "Hidden Canary", location="home", importance="major", stats={"hidden": True})
    session, _ = _desktop(engine, tmp_path, monkeypatch)
    portrait, = [option for option in _published(session, "visual.cue", trigger_type="npc_reference")
                 if option["parameters"]["entity_id"] == "visitor"]
    assert "canary" not in json.dumps(_published(session, "visual.cue"))
    assert _play(session, portrait)["minutes"] == 0


def test_public_environment_visibility_matches_desktop_for_hidden_and_missing_targets(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    engine.start_scene("c", "camp-scene", "woods")
    for feature, state in (("open-feature", {}), ("hidden-feature", {"hidden": True}),
                           ("private-feature", {"player_object": {"visibility": "private"}})):
        engine.set_scene_feature("c", "camp-scene", feature, kind="timber", state=state)
    engine.world_systems_dispatch("save_map", "c", {
        "map_id": "camp", "name": "Camp", "scope_type": "location", "scope_id": "woods",
        "bounds": {"min_x": 0, "max_x": 2, "min_y": 0, "max_y": 0, "min_z": 0, "max_z": 0},
    })
    for x, state in ((0, {}), (1, {"private": True})):
        engine.world_systems_dispatch("save_tile", "c", {
            "map_id": "camp", "x": x, "y": 0, "z": 0, "terrain": "timber", "terrain_hp": 12, "state": state,
        })
    engine.configure_narrative("c", mode="enforce")
    monkeypatch.setattr(api, "engine", engine)
    monkeypatch.setattr(api, "_pbem_policy_enabled", lambda: False)
    api_key = "isolated-adventure-visibility-2026"
    monkeypatch.setenv("WORLD_ENGINE_API_KEY", api_key)
    before = engine.get_campaign("c")

    feature = {"type": "scene_feature", "scene_id": "camp-scene"}
    tile = {"type": "tile", "map_id": "camp", "y": 0, "z": 0}
    targets = [(True, dict(feature, id="open-feature")), (True, dict(tile, x=0)),
               (False, dict(feature, id="hidden-feature")), (False, dict(feature, id="private-feature")),
               (False, dict(feature, id="missing-feature")), (False, dict(tile, x=1)), (False, dict(tile, x=2))]
    errors = []
    with TestClient(api.app) as client:
        for index, (visible, target) in enumerate(targets):
            response = client.post("/api/turn", headers={"Authorization": f"Bearer {api_key}"}, json={
                "campaign_id": "c", "actor_kind": "character", "actor_id": "hero", "mode": "execute",
                "idempotency_key": f"environment-visibility-{index}",
                "intents": [{"capability": "environment.interact", "parameters": {"action": "inspect", "target": target}}],
            })
            assert response.status_code == 200, response.text
            step, = _turn_result(response.json())["steps"]
            if visible:
                assert step["status"] == "completed"
            else:
                assert step["status"] == "rejected_by_action_boundary"
                assert step["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
                errors.append(step["error"])
    assert errors and all(error == errors[0] for error in errors)
    assert engine.get_campaign("c") == before
    session, _ = _desktop(engine, tmp_path, monkeypatch)
    tiles = [row["parameters"]["target"] for row in _published(session, "environment.interact", action="inspect")
             if row["parameters"]["target"]["type"] == "tile"]
    assert tiles == [dict(tile, x=0)]
