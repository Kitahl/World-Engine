"""Executable public action contracts and router admission ordering."""

from __future__ import annotations

import copy

import pytest

from world_engine import WorldEngine
from world_engine.action_contracts import (
    ACTION_CONTRACT_VERSION,
    PUBLIC_ACTION_CAPABILITIES,
    action_input_schema,
    validate_action,
)
from world_engine.action_errors import ActionContractError
from world_engine.agency import AgencyKernel
from world_engine.mechanisms import MechanismKernel
from world_engine.pbem import (
    DIRECT_CONSEQUENCE_CAPABILITIES,
    LEGACY_UNSAFE_PUBLIC_CAPABILITIES,
    PLAYER_SAFE_RULE_OPERATIONS,
    SKILL_TO_ABILITY,
    PBEMPolicy,
)
from world_engine.public_turn_contract import (
    PUBLIC_TURN_ALIAS_TO_ACTION,
    PUBLIC_TURN_ALLOWED_CAPABILITIES,
)
from world_engine.turn_router import PUBLIC_RULES_GENERIC_OPERATIONS, TurnRouter

VALID_PARAMETERS = {
    "player.knowledge.interact": {"action": "options"},
    "player.business.interact": {"action": "options"},
    "player.farming.interact": {"action": "status"},
    "player.companions.interact": {"action": "options"},
    "player.organizations.interact": {"action": "options"},
    "player.organization_civic.interact": {"action": "options"},
    "player.organization_office.interact": {"action": "options"},
    "player.organization_warfare.interact": {"action": "options"},
    "player.advancement.interact": {"action": "options"},
    "player.crafting.interact": {"action": "options"},
    "player.social.interact": {"action": "options"},
    "player.construction.interact": {"action": "options"},
    "player.survival.interact": {"action": "status"},
    "player.justice.interact": {"action": "status"},
    "player.housing.interact": {"action": "options"},
    "player.possessions.interact": {"action": "options"},
    "player.wilderness.interact": {"action": "options"},
    "player.discovery.interact": {"action": "options"},
    "player.interact": {"action": "options"},
    "equipment.interact": {"action": "snapshot"},
    "actor.move": {"destination": "town"},
    "space.route": {
        "start": {"map_id": "town_map", "x": 0, "y": 0},
        "goal": {"map_id": "town_map", "x": 1, "y": 0, "z": 0},
    },
    "rules.check": {"ability": "str"},
    "rules.generic": {
        "operation": "resolve_activity",
        "payload": {
            "activity_id": "basic_strike",
            "targets": [{"kind": "npc", "id": "goblin"}],
        },
    },
    "npc.dialogue.context": {"npc_id": "guide"},
    "environment.interact": {
        "action": "inspect",
        "target": {"type": "location", "id": "town"},
    },
    "economy.interact": {"action": "inspect", "market_id": "town_market"},
    "population.inspect": {},
    "world.advance": {"minutes": 60},
    "combat.start": {
        "combat_id": "fight",
        "location": "town",
        "participants": [
            {"kind": "character", "id": "hero"},
            {"kind": "npc", "id": "goblin"},
        ],
    },
    "combat.next": {"combat_id": "fight"},
    "combat.end": {"combat_id": "fight"},
    "visual.cue": {"trigger_type": "new_location", "location_id": "town"},
    "institutions.interact": {"action": "mission_offers"},
    "agency.affordance.execute": {"affordance_id": "inspect_tracks"},
}


@pytest.mark.parametrize("field,value", [
    ("name", "   "), ("name", "Guild\nName"), ("name", "Guild\x00Name"),
    ("purpose", " \n\t "), ("purpose", "Aid\x00people"),
])
def test_organization_text_constraints_are_schema_errors(field, value):
    parameters = {"action": "form", "name": "Helping Hands", "purpose": "Help travelers"}
    parameters[field] = value
    with pytest.raises(ActionContractError):
        validate_action("player.organizations.interact", parameters)


def test_organization_purpose_supports_multiline_text():
    parameters = {"action": "form", "name": "Helping Hands", "purpose": "Help travelers.\nShare local advice."}
    assert validate_action("player.organizations.interact", parameters) == parameters


def _engine(tmp_path) -> WorldEngine:
    engine = WorldEngine(tmp_path / "contracts.sqlite3")
    engine.ensure_campaign("c", "Contracts")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    return engine


def _assert_contract_error(capability_id, parameters, *, field=None):
    with pytest.raises(ActionContractError) as rejected:
        validate_action(capability_id, parameters)
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert rejected.value.stage == "schema"
    if field is not None:
        assert rejected.value.field is not None
        assert rejected.value.field.endswith(field)


def test_every_advertised_public_capability_has_one_executable_contract():
    expected = (
        PUBLIC_TURN_ALLOWED_CAPABILITIES
        - DIRECT_CONSEQUENCE_CAPABILITIES
        - LEGACY_UNSAFE_PUBLIC_CAPABILITIES
    )
    assert PUBLIC_ACTION_CAPABILITIES == expected == frozenset(VALID_PARAMETERS)
    assert ACTION_CONTRACT_VERSION == "WE-ACTION-CONTRACT-2.27"


def test_compact_schema_preserves_title_fields_and_instance_data():
    from world_engine.action_contracts import _omit_schema_titles

    original = {
        "title": "GeneratedLabel", "type": "object", "additionalProperties": False,
        "properties": {"title": {"title": "Title", "type": "string", "minLength": 1}},
        "required": ["title"], "default": {"title": "Keep this"},
        "const": {"title": "Keep this too"}, "examples": [{"title": "Example"}],
        "$defs": {"title": {"title": "ModelLabel", "type": "integer", "minimum": 0}},
        "anyOf": [{"$ref": "#/$defs/title"}, {"type": "null"}],
    }
    before = copy.deepcopy(original)
    compact = _omit_schema_titles(original)
    expected = copy.deepcopy(original)
    del expected["title"]
    del expected["properties"]["title"]["title"]
    del expected["$defs"]["title"]["title"]
    assert compact == expected
    assert original == before


@pytest.mark.parametrize("capability_id", sorted(VALID_PARAMETERS))
def test_compact_schema_removes_only_generated_title_annotations(capability_id):
    from world_engine.action_contracts import _ADAPTERS, action_input_schema

    raw = _ADAPTERS[capability_id].json_schema(union_format="any_of")
    compact = action_input_schema(capability_id)

    def compare(before, after):
        if isinstance(before, dict):
            # Current contracts have no title-bearing instance objects. Compare
            # every non-label key/value, including all refs and numeric bounds.
            omitted = {"title"} if isinstance(before.get("title"), str) else set()
            assert set(after) == set(before) - omitted
            for key in after:
                compare(before[key], after[key])
        elif isinstance(before, list):
            assert len(before) == len(after)
            for left, right in zip(before, after):
                compare(left, right)
        else:
            assert before == after

    compare(raw, compact)
    assert action_input_schema(capability_id) == compact


@pytest.mark.parametrize("capability_id", sorted(VALID_PARAMETERS))
def test_every_capability_rejects_a_forged_controlled_actor_before_references(tmp_path, monkeypatch, capability_id):
    from world_engine.pbem import PBEMPolicy

    engine = _engine(tmp_path)
    engine.upsert_character("c", "other", "Other", location="town")
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    with engine._db() as db:
        before = list(db.iterdump())
    rng_before = engine.rng.getstate()

    def must_not_resolve(*args, **kwargs):
        raise AssertionError("Forged actor reached target resolution")

    monkeypatch.setattr("world_engine.pbem.resolve_action_references", must_not_resolve)
    decision = PBEMPolicy(engine).evaluate(
        "c", actor_kind="character", actor_id="other", capability_id=capability_id,
        parameters=VALID_PARAMETERS[capability_id],
    )
    assert not decision.allowed
    assert decision.public()["error"]["stage"] == "authorization"
    assert decision.code == "PBEM_ACTIVE_SAVE_CHARACTER_MISMATCH"
    assert engine.rng.getstate() == rng_before
    with engine._db() as db:
        assert list(db.iterdump()) == before


@pytest.mark.parametrize("capability_id", sorted(VALID_PARAMETERS))
def test_valid_fixtures_are_copied_defaulted_and_never_mutated(capability_id):
    supplied = copy.deepcopy(VALID_PARAMETERS[capability_id])
    before = copy.deepcopy(supplied)
    result = validate_action(capability_id, supplied)
    assert supplied == before
    assert result is not supplied
    assert isinstance(result, dict)


@pytest.mark.parametrize("capability_id", sorted(VALID_PARAMETERS))
def test_every_contract_forbids_unknown_fields(capability_id):
    supplied = copy.deepcopy(VALID_PARAMETERS[capability_id])
    supplied["caller_override"] = True
    _assert_contract_error(capability_id, supplied, field="caller_override")


@pytest.mark.parametrize(
    "parameters",
    [
        {"ability": "str"},
        {"ability": "str", "mode": "normal"},
        {"skill": "athletics"},
        {"skill": "athletics", "mode": "normal"},
    ],
)
def test_public_rules_check_accepts_only_normal_mode(parameters):
    assert validate_action("rules.check", parameters)["mode"] == "normal"


@pytest.mark.parametrize("mode", ["advantage", "disadvantage"])
def test_public_rules_check_rejects_caller_selected_roll_mode(mode):
    _assert_contract_error(
        "rules.check",
        {"ability": "str", "mode": mode},
        field="mode",
    )


@pytest.mark.parametrize(
    "parameters",
    [
        {"skill": "athletics", "ability": "str"},
        {"pbem_fpc": {"skill": "athletics", "ability": "str"}},
    ],
)
def test_public_skill_checks_reject_caller_selected_ability(parameters):
    _assert_contract_error("rules.check", parameters, field="ability")


def test_schema_and_pbem_derive_the_same_ability_for_every_skill(tmp_path):
    engine = _engine(tmp_path)
    engine.ensure_save_slot_for_campaign("c", active_character_id="hero")
    policy = PBEMPolicy(engine)

    for skill, ability in sorted(SKILL_TO_ABILITY.items()):
        ordinary = validate_action("rules.check", {"skill": skill})
        assert ordinary == {"skill": skill, "dc": 10, "mode": "normal"}
        ordinary_decision = policy.evaluate(
            "c",
            actor_kind="character",
            actor_id="hero",
            capability_id="rules.check",
            parameters=ordinary,
        )
        assert ordinary_decision.allowed
        assert ordinary_decision.code == "PBEM_ACTOR_CHECK_AUTHORIZED"
        assert ordinary_decision.audit["ability"] == ability

        fpc = validate_action("rules.check", {"pbem_fpc": {"skill": skill}})
        assert fpc == {"pbem_fpc": {"severity": "severe", "skill": skill}}
        fpc_decision = policy.evaluate(
            "c",
            actor_kind="character",
            actor_id="hero",
            capability_id="rules.check",
            parameters=fpc,
        )
        assert fpc_decision.allowed
        assert fpc_decision.code == "PBEM_FPC_CHECK_AUTHORIZED"
        assert fpc_decision.audit["ability"] == ability


def test_defaults_are_explicit_and_canonical():
    assert validate_action("actor.move", {"destination": "town"}) == {
        "destination": "town",
        "reason": "moved",
    }
    assert validate_action("space.route", VALID_PARAMETERS["space.route"]) == {
        "mode": "map",
        "start": {"map_id": "town_map", "x": 0, "y": 0, "z": 0},
        "goal": {"map_id": "town_map", "x": 1, "y": 0, "z": 0},
        "max_expanded": 50_000,
        "allow_diagonal": False,
    }
    assert validate_action("rules.check", {"skill": "athletics"}) == {
        "skill": "athletics",
        "dc": 10,
        "mode": "normal",
    }
    assert validate_action("population.inspect", {}) == {"limit": 50}
    assert validate_action(
        "institutions.interact",
        {"action": "start_teaching", "offering_id": "lesson"},
    )["payment_mode"] == "paid"


@pytest.mark.parametrize(
    ("capability_id", "parameters", "field"),
    [
        ("actor.move", {"destination": 4}, "destination"),
        (
            "space.route",
            {
                "start": {"map_id": "m", "x": 0, "y": 0},
                "goal": {"map_id": "m", "x": 1, "y": 0},
                "max_expanded": 0,
            },
            "max_expanded",
        ),
        ("rules.check", {}, None),
        ("rules.check", {"modifier": 5, "dc": 10}, None),
        ("rules.check", {"ability": "str", "dc": 31}, "dc"),
        (
            "rules.check",
            {"pbem_fpc": {"severity": "severe"}},
            None,
        ),
        (
            "rules.generic",
            {"operation": "define_object", "payload": {}},
            "operation",
        ),
        (
            "rules.generic",
            {"operation": "rest", "payload": {"rest_type": "short", "hit_dice_count": 1}},
            None,
        ),
        ("npc.dialogue.context", {"target_id": "guide"}, None),
        (
            "environment.interact",
            {"action": "ignite", "target": {"type": "location", "id": "town"}},
            "source",
        ),
        (
            "economy.interact",
            {"action": "quote", "market_id": "market"},
            "item_id",
        ),
        ("population.inspect", {"limit": 101}, "limit"),
        ("world.advance", {"minutes": True}, "minutes"),
        ("world.advance", {"minutes": 1_441}, "minutes"),
        (
            "combat.start",
            {
                "combat_id": "fight",
                "location": "town",
                "participants": [{"kind": "character", "id": "hero"}],
            },
            "participants",
        ),
        ("visual.cue", {"trigger_type": "new_location"}, "location_id"),
        ("institutions.interact", {"action": "accept_mission"}, "mission_id"),
        ("agency.affordance.execute", {"affordance_id": "bad id"}, "affordance_id"),
    ],
)
def test_types_ranges_and_action_conditionals(capability_id, parameters, field):
    _assert_contract_error(capability_id, parameters, field=field)


def test_fpc_and_rules_operation_variants_are_visible_to_generated_schema():
    check = action_input_schema("rules.check")
    generic = action_input_schema("rules.generic")
    encoded_check = repr(check)
    encoded_generic = repr(generic)
    assert "pbem_fpc" in encoded_check
    assert "ability" in encoded_check
    assert "skill" in encoded_check
    assert "modifier" not in encoded_check
    assert "resolve_activity" in encoded_generic
    assert "define_object" not in encoded_generic
    assert "hit_die_formula" not in encoded_generic

    definitions = check["$defs"]
    assert "ability" not in definitions["_DerivedSkillCheck"]["properties"]
    assert "ability" not in definitions["_FPCSkillSpec"]["properties"]


def test_rules_generic_metadata_and_router_guard_match_the_canonical_contract(tmp_path):
    assert PUBLIC_RULES_GENERIC_OPERATIONS == PLAYER_SAFE_RULE_OPERATIONS
    assert "end_effect" not in PUBLIC_RULES_GENERIC_OPERATIONS

    engine = _engine(tmp_path)
    catalog = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    generic = next(
        manifest
        for manifest in catalog["capabilities"]
        if manifest["capability_id"] == "rules.generic"
    )
    assert generic["requires"] == ["operation", "payload?"]
    assert validate_action("rules.generic", {"operation": "death_save"}) == {
        "operation": "death_save",
        "payload": {},
    }


def test_each_generated_schema_is_self_contained():
    def references(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "$ref":
                    yield item
                yield from references(item)
        elif isinstance(value, list):
            for item in value:
                yield from references(item)

    for capability_id in PUBLIC_ACTION_CAPABILITIES:
        schema = action_input_schema(capability_id)
        assert schema.get("type") == "object" or schema.get("oneOf") or schema.get("anyOf")
        assert all(ref.startswith("#/$defs/") for ref in references(schema))


def test_advertised_action_aliases_expand_before_schema_and_reject_conflicts(tmp_path):
    engine = _engine(tmp_path)
    router = TurnRouter(engine)
    target = {"type": "location", "id": "town"}
    source = {"type": "environment", "target_key": "rain"}
    params_by_alias = {
        "ignite": {"target": target, "source": source},
        "extinguish": {"target": target, "source": source},
        "douse": {"target": target, "source": source},
        "market": {"market_id": "shop"},
        "shop": {"market_id": "shop"},
        "trade": {"market_id": "shop"},
        "buy": {"market_id": "shop", "item_id": "bread"},
        "sell": {"market_id": "shop", "item_id": "bread"},
        "quote": {"market_id": "shop", "item_id": "bread"},
        "barter": {"market_id": "shop", "item_id": "bread", "offer_item_id": "apple", "offer_qty": 1},
    }
    assert set(params_by_alias) == set(PUBLIC_TURN_ALIAS_TO_ACTION)
    for alias, params in params_by_alias.items():
        normalized = router._normalize_intents(
            "c",
            [{"type": alias, "parameters": params}],
            enforce_action_contracts=True,
        )
        assert normalized[0]["parameters"]["action"] == PUBLIC_TURN_ALIAS_TO_ACTION[alias]

        with pytest.raises(ActionContractError) as unknown:
            router._normalize_intents(
                "c",
                [{"type": alias, "parameters": {**params, "caller_override": True}}],
                enforce_action_contracts=True,
            )
        assert unknown.value.code == "ACTION_SCHEMA_INVALID"

        with pytest.raises(ActionContractError) as conflict:
            router._normalize_intents(
                "c",
                [{"type": alias, "parameters": {**params, "action": "different"}}],
                enforce_action_contracts=True,
            )
        assert conflict.value.code == "ACTION_SCHEMA_INVALID"
        assert conflict.value.field == "action"

def test_public_catalog_uses_exact_generated_schema_and_version(tmp_path):
    engine = _engine(tmp_path)
    catalog = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    assert catalog["action_contract_version"] == ACTION_CONTRACT_VERSION
    assert catalog["alias_defaults"] == {
        alias: {"action": action}
        for alias, action in PUBLIC_TURN_ALIAS_TO_ACTION.items()
    }
    manifests = {entry["capability_id"]: entry for entry in catalog["capabilities"]}
    assert set(manifests) == PUBLIC_ACTION_CAPABILITIES
    for capability_id, manifest in manifests.items():
        assert manifest["input_schema"] == action_input_schema(capability_id)


def test_implicit_public_context_only_recompiles_after_contract_upgrade(
    tmp_path, monkeypatch
):
    engine = _engine(tmp_path)
    request = {
        "actor_kind": "character",
        "actor_id": "hero",
        "mode": "context_only",
        "enforce_pbem": True,
    }
    monkeypatch.setattr(
        "world_engine.turn_router.ACTION_CONTRACT_VERSION",
        "WE-ACTION-CONTRACT-1.3",
    )
    historical = engine.resolve_turn("c", **request)
    revision = engine.get_campaign("c")["revision"]
    router = TurnRouter(engine)
    stable_identity_inputs = (
        ("context_only", "caller-owned-context-key"),
        ("plan", None),
        ("execute", None),
    )
    historical_stable_ids = [
        router._turn_id(
            "c", "character", "hero", int(revision), "", (), key, mode, True
        )
        for mode, key in stable_identity_inputs
    ]
    with engine._db() as db:
        historical_row = dict(db.execute(
            "SELECT * FROM we4_turn_records WHERE campaign_id=? AND turn_id=?",
            ("c", historical["turn_id"]),
        ).fetchone())

    monkeypatch.setattr(
        "world_engine.turn_router.ACTION_CONTRACT_VERSION",
        ACTION_CONTRACT_VERSION,
    )
    current = engine.resolve_turn("c", **request)

    assert engine.get_campaign("c")["revision"] == revision
    assert historical["action_boundary"]["version"] == "WE-ACTION-CONTRACT-1.3"
    assert current["action_boundary"]["version"] == ACTION_CONTRACT_VERSION
    assert current["turn_id"] != historical["turn_id"]
    assert current["idempotent_replay"] is False
    assert [
        router._turn_id(
            "c", "character", "hero", int(revision), "", (), key, mode, True
        )
        for mode, key in stable_identity_inputs
    ] == historical_stable_ids
    replay = engine.resolve_turn("c", **request)
    assert replay["turn_id"] == current["turn_id"]
    assert replay["idempotent_replay"] is True
    assert replay["action_boundary"]["version"] == ACTION_CONTRACT_VERSION
    with engine._db() as db:
        historical_row_after = dict(db.execute(
            "SELECT * FROM we4_turn_records WHERE campaign_id=? AND turn_id=?",
            ("c", historical["turn_id"]),
        ).fetchone())
        turn_count = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id=?",
            ("c",),
        ).fetchone()[0]
    assert historical_row_after == historical_row
    assert turn_count == 2


def test_schema_rejection_precedes_pbem_and_writes_nothing(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    campaign_before = engine.get_campaign("c")
    python_rng_before = engine.rng.getstate()
    with engine._db() as db:
        turns_before = db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0]
        sim_rng_row = db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'"
        ).fetchone()
        sim_rng_before = None if sim_rng_row is None else sim_rng_row[0]
        entities_before = db.execute(
            "SELECT COUNT(*) FROM we4_entities WHERE campaign_id='c'"
        ).fetchone()[0]
        database_before = list(db.iterdump())

    def unexpected_pbem(*args, **kwargs):
        raise AssertionError("PBEM ran before schema admission")

    monkeypatch.setattr("world_engine.turn_router.PBEMPolicy.evaluate", unexpected_pbem)
    with pytest.raises(ActionContractError) as rejected:
        engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="hero",
            mode="plan",
            enforce_pbem=True,
            intents=[{
                "intent_id": "bad-route",
                "capability": "space.route",
                "parameters": {
                    "start": {"map_id": "map", "x": 0, "y": 0},
                    "goal": {"map_id": "map", "x": 0, "y": 0},
                    "viewer_id": "forged",
                },
            }],
        )
    assert rejected.value.code == "ACTION_SCHEMA_INVALID"
    assert rejected.value.intent_id == "bad-route"
    campaign_after = engine.get_campaign("c")
    assert campaign_after["revision"] == campaign_before["revision"]
    assert campaign_after["world_time"] == campaign_before["world_time"]
    assert engine.rng.getstate() == python_rng_before
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM we4_turn_records WHERE campaign_id='c'"
        ).fetchone()[0] == turns_before
        sim_rng_row = db.execute(
            "SELECT rng_counter FROM sim_config WHERE campaign_id='c'"
        ).fetchone()
        assert (None if sim_rng_row is None else sim_rng_row[0]) == sim_rng_before
        assert db.execute(
            "SELECT COUNT(*) FROM we4_entities WHERE campaign_id='c'"
        ).fetchone()[0] == entities_before
        assert list(db.iterdump()) == database_before


def test_public_dependency_and_revision_errors_use_shared_envelope(tmp_path):
    engine = _engine(tmp_path)
    with pytest.raises(ActionContractError) as missing:
        engine.resolve_turn(
            "c",
            enforce_pbem=True,
            mode="plan",
            intents=[{
                "intent_id": "second",
                "capability": "population.inspect",
                "parameters": {},
                "depends_on": ["missing"],
            }],
        )
    assert missing.value.public_detail()["code"] == "DEPENDENCY_INVALID"
    assert missing.value.stage == "dependency"

    revision = engine.get_campaign("c")["revision"]
    with pytest.raises(ActionContractError) as stale:
        engine.resolve_turn(
            "c",
            enforce_pbem=True,
            mode="plan",
            expected_revision=revision - 1,
            intents=[],
        )
    assert stale.value.public_detail()["code"] == "ACTION_REVISION_CONFLICT"
    assert stale.value.stage == "revision"


def test_stale_catalog_hash_rejects_before_schema_and_writes_nothing(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    current = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    with engine._db() as db:
        before = list(db.iterdump())
    rng_before = engine.rng.getstate()

    def unexpected_normalization(*args, **kwargs):
        raise AssertionError("stale catalog reached action-schema admission")

    monkeypatch.setattr(
        "world_engine.turn_router.TurnRouter._normalize_intents",
        unexpected_normalization,
    )
    with pytest.raises(ActionContractError) as stale:
        engine.resolve_turn(
            "c",
            actor_kind="character",
            actor_id="hero",
            mode="plan",
            expected_catalog_hash="0" * len(current["catalog_hash"]),
            intents=[{"capability": "population.inspect", "parameters": {}}],
            enforce_pbem=True,
        )

    assert stale.value.code == "ACTION_CONTRACT_STALE"
    assert stale.value.stage == "schema"
    assert stale.value.field == "expected_catalog_hash"
    assert stale.value.public_detail()["recovery"] == {
        "action": "refresh_capabilities_and_rebuild_request",
        "mode": "capabilities",
        "field": "expected_catalog_hash",
    }
    assert engine.rng.getstate() == rng_before
    with engine._db() as db:
        assert list(db.iterdump()) == before


def test_trusted_internal_normalization_remains_legacy_compatible(tmp_path):
    engine = _engine(tmp_path)
    plan = engine.resolve_turn(
        "c",
        mode="plan",
        intents=[{
            "type": "route",
            "parameters": {"start": [0, 0], "goal": [0, 0], "legacy": True},
        }],
    )
    assert plan["status"] == "planned"
    assert plan["capability_plan"][0]["parameters"]["legacy"] is True


def test_controlled_player_scene_discovers_and_executes_real_affordance(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_character("c", "other", "Other", location="town")
    namespace = "contractscene"
    MechanismKernel(engine).save_operator(
        "c",
        {
            "id": f"{namespace}__operator_investigate",
            "name": "Investigate local concerns",
            "bindings": {"actor": {"kinds": ["character", "npc"]}},
            "effects": [
                {
                    "op": "world_state.set",
                    "key": f"{namespace}_investigated",
                    "value": True,
                    "reason": "procedural agency investigation",
                }
            ],
            "planning_effects": {f"{namespace}_investigated": True},
            "base_utility": 0.25,
            "cost_hours": 2.0,
            "tags": ["procedural", namespace, "agency"],
            "metadata": {"generated_namespace": namespace},
        },
    )
    affordance_id = f"{namespace}__affordance_investigate_01"
    AgencyKernel(engine).save_affordance(
        "c",
        affordance_id,
        f"{namespace}__operator_investigate",
        source_kind="location",
        source_id="town",
        location_id="town",
        visibility="public",
        actor_kinds=["character", "npc"],
        permission={"max_travel_hours": 24.0},
        base_utility=0.25,
        value_modifiers={"curiosity": 0.2, "duty": 0.1},
        metadata={"generated_namespace": namespace},
    )

    revision = engine.get_campaign("c")["revision"]
    turn = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        expected_revision=revision,
        idempotency_key="controlled-scene-affordance",
        enforce_pbem=True,
        intents=[
            {
                "intent_id": "investigate",
                "capability": "agency.affordance.execute",
                "parameters": {"affordance_id": affordance_id},
            }
        ],
    )

    scene_items = [
        item
        for tier in turn["context_packet"]["context"].values()
        for item in tier
        if item["kind"] == "player_scene"
    ]
    assert len(scene_items) == 1
    scene = scene_items[0]
    assert scene["principal_scope"] == {
        "type": "ENTITY",
        "entity_kind": "character",
        "entity_id": "hero",
    }
    assert [entry["actor"]["id"] for entry in scene["payload"]["actor_scenes"]] == [
        "hero"
    ]
    assert [
        entry["id"]
        for entry in scene["payload"]["actor_scenes"][0]["available_affordances"]
    ] == [affordance_id]
    assert turn["steps"][0]["status"] == "completed"
    assert turn["steps"][0]["result"]["affordance_id"] == affordance_id
    assert any(
        state["state_key"] == f"{namespace}_investigated" and state["value"] is True
        for state in engine.get_world_state("c", "world", "global")
    )
