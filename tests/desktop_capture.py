"""Opt-in pytest plugin. Capture only disposable pre-turn databases for desktop checks."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import zlib

import pytest

from scripts.action_witness import operation_id


def pytest_addoption(parser):
    parser.addoption("--desktop-cases", type=Path)


@pytest.fixture(autouse=True)
def capture_desktop_cases(tmp_path, monkeypatch, request):
    from world_engine.turn_router import TurnRouter
    from world_engine.action_contracts import validate_action
    out = request.config.getoption("--desktop-cases")
    if not out:
        return
    original = TurnRouter.resolve_turn
    captured = []

    def resolve(router, campaign_id, **kwargs):
        if (kwargs.get("enforce_pbem") is not True or kwargs.get("actor_kind") != "character"
                or kwargs.get("mode", "execute") != "execute" or not kwargs.get("intents")
                or not router.e.db_path.resolve().is_relative_to(tmp_path.resolve())):
            return original(router, campaign_id, **kwargs)
        with closing(sqlite3.connect(router.e.db_path.as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(":memory:")) as snapshot:
                src.backup(snapshot)
                result = original(router, campaign_id, **kwargs)
                if (not result.get("authoritative") or result.get("idempotent_replay")
                        or not result.get("public_boundary_enforced")):
                    return result
                complete = {(s["intent_id"], s["capability_id"]) for s in result.get("steps", [])
                            if s["status"] == "completed"}
                rows = []
                for item in result.get("capability_plan", []):
                    cap = item["capability_id"]
                    if (item["intent_id"], cap) not in complete:
                        continue
                    parameters = validate_action(cap, item["parameters"])
                    action = operation_id(cap, parameters)
                    if action:
                        rows.append(dict(operation=action, capability=cap, parameters=parameters))
                if rows:
                    import uuid
                    name = uuid.uuid4().hex + ".dbz"
                    (out / name).write_bytes(zlib.compress(snapshot.serialize(), 1))
                    node = request.node.nodeid.split("[", 1)[0]
                    captured.append(dict(test="tests/" + node.rsplit("tests/", 1)[-1], file=name,
                                         campaign=campaign_id, actor=kwargs["actor_id"], rows=rows))
                return result

    monkeypatch.setattr(TurnRouter, "resolve_turn", resolve)
    request.node._desktop_cases = (out, captured)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.passed and not hasattr(report, "wasxfail"):
        item._desktop_passes = getattr(item, "_desktop_passes", 0) + 1
    if report.when == "teardown" and getattr(item, "_desktop_passes", 0) == 3:
        if hasattr(item, "_desktop_cases"):
            out, rows = item._desktop_cases
            with (out / "samples.jsonl").open("a", encoding="utf-8") as stream:
                for row in rows:
                    print(json.dumps(row), file=stream)
    return report
