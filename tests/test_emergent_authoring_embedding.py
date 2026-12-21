import pytest

from world_engine import WorldEngine
from world_engine.authoring import AuthoringKernel
from world_engine.population import PopulationKernel


@pytest.fixture
def world(tmp_path):
    engine = WorldEngine(tmp_path / "embedding-authoring.sqlite3")
    engine.ensure_campaign("c", "Residents", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_faction("c", "guild", "Guild")
    PopulationKernel(engine).save_cohort("c", "adults", "town", count=3, faction_id="guild", age_band="adult")
    return engine


def payload(*names):
    return {"npcs": [{"id": name, "name": name.title(), "location": "town", "faction_id": "guild",
                      "hp": 3, "max_hp": 3, "population_cohort_id": "adults"} for name in names]}


def counts(engine):
    with engine._db() as db:
        return (db.execute("SELECT count FROM population_cohorts WHERE campaign_id='c' AND id='adults'").fetchone()[0],
                db.execute("SELECT COUNT(*) FROM npcs WHERE campaign_id='c'").fetchone()[0])


def test_real_stage_dry_run_promote_conserves_and_does_not_reembed(world):
    world.author_stage("c", "residents", payload("mira", "orin"), mode="lazy")
    assert world.author_validate("c", "residents")["valid"]
    assert world.author_dry_run("c", "residents", days=1)["passed"]
    assert counts(world) == (3, 0)
    assert world.author_promote("c", "residents")["status"] == "promoted"
    assert counts(world) == (1, 2)
    world.author_stage("c", "duplicate", payload("mira"), mode="lazy")
    assert not world.author_validate("c", "duplicate")["valid"]
    assert counts(WorldEngine(world.db_path)) == (1, 2)


@pytest.mark.parametrize("kind", ["too_many", "wrong_location", "wrong_faction", "wrong_cohort", "duplicate", "dead"])
def test_invalid_conversion_rejected_before_promotion(world, kind):
    content = payload("mira")
    if kind == "too_many":
        content = payload("one", "two", "three", "four")
    elif kind == "duplicate":
        content = payload("mira", "mira")
    elif kind == "wrong_location":
        content["npcs"][0]["location"] = "elsewhere"
    elif kind == "wrong_faction":
        content["npcs"][0]["faction_id"] = None
    elif kind == "wrong_cohort":
        content["npcs"][0]["population_cohort_id"] = "other_campaign_cohort"
    else:
        content["npcs"][0]["status"] = "dead"
    world.author_stage("c", "invalid", content, mode="lazy")
    assert not world.author_validate("c", "invalid")["valid"]
    assert counts(world) == (3, 0)


def test_late_failure_rolls_back_people_and_cohorts(world, monkeypatch):
    original = PopulationKernel._embed_newly_authored_npc_from_cohort_db
    calls = []
    def fail_second(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("injected late conversion fault")
        return original(self, *args, **kwargs)
    monkeypatch.setattr(PopulationKernel, "_embed_newly_authored_npc_from_cohort_db", fail_second)
    with pytest.raises(RuntimeError, match="late conversion"):
        with world._write_db() as db:
            AuthoringKernel(world)._promote_payload_db(db, "c", payload("mira", "orin"), allow_locked=False)
    assert counts(world) == (3, 0)
