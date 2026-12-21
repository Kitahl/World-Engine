"""Opt-in pytest evidence for completed actions on the public turn router."""

from __future__ import annotations

import json
import sys
from collections import Counter
from contextvars import ContextVar
from functools import cache, wraps
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest


def pytest_addoption(parser):
    parser.addoption("--action-witness", metavar="PATH", help="write completed public actions from passing tests")


def pytest_configure(config):
    if path := config.getoption("--action-witness"):
        if getattr(config.option, "numprocesses", None) or hasattr(config, "workerinput"):
            raise pytest.UsageError("--action-witness requires a single pytest process")
        config.pluginmanager.register(ActionWitness(Path(path)), "public-action-witness")


@cache
def operation_rows(capability):
    from scripts.action_controller_index import contract_operations
    from world_engine.action_contracts import action_input_schema

    return contract_operations(capability, action_input_schema(capability))


def operation_id(capability, parameters):
    """Match the index's exact selectors and branch fields against canonical inputs."""
    missing = object()

    def value_at(path):
        value = parameters
        for field in path.split("."):
            if not isinstance(value, dict) or field not in value:
                return missing
            value = value[field]
        return value

    matches = []
    for row in operation_rows(capability):
        required = set(row["inputs"]["required"])
        allowed = required.union(row["inputs"]["optional"])
        if not required <= parameters.keys() <= allowed:
            continue
        if all(value_at(path) == expected for path, expected in row["dispatch"].items()):
            matches.append(row["action_id"])
    return matches[0] if len(matches) == 1 else None


def _controller(frame):
    through_api = False
    while frame:
        module = frame.f_globals.get("__name__")
        if module == "standalone_player" and frame.f_code.co_qualname == "PlayerSession._apply":
            return "desktop"
        if module == "app" and frame.f_code.co_name == "resolve_turn":
            through_api = True
        frame = frame.f_back
    return "http" if through_api else "router"


class ActionWitness:
    def __init__(self, path):
        self.path = path
        self.active_call = None
        self.candidates = {}
        self.passing = {}
        self.rows = set()
        self.patch = pytest.MonkeyPatch()

    def pytest_sessionstart(self):
        from world_engine.turn_router import TurnRouter

        original_turn = TurnRouter.resolve_turn
        original_execute = TurnRouter._execute_capability
        executing = ContextVar("public_action_witness_execution", default=None)

        @wraps(original_execute)
        def execute(router, campaign_id, actor_kind, actor_id, capability_id, params, **kwargs):
            frame = sys._getframe(1)
            result = original_execute(router, campaign_id, actor_kind, actor_id, capability_id, params, **kwargs)
            calls = executing.get()
            if calls is not None and frame.f_code is original_turn.__code__ and kwargs.get("enforce_pbem") is True:
                calls.add((frame.f_locals.get("intent_id"), capability_id))
            return result

        @wraps(original_turn)
        def resolve(router, campaign_id, **kwargs):
            active = self.active_call
            if (active is None or kwargs.get("enforce_pbem") is not True
                    or str(kwargs.get("mode") or "execute").lower() != "execute"):
                return original_turn(router, campaign_id, **kwargs)
            controller = _controller(sys._getframe(1))
            calls = set()
            token = executing.set(calls)
            try:
                result = original_turn(router, campaign_id, **kwargs)
            finally:
                executing.reset(token)
            if result.get("authoritative") and result.get("public_boundary_enforced") and not result.get("idempotent_replay"):
                completed = {(step["intent_id"], step["capability_id"]) for step in result.get("steps", ())
                             if step["status"] == "completed"}
                plan = result.get("capability_plan", ())
                identity_counts = Counter((item["intent_id"], item["capability_id"]) for item in plan)
                for item in plan:
                    identity = (item["intent_id"], item["capability_id"])
                    if identity in completed and identity in calls and identity_counts[identity] == 1:
                        action = operation_id(item["capability_id"], item["parameters"])
                        if action is not None:
                            active.add((action, controller))
            return result

        self.patch.setattr(TurnRouter, "resolve_turn", resolve)
        self.patch.setattr(TurnRouter, "_execute_capability", execute)

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(self, item):
        candidate = set()
        self.candidates[item.nodeid] = candidate
        self.active_call = candidate
        try:
            yield
        finally:
            self.active_call = None

    def pytest_runtest_logreport(self, report):
        passes = self.passing.setdefault(report.nodeid, set())
        if report.passed and not getattr(report, "wasxfail", False):
            passes.add(report.when)
        if report.when == "teardown":
            candidate = self.candidates.pop(report.nodeid, set())
            if passes == {"setup", "call", "teardown"}:
                # Parameter display IDs may contain fixture values. The
                # unparameterized node selects the same test function.
                test = report.nodeid.split("[", 1)[0]
                self.rows.update((action, controller, test) for action, controller in candidate)
            self.passing.pop(report.nodeid, None)

    def pytest_sessionfinish(self):
        self.patch.undo()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        records = [dict(action_id=action, controller=controller, test=test)
                   for action, controller, test in sorted(self.rows)]
        with NamedTemporaryFile(mode="w", dir=self.path.parent, encoding="utf-8", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(records, handle, indent=2)
            handle.write("\n")
        try:
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
