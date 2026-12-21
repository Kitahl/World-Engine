"""Generated origin state rehearses in the scratch world and binds promotion."""

import pytest

from world_engine import WorldEngine, origins
from world_engine.authoring import AuthoringKernel
from world_engine.economy import EconomyKernel
from world_engine.origins import OriginProfile


def _stage(tmp_path):
    engine = WorldEngine(tmp_path / "origin-rehearsal.sqlite3")
    engine.ensure_campaign("c", "Origin rehearsal", "1492-01-01T12:00:00+00:00")
    engine.stage_generated_world(
        "c", "origin", "origin-rehearsal-seed",
        dict(location_count=3, faction_count=2, npcs_per_faction=1, resource_count=1, quest_count=1),
        namespace="rehearsal",
    )
    return engine, AuthoringKernel(engine)


def _opening_state(engine):
    actor = engine.get_character("c", "rehearsal__character_start")
    economy = EconomyKernel(engine)
    with engine._db() as db:
        cash = economy._balance_db(db, "c", "character", actor["id"], "gp")
        timber = economy._inventory_qty_db(db, "c", "character", actor["id"], "rehearsal__item_timber")
        job = db.execute("SELECT title FROM npc_jobs WHERE campaign_id='c' AND id='origin_clerk'").fetchone()
    return actor["notes"].get("origin"), cash, timber, job["title"] if job else None


def test_origin_is_in_scratch_before_advancing_and_only_matching_origin_promotes(tmp_path, monkeypatch):
    engine, author = _stage(tmp_path)
    origin = OriginProfile(circumstance="employed", equipment="supplies")
    before = engine.get_campaign("c")
    advance = WorldEngine.advance_world
    observed = []

    def record(world, campaign_id, minutes, *args, **kwargs):
        assert world.db_path != engine.db_path
        observed.append(_opening_state(world))
        return advance(world, campaign_id, minutes, *args, **kwargs)

    monkeypatch.setattr(WorldEngine, "advance_world", record)
    rehearsal = author.dry_run("c", "origin", days=1, origin=origin)
    expected = (origin.model_dump(), 10, 2, "Town clerk (your appointment)")
    assert observed == [expected]
    assert rehearsal["passed"], rehearsal
    assert {"name": "origin_installable", "passed": True} in rehearsal["checks"]
    assert author.get_batch("c", "origin")["dry_run"]["origin_digest"] == rehearsal["origin_digest"]
    assert engine.get_campaign("c") == before
    with pytest.raises(KeyError):
        engine.get_character("c", "rehearsal__character_start")

    for different in (None, OriginProfile(circumstance="wealthy")):
        with pytest.raises(ValueError, match="origin must match"):
            author.promote("c", "origin", origin=different, require_origin_rehearsal=True)
        assert engine.get_campaign("c") == before

    assert author.promote("c", "origin", origin=origin, require_origin_rehearsal=True)["status"] == "promoted"
    assert _opening_state(engine) == expected
    assert engine.get_campaign("c")["world_time"] == before["world_time"]


def test_failed_origin_rehearsal_stops_before_advancing_and_cannot_promote(tmp_path, monkeypatch):
    engine, author = _stage(tmp_path)
    origin = OriginProfile(circumstance="employed")
    before = engine.get_campaign("c")
    install = origins.install_origin_db

    def fail_after_scratch_writes(world, db, *args):
        assert world.db_path != engine.db_path
        install(world, db, *args)
        raise ValueError("isolated origin fault")

    def unexpected_advance(*args, **kwargs):
        pytest.fail("the scratch clock advanced after origin setup failed")

    monkeypatch.setattr(origins, "install_origin_db", fail_after_scratch_writes)
    monkeypatch.setattr(WorldEngine, "advance_world", unexpected_advance)
    rehearsal = author.dry_run("c", "origin", days=1, origin=origin)
    assert not rehearsal["passed"] and rehearsal["days"] == 0
    assert rehearsal["checks"] == [{"name": "origin_installable", "passed": False}]
    batch = author.get_batch("c", "origin")
    assert batch["status"] == "dry_run_failed" and batch["dry_run"] == rehearsal
    with pytest.raises(ValueError, match="must pass"):
        author.promote("c", "origin", origin=origin, require_origin_rehearsal=True)
    assert engine.get_campaign("c") == before
    with pytest.raises(KeyError):
        engine.get_character("c", "rehearsal__character_start")


@pytest.mark.parametrize("bind_none", [True, False], ids=["explicit-no-origin", "legacy-unbound"])
def test_optional_origin_binding_preserves_legacy_trusted_promotion(tmp_path, bind_none):
    engine, author = _stage(tmp_path)
    kwargs = {"origin": None} if bind_none else {}
    rehearsal = author.dry_run("c", "origin", days=1, **kwargs)
    assert rehearsal["passed"], rehearsal
    assert ("origin_digest" in rehearsal) == bind_none
    origin = OriginProfile(circumstance="employed")

    message = "origin must match" if bind_none else "requires an origin rehearsal"
    with pytest.raises(ValueError, match=message):
        author.promote("c", "origin", origin=origin, require_origin_rehearsal=True)

    if bind_none:
        assert author.promote("c", "origin", require_origin_rehearsal=True)["status"] == "promoted"
        assert _opening_state(engine)[0] is None
    else:
        assert author.promote("c", "origin", origin=origin)["status"] == "promoted"
        assert _opening_state(engine)[0] == origin.model_dump()


def test_public_bootstrap_reports_only_the_allowlisted_origin_failure(tmp_path, monkeypatch):
    import app as api

    engine = WorldEngine(tmp_path / "public-origin-failure.sqlite3")
    monkeypatch.setattr(api, "engine", engine)
    slot = api.resolve_turn(api.ResolveTurnRequest(mode="new_game", save_name="Origin failure"))
    campaign_id = slot["campaign_id"]

    def reject(world, db, *args):
        assert world.db_path != engine.db_path
        raise ValueError("private origin fixture detail")

    monkeypatch.setattr(origins, "install_origin_db", reject)
    request = api.ResolveTurnRequest(
        mode="bootstrap", campaign_id=campaign_id, save_slot_id=slot["save_slot_id"],
        campaign_setup={"origin": {"circumstance": "employed"},
                        "config": {"location_count": 3, "faction_count": 2, "npcs_per_faction": 1,
                                   "resource_count": 1, "quest_count": 1}},
    )
    before = engine.get_campaign(campaign_id)
    with pytest.raises(api.HTTPException) as caught:
        api.resolve_turn(request)
    detail = caught.value.detail
    assert detail["code"] == "WORLD_BOOTSTRAP_DRY_RUN_FAILED"
    assert detail["stage"] == "dry_run" and detail["retryable"] is True
    assert detail["issues"] == [{"code": "WORLD_BOOTSTRAP_DRY_RUN_CHECK_FAILED", "check": "origin_installable"}]
    assert "private origin fixture detail" not in str(detail)
    assert engine.get_campaign(campaign_id) == before
