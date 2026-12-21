"""Regressions for directly observed MyGPT exploration failures."""
from world_engine import WorldEngine
from world_engine.agency import AgencyKernel
from world_engine.economy import EconomyKernel
from scripts.headless_player_v511 import _safe_investigation_result


def test_repeated_public_directory_survey_is_not_a_new_discovery(tmp_path):
    engine = WorldEngine(tmp_path / "survey.sqlite3")
    engine.ensure_campaign("c")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    EconomyKernel(engine).save_market("c", "market", "town", "Market")
    kernel = AgencyKernel(engine)
    for _ in range(2):
        with engine._db() as db:
            result = kernel._public_investigation_discovery_db(db, "c", "hero")
        assert result["discovered_count"] == 0
        assert result["observed_count"] == 1
        assert result["outcome"] == "no_new_discoveries"
        assert _safe_investigation_result({"discovery": result})["discovered_count"] == 0


def test_local_exit_reports_only_authoritative_finite_distance(tmp_path):
    engine = WorldEngine(tmp_path / "routes.sqlite3")
    engine.ensure_campaign("c")
    for location in ("town", "near", "far", "unknown", "bad"):
        engine.upsert_location("c", location, location.title())
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.save_location_link("c", "town", "near", 3,
                              metadata={"distance_miles": 7.5, "secret": "CANARY"})
    engine.save_location_link("c", "near", "far", 6, metadata={"distance_miles": 15})
    engine.save_location_link("c", "town", "unknown", 10)
    engine.save_location_link("c", "town", "bad", 1, metadata={"distance_miles": True})
    exits = {row["destination_id"]: row for row in
             engine.get_world_context("c", "town")["player_scene"]["exits"]}
    assert exits["near"]["distance_miles"] == 7.5
    assert exits["near"]["travel_hours"] == 3
    assert "distance_miles" not in exits["unknown"]
    assert "distance_miles" not in exits["bad"]
    assert "far" not in exits
    assert "CANARY" not in str(exits)
