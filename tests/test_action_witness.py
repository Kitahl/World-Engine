import json
import os
from pathlib import Path

import pytest

from scripts.action_witness import operation_id
from world_engine.action_contracts import validate_action


pytest_plugins = ("pytester",)


@pytest.mark.parametrize(("capability", "parameters", "suffix"), [
    ("rules.generic", {"operation": "rest", "payload": {"rest_type": "short"}}, "rest / short"),
    ("rules.generic", {"operation": "rest", "payload": {"rest_type": "long"}}, "rest / long"),
    ("rules.check", {"skill": "persuasion"}, "skill"),
    ("rules.check", {"ability": "cha"}, "ability"),
    ("rules.check", {"pbem_fpc": {"skill": "persuasion"}}, "pbem_fpc (skill or ability)"),
    ("space.route", {"start": {"map_id": "map", "x": 0, "y": 0},
                     "goal": {"map_id": "map", "x": 2, "y": 1}}, "map"),
    ("space.route", {"mode": "travel", "destination": "goal"}, "travel"),
])
def test_canonical_operation_matches_exact_branch(capability, parameters, suffix):
    assert operation_id(capability, validate_action(capability, parameters)) == f"{capability}:{suffix}"


def test_missing_or_ambiguous_selector_gives_no_credit():
    assert operation_id("rules.generic", {"operation": "rest", "payload": {}}) is None
    assert operation_id("rules.check", {"mode": "normal", "skill": "persuasion", "ability": "charisma"}) is None


def test_recorder_keeps_only_real_completed_actions_in_passing_tests(pytester, monkeypatch):
    source = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("PYTHONPATH", str(source) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    pytester.makepyfile(test_example='''
        import pytest
        from world_engine import WorldEngine
        from world_engine.turn_router import TurnRouter

        @pytest.fixture(scope="module")
        def world(tmp_path_factory):
            engine = WorldEngine(tmp_path_factory.mktemp("witness-world") / "private.sqlite3")
            engine.ensure_campaign("private-campaign", "Private Campaign", "2020-01-01T08:00:00+00:00")
            engine.upsert_location("private-campaign", "private-town", "Private Town")
            engine.upsert_character("private-campaign", "private-character", "Private Character", location="private-town")
            engine.ensure_save_slot_for_campaign("private-campaign", active_character_id="private-character", activate=True)
            return engine

        def read(world, key, *, mode="execute", enforce_pbem=True, parameters=None):
            return world.resolve_turn(
                "private-campaign", actor_kind="character", actor_id="private-character",
                mode=mode, enforce_pbem=enforce_pbem, idempotency_key=key,
                intents=[{"capability": "player.interact", "parameters": parameters or {"action": "options"}}],
            )

        @pytest.mark.parametrize("key", ["private-parameter-value"])
        def test_pass(world, key):
            assert read(world, key)["status"] == "completed"

        def test_failed(world):
            assert read(world, "failed")["status"] == "completed"
            pytest.fail("deliberate test failure")

        def test_skipped(world):
            assert read(world, "skipped")["status"] == "completed"
            pytest.skip("deliberate skip")

        @pytest.mark.xfail(reason="deliberate expected failure")
        def test_expected_failure(world):
            assert read(world, "expected-failure")["status"] == "completed"
            pytest.fail("deliberate expected failure")

        @pytest.fixture
        def broken_teardown():
            yield
            pytest.fail("deliberate teardown failure")

        def test_bad_teardown(world, broken_teardown):
            assert read(world, "teardown")["status"] == "completed"

        @pytest.fixture
        def existing(world):
            assert read(world, "existing")["status"] == "completed"
            return world

        def test_replay_only(existing):
            assert read(existing, "existing")["idempotent_replay"] is True

        def test_plan_only(world):
            assert read(world, "plan", mode="plan")["status"] == "planned"

        def test_trusted_internal_only(world):
            assert read(world, "internal", enforce_pbem=False)["status"] == "completed"

        def test_rejected_step(world):
            result = read(world, "rejected", parameters={"action": "pickpocket", "npc_id": "private-absent"})
            assert result["steps"][0]["status"] != "completed"

        def test_mock_execution_not_counted(world, monkeypatch):
            monkeypatch.setattr(TurnRouter, "_execute_capability", lambda *args, **kwargs: {"fake": True})
            result = read(world, "mocked")
            assert result["steps"][0]["result"] == {"fake": True}
    ''')
    report = pytester.path / "witness.json"
    result = pytester.runpytest_subprocess("-q", "-p", "no:cacheprovider", "-p", "scripts.action_witness",
                                           f"--action-witness={report}")
    result.assert_outcomes(passed=7, failed=1, skipped=1, xfailed=1, errors=1)
    assert json.loads(report.read_text(encoding="utf-8")) == [
        {"action_id": "player.interact:options", "controller": "router", "test": "test_example.py::test_pass"},
    ]
