"""Follow public read entries and their actor-scoped targets with PBEM off."""

import json

from test_action_proposals import _world as market_world
from test_player_companions import _world as companion_world
from test_player_farming import _world as farm_world
from test_player_housing import _issue, _start, _world as housing_world
from test_player_organizations import _form, _world as organization_world
from test_public_entry_sweep import _canonical_gameplay_state
from test_public_player_construction import _dispatch, _world as construction_world
from world_engine.action_contracts import validate_action
from world_engine.player_survival import PlayerSurvivalKernel


def _state(engine):
    # Exclude turn receipts, context caches and save-slot access timestamps.
    with engine._db() as db:
        other = {
            table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            for table in ("character_progression", "events", "sim_config")
        }
    return _canonical_gameplay_state(engine), engine.rng.getstate(), other


def _turn(engine, mode, key, intents=(), text=""):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id="hero", mode=mode,
        enforce_pbem=True, pbem_policy_enabled=False, idempotency_key=key,
        intents=intents, raw_player_text=text,
    )


def _read(engine, capability, parameters):
    assert validate_action(capability, parameters) == parameters
    intent = {"capability": capability, "parameters": parameters}
    key = f"{capability}:{parameters['action']}"
    before = _state(engine)
    result = _turn(engine, "execute", key, [intent])
    assert result["authoritative"] and result["public_boundary_enforced"]
    assert not result["idempotent_replay"] and not result["pbem"]["enforced"]
    step, = result["steps"]
    assert result["status"] == step["status"] == "completed", step.get("error")
    assert step["capability_id"] == capability
    assert step["action_time"]["planned_minutes"] == step["action_time"]["applied_minutes"] == 0
    assert _state(engine) == before
    return step["result"]


def _entry(engine, family):
    capability = f"player.{family}.interact"
    before = _state(engine)
    menu = _turn(engine, "context_only", f"menu-{family}")["action_discovery"]["entries"]
    entry, = [item for item in menu if item["capability"] == capability]
    assert _state(engine) == before
    return _read(engine, capability, entry["parameters"])


def test_character_options_status_and_local_discovery(tmp_path):
    engine = companion_world(tmp_path / "character.db")
    survival = PlayerSurvivalKernel(engine)
    survival.configure("c", "hero", initial={"hunger": 12, "fatigue": 25})
    survival.configure("c", "other", initial={"hunger": 82, "fatigue": 91})
    options = _entry(engine, "advancement")
    status = _read(engine, "player.advancement.interact", {"action": "status"})
    assert options["action"] == "options" and status["action"] == "status"
    assert options["progression"] == status["progression"]
    assert not status["available"] and status["advancement"] is None
    assert status["entitlement"]["current_level"] == engine.get_character("c", "hero")["level"]
    assert status["unavailable_reason"] == "no_pending_advancement"
    assert status["progression"]["pending_level"] is None
    needs = _entry(engine, "survival")["survival"]
    assert needs["enabled"] and (needs["hunger"], needs["fatigue"]) == (12, 25)
    assert "config_json" not in needs and "metadata" not in needs

    companions = _entry(engine, "companions")
    # The discovery entry is 'actions'. The same provider's 'options' read
    # lists local targets without recording a search or a journal entry.
    suggestions = _entry(engine, "discovery")["action_proposals"]
    assert suggestions["actor"] == {"kind": "character", "id": "hero", "location": "square"}
    discovery = _read(engine, "player.discovery.interact", {"action": "options"})
    assert companions["location_id"] == discovery["location_id"] == "square"
    guide, = companions["offers"]
    assert guide["npc_id"] == "guide" and guide["fee"] == 3 and guide["available"]
    assert "canonical:npc:guide" in {target["target_id"] for target in discovery["targets"]}
    for marker in ("hidden_guide", "Hidden guide", "remote_guide", "Remote guide", "companion_offer"):
        assert marker not in json.dumps([companions, suggestions, discovery])


def test_farm_status_lists_only_owned_finite_stock(tmp_path):
    result = _entry(farm_world(tmp_path), "farming")
    assert result["action"] == "status" and result["location_id"] == "farm"
    field, = result["extractors"]
    assert (field["id"], field["resource_node_id"], field["qty"]) == ("hero-harvest", "hero-field", 10)
    assert "work" in field["available_actions"] and "pause" in field["available_actions"]
    assert "other-harvest" not in str(result) and "other-field" not in str(result)


def test_construction_status_matches_the_discovered_project(tmp_path):
    engine, kernel = construction_world(tmp_path)
    quote = _dispatch(kernel, "quote", {"right_id": "shed-right", "blueprint_id": "small-shed"})
    _dispatch(kernel, "start", {
        "right_id": "shed-right", "blueprint_id": "small-shed", "quote_id": quote["quote_id"],
    })
    structure, = _entry(engine, "construction")["structures"]
    result = _read(engine, "player.construction.interact", {
        "action": "status", "structure_id": structure["structure_id"],
    })
    assert result["structure"] == structure
    assert structure["project_status"] == "active" and structure["progress"] == 0
    assert "funding" not in structure and "metadata_json" not in structure


def test_housing_status_matches_the_discovered_property(tmp_path):
    engine, kernel = housing_world(tmp_path)
    _issue(engine, kernel)
    _start(kernel)
    home, = _entry(engine, "housing")["properties"]
    result = _read(engine, "player.housing.interact", {"action": "status", "property_id": home["property_id"]})
    assert result["property"] == home
    assert home["project_status"] == "active" and home["progress"] == 0
    assert "funding" not in home and "metadata_json" not in home


def test_members_use_the_discovered_association(tmp_path):
    engine, kernel = organization_world(tmp_path / "circle.db")
    _form(kernel)
    circle, = _entry(engine, "organizations")["organizations"]
    result = _read(engine, "player.organizations.interact", {
        "action": "members", "faction_id": circle["faction_id"],
    })
    assert result["organization"]["name"] == "Lantern Circle"
    assert result["members"] == [{"actor_kind": "character", "actor_id": "hero", "name": "Hero", "leader": True}]
    assert "Other Hero" not in str(result)


def test_market_read_uses_the_visible_stall(tmp_path):
    engine = market_world(tmp_path / "market.db")
    before = _state(engine)
    plan = _turn(engine, "plan", "market-plan", text="Browse Open Stall")
    browse, = [item for item in plan["action_proposals"]["candidates"] if item["capability"] == "economy.interact"]
    assert _state(engine) == before
    result = _read(engine, "economy.interact", {"action": "market", "market_id": browse["parameters"]["market_id"]})
    assert [market["id"] for market in result["markets"]] == ["open-stall"]
    assert [quote["item_id"] for quote in result["quotes"]] == ["ration"]
    assert "private-ledger" not in str(result) and "Private Ledger" not in str(result)
