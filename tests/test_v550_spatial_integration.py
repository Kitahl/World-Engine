from __future__ import annotations

import copy
import json

import pytest

from world_engine.desktop import DesktopProjectionKernel
from world_engine.engine import WorldEngine
from world_engine.procedural import ProceduralWorldGenerator
from world_engine.spatial import WESPACE_VERSION, semantic_digest

SMALL_CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 1,
    "resource_count": 1,
    "quest_count": 1,
}


def test_low_level_generator_default_remains_exact_wegen_2_golden() -> None:
    result = ProceduralWorldGenerator().generate(
        "v550-legacy-golden", SMALL_CONFIG, namespace="golden"
    )

    assert result["content_digest"] == (
        "a878508d32a12c23755e0a59163fd24148d445f43cc9728e488b4460f5ef5152"
    )
    assert result["manifest"]["payload_digest"] == (
        "120ade041e0122ed799b7e55890a84fbfe35747e9a78427c2d60873909852279"
    )
    assert "spatial" not in result["payload"]
    assert "spatial" not in result["manifest"]


def test_original_spatial_generation_is_deterministic_and_canonical_is_closed() -> None:
    generator = ProceduralWorldGenerator()
    first = generator.generate(
        "atlas-seed",
        SMALL_CONFIG,
        namespace="atlas",
        spatial_spec={"mode": "original", "width": 48, "height": 32},
    )
    second = generator.generate(
        "atlas-seed",
        SMALL_CONFIG,
        namespace="atlas",
        spatial_spec={"mode": "original", "width": 48, "height": 32},
    )

    assert first == second
    package = first["payload"]["spatial"]
    assert package["contract"] == WESPACE_VERSION
    assert package["mode"] == "original"
    assert first["manifest"]["spatial"]["digest"] == package["digest"]
    assert all(location["x"] is not None and location["y"] is not None for location in first["payload"]["locations"])
    assert all(float(link["travel_hours"]) > 0 for link in first["payload"]["location_links"])
    assert package["local_maps"]
    world_biomes = {
        location["id"]: location["state"]["biome"]
        for location in first["payload"]["locations"]
    }
    assert all(
        climate["state"]["biome"] == world_biomes[climate["scope_id"]]
        for climate in first["payload"]["climates"]
    )
    assert all(
        location["state"]["terrain_biome"]
        == next(
            place["biome"]
            for place in package["places"]
            if place["location_id"] == location["id"]
        )
        for location in first["payload"]["locations"]
    )

    with pytest.raises(ValueError, match="trusted pack"):
        generator.generate(
            "canonical-without-authority",
            SMALL_CONFIG,
            namespace="closed",
            spatial_spec={"mode": "canonical"},
        )
    canonical_pack = copy.deepcopy(package)
    canonical_pack["mode"] = "canonical"
    canonical_pack["atlas"]["provenance"].update(
        {
            "source_name": "Synthetic integration fixture",
            "source_uri": "fixture://v550-canonical",
            "license": "test-only",
            "content_sha256": "1" * 64,
            "coordinate_reference": "fixture miles",
        }
    )
    for index, place in enumerate(canonical_pack["places"]):
        place["name"] = f"Canonical Place {index + 1}"
        place["description"] = f"Licensed canonical description {index + 1}."
        place["region"] = "Canonical Test Region"
        canonical_pack["local_maps"][index]["settlement"]["name"] = place["name"]
    canonical_pack.pop("digest")
    trusted_digest = semantic_digest(canonical_pack)
    canonical_pack["digest"] = trusted_digest
    canonical = generator.generate(
        "atlas-seed",
        SMALL_CONFIG,
        namespace="atlas",
        spatial_spec={
            "mode": "canonical",
            "pack": canonical_pack,
            "trusted_sha256": trusted_digest,
        },
    )
    assert canonical["payload"]["spatial"]["mode"] == "canonical"
    assert [
        (row["x"], row["y"]) for row in canonical["payload"]["locations"]
    ] == [
        (place["x_miles"], place["y_miles"])
        for place in canonical_pack["places"]
    ]
    assert len(canonical["payload"]["location_links"]) == len(
        canonical_pack["routes"]
    )
    assert [row["name"] for row in canonical["payload"]["locations"]] == [
        place["name"] for place in canonical_pack["places"]
    ]
    assert [row["region"] for row in canonical["payload"]["locations"]] == [
        place["region"] for place in canonical_pack["places"]
    ]
    with pytest.raises(ValueError, match="requires bootstrap"):
        generator.generate(
            "unsafe-partial-atlas",
            SMALL_CONFIG,
            namespace="east",
            mode="expansion",
            anchor_location_id="existing",
            spatial_spec={"mode": "original"},
        )


def test_stage_26_validate_dry_run_promote_and_fog_safe_projection(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "spatial.sqlite3")
    engine.ensure_campaign("c", "Spatial integration")
    revision = int(engine.get_campaign("c")["revision"])
    staged = engine.stage_generated_world(
        "c",
        "spatial_batch",
        "spatial-world",
        SMALL_CONFIG,
        namespace="spatial",
        expected_revision=revision,
        spatial_spec={"mode": "original", "width": 48, "height": 32},
    )

    assert staged["batch"]["status"] == "staged"
    validation = engine.author_validate("c", "spatial_batch")
    assert validation["valid"], validation
    assert validation["counts"]["spatial"] == 1
    dry_run = engine.author_dry_run("c", "spatial_batch", days=1)
    assert dry_run["passed"], dry_run
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM spatial_atlases WHERE campaign_id='c'"
        ).fetchone()[0] == 0
    assert engine.author_promote("c", "spatial_batch")["status"] == "promoted"

    with engine._db() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == WorldEngine.SCHEMA_VERSION
        feature = db.execute(
            "SELECT feature_version,details_json FROM we42_schema_features "
            "WHERE feature_id='authoritative_spatial_cartography'"
        ).fetchone()
        assert feature["feature_version"] == WESPACE_VERSION
        assert json.loads(feature["details_json"])["schema_stage"] == 26
        spatial_tables = {
            str(row["name"])
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'spatial_%'"
            )
        }
        assert spatial_tables

    character_id = "spatial__character_start"
    projection = DesktopProjectionKernel(engine, "c", character_id).snapshot()
    assert projection["world_map"]["locations"]
    spatial_projection = projection["world_map"]["spatial"]
    assert spatial_projection["available"] is True
    assert spatial_projection["regional"]["svg_text"].startswith("<svg")
    assert spatial_projection["regional"]["locations"]
    assert spatial_projection["regional"]["unit"] == "miles"
    assert spatial_projection["regional"]["extent"].endswith(" miles")
    assert "mapwright 0.27.1" in spatial_projection["regional"]["provenance"]
    assert spatial_projection["selected_local"]["svg_text"].startswith("<svg")
    assert spatial_projection["selected_local"]["meters_per_unit"] == 10.0
    assert spatial_projection["selected_local"]["width_m"] > 0
    assert spatial_projection["selected_local"]["location_id"] == (
        projection["world_map"]["current_location_id"]
    )
    assert "spatial" not in projection

    hidden_id = "spatial__location_02"
    with engine._write_db() as db:
        db.execute(
            "UPDATE locations SET tags_json='[]',state_json='{}' "
            "WHERE campaign_id='c' AND id=?",
            (hidden_id,),
        )
    fogged = DesktopProjectionKernel(engine, "c", character_id).snapshot()
    encoded = json.dumps(fogged["world_map"]["spatial"], sort_keys=True)
    assert hidden_id not in encoded
    assert all(
        route["from_id"] != hidden_id and route["to_id"] != hidden_id
        for route in fogged["world_map"]["spatial"]["regional"]["routes"]
    )


def test_invalid_spatial_package_rolls_back_the_entire_live_promotion(tmp_path) -> None:
    engine = WorldEngine(tmp_path / "atomic.sqlite3")
    engine.ensure_campaign("c", "Atomic spatial promotion")
    engine.stage_generated_world(
        "c",
        "atomic_batch",
        "atomic-spatial",
        SMALL_CONFIG,
        namespace="atomic",
        expected_revision=int(engine.get_campaign("c")["revision"]),
        spatial_spec={"mode": "original", "width": 48, "height": 32},
    )
    assert engine.author_validate("c", "atomic_batch")["valid"]
    assert engine.author_dry_run("c", "atomic_batch", days=1)["passed"]

    with engine._write_db() as db:
        row = db.execute(
            "SELECT payload_json FROM authoring_batches "
            "WHERE campaign_id='c' AND id='atomic_batch'"
        ).fetchone()
        payload = json.loads(row["payload_json"])
        payload["spatial"]["digest"] = "0" * 64
        db.execute(
            "UPDATE authoring_batches SET payload_json=? "
            "WHERE campaign_id='c' AND id='atomic_batch'",
            (engine._dumps(payload),),
        )

    with pytest.raises(ValueError, match="digest"):
        engine.author_promote("c", "atomic_batch")
    with engine._db() as db:
        for table in (
            "locations",
            "location_links",
            "characters",
            "spatial_atlases",
            "spatial_places",
            "spatial_routes",
            "spatial_local_maps",
        ):
            assert db.execute(
                f"SELECT COUNT(*) FROM {table} WHERE campaign_id='c'"
            ).fetchone()[0] == 0, table


def test_public_bootstrap_generates_original_and_named_settings_without_pack(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app as api

    local_engine = WorldEngine(tmp_path / "public-bootstrap.sqlite3")
    monkeypatch.setattr(api, "engine", local_engine)
    original = api.ResolveTurnRequest(
        campaign_id="new_world",
        mode="bootstrap",
        campaign_setup={
            "seed": "public-map",
            "namespace": "publicmap",
            "config": SMALL_CONFIG,
        },
    )
    result = api._bootstrap_campaign(original)
    assert result["status"] == "ready"
    projection = DesktopProjectionKernel(
        local_engine, "new_world", result["actor_id"]
    ).snapshot()
    assert projection["world_map"]["spatial"]["contract"] == WESPACE_VERSION

    canonical = api.ResolveTurnRequest(
        campaign_id="canonical_world",
        mode="bootstrap",
        campaign_setup={
            "seed": "canonical",
            "namespace": "canonical",
            "spatial_mode": "canonical",
            "config": SMALL_CONFIG,
        },
    )
    named_result = api._bootstrap_campaign(canonical)
    assert named_result["status"] == "ready"
    named_projection = DesktopProjectionKernel(
        local_engine, "canonical_world", named_result["actor_id"]
    ).snapshot()
    assert named_projection["world_map"]["spatial"]["contract"] == WESPACE_VERSION
    assert local_engine.get_world_bible("canonical_world")["bible"]["spatial_mode"] == "original"
