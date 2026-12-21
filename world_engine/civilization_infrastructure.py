"""Autonomous, funded regional road construction over canonical owners.

The civilization coordinator owns scheduling and decision receipts.  Politics
owns the durable project and escrow.  WESPACE, the world route graph, and the
economy remain the only owners allowed to materialize a completed road.

This first contract intentionally supports roads only.  WESPACE-1.0 has no
tunnel segment, validation, or renderer contract, so treating a road label as a
tunnel would create a second, contradictory geography authority.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from itertools import pairwise
from typing import Any

from .economy import EconomyKernel
from .politics import PoliticsKernel
from .spatial import (
    ELAPSED_DAY_HOURS,
    MAX_ROUTE_POINTS,
    PACE_MILES_PER_ELAPSED_DAY,
    WESPACE_VERSION,
    _mapwright,
    _route_crossings,
    semantic_digest,
    upsert_constructed_route_db,
)

INFRASTRUCTURE_VERSION = "WECIV-INFRASTRUCTURE-1.0"
INFRASTRUCTURE_PROJECT_KIND = "infrastructure.transport.v1"
MAX_BLUEPRINTS = 16
MAX_DESTINATIONS = 128
MAX_PENDING_PROJECTS = 4096
_EPSILON = 1e-9
_ID_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-"
)


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(result, datetime) or result.tzinfo is None:
        raise ValueError("infrastructure time must be a timezone-aware datetime")
    return result.astimezone(timezone.utc)


def _id(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a canonical identifier string")
    result = value.strip()
    if (
        not result
        or len(result) > 100
        or any(character not in _ID_CHARS for character in result)
    ):
        raise ValueError(f"{field} must be a 1-100 character canonical identifier")
    return result


def _finite(
    value: Any,
    field: str,
    *,
    minimum: float = 0.0,
    maximum: float = 1_000_000_000.0,
    positive: bool = False,
) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{field} must be finite")
    try:
        result = float(value)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite") from exc
    if (
        not math.isfinite(result)
        or result < minimum
        or result > maximum
        or (positive and result <= 0)
    ):
        raise ValueError(f"{field} is outside its finite bounds")
    return result


def _closed(value: Any, allowed: set[str], field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field} must be an object")
    result = dict(value)
    unknown = sorted(set(result) - allowed)
    if unknown:
        raise ValueError(f"unknown {field} fields: {unknown}")
    return result


def _up(value: float) -> float:
    """Round resource/work requirements upward, never silently underfunding."""
    return math.ceil(value * 100_000_000.0 - 1e-12) / 100_000_000.0


class CivilizationInfrastructureKernel:
    """Bounded civilization adapter for elapsed, resource-backed roads."""

    def __init__(self, engine: Any):
        self.e = engine

    def _scope(self, scope: Mapping[str, Any]) -> dict[str, Any]:
        data = _closed(
            scope,
            {"id", "domain", "faction_id", "location_id", "policy"},
            "infrastructure scope",
        )
        if data.get("domain") != "settlement":
            raise ValueError("infrastructure scope domain must be settlement")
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
                "enabled",
                "municipal_budget",
                "allow_canonical_routes",
                "max_distance_miles",
                "blueprints",
            },
            "infrastructure policy",
        )
        flags = (
            data.get("enabled", True),
            data.get("municipal_budget", False),
            data.get("allow_canonical_routes", False),
        )
        if not all(isinstance(flag, bool) for flag in flags):
            raise ValueError("infrastructure policy flags must be boolean")
        raw_blueprints = data.get("blueprints")
        if not isinstance(raw_blueprints, Sequence) or isinstance(
            raw_blueprints, (str, bytes)
        ):
            raise TypeError("infrastructure policy blueprints must be a sequence")
        if not 1 <= len(raw_blueprints) <= MAX_BLUEPRINTS:
            raise ValueError("infrastructure policy requires 1..16 blueprints")
        blueprints = [self._blueprint(item) for item in raw_blueprints]
        identifiers = [item["id"] for item in blueprints]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("infrastructure blueprint ids must be unique")
        return {
            "enabled": flags[0],
            "municipal_budget": flags[1],
            "allow_canonical_routes": flags[2],
            "max_distance_miles": _finite(
                data.get("max_distance_miles", 500.0),
                "max_distance_miles",
                positive=True,
                maximum=1_000_000.0,
            ),
            "blueprints": blueprints,
        }

    def _blueprint(self, value: Any) -> dict[str, Any]:
        data = _closed(
            value,
            {
                "id",
                "name",
                "kind",
                "work_per_mile",
                "currency",
                "material",
                "labor",
                "economy",
            },
            "infrastructure blueprint",
        )
        if data.get("kind") != "road":
            raise ValueError("WESPACE-1.0 infrastructure supports road blueprints only")
        currency = _closed(
            data.get("currency"), {"key", "amount_per_mile"}, "currency"
        )
        material = _closed(
            data.get("material"), {"item_id", "amount_per_mile"}, "material"
        )
        labor = _closed(data.get("labor"), {"occupation", "amount"}, "labor")
        economy = _closed(
            data.get("economy"),
            {"capacity_qty_per_day", "risk", "cost_per_qty"},
            "economy",
        )
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
            raise ValueError("infrastructure blueprint name must be 1..200 characters")
        return {
            "id": _id(data.get("id"), "blueprint.id"),
            "name": name.strip(),
            "kind": "road",
            "work_per_mile": _finite(
                data.get("work_per_mile"), "work_per_mile", positive=True
            ),
            "currency": {
                "key": _id(currency.get("key"), "currency.key"),
                "amount_per_mile": _finite(
                    currency.get("amount_per_mile"),
                    "currency.amount_per_mile",
                    positive=True,
                ),
            },
            "material": {
                "item_id": _id(material.get("item_id"), "material.item_id"),
                "amount_per_mile": _finite(
                    material.get("amount_per_mile"),
                    "material.amount_per_mile",
                    positive=True,
                ),
            },
            "labor": {
                "occupation": _id(labor.get("occupation"), "labor.occupation"),
                "amount": _finite(labor.get("amount"), "labor.amount", positive=True),
            },
            "economy": {
                "capacity_qty_per_day": _finite(
                    economy.get("capacity_qty_per_day"),
                    "economy.capacity_qty_per_day",
                    positive=True,
                ),
                "risk": _finite(economy.get("risk"), "economy.risk", maximum=1.0),
                "cost_per_qty": _finite(
                    economy.get("cost_per_qty"), "economy.cost_per_qty"
                ),
            },
        }

    @staticmethod
    def _controlled_db(
        db: sqlite3.Connection, campaign_id: str, faction_id: str, location_id: str
    ) -> bool:
        row = db.execute(
            """SELECT controller_faction_id,control,occupation_state
               FROM politics_territorial_control
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        return bool(
            row
            and str(row["controller_faction_id"]) == faction_id
            and float(row["control"]) > 0
            and str(row["occupation_state"]) != "contested"
        )

    @staticmethod
    def _locked_db(
        db: sqlite3.Connection,
        campaign_id: str,
        atlas_id: str,
        from_id: str,
        to_id: str,
    ) -> bool:
        return (
            db.execute(
                """SELECT 1 FROM canon_locks WHERE campaign_id=? AND (
                     (object_kind='spatial_atlas' AND object_id=?) OR
                     (object_kind='location' AND object_id IN (?,?))) LIMIT 1""",
                (campaign_id, atlas_id, from_id, to_id),
            ).fetchone()
            is not None
        )

    def _source_context_db(
        self, db: sqlite3.Connection, campaign_id: str, location_id: str
    ) -> tuple[sqlite3.Row, list[sqlite3.Row]]:
        source = db.execute(
            """SELECT p.*,a.mode,a.miles_per_unit,a.terrain_json,a.semantic_digest
               FROM spatial_places p JOIN spatial_atlases a
                 ON a.campaign_id=p.campaign_id AND a.atlas_id=p.atlas_id
               WHERE p.campaign_id=? AND p.location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        if not source:
            raise ValueError("infrastructure source has no WESPACE place")
        destinations = db.execute(
            """SELECT * FROM spatial_places WHERE campaign_id=? AND atlas_id=?
               AND location_id<>? ORDER BY location_id LIMIT ?""",
            (campaign_id, source["atlas_id"], location_id, MAX_DESTINATIONS + 1),
        ).fetchall()
        if len(destinations) > MAX_DESTINATIONS:
            raise ValueError("infrastructure destination scan exceeds its bound")
        return source, destinations

    def _pending_pairs_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> set[frozenset[str]]:
        rows = db.execute(
            """SELECT metadata_json FROM politics_projects
               WHERE campaign_id=? AND project_kind=?
                 AND status IN ('planned','active') ORDER BY id LIMIT ?""",
            (campaign_id, INFRASTRUCTURE_PROJECT_KIND, MAX_PENDING_PROJECTS + 1),
        ).fetchall()
        if len(rows) > MAX_PENDING_PROJECTS:
            raise ValueError("pending infrastructure project bound exceeded")
        pairs: set[frozenset[str]] = set()
        for row in rows:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            infrastructure = metadata.get("civilization_infrastructure")
            contract = (
                infrastructure.get("contract")
                if isinstance(infrastructure, Mapping)
                else None
            )
            route = contract.get("route") if isinstance(contract, Mapping) else None
            if isinstance(route, Mapping):
                endpoints = frozenset(
                    (str(route.get("from_id") or ""), str(route.get("to_id") or ""))
                )
                if len(endpoints) == 2 and "" not in endpoints:
                    pairs.add(endpoints)
        return pairs

    @staticmethod
    def _has_direct_route_db(
        db: sqlite3.Connection, campaign_id: str, from_id: str, to_id: str
    ) -> bool:
        return (
            db.execute(
                """SELECT 1 FROM spatial_routes WHERE campaign_id=? AND
                   ((from_location_id=? AND to_location_id=?) OR
                    (from_location_id=? AND to_location_id=?)) LIMIT 1""",
                (campaign_id, from_id, to_id, to_id, from_id),
            ).fetchone()
            is not None
        )

    def _derive_route_db(
        self,
        source: sqlite3.Row,
        destination: sqlite3.Row,
    ) -> dict[str, Any]:
        if str(destination["atlas_id"]) != str(source["atlas_id"]):
            raise ValueError("infrastructure endpoints must share one WESPACE atlas")
        mw, _ = _mapwright()
        terrain = mw.TerrainResult.from_dict(json.loads(source["terrain_json"]))
        from_cell = int(source["terrain_cell_id"])
        to_cell = int(destination["terrain_cell_id"])
        if from_cell == to_cell:
            raise ValueError("infrastructure endpoints occupy the same terrain cell")
        roads = mw.RegionalRoadGenerator().generate(
            terrain,
            [
                (float(terrain.cells[from_cell].cx), float(terrain.cells[from_cell].cy)),
                (float(terrain.cells[to_cell].cx), float(terrain.cells[to_cell].cy)),
            ],
        )
        if len(roads) != 1 or not 2 <= len(roads[0].cells) <= MAX_ROUTE_POINTS:
            raise ValueError("WESPACE could not derive one bounded terrain route")
        road_cells = [int(item) for item in roads[0].cells]
        if road_cells[0] == to_cell and road_cells[-1] == from_cell:
            road_cells.reverse()
        if road_cells[0] != from_cell or road_cells[-1] != to_cell:
            raise ValueError("WESPACE route endpoints do not match persisted places")
        if any(
            second not in terrain.cells[first].neighbors
            for first, second in pairwise(road_cells)
        ):
            raise ValueError("WESPACE returned a discontinuous terrain route")
        scale = float(source["miles_per_unit"])
        polyline = [
            [
                round(float(terrain.cells[cell].cx) * scale, 8),
                round(float(terrain.cells[cell].cy) * scale, 8),
            ]
            for cell in road_cells
        ]
        distance = round(
            sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in pairwise(polyline)),
            8,
        )
        if distance <= 0:
            raise ValueError("WESPACE route distance must be positive")
        travel_hours = round(
            distance / PACE_MILES_PER_ELAPSED_DAY * ELAPSED_DAY_HOURS, 8
        )
        crossings = _route_crossings([terrain.cells[cell] for cell in road_cells])
        structures = {item["structure"] for item in crossings}
        quality = (
            "road_with_ferry"
            if "ferry" in structures
            else ("road_with_bridge" if "bridge" in structures else "road")
        )
        transport = "mixed" if crossings else "road"
        derived = {
            "atlas_id": str(source["atlas_id"]),
            "from_id": str(source["location_id"]),
            "to_id": str(destination["location_id"]),
            "distance_miles": distance,
            "travel_hours": travel_hours,
            "road_quality": quality,
            "bidirectional": True,
            "polyline_miles": polyline,
            "crossings": crossings,
            "metadata": {
                "road_cells": road_cells,
                "crossings": crossings,
                "transport_mode": transport,
                "pace_miles_per_elapsed_day": PACE_MILES_PER_ELAPSED_DAY,
                "elapsed_day_hours": ELAPSED_DAY_HOURS,
                "travel_time_formula": (
                    "distance_miles / 24 miles_per_day * 24 elapsed_hours"
                ),
            },
        }
        derived["path_digest"] = semantic_digest(
            {
                "contract": WESPACE_VERSION,
                "atlas_digest": str(source["semantic_digest"]),
                "route": derived,
            }
        )
        return derived

    def propose_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        when: datetime,
    ) -> list[dict[str, Any]]:
        del when
        campaign_id = _id(campaign_id, "campaign_id")
        parsed = self._scope(scope)
        policy = parsed["policy"]
        if not policy["enabled"] or not self._controlled_db(
            db, campaign_id, parsed["faction_id"], parsed["location_id"]
        ):
            return []
        source, destinations = self._source_context_db(
            db, campaign_id, parsed["location_id"]
        )
        if str(source["mode"]) == "canonical" and not policy["allow_canonical_routes"]:
            return []
        pending = self._pending_pairs_db(db, campaign_id)
        candidates: list[dict[str, Any]] = []
        for destination in destinations:
            to_id = str(destination["location_id"])
            endpoints = frozenset((parsed["location_id"], to_id))
            if (
                endpoints in pending
                or self._has_direct_route_db(
                    db, campaign_id, parsed["location_id"], to_id
                )
                or not self._controlled_db(
                    db, campaign_id, parsed["faction_id"], to_id
                )
                or self._locked_db(
                    db,
                    campaign_id,
                    str(source["atlas_id"]),
                    parsed["location_id"],
                    to_id,
                )
            ):
                continue
            route = self._derive_route_db(source, destination)
            if route["distance_miles"] > policy["max_distance_miles"] + _EPSILON:
                continue
            existing = self.e._route_locations_db(
                db, campaign_id, parsed["location_id"], to_id
            )
            if existing["reachable"] and route["travel_hours"] + _EPSILON >= float(
                existing["travel_hours"]
            ):
                continue
            saving = (
                1.0
                if not existing["reachable"]
                else max(
                    0.0,
                    (float(existing["travel_hours"]) - route["travel_hours"])
                    / max(float(existing["travel_hours"]), _EPSILON),
                )
            )
            for blueprint in policy["blueprints"]:
                identity = {
                    "version": INFRASTRUCTURE_VERSION,
                    "scope_id": parsed["id"],
                    "blueprint_id": blueprint["id"],
                    "atlas_id": route["atlas_id"],
                    "from_id": route["from_id"],
                    "to_id": route["to_id"],
                    "path_digest": route["path_digest"],
                }
                candidate_id = "infrastructure:" + semantic_digest(identity)[:24]
                candidates.append(
                    {
                        "id": candidate_id,
                        "kind": "build_road",
                        "score": round(1.0 + saving, 9),
                        "evidence": [
                            f"wespace_path:{route['atlas_id']}:{route['path_digest']}",
                            (
                                f"route_gap:{parsed['location_id']}:{to_id}:unreachable"
                                if not existing["reachable"]
                                else f"route_saving_hours:{round(float(existing['travel_hours']) - route['travel_hours'], 8)}"
                            ),
                        ],
                        "arguments": {
                            "blueprint_id": blueprint["id"],
                            "from_location_id": parsed["location_id"],
                            "to_location_id": to_id,
                            "atlas_id": route["atlas_id"],
                            "path_digest": route["path_digest"],
                        },
                    }
                )
        return sorted(
            candidates, key=lambda item: (-float(item["score"]), str(item["id"]))
        )[:16]

    @staticmethod
    def _decision_ids(campaign_id: str, decision_key: str) -> tuple[str, str]:
        if not isinstance(decision_key, str) or not decision_key.strip():
            raise ValueError("decision_key is required")
        if len(decision_key.encode("utf-8")) > 1000:
            raise ValueError("decision_key exceeds bounded length")
        digest = hashlib.sha256(
            f"{INFRASTRUCTURE_VERSION}\0{campaign_id}\0{decision_key}".encode()
        ).hexdigest()
        return f"civinfra:{digest[:24]}", digest

    def project_terms_db(self, db, campaign_id, parsed, arguments):
        """Price the exact route selected by a scheduler or civic approval."""
        blueprint = next(item for item in parsed["policy"]["blueprints"] if item["id"] == arguments["blueprint_id"])
        if not db.execute("SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                          (campaign_id, blueprint["material"]["item_id"])).fetchone():
            raise ValueError("infrastructure material item does not exist")
        source, destinations = self._source_context_db(db, campaign_id, parsed["location_id"])
        destination = next(row for row in destinations if str(row["location_id"]) == arguments["to_location_id"])
        route = self._derive_route_db(source, destination)
        if route["path_digest"] != arguments["path_digest"]:
            raise ValueError("infrastructure path changed before commitment")
        distance = float(route["distance_miles"])
        currency_amount = _up(blueprint["currency"]["amount_per_mile"] * distance)
        material_amount = _up(blueprint["material"]["amount_per_mile"] * distance)
        work_required = _up(blueprint["work_per_mile"] * distance)
        for amount, field in ((currency_amount, "currency requirement"), (material_amount, "material requirement"),
                              (work_required, "work requirement")):
            _finite(amount, field, positive=True)
        return blueprint, route, currency_amount, material_amount, work_required

    def execute_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        candidate: Mapping[str, Any],
        *,
        revision: int,
        when: datetime,
        decision_key: str,
        emit: Any | None = None,
    ) -> dict[str, Any]:
        campaign_id = _id(campaign_id, "campaign_id")
        when = _utc(when)
        parsed = self._scope(scope)
        supplied = _closed(
            candidate,
            {"id", "kind", "score", "evidence", "arguments"},
            "infrastructure candidate",
        )
        project_id, decision_digest = self._decision_ids(campaign_id, decision_key)
        existing = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        expected_decision = {
            "version": INFRASTRUCTURE_VERSION,
            "decision_digest": decision_digest,
            "scope_id": parsed["id"],
            "candidate_id": str(supplied.get("id") or ""),
            "arguments": dict(supplied.get("arguments") or {}),
        }
        if existing:
            metadata = self.e._loads(existing["metadata_json"] or "{}")
            infrastructure = metadata.get("civilization_infrastructure")
            actual_decision = (
                {key: infrastructure.get(key) for key in expected_decision}
                if isinstance(infrastructure, Mapping)
                else None
            )
            if actual_decision != expected_decision:
                raise ValueError("decision_key conflicts with existing infrastructure project")
            return {
                "status": "replayed",
                "project_status": str(existing["status"]),
                "project_id": project_id,
                "replayed": True,
            }
        proposals = self.propose_db(db, campaign_id, parsed, when)
        matches = [item for item in proposals if item["id"] == supplied.get("id")]
        if len(matches) != 1 or supplied != matches[0]:
            raise ValueError("infrastructure candidate is stale or not eligible")
        arguments = matches[0]["arguments"]
        blueprint, route, currency_amount, material_amount, work_required = self.project_terms_db(
            db, campaign_id, parsed, arguments,
        )
        route_id = f"civroad:{decision_digest[:24]}"
        route = {"id": route_id, **{k: v for k, v in route.items() if k != "path_digest"}}
        route["metadata"] = {
            **route["metadata"],
            "civilization_infrastructure": {
                "version": INFRASTRUCTURE_VERSION,
                "project_id": project_id,
                "path_digest": arguments["path_digest"],
            },
        }
        municipal = parsed["policy"]["municipal_budget"]
        requirements = [
            {
                "kind": "currency",
                "key": blueprint["currency"]["key"],
                "amount": currency_amount,
                "actor_kind": "location" if municipal else "faction",
                "actor_id": parsed["location_id"] if municipal else parsed["faction_id"],
            },
            {
                "kind": "inventory",
                "key": blueprint["material"]["item_id"],
                "amount": material_amount,
                "actor_kind": "location",
                "actor_id": parsed["location_id"],
            },
            {
                "kind": "labor",
                "key": blueprint["labor"]["occupation"],
                "amount": blueprint["labor"]["amount"],
                "actor_kind": "faction",
                "actor_id": parsed["faction_id"],
                "location_id": parsed["location_id"],
            },
        ]
        contract = {
            "route": route,
            "economy": blueprint["economy"],
            "allow_canonical_routes": parsed["policy"]["allow_canonical_routes"],
            "funding": {
                "municipal_budget": municipal,
                "currency_key": blueprint["currency"]["key"],
                "currency_amount": currency_amount,
                "material_item_id": blueprint["material"]["item_id"],
                "material_amount": material_amount,
                "labor_occupation": blueprint["labor"]["occupation"],
                "labor_amount": blueprint["labor"]["amount"],
                "source_location_id": parsed["location_id"],
                "controller_faction_id": parsed["faction_id"],
            },
        }
        metadata = {
            "civilization_infrastructure": {
                **expected_decision,
                "contract": contract,
            }
        }
        politics = PoliticsKernel(self.e)
        politics.create_project_db(
            db,
            campaign_id,
            project_id,
            owner_faction_id=parsed["faction_id"],
            location_id=parsed["location_id"],
            project_kind=INFRASTRUCTURE_PROJECT_KIND,
            name=f"Build {blueprint['name']} to {arguments['to_location_id']}",
            work_required=work_required,
            requirements=requirements,
            revision=int(revision),
            when=when,
            metadata=metadata,
        )
        politics.start_project_db(
            db, campaign_id, project_id, revision=int(revision), when=when
        )
        if emit:
            emit(
                "infrastructure_project_started",
                f"Road project started: {blueprint['name']}",
                {
                    "project_id": project_id,
                    "from_location_id": route["from_id"],
                    "to_location_id": route["to_id"],
                    "distance_miles": route["distance_miles"],
                },
                parsed["location_id"],
                when,
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="faction",
                principal_id=parsed["faction_id"],
            )
        return {
            "status": "started",
            "project_status": "active",
            "project_id": project_id,
            "route_id": route_id,
            "replayed": False,
        }

    def _project_contract(
        self, project: sqlite3.Row | Mapping[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        data = dict(project)
        raw_metadata = data.get("metadata_json", data.get("metadata", {}))
        metadata = (
            self.e._loads(raw_metadata or "{}")
            if isinstance(raw_metadata, str)
            else dict(raw_metadata or {})
        )
        infrastructure = metadata.get("civilization_infrastructure")
        if not isinstance(infrastructure, Mapping):
            raise TypeError("infrastructure project metadata is missing")
        if infrastructure.get("version") != INFRASTRUCTURE_VERSION:
            raise ValueError("infrastructure project version is invalid")
        contract = infrastructure.get("contract")
        if not isinstance(contract, Mapping):
            raise TypeError("infrastructure project contract is missing")
        return metadata, dict(contract)

    def _contract_current_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: Mapping[str, Any],
        contract: Mapping[str, Any],
    ) -> tuple[bool, str | None]:
        route = contract.get("route")
        funding = contract.get("funding")
        if not isinstance(route, Mapping) or not isinstance(funding, Mapping):
            return False, "infrastructure_contract_malformed"
        try:
            faction_id = _id(project.get("owner_faction_id"), "owner_faction_id")
            from_id = _id(route.get("from_id"), "route.from_id")
            to_id = _id(route.get("to_id"), "route.to_id")
            atlas_id = _id(route.get("atlas_id"), "route.atlas_id")
            if str(project.get("location_id")) != from_id:
                return False, "infrastructure_project_source_mismatch"
            if not all(
                self._controlled_db(db, campaign_id, faction_id, location)
                for location in (from_id, to_id)
            ):
                return False, "infrastructure_endpoint_authority_changed"
            atlas = db.execute(
                "SELECT mode FROM spatial_atlases WHERE campaign_id=? AND atlas_id=?",
                (campaign_id, atlas_id),
            ).fetchone()
            if not atlas:
                return False, "infrastructure_atlas_missing"
            allow_canonical = contract.get("allow_canonical_routes")
            if not isinstance(allow_canonical, bool):
                return False, "infrastructure_canonical_policy_invalid"
            if str(atlas["mode"]) == "canonical" and not allow_canonical:
                return False, "infrastructure_canonical_route_not_allowed"
            if self._locked_db(db, campaign_id, atlas_id, from_id, to_id):
                return False, "infrastructure_geography_locked"
            source, destinations = self._source_context_db(db, campaign_id, from_id)
            destination = next(
                row for row in destinations if str(row["location_id"]) == to_id
            )
            derived = self._derive_route_db(source, destination)
            expected = {key: value for key, value in route.items() if key != "id"}
            actual = {key: value for key, value in derived.items() if key != "path_digest"}
            expected_metadata = dict(expected.get("metadata") or {})
            expected_metadata.pop("civilization_infrastructure", None)
            expected["metadata"] = expected_metadata
            if actual != expected:
                return False, "infrastructure_wespace_path_changed"
            if self._has_direct_route_db(db, campaign_id, from_id, to_id):
                return False, "infrastructure_route_already_materialized"
        except (KeyError, StopIteration, TypeError, ValueError):
            return False, "infrastructure_contract_or_geography_invalid"
        rows = db.execute(
            """SELECT * FROM politics_commitments WHERE campaign_id=?
               AND purpose_kind='project' AND purpose_id=? ORDER BY id""",
            (campaign_id, project["id"]),
        ).fetchall()
        if len(rows) != 3 or any(str(row["status"]) != "reserved" for row in rows):
            return False, "infrastructure_commitments_not_reserved"
        kinds = {str(row["resource_kind"]): row for row in rows}
        if set(kinds) != {"currency", "inventory", "labor"}:
            return False, "infrastructure_commitments_not_exact"
        municipal = funding.get("municipal_budget")
        if not isinstance(municipal, bool):
            return False, "infrastructure_funding_contract_invalid"
        try:
            expected = {
                "currency": {
                    "key": _id(funding.get("currency_key"), "funding.currency_key"),
                    "amount": _finite(
                        funding.get("currency_amount"),
                        "funding.currency_amount",
                        positive=True,
                    ),
                    "actor_kind": "location" if municipal else "faction",
                    "actor_id": from_id if municipal else faction_id,
                    "location_id": None,
                },
                "inventory": {
                    "key": _id(
                        funding.get("material_item_id"),
                        "funding.material_item_id",
                    ),
                    "amount": _finite(
                        funding.get("material_amount"),
                        "funding.material_amount",
                        positive=True,
                    ),
                    "actor_kind": "location",
                    "actor_id": from_id,
                    "location_id": None,
                },
                "labor": {
                    "key": _id(
                        funding.get("labor_occupation"),
                        "funding.labor_occupation",
                    ),
                    "amount": _finite(
                        funding.get("labor_amount"),
                        "funding.labor_amount",
                        positive=True,
                    ),
                    "actor_kind": "faction",
                    "actor_id": faction_id,
                    "location_id": from_id,
                },
            }
        except (TypeError, ValueError):
            return False, "infrastructure_funding_contract_invalid"
        for kind, row in kinds.items():
            item = expected[kind]
            if (
                str(row["resource_key"]) != item["key"]
                or str(row["actor_kind"]) != item["actor_kind"]
                or str(row["actor_id"]) != item["actor_id"]
                or (str(row["location_id"]) if row["location_id"] is not None else None)
                != item["location_id"]
                or abs(float(row["amount"]) - item["amount"]) > _EPSILON
                or abs(float(row["consumed"])) > _EPSILON
                or abs(float(row["released"])) > _EPSILON
            ):
                return False, "infrastructure_commitments_not_exact"
            metadata = self.e._loads(row["metadata_json"] or "{}")
            if kind in {"currency", "inventory"} and metadata.get("escrowed") is not True:
                return False, "infrastructure_commitments_not_escrowed"
        labor = kinds["labor"]
        total = db.execute(
            """SELECT COALESCE(SUM(amount-consumed-released),0) n
               FROM politics_commitments WHERE campaign_id=? AND resource_kind='labor'
                 AND resource_key=? AND location_id=? AND status='reserved'""",
            (campaign_id, labor["resource_key"], from_id),
        ).fetchone()
        snapshot = db.execute(
            """SELECT state_json FROM settlement_labor WHERE campaign_id=?
               AND location_id=? AND occupation=?""",
            (campaign_id, from_id, labor["resource_key"]),
        ).fetchone()
        if not snapshot:
            return False, "infrastructure_labor_snapshot_missing"
        state = self.e._loads(snapshot["state_json"] or "{}")
        filled = state.get("politics_labor_reserved_filled")
        if (
            isinstance(filled, bool)
            or not isinstance(filled, (int, float))
            or not math.isfinite(float(filled))
            or float(filled) + _EPSILON < float(total["n"] or 0.0)
        ):
            return False, "infrastructure_labor_shortfall"
        return True, None

    def project_progress_preflight_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: sqlite3.Row | Mapping[str, Any],
        when: datetime,
    ) -> dict[str, Any]:
        del when
        data = dict(project)
        raw_metadata = data.get("metadata_json", data.get("metadata", {}))
        metadata = (
            self.e._loads(raw_metadata or "{}")
            if isinstance(raw_metadata, str)
            else dict(raw_metadata or {})
        )
        present = "civilization_infrastructure" in metadata
        if str(data.get("project_kind") or "") != INFRASTRUCTURE_PROJECT_KIND:
            if present:
                return {
                    "handled": True,
                    "allowed": False,
                    "reason": "infrastructure_project_kind_mismatch",
                }
            return {"handled": False, "allowed": True}
        try:
            _, contract = self._project_contract(data)
        except (TypeError, ValueError):
            return {
                "handled": True,
                "allowed": False,
                "reason": "infrastructure_contract_invalid",
            }
        allowed, reason = self._contract_current_db(
            db, campaign_id, data, contract
        )
        result: dict[str, Any] = {"handled": True, "allowed": allowed}
        if reason:
            result["reason"] = reason
        return result

    def complete_project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: sqlite3.Row | Mapping[str, Any],
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        supplied = dict(project)
        raw_metadata = supplied.get("metadata_json", supplied.get("metadata", {}))
        supplied_metadata = (
            self.e._loads(raw_metadata or "{}")
            if isinstance(raw_metadata, str)
            else dict(raw_metadata or {})
        )
        present = "civilization_infrastructure" in supplied_metadata
        if str(supplied.get("project_kind") or "") != INFRASTRUCTURE_PROJECT_KIND:
            if present:
                raise ValueError("infrastructure project kind does not match metadata")
            return {"handled": False}
        project_id = _id(supplied.get("id"), "project_id")
        canonical = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if not canonical:
            raise KeyError(f"unknown infrastructure project: {project_id}")
        data = dict(canonical)
        if str(data["status"]) != "active":
            raise ValueError("infrastructure completion requires an active project")
        if float(data["progress"]) + _EPSILON < float(data["work_required"]):
            raise ValueError("infrastructure completion requires persisted full progress")
        metadata, contract = self._project_contract(data)
        infrastructure = dict(metadata["civilization_infrastructure"])
        old_receipt = contract.get("receipt")
        identity = {key: value for key, value in contract.items() if key != "receipt"}
        receipt_id = semantic_digest(
            {
                "version": INFRASTRUCTURE_VERSION,
                "campaign_id": campaign_id,
                "project_id": project_id,
                "contract": identity,
            }
        )
        if isinstance(old_receipt, Mapping):
            if old_receipt.get("id") != receipt_id:
                raise ValueError("infrastructure completion receipt is invalid")
            return {
                "handled": True,
                "replayed": True,
                "receipt": dict(old_receipt),
                "project_metadata": metadata,
            }
        preflight = self.project_progress_preflight_db(
            db, campaign_id, data, _utc(when)
        )
        if not preflight["allowed"]:
            raise ValueError(str(preflight.get("reason") or "infrastructure preflight failed"))
        route = dict(contract["route"])
        route_metadata = dict(route["metadata"])
        route_metadata["civilization_infrastructure"] = {
            **dict(route_metadata["civilization_infrastructure"]),
            "receipt_id": receipt_id,
        }
        route["metadata"] = route_metadata
        receipt = {
            "id": receipt_id,
            "project_id": project_id,
            "completed_world_time": _utc(when).isoformat(),
            "revision": int(revision),
            "spatial_route_id": route["id"],
            "from_location_id": route["from_id"],
            "to_location_id": route["to_id"],
            "economy_route_ids": [
                f"{route['id']}:forward",
                f"{route['id']}:reverse",
            ],
        }
        upsert_constructed_route_db(
            db,
            campaign_id,
            route,
            revision=int(revision),
            when=_utc(when),
            allow_canonical=bool(contract["allow_canonical_routes"]),
        )
        link_metadata = {
            "spatial_contract": WESPACE_VERSION,
            "spatial_route_id": route["id"],
            "distance_miles": route["distance_miles"],
            "crossings": route["crossings"],
            "transport_mode": route["metadata"]["transport_mode"],
            "pace_miles_per_elapsed_day": PACE_MILES_PER_ELAPSED_DAY,
            "elapsed_day_hours": ELAPSED_DAY_HOURS,
            "civilization_infrastructure": {
                "project_id": project_id,
                "receipt_id": receipt_id,
            },
        }
        self.e._save_location_link_db(
            db,
            campaign_id,
            route["from_id"],
            route["to_id"],
            route["travel_hours"],
            road_quality=route["road_quality"],
            bidirectional=True,
            metadata=link_metadata,
            revision=int(revision),
            when=_utc(when),
        )
        economy = dict(contract["economy"])
        economy_kernel = EconomyKernel(self.e)
        for suffix, from_id, to_id in (
            ("forward", route["from_id"], route["to_id"]),
            ("reverse", route["to_id"], route["from_id"]),
        ):
            economy_kernel.save_route_db(
                db,
                campaign_id,
                f"{route['id']}:{suffix}",
                from_id,
                to_id,
                travel_hours=route["travel_hours"],
                capacity_qty_per_day=economy["capacity_qty_per_day"],
                risk=economy["risk"],
                cost_per_qty=economy["cost_per_qty"],
                carrier_owner_kind="faction",
                carrier_owner_id=str(data["owner_faction_id"]),
                active=True,
                state={
                    "civilization_infrastructure": {
                        "version": INFRASTRUCTURE_VERSION,
                        "project_id": project_id,
                        "spatial_route_id": route["id"],
                        "receipt_id": receipt_id,
                    }
                },
                revision=int(revision),
                when=_utc(when),
            )
        contract = dict(contract)
        contract["receipt"] = receipt
        infrastructure["contract"] = contract
        metadata["civilization_infrastructure"] = infrastructure
        return {
            "handled": True,
            "replayed": False,
            "receipt": receipt,
            "project_metadata": metadata,
        }
