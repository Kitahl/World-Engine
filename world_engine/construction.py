from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from .politics import PoliticsKernel
from .spatial import _mapwright, _validate_development_reserve, semantic_digest

CONSTRUCTION_VERSION = "WECONSTRUCT-1.0"
CONSTRUCTION_PROJECT_KIND = "construction.v1"
CONSTRUCTION_INTERIOR_VERSION = "WECONSTRUCT-INTERIOR-1.0"
LEGACY_ENTERABLE_SERVICE_KINDS = frozenset(
    {"guard", "healer", "lodging", "food_market", "housing"}
)
MAX_FOOTPRINT_VERTICES = 64
MAX_LOCAL_MAP_LOTS = 4096
MAX_PENDING_CONSTRUCTION_PROJECTS = 4096
_EPSILON = 1e-9
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


def _row_dict(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    return dict(row)


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _identifier(value: Any, field: str) -> str:
    result = str(value or "").strip()
    if not _ID_RE.fullmatch(result):
        raise ValueError(f"{field} must be a 1-100 character canonical identifier")
    return result


def _finite(value: Any, field: str, *, positive: bool = False) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result) or (positive and result <= 0):
        qualifier = "positive and finite" if positive else "finite"
        raise ValueError(f"{field} must be {qualifier}")
    return result


def _integer(value: Any, field: str) -> int:
    result = _finite(value, field)
    if result != int(result):
        raise ValueError(f"{field} must be an integer")
    return int(result)


def _point_on_segment(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> bool:
    px, py = point
    ax, ay = start
    bx, by = end
    cross = (px - ax) * (by - ay) - (py - ay) * (bx - ax)
    if abs(cross) > _EPSILON:
        return False
    return (
        min(ax, bx) - _EPSILON <= px <= max(ax, bx) + _EPSILON
        and min(ay, by) - _EPSILON <= py <= max(ay, by) + _EPSILON
    )


def _point_in_or_on_polygon(
    point: tuple[float, float], polygon: Sequence[tuple[float, float]]
) -> bool:
    from mapwright._geometry import point_in_polygon

    return point_in_polygon(point, list(polygon)) or any(
        _point_on_segment(point, polygon[index], polygon[(index + 1) % len(polygon)])
        for index in range(len(polygon))
    )


def _orientation(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    ab_c = _orientation(a, b, c)
    ab_d = _orientation(a, b, d)
    cd_a = _orientation(c, d, a)
    cd_b = _orientation(c, d, b)
    if (
        (ab_c > _EPSILON and ab_d < -_EPSILON) or (ab_c < -_EPSILON and ab_d > _EPSILON)
    ) and (
        (cd_a > _EPSILON and cd_b < -_EPSILON) or (cd_a < -_EPSILON and cd_b > _EPSILON)
    ):
        return True
    return (
        (abs(ab_c) <= _EPSILON and _point_on_segment(c, a, b))
        or (abs(ab_d) <= _EPSILON and _point_on_segment(d, a, b))
        or (abs(cd_a) <= _EPSILON and _point_on_segment(a, c, d))
        or (abs(cd_b) <= _EPSILON and _point_on_segment(b, c, d))
    )


def _polygons_overlap(
    first: Sequence[tuple[float, float]], second: Sequence[tuple[float, float]]
) -> bool:
    for i, a in enumerate(first):
        b = first[(i + 1) % len(first)]
        for j, c in enumerate(second):
            d = second[(j + 1) % len(second)]
            if _segments_intersect(a, b, c, d):
                return True
    return _point_in_or_on_polygon(first[0], second) or _point_in_or_on_polygon(
        second[0], first
    )


class ConstructionKernel:
    """Atomic construction adapter over Politics, WESPACE, and physical systems.

    Politics remains the sole project and resource ledger. This adapter validates
    the reserved construction contract and supplies progress/completion/destruction
    callbacks for the engine-owned integration seams.
    """

    def __init__(self, engine: Any):
        self.e = engine

    def _normalise_interior_contract(
        self,
        raw: Any,
        *,
        project_id: str,
        parent_location_id: str,
        service_name: str,
    ) -> dict[str, Any] | None:
        """Normalize a canonical constructed interior.

        An interior is a child ``locations`` asset, not a new map or inventory
        owner type. Public construction APIs never choose its identity. A
        trusted contract may add display text or storage, while an empty
        contract produces a safe default. ``None`` means the physical work is
        open infrastructure (for example a road, field, wall, or well) and has
        no enclosed child location.
        """
        if raw is None:
            return None
        if not isinstance(raw, Mapping):
            raise TypeError("construction.interior must be an object")
        allowed = {"version", "location_id", "name", "description", "storage"}
        unexpected = set(raw) - allowed
        if unexpected:
            raise ValueError("construction.interior has unknown fields")
        if "version" in raw and raw.get("version") != CONSTRUCTION_INTERIOR_VERSION:
            raise ValueError("construction.interior version is invalid")
        derived_id = "constructed-interior:" + semantic_digest(
            {"version": CONSTRUCTION_INTERIOR_VERSION, "project_id": project_id}
        )
        supplied_id = raw.get("location_id")
        location_id = (
            _identifier(supplied_id, "construction.interior.location_id")
            if supplied_id is not None
            else derived_id
        )
        if location_id == parent_location_id:
            raise ValueError("construction interior must be distinct from its parent location")
        name_raw = raw.get("name")
        if name_raw is None:
            name = f"{service_name} interior".strip()[:200]
        elif not isinstance(name_raw, str) or not name_raw.strip() or len(name_raw) > 200:
            raise ValueError("construction.interior.name must be a non-empty string up to 200 characters")
        else:
            name = name_raw.strip()
        description_raw = raw.get("description", "")
        if not isinstance(description_raw, str) or len(description_raw) > 5000:
            raise ValueError("construction.interior.description must be a string up to 5000 characters")
        storage_raw = raw.get("storage")
        storage: dict[str, str] | None = None
        if storage_raw is not None:
            if not isinstance(storage_raw, Mapping) or set(storage_raw) != {
                "kind",
                "label",
            }:
                raise ValueError("construction.interior.storage must contain exact kind and label fields")
            kind = str(storage_raw.get("kind") or "").lower()
            label = storage_raw.get("label")
            if kind not in {"container", "home", "cache", "warehouse"}:
                raise ValueError("construction.interior.storage.kind is invalid")
            if not isinstance(label, str) or not label.strip() or len(label) > 120:
                raise ValueError("construction.interior.storage.label is invalid")
            storage = {"kind": kind, "label": label.strip()}
        return {
            "version": CONSTRUCTION_INTERIOR_VERSION,
            "location_id": location_id,
            "name": name,
            "description": description_raw.strip(),
            "storage": storage,
        }

    def ensure_registered_service_interior_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        service_id: str,
        *,
        revision: int,
        when: datetime,
    ) -> dict[str, Any] | None:
        """Materialize the interior declared by a registered service building.

        Generated lodging and trusted service authoring predate construction
        receipts. They still use the same location/link/access primitive; the
        deterministic service binding is a small sidecar receipt rather than a
        second spatial model. Services without an explicit ``building`` marker
        remain aggregate services and are not given invented rooms.
        """

        service_id = str(service_id or "").strip()
        if not service_id:
            raise ValueError("service_id is required")
        row = db.execute(
            """SELECT location_id,name,state_json FROM town_services
               WHERE campaign_id=? AND id=?""",
            (campaign_id, service_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown town service: {service_id}")
        state = self.e._loads(row["state_json"] or "{}")
        if not isinstance(state, Mapping):
            raise TypeError("town service state must be an object")
        building = state.get("building")
        if not isinstance(building, Mapping) or state.get("active") is False:
            return None
        access = str(building.get("access") or "public").strip().lower()
        controller_character_id: str | None = None
        if access in {"public", "visible"}:
            pass
        elif access in {"private", "private_owner"}:
            owner_kind = str(building.get("owner_kind") or "").strip().lower()
            owner_id = str(building.get("owner_id") or "").strip()
            if owner_kind != "character" or not owner_id:
                raise ValueError(
                    "private registered service building requires a character owner"
                )
            if db.execute(
                "SELECT 1 FROM characters WHERE campaign_id=? AND id=?",
                (campaign_id, owner_id),
            ).fetchone() is None:
                raise ValueError("private registered service building owner is unavailable")
            controller_character_id = owner_id
        else:
            raise ValueError("registered service building access is invalid")
        project_id = "registered-service:" + semantic_digest(
            {
                "version": CONSTRUCTION_INTERIOR_VERSION,
                "campaign_id": campaign_id,
                "service_id": service_id,
            }
        )[:40]
        receipt_id = semantic_digest(
            {
                "version": CONSTRUCTION_INTERIOR_VERSION,
                "binding": "registered_service",
                "campaign_id": campaign_id,
                "service_id": service_id,
                "parent_location_id": str(row["location_id"]),
            }
        )
        interior = self._normalise_interior_contract(
            {},
            project_id=project_id,
            parent_location_id=str(row["location_id"]),
            service_name=str(row["name"]),
        )
        assert interior is not None
        declared_id = building.get("interior_location_id")
        if declared_id is not None and str(declared_id) != interior["location_id"]:
            raise ValueError("registered service interior binding conflicts")
        existing = db.execute(
            """SELECT name,description FROM locations
               WHERE campaign_id=? AND id=?""",
            (campaign_id, interior["location_id"]),
        ).fetchone()
        if existing is not None:
            # A service rename must not rewrite an already established place.
            interior = {
                **interior,
                "name": str(existing["name"]),
                "description": str(existing["description"] or ""),
            }
        receipt = self._materialize_interior_db(
            db,
            campaign_id,
            {"id": project_id, "location_id": str(row["location_id"])},
            interior,
            receipt_id=receipt_id,
            revision=int(revision),
            when=_utc(when),
            controller_character_id=controller_character_id,
        )
        assert receipt is not None
        updated_state = dict(state)
        updated_state["building"] = {
            **dict(building),
            "interior_location_id": receipt["location_id"],
            "interior_receipt_id": receipt_id,
        }
        db.execute(
            """UPDATE town_services SET state_json=?,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (self.e._dumps(updated_state), self.e._now(), campaign_id, service_id),
        )
        return receipt

    def decommission_registered_service_interior_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        service_id: str,
        *,
        revision: int,
        when: datetime,
    ) -> bool:
        """Close a registered-service interior without deleting history.

        The canonical location remains as an inactive historical place. Its
        graph links are removed and any occupants are evacuated to the parent.
        Re-enabling the same service can reactivate this stable location.
        """

        row = db.execute(
            """SELECT location_id,state_json FROM town_services
               WHERE campaign_id=? AND id=?""",
            (campaign_id, service_id),
        ).fetchone()
        if row is None:
            return False
        state = self.e._loads(row["state_json"] or "{}")
        building = state.get("building") if isinstance(state, Mapping) else None
        if not isinstance(building, Mapping):
            return False
        location_id = building.get("interior_location_id")
        receipt_id = building.get("interior_receipt_id")
        if not location_id or not receipt_id:
            return False
        project_id = "registered-service:" + semantic_digest(
            {
                "version": CONSTRUCTION_INTERIOR_VERSION,
                "campaign_id": campaign_id,
                "service_id": service_id,
            }
        )[:40]
        self._decommission_interior_db(
            db,
            campaign_id,
            {
                "location_id": str(location_id),
                "parent_location_id": str(row["location_id"]),
                "storage": None,
            },
            receipt_id=str(receipt_id),
            project_id=project_id,
            revision=revision,
            when=_utc(when),
            status="inactive",
            evacuation_reason="Service closed; occupant evacuated.",
        )
        return True

    def backfill_structure_interiors_db(
        self,
        db: sqlite3.Connection,
    ) -> dict[str, int]:
        """Idempotently add interiors to eligible structures from older saves.

        Historical construction receipt identity is immutable, so legacy
        interiors are bound in service state instead of rewriting the hashed
        receipt. Destruction reads this sidecar as a fallback.
        """

        counters = {
            "pending_construction": 0,
            "construction": 0,
            "registered_service": 0,
            "skipped": 0,
        }
        campaigns = db.execute(
            "SELECT id,revision,world_time FROM campaigns ORDER BY id"
        ).fetchall()
        for campaign in campaigns:
            campaign_id = str(campaign["id"])
            services = db.execute(
                """SELECT id,location_id,kind,name,state_json FROM town_services
                   WHERE campaign_id=? ORDER BY id""",
                (campaign_id,),
            ).fetchall()
            owned_by_project: dict[str, list[tuple[str, str, dict[str, Any]]]] = {}
            for owner in db.execute(
                """SELECT asset_kind,asset_id,metadata_json FROM ownership
                   WHERE campaign_id=? AND asset_kind IN
                     ('player_structure','housing_property')""",
                (campaign_id,),
            ).fetchall():
                try:
                    metadata = self.e._loads(owner["metadata_json"] or "{}")
                except (TypeError, ValueError):
                    counters["skipped"] += 1
                    continue
                project_id = (
                    str(metadata.get("project_id") or "")
                    if isinstance(metadata, Mapping)
                    else ""
                )
                if project_id:
                    owned_by_project.setdefault(project_id, []).append(
                        (str(owner["asset_kind"]), str(owner["asset_id"]), dict(metadata))
                    )
            candidates: list[tuple[sqlite3.Row, dict[str, Any], str]] = []
            for service in services:
                try:
                    state = self.e._loads(service["state_json"] or "{}")
                except (TypeError, ValueError):
                    counters["skipped"] += 1
                    continue
                if not isinstance(state, dict) or state.get("active") is False:
                    continue
                construction = state.get("construction")
                if isinstance(construction, Mapping) and not construction.get(
                    "interior_location_id"
                ) and (
                    str(service["kind"]).lower() in LEGACY_ENTERABLE_SERVICE_KINDS
                    or str(construction.get("project_id") or "") in owned_by_project
                ):
                    candidates.append((service, state, "construction"))
                elif isinstance(state.get("building"), Mapping) and not state[
                    "building"
                ].get("interior_location_id"):
                    candidates.append((service, state, "registered_service"))
            if not candidates:
                continue
            # Reserve the value locally and commit it only if at least one
            # candidate succeeds. Malformed legacy rows are quarantined by a
            # savepoint and must not advance the campaign on every reopen.
            revision = int(campaign["revision"]) + 1
            when = _utc(str(campaign["world_time"]))
            changed = 0
            skipped = 0
            for service, state, kind in candidates:
                db.execute("SAVEPOINT structure_interior_backfill")
                try:
                    if kind == "registered_service":
                        result = self.ensure_registered_service_interior_db(
                            db,
                            campaign_id,
                            str(service["id"]),
                            revision=revision,
                            when=when,
                        )
                        if result is None:
                            raise ValueError("registered service is not interior-eligible")
                    else:
                        binding = dict(state["construction"])
                        project_id = _identifier(
                            binding.get("project_id"), "construction project_id"
                        )
                        receipt_id = _identifier(
                            binding.get("receipt_id"), "construction receipt_id"
                        )
                        project = db.execute(
                            """SELECT id,location_id,status,metadata_json
                               FROM politics_projects WHERE campaign_id=? AND id=?""",
                            (campaign_id, project_id),
                        ).fetchone()
                        if project is None or str(project["status"]) != "completed":
                            raise ValueError("legacy construction interior project is unavailable")
                        project_metadata = self.e._loads(project["metadata_json"] or "{}")
                        contract = (
                            project_metadata.get("construction")
                            if isinstance(project_metadata, Mapping)
                            else None
                        )
                        if isinstance(contract, Mapping) and contract.get("enterable") is False:
                            # Explicitly open-air structures are not legacy
                            # omissions, even when they provide guard/housing services.
                            db.execute("RELEASE structure_interior_backfill")
                            continue
                        receipt = (
                            contract.get("receipt")
                            if isinstance(contract, Mapping)
                            else None
                        )
                        if (
                            not isinstance(receipt, Mapping)
                            or str(receipt.get("id") or "") != receipt_id
                            or bool(receipt.get("destroyed"))
                        ):
                            raise ValueError("legacy construction receipt is unavailable")
                        interior = self._normalise_interior_contract(
                            {},
                            project_id=project_id,
                            parent_location_id=str(project["location_id"]),
                            service_name=str(service["name"]),
                        )
                        assert interior is not None
                        controller = (
                            str(state.get("owner_id"))
                            if state.get("owner_kind") == "character"
                            and state.get("owner_id")
                            else None
                        )
                        interior_receipt = self._materialize_interior_db(
                            db,
                            campaign_id,
                            project,
                            interior,
                            receipt_id=receipt_id,
                            revision=revision,
                            when=when,
                            controller_character_id=controller,
                        )
                        assert interior_receipt is not None
                        binding["interior_location_id"] = interior_receipt["location_id"]
                        binding["legacy_interior"] = interior_receipt
                        state["construction"] = binding
                        db.execute(
                            """UPDATE town_services SET state_json=?,updated_at=?
                               WHERE campaign_id=? AND id=?""",
                            (
                                self.e._dumps(state),
                                self.e._now(),
                                campaign_id,
                                service["id"],
                            ),
                        )
                        for asset_kind, asset_id, metadata in owned_by_project.get(
                            project_id, []
                        ):
                            if metadata.get("interior_location_id"):
                                continue
                            metadata["interior_location_id"] = interior_receipt[
                                "location_id"
                            ]
                            db.execute(
                                """UPDATE ownership SET metadata_json=?,updated_at=?
                                   WHERE campaign_id=? AND asset_kind=? AND asset_id=?""",
                                (
                                    self.e._dumps(metadata),
                                    self.e._now(),
                                    campaign_id,
                                    asset_kind,
                                    asset_id,
                                ),
                            )
                except (KeyError, TypeError, ValueError, sqlite3.IntegrityError):
                    db.execute("ROLLBACK TO structure_interior_backfill")
                    db.execute("RELEASE structure_interior_backfill")
                    counters["skipped"] += 1
                    skipped += 1
                    continue
                db.execute("RELEASE structure_interior_backfill")
                counters[kind] += 1
                changed += 1
            if changed:
                committed_revision = self.e._next_revision(db, campaign_id)
                if int(committed_revision) != revision:
                    raise RuntimeError("structure interior migration revision drift")
                self.e._insert_event(
                    db,
                    campaign_id,
                    revision,
                    "structure_interiors_backfilled",
                    "Eligible legacy structures received canonical interiors.",
                    payload={"count": changed, "skipped": skipped},
                    world_time_override=when.isoformat(),
                )
        return counters

    def _interior_link_metadata(
        self,
        *,
        receipt_id: str,
        project_id: str,
        parent_location_id: str,
        interior_location_id: str,
    ) -> dict[str, Any]:
        return {
            "construction_interior": {
                "version": CONSTRUCTION_INTERIOR_VERSION,
                "receipt_id": receipt_id,
                "project_id": project_id,
                "parent_location_id": parent_location_id,
                "interior_location_id": interior_location_id,
            }
        }

    def _ensure_interior_link_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        *,
        receipt_id: str,
        project_id: str,
        parent_location_id: str,
        interior_location_id: str,
        revision: int,
        when: datetime,
        controller_character_id: str | None,
    ) -> None:
        metadata = self._interior_link_metadata(
            receipt_id=receipt_id,
            project_id=project_id,
            parent_location_id=parent_location_id,
            interior_location_id=interior_location_id,
        )
        rows = db.execute(
            """SELECT from_id,to_id,travel_hours,road_quality,metadata_json
               FROM location_links WHERE campaign_id=?
                 AND ((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))""",
            (
                campaign_id,
                parent_location_id,
                interior_location_id,
                interior_location_id,
                parent_location_id,
            ),
        ).fetchall()
        if rows:
            if len(rows) != 2:
                raise ValueError("constructed interior link binding is incomplete")
            required_pairs = {
                (parent_location_id, interior_location_id),
                (interior_location_id, parent_location_id),
            }
            observed_pairs = {(str(row["from_id"]), str(row["to_id"])) for row in rows}
            if observed_pairs != required_pairs or any(
                float(row["travel_hours"]) != 0.0
                or str(row["road_quality"]) != "interior"
                or self.e._loads(row["metadata_json"] or "{}") != metadata
                for row in rows
            ):
                raise ValueError("constructed interior link binding conflicts")
            return
        self.e._save_location_link_db(
            db,
            campaign_id,
            parent_location_id,
            interior_location_id,
            0.0,
            road_quality="interior",
            bidirectional=True,
            metadata=metadata,
            revision=revision,
            when=when,
            event_sensitivity="PRIVATE",
            event_scope_type=("ENTITY" if controller_character_id else "GM"),
            event_principal_kind=("character" if controller_character_id else None),
            event_principal_id=controller_character_id,
        )

    def _materialize_interior_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: Mapping[str, Any],
        interior: Mapping[str, Any] | None,
        *,
        receipt_id: str,
        revision: int,
        when: datetime,
        controller_character_id: str | None,
    ) -> dict[str, Any] | None:
        if interior is None:
            return None
        parent_location_id = str(project["location_id"])
        location_id = _identifier(interior.get("location_id"), "construction interior location")
        parent = db.execute(
            "SELECT name,region FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, parent_location_id),
        ).fetchone()
        if parent is None:
            raise ValueError("construction parent location is unavailable")
        interior_state: dict[str, Any] = {
                "version": CONSTRUCTION_INTERIOR_VERSION,
                "receipt_id": receipt_id,
                "project_id": str(project["id"]),
                "parent_location_id": parent_location_id,
                "status": "active",
                "active": True,
        }
        if controller_character_id:
            interior_state.update(
                {"owner_kind": "character", "owner_id": controller_character_id}
            )
        state = {"constructed_interior": interior_state}
        existing = db.execute(
            """SELECT name,region,description,state_json FROM locations
               WHERE campaign_id=? AND id=?""",
            (campaign_id, location_id),
        ).fetchone()
        existing_state = (
            self.e._loads(existing["state_json"] or "{}")
            if existing is not None
            else None
        )
        existing_binding = (
            existing_state.get("constructed_interior")
            if isinstance(existing_state, Mapping)
            else None
        )
        can_reactivate_registered = (
            isinstance(existing_binding, Mapping)
            and str(project["id"]).startswith("registered-service:")
            and str(existing_binding.get("project_id") or "") == str(project["id"])
            and existing_binding.get("active") is False
        )
        if can_reactivate_registered:
            db.execute(
                """UPDATE locations SET name=?,region=?,description=?,state_json=?,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (
                    str(interior["name"]),
                    str(parent["region"] or ""),
                    str(interior.get("description") or ""),
                    self.e._dumps(state),
                    self.e._now(),
                    campaign_id,
                    location_id,
                ),
            )
        else:
            self.e.create_location_db(
                db,
                campaign_id,
                location_id,
                str(interior["name"]),
                description=str(interior.get("description") or ""),
                region=str(parent["region"] or ""),
                state=state,
                revision=revision,
                when=when,
            )
        self._ensure_interior_link_db(
            db,
            campaign_id,
            receipt_id=receipt_id,
            project_id=str(project["id"]),
            parent_location_id=parent_location_id,
            interior_location_id=location_id,
            revision=revision,
            when=when,
            controller_character_id=controller_character_id,
        )
        storage = interior.get("storage")
        storage_receipt: dict[str, Any] | None = None
        if storage is not None:
            if not controller_character_id:
                raise ValueError("constructed storage requires a character-owned construction project")
            from .player_possessions import PlayerPossessionKernel

            storage_id = location_id
            PlayerPossessionKernel(self.e).save_storage_db(
                db,
                campaign_id,
                storage_id,
                location_id=location_id,
                kind=str(storage["kind"]),
                label=str(storage["label"]),
                visibility="private",
                controller_character_id=controller_character_id,
                state={
                    "active": True,
                    "construction_interior": {
                        "receipt_id": receipt_id,
                        "project_id": str(project["id"]),
                    },
                },
            )
            storage_receipt = {
                "id": storage_id,
                "kind": str(storage["kind"]),
                "label": str(storage["label"]),
            }
        return {
            "version": CONSTRUCTION_INTERIOR_VERSION,
            "location_id": location_id,
            "parent_location_id": parent_location_id,
            "storage": storage_receipt,
        }

    def _decommission_interior_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        interior: Mapping[str, Any] | None,
        *,
        receipt_id: str,
        project_id: str,
        revision: int,
        when: datetime,
        status: str = "destroyed",
        evacuation_reason: str = "Constructed interior destroyed; occupant evacuated.",
    ) -> None:
        if interior is None:
            return
        location_id = _identifier(interior.get("location_id"), "construction interior location")
        parent_location_id = _identifier(
            interior.get("parent_location_id"), "construction interior parent location"
        )
        row = db.execute(
            "SELECT state_json FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone()
        if row is None:
            raise ValueError("destroyed construction interior is missing")
        state = self.e._loads(row["state_json"] or "{}")
        binding = state.get("constructed_interior") if isinstance(state, Mapping) else None
        if not isinstance(binding, Mapping) or (
            str(binding.get("receipt_id") or "") != receipt_id
            or str(binding.get("project_id") or "") != project_id
            or str(binding.get("parent_location_id") or "") != parent_location_id
        ):
            raise ValueError("destroyed construction interior binding mismatch")
        if binding.get("active") is not False:
            state = dict(state)
            state["constructed_interior"] = {
                **dict(binding),
                "status": status,
                "active": False,
                f"{status}_revision": int(revision),
                f"{status}_world_time": _utc(when).isoformat(),
            }
            db.execute(
                "UPDATE locations SET state_json=?,updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._dumps(state), self.e._now(), campaign_id, location_id),
            )
        expected_metadata = self._interior_link_metadata(
            receipt_id=receipt_id,
            project_id=project_id,
            parent_location_id=parent_location_id,
            interior_location_id=location_id,
        )
        rows = db.execute(
            """SELECT from_id,to_id,metadata_json FROM location_links WHERE campaign_id=?
               AND ((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))""",
            (
                campaign_id,
                parent_location_id,
                location_id,
                location_id,
                parent_location_id,
            ),
        ).fetchall()
        for link in rows:
            if self.e._loads(link["metadata_json"] or "{}") != expected_metadata:
                raise ValueError("destroyed construction interior link binding mismatch")
        if rows:
            db.execute(
                """DELETE FROM location_links WHERE campaign_id=?
                   AND ((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))""",
                (
                    campaign_id,
                    parent_location_id,
                    location_id,
                    location_id,
                    parent_location_id,
                ),
            )
        storage = interior.get("storage")
        if storage is not None:
            from .player_possessions import PlayerPossessionKernel

            storage_id = _identifier(storage.get("id"), "construction interior storage")
            storage_row = db.execute(
                "SELECT kind,label,visibility,controller_character_id,terms_json,state_json"
                " FROM player_possession_storages WHERE campaign_id=? AND id=?",
                (campaign_id, storage_id),
            ).fetchone()
            if storage_row is None:
                raise ValueError("destroyed construction interior storage is missing")
            storage_state = self.e._loads(storage_row["state_json"] or "{}")
            PlayerPossessionKernel(self.e).save_storage_db(
                db,
                campaign_id,
                storage_id,
                location_id=location_id,
                kind=str(storage_row["kind"]),
                label=str(storage_row["label"]),
                visibility=str(storage_row["visibility"]),
                controller_character_id=storage_row["controller_character_id"],
                terms=self.e._loads(storage_row["terms_json"] or "{}"),
                state={
                    **(dict(storage_state) if isinstance(storage_state, Mapping) else {}),
                    "active": False,
                    "destroyed_revision": int(revision),
                    "destroyed_world_time": _utc(when).isoformat(),
                },
            )
        for kind, table in (("character", "characters"), ("npc", "npcs")):
            occupants = db.execute(
                f"SELECT id FROM {table} WHERE campaign_id=? AND location=? ORDER BY id",
                (campaign_id, location_id),
            ).fetchall()
            for occupant in occupants:
                self.e._move_actor_db(
                    db,
                    campaign_id,
                    kind,
                    str(occupant["id"]),
                    parent_location_id,
                    reason=evacuation_reason,
                    revision=revision,
                    world_time=_utc(when).isoformat(),
                )

    def _sync_population_capacity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: Mapping[str, Any],
        contract: Mapping[str, Any],
        *,
        active: bool,
        revision: int,
        when: datetime,
    ) -> dict[str, Any] | None:
        service = contract.get("service")
        receipt = contract.get("receipt")
        if not isinstance(service, Mapping) or str(
            service.get("kind") or ""
        ).lower() not in {"housing", "water"}:
            return None
        if not isinstance(receipt, Mapping):
            raise ValueError("capacity construction is missing its receipt")
        from .population import PopulationKernel

        return PopulationKernel(self.e).apply_construction_capacity_db(
            db,
            campaign_id,
            str(project["location_id"]),
            project_id=str(project["id"]),
            receipt_id=str(receipt["id"]),
            service_id=str(service["id"]),
            service_kind=str(service["kind"]),
            capacity=float(service["capacity"]),
            owner_faction_id=str(project["owner_faction_id"]),
            active=active,
            revision=int(revision),
            when=_utc(when),
        )

    def _contract_from_project(
        self, project: sqlite3.Row | Mapping[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        data = _row_dict(project)
        raw_metadata = data.get("metadata_json", data.get("metadata", {}))
        metadata = (
            self.e._loads(raw_metadata or "{}")
            if isinstance(raw_metadata, str)
            else dict(raw_metadata or {})
        )
        contract = metadata.get("construction")
        if not isinstance(contract, Mapping):
            raise TypeError("construction project is missing its construction contract")
        return metadata, dict(contract)

    @staticmethod
    def _normalise_footprint(value: Any) -> list[tuple[float, float]]:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise TypeError("construction footprint must be a sequence")
        if not 3 <= len(value) <= MAX_FOOTPRINT_VERTICES:
            raise ValueError(
                f"construction footprint must have 3-{MAX_FOOTPRINT_VERTICES} vertices"
            )
        points: list[tuple[float, float]] = []
        for index, raw in enumerate(value):
            if (
                not isinstance(raw, Sequence)
                or isinstance(raw, (str, bytes))
                or len(raw) != 2
            ):
                raise ValueError(f"construction footprint[{index}] must be [x,y]")
            points.append(
                (
                    _finite(raw[0], f"construction footprint[{index}].x"),
                    _finite(raw[1], f"construction footprint[{index}].y"),
                )
            )
        if len(set(points)) != len(points):
            raise ValueError("construction footprint contains duplicate vertices")
        from mapwright._geometry import polygon_area

        if polygon_area(points) <= _EPSILON:
            raise ValueError("construction footprint has no area")
        signs = []
        for index in range(len(points)):
            cross = _orientation(
                points[index],
                points[(index + 1) % len(points)],
                points[(index + 2) % len(points)],
            )
            if abs(cross) <= _EPSILON:
                raise ValueError("construction footprint must be strictly convex")
            signs.append(cross > 0)
        if any(sign != signs[0] for sign in signs[1:]):
            raise ValueError("construction footprint must be convex")
        return points

    def _normalise_contract_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        contract: Mapping[str, Any],
        *,
        project_id: str,
        check_pending: bool,
    ) -> tuple[dict[str, Any], Any, sqlite3.Row, dict[str, Any]]:
        if str(contract.get("version") or "") != CONSTRUCTION_VERSION:
            raise ValueError(f"construction contract must be {CONSTRUCTION_VERSION}")
        map_id = _identifier(contract.get("map_id"), "construction.map_id")
        ward_id = _integer(contract.get("ward_id"), "construction.ward_id")
        footprint = self._normalise_footprint(contract.get("footprint"))
        local_row = db.execute(
            """SELECT * FROM spatial_local_maps
               WHERE campaign_id=? AND map_id=? AND location_id=?""",
            (campaign_id, map_id, location_id),
        ).fetchone()
        if not local_row:
            raise KeyError(f"unknown local construction map: {map_id}")
        mw, _ = _mapwright()
        settlement = mw.Settlement.from_dict(json.loads(local_row["settlement_json"]))
        local_metadata = dict(json.loads(local_row["metadata_json"]))
        if len(settlement.lots) > MAX_LOCAL_MAP_LOTS:
            raise ValueError(
                f"local map exceeds construction lot bound ({MAX_LOCAL_MAP_LOTS})"
            )
        if any(
            x < -_EPSILON
            or y < -_EPSILON
            or x > float(local_row["width_units"]) + _EPSILON
            or y > float(local_row["height_units"]) + _EPSILON
            for x, y in footprint
        ):
            raise ValueError("construction footprint is outside local map bounds")
        wards = [ward for ward in settlement.wards if int(ward.id) == ward_id]
        if len(wards) != 1:
            raise ValueError("construction ward_id is not present exactly once")
        from mapwright._geometry import polygon_centroid

        ward_polygon = list(wards[0].polygon)
        reserve_match = False
        reserve = local_metadata.get("development_reserve")
        if reserve is not None:
            atlas = db.execute(
                """SELECT mode,provenance_json FROM spatial_atlases
                   WHERE campaign_id=? AND atlas_id=?""",
                (campaign_id, local_row["atlas_id"]),
            ).fetchone()
            if not atlas or str(atlas["mode"]) != "original":
                raise ValueError("development reserve requires an original atlas")
            provenance = self.e._loads(atlas["provenance_json"] or "{}")
            settings = (
                provenance.get("settings")
                if isinstance(provenance, Mapping)
                else None
            )
            if (
                not isinstance(settings, Mapping)
                or settings.get("reserve_development") is not True
            ):
                raise ValueError(
                    "development reserve requires explicit original-atlas opt-in"
                )
            validated_reserve = _validate_development_reserve(
                settlement, reserve, require_vacant=False
            )
            reserve_match = any(
                site["ward_id"] == ward_id and site["footprint"] == footprint
                for site in validated_reserve["sites"]
            )
        if not reserve_match:
            if not all(
                _point_in_or_on_polygon(point, ward_polygon) for point in footprint
            ):
                raise ValueError("construction footprint is outside its ward")
            if not _point_in_or_on_polygon(polygon_centroid(footprint), ward_polygon):
                raise ValueError("construction footprint crosses its ward boundary")
        for lot in settlement.lots:
            if _polygons_overlap(footprint, list(lot.polygon)):
                raise ValueError(
                    f"construction footprint overlaps existing lot {lot.id}"
                )

        if check_pending:
            pending_count = int(
                db.execute(
                    """SELECT COUNT(*) n FROM politics_projects
                       WHERE campaign_id=? AND project_kind=?
                         AND status IN ('planned','active') AND id<>?""",
                    (campaign_id, CONSTRUCTION_PROJECT_KIND, project_id),
                ).fetchone()["n"]
            )
            if pending_count > MAX_PENDING_CONSTRUCTION_PROJECTS:
                raise ValueError(
                    "campaign exceeds pending construction project validation bound"
                )
            pending = db.execute(
                """SELECT id,location_id,metadata_json FROM politics_projects
                   WHERE campaign_id=? AND project_kind=?
                     AND status IN ('planned','active') AND id<>? ORDER BY id""",
                (campaign_id, CONSTRUCTION_PROJECT_KIND, project_id),
            ).fetchall()
            for other in pending:
                other_metadata = self.e._loads(other["metadata_json"] or "{}")
                other_contract = other_metadata.get("construction")
                if not isinstance(other_contract, Mapping):
                    raise TypeError(
                        f"pending construction project {other['id']} has no valid contract"
                    )
                if (
                    str(other["location_id"]) == location_id
                    and str(other_contract.get("map_id") or "") == map_id
                    and _polygons_overlap(
                        footprint,
                        self._normalise_footprint(other_contract.get("footprint")),
                    )
                ):
                    raise ValueError(
                        f"construction footprint conflicts with pending project {other['id']}"
                    )

        physical_raw = contract.get("physical")
        if not isinstance(physical_raw, Mapping):
            raise TypeError("construction.physical must be an object")
        physical_map_id = _identifier(
            physical_raw.get("map_id"), "construction.physical.map_id"
        )
        x = _integer(physical_raw.get("x"), "construction.physical.x")
        y = _integer(physical_raw.get("y"), "construction.physical.y")
        z = _integer(physical_raw.get("z", 0), "construction.physical.z")
        physical_map = db.execute(
            "SELECT * FROM spatial_maps WHERE campaign_id=? AND id=?",
            (campaign_id, physical_map_id),
        ).fetchone()
        if not physical_map:
            raise KeyError(f"unknown physical construction map: {physical_map_id}")
        if (
            str(physical_map["scope_type"]) != "location"
            or str(physical_map["scope_id"] or "") != location_id
        ):
            raise ValueError(
                "physical construction map is not scoped to project location"
            )
        if not (
            int(physical_map["min_x"]) <= x <= int(physical_map["max_x"])
            and int(physical_map["min_y"]) <= y <= int(physical_map["max_y"])
            and int(physical_map["min_z"]) <= z <= int(physical_map["max_z"])
        ):
            raise ValueError("construction physical tile is outside map bounds")
        terrain_hp = _finite(
            physical_raw.get("terrain_hp"),
            "construction.physical.terrain_hp",
            positive=True,
        )
        terrain = str(physical_raw.get("terrain") or "constructed structure").strip()[
            :160
        ]
        material_id = _identifier(
            physical_raw.get("material_id"), "construction.physical.material_id"
        )
        if material_id not in {
            "wood",
            "stone",
            "earth",
            "metal",
            "glass",
        }:
            generated_material = db.execute(
                """SELECT name,tags_json FROM item_defs
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, material_id),
            ).fetchone()
            generated_tags = (
                set(self.e._loads(generated_material["tags_json"] or "[]"))
                if generated_material
                else set()
            )
            if not (
                generated_material
                and material_id.endswith("__item_timber")
                and str(generated_material["name"]).strip().lower()
                == "seasoned timber"
                and "resource" in generated_tags
            ):
                raise ValueError(
                    "construction physical material is not structural"
                )
        if db.execute(
            """SELECT 1 FROM spatial_tiles WHERE campaign_id=? AND map_id=?
               AND x=? AND y=? AND z=?""",
            (campaign_id, physical_map_id, x, y, z),
        ).fetchone():
            raise ValueError("construction physical tile is already occupied")

        service_raw = contract.get("service")
        if not isinstance(service_raw, Mapping):
            raise TypeError("construction.service must be an object")
        service_id = _identifier(service_raw.get("id"), "construction.service.id")
        service_kind = _identifier(
            service_raw.get("kind"), "construction.service.kind"
        ).lower()
        service_name = str(service_raw.get("name") or "").strip()[:200]
        if not service_name:
            raise ValueError("construction.service.name is required")
        capacity = _finite(
            service_raw.get("capacity"), "construction.service.capacity", positive=True
        )
        if db.execute(
            "SELECT 1 FROM town_services WHERE campaign_id=? AND id=?",
            (campaign_id, service_id),
        ).fetchone():
            raise ValueError("construction service id is already occupied")

        normalized = {
            "version": CONSTRUCTION_VERSION,
            "map_id": map_id,
            "ward_id": ward_id,
            "footprint": [[x, y] for x, y in footprint],
            "physical": {
                "map_id": physical_map_id,
                "x": x,
                "y": y,
                "z": z,
                "terrain": terrain,
                "terrain_hp": terrain_hp,
                "material_id": material_id,
            },
            "service": {
                "id": service_id,
                "kind": service_kind,
                "name": service_name,
                "capacity": capacity,
            },
        }
        has_enterable_classification = "enterable" in contract
        enterable = contract.get("enterable")
        if has_enterable_classification and not isinstance(enterable, bool):
            raise ValueError("construction.enterable must be boolean")
        if check_pending and not has_enterable_classification:
            raise ValueError("construction.enterable classification is required")
        if has_enterable_classification:
            normalized["enterable"] = enterable
        interior_raw = contract.get(
            "interior", {} if enterable is True else None
        )
        if enterable is True and interior_raw is None:
            interior_raw = {}
        if enterable is False and interior_raw is not None:
            raise ValueError("non-enterable construction cannot declare an interior")
        interior = self._normalise_interior_contract(
            interior_raw,
            project_id=project_id,
            parent_location_id=location_id,
            service_name=service_name,
        )
        if interior is not None:
            normalized["interior"] = interior
        if isinstance(contract.get("funding"), Mapping):
            normalized["funding"] = dict(contract["funding"])
        if isinstance(contract.get("receipt"), Mapping):
            normalized["receipt"] = dict(contract["receipt"])
        return (
            normalized,
            settlement,
            local_row,
            local_metadata,
        )

    def _authority_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        owner_faction_id: str,
        location_id: str,
    ) -> None:
        control = db.execute(
            """SELECT controller_faction_id,occupation_state FROM politics_territorial_control
               WHERE campaign_id=? AND location_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        if (
            not control
            or str(control["controller_faction_id"]) != owner_faction_id
            or str(control["occupation_state"]) == "contested"
        ):
            raise ValueError("construction owner does not control the project location")

    def _autonomous_funding_db(
        self,
        project: Mapping[str, Any],
        contract: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        raw = contract.get("funding")
        if raw is None:
            return None
        if not isinstance(raw, Mapping):
            raise ValueError("autonomous construction funding binding is malformed")
        allowed = {
            "version",
            "municipal_budget",
            "material_item_id",
            "structural_material",
            "location_id",
            "controller_faction_id",
        }
        if set(raw) != allowed or str(raw.get("version")) != "settlement-funding.v1":
            raise ValueError("autonomous construction funding binding is malformed")
        if not isinstance(raw.get("municipal_budget"), bool):
            raise ValueError("autonomous municipal_budget must be boolean")
        location_id = _identifier(raw.get("location_id"), "funding.location_id")
        faction_id = _identifier(
            raw.get("controller_faction_id"), "funding.controller_faction_id"
        )
        material_item_id = _identifier(
            raw.get("material_item_id"), "funding.material_item_id"
        )
        structural_material = _identifier(
            raw.get("structural_material"), "funding.structural_material"
        )
        if location_id != str(project["location_id"]) or faction_id != str(
            project["owner_faction_id"]
        ):
            raise ValueError("autonomous construction funding authority changed")
        physical = contract.get("physical")
        if not isinstance(physical, Mapping) or str(
            physical.get("material_id") or ""
        ) != structural_material:
            raise ValueError("debited material is not bound to structural material")
        return {
            "version": "settlement-funding.v1",
            "municipal_budget": bool(raw["municipal_budget"]),
            "material_item_id": material_item_id,
            "structural_material": structural_material,
            "location_id": location_id,
            "controller_faction_id": faction_id,
        }

    def _commitment_preflight_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: Mapping[str, Any],
        when: datetime,
    ) -> tuple[bool, str | None]:
        _, contract = self._contract_from_project(project)
        player_housing = self._player_housing_funding_db(project, contract)
        if player_housing is not None:
            return self._player_housing_commitment_preflight_db(
                db, campaign_id, project, player_housing, when
            )
        player_construction = self._player_construction_funding_db(project, contract)
        if player_construction is not None:
            return self._player_housing_commitment_preflight_db(
                db, campaign_id, project, player_construction, when
            )
        autonomous = self._autonomous_funding_db(project, contract)
        rows = db.execute(
            """SELECT * FROM politics_commitments WHERE campaign_id=?
               AND purpose_kind='project' AND purpose_id=? ORDER BY id""",
            (campaign_id, project["id"]),
        ).fetchall()
        project_data = dict(project)
        raw_requirements = project_data.get(
            "requirements_json", project_data.get("requirements", [])
        )
        requirements = (
            self.e._loads(raw_requirements or "[]")
            if isinstance(raw_requirements, str)
            else list(raw_requirements or [])
        )
        if len(rows) != len(requirements) or not rows:
            return False, "construction_commitments_incomplete"
        kinds: set[str] = set()
        kind_counts: dict[str, int] = {}
        labor_rows: list[sqlite3.Row] = []
        for row in rows:
            kind = str(row["resource_kind"])
            kinds.add(kind)
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
            if kind not in {"currency", "inventory", "labor"}:
                return False, "construction_commitment_kind_invalid"
            remaining = (
                float(row["amount"]) - float(row["consumed"]) - float(row["released"])
            )
            if (
                str(row["status"]) != "reserved"
                or abs(remaining - float(row["amount"])) > _EPSILON
            ):
                return False, "construction_commitment_not_reserved"
            if (
                row["expires_world_time"]
                and _utc(str(row["expires_world_time"])) <= when
            ):
                return False, "construction_commitment_expired"
            if autonomous is None:
                owner_ok = str(row["actor_kind"]) == "faction" and str(
                    row["actor_id"]
                ) == str(project["owner_faction_id"])
            elif kind == "inventory":
                owner_ok = (
                    str(row["actor_kind"]) == "location"
                    and str(row["actor_id"]) == autonomous["location_id"]
                    and str(row["resource_key"])
                    == autonomous["material_item_id"]
                )
            elif kind == "currency" and autonomous["municipal_budget"]:
                owner_ok = (
                    str(row["actor_kind"]) == "location"
                    and str(row["actor_id"]) == autonomous["location_id"]
                )
            else:
                owner_ok = (
                    str(row["actor_kind"]) == "faction"
                    and str(row["actor_id"])
                    == autonomous["controller_faction_id"]
                )
            if not owner_ok:
                return False, "construction_commitment_wrong_owner"
            metadata = self.e._loads(row["metadata_json"] or "{}")
            if kind in {"currency", "inventory"} and not bool(metadata.get("escrowed")):
                return False, "construction_input_not_prepaid"
            if kind == "labor":
                if str(row["location_id"] or "") != str(project["location_id"]):
                    return False, "construction_labor_wrong_location"
                labor_rows.append(row)
        if not {"currency", "inventory", "labor"}.issubset(kinds):
            return False, "construction_required_inputs_missing"
        if autonomous is not None and kind_counts != {
            "currency": 1,
            "inventory": 1,
            "labor": 1,
        }:
            return False, "autonomous_construction_inputs_not_exact"

        for occupation in sorted({str(row["resource_key"]) for row in labor_rows}):
            reserved = db.execute(
                """SELECT COALESCE(SUM(amount-consumed-released),0) n
                   FROM politics_commitments WHERE campaign_id=? AND resource_kind='labor'
                     AND resource_key=? AND location_id=? AND status='reserved'""",
                (campaign_id, occupation, project["location_id"]),
            ).fetchone()
            collective = max(0.0, float(reserved["n"] or 0.0))
            labor = db.execute(
                """SELECT state_json FROM settlement_labor WHERE campaign_id=?
                   AND location_id=? AND occupation=?""",
                (campaign_id, project["location_id"], occupation),
            ).fetchone()
            if not labor:
                return False, "construction_labor_snapshot_missing"
            state = self.e._loads(labor["state_json"] or "{}")
            filled = state.get("politics_labor_reserved_filled")
            if filled is None or not math.isfinite(float(filled)):
                return False, "construction_labor_snapshot_unqualified"
            if float(filled) + _EPSILON < collective:
                return False, "construction_labor_shortfall"
        return True, None

    def _player_housing_funding_db(
        self,
        project: Mapping[str, Any],
        contract: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        raw = contract.get("funding")
        if not isinstance(raw, Mapping) or raw.get("version") != "player-housing-funding.v1":
            return None
        allowed = {
            "version",
            "right_id",
            "property_id",
            "character_id",
            "location_id",
            "controller_faction_id",
            "work_session_minutes",
            "work_per_session",
        }
        if set(raw) != allowed:
            raise ValueError("player housing funding binding is malformed")
        location_id = _identifier(raw.get("location_id"), "funding.location_id")
        controller = _identifier(
            raw.get("controller_faction_id"), "funding.controller_faction_id"
        )
        if location_id != str(project["location_id"]) or controller != str(
            project["owner_faction_id"]
        ):
            raise ValueError("player housing funding authority changed")
        session_minutes = _integer(
            raw.get("work_session_minutes"), "funding.work_session_minutes"
        )
        if not 1 <= session_minutes <= 1440:
            raise ValueError("player housing work session is out of range")
        return {
            "version": "player-housing-funding.v1",
            "right_id": _identifier(raw.get("right_id"), "funding.right_id"),
            "property_id": _identifier(
                raw.get("property_id"), "funding.property_id"
            ),
            "character_id": _identifier(
                raw.get("character_id"), "funding.character_id"
            ),
            "location_id": location_id,
            "controller_faction_id": controller,
            "work_session_minutes": session_minutes,
            "work_per_session": _finite(
                raw.get("work_per_session"),
                "funding.work_per_session",
                positive=True,
            ),
        }

    def _player_construction_funding_db(
        self,
        project: Mapping[str, Any],
        contract: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Read the narrow generic character-construction funding binding.

        This deliberately mirrors the established housing escrow contract but
        does not make housing a special case for every future player facility.
        It remains internal-only: a public caller never supplies this object.
        """
        raw = contract.get("funding")
        if not isinstance(raw, Mapping) or raw.get("version") != "player-construction-funding.v1":
            return None
        allowed = {
            "version", "right_id", "structure_id", "character_id",
            "location_id", "controller_faction_id", "work_session_minutes",
            "work_per_session",
        }
        if set(raw) != allowed:
            raise ValueError("player construction funding binding is malformed")
        location_id = _identifier(raw.get("location_id"), "funding.location_id")
        controller = _identifier(raw.get("controller_faction_id"), "funding.controller_faction_id")
        character_id = _identifier(raw.get("character_id"), "funding.character_id")
        if location_id != str(project["location_id"]) or controller != str(project["owner_faction_id"]):
            raise ValueError("player construction funding authority changed")
        session_minutes = _integer(raw.get("work_session_minutes"), "funding.work_session_minutes")
        if not 1 <= session_minutes <= 1440:
            raise ValueError("player construction work session is out of range")
        return {
            "version": "player-construction-funding.v1",
            "right_id": _identifier(raw.get("right_id"), "funding.right_id"),
            "structure_id": _identifier(raw.get("structure_id"), "funding.structure_id"),
            "character_id": character_id,
            "location_id": location_id,
            "controller_faction_id": controller,
            "work_session_minutes": session_minutes,
            "work_per_session": _finite(raw.get("work_per_session"), "funding.work_per_session", positive=True),
        }

    def _player_housing_commitment_preflight_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: Mapping[str, Any],
        funding: Mapping[str, Any],
        when: datetime,
    ) -> tuple[bool, str | None]:
        rows = db.execute(
            """SELECT * FROM politics_commitments WHERE campaign_id=?
               AND purpose_kind='project' AND purpose_id=? ORDER BY id""",
            (campaign_id, project["id"]),
        ).fetchall()
        project_data = dict(project)
        raw_requirements = project_data.get(
            "requirements_json", project_data.get("requirements", [])
        )
        requirements = (
            self.e._loads(raw_requirements or "[]")
            if isinstance(raw_requirements, str)
            else list(raw_requirements or [])
        )
        if not rows or len(rows) != len(requirements):
            return False, "construction_commitments_incomplete"
        kinds: set[str] = set()
        seen_indexes: set[int] = set()
        for row in rows:
            kind = str(row["resource_kind"])
            if kind not in {"currency", "inventory"}:
                return False, "player_housing_commitment_kind_invalid"
            metadata = self.e._loads(row["metadata_json"] or "{}")
            index = metadata.get("requirement_index")
            if isinstance(index, bool) or not isinstance(index, int):
                return False, "player_housing_commitment_binding_missing"
            if index in seen_indexes or not 0 <= index < len(requirements):
                return False, "player_housing_commitment_binding_invalid"
            seen_indexes.add(index)
            requirement = requirements[index]
            requirement_kind = str(
                requirement.get("resource_kind") or requirement.get("kind") or ""
            )
            requirement_key = str(
                requirement.get("resource_key") or requirement.get("key") or ""
            )
            remaining = (
                float(row["amount"])
                - float(row["consumed"])
                - float(row["released"])
            )
            if (
                str(row["status"]) != "reserved"
                or abs(remaining - float(row["amount"])) > _EPSILON
            ):
                return False, "construction_commitment_not_reserved"
            if row["expires_world_time"] and _utc(
                str(row["expires_world_time"])
            ) <= _utc(when):
                return False, "construction_commitment_expired"
            if (
                str(row["actor_kind"]) != "character"
                or str(row["actor_id"]) != funding["character_id"]
                or kind != requirement_kind
                or str(row["resource_key"]) != requirement_key
                or abs(float(row["amount"]) - float(requirement["amount"]))
                > _EPSILON
            ):
                return False, "player_housing_commitment_binding_invalid"
            if metadata.get("escrowed") is not True:
                return False, "construction_input_not_prepaid"
            kinds.add(kind)
        if kinds != {"currency", "inventory"}:
            return False, "player_housing_required_inputs_missing"
        return True, None

    def create_project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project_id: str,
        *,
        owner_faction_id: str,
        location_id: str,
        name: str,
        work_required: float,
        requirements: Iterable[dict[str, Any]],
        construction: Mapping[str, Any],
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        project_id = _identifier(project_id, "project_id")
        owner_faction_id = _identifier(owner_faction_id, "owner_faction_id")
        location_id = _identifier(location_id, "location_id")
        when = _utc(when)
        if "funding" in construction:
            raise ValueError(
                "autonomous construction funding requires the settlement planning adapter"
            )
        self._authority_db(db, campaign_id, owner_faction_id, location_id)
        normalized, _, _, _ = self._normalise_contract_db(
            db,
            campaign_id,
            location_id,
            {**dict(construction), "version": CONSTRUCTION_VERSION},
            project_id=project_id,
            check_pending=True,
        )
        reqs = [dict(item) for item in requirements]
        kinds = {
            str(item.get("resource_kind") or item.get("kind") or "").lower()
            for item in reqs
        }
        if not {"currency", "inventory", "labor"}.issubset(kinds):
            raise ValueError(
                "construction requires prepaid currency, inventory, and labor"
            )
        if kinds - {"currency", "inventory", "labor"}:
            raise ValueError(
                "construction requirements must be currency, inventory, or labor"
            )
        return PoliticsKernel(self.e).create_project_db(
            db,
            campaign_id,
            project_id,
            owner_faction_id=owner_faction_id,
            location_id=location_id,
            project_kind=CONSTRUCTION_PROJECT_KIND,
            name=name,
            work_required=work_required,
            requirements=reqs,
            revision=revision,
            when=when,
            metadata={"construction": normalized},
        )

    def create_autonomous_project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project_id: str,
        *,
        owner_faction_id: str,
        location_id: str,
        name: str,
        work_required: float,
        requirements: Iterable[dict[str, Any]],
        construction: Mapping[str, Any],
        municipal_budget: bool,
        material_item_id: str,
        structural_material: str,
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        """Create the validated controlled-settlement funding variant.

        Manual construction retains faction-owned funding.  This path permits
        only exact on-site inventory, and municipal currency only when the
        setting policy opted in.  It never transfers or mints resources.
        """
        if not isinstance(municipal_budget, bool):
            raise ValueError("municipal_budget must be boolean")
        location_id = _identifier(location_id, "location_id")
        owner_faction_id = _identifier(owner_faction_id, "owner_faction_id")
        material_item_id = _identifier(material_item_id, "material_item_id")
        structural_material = _identifier(
            structural_material, "structural_material"
        )
        physical = construction.get("physical")
        if not isinstance(physical, Mapping) or str(
            physical.get("material_id") or ""
        ) != structural_material:
            raise ValueError("blueprint material binding does not match construction")
        reqs = [dict(item) for item in requirements]
        if len(reqs) != 3:
            raise ValueError("autonomous construction requires exactly three inputs")
        by_kind: dict[str, dict[str, Any]] = {}
        for item in reqs:
            kind = str(item.get("resource_kind") or item.get("kind") or "").lower()
            if kind in by_kind:
                raise ValueError("autonomous construction input kinds must be unique")
            by_kind[kind] = item
        if set(by_kind) != {"currency", "inventory", "labor"}:
            raise ValueError("autonomous construction input kinds are not exact")
        expected = {
            "inventory": ("location", location_id),
            "currency": (
                ("location", location_id)
                if municipal_budget
                else ("faction", owner_faction_id)
            ),
            "labor": ("faction", owner_faction_id),
        }
        for kind, item in by_kind.items():
            owner = (
                str(item.get("actor_kind") or "faction"),
                str(item.get("actor_id") or owner_faction_id),
            )
            if owner != expected[kind]:
                raise ValueError(f"autonomous {kind} owner is not authorized")
            if kind == "inventory" and str(
                item.get("resource_key") or item.get("key") or ""
            ) != material_item_id:
                raise ValueError("autonomous inventory does not match material binding")
            if kind == "labor" and str(item.get("location_id") or "") != location_id:
                raise ValueError("autonomous labor must be reserved at project location")
        project = self.create_project_db(
            db,
            campaign_id,
            project_id,
            owner_faction_id=owner_faction_id,
            location_id=location_id,
            name=name,
            work_required=work_required,
            requirements=reqs,
            construction=construction,
            revision=revision,
            when=when,
        )
        metadata = dict(project["metadata"])
        contract = dict(metadata["construction"])
        contract["funding"] = {
            "version": "settlement-funding.v1",
            "municipal_budget": municipal_budget,
            "material_item_id": material_item_id,
            "structural_material": structural_material,
            "location_id": location_id,
            "controller_faction_id": owner_faction_id,
        }
        metadata["construction"] = contract
        db.execute(
            "UPDATE politics_projects SET metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(metadata), self.e._now(), campaign_id, project_id),
        )
        return PoliticsKernel(self.e).get_project_db(db, campaign_id, project_id)

    def create_player_housing_project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project_id: str,
        *,
        owner_faction_id: str,
        character_id: str,
        right_id: str,
        property_id: str,
        location_id: str,
        name: str,
        work_required: float,
        work_session_minutes: int,
        work_per_session: float,
        requirements: Iterable[dict[str, Any]],
        construction: Mapping[str, Any],
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        """Create one controller-sponsored, character-funded housing project."""
        project_id = _identifier(project_id, "project_id")
        owner_faction_id = _identifier(owner_faction_id, "owner_faction_id")
        character_id = _identifier(character_id, "character_id")
        right_id = _identifier(right_id, "right_id")
        property_id = _identifier(property_id, "property_id")
        location_id = _identifier(location_id, "location_id")
        when = _utc(when)
        session_minutes = _integer(work_session_minutes, "work_session_minutes")
        if not 1 <= session_minutes <= 1440:
            raise ValueError("player housing work session is out of range")
        per_session = _finite(
            work_per_session, "work_per_session", positive=True
        )
        required_work = _finite(work_required, "work_required", positive=True)
        if per_session > required_work:
            raise ValueError("work_per_session cannot exceed work_required")
        if "funding" in construction:
            raise ValueError("player housing funding is server-authored")
        actor = db.execute(
            "SELECT location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if actor is None or str(actor["location"]) != location_id:
            raise ValueError("player housing character is not at the project location")
        self._authority_db(db, campaign_id, owner_faction_id, location_id)
        normalized, _, _, _ = self._normalise_contract_db(
            db,
            campaign_id,
            location_id,
            {**dict(construction), "version": CONSTRUCTION_VERSION},
            project_id=project_id,
            check_pending=True,
        )
        reqs = [dict(item) for item in requirements]
        if not reqs:
            raise ValueError("player housing requires prepaid resources")
        kinds: set[str] = set()
        from .equipment import EquipmentKernel

        equipment = EquipmentKernel(self.e)
        for requirement in reqs:
            kind = str(
                requirement.get("resource_kind")
                or requirement.get("kind")
                or ""
            ).lower()
            if kind not in {"currency", "inventory"}:
                raise ValueError(
                    "player housing requirements must be currency or inventory"
                )
            if (
                str(requirement.get("actor_kind") or "") != "character"
                or str(requirement.get("actor_id") or "") != character_id
            ):
                raise ValueError("player housing resource owner is not the character")
            if kind == "inventory":
                equipment.assert_transferable_quantity_db(
                    db,
                    campaign_id,
                    "character",
                    character_id,
                    str(
                        requirement.get("resource_key")
                        or requirement.get("key")
                        or ""
                    ),
                    _finite(
                        requirement.get("amount"),
                        "player housing inventory amount",
                        positive=True,
                    ),
                )
            kinds.add(kind)
        if kinds != {"currency", "inventory"}:
            raise ValueError(
                "player housing requires prepaid currency and inventory"
            )
        funding = {
            "version": "player-housing-funding.v1",
            "right_id": right_id,
            "property_id": property_id,
            "character_id": character_id,
            "location_id": location_id,
            "controller_faction_id": owner_faction_id,
            "work_session_minutes": session_minutes,
            "work_per_session": per_session,
        }
        normalized["funding"] = funding
        politics = PoliticsKernel(self.e)
        politics.create_project_db(
            db,
            campaign_id,
            project_id,
            owner_faction_id=owner_faction_id,
            location_id=location_id,
            project_kind=CONSTRUCTION_PROJECT_KIND,
            name=name,
            work_required=required_work,
            requirements=reqs,
            revision=revision,
            when=when,
            metadata={"construction": normalized},
        )
        return politics.start_project_db(
            db,
            campaign_id,
            project_id,
            revision=revision,
            when=when,
        )

    def create_player_construction_project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project_id: str,
        *,
        owner_faction_id: str,
        character_id: str,
        right_id: str,
        structure_id: str,
        location_id: str,
        name: str,
        work_required: float,
        work_session_minutes: int,
        work_per_session: float,
        requirements: Iterable[dict[str, Any]],
        construction: Mapping[str, Any],
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        """Create the generic character-funded construction variant.

        The construction and funding objects are generated by a trusted right;
        this method only accepts them from that server-side adapter.  Politics
        performs the authoritative escrow and Construction owns completion.
        """
        project_id = _identifier(project_id, "project_id")
        owner_faction_id = _identifier(owner_faction_id, "owner_faction_id")
        character_id = _identifier(character_id, "character_id")
        right_id = _identifier(right_id, "right_id")
        structure_id = _identifier(structure_id, "structure_id")
        location_id = _identifier(location_id, "location_id")
        when = _utc(when)
        session_minutes = _integer(work_session_minutes, "work_session_minutes")
        if not 1 <= session_minutes <= 1440:
            raise ValueError("player construction work session is out of range")
        per_session = _finite(work_per_session, "work_per_session", positive=True)
        required_work = _finite(work_required, "work_required", positive=True)
        if per_session > required_work:
            raise ValueError("work_per_session cannot exceed work_required")
        if "funding" in construction:
            raise ValueError("player construction funding is server-authored")
        actor = db.execute(
            "SELECT location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if actor is None or str(actor["location"]) != location_id:
            raise ValueError("player construction character is not at the project location")
        self._authority_db(db, campaign_id, owner_faction_id, location_id)
        normalized, _, _, _ = self._normalise_contract_db(
            db, campaign_id, location_id,
            {**dict(construction), "version": CONSTRUCTION_VERSION},
            project_id=project_id, check_pending=True,
        )
        reqs = [dict(item) for item in requirements]
        if not reqs:
            raise ValueError("player construction requires prepaid resources")
        kinds: set[str] = set()
        from .equipment import EquipmentKernel
        equipment = EquipmentKernel(self.e)
        for requirement in reqs:
            kind = str(requirement.get("resource_kind") or requirement.get("kind") or "").lower()
            if kind not in {"currency", "inventory"}:
                raise ValueError("player construction requirements must be currency or inventory")
            if str(requirement.get("actor_kind") or "") != "character" or str(requirement.get("actor_id") or "") != character_id:
                raise ValueError("player construction resource owner is not the character")
            if kind == "inventory":
                equipment.assert_transferable_quantity_db(
                    db, campaign_id, "character", character_id,
                    str(requirement.get("resource_key") or requirement.get("key") or ""),
                    _finite(requirement.get("amount"), "player construction inventory amount", positive=True),
                )
            kinds.add(kind)
        if kinds != {"currency", "inventory"}:
            raise ValueError("player construction requires prepaid currency and inventory")
        normalized["funding"] = {
            "version": "player-construction-funding.v1",
            "right_id": right_id,
            "structure_id": structure_id,
            "character_id": character_id,
            "location_id": location_id,
            "controller_faction_id": owner_faction_id,
            "work_session_minutes": session_minutes,
            "work_per_session": per_session,
        }
        politics = PoliticsKernel(self.e)
        politics.create_project_db(
            db, campaign_id, project_id, owner_faction_id=owner_faction_id,
            location_id=location_id, project_kind=CONSTRUCTION_PROJECT_KIND,
            name=name, work_required=required_work, requirements=reqs,
            revision=revision, when=when, metadata={"construction": normalized},
        )
        return politics.start_project_db(
            db, campaign_id, project_id, revision=revision, when=when,
        )

    def record_player_housing_work_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project_id: str,
        *,
        character_id: str,
        work_amount: float,
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        """Persist explicit character work and materialize canonical completion."""
        project_id = _identifier(project_id, "project_id")
        character_id = _identifier(character_id, "character_id")
        amount = _finite(work_amount, "work_amount")
        if amount < 0:
            raise ValueError("work_amount cannot be negative")
        when = _utc(when)
        row = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown player housing project")
        if str(row["project_kind"]) != CONSTRUCTION_PROJECT_KIND:
            raise ValueError("player housing project kind changed")
        if str(row["status"]) != "active":
            raise ValueError("player housing project is not active")
        _, contract = self._contract_from_project(row)
        funding = self._player_housing_funding_db(row, contract)
        if funding is None or funding["character_id"] != character_id:
            raise PermissionError("player housing project belongs to another character")
        self._authority_db(
            db,
            campaign_id,
            funding["controller_faction_id"],
            funding["location_id"],
        )
        allowed, reason = self._commitment_preflight_db(
            db, campaign_id, row, when
        )
        if not allowed:
            raise ValueError(str(reason or "player housing preflight failed"))
        progress = min(
            float(row["work_required"]), float(row["progress"]) + amount
        )
        db.execute(
            """UPDATE politics_projects SET progress=?,last_step_world_time=?,
               revision=?,updated_at=? WHERE campaign_id=? AND id=?""",
            (
                progress,
                when.isoformat(),
                int(revision),
                self.e._now(),
                campaign_id,
                project_id,
            ),
        )
        if progress + _EPSILON < float(row["work_required"]):
            return {"completed": False, "progress": progress, "receipt": None}
        canonical = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        completion = self.complete_project_db(
            db, campaign_id, canonical, revision, when
        )
        if not completion.get("handled"):
            raise ValueError("player housing completion was not handled")
        db.execute(
            """UPDATE politics_projects SET status='completed',progress=work_required,
               completed_world_time=?,last_step_world_time=?,metadata_json=?,
               revision=?,updated_at=? WHERE campaign_id=? AND id=?""",
            (
                when.isoformat(),
                when.isoformat(),
                self.e._dumps(completion["project_metadata"]),
                int(revision),
                self.e._now(),
                campaign_id,
                project_id,
            ),
        )
        PoliticsKernel(self.e)._consume_project_resources_db(
            db, campaign_id, project_id
        )
        return {
            "completed": True,
            "progress": float(row["work_required"]),
            "receipt": dict(completion["receipt"]),
        }

    def record_player_construction_work_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project_id: str,
        *,
        character_id: str,
        work_amount: float,
        revision: int,
        when: datetime,
    ) -> dict[str, Any]:
        """Record trusted character work against a generic player project."""
        project_id = _identifier(project_id, "project_id")
        character_id = _identifier(character_id, "character_id")
        amount = _finite(work_amount, "work_amount")
        if amount < 0:
            raise ValueError("work_amount cannot be negative")
        when = _utc(when)
        row = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown player construction project")
        if str(row["project_kind"]) != CONSTRUCTION_PROJECT_KIND or str(row["status"]) != "active":
            raise ValueError("player construction project is not active")
        metadata, contract = self._contract_from_project(row)
        if metadata.get("player_construction_paused") is True:
            raise ValueError("player construction project is paused")
        funding = self._player_construction_funding_db(row, contract)
        if funding is None or funding["character_id"] != character_id:
            raise PermissionError("player construction project belongs to another character")
        self._authority_db(db, campaign_id, funding["controller_faction_id"], funding["location_id"])
        allowed, reason = self._commitment_preflight_db(db, campaign_id, row, when)
        if not allowed:
            raise ValueError(str(reason or "player construction preflight failed"))
        progress = min(float(row["work_required"]), float(row["progress"]) + amount)
        db.execute(
            """UPDATE politics_projects SET progress=?,last_step_world_time=?,revision=?,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (progress, when.isoformat(), int(revision), self.e._now(), campaign_id, project_id),
        )
        if progress + _EPSILON < float(row["work_required"]):
            return {"completed": False, "progress": progress, "receipt": None}
        canonical = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?", (campaign_id, project_id)
        ).fetchone()
        completion = self.complete_project_db(db, campaign_id, canonical, revision, when)
        if not completion.get("handled"):
            raise ValueError("player construction completion was not handled")
        db.execute(
            """UPDATE politics_projects SET status='completed',progress=work_required,
               completed_world_time=?,last_step_world_time=?,metadata_json=?,revision=?,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (when.isoformat(), when.isoformat(), self.e._dumps(completion["project_metadata"]),
             int(revision), self.e._now(), campaign_id, project_id),
        )
        PoliticsKernel(self.e)._consume_project_resources_db(db, campaign_id, project_id)
        return {"completed": True, "progress": float(row["work_required"]), "receipt": dict(completion["receipt"])}

    def project_progress_preflight_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        project: sqlite3.Row | Mapping[str, Any],
        when: datetime,
    ) -> dict[str, Any]:
        data = _row_dict(project)
        raw_metadata = data.get("metadata_json", data.get("metadata", {}))
        metadata = (
            self.e._loads(raw_metadata or "{}")
            if isinstance(raw_metadata, str)
            else dict(raw_metadata or {})
        )
        construction_present = "construction" in metadata
        if str(data.get("project_kind") or "") != CONSTRUCTION_PROJECT_KIND:
            if construction_present:
                return {
                    "handled": True,
                    "allowed": False,
                    "reason": "construction_project_kind_mismatch",
                }
            return {"handled": False, "allowed": True}
        if metadata.get("player_construction_paused") is True:
            return {"handled": True, "allowed": False, "reason": "player_construction_paused"}
        try:
            _, contract = self._contract_from_project(data)
            self._authority_db(
                db,
                campaign_id,
                str(data["owner_faction_id"]),
                str(data["location_id"]),
            )
            if str(contract.get("version") or "") != CONSTRUCTION_VERSION:
                raise ValueError("invalid construction contract version")
        except (KeyError, TypeError, ValueError):
            return {
                "handled": True,
                "allowed": False,
                "reason": "construction_contract_or_authority_invalid",
            }
        allowed, reason = self._commitment_preflight_db(
            db, campaign_id, data, _utc(when)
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
        supplied = _row_dict(project)
        project_id = _identifier(supplied.get("id"), "project_id")
        canonical = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, project_id),
        ).fetchone()
        if not canonical:
            raise KeyError(f"unknown construction project: {project_id}")
        data = _row_dict(canonical)
        if str(data.get("project_kind") or "") != CONSTRUCTION_PROJECT_KIND:
            return {"handled": False}
        if str(data.get("status") or "") != "active":
            raise ValueError("construction completion requires an active project")
        if float(data.get("progress") or 0.0) + _EPSILON < float(
            data.get("work_required") or 0.0
        ):
            raise ValueError("construction completion requires persisted full progress")
        metadata, contract = self._contract_from_project(data)
        identity_contract = {
            key: value for key, value in contract.items() if key != "receipt"
        }
        receipt_id = semantic_digest(
            {
                "version": CONSTRUCTION_VERSION,
                "campaign_id": campaign_id,
                "project_id": str(data["id"]),
                "contract": identity_contract,
            }
        )
        old_receipt = contract.get("receipt")
        if isinstance(old_receipt, Mapping):
            if str(old_receipt.get("id") or "") != receipt_id:
                raise ValueError(
                    "construction completion receipt does not match contract"
                )
            self._sync_population_capacity_db(
                db,
                campaign_id,
                data,
                contract,
                active=not bool(old_receipt.get("destroyed")),
                revision=revision,
                when=when,
            )
            return {
                "handled": True,
                "replayed": True,
                "receipt": dict(old_receipt),
                "project_metadata": metadata,
            }
        preflight = self.project_progress_preflight_db(db, campaign_id, data, when)
        if not preflight["allowed"]:
            raise ValueError(
                str(preflight.get("reason") or "construction preflight failed")
            )
        normalized, settlement, local_row, local_metadata = self._normalise_contract_db(
            db,
            campaign_id,
            str(data["location_id"]),
            contract,
            project_id=str(data["id"]),
            check_pending=False,
        )
        player_housing = self._player_housing_funding_db(data, normalized)
        player_construction = self._player_construction_funding_db(data, normalized)
        player_funding = player_housing or player_construction
        physical = normalized["physical"]
        service = normalized["service"]
        reserve = local_metadata.get("development_reserve")
        removed_lot_ids = (
            _validate_development_reserve(
                settlement, reserve, require_vacant=False
            )["removed_lot_ids"]
            if reserve is not None
            else []
        )
        lot_id = (
            max(
                [int(lot.id) for lot in settlement.lots]
                + [int(item) for item in removed_lot_ids],
                default=0,
            )
            + 1
        )
        mw, _ = _mapwright()
        settlement.lots.append(
            mw.Lot(
                id=lot_id,
                polygon=[tuple(point) for point in normalized["footprint"]],
                ward=int(normalized["ward_id"]),
            )
        )
        receipt = {
            "id": receipt_id,
            "project_id": str(data["id"]),
            "completed_world_time": _utc(when).isoformat(),
            "revision": int(revision),
            "local_map_id": normalized["map_id"],
            "lot_id": lot_id,
            "physical_tile": {key: physical[key] for key in ("map_id", "x", "y", "z")},
            "service_id": service["id"],
            "destroyed": False,
        }
        interior_contract = normalized.get("interior")
        if interior_contract is None and "enterable" not in normalized and (
            player_funding
            or str(service["kind"]).lower() in LEGACY_ENTERABLE_SERVICE_KINDS
        ):
            # A pre-v31 active project has no interior declaration. Do not add
            # one to the identity-bearing contract: materialize the inferred
            # enclosed room directly into the new completion receipt instead.
            # That preserves the historical contract digest while avoiding a
            # restart-only repair window.
            interior_contract = self._normalise_interior_contract(
                {},
                project_id=str(data["id"]),
                parent_location_id=str(data["location_id"]),
                service_name=str(service["name"]),
            )
        interior_receipt = self._materialize_interior_db(
            db,
            campaign_id,
            data,
            interior_contract,
            receipt_id=receipt_id,
            revision=revision,
            when=_utc(when),
            controller_character_id=(
                str(player_funding["character_id"]) if player_funding else None
            ),
        )
        if interior_receipt is not None:
            receipt["interior"] = interior_receipt
        receipts = local_metadata.get("construction_receipts", {})
        if not isinstance(receipts, Mapping):
            raise TypeError("local map construction receipts are malformed")
        receipts = dict(receipts)
        if len(receipts) >= MAX_LOCAL_MAP_LOTS:
            raise ValueError("local map construction receipt bound reached")
        existing = receipts.get(str(data["id"]))
        if existing is not None and existing != receipt:
            raise ValueError("local map has a conflicting construction receipt")
        receipts[str(data["id"])] = receipt
        local_metadata["construction_receipts"] = receipts
        db.execute(
            """UPDATE spatial_local_maps SET settlement_json=?,metadata_json=?,updated_at=?
               WHERE campaign_id=? AND map_id=?""",
            (
                json.dumps(
                    settlement.to_dict(),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ),
                self.e._dumps(local_metadata),
                self.e._now(),
                campaign_id,
                local_row["map_id"],
            ),
        )
        tile_state = {
            "_base_move_cost": 1.0,
            "_max_terrain_hp": physical["terrain_hp"],
            "material_id": physical["material_id"],
            "construction": {
                "receipt_id": receipt_id,
                "project_id": str(data["id"]),
                "local_map_id": normalized["map_id"],
                "lot_id": lot_id,
                "service_id": service["id"],
                "location_id": str(data["location_id"]),
            },
        }
        db.execute(
            """INSERT INTO spatial_tiles(
                   campaign_id,map_id,x,y,z,terrain,walkable,move_cost,blocks_los,
                   terrain_hp,state_json,updated_at)
               VALUES(?,?,?,?,?,?,0,1,1,?,?,?)""",
            (
                campaign_id,
                physical["map_id"],
                physical["x"],
                physical["y"],
                physical["z"],
                physical["terrain"],
                physical["terrain_hp"],
                self.e._dumps(tile_state),
                self.e._now(),
            ),
        )
        service_state = {
            "capacity": service["capacity"],
            "active": True,
            "owner_kind": "character" if player_funding else "faction",
            "owner_id": (
                player_funding["character_id"]
                if player_funding
                else str(data["owner_faction_id"])
            ),
            "construction": {
                "receipt_id": receipt_id,
                "project_id": str(data["id"]),
                "local_map_id": normalized["map_id"],
                "lot_id": lot_id,
                "physical_tile": receipt["physical_tile"],
            },
        }
        if interior_receipt is not None:
            service_state["construction"]["interior_location_id"] = interior_receipt[
                "location_id"
            ]
        if player_housing:
            service_state["access"] = "private_owner"
            service_state["housing_property_id"] = player_housing["property_id"]
        elif player_construction:
            # A completed player structure is physical and character-owned.
            # It intentionally exposes no operations, staff, revenue, or use
            # capability; those require dedicated future domain adapters.
            service_state["access"] = "private_owner"
            service_state["player_structure_id"] = player_construction["structure_id"]
        db.execute(
            """INSERT INTO town_services(
                   campaign_id,id,location_id,kind,name,operator_id,inventory_json,
                   schedule_json,state_json,updated_at)
               VALUES(?,?,?,?,?,?, '[]','{}',?,?)""",
            (
                campaign_id,
                service["id"],
                data["location_id"],
                service["kind"],
                service["name"],
                data["owner_faction_id"],
                self.e._dumps(service_state),
                self.e._now(),
            ),
        )
        normalized["receipt"] = receipt
        metadata["construction"] = normalized
        if str(service["kind"]).lower() in {"housing", "water"}:
            # Population accepts only a receipt already bound in the canonical
            # project. Persist it in this transaction before activation;
            # Politics writes the identical metadata after this hook returns.
            db.execute(
                """UPDATE politics_projects SET metadata_json=?,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (
                    self.e._dumps(metadata),
                    self.e._now(),
                    campaign_id,
                    data["id"],
                ),
            )
            self._sync_population_capacity_db(
                db,
                campaign_id,
                data,
                normalized,
                active=True,
                revision=revision,
                when=when,
            )
        return {
            "handled": True,
            "replayed": False,
            "receipt": receipt,
            "project_metadata": metadata,
        }

    def physical_tile_destroyed_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        tile: sqlite3.Row | Mapping[str, Any],
        revision: int,
        *,
        world_time: datetime | str | None = None,
    ) -> dict[str, Any]:
        destroyed_world_time = (
            _utc(world_time).isoformat() if world_time is not None else None
        )
        data = _row_dict(tile)
        raw_state = data.get("state_json", data.get("state", {}))
        tile_state = (
            self.e._loads(raw_state or "{}")
            if isinstance(raw_state, str)
            else dict(raw_state or {})
        )
        binding = tile_state.get("construction")
        if not isinstance(binding, Mapping):
            return {"handled": False, "changed": False}
        required = {
            key: _identifier(binding.get(key), f"construction binding {key}")
            for key in ("receipt_id", "project_id", "local_map_id", "service_id")
        }
        expected_tile = {
            "map_id": str(data["map_id"]),
            "x": int(data["x"]),
            "y": int(data["y"]),
            "z": int(data["z"]),
        }
        service_row = db.execute(
            "SELECT * FROM town_services WHERE campaign_id=? AND id=?",
            (campaign_id, required["service_id"]),
        ).fetchone()
        if not service_row:
            raise ValueError("destroyed construction tile has no bound service")
        service_state = self.e._loads(service_row["state_json"] or "{}")
        service_binding = service_state.get("construction")
        if (
            not isinstance(service_binding, Mapping)
            or str(service_binding.get("receipt_id") or "") != required["receipt_id"]
            or dict(service_binding.get("physical_tile") or {}) != expected_tile
        ):
            raise ValueError("destroyed construction tile service binding mismatch")
        project_hint = db.execute(
            "SELECT metadata_json FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, required["project_id"]),
        ).fetchone()
        if not project_hint:
            raise ValueError("destroyed construction tile has no bound project")
        hinted_metadata = self.e._loads(project_hint["metadata_json"] or "{}")
        hinted_contract = hinted_metadata.get("construction")
        release_autonomous_lot = bool(
            isinstance(hinted_contract, Mapping)
            and isinstance(hinted_contract.get("funding"), Mapping)
        )
        already_destroyed = (
            float(service_state.get("capacity", 0.0)) == 0.0
            and service_state.get("active") is False
        )
        if not already_destroyed:
            service_state["capacity"] = 0.0
            service_state["active"] = False
            service_state["destroyed_revision"] = int(revision)
            if destroyed_world_time is not None:
                service_state["destroyed_world_time"] = destroyed_world_time
            db.execute(
                """UPDATE town_services SET state_json=?,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (
                    self.e._dumps(service_state),
                    self.e._now(),
                    campaign_id,
                    required["service_id"],
                ),
            )
        local_row = db.execute(
            """SELECT settlement_json,metadata_json FROM spatial_local_maps
               WHERE campaign_id=? AND map_id=?""",
            (campaign_id, required["local_map_id"]),
        ).fetchone()
        if not local_row:
            raise ValueError("destroyed construction tile has no bound local map")
        local_metadata = self.e._loads(local_row["metadata_json"] or "{}")
        receipts = local_metadata.get("construction_receipts")
        receipt = (
            receipts.get(required["project_id"])
            if isinstance(receipts, Mapping)
            else None
        )
        if (
            not isinstance(receipt, Mapping)
            or str(receipt.get("id") or "") != required["receipt_id"]
        ):
            raise ValueError("destroyed construction tile local receipt mismatch")
        lot_id = _integer(receipt.get("lot_id"), "construction receipt lot_id")
        mw, _ = _mapwright()
        settlement = mw.Settlement.from_dict(json.loads(local_row["settlement_json"]))
        lot_matches = [lot for lot in settlement.lots if int(lot.id) == lot_id]
        if len(lot_matches) > 1 or (
            not bool(receipt.get("destroyed")) and len(lot_matches) != 1
        ):
            raise ValueError("destroyed construction tile lot binding mismatch")
        lot_released = bool(lot_matches) and release_autonomous_lot
        if lot_released:
            settlement.lots = [
                lot for lot in settlement.lots if int(lot.id) != lot_id
            ]
        receipt_changed = not bool(receipt.get("destroyed"))
        if receipt_changed:
            receipt = dict(receipt)
            receipt["destroyed"] = True
            if lot_released:
                receipt["lot_released"] = True
            receipt["destroyed_revision"] = int(revision)
            if destroyed_world_time is not None:
                receipt["destroyed_world_time"] = destroyed_world_time
            receipts = dict(receipts)
            receipts[required["project_id"]] = receipt
            local_metadata["construction_receipts"] = receipts
        if lot_released or receipt_changed:
            db.execute(
                """UPDATE spatial_local_maps
                   SET settlement_json=?,metadata_json=?,updated_at=?
                   WHERE campaign_id=? AND map_id=?""",
                (
                    json.dumps(
                        settlement.to_dict(),
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                        allow_nan=False,
                    ),
                    self.e._dumps(local_metadata),
                    self.e._now(),
                    campaign_id,
                    required["local_map_id"],
                ),
            )
        project_row = db.execute(
            "SELECT * FROM politics_projects WHERE campaign_id=? AND id=?",
            (campaign_id, required["project_id"]),
        ).fetchone()
        if not project_row:
            raise ValueError("destroyed construction tile has no bound project")
        project_metadata = self.e._loads(project_row["metadata_json"] or "{}")
        contract = project_metadata.get("construction")
        project_receipt = (
            contract.get("receipt") if isinstance(contract, Mapping) else None
        )
        if (
            not isinstance(project_receipt, Mapping)
            or str(project_receipt.get("id") or "") != required["receipt_id"]
        ):
            raise ValueError("destroyed construction tile project receipt mismatch")
        if not bool(project_receipt.get("destroyed")):
            project_receipt = dict(project_receipt)
            project_receipt["destroyed"] = True
            if lot_released:
                project_receipt["lot_released"] = True
            project_receipt["destroyed_revision"] = int(revision)
            if destroyed_world_time is not None:
                project_receipt["destroyed_world_time"] = destroyed_world_time
            contract = dict(contract)
            contract["receipt"] = project_receipt
            project_metadata["construction"] = contract
            db.execute(
                """UPDATE politics_projects SET metadata_json=?,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (
                    self.e._dumps(project_metadata),
                    self.e._now(),
                    campaign_id,
                    required["project_id"],
                ),
            )
        player_housing = self._player_housing_funding_db(
            project_row, project_metadata["construction"]
        )
        if player_housing is not None:
            property_row = db.execute(
                """SELECT owner_kind,owner_id,metadata_json FROM ownership
                   WHERE campaign_id=? AND asset_kind='housing_property'
                     AND asset_id=?""",
                (campaign_id, player_housing["property_id"]),
            ).fetchone()
            if (
                property_row is None
                or str(property_row["owner_kind"]) != "character"
                or str(property_row["owner_id"])
                != player_housing["character_id"]
            ):
                raise ValueError(
                    "destroyed player housing has no bound property ownership"
                )
            property_metadata = self.e._loads(
                property_row["metadata_json"] or "{}"
            )
            if (
                str(property_metadata.get("project_id") or "")
                != required["project_id"]
                or str(property_metadata.get("receipt_id") or "")
                != required["receipt_id"]
                or str(property_metadata.get("service_id") or "")
                != required["service_id"]
            ):
                raise ValueError("destroyed player housing property binding mismatch")
            property_metadata["status"] = "uninhabitable"
            property_metadata["occupied_character_id"] = None
            property_metadata["destroyed_revision"] = int(revision)
            if destroyed_world_time is not None:
                property_metadata["destroyed_world_time"] = destroyed_world_time
            db.execute(
                """UPDATE ownership SET metadata_json=?,updated_at=?
                   WHERE campaign_id=? AND asset_kind='housing_property'
                     AND asset_id=?""",
                (
                    self.e._dumps(property_metadata),
                    self.e._now(),
                    campaign_id,
                    player_housing["property_id"],
                ),
            )
        player_construction = self._player_construction_funding_db(
            project_row, project_metadata["construction"]
        )
        if player_construction is not None:
            structure_row = db.execute(
                """SELECT owner_kind,owner_id,metadata_json FROM ownership
                   WHERE campaign_id=? AND asset_kind='player_structure'
                     AND asset_id=?""",
                (campaign_id, player_construction["structure_id"]),
            ).fetchone()
            if structure_row is not None:
                if (
                    str(structure_row["owner_kind"]) != "character"
                    or str(structure_row["owner_id"])
                    != player_construction["character_id"]
                ):
                    raise ValueError("destroyed player structure ownership binding mismatch")
                structure_metadata = self.e._loads(structure_row["metadata_json"] or "{}")
                if (
                    str(structure_metadata.get("project_id") or "")
                    != required["project_id"]
                    or str(structure_metadata.get("receipt_id") or "")
                    != required["receipt_id"]
                    or str(structure_metadata.get("service_id") or "")
                    != required["service_id"]
                ):
                    raise ValueError("destroyed player structure receipt binding mismatch")
                structure_metadata["status"] = "destroyed"
                structure_metadata["destroyed_revision"] = int(revision)
                if destroyed_world_time is not None:
                    structure_metadata["destroyed_world_time"] = destroyed_world_time
                db.execute(
                    """UPDATE ownership SET metadata_json=?,updated_at=? WHERE campaign_id=?
                       AND asset_kind='player_structure' AND asset_id=?""",
                    (
                        self.e._dumps(structure_metadata),
                        self.e._now(),
                        campaign_id,
                        player_construction["structure_id"],
                    ),
                )
        project_interior = (
            project_receipt.get("interior")
            if isinstance(project_receipt, Mapping)
            else None
        )
        if project_interior is None and isinstance(service_binding, Mapping):
            project_interior = service_binding.get("legacy_interior")
        self._decommission_interior_db(
            db,
            campaign_id,
            project_interior if isinstance(project_interior, Mapping) else None,
            receipt_id=required["receipt_id"],
            project_id=required["project_id"],
            revision=revision,
            when=(
                _utc(world_time)
                if world_time is not None
                else _utc(
                    str(
                        db.execute(
                            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                        ).fetchone()[0]
                    )
                )
            ),
        )
        capacity_when = (
            _utc(world_time)
            if world_time is not None
            else _utc(
                str(
                    db.execute(
                        "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()[0]
                )
            )
        )
        self._sync_population_capacity_db(
            db,
            campaign_id,
            {
                "id": required["project_id"],
                "location_id": service_row["location_id"],
                "owner_faction_id": project_row["owner_faction_id"],
            },
            project_metadata["construction"],
            active=False,
            revision=revision,
            when=capacity_when,
        )
        return {
            "handled": True,
            "changed": not already_destroyed or lot_released,
            "service_id": required["service_id"],
            "project_id": required["project_id"],
        }
