"""PBEM-off interactions still require a bound actor and visible local targets."""

import pytest

from test_c1_legacy_paths import _request
from test_c1_engine_safety import _read_state
from test_action_proposals import _world
from test_player_presentation_contract import _install_public_local_affordance
from test_public_crime_reporting import _world as _crime_world
from test_public_player_object_interactions import _object_state
from world_engine import WorldEngine
from world_engine.action_errors import ActionContractError
from world_engine.agency import AgencyKernel
from world_engine.player_interactions import PlayerInteractionKernel
from world_engine.turn_router import TurnRouter
from world_engine.world_layers import WorldLayerKernel


def _objects(path):
    engine = _world(path)
    engine.save_item_def("c", "apple", "Apple", metadata={"portable": True})
    engine.set_inventory_item("c", "location", "square", "apple", 1)
    WorldLayerKernel(engine).start_scene(
        "c", "street", "square", entities=[{"kind": "character", "id": "hero"}],
        features=[
            {"id": "crate", "state": _object_state()},
            {"id": "private", "state": {**_object_state(), "visibility": "private"}},
            {"id": "hidden", "state": _object_state(hidden=True)},
            {"id": "distant", "x": 12, "state": _object_state()},
        ],
    )
    return engine


def _call(engine, key, action, **fields):
    return _request(engine, key, [("player.interact", {"action": action, **fields})])


def test_visibility_and_reach_have_the_same_public_rejection(tmp_path):
    engine = _objects(tmp_path / "visibility.db")
    engine.ensure_campaign("foreign", "Elsewhere")
    engine.upsert_location("foreign", "square", "Square")
    WorldLayerKernel(engine).start_scene(
        "foreign", "street", "square", features=[{"id": "foreign", "state": _object_state()}],
    )
    options = _call(engine, "objects", "options")["steps"][0]["result"]
    assert [obj["id"] for obj in options["objects"]] == ["crate"]
    before = _read_state(engine)
    errors = [
        _call(engine, target, "open", object_id=target)["steps"][0]["error"]
        for target in ("private", "hidden", "distant", "foreign", "missing")
    ]
    assert errors == [errors[0]] * 5
    assert errors[0]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _read_state(engine) == before


def test_hidden_goods_are_neither_projected_nor_transferred(tmp_path):
    engine = _objects(tmp_path / "stock.db")
    engine.set_inventory_item("c", "location", "square", "apple", 1, metadata={"hidden": True})
    engine.set_inventory_item("c", "character", "hero", "apple", 1, metadata={"hidden": True})
    engine.save_item_def("c", "other-item", "Private", metadata={"visibility": "private"})
    engine.set_inventory_item("c", "character", "hero", "other-item", 1)
    engine.set_inventory_item("c", "character", "hero", "ration", 2)
    options = _call(engine, "objects", "options")["steps"][0]["result"]
    assert options["transferable_items"] == [{"item_id": "ration", "name": "Ration", "available": 2}]
    crate, = options["objects"]
    assert "carry" not in crate["operations"] and "item_id" not in crate
    before = _read_state(engine)
    errors = [_call(engine, "carry", "carry", object_id="crate")["steps"][0]["error"]]
    for item in ("apple", "other-item", "missing"):
        errors.append(_call(engine, f"place-{item}", "place", object_id="crate", item_id=item)["steps"][0]["error"])
        errors.append(_call(engine, f"gift-{item}", "gift", npc_id="guide", item_id=item, qty=1)["steps"][0]["error"])
    assert errors == [errors[0]] * len(errors)
    assert errors[0]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
    assert _read_state(engine) == before


def test_carry_replay_after_reopen_and_disable(tmp_path):
    path = tmp_path / "carried.db"
    engine = _objects(path)
    calls = [("player.interact", {"action": "carry", "object_id": "crate"})]
    before = _read_state(engine)
    assert _request(engine, "take", calls, mode="plan")["status"] == "planned"
    assert _read_state(engine) == before
    result = _request(engine, "take", calls)
    assert result["public_boundary_enforced"] and not result["pbem"]["enforced"]
    assert result["steps"][0]["result"]["outcome"] == "carried"
    assert result["steps"][0]["action_time"]["applied_minutes"] == 1
    engine = WorldEngine(path)
    assert engine.get_inventory_items("c", "character", "hero")[0]["qty"] == 1
    assert engine.get_inventory_items("c", "location", "square")[0]["qty"] == 0
    TurnRouter(engine).set_capability_enabled("c", "player.interact", False)
    after = _read_state(engine)
    replay = _request(engine, "take", calls)
    assert replay["idempotent_replay"] and replay["steps"] == result["steps"]
    with pytest.raises(ActionContractError) as caught:
        _request(engine, "fresh", calls)
    assert caught.value.code == "ACTION_CAPABILITY_UNAVAILABLE"
    assert _read_state(engine) == after


@pytest.mark.parametrize("change", ["archive", "disable"])
def test_authority_change_between_admission_and_write(tmp_path, monkeypatch, change):
    engine = _objects(tmp_path / "changed.db")
    dispatch = PlayerInteractionKernel.dispatch
    events = []

    def changed(self, *args, **kwargs):
        with engine._write_db() as db:
            if change == "archive":
                db.execute("UPDATE save_slots SET status='archived' WHERE campaign_id='c'")
            else:
                db.execute("UPDATE we4_capability_manifests SET enabled=0 WHERE campaign_id='c' AND capability_id='player.interact'")
        events.append(_read_state(engine))
        return dispatch(self, *args, **kwargs)

    monkeypatch.setattr(PlayerInteractionKernel, "dispatch", changed)
    step, = _call(engine, "carry", "carry", object_id="crate")["steps"]
    assert step["status"] == "failed" and step["action_time"]["applied_minutes"] == 0
    assert events == [_read_state(engine)]


def test_agency_rechecks_control_before_the_operator_runs(tmp_path, monkeypatch):
    engine = _world(tmp_path / "agency.db")
    _install_public_local_affordance(engine)
    execute = AgencyKernel.execute_public_affordance
    before = _read_state(engine)
    switched = []

    def change_actor(self, *args, **kwargs):
        with engine._write_db() as db:
            db.execute("UPDATE save_slots SET active_character_id='other' WHERE campaign_id='c'")
        switched.append(True)
        return execute(self, *args, **kwargs)

    monkeypatch.setattr(AgencyKernel, "execute_public_affordance", change_actor)
    result = _request(engine, "investigate", [
        ("agency.affordance.execute", {"affordance_id": "presentation__affordance_investigate_01"})
    ])
    assert switched == [True] and result["steps"][0]["status"] == "failed"
    assert result["steps"][0]["action_time"]["applied_minutes"] == 0
    assert not result["context_packet"]["context"]
    assert _read_state(engine) == before
    assert not any(row["state_key"] == "presentation_investigated"
                   for row in engine.get_world_state("c", "world", "global"))


def test_expanded_options_hide_private_cases_and_reveal_only_available_steps(tmp_path):
    engine = _crime_world(tmp_path)
    kernel = PlayerInteractionKernel(engine)
    with engine._write_db() as db:
        db.execute("UPDATE crimes SET status='reported' WHERE campaign_id='c'")
        actor = engine._get_character_db(db, "c", "hero")
        options = kernel._options_db(db, "c", actor, expanded=True)
        assert options["justice_actions"] == [
            {"crime_id": "seen-theft", "offense": "theft", "action": "investigate_crime"},
        ]
        db.execute("UPDATE crimes SET metadata_json=? WHERE campaign_id='c'", (engine._dumps({"hidden": True}),))
        hidden = kernel._options_db(db, "c", actor, expanded=True)
        assert not hidden["justice_actions"] and not hidden["reportable_crimes"]
    for action in ("investigate_crime", "report_crime"):
        error = _call(engine, action, action, crime_id="seen-theft")["steps"][0]["error"]
        assert error["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
