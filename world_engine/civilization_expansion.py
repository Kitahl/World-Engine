"""Resource-conserving, elapsed founding of genuinely new settlements."""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from .economy import EconomyKernel
from .politics import PoliticsKernel
from .population import PopulationKernel
from .spatial import (
    WESPACE_VERSION,
    _mapwright,
    derive_founded_settlement_db,
    semantic_digest,
    upsert_founded_settlement_db,
)
from .world_systems import WorldSystemsKernel

EXPANSION_VERSION = "WE-CIVILIZATION-EXPANSION-1.0"
EXPANSION_PROJECT_KIND = "settlement.founding.v1"
MAX_SITES = 32
MAX_PENDING = 4096
_EPSILON = 1e-9
_ID_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-"
)


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(result, datetime) or result.tzinfo is None:
        raise ValueError("expansion time must be timezone-aware")
    return result.astimezone(timezone.utc)


def _id(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a canonical identifier string")
    result = value.strip()
    if (not result or len(result) > 100
            or any(character not in _ID_CHARS for character in result)):
        raise ValueError(f"{field} must be a 1-100 character canonical identifier")
    return result


def _number(
    value: Any, field: str, *, minimum: float = 0,
    maximum: float = 1_000_000_000, positive: bool = False,
) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{field} must be finite")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be finite") from exc
    if (not math.isfinite(result) or result < minimum or result > maximum
            or (positive and result <= 0)):
        raise ValueError(f"{field} is outside its finite bounds")
    return result


def _closed(value: Any, allowed: set[str], field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field} must be an object")
    out = dict(value)
    unknown = sorted(set(out) - allowed)
    if unknown:
        raise ValueError(f"unknown {field} fields: {unknown}")
    return out


class CivilizationExpansionKernel:
    """Coordinator adapter; canonical owners perform every persisted mutation."""

    def __init__(self, engine: Any):
        self.e = engine

    def _scope(self, value: Mapping[str, Any]) -> dict[str, Any]:
        data = _closed(
            value, {"id", "domain", "faction_id", "location_id", "policy"},
            "expansion scope",
        )
        if data.get("domain") != "settlement":
            raise ValueError("expansion scope domain must be settlement")
        return {
            "id": _id(data.get("id"), "scope.id"),
            "domain": "settlement",
            "faction_id": _id(data.get("faction_id"), "scope.faction_id"),
            "location_id": _id(data.get("location_id"), "scope.location_id"),
            "policy": self._policy(data.get("policy")),
        }

    def _policy(self, value: Any) -> dict[str, Any]:
        data = _closed(
            value,
            {
                "enabled", "municipal_budget", "colonist_count",
                "min_source_population", "min_settlement_distance_miles",
                "max_source_distance_miles", "name_prefix", "allowed_biomes",
                "biome_scores", "founding", "sites", "viability",
            },
            "expansion policy",
        )
        enabled = data.get("enabled", True)
        municipal = data.get("municipal_budget", False)
        if not isinstance(enabled, bool) or not isinstance(municipal, bool):
            raise ValueError("expansion policy flags must be boolean")
        count = _number(
            data.get("colonist_count"), "colonist_count",
            minimum=20, maximum=200_000, positive=True,
        )
        if count != int(count):
            raise ValueError("colonist_count must be an integer")
        minimum_distance = _number(
            data.get("min_settlement_distance_miles"),
            "min_settlement_distance_miles", positive=True,
        )
        maximum_distance = _number(
            data.get("max_source_distance_miles"),
            "max_source_distance_miles", positive=True,
        )
        if maximum_distance + _EPSILON < minimum_distance:
            raise ValueError("maximum founding distance must cover minimum spacing")
        name_prefix = data.get("name_prefix")
        if (not isinstance(name_prefix, str) or not name_prefix.strip()
                or len(name_prefix.strip()) > 120):
            raise ValueError("name_prefix must be 1..120 characters")
        raw_biomes = data.get("allowed_biomes")
        if (not isinstance(raw_biomes, Sequence)
                or isinstance(raw_biomes, (str, bytes))
                or not 1 <= len(raw_biomes) <= 32):
            raise ValueError("allowed_biomes must contain 1..32 names")
        biomes = [_id(str(item).lower(), "allowed_biomes[]") for item in raw_biomes]
        if len(biomes) != len(set(biomes)):
            raise ValueError("allowed_biomes must be unique")
        raw_scores = data.get("biome_scores", {})
        if not isinstance(raw_scores, Mapping) or not set(raw_scores) <= set(biomes):
            raise ValueError("biome_scores must be keyed only by allowed biomes")
        scores = {
            key: _number(score, f"biome_scores.{key}", maximum=1000)
            for key, score in raw_scores.items()
        }
        founding = _closed(
            data.get("founding"),
            {"work_required", "currency", "supplies", "labor", "economy"},
            "founding",
        )
        currency = _closed(
            founding.get("currency"), {"key", "amount"}, "founding.currency"
        )
        supplies = _closed(
            founding.get("supplies"), {"item_id", "amount"}, "founding.supplies"
        )
        labor = _closed(
            founding.get("labor"), {"occupation", "amount"}, "founding.labor"
        )
        economy = _closed(
            founding.get("economy"),
            {"capacity_qty_per_day", "risk", "cost_per_qty"},
            "founding.economy",
        )
        viability = (
            self._viability(data["viability"])
            if data.get("viability") is not None else None
        )
        if (
            viability is not None
            and str(supplies.get("item_id"))
            == viability["construction_material"]["item_id"]
        ):
            raise ValueError(
                "construction material must differ from founding supplies"
            )
        sites = data.get("sites", [])
        if (not isinstance(sites, Sequence) or isinstance(sites, (str, bytes))
                or len(sites) > MAX_SITES):
            raise ValueError("expansion sites exceed the 32-site bound")
        parsed_sites = [self._site(item) for item in sites]
        if len({item["id"] for item in parsed_sites}) != len(parsed_sites):
            raise ValueError("expansion site ids must be unique")
        return {
            "enabled": enabled, "municipal_budget": municipal,
            "colonist_count": int(count),
            "min_source_population": _number(
                data.get("min_source_population"), "min_source_population"
            ),
            "min_settlement_distance_miles": minimum_distance,
            "max_source_distance_miles": maximum_distance,
            "name_prefix": name_prefix.strip(), "allowed_biomes": biomes,
            "biome_scores": scores, "sites": parsed_sites,
            "viability": viability,
            "founding": {
                "work_required": _number(
                    founding.get("work_required"), "founding.work_required",
                    positive=True,
                ),
                "currency": {
                    "key": _id(currency.get("key"), "founding.currency.key"),
                    "amount": _number(
                        currency.get("amount"), "founding.currency.amount",
                        positive=True,
                    ),
                },
                "supplies": {
                    "item_id": _id(
                        supplies.get("item_id"), "founding.supplies.item_id"
                    ),
                    "amount": _number(
                        supplies.get("amount"), "founding.supplies.amount",
                        positive=True,
                    ),
                },
                "labor": {
                    "occupation": _id(
                        labor.get("occupation"), "founding.labor.occupation"
                    ),
                    "amount": _number(
                        labor.get("amount"), "founding.labor.amount", positive=True
                    ),
                },
                "economy": {
                    "capacity_qty_per_day": _number(
                        economy.get("capacity_qty_per_day"),
                        "founding.economy.capacity_qty_per_day", positive=True,
                    ),
                    "risk": _number(
                        economy.get("risk"), "founding.economy.risk", maximum=1
                    ),
                    "cost_per_qty": _number(
                        economy.get("cost_per_qty"),
                        "founding.economy.cost_per_qty",
                    ),
                },
            },
        }

    @staticmethod
    def _viability(value: Any) -> dict[str, Any]:
        data = _closed(
            value,
            {
                "cooldown_days", "minimum_elapsed_days",
                "catchment_radius_steps", "minimum_usable_cells",
                "require_freshwater", "minimum_currency_reserve",
                "minimum_supply_reserve", "minimum_source_food_days",
                "daily_food_units_per_person", "construction_material",
            },
            "settlement viability",
        )
        construction = _closed(
            data.get("construction_material"),
            {"item_id", "amount", "minimum_source_reserve"},
            "construction material",
        )
        radius = _number(
            data.get("catchment_radius_steps"), "catchment_radius_steps",
            minimum=1, maximum=4, positive=True,
        )
        usable = _number(
            data.get("minimum_usable_cells"), "minimum_usable_cells",
            minimum=1, maximum=64, positive=True,
        )
        if radius != int(radius) or usable != int(usable):
            raise ValueError("catchment radius and usable cells must be integers")
        freshwater = data.get("require_freshwater")
        if not isinstance(freshwater, bool):
            raise ValueError("require_freshwater must be boolean")
        return {
            "cooldown_days": _number(
                data.get("cooldown_days"), "cooldown_days", maximum=36500
            ),
            "minimum_elapsed_days": _number(
                data.get("minimum_elapsed_days"), "minimum_elapsed_days",
                minimum=1, maximum=36500, positive=True,
            ),
            "catchment_radius_steps": int(radius),
            "minimum_usable_cells": int(usable),
            "require_freshwater": freshwater,
            "minimum_currency_reserve": _number(
                data.get("minimum_currency_reserve"),
                "minimum_currency_reserve",
            ),
            "minimum_supply_reserve": _number(
                data.get("minimum_supply_reserve"),
                "minimum_supply_reserve",
            ),
            "minimum_source_food_days": _number(
                data.get("minimum_source_food_days"),
                "minimum_source_food_days",
            ),
            "daily_food_units_per_person": _number(
                data.get("daily_food_units_per_person"),
                "daily_food_units_per_person", positive=True,
            ),
            "construction_material": {
                "item_id": _id(
                    construction.get("item_id"),
                    "construction_material.item_id",
                ),
                "amount": _number(
                    construction.get("amount"),
                    "construction_material.amount", positive=True,
                ),
                "minimum_source_reserve": _number(
                    construction.get("minimum_source_reserve"),
                    "construction_material.minimum_source_reserve",
                ),
            },
        }

    @staticmethod
    def _site(value: Any) -> dict[str, Any]:
        data = _closed(
            value,
            {
                "id", "location_id", "name", "description", "region",
                "atlas_id", "terrain_cell_id", "base_score",
            },
            "expansion site",
        )
        for field, bound, required in (
            ("name", 200, True), ("description", 5000, False),
            ("region", 200, False),
        ):
            if not isinstance(data.get(field), str) or (
                    required and not data[field].strip()):
                raise ValueError(f"expansion site {field} must be text")
            if len(data[field]) > bound:
                raise ValueError(f"expansion site {field} exceeds its bound")
        cell = _number(
            data.get("terrain_cell_id"), "site.terrain_cell_id",
            maximum=10_000_000,
        )
        if cell != int(cell):
            raise ValueError("site.terrain_cell_id must be an integer")
        return {
            "id": _id(data.get("id"), "site.id"),
            "location_id": _id(data.get("location_id"), "site.location_id"),
            "name": data["name"].strip(), "description": data["description"],
            "region": data["region"],
            "atlas_id": _id(data.get("atlas_id"), "site.atlas_id"),
            "terrain_cell_id": int(cell),
            "base_score": _number(
                data.get("base_score", 0), "site.base_score", maximum=1000
            ),
        }

    @staticmethod
    def _controlled_db(
        db, campaign_id: str, faction_id: str, location_id: str
    ) -> bool:
        row = db.execute(
            """SELECT controller_faction_id,control,occupation_state
               FROM politics_territorial_control
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        return bool(
            row and str(row["controller_faction_id"]) == faction_id
            and float(row["control"]) > 0
            and str(row["occupation_state"]) != "contested"
        )

    def _source_db(
        self, db, campaign_id: str, location_id: str
    ) -> sqlite3.Row:
        row = db.execute(
            """SELECT p.*,a.mode,a.miles_per_unit,a.terrain_json,l.name
               FROM spatial_places p JOIN spatial_atlases a
                 ON a.campaign_id=p.campaign_id AND a.atlas_id=p.atlas_id
               JOIN locations l ON l.campaign_id=p.campaign_id
                 AND l.id=p.location_id
               WHERE p.campaign_id=? AND p.location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        if not row:
            raise ValueError("expansion source has no WESPACE place")
        return row

    @staticmethod
    def _pending_targets_db(db, campaign_id: str) -> set[str]:
        rows = db.execute(
            """SELECT metadata_json FROM politics_projects WHERE campaign_id=?
               AND project_kind=? AND status IN ('planned','active')
               ORDER BY id LIMIT ?""",
            (campaign_id, EXPANSION_PROJECT_KIND, MAX_PENDING + 1),
        ).fetchall()
        if len(rows) > MAX_PENDING:
            raise ValueError("pending expansion project bound exceeded")
        out = set()
        for row in rows:
            try:
                value = json.loads(row["metadata_json"] or "{}")
                target = value["civilization_expansion"]["contract"]["site"]["location_id"]
            except (KeyError, TypeError, json.JSONDecodeError):
                continue
            out.add(str(target))
        return out

    def _project_viability_db(
        self, db, campaign_id: str, atlas_id: str, *,
        exclude_project_id: str | None = None,
    ) -> tuple[set[str], list[set[int]]]:
        rows = db.execute(
            """SELECT id,metadata_json FROM politics_projects
               WHERE campaign_id=? AND project_kind=?
               AND status IN ('planned','active') ORDER BY id LIMIT ?""",
            (campaign_id, EXPANSION_PROJECT_KIND, MAX_PENDING + 1),
        ).fetchall()
        if len(rows) > MAX_PENDING:
            raise ValueError("pending expansion project bound exceeded")
        sources, catchments = set(), []
        for row in rows:
            if str(row["id"]) == exclude_project_id:
                continue
            try:
                contract = json.loads(row["metadata_json"] or "{}")[
                    "civilization_expansion"
                ]["contract"]
                sources.add(str(contract["funding"]["source_location_id"]))
                if str(contract["site"]["atlas_id"]) != atlas_id:
                    continue
                raw = contract.get("viability", {}).get("catchment_cell_ids")
                if isinstance(raw, list) and all(
                    isinstance(item, int) and not isinstance(item, bool)
                    for item in raw
                ):
                    catchments.append(set(raw))
            except (KeyError, TypeError, json.JSONDecodeError):
                continue
        return sources, catchments

    def _completed_viability_catchments_db(
        self, db, campaign_id: str, atlas_id: str,
    ) -> dict[str, set[int]]:
        rows = db.execute(
            """SELECT metadata_json FROM politics_projects
               WHERE campaign_id=? AND project_kind=? AND status='completed'
               ORDER BY id LIMIT ?""",
            (campaign_id, EXPANSION_PROJECT_KIND, MAX_PENDING + 1),
        ).fetchall()
        if len(rows) > MAX_PENDING:
            raise ValueError("completed expansion project bound exceeded")
        footprints: dict[str, set[int]] = {}
        for row in rows:
            try:
                contract = json.loads(row["metadata_json"] or "{}")[
                    "civilization_expansion"
                ]["contract"]
                site = contract["site"]
                if str(site["atlas_id"]) != atlas_id:
                    continue
                raw = contract.get("viability", {}).get(
                    "catchment_cell_ids"
                )
                if not (
                    isinstance(raw, list) and raw and all(
                        isinstance(item, int) and not isinstance(item, bool)
                        for item in raw
                    )
                ):
                    continue
                footprints.setdefault(str(site["location_id"]), set()).update(raw)
            except (KeyError, TypeError, json.JSONDecodeError):
                continue
        return footprints

    def _existing_catchments_db(
        self, db, campaign_id: str, atlas_id: str,
        cells: Mapping[int, Any], places: Sequence[Any], radius: int,
    ) -> list[set[int]]:
        recorded = self._completed_viability_catchments_db(
            db, campaign_id, atlas_id
        )
        all_dry_biomes = {
            cell.biome.name.lower() for cell in cells.values()
            if not cell.is_water and not cell.is_lake
        }
        return [
            recorded.get(str(row["location_id"]), set(self._catchment(
                cells, int(row["terrain_cell_id"]), radius, all_dry_biomes,
            )["catchment_cell_ids"]))
            for row in places
        ]

    def _cooldown_ready_db(
        self, db, campaign_id: str, source: str,
        cooldown_days: float, when: datetime,
    ) -> bool:
        rows = db.execute(
            """SELECT completed_world_time,metadata_json FROM politics_projects
               WHERE campaign_id=? AND project_kind=? AND status='completed'
               AND completed_world_time IS NOT NULL ORDER BY completed_world_time DESC
               LIMIT ?""",
            (campaign_id, EXPANSION_PROJECT_KIND, MAX_PENDING + 1),
        ).fetchall()
        if len(rows) > MAX_PENDING:
            raise ValueError("completed expansion project bound exceeded")
        for row in rows:
            try:
                contract = json.loads(row["metadata_json"] or "{}")[
                    "civilization_expansion"
                ]["contract"]
                if str(contract["funding"]["source_location_id"]) != source:
                    continue
                completed = _utc(row["completed_world_time"])
                return (
                    (when - completed).total_seconds() / 86400
                    + _EPSILON >= cooldown_days
                )
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                continue
        return True

    @staticmethod
    def _catchment(
        cells: Mapping[int, Any], start: int, radius: int,
        allowed_biomes: set[str],
    ) -> dict[str, Any]:
        cell = cells.get(start)
        if (
            cell is None or cell.is_water or cell.is_lake
            or cell.biome.name.lower() not in allowed_biomes
        ):
            return {"catchment_cell_ids": [], "freshwater_cell_ids": []}
        visited, frontier = {start}, {start}
        for _ in range(radius):
            next_frontier = set()
            for cell_id in sorted(frontier):
                for neighbor_id in cells[cell_id].neighbors:
                    if len(visited) >= 64:
                        break
                    neighbor = cells[int(neighbor_id)]
                    if (
                        int(neighbor.id) not in visited
                        and not neighbor.is_water and not neighbor.is_lake
                        and neighbor.biome.name.lower() in allowed_biomes
                    ):
                        visited.add(int(neighbor.id))
                        next_frontier.add(int(neighbor.id))
                if len(visited) >= 64:
                    break
            frontier = next_frontier
            if not frontier or len(visited) >= 64:
                break
        freshwater = {
            cell_id for cell_id in visited
            if cells[cell_id].is_river or any(
                cells[int(neighbor)].is_lake
                for neighbor in cells[cell_id].neighbors
            )
        }
        return {
            "catchment_cell_ids": sorted(visited),
            "freshwater_cell_ids": sorted(freshwater),
        }

    def _sites_db(
        self, db, campaign_id: str, parsed: dict[str, Any]
    ) -> list[dict[str, Any]]:
        policy = parsed["policy"]
        source = self._source_db(db, campaign_id, parsed["location_id"])
        if str(source["mode"]) != "original":
            return []
        mw, _ = _mapwright()
        terrain = mw.TerrainResult.from_dict(json.loads(source["terrain_json"]))
        scale = float(source["miles_per_unit"])
        places = db.execute(
            """SELECT location_id,terrain_cell_id FROM spatial_places WHERE campaign_id=?
               AND atlas_id=? ORDER BY location_id""",
            (campaign_id, source["atlas_id"]),
        ).fetchall()
        occupied = {int(row["terrain_cell_id"]) for row in places}
        cells = {int(cell.id): cell for cell in terrain.cells}
        centers = [
            (float(cells[cell].cx), float(cells[cell].cy)) for cell in occupied
        ]
        source_cell = cells[int(source["terrain_cell_id"])]
        sx, sy = float(source_cell.cx), float(source_cell.cy)
        pending = self._pending_targets_db(db, campaign_id)
        viability = policy["viability"]
        reserved_catchments = (
            self._project_viability_db(
                db, campaign_id, str(source["atlas_id"])
            )[1]
            if viability is not None else []
        )
        existing_catchments = (
            self._existing_catchments_db(
                db, campaign_id, str(source["atlas_id"]), cells, places,
                viability["catchment_radius_steps"],
            )
            if viability is not None else []
        )
        authored = policy["sites"]
        rows = authored if authored else [
            {
                "id": f"cell:{cell.id}",
                "location_id": "founded:" + hashlib.sha256(
                    f"{campaign_id}\0{parsed['faction_id']}\0"
                    f"{source['atlas_id']}\0{cell.id}".encode()
                ).hexdigest()[:24],
                "name": f"{policy['name_prefix']} {cell.id}",
                "description": f"A settlement founded from {source['name']}.",
                "region": f"{cell.biome.name.lower()} region",
                "atlas_id": str(source["atlas_id"]),
                "terrain_cell_id": int(cell.id), "base_score": 0.0,
            }
            for cell in terrain.cells
            if not cell.is_water and not cell.is_lake
        ]
        eligible = []
        for site in rows:
            if site["atlas_id"] != str(source["atlas_id"]):
                continue
            cell_id = int(site["terrain_cell_id"])
            cell = cells.get(cell_id)
            if cell_id in occupied or cell is None:
                continue
            biome = cell.biome.name.lower()
            if cell.is_water or cell.is_lake or biome not in policy["allowed_biomes"]:
                continue
            source_distance = (
                math.hypot(float(cell.cx) - sx, float(cell.cy) - sy) * scale
            )
            spacing = min(
                math.hypot(float(cell.cx) - x, float(cell.cy) - y) * scale
                for x, y in centers
            )
            if (
                source_distance > policy["max_source_distance_miles"] + _EPSILON
                or spacing + _EPSILON < policy["min_settlement_distance_miles"]
                or site["location_id"] in pending
                or db.execute(
                    "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                    (campaign_id, site["location_id"]),
                ).fetchone()
            ):
                continue
            viability_evidence = None
            if viability is not None:
                viability_evidence = self._catchment(
                    cells, cell_id, viability["catchment_radius_steps"],
                    set(policy["allowed_biomes"]),
                )
                candidate_cells = set(
                    viability_evidence["catchment_cell_ids"]
                )
                if (
                    len(candidate_cells) < viability["minimum_usable_cells"]
                    or (
                        viability["require_freshwater"]
                        and not viability_evidence["freshwater_cell_ids"]
                    )
                    or any(
                        candidate_cells & claimed
                        for claimed in (
                            existing_catchments + reserved_catchments
                        )
                    )
                ):
                    continue
            proximity = max(
                0.0, 1.0 - source_distance / policy["max_source_distance_miles"]
            )
            eligible.append({
                **site,
                **(
                    {"viability_evidence": viability_evidence}
                    if viability_evidence is not None else {}
                ),
                "score": round(
                    float(site["base_score"])
                    + policy["biome_scores"].get(biome, 0.0) + proximity,
                    9,
                ),
            })
        return sorted(
            eligible,
            key=lambda item: (
                -float(item["score"]), int(item["terrain_cell_id"]),
                str(item["location_id"]),
            ),
        )[:MAX_SITES]

    def _cohort_db(self, db, campaign_id: str, parsed: dict[str, Any]):
        count = parsed["policy"]["colonist_count"]
        rows = db.execute(
            """SELECT * FROM population_cohorts WHERE campaign_id=?
               AND location_id=? AND (faction_id=? OR faction_id IS NULL)
               AND age_band IN ('adult','mixed')
               AND count>=? ORDER BY count DESC,id""",
            (campaign_id, parsed["location_id"], parsed["faction_id"], count),
        ).fetchall()
        politics = PoliticsKernel(self.e)
        for row in rows:
            if politics.available_resource_db(
                db, campaign_id, "manpower", str(row["id"]), "faction",
                parsed["faction_id"], location_id=parsed["location_id"],
            ) + _EPSILON >= count:
                return row
        return None

    def _surplus_db(
        self, db, campaign_id: str, parsed: dict[str, Any],
        total_population: float, *, escrowed: bool,
    ) -> bool:
        policy = parsed["policy"]
        viability = policy["viability"]
        if viability is None:
            return True
        founding = policy["founding"]
        economy = EconomyKernel(self.e)
        currency_kind = "location" if policy["municipal_budget"] else "faction"
        currency_owner = (
            parsed["location_id"]
            if policy["municipal_budget"] else parsed["faction_id"]
        )
        currency_needed = viability["minimum_currency_reserve"] + (
            0 if escrowed else founding["currency"]["amount"]
        )
        supplies_needed = viability["minimum_supply_reserve"] + (
            0 if escrowed else founding["supplies"]["amount"]
        )
        material = viability["construction_material"]
        material_needed = material["minimum_source_reserve"] + (
            0 if escrowed else material["amount"]
        )
        if (
            economy._balance_db(
                db, campaign_id, currency_kind, currency_owner,
                founding["currency"]["key"],
            ) + _EPSILON < currency_needed
            or economy._inventory_qty_db(
                db, campaign_id, "location", parsed["location_id"],
                founding["supplies"]["item_id"],
            ) + _EPSILON < supplies_needed
            or economy._inventory_qty_db(
                db, campaign_id, "location", parsed["location_id"],
                material["item_id"],
            ) + _EPSILON < material_needed
        ):
            return False
        reserve = PopulationKernel(self.e).controlled_food_reserve_db(
            db, campaign_id, parsed["location_id"],
            viability["daily_food_units_per_person"],
        )
        remaining_units = float(reserve["food_units"])
        if not escrowed:
            outgoing = {
                founding["supplies"]["item_id"]:
                    founding["supplies"]["amount"],
                material["item_id"]: material["amount"],
            }
            for item in reserve["items"]:
                amount = outgoing.get(item["item_id"])
                if amount is not None:
                    remaining_units -= amount * float(item["units_per_item"])
        post_population = max(
            0.0, total_population - policy["colonist_count"]
        )
        daily_need = (
            post_population * viability["daily_food_units_per_person"]
        )
        days = remaining_units / daily_need if daily_need > _EPSILON else 0.0
        return days + _EPSILON >= viability["minimum_source_food_days"]

    def _funded_db(
        self, db, campaign_id: str, parsed: dict[str, Any], cohort
    ) -> bool:
        policy, founding = parsed["policy"], parsed["policy"]["founding"]
        total = float(db.execute(
            """SELECT COALESCE(SUM(count),0) n FROM population_cohorts
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, parsed["location_id"]),
        ).fetchone()["n"])
        if (
            cohort is None
            or total + _EPSILON
            < policy["min_source_population"] + policy["colonist_count"]
        ):
            return False
        if not self._surplus_db(
            db, campaign_id, parsed, total, escrowed=False
        ):
            return False
        municipal = policy["municipal_budget"]
        checks = [
            ("currency", founding["currency"]["key"],
             "location" if municipal else "faction",
             parsed["location_id"] if municipal else parsed["faction_id"], None,
             founding["currency"]["amount"]),
            ("inventory", founding["supplies"]["item_id"], "location",
             parsed["location_id"], None, founding["supplies"]["amount"]),
            ("labor", founding["labor"]["occupation"], "faction",
             parsed["faction_id"], parsed["location_id"],
             founding["labor"]["amount"]),
        ]
        politics = PoliticsKernel(self.e)
        return all(
            politics.available_resource_db(
                db, campaign_id, kind, key, owner_kind, owner_id,
                location_id=location_id,
            ) + _EPSILON >= amount
            for kind, key, owner_kind, owner_id, location_id, amount in checks
        )

    def propose_db(
        self, db, campaign_id: str, scope: Mapping[str, Any], when
    ) -> list[dict[str, Any]]:
        when = _utc(when)
        campaign_id = _id(campaign_id, "campaign_id")
        parsed = self._scope(scope)
        if (
            not parsed["policy"]["enabled"]
            or not self._controlled_db(
                db, campaign_id, parsed["faction_id"], parsed["location_id"]
            )
        ):
            return []
        viability = parsed["policy"]["viability"]
        if viability is not None:
            source_atlas = str(self._source_db(
                db, campaign_id, parsed["location_id"]
            )["atlas_id"])
            pending_sources, _ = self._project_viability_db(
                db, campaign_id, source_atlas
            )
            if (
                parsed["location_id"] in pending_sources
                or not self._cooldown_ready_db(
                    db, campaign_id, parsed["location_id"],
                    viability["cooldown_days"], when,
                )
            ):
                return []
        cohort = self._cohort_db(db, campaign_id, parsed)
        if not self._funded_db(db, campaign_id, parsed, cohort):
            return []
        candidates = []
        # Probe only the best three cells; an unrouteable top cell must not
        # permanently stall autonomous founding, but local-map generation stays
        # tightly bounded.
        for site in self._sites_db(db, campaign_id, parsed)[:3]:
            contract = {
                "atlas_id": site["atlas_id"],
                "source_location_id": parsed["location_id"],
                "location_id": site["location_id"], "name": site["name"],
                "description": site["description"], "region": site["region"],
                "terrain_cell_id": site["terrain_cell_id"],
                "population_basis": parsed["policy"]["colonist_count"],
                "seed": f"{campaign_id}:{site['id']}",
            }
            try:
                derived = derive_founded_settlement_db(db, campaign_id, contract)
            except (KeyError, PermissionError, TypeError, ValueError):
                continue
            if (
                float(derived["route"]["distance_miles"])
                > parsed["policy"]["max_source_distance_miles"] + _EPSILON
            ):
                continue
            route_digest = semantic_digest(derived["route"])
            identity = {
                "version": EXPANSION_VERSION, "scope_id": parsed["id"],
                "site": contract, "cohort_id": str(cohort["id"]),
                "route_digest": route_digest,
            }
            candidates.append({
                "id": "expansion:" + semantic_digest(identity)[:24],
                "kind": "found_settlement", "score": site["score"],
                "evidence": [
                    f"wespace_cell:{site['atlas_id']}:{site['terrain_cell_id']}",
                    f"colonists:{cohort['id']}:{parsed['policy']['colonist_count']}",
                    f"route_hours:{derived['travel_hours']}",
                ],
                "arguments": {
                    "site": contract, "cohort_id": str(cohort["id"]),
                    "route_digest": route_digest,
                    "travel_hours": derived["travel_hours"],
                    **(
                        {"viability_evidence": site["viability_evidence"]}
                        if viability is not None else {}
                    ),
                },
            })
            break
        return sorted(
            candidates, key=lambda item: (-float(item["score"]), str(item["id"]))
        )[:16]

    @staticmethod
    def _decision_ids(campaign_id: str, decision_key: str) -> tuple[str, str]:
        if not isinstance(decision_key, str) or not decision_key.strip():
            raise ValueError("decision_key is required")
        if len(decision_key.encode()) > 1000:
            raise ValueError("decision_key exceeds bounded length")
        digest = hashlib.sha256(
            f"{EXPANSION_VERSION}\0{campaign_id}\0{decision_key}".encode()
        ).hexdigest()
        return f"civfound:{digest[:24]}", digest

    def execute_db(
        self, db, campaign_id: str, scope: Mapping[str, Any],
        candidate: Mapping[str, Any], *, revision: int, when,
        decision_key: str, emit=None,
    ) -> dict[str, Any]:
        campaign_id, when = _id(campaign_id, "campaign_id"), _utc(when)
        parsed = self._scope(scope)
        supplied = _closed(
            candidate, {"id", "kind", "score", "evidence", "arguments"},
            "expansion candidate",
        )
        project_id, decision_digest = self._decision_ids(campaign_id, decision_key)
        expected_decision = {
            "version": EXPANSION_VERSION, "decision_digest": decision_digest,
            "scope_id": parsed["id"], "candidate_id": str(supplied.get("id") or ""),
            "arguments": dict(supplied.get("arguments") or {}),
        }
        existing = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if existing:
            metadata = self.e._loads(existing["metadata_json"] or "{}")
            expansion = metadata.get("civilization_expansion")
            actual = (
                {key: expansion.get(key) for key in expected_decision}
                if isinstance(expansion, Mapping) else None
            )
            if actual != expected_decision:
                raise ValueError(
                    "decision_key conflicts with existing expansion project"
                )
            return {
                "status": "replayed", "project_status": str(existing["status"]),
                "project_id": project_id, "replayed": True,
            }
        proposals = self.propose_db(db, campaign_id, parsed, when)
        matches = [item for item in proposals if item["id"] == supplied.get("id")]
        if len(matches) != 1 or supplied != matches[0]:
            raise ValueError("expansion candidate is stale or not eligible")
        arguments = matches[0]["arguments"]
        site = dict(arguments["site"])
        founding = parsed["policy"]["founding"]
        if not db.execute(
            "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, founding["supplies"]["item_id"]),
        ).fetchone():
            raise ValueError("founding supply item does not exist")
        viability = parsed["policy"]["viability"]
        if (
            viability is not None
            and not db.execute(
                "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                (
                    campaign_id,
                    viability["construction_material"]["item_id"],
                ),
            ).fetchone()
        ):
            raise ValueError("founding construction item does not exist")
        municipal = parsed["policy"]["municipal_budget"]
        requirements = [
            {
                "kind": "currency", "key": founding["currency"]["key"],
                "amount": founding["currency"]["amount"],
                "actor_kind": "location" if municipal else "faction",
                "actor_id": (
                    parsed["location_id"] if municipal else parsed["faction_id"]
                ),
            },
            {
                "kind": "inventory", "key": founding["supplies"]["item_id"],
                "amount": founding["supplies"]["amount"],
                "actor_kind": "location", "actor_id": parsed["location_id"],
            },
            {
                "kind": "labor", "key": founding["labor"]["occupation"],
                "amount": founding["labor"]["amount"], "actor_kind": "faction",
                "actor_id": parsed["faction_id"],
                "location_id": parsed["location_id"],
            },
            {
                "kind": "manpower", "key": arguments["cohort_id"],
                "amount": parsed["policy"]["colonist_count"],
                "actor_kind": "faction", "actor_id": parsed["faction_id"],
                "location_id": parsed["location_id"],
            },
        ]
        if viability is not None:
            requirements.append({
                "kind": "inventory",
                "key": viability["construction_material"]["item_id"],
                "amount": viability["construction_material"]["amount"],
                "actor_kind": "location",
                "actor_id": parsed["location_id"],
            })
        work_required = (
            founding["work_required"]
            + founding["labor"]["amount"]
            * float(arguments["travel_hours"]) / 24.0
        )
        if viability is not None:
            work_required = max(
                work_required,
                founding["labor"]["amount"]
                * viability["minimum_elapsed_days"],
            )
        contract = {
            "site": site, "route_digest": arguments["route_digest"],
            "funding": {
                "municipal_budget": municipal,
                "currency_key": founding["currency"]["key"],
                "currency_amount": founding["currency"]["amount"],
                "supply_item_id": founding["supplies"]["item_id"],
                "supply_amount": founding["supplies"]["amount"],
                "labor_occupation": founding["labor"]["occupation"],
                "labor_amount": founding["labor"]["amount"],
                "cohort_id": arguments["cohort_id"],
                "colonist_count": parsed["policy"]["colonist_count"],
                "min_source_population": parsed["policy"]["min_source_population"],
                "source_location_id": parsed["location_id"],
                "controller_faction_id": parsed["faction_id"],
            },
            "economy": founding["economy"],
            **(
                {"viability": {
                    **viability,
                    "allowed_biomes": parsed["policy"]["allowed_biomes"],
                    **arguments["viability_evidence"],
                }}
                if viability is not None else {}
            ),
        }
        politics = PoliticsKernel(self.e)
        politics.create_project_db(
            db, campaign_id, project_id,
            owner_faction_id=parsed["faction_id"],
            location_id=parsed["location_id"],
            project_kind=EXPANSION_PROJECT_KIND,
            name=f"Found {site['name']}", work_required=work_required,
            requirements=requirements, revision=int(revision), when=when,
            metadata={"civilization_expansion": {
                **expected_decision, "contract": contract,
            }},
        )
        politics.start_project_db(
            db, campaign_id, project_id, revision=int(revision), when=when
        )
        if emit:
            emit(
                "settlement_founding_started",
                f"Settlement founding started: {site['name']}",
                {"project_id": project_id, "location_id": site["location_id"]},
                parsed["location_id"], when, sensitivity="PRIVATE",
                scope_type="ENTITY", principal_kind="faction",
                principal_id=parsed["faction_id"],
            )
        return {
            "status": "started", "project_status": "active",
            "project_id": project_id, "location_id": site["location_id"],
            "replayed": False,
        }

    def _contract(
        self, project
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        data = dict(project)
        raw = data.get("metadata_json", data.get("metadata", {}))
        metadata = (
            self.e._loads(raw or "{}")
            if isinstance(raw, str) else dict(raw or {})
        )
        expansion = metadata.get("civilization_expansion")
        if (
            not isinstance(expansion, Mapping)
            or expansion.get("version") != EXPANSION_VERSION
        ):
            raise ValueError("expansion project metadata is invalid")
        contract = expansion.get("contract")
        if not isinstance(contract, Mapping):
            raise ValueError("expansion project contract is missing")
        return metadata, dict(contract)

    def _current_db(
        self, db, campaign_id: str, project, contract
    ) -> tuple[bool, str | None]:
        site, funding = contract.get("site"), contract.get("funding")
        if not isinstance(site, Mapping) or not isinstance(funding, Mapping):
            return False, "expansion_contract_malformed"
        try:
            faction = _id(project["owner_faction_id"], "owner_faction_id")
            source = _id(funding["source_location_id"], "source_location_id")
            cohort_id = _id(funding["cohort_id"], "cohort_id")
            municipal = funding["municipal_budget"]
            if not isinstance(municipal, bool):
                return False, "expansion_funding_contract_invalid"
            if (
                source != str(project["location_id"])
                or faction != str(funding["controller_faction_id"])
                or not self._controlled_db(
                    db, campaign_id, faction, source
                )
                or db.execute(
                    "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                    (campaign_id, site["location_id"]),
                ).fetchone()
            ):
                return False, "expansion_authority_or_target_changed"
            derived = derive_founded_settlement_db(db, campaign_id, site)
            if semantic_digest(derived["route"]) != contract.get("route_digest"):
                return False, "expansion_route_changed"
            cohort = db.execute(
                """SELECT count,location_id,faction_id FROM population_cohorts
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, cohort_id),
            ).fetchone()
            colonists = _number(
                funding["colonist_count"], "colonist_count", positive=True
            )
            if (
                not cohort or str(cohort["location_id"]) != source
                or (
                    cohort["faction_id"] is not None
                    and str(cohort["faction_id"]) != faction
                )
                or float(cohort["count"]) + _EPSILON < colonists
            ):
                return False, "expansion_colonists_unavailable"
            reserved_manpower = float(db.execute(
                """SELECT COALESCE(SUM(amount-consumed-released),0) n
                   FROM politics_commitments WHERE campaign_id=?
                   AND resource_kind='manpower' AND resource_key=?
                   AND status='reserved'""",
                (campaign_id, cohort_id),
            ).fetchone()["n"])
            if float(cohort["count"]) + _EPSILON < reserved_manpower:
                return False, "expansion_colonists_unavailable"
            total_population = float(db.execute(
                """SELECT COALESCE(SUM(count),0) n FROM population_cohorts
                   WHERE campaign_id=? AND location_id=?""",
                (campaign_id, source),
            ).fetchone()["n"])
            if total_population + _EPSILON < (
                colonists
                + _number(funding["min_source_population"], "minimum")
            ):
                return False, "expansion_source_population_floor"
            viability = contract.get("viability")
            if viability is not None:
                if not isinstance(viability, Mapping):
                    return False, "expansion_viability_contract_invalid"
                source_row = self._source_db(db, campaign_id, source)
                mapwright, _ = _mapwright()
                terrain = mapwright.TerrainResult.from_dict(
                    json.loads(source_row["terrain_json"])
                )
                cells = {int(cell.id): cell for cell in terrain.cells}
                expected_catchment = self._catchment(
                    cells, int(site["terrain_cell_id"]),
                    int(viability["catchment_radius_steps"]),
                    set(viability["allowed_biomes"]),
                )
                if (
                    expected_catchment["catchment_cell_ids"]
                    != viability.get("catchment_cell_ids")
                    or expected_catchment["freshwater_cell_ids"]
                    != viability.get("freshwater_cell_ids")
                    or len(expected_catchment["catchment_cell_ids"])
                    < int(viability["minimum_usable_cells"])
                    or (
                        viability["require_freshwater"]
                        and not expected_catchment["freshwater_cell_ids"]
                    )
                ):
                    return False, "expansion_catchment_changed"
                candidate_cells = set(
                    expected_catchment["catchment_cell_ids"]
                )
                existing = db.execute(
                    """SELECT location_id,terrain_cell_id FROM spatial_places
                       WHERE campaign_id=? AND atlas_id=? ORDER BY location_id""",
                    (campaign_id, site["atlas_id"]),
                ).fetchall()
                claimed = self._existing_catchments_db(
                    db, campaign_id, str(site["atlas_id"]), cells, existing,
                    int(viability["catchment_radius_steps"]),
                )
                pending_sources, reserved = self._project_viability_db(
                    db, campaign_id, str(site["atlas_id"]),
                    exclude_project_id=str(project["id"]),
                )
                if (
                    source in pending_sources
                    or any(candidate_cells & other for other in claimed + reserved)
                ):
                    return False, "expansion_catchment_claimed"
                parsed_for_surplus = {
                    "faction_id": faction, "location_id": source,
                    "policy": {
                        "municipal_budget": municipal,
                        "colonist_count": int(colonists),
                        "viability": dict(viability),
                        "founding": {
                            "currency": {
                                "key": funding["currency_key"],
                                "amount": funding["currency_amount"],
                            },
                            "supplies": {
                                "item_id": funding["supply_item_id"],
                                "amount": funding["supply_amount"],
                            },
                        },
                    },
                }
                if not self._surplus_db(
                    db, campaign_id, parsed_for_surplus,
                    total_population, escrowed=True,
                ):
                    return False, "expansion_source_surplus_changed"
        except (KeyError, PermissionError, TypeError, ValueError):
            return False, "expansion_contract_or_geography_invalid"
        rows = db.execute(
            """SELECT * FROM politics_commitments WHERE campaign_id=?
               AND purpose_kind='project' AND purpose_id=? ORDER BY id""",
            (campaign_id, project["id"]),
        ).fetchall()
        viability = contract.get("viability")
        expected_count = 5 if viability is not None else 4
        if len(rows) != expected_count or any(
            str(row["status"]) != "reserved" for row in rows
        ):
            return False, "expansion_commitments_not_reserved"
        expected = [
            ("currency",
                funding["currency_key"], funding["currency_amount"],
                "location" if municipal else "faction",
                source if municipal else faction, None,
            ),
            ("inventory",
                funding["supply_item_id"], funding["supply_amount"],
                "location", source, None,
            ),
            ("labor",
                funding["labor_occupation"], funding["labor_amount"],
                "faction", faction, source,
            ),
            ("manpower",
                funding["cohort_id"], funding["colonist_count"],
                "faction", faction, source,
            ),
        ]
        if viability is not None:
            expected.append((
                "inventory",
                viability["construction_material"]["item_id"],
                viability["construction_material"]["amount"],
                "location", source, None,
            ))
        try:
            matched = []
            for (
                kind, key, amount, actor_kind, actor_id, location_id
            ) in expected:
                candidates = [
                    row for row in rows
                    if str(row["resource_kind"]) == kind
                    and str(row["resource_key"]) == str(key)
                ]
                if len(candidates) != 1:
                    return False, "expansion_commitments_not_exact"
                row = candidates[0]
                matched.append(str(row["id"]))
                actual_location = (
                    str(row["location_id"])
                    if row["location_id"] is not None else None
                )
                if (
                    str(row["resource_key"]) != _id(str(key), f"{kind}.key")
                    or abs(float(row["amount"]) - _number(
                        amount, f"{kind}.amount", positive=True
                    )) > _EPSILON
                    or str(row["actor_kind"]) != actor_kind
                    or str(row["actor_id"]) != actor_id
                    or actual_location != location_id
                    or abs(float(row["consumed"])) > _EPSILON
                    or abs(float(row["released"])) > _EPSILON
                ):
                    return False, "expansion_commitments_not_exact"
                meta = self.e._loads(row["metadata_json"] or "{}")
                if (
                    kind in {"currency", "inventory"}
                    and meta.get("escrowed") is not True
                ):
                    return False, "expansion_commitments_not_escrowed"
            if len(set(matched)) != len(rows):
                return False, "expansion_commitments_not_exact"
        except (TypeError, ValueError):
            return False, "expansion_funding_contract_invalid"
        labor_row = next(
            row for row in rows if str(row["resource_kind"]) == "labor"
        )
        labor_total = float(db.execute(
            """SELECT COALESCE(SUM(amount-consumed-released),0) n
               FROM politics_commitments WHERE campaign_id=?
               AND resource_kind='labor' AND resource_key=? AND location_id=?
               AND status='reserved'""",
            (campaign_id, labor_row["resource_key"], source),
        ).fetchone()["n"])
        snapshot = db.execute(
            """SELECT state_json FROM settlement_labor WHERE campaign_id=?
               AND location_id=? AND occupation=?""",
            (campaign_id, source, labor_row["resource_key"]),
        ).fetchone()
        if not snapshot:
            return False, "expansion_labor_snapshot_missing"
        labor_state = self.e._loads(snapshot["state_json"] or "{}")
        filled = labor_state.get("politics_labor_reserved_filled")
        if (
            isinstance(filled, bool) or not isinstance(filled, (int, float))
            or not math.isfinite(float(filled))
            or float(filled) + _EPSILON < labor_total
        ):
            return False, "expansion_labor_shortfall"
        return True, None

    def project_progress_preflight_db(
        self, db, campaign_id: str, project, when
    ) -> dict[str, Any]:
        del when
        data = dict(project)
        if str(data.get("project_kind") or "") != EXPANSION_PROJECT_KIND:
            return {"handled": False, "allowed": True}
        try:
            _, contract = self._contract(data)
            allowed, reason = self._current_db(
                db, campaign_id, data, contract
            )
        except (TypeError, ValueError):
            allowed, reason = False, "expansion_contract_invalid"
        result = {"handled": True, "allowed": allowed}
        if reason:
            result["reason"] = reason
        return result

    def complete_project_db(
        self, db, campaign_id: str, project, revision: int, when,
    ) -> dict[str, Any]:
        when = _utc(when)
        supplied = dict(project)
        if str(supplied.get("project_kind") or "") != EXPANSION_PROJECT_KIND:
            return {"handled": False}
        project_id = _id(supplied.get("id"), "project_id")
        canonical = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if not canonical or str(canonical["status"]) != "active":
            raise ValueError("expansion completion requires an active project")
        if (
            float(canonical["progress"]) + _EPSILON
            < float(canonical["work_required"])
        ):
            raise ValueError(
                "expansion completion requires persisted full progress"
            )
        metadata, contract = self._contract(canonical)
        expansion = dict(metadata["civilization_expansion"])
        identity = {
            key: value for key, value in contract.items() if key != "receipt"
        }
        receipt_id = semantic_digest({
            "version": EXPANSION_VERSION, "campaign_id": campaign_id,
            "project_id": project_id, "contract": identity,
        })
        old_receipt = contract.get("receipt")
        if isinstance(old_receipt, Mapping):
            if old_receipt.get("id") != receipt_id:
                raise ValueError("expansion completion receipt is invalid")
            return {
                "handled": True, "replayed": True,
                "receipt": dict(old_receipt), "project_metadata": metadata,
            }
        allowed = self.project_progress_preflight_db(
            db, campaign_id, canonical, when
        )
        if not allowed["allowed"]:
            raise ValueError(
                str(allowed.get("reason") or "expansion preflight failed")
            )
        site, funding = dict(contract["site"]), dict(contract["funding"])
        self.e.create_location_db(
            db, campaign_id, site["location_id"], site["name"],
            description=site["description"], region=site["region"],
            state={
                "population": 0,
                "spatial": {
                    "contract": WESPACE_VERSION,
                    "atlas_id": site["atlas_id"],
                    "terrain_cell_id": site["terrain_cell_id"],
                    "coordinate_unit": "miles",
                },
            },
            revision=int(revision), when=when,
        )
        spatial = upsert_founded_settlement_db(
            db, campaign_id, site, revision=int(revision), when=when
        )
        link = spatial["link"]
        self.e._save_location_link_db(
            db, campaign_id, link["from_id"], link["to_id"],
            link["travel_hours"], road_quality=link["road_quality"],
            bidirectional=True,
            metadata={
                **link["metadata"],
                "civilization_expansion": {
                    "project_id": project_id, "receipt_id": receipt_id,
                },
            },
            revision=int(revision), when=when,
        )
        economy = EconomyKernel(self.e)
        economy_ids = []
        for suffix, start, end in (
            ("forward", link["from_id"], link["to_id"]),
            ("reverse", link["to_id"], link["from_id"]),
        ):
            route_id = f"{spatial['route']['id']}:{suffix}"
            economy.save_route_db(
                db, campaign_id, route_id, start, end,
                travel_hours=link["travel_hours"],
                capacity_qty_per_day=(
                    contract["economy"]["capacity_qty_per_day"]
                ),
                risk=contract["economy"]["risk"],
                cost_per_qty=contract["economy"]["cost_per_qty"],
                carrier_owner_kind="faction",
                carrier_owner_id=str(canonical["owner_faction_id"]),
                active=True,
                state={"civilization_expansion": {
                    "version": EXPANSION_VERSION, "project_id": project_id,
                    "spatial_route_id": spatial["route"]["id"],
                    "receipt_id": receipt_id,
                }},
                revision=int(revision), when=when,
            )
            economy_ids.append(route_id)
        surface = WorldSystemsKernel(self.e).prepare_surface_db(
            db, campaign_id, site["location_id"]
        )
        PoliticsKernel(self.e).set_control_db(
            db, campaign_id, site["location_id"],
            str(canonical["owner_faction_id"]),
            reason="settlement_founding", revision=int(revision), when=when,
            metadata={"project_id": project_id, "receipt_id": receipt_id},
        )
        population = PopulationKernel(self.e)
        population._bootstrap_location_db(db, campaign_id, site["location_id"])
        source = db.execute(
            "SELECT * FROM population_cohorts WHERE campaign_id=? AND id=?",
            (campaign_id, funding["cohort_id"]),
        ).fetchone()
        moved = population._apply_migration_db(
            db, campaign_id, int(revision), [{
                "source": source, "origin": funding["source_location_id"],
                "destination": site["location_id"],
                "count": funding["colonist_count"],
                "pull_delta": 0, "pressure": 0,
            }], when, None,
        )
        if (
            abs(float(moved) - float(funding["colonist_count"]))
            > _EPSILON
        ):
            raise ValueError(
                "expansion migration did not move the exact reserved cohort"
            )
        economy._set_balance_db(
            db, campaign_id, "location", site["location_id"],
            funding["currency_key"],
            economy._balance_db(
                db, campaign_id, "location", site["location_id"],
                funding["currency_key"],
            ) + float(funding["currency_amount"]),
        )
        economy._adjust_inventory_db(
            db, campaign_id, "location", site["location_id"],
            funding["supply_item_id"], float(funding["supply_amount"]),
        )
        receipt = {
            "id": receipt_id, "project_id": project_id,
            "completed_world_time": when.isoformat(),
            "revision": int(revision), "location_id": site["location_id"],
            "source_location_id": funding["source_location_id"],
            "spatial_route_id": spatial["route"]["id"],
            "economy_route_ids": economy_ids,
            "surface_map_id": surface["map_id"],
            "colonist_cohort_id": funding["cohort_id"],
            "colonist_count": funding["colonist_count"],
            "currency": {
                "key": funding["currency_key"],
                "amount": funding["currency_amount"],
            },
            "supplies": {
                "item_id": funding["supply_item_id"],
                "amount": funding["supply_amount"],
            },
        }
        contract = dict(contract)
        contract["receipt"] = receipt
        expansion["contract"] = contract
        metadata["civilization_expansion"] = expansion
        return {
            "handled": True, "replayed": False, "receipt": receipt,
            "project_metadata": metadata,
        }
