from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from .construction import (
    CONSTRUCTION_PROJECT_KIND,
    ConstructionKernel,
    _point_in_or_on_polygon,
    _polygons_overlap,
)
from .politics import PoliticsKernel
from .population import PopulationKernel
from .spatial import _mapwright, _validate_development_reserve

PLANNING_VERSION = "WESETTLEMENT-1.0"
MAX_CANDIDATES = 16
MAX_BLUEPRINTS = 64
MAX_PENDING = 4096
MAX_SITE_TESTS = 8192
MAX_SURFACE_TILES = 16384
_ID_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-"
)
_STRUCTURAL_MATERIALS = frozenset({"wood", "stone", "earth", "metal", "glass"})


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _id(value: Any, field: str) -> str:
    result = str(value or "").strip()
    if not result or len(result) > 100 or any(char not in _ID_CHARS for char in result):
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
        raise ValueError(f"{field} must be finite")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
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
    unknown = set(result) - allowed
    if unknown:
        raise ValueError(f"unknown {field} fields: {sorted(unknown)}")
    return result


class SettlementPlanningKernel:
    """Bounded settlement-pressure adapter over canonical owner kernels.

    The civilization coordinator owns scheduling, decision receipts, savepoints,
    and retries.  This adapter only proposes local service construction and
    executes one exact, server-derived candidate in the caller's transaction.
    """

    def __init__(self, engine: Any):
        self.e = engine

    def _scope(self, scope: Mapping[str, Any]) -> dict[str, Any]:
        data = _closed(
            scope,
            {"id", "domain", "faction_id", "location_id", "policy"},
            "settlement scope",
        )
        if str(data.get("domain")) != "settlement":
            raise ValueError("settlement scope domain must be settlement")
        result = {
            "id": _id(data.get("id"), "scope.id"),
            "domain": "settlement",
            "faction_id": _id(data.get("faction_id"), "scope.faction_id"),
            "location_id": _id(data.get("location_id"), "scope.location_id"),
            "policy": self._policy(data.get("policy")),
        }
        return result

    def _policy(self, value: Any) -> dict[str, Any]:
        data = _closed(
            value,
            {
                "enabled",
                "municipal_budget",
                "canonical_local_development",
                "blueprints",
            },
            "settlement policy",
        )
        enabled = data.get("enabled", True)
        municipal = data.get("municipal_budget", False)
        canonical = data.get("canonical_local_development", False)
        if not all(isinstance(item, bool) for item in (enabled, municipal, canonical)):
            raise ValueError("settlement policy flags must be boolean")
        raw_blueprints = data.get("blueprints")
        if not isinstance(raw_blueprints, Sequence) or isinstance(
            raw_blueprints, (str, bytes)
        ):
            raise TypeError("settlement policy blueprints must be a sequence")
        if len(raw_blueprints) > MAX_BLUEPRINTS:
            raise ValueError("settlement policy exceeds blueprint bound")
        blueprints = [self._blueprint(item) for item in raw_blueprints]
        ids = [item["id"] for item in blueprints]
        kinds = [item["service_kind"] for item in blueprints]
        if len(ids) != len(set(ids)):
            raise ValueError("settlement blueprint ids must be unique")
        if len(kinds) != len(set(kinds)):
            raise ValueError("settlement service kinds must have one blueprint")
        return {
            "enabled": enabled,
            "municipal_budget": municipal,
            "canonical_local_development": canonical,
            "blueprints": blueprints,
        }

    def _blueprint(self, value: Any) -> dict[str, Any]:
        data = _closed(
            value,
            {
                "id",
                "service_kind",
                "name",
                "capacity",
                "work_required",
                "currency",
                "material",
                "labor",
                "footprint",
                "physical",
                "enterable",
            },
            "settlement blueprint",
        )
        currency = _closed(data.get("currency"), {"key", "amount"}, "currency")
        material = _closed(
            data.get("material"),
            {"item_id", "amount", "structural_material"},
            "material",
        )
        labor = _closed(data.get("labor"), {"occupation", "amount"}, "labor")
        footprint = _closed(
            data.get("footprint"), {"width", "height"}, "footprint"
        )
        physical = _closed(
            data.get("physical"), {"terrain", "terrain_hp"}, "physical"
        )
        structural = _id(
            material.get("structural_material"), "material.structural_material"
        ).lower()
        if structural not in _STRUCTURAL_MATERIALS:
            raise ValueError("blueprint structural material is unsupported")
        name = str(data.get("name") or "").strip()[:200]
        terrain = str(physical.get("terrain") or "").strip()[:160]
        if not name or not terrain:
            raise ValueError("blueprint name and physical terrain are required")
        enterable = data.get("enterable", False)
        if not isinstance(enterable, bool):
            raise ValueError("blueprint.enterable must be boolean")
        return {
            "id": _id(data.get("id"), "blueprint.id"),
            "service_kind": _id(
                data.get("service_kind"), "blueprint.service_kind"
            ).lower(),
            "name": name,
            "capacity": _finite(
                data.get("capacity"), "blueprint.capacity", positive=True
            ),
            "work_required": _finite(
                data.get("work_required"), "blueprint.work_required", positive=True
            ),
            "currency": {
                "key": _id(currency.get("key"), "currency.key"),
                "amount": _finite(
                    currency.get("amount"), "currency.amount", positive=True
                ),
            },
            "material": {
                "item_id": _id(material.get("item_id"), "material.item_id"),
                "amount": _finite(
                    material.get("amount"), "material.amount", positive=True
                ),
                "structural_material": structural,
            },
            "labor": {
                "occupation": _id(labor.get("occupation"), "labor.occupation"),
                "amount": _finite(
                    labor.get("amount"), "labor.amount", positive=True
                ),
            },
            "footprint": {
                "width": _finite(
                    footprint.get("width"),
                    "footprint.width",
                    minimum=1.0,
                    maximum=256.0,
                    positive=True,
                ),
                "height": _finite(
                    footprint.get("height"),
                    "footprint.height",
                    minimum=1.0,
                    maximum=256.0,
                    positive=True,
                ),
            },
            "physical": {
                "terrain": terrain,
                "terrain_hp": _finite(
                    physical.get("terrain_hp"),
                    "physical.terrain_hp",
                    positive=True,
                ),
            },
            "enterable": enterable,
        }

    def _controller_db(
        self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any]
    ) -> bool:
        row = db.execute(
            """SELECT controller_faction_id,control,occupation_state
               FROM politics_territorial_control
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, scope["location_id"]),
        ).fetchone()
        return bool(
            row
            and str(row["controller_faction_id"]) == scope["faction_id"]
            and float(row["control"]) > 0
            and str(row["occupation_state"]) != "contested"
        )

    def _pending_capacity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        service_kind: str,
    ) -> float:
        rows = db.execute(
            """SELECT metadata_json FROM politics_projects
               WHERE campaign_id=? AND location_id=? AND project_kind=?
                 AND status IN ('planned','active') ORDER BY id LIMIT ?""",
            (
                campaign_id,
                location_id,
                CONSTRUCTION_PROJECT_KIND,
                MAX_PENDING + 1,
            ),
        ).fetchall()
        if len(rows) > MAX_PENDING:
            raise ValueError("settlement planning exceeds pending-project bound")
        capacity = 0.0
        for row in rows:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            contract = metadata.get("construction")
            service = contract.get("service") if isinstance(contract, Mapping) else None
            if isinstance(service, Mapping) and str(
                service.get("kind") or ""
            ).lower() == service_kind:
                capacity += _finite(
                    service.get("capacity", 0),
                    "pending service capacity",
                    minimum=0.0,
                )
        return capacity

    @staticmethod
    def _candidate_id(location_id: str, service_kind: str, blueprint_id: str) -> str:
        digest = hashlib.sha256(
            json.dumps(
                [PLANNING_VERSION, location_id, service_kind, blueprint_id],
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:24]
        return f"settlement:{digest}"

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
        if not parsed["policy"]["enabled"] or not self._controller_db(
            db, campaign_id, parsed
        ):
            return []
        by_kind = {
            item["service_kind"]: item for item in parsed["policy"]["blueprints"]
        }
        rows = db.execute(
            """SELECT service_kind,required_capacity,available_capacity,gap
               FROM settlement_service_needs
               WHERE campaign_id=? AND location_id=? AND gap>0
               ORDER BY service_kind LIMIT ?""",
            (campaign_id, parsed["location_id"], MAX_CANDIDATES * 4 + 1),
        ).fetchall()
        if len(rows) > MAX_CANDIDATES * 4:
            raise ValueError("settlement service pressure exceeds proposal scan bound")
        pressures = [
            {
                "service_kind": str(row["service_kind"]).lower(),
                "required_capacity": float(row["required_capacity"]),
                "gap": float(row["gap"]),
                "evidence_kind": "settlement_service_need",
            }
            for row in rows
            if str(row["service_kind"]).lower() not in {"housing", "water"}
        ]
        capacity_kinds = sorted(set(by_kind) & {"housing", "water"})
        if capacity_kinds:
            metrics = PopulationKernel(self.e)._settlement_metrics_db(
                db, campaign_id, parsed["location_id"]
            )
            for kind in capacity_kinds:
                if not bool(metrics[f"{kind}_capacity_known"]):
                    continue
                required = max(0.0, float(metrics["population"]))
                available = max(0.0, float(metrics[f"{kind}_capacity"]))
                gap = max(0.0, required - available)
                if gap > 1e-9:
                    pressures.append(
                        {
                            "service_kind": kind,
                            "required_capacity": required,
                            "gap": gap,
                            "evidence_kind": "settlement_capacity_need",
                        }
                    )
        candidates: list[dict[str, Any]] = []
        for row in pressures:
            kind = str(row["service_kind"])
            blueprint = by_kind.get(kind)
            if not blueprint:
                continue
            pending = self._pending_capacity_db(
                db, campaign_id, parsed["location_id"], kind
            )
            remaining = max(0.0, float(row["gap"]) - pending)
            if remaining <= 1e-9:
                continue
            required = max(1e-9, float(row["required_capacity"]))
            candidate_id = self._candidate_id(
                parsed["location_id"], kind, blueprint["id"]
            )
            candidates.append(
                {
                    "id": candidate_id,
                    "kind": "build_service",
                    "score": round(remaining / required, 9),
                    "evidence": [
                        f"{row['evidence_kind']}:{parsed['location_id']}:{kind}"
                    ],
                    "arguments": {
                        "blueprint_id": blueprint["id"],
                        "location_id": parsed["location_id"],
                        "service_kind": kind,
                    },
                }
            )
        candidates.sort(key=lambda item: (-float(item["score"]), str(item["id"])))
        return candidates[:MAX_CANDIDATES]

    def _development_map_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        *,
        allow_canonical: bool,
    ) -> sqlite3.Row:
        row = db.execute(
            """SELECT lm.*,a.mode AS atlas_mode
               FROM spatial_local_maps lm JOIN spatial_atlases a
                 ON a.campaign_id=lm.campaign_id AND a.atlas_id=lm.atlas_id
               WHERE lm.campaign_id=? AND lm.location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        if not row:
            raise ValueError("settlement has no WESPACE local map")
        if str(row["atlas_mode"]) == "canonical":
            if not allow_canonical:
                raise ValueError("canonical local development is not permitted")
            locks = db.execute(
                """SELECT object_kind,object_id FROM canon_locks
                   WHERE campaign_id=? AND (
                     (object_kind='spatial_atlas' AND object_id=?) OR
                     (object_kind='spatial_local_map' AND object_id=?) OR
                     (object_kind='location' AND object_id=?)) LIMIT 1""",
                (campaign_id, row["atlas_id"], row["map_id"], location_id),
            ).fetchone()
            if locks:
                raise ValueError("canonical settlement geometry is locked")
        return row

    def _footprint_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        local: sqlite3.Row,
        blueprint: Mapping[str, Any],
    ) -> tuple[int, list[list[float]]]:
        mw, _ = _mapwright()
        settlement = mw.Settlement.from_dict(json.loads(local["settlement_json"]))
        occupied = [list(lot.polygon) for lot in settlement.lots]
        pending = db.execute(
            """SELECT metadata_json FROM politics_projects
               WHERE campaign_id=? AND location_id=? AND project_kind=?
                 AND status IN ('planned','active') ORDER BY id LIMIT ?""",
            (
                campaign_id,
                local["location_id"],
                CONSTRUCTION_PROJECT_KIND,
                MAX_PENDING + 1,
            ),
        ).fetchall()
        if len(pending) > MAX_PENDING:
            raise ValueError("settlement planning exceeds pending-project bound")
        for row in pending:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            contract = metadata.get("construction")
            if isinstance(contract, Mapping) and isinstance(
                contract.get("footprint"), Sequence
            ):
                occupied.append([tuple(point) for point in contract["footprint"]])
        width = float(blueprint["footprint"]["width"])
        height = float(blueprint["footprint"]["height"])
        local_metadata = self.e._loads(local["metadata_json"] or "{}")
        reserve = local_metadata.get("development_reserve")
        if reserve is not None:
            validated = _validate_development_reserve(
                settlement, reserve, require_vacant=False
            )
            if not math.isclose(width, validated["site_size"][0]) or not math.isclose(
                height, validated["site_size"][1]
            ):
                raise ValueError(
                    "blueprint footprint does not match development reserve sites"
                )
            for site in sorted(validated["sites"], key=lambda item: item["id"]):
                footprint = list(site["footprint"])
                if any(_polygons_overlap(footprint, other) for other in occupied):
                    continue
                return int(site["ward_id"]), [
                    [float(x), float(y)] for x, y in footprint
                ]
            raise ValueError("settlement has no eligible reserved construction site")
        tested = 0
        for ward in sorted(settlement.wards, key=lambda item: int(item.id)):
            polygon = [tuple(point) for point in ward.polygon]
            min_x = math.ceil(min(point[0] for point in polygon))
            max_x = math.floor(max(point[0] for point in polygon) - width)
            min_y = math.ceil(min(point[1] for point in polygon))
            max_y = math.floor(max(point[1] for point in polygon) - height)
            for y in range(min_y, max_y + 1):
                for x in range(min_x, max_x + 1):
                    tested += 1
                    if tested > MAX_SITE_TESTS:
                        raise ValueError("settlement site search bound exhausted")
                    footprint = [
                        (float(x), float(y)),
                        (float(x) + width, float(y)),
                        (float(x) + width, float(y) + height),
                        (float(x), float(y) + height),
                    ]
                    centroid = (float(x) + width / 2.0, float(y) + height / 2.0)
                    if not all(
                        _point_in_or_on_polygon(point, polygon)
                        for point in (*footprint, centroid)
                    ):
                        continue
                    if any(_polygons_overlap(footprint, other) for other in occupied):
                        continue
                    return int(ward.id), [[px, py] for px, py in footprint]
        raise ValueError("settlement has no eligible construction footprint")

    def _surface_tile_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        local_map_id: str,
        footprint: Sequence[Sequence[float]],
    ) -> tuple[str, int, int, int]:
        rows = db.execute(
            """SELECT * FROM spatial_maps
               WHERE campaign_id=? AND scope_type='location' AND scope_id=?
               ORDER BY id""",
            (campaign_id, location_id),
        ).fetchall()
        eligible = []
        for row in rows:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            if metadata == {
                "contract": "settlement-surface.v1",
                "local_map_id": local_map_id,
                "location_id": location_id,
            }:
                eligible.append(row)
        if len(eligible) != 1:
            raise ValueError("settlement requires exactly one prepared physical surface")
        surface = eligible[0]
        width = int(surface["max_x"]) - int(surface["min_x"]) + 1
        height = int(surface["max_y"]) - int(surface["min_y"]) + 1
        if width * height > MAX_SURFACE_TILES:
            raise ValueError("settlement physical surface exceeds search bound")
        occupied = {
            (int(row["x"]), int(row["y"]), int(row["z"]))
            for row in db.execute(
                "SELECT x,y,z FROM spatial_tiles WHERE campaign_id=? AND map_id=?",
                (campaign_id, surface["id"]),
            ).fetchall()
        }
        center_x = sum(float(point[0]) for point in footprint) / len(footprint)
        center_y = sum(float(point[1]) for point in footprint) / len(footprint)
        choices = [
            (x, y, 0)
            for y in range(int(surface["min_y"]), int(surface["max_y"]) + 1)
            for x in range(int(surface["min_x"]), int(surface["max_x"]) + 1)
            if (x, y, 0) not in occupied
        ]
        if not choices:
            raise ValueError("settlement physical surface has no free tile")
        x, y, z = min(
            choices,
            key=lambda point: (
                (point[0] - center_x) ** 2 + (point[1] - center_y) ** 2,
                point[1],
                point[0],
            ),
        )
        return str(surface["id"]), x, y, z

    @staticmethod
    def _requirements(
        scope: Mapping[str, Any], blueprint: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        """Use the same owners and quantities at appraisal and at reservation."""
        municipal = scope["policy"]["municipal_budget"]
        location, faction = scope["location_id"], scope["faction_id"]
        return [
            {
                "kind": "currency", **blueprint["currency"],
                "actor_kind": "location" if municipal else "faction",
                "actor_id": location if municipal else faction,
            },
            {
                "kind": "inventory", "key": blueprint["material"]["item_id"],
                "amount": blueprint["material"]["amount"],
                "actor_kind": "location", "actor_id": location,
            },
            {
                "kind": "labor", "key": blueprint["labor"]["occupation"],
                "amount": blueprint["labor"]["amount"],
                "actor_kind": "faction", "actor_id": faction, "location_id": location,
            },
        ]

    @staticmethod
    def _decision_ids(campaign_id: str, decision_key: str) -> tuple[str, str, str]:
        if not isinstance(decision_key, str) or not decision_key.strip():
            raise ValueError("decision_key is required")
        if len(decision_key.encode("utf-8")) > 1000:
            raise ValueError("decision_key exceeds bounded length")
        digest = hashlib.sha256(
            f"{PLANNING_VERSION}\0{campaign_id}\0{decision_key}".encode("utf-8")
        ).hexdigest()
        return f"civproj:{digest[:24]}", f"civsvc:{digest[:24]}", digest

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
            "settlement candidate",
        )
        project_id, service_id, decision_digest = self._decision_ids(
            campaign_id, decision_key
        )
        existing = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if existing:
            metadata = self.e._loads(existing["metadata_json"] or "{}")
            planning = metadata.get("settlement_planning")
            if not isinstance(planning, Mapping) or planning != {
                "version": PLANNING_VERSION,
                "decision_digest": decision_digest,
                "scope_id": parsed["id"],
                "candidate_id": str(supplied.get("id") or ""),
                "arguments": dict(supplied.get("arguments") or {}),
            }:
                raise ValueError("decision_key conflicts with existing project")
            return {
                "status": "replayed",
                "project_status": str(existing["status"]),
                "project_id": project_id,
                "service_id": service_id,
                "replayed": True,
            }
        proposals = self.propose_db(db, campaign_id, parsed, when)
        matches = [item for item in proposals if item["id"] == supplied.get("id")]
        if len(matches) != 1 or supplied != matches[0]:
            raise ValueError("settlement candidate is stale or not eligible")
        if not self._controller_db(db, campaign_id, parsed):
            raise ValueError("settlement controller changed")
        arguments = matches[0]["arguments"]
        blueprint = next(
            item
            for item in parsed["policy"]["blueprints"]
            if item["id"] == arguments["blueprint_id"]
        )
        if not db.execute(
            "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, blueprint["material"]["item_id"]),
        ).fetchone():
            raise ValueError("blueprint material item does not exist")
        local = self._development_map_db(
            db,
            campaign_id,
            parsed["location_id"],
            allow_canonical=parsed["policy"]["canonical_local_development"],
        )
        ward_id, footprint = self._footprint_db(
            db, campaign_id, local, blueprint
        )
        surface_id, x, y, z = self._surface_tile_db(
            db,
            campaign_id,
            parsed["location_id"],
            str(local["map_id"]),
            footprint,
        )
        municipal = parsed["policy"]["municipal_budget"]
        requirements = self._requirements(parsed, blueprint)
        construction = {
            "enterable": blueprint["enterable"],
            "map_id": str(local["map_id"]),
            "ward_id": ward_id,
            "footprint": footprint,
            "physical": {
                "map_id": surface_id,
                "x": x,
                "y": y,
                "z": z,
                "terrain": blueprint["physical"]["terrain"],
                "terrain_hp": blueprint["physical"]["terrain_hp"],
                "material_id": blueprint["material"]["structural_material"],
            },
            "service": {
                "id": service_id,
                "kind": blueprint["service_kind"],
                "name": blueprint["name"],
                "capacity": blueprint["capacity"],
            },
        }
        if blueprint["enterable"]:
            construction["interior"] = {}
        project = ConstructionKernel(self.e).create_autonomous_project_db(
            db,
            campaign_id,
            project_id,
            owner_faction_id=parsed["faction_id"],
            location_id=parsed["location_id"],
            name=f"Build {blueprint['name']}",
            work_required=blueprint["work_required"],
            requirements=requirements,
            construction=construction,
            municipal_budget=municipal,
            material_item_id=blueprint["material"]["item_id"],
            structural_material=blueprint["material"]["structural_material"],
            revision=int(revision),
            when=when,
        )
        metadata = dict(project["metadata"])
        metadata["settlement_planning"] = {
            "version": PLANNING_VERSION,
            "decision_digest": decision_digest,
            "scope_id": parsed["id"],
            "candidate_id": matches[0]["id"],
            "arguments": matches[0]["arguments"],
        }
        db.execute(
            "UPDATE politics_projects SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(metadata), self.e._now(), campaign_id, project_id),
        )
        PoliticsKernel(self.e).start_project_db(
            db,
            campaign_id,
            project_id,
            revision=int(revision),
            when=when,
        )
        if emit:
            emit(
                "settlement_project_started",
                f"Settlement project started: {blueprint['name']}",
                {
                    "project_id": project_id,
                    "location_id": parsed["location_id"],
                    "service_kind": blueprint["service_kind"],
                    "capacity": blueprint["capacity"],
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
            "service_id": service_id,
            "replayed": False,
        }
