"""Optional pytest observer for selected C3 tests with disposable profiles.

Use with the guarded C3 fixtures only. Keep public opportunity counts separate
from the offers that reach a particular character after promotion or travel.
"""
import json
from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption("--site-records", type=Path)


@pytest.fixture(autouse=True)
def observe_sites(request, tmp_path, monkeypatch):
    out = request.config.getoption("--site-records")
    if not out:
        return
    if not request.node.name.startswith("test_") or not request.path.name.startswith("test_c3_"):
        raise pytest.UsageError("Use only the C3 disposable scenarios")
    from world_engine.procedural import ProceduralWorldGenerator
    from standalone_player import PlayerSession
    from scripts.action_witness import operation_id

    original = ProceduralWorldGenerator.generate
    publish = PlayerSession._publish
    observations = []
    manifests = {}

    def capture(generator, seed, *args, **kwargs):
        result = original(generator, seed, *args, **kwargs)
        manifest = result["manifest"]
        if "site_opportunities" in manifest:
            snapshot = dict(seed=result["seed"], resource_count=result["config"]["resource_count"],
                            generation_digest=result["content_digest"], sites=manifest["site_opportunities"],
                            commission=manifest.get("workshop_commission"), visits=[])
            if snapshot["generation_digest"] not in manifests:
                manifests[snapshot["generation_digest"]] = snapshot
                observations.append(snapshot)
        return result

    def scene(player, *args, **kwargs):
        view = publish(player, *args, **kwargs)
        engine = player._app.engine
        if not engine.db_path.resolve().is_relative_to(tmp_path.resolve()):
            raise AssertionError("Only observe the current disposable profile")
        if not observations:
            return view
        site = view["location_id"]
        generated = observations[-1]
        if not any(row["location_id"] == site for row in generated["sites"]):
            return view
        choices = sorted({name for offer in view["options"]
                          if (name := operation_id(offer["capability"], offer["parameters"]))})
        with engine._db() as db:
            work = [dict(row) for row in db.execute(
                """SELECT j.status, j.capacity,
                          (SELECT COUNT(*) FROM npc_job_reservations r
                           WHERE r.campaign_id=j.campaign_id AND r.job_id=j.id AND r.status='active'
                           AND (r.expires_world_time IS NULL OR r.expires_world_time > ?)) AS occupied
                     FROM npc_jobs j WHERE j.campaign_id=? AND j.location_id=?
                     AND json_type(j.metadata_json,'$.employment_terms')='object'
                     ORDER BY j.id""", (view["world_time"], view["campaign_id"], site))]
        snapshot = dict(location_id=site, revision=view["expected_revision"],
                        gp=view["balances"].get("gp", 0), employment=work, published=choices)
        visits = generated["visits"]
        if not visits or visits[-1] != snapshot:
            visits.append(snapshot)
        return view

    monkeypatch.setattr(ProceduralWorldGenerator, "generate", capture)
    monkeypatch.setattr(PlayerSession, "_publish", scene)
    request.node._site_observations = observations


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.passed and not hasattr(report, "wasxfail"):
        item._site_passes = getattr(item, "_site_passes", 0) + 1
    if report.when == "teardown" and getattr(item, "_site_passes", 0) == 3:
        observations = getattr(item, "_site_observations", None)
        if observations:
            out = item.config.getoption("--site-records")
            with out.open("a", encoding="utf-8") as stream:
                print(json.dumps(dict(test=item.path.name + "::" + item.name, worlds=observations)),
                      file=stream)
    return report
