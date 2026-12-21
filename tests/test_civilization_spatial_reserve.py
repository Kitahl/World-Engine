from __future__ import annotations

import copy

import pytest
from mapwright import Settlement, Ward

from world_engine.procedural import ProceduralWorldGenerator
from world_engine.spatial import (
    DEVELOPMENT_RESERVE_VERSION,
    _expanded_site,
    _polyline_intersects_polygon,
    _reserve_development_sites,
    build_original_world,
    semantic_digest,
    validate_spatial_package,
)

CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 2,
    "resource_count": 6,
    "quest_count": 1,
}
SEED = "civilization-release-test"
NAMESPACE = "living"


def _locations() -> list[dict]:
    return ProceduralWorldGenerator().generate(SEED, CONFIG)["payload"]["locations"]


def _build(*, reserve: bool | None = None) -> dict:
    kwargs = {}
    if reserve is not None:
        kwargs["reserve_development"] = reserve
    return build_original_world(
        _locations(),
        seed=SEED,
        namespace=NAMESPACE,
        **kwargs,
    )


def test_opt_in_reserve_preserves_legacy_and_nonlot_geography() -> None:
    legacy = _build()
    assert _build(reserve=False) == legacy
    reserved = _build(reserve=True)
    assert reserved == _build(reserve=True)
    assert validate_spatial_package(reserved["spatial"]) == reserved["spatial"]

    assert reserved["locations"] == legacy["locations"]
    assert reserved["location_links"] == legacy["location_links"]
    assert reserved["spatial"]["places"] == legacy["spatial"]["places"]
    assert reserved["spatial"]["routes"] == legacy["spatial"]["routes"]
    assert (
        reserved["spatial"]["atlas"]["terrain"]
        == legacy["spatial"]["atlas"]["terrain"]
    )
    assert (
        reserved["spatial"]["atlas"]["features"]
        == legacy["spatial"]["atlas"]["features"]
    )

    counts = []
    for before, after in zip(
        legacy["spatial"]["local_maps"],
        reserved["spatial"]["local_maps"],
        strict=True,
    ):
        before_geometry = before["settlement"]
        after_geometry = after["settlement"]
        assert after_geometry["lots"] == before_geometry["lots"]
        assert after_geometry["streets"] == before_geometry["streets"]
        assert after_geometry["gates"] == before_geometry["gates"]
        assert after_geometry["wall"] == before_geometry["wall"]
        assert after_geometry["landmark"] == before_geometry["landmark"]
        assert after_geometry["wards"][: len(before_geometry["wards"])] == (
            before_geometry["wards"]
        )
        reserve = after["metadata"]["development_reserve"]
        assert reserve["contract"] == DEVELOPMENT_RESERVE_VERSION
        assert reserve["road_clearance"] == pytest.approx(0.5)
        assert reserve["removed_lot_ids"] == []
        assert len(reserve["sites"]) == 4
        settlement = Settlement.from_dict(after_geometry)
        assert all(
            not _polyline_intersects_polygon(
                list(street.path),
                _expanded_site(site["footprint"], reserve["road_clearance"]),
            )
            for site in reserve["sites"]
            for street in settlement.streets
        )
        counts.append(len(reserve["sites"]))
    assert counts == [4, 4, 4]


def test_reserve_contract_is_bounded_and_rejects_forged_geometry() -> None:
    with pytest.raises(TypeError, match="boolean"):
        build_original_world(
            _locations(),
            seed=SEED,
            namespace=NAMESPACE,
            reserve_development=1,
        )

    package = copy.deepcopy(_build(reserve=True)["spatial"])
    site = package["local_maps"][0]["metadata"]["development_reserve"]["sites"][0]
    site["footprint"][0][0] = -1
    package["digest"] = semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )
    with pytest.raises(ValueError, match="development reserve"):
        validate_spatial_package(package)

    package = copy.deepcopy(_build(reserve=True)["spatial"])
    package["local_maps"][0]["metadata"]["development_reserve"][
        "removed_lot_ids"
    ] = [10**100]
    package["digest"] = semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )
    with pytest.raises(ValueError, match="removed_lot_ids"):
        validate_spatial_package(package)


def test_reserve_rejects_street_overlap_and_requires_atlas_opt_in() -> None:
    package = copy.deepcopy(_build(reserve=True)["spatial"])
    site = package["local_maps"][0]["metadata"]["development_reserve"]["sites"][0]
    min_x, min_y = site["footprint"][0]
    package["local_maps"][0]["settlement"]["streets"].append(
        {
            "kind": "minor",
            "path": [[min_x - 1.0, min_y + 3.0], [min_x + 7.0, min_y + 3.0]],
        }
    )
    package["digest"] = semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )
    with pytest.raises(ValueError, match="street"):
        validate_spatial_package(package)

    package = copy.deepcopy(_build(reserve=True)["spatial"])
    package["atlas"]["provenance"]["settings"].pop("reserve_development")
    package["digest"] = semantic_digest(
        {key: value for key, value in package.items() if key != "digest"}
    )
    with pytest.raises(ValueError, match="provenance opt-in"):
        validate_spatial_package(package)


def test_no_annex_space_is_a_valid_empty_reserve() -> None:
    settlement = Settlement(
        width=10,
        height=10,
        name="Bounded",
        footprint=[(0, 0), (10, 0), (10, 10), (0, 10)],
        wards=[
            Ward(
                id=0,
                polygon=[(0, 0), (10, 0), (10, 10), (0, 10)],
                center=(5, 5),
                name="Only Ward",
                kind="residential",
            )
        ],
    )
    reserve = _reserve_development_sites(settlement)
    assert reserve["annex_ward_id"] is None
    assert reserve["sites"] == []
    assert len(settlement.wards) == 1
