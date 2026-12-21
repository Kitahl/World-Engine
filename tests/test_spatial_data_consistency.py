from __future__ import annotations

import copy
import json
import sqlite3

import pytest

from world_engine.procedural import ProceduralWorldGenerator
from world_engine.spatial import (
    build_original_world,
    promote_spatial_package_db,
    semantic_digest,
)


def _redigest(package: dict) -> None:
    package["digest"] = semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )


@pytest.fixture(scope="module")
def authored_package() -> dict:
    return build_original_world(
        [
            {
                "id": "port",
                "name": "Authoritative Port",
                "description": "Original decorative copy.",
                "region": "coast",
            }
        ],
        seed="spatial-identity-authored",
        width=32,
        height=24,
    )["spatial"]


@pytest.fixture(scope="module")
def derived_region_package() -> dict:
    return build_original_world(
        [
            {
                "id": "port",
                "name": "Authoritative Port",
                "description": "Original decorative copy.",
            }
        ],
        seed="spatial-identity-derived",
        width=32,
        height=24,
    )["spatial"]


def _db(
    *,
    include_region: bool = True,
    include_description: bool = True,
    region: str = "coast",
) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE campaigns(id TEXT PRIMARY KEY)")
    optional_columns = ""
    if include_region:
        optional_columns += ",region TEXT NOT NULL"
    if include_description:
        optional_columns += ",description TEXT NOT NULL"
    db.execute(
        "CREATE TABLE locations("
        "campaign_id TEXT NOT NULL,id TEXT NOT NULL,name TEXT NOT NULL"
        f"{optional_columns},PRIMARY KEY(campaign_id,id),"
        "FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE)"
    )
    db.execute("INSERT INTO campaigns(id) VALUES('c')")
    columns = ["campaign_id", "id", "name"]
    values = ["c", "port", "Authoritative Port"]
    if include_region:
        columns.append("region")
        values.append(region)
    if include_description:
        columns.append("description")
        values.append("Authorized decorative rewrite.")
    db.execute(
        f"INSERT INTO locations({','.join(columns)}) VALUES("
        + ",".join("?" for _ in columns)
        + ")",
        values,
    )
    db.commit()
    return db


@pytest.mark.parametrize("mismatch", ["name", "region"])
def test_identity_mismatch_rejects_before_old_atlas_deletion(
    authored_package: dict, mismatch: str
) -> None:
    db = _db()
    promoted = promote_spatial_package_db(db, "c", authored_package)
    db.commit()
    old_digest = promoted["digest"]
    old_settlement = db.execute(
        "SELECT settlement_json FROM spatial_local_maps "
        "WHERE campaign_id='c' AND location_id='port'"
    ).fetchone()[0]

    candidate = copy.deepcopy(authored_package)
    if mismatch == "name":
        candidate["places"][0]["name"] = "Forged Port"
        candidate["local_maps"][0]["settlement"]["name"] = "Forged Port"
    else:
        candidate["places"][0]["region"] = "wrong-region"
    _redigest(candidate)

    db.execute("BEGIN")
    with pytest.raises(
        ValueError,
        match=rf"spatial place {mismatch} does not match authoritative location: port",
    ):
        promote_spatial_package_db(db, "c", candidate)
    assert db.execute(
        "SELECT semantic_digest FROM spatial_atlases WHERE campaign_id='c'"
    ).fetchone()[0] == old_digest
    assert db.execute(
        "SELECT settlement_json FROM spatial_local_maps "
        "WHERE campaign_id='c' AND location_id='port'"
    ).fetchone()[0] == old_settlement
    db.rollback()
    assert db.execute(
        "SELECT semantic_digest FROM spatial_atlases WHERE campaign_id='c'"
    ).fetchone()[0] == old_digest


def test_authorized_identity_update_accepts_regenerated_matching_package(
    authored_package: dict,
) -> None:
    db = _db()
    old = promote_spatial_package_db(db, "c", authored_package)
    db.commit()
    db.execute(
        "UPDATE locations SET name='Renewed Port',region='inland' "
        "WHERE campaign_id='c' AND id='port'"
    )
    regenerated = copy.deepcopy(authored_package)
    regenerated["places"][0]["name"] = "Renewed Port"
    regenerated["places"][0]["region"] = "inland"
    regenerated["local_maps"][0]["settlement"]["name"] = "Renewed Port"
    _redigest(regenerated)

    current = promote_spatial_package_db(db, "c", regenerated)
    assert current["digest"] != old["digest"]
    persisted = json.loads(
        db.execute(
            "SELECT settlement_json FROM spatial_local_maps "
            "WHERE campaign_id='c' AND location_id='port'"
        ).fetchone()[0]
    )
    assert persisted["name"] == "Renewed Port"


def test_minimal_schema_and_derived_default_region_remain_compatible(
    authored_package: dict, derived_region_package: dict
) -> None:
    minimal = _db(include_region=False, include_description=False)
    assert promote_spatial_package_db(minimal, "c", authored_package)["counts"] == {
        "places": 1,
        "routes": 0,
        "local_maps": 1,
    }

    full = _db(region="unknown")
    result = promote_spatial_package_db(full, "c", derived_region_package)
    assert result["counts"]["places"] == 1


@pytest.mark.parametrize("mode", ["original", "canonical"])
def test_biome_label_cannot_bypass_explicit_authoritative_region(
    authored_package: dict, mode: str
) -> None:
    candidate = copy.deepcopy(authored_package)
    candidate["mode"] = mode
    candidate["places"][0]["region"] = (
        f"{candidate['places'][0]['biome']} region"
    )
    _redigest(candidate)

    db = _db(region="coast")
    with pytest.raises(
        ValueError,
        match="spatial place region does not match authoritative location: port",
    ):
        promote_spatial_package_db(db, "c", candidate)


def test_procedural_original_regions_match_final_authoritative_locations() -> None:
    generated = ProceduralWorldGenerator().generate(
        "spatial-region-consistency",
        {
            "location_count": 3,
            "faction_count": 2,
            "npcs_per_faction": 1,
            "resource_count": 1,
            "quest_count": 1,
        },
        namespace="spatialcheck",
        spatial_spec={"mode": "original", "width": 48, "height": 32},
    )
    package = generated["payload"]["spatial"]
    authoritative_regions = {
        row["id"]: row["region"] for row in generated["payload"]["locations"]
    }
    assert {
        place["location_id"]: place["region"] for place in package["places"]
    } == authoritative_regions
    assert package["digest"] == semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )
