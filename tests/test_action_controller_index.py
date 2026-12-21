from __future__ import annotations

import ast
import json
import sqlite3

import pytest

from scripts import action_controller_index as indexer
from world_engine.action_contracts import action_input_schema, validate_action
from world_engine.public_turn_contract import available_public_capabilities_db


@pytest.fixture(scope="module")
def index():
    return indexer.build_index()


def families_by_id(index):
    return {family["capability_id"]: family for family in index["families"]}


def test_index_matches_active_admission_and_canonical_contracts(index):
    families = families_by_id(index)
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE we4_capability_manifests (campaign_id, capability_id, enabled)")
        admitted = available_public_capabilities_db(db, "test")
    assert set(families) == admitted

    total = 0
    for cap, family in families.items():
        schema = action_input_schema(cap)
        assert family["input_contract"] == schema
        operations = family["operations"]
        total += len(operations)
        assert operations
        assert len({entry["action_id"] for entry in operations}) == len(operations)
        if discriminating := schema.get("discriminator"):
            key = discriminating["propertyName"]
            assert {op["dispatch"][key] for op in operations} == set(discriminating["mapping"])
    assert index["summary"]["operation_count"] == total
    assert index["summary"]["admitted_capability_count"] == len(admitted)


def test_legacy_nested_alternatives_and_capabilities_with_no_subcommands(index):
    families = families_by_id(index)
    rules = families["rules.generic"]
    rests = [entry for entry in rules["operations"] if entry["dispatch"].get("operation") == "rest"]
    assert {entry["dispatch"]["payload.rest_type"] for entry in rests} == {"short", "long"}
    for entry in rests:
        rest_type = entry["dispatch"]["payload.rest_type"]
        assert validate_action("rules.generic", {"operation": "rest", "payload": {"rest_type": rest_type}})["payload"]["rest_type"] == rest_type
    checked = families["rules.check"]["operations"]
    fpc = next(entry for entry in checked if "pbem_fpc" in entry["inputs"]["required"])
    assert {item["path"] for item in fpc["inputs"]["literals"]} >= {"pbem_fpc.skill", "pbem_fpc.ability"}
    targets = families["environment.interact"]["operations"][0]
    assert any(branch["path"] == "target" for branch in targets["inputs"]["variants"])
    assert {value for item in targets["inputs"]["literals"] if item["path"] == "target.type" for value in item["values"]} == {
        "actor", "location", "scene_feature", "tile",
    }
    assert families["combat.next"]["operations"][0]["action_id"] == "combat.next"
    assert families["combat.next"]["operations"][0]["dynamic_fields"] == ["combat_id"]
    assert families["combat.next"]["admission"]["routing"]["note"] == "legacy routing: runtime witness required"


def test_crosswalk_backlinks_and_workshop_scope(index):
    families = families_by_id(index)
    backlinks = {row["id"]: row for row in index["checklist_backlinks"]}
    for cap, family in families.items():
        for row in family["checklist_rows"]:
            assert cap in backlinks[row]["families"]
            assert backlinks[row]["receipt"].startswith("CHECKLIST_")
    for row, evidence in backlinks.items():
        assert all(row in families[cap]["checklist_rows"] for cap in evidence["families"])

    business = families["player.business.interact"]
    assert business["time"]["application"] == "provider"
    place = next(op for op in business["operations"] if op["label"] == "place_commission")
    assert place["dynamic_fields"] == ["market_id", "offer_id"]
    assert place["runtime_evidence"] == "scoped scenario"
    assert place["trace"]["test_receipts"] == [
        indexer.COMMISSION_TEST, indexer.DESKTOP_COMMISSION_TEST, indexer.BRIDGE_COMMISSION_TEST,
    ]
    assert place["controller_stages"]["desktop_llm"] == {
        "read": "scripted scenario",
        "suggest": "deterministic ranking scenario",
        "stage": "scripted scenario",
        "approve": "local review",
        "execute": "local engine",
    }
    prepare = next(op for op in business["operations"] if op["label"] == "prepare_commission")
    assert prepare["controller_stages"]["desktop_llm"]["suggest"] == "unknown"
    assert indexer.BRIDGE_COMMISSION_TEST not in prepare["trace"]["test_receipts"]
    dispatch = next(op for op in business["operations"] if op["label"] == "dispatch_commission")
    assert dispatch["controller_stages"]["desktop_llm"]["stage"] == "unknown"
    assert 71 in business["checklist_rows"]
    assert index["controllers"]["watch"]["capability_ids"] == ["world.advance"]
    assert [cap for cap, family in families.items() if family["consumers"]["watch"]] == ["world.advance"]


def test_trace_coverage_and_unknown_runtime_routes(index):
    families = families_by_id(index)
    for family in families.values():
        for operation in family["operations"]:
            assert set(operation["controller_stages"]) == set(index["controllers"])
            for stages in operation["controller_stages"].values():
                assert set(stages) == set(indexer.STAGES)
            assert set(operation["trace"]) >= {
                "eligible_actors", "visible_target", "knowledge", "consent_and_authority", "physical_requirements",
                "cost_owner", "time_owner", "executor", "state_changes", "events", "consumers", "test_receipts",
            }
            for reference in operation["trace"]["test_receipts"]:
                path, _, _ = reference.partition("::")
                assert (indexer.ROOT / path).is_file()
    unwitnessed = families["combat.end"]["operations"][0]
    assert unwitnessed["trace"]["executor"]["target"] == "WorldEngine.end_combat"
    assert unwitnessed["trace"]["visible_target"]["status"] == "partial static evidence"
    assert unwitnessed["runtime_evidence"] == "unknown"
    assert unwitnessed["controller_stages"]["http"]["execute"] == "unknown"
    assert set(unwitnessed["controller_stages"]["autonomous_operator"].values()) == {"unknown"}
    assert set(unwitnessed["controller_stages"]["watch"].values()) == {"outside Watch scope"}
    wait = families["world.advance"]["operations"][0]
    assert wait["trace"]["test_receipts"] == [indexer.WATCH_TEST, indexer.DIRECT_PLAY_TEST]
    assert wait["controller_stages"]["watch"]["execute"] == "bounded wait scenario"
    assert wait["controller_stages"]["local_desktop"]["approve"] == "direct Play scenario"
    assert wait["controller_stages"]["desktop_llm"]["approve"] == "unavailable in bridge"
    assert wait["controller_stages"]["http"]["execute"] == "unknown"
    combat = families["combat.next"]["operations"][0]
    assert combat["controller_stages"]["http"]["execute"] == "scenario"
    assert combat["controller_stages"]["desktop_llm"]["stage"] == "unknown"
    assert index["controllers"]["desktop_llm"]["model_by_stage"]["suggest"] == "model required for conversation"


def test_cli_checks_both_files_and_only_writes_on_request(tmp_path, monkeypatch, capsys, index):
    markdown = tmp_path / "index.md"
    developer = tmp_path / "index.json"
    monkeypatch.setattr(indexer, "OUTPUT_MD", markdown)
    monkeypatch.setattr(indexer, "OUTPUT_JSON", developer)
    monkeypatch.setattr(indexer, "build_index", lambda: index)

    assert indexer.main([]) == 1
    assert not markdown.exists() and not developer.exists()
    assert indexer.main(["--write"]) == 0
    assert indexer.main([]) == 0
    assert json.loads(developer.read_text(encoding="utf-8"))["summary"] == index["summary"]
    assert "#checklist-row-71" in markdown.read_text(encoding="utf-8")
    developer.write_text("stale\n", encoding="utf-8")
    assert indexer.main([]) == 1
    assert developer.read_text(encoding="utf-8") == "stale\n"
    assert "index.json" in capsys.readouterr().err


def test_static_routes_and_literal_offer_evidence_have_distinct_scope(index):
    families = families_by_id(index)
    offers = {op["dispatch"].get("action"): op["source_evidence"]["local_offer_construction"]
              for op in families["player.interact"]["operations"]}
    assert all(any(x["symbol"] == "interaction_offers" for x in offers[name])
               for name in ("gift", "rent_lodging", "pickpocket", "sneak"))
    assert {op["dispatch"]["trigger_type"] for op in families["visual.cue"]["operations"]
            if op["source_evidence"]["local_offer_construction"]} == {
                "scene_start", "battle_start", "event_choice", "character_reference", "npc_reference", "new_location"}
    for op in families["visual.cue"]["operations"]:
        if op["dispatch"]["trigger_type"] not in {"scene_start", "battle_start"}:
            assert any(ref["symbol"] == "_visual_offers" for ref in op["source_evidence"]["local_offer_construction"])
    move, = families["actor.move"]["operations"]
    assert any(x["path"] == "world_engine/travel_offers.py" and x["symbol"] == "travel_options"
               for x in move["source_evidence"]["local_offer_construction"])
    operations = [operation for family in families.values() for operation in family["operations"]]
    summary = index["summary"]
    assert sum(summary["operations_by_static_route"].values()) == len(operations)
    assert summary["operations_without_runtime_scenario"] == sum(op["runtime_evidence"] == "unknown" for op in operations)
    assert summary["operations_with_static_selector_checks"] > summary["operations_with_scenario_evidence"]
    for operation in operations:
        router = operation["source_evidence"]["route"]["router"]
        assert router["path"] in index["working_source_sha256"]
        assert router["line"] > 0

    crafting = {operation["label"]: operation for operation in families["player.crafting.interact"]["operations"]}
    hooks = crafting["craft"]["source_evidence"]["route"]["hooks"]
    assert hooks["executor"]["hook"]["symbol"] == "_execute_crafting"
    assert any(ref["symbol"] == "PlayerCraftingKernel.dispatch" for ref in hooks["executor"]["selector_checks"])
    assert hooks["authority"]["domain_calls"][0]["symbol"] == "PlayerCraftingKernel.validate_references_db"
    menu = crafting["craft"]["source_evidence"]["local_offer_construction"][0]
    scopes = indexer.SourceEvidence(indexer.ROOT).local_choice_scopes()
    assert (menu["path"], menu["symbol"]) in scopes
    assert crafting["craft"]["trace"]["test_receipts"] == [indexer.CRAFTING_TEST]
    assert "execute" in crafting["craft"]["open_evidence"]["controller_stages"]["local_desktop"]
    abort = next(op for op in families["combat.end"]["operations"])
    assert abort["source_evidence"]["route"]["kind"] == "legacy router arm"
    assert abort["open_evidence"]["runtime_scenario"]


def test_employment_trace_separates_work_read_and_recovery(index):
    work = {o["label"]: o for o in families_by_id(index)["institutions.interact"]["operations"]}
    for label in ("work_offers", "work_shift", "accept_work_terms", "get_work_shift",
                  "resume_work_shift", "cancel_work_shift"):
        assert work[label]["trace"]["test_receipts"]
        assert work[label]["trace"]["consumers"]["autonomous_operator"] == "unknown"
    assert "zero minutes" in work["get_work_shift"]["trace"]["time_owner"]
    assert "remainder" in work["resume_work_shift"]["trace"]["time_owner"]
    assert "term" in work["accept_work_terms"]["trace"]["knowledge"]
    assert "player_employment_cancelled" in work["cancel_work_shift"]["trace"]["events"]
    stages = work["resume_work_shift"]["controller_stages"]
    assert stages["desktop_llm"]["execute"] == "unavailable in bridge"
    assert stages["desktop_llm"]["suggest"] == "scripted pay search"


def test_operation_conditions_time_and_writes_remain_branch_specific(index):
    families = families_by_id(index)
    crafting = {operation["label"]: operation for operation in families["player.crafting.interact"]["operations"]}
    craft_facts = crafting["craft"]["source_evidence"]["operation_facts"]
    assert any(fact["event_type"] == "player_crafting_completed" and fact["sensitivity"] == "PRIVATE"
               for fact in craft_facts["events"])
    assert any("station" in fact["condition"] and fact["kind"] == "marks unavailable if"
               for fact in craft_facts["physical_requirements"])
    assert any(fact.get("call", "").endswith("recipe_once_for_owner_db") for fact in craft_facts["state_changes"])
    assert "events" not in crafting["options"]["source_evidence"]["operation_facts"]
    assert crafting["options"]["trace"]["events"] == "unknown"
    rests = {op["dispatch"]["payload.rest_type"]: op["trace"]["time_terms"]
             for op in families["rules.generic"]["operations"] if op["dispatch"].get("operation") == "rest"}
    assert rests["short"]["maximum_minutes"] == 60
    assert rests["long"]["minimum_minutes"] == 480
    assert crafting["craft"]["trace"]["consumers"]["autonomous_operator"] == "unknown"


def test_visible_references_and_executable_time_plan_follow_the_selected_arm(index):
    families = families_by_id(index)
    routes = {op["label"]: op for op in families["space.route"]["operations"]}
    for mode, expected in {"map": "_resolve_route", "travel": "_resolve_location"}.items():
        targets = routes[mode]["source_evidence"]["route"]["authority"]["possible_domain_calls"]
        assert [target["symbol"] for target in targets] == [expected]
    travel_knowledge = routes["travel"]["source_evidence"]["operation_facts"]["knowledge"]
    assert any(fact.get("table") == "spatial_discoveries" and fact["role"] == "authority"
               for fact in travel_knowledge)
    assert routes["travel"]["runtime_evidence"] == "unknown"
    equipment = {op["label"]: op for op in families["equipment.interact"]["operations"]}
    for action, expected in {"snapshot": "NO_TIME", "equip": "ACTIVITY_TIME"}.items():
        operation = equipment[action]
        facts = operation["source_evidence"]["operation_facts"]["time_owner"]
        rules = [fact for fact in facts if fact["kind"] == "possible planner rule"]
        assert [rule["rule"] for rule in rules] == [expected]
        assert rules[0]["symbol"] == "_rule_for"
        assert operation["trace"]["time_owner"]["status"] == "partial static evidence"
    for operation in families["player.survival.interact"]["operations"]:
        facts = operation["source_evidence"]["operation_facts"]
        expected = int(operation["label"] == "consume")
        assert [fact["minutes"] for fact in facts["time_terms"]] == [expected]


def test_delegated_resolver_excludes_wrong_branch_and_dead_helper(tmp_path):
    package = tmp_path / "example"
    package.mkdir()
    (package / "provider.py").write_text(
        "def resolve(canonical):\n"
        "    if canonical['action'] == 'offer':\n"
        "        from .visibility import public_offer as resolve_offer\n"
        "        return resolve_offer(canonical)\n"
        "    from .visibility import unrelated\n"
        "    return unrelated(canonical)\n",
        encoding="utf-8",
    )
    (package / "visibility.py").write_text(
        "READ_ACTIONS = frozenset({'list'})\n"
        "def public_offer(params):\n"
        "    if str(params.get('action') or '') in READ_ACTIONS:\n"
        "        if foreign_target:\n"
        "            raise ValueError()\n"
        "    if params.get('offer') not in known_offers:\n"
        "        raise ValueError()\n"
        "def unrelated(params):\n"
        "    if hidden_target:\n"
        "        raise ValueError()\n",
        encoding="utf-8",
    )
    evidence = indexer.SourceEvidence(tmp_path)
    facts = evidence.operation_facts("example/provider.py", "resolve", "authority", (("action", "offer"),))
    assert [fact["condition"] for fact in facts["knowledge"]] == ["params.get('offer') not in known_offers"]
    assert all(fact["symbol"] == "public_offer" for group in facts.values() for fact in group)


@pytest.mark.parametrize("expression", ["actor_id == 'craft'", "'craft' in unread", "action == 'crafting'"])
def test_selector_checks_exclude_unrelated_string_mentions(expression):
    assert not indexer.selector_matches(ast.parse(expression, mode="eval").body, {"action": "craft"})


def test_local_choice_scope_follows_called_helpers_only(tmp_path):
    for module in ("standalone_trade_offers", "standalone_adventure_offers", "standalone_encounters",
                   "standalone_organization_offers", "standalone_party"):
        (tmp_path / f"{module}.py").write_text("", encoding="utf-8")
    (tmp_path / "standalone_options.py").write_text(
        "def local_options():\n    visible_helper()\n"
        "def personal_status():\n    pass\n"
        "def visible_helper():\n    nested_helper()\n"
        "def nested_helper():\n    pass\n"
        "def unrelated():\n    pass\n",
        encoding="utf-8",
    )
    scopes = indexer.SourceEvidence(tmp_path).local_choice_scopes()
    assert ("standalone_options.py", "visible_helper") in scopes
    assert ("standalone_options.py", "nested_helper") in scopes
    assert ("standalone_options.py", "unrelated") not in scopes
