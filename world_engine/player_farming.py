"""Actor-safe public view over authored economy extractors and producers.

World Engine's authoritative agricultural state is an authored finite
``resource_nodes`` stock paired with an ``economy_extractor``.  An optional
closed crop profile adds a persisted prepare/plant/irrigate/harvest cycle whose
yield is materialized only by the canonical economy extractor.  Animal and
land-ownership systems remain outside this adapter.  Harvested character stock
is connected to existing local public markets through read-only quote/sell
proposals; Economy remains the only inventory, money, and trade-receipt writer.
"""
from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .crop_lifecycle import CropLifecycleError, CropLifecycleKernel
from .economy import EconomyKernel
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .public_visibility import is_publicly_visible, public_visibility_sql
from .simulation import SimulationKernel

FARMING_PROVIDER_VERSION = "WE-PLAYER-FARMING-1.3"
WORK_MINUTES = 60
MAX_FARM_SALE_ITEMS = 16
Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")
]

FARMING_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_farming_executions (
    campaign_id TEXT NOT NULL,
    execution_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, execution_key),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
"""


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_default=True, allow_inf_nan=False)


class _FarmStatus(_Contract):
    action: Literal["status"]


class _FarmWork(_Contract):
    action: Literal["work", "pause", "resume"]
    extractor_id: Identifier


class _CropWork(_Contract):
    action: Literal["prepare_soil", "plant", "irrigate", "harvest"]
    extractor_id: Identifier


FarmingContract = Annotated[_FarmStatus | _FarmWork | _CropWork, Field(discriminator="action")]


class FarmingError(ValueError):
    """A narrow domain error; the public router translates it to its safe envelope."""


class PlayerFarmingKernel:
    """Expose only character-owned local economy operations as farm work."""

    def __init__(self, engine: Any) -> None:
        self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        """Install at engine startup, never inside an action transaction."""
        for statement in FARMING_SCHEMA.split(";\n"):
            if statement.strip():
                db.execute(statement)

    @staticmethod
    def _digest(value: Mapping[str, Any]) -> str:
        import json

        return hashlib.sha256(
            json.dumps(dict(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        ).hexdigest()

    def _actor_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> sqlite3.Row:
        actor = db.execute(
            "SELECT id,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if actor is None or str(actor["status"] or "") != "alive" or int(actor["hp"] or 0) <= 0:
            raise FarmingError("FARMING_ACTION_UNAVAILABLE")
        location = str(actor["location"] or "")
        if not location or db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location)
        ).fetchone() is None:
            raise FarmingError("FARMING_ACTION_UNAVAILABLE")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise FarmingError("FARMING_ACTION_UNAVAILABLE")
        from .action_references import _active_actor_combat_ids_db

        if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
            raise FarmingError("FARMING_ACTION_UNAVAILABLE")
        return actor

    def _actor_location_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> str:
        actor = self._actor_db(db, campaign_id, actor_id)
        location = str(actor["location"])
        return location

    def _weather_db(self, db: sqlite3.Connection, campaign_id: str, location_id: str) -> dict[str, Any] | None:
        row = db.execute(
            """SELECT condition,precipitation,precipitation_intensity,temperature_c,
                      humidity,severity,generated_world_time
                 FROM environment_weather
                WHERE campaign_id=? AND scope_type='location' AND scope_id=?""",
            (campaign_id, location_id),
        ).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _world_time_db(db: sqlite3.Connection, campaign_id: str) -> datetime:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if row is None:
            raise FarmingError("FARMING_ACTION_UNAVAILABLE")
        return datetime.fromisoformat(str(row["world_time"]))

    def _farm_enabled(self, metadata_json: str | None) -> bool:
        """A deliberately explicit authoring convention over free-form node metadata.

        ``resource_nodes`` has no agricultural type/ownership schema.  Never
        infer a farm from an item name, terrain, forage method, or population;
        authoring must opt the finite node in with this exact boolean.
        """
        metadata = self.e._loads(metadata_json or "{}")
        return (
            isinstance(metadata, dict)
            and metadata.get("farm_public_action_enabled") is True
            and is_publicly_visible(metadata)
        )

    def _snapshot_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> dict[str, Any]:
        location_id = self._actor_location_db(db, campaign_id, actor_id)
        extractors = []
        for row in db.execute(
            f"""SELECT x.id,x.resource_node_id,x.units_per_day,x.max_units_per_step,x.active,
                      x.last_processed_world_time,r.item_id,r.qty,r.qty_max,r.regen_per_day,
                      r.season_mult_json,r.metadata_json
                 FROM economy_extractors AS x
                 JOIN resource_nodes AS r
                   ON r.campaign_id=x.campaign_id AND r.id=x.resource_node_id
                  AND r.location_id=x.location_id
                 JOIN item_defs AS i ON i.campaign_id=r.campaign_id AND i.id=r.item_id
                WHERE x.campaign_id=? AND x.owner_kind='character' AND x.owner_id=?
                  AND x.location_id=? AND {public_visibility_sql("i.metadata_json")}
                ORDER BY x.id""",
            (campaign_id, actor_id, location_id),
        ):
            item = dict(row)
            metadata_json = item.pop("metadata_json", None)
            if not self._farm_enabled(metadata_json):
                continue
            item["active"] = bool(item["active"])
            item["season_multipliers"] = self.e._loads(item.pop("season_mult_json") or "{}")
            crop_node = {**item, "id": item["resource_node_id"], "metadata_json": metadata_json}
            try:
                profile = CropLifecycleKernel.profile_from_node(self.e, crop_node)
                crop = (
                    CropLifecycleKernel(self.e).project_db(
                        db, campaign_id, str(item["resource_node_id"]),
                        owner_kind="character", owner_id=actor_id,
                        when=self._world_time_db(db, campaign_id),
                    )
                    if profile is not None else None
                )
            except (CropLifecycleError, TypeError, ValueError):
                profile, crop = {}, {"phase": "invalid", "ready_to_harvest": False}
            controls = ["pause"] if item["active"] else ["resume"]
            if crop is None:
                item["available_actions"] = (["work"] if item["active"] else []) + controls
            else:
                lifecycle_actions: list[str] = []
                if crop["phase"] == "fallow" and float(item["qty"]) <= 1e-9:
                    lifecycle_actions.append("prepare_soil")
                elif crop["phase"] == "prepared" and crop.get("owned_cycle") and not crop.get("planting_blocker"):
                    lifecycle_actions.append("plant")
                elif crop["phase"] in {"planted", "mature"}:
                    if float(crop.get("watered_qty", 0.0)) + 1e-9 < float(crop.get("water_required", 0.0)):
                        lifecycle_actions.append("irrigate")
                    if bool(crop.get("ready_to_harvest")) and item["active"]:
                        lifecycle_actions.append("harvest")
                item["crop"] = crop
                item["available_actions"] = lifecycle_actions + controls
            extractors.append(item)
        from .business_supply_discovery import public_output_sale_actions_db

        output_item_ids = sorted(
            {
                str(item["item_id"])
                for item in extractors
                if isinstance(item.get("item_id"), str) and item["item_id"]
            }
        )
        sales_items = []
        for item_id in output_item_ids[:MAX_FARM_SALE_ITEMS]:
            discovery = public_output_sale_actions_db(
                self.e,
                db,
                campaign_id,
                actor_id=actor_id,
                location_id=location_id,
                owner_kind="character",
                owner_id=actor_id,
                item_id=item_id,
                reason=f"sell output from an owned farm at {location_id}",
            )
            if discovery["actions"]:
                sales_items.append(discovery)
        return {
            "action": "status",
            "location_id": location_id,
            "extractors": extractors,
            "sales_discovery": {
                "items": sales_items,
                "items_truncated": len(output_item_ids) > MAX_FARM_SALE_ITEMS,
            },
            "weather": self._weather_db(db, campaign_id, location_id),
            "authority_note": (
                "These are character-owned local finite extractors explicitly enabled by authoring. "
                "Resource-node stock, crop cycles, and world time remain authoritative. "
                "Crop-profile yield is created only by the canonical extractor gate; generic regeneration is excluded. "
                "Managed crops can lose yield to severe weather, pests, blight and delayed harvest."
            ),
        }

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            return self._snapshot_db(db, campaign_id, actor_id)

    def _owned_operation_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, action: str, operation_id: str
    ) -> sqlite3.Row:
        location_id = self._actor_location_db(db, campaign_id, actor_id)
        if action in {"work", "pause", "resume", "prepare_soil", "plant", "irrigate", "harvest"}:
            row = db.execute(
                f"""SELECT x.id,x.resource_node_id,x.active,x.owner_kind,x.owner_id,x.location_id,
                          r.item_id,r.qty,r.qty_max,r.regen_per_day,r.metadata_json
                     FROM economy_extractors x JOIN resource_nodes r
                       ON r.campaign_id=x.campaign_id AND r.id=x.resource_node_id
                      AND r.location_id=x.location_id
                     JOIN item_defs i ON i.campaign_id=r.campaign_id AND i.id=r.item_id
                    WHERE x.campaign_id=? AND x.id=? AND x.owner_kind='character'
                      AND x.owner_id=? AND x.location_id=?
                      AND {public_visibility_sql("i.metadata_json")}""",
                (campaign_id, operation_id, actor_id, location_id),
            ).fetchone()
        else:
            row = None
        if row is None or not self._farm_enabled(row["metadata_json"]):
            raise FarmingError("FARMING_OPERATION_NOT_AVAILABLE")
        if action in {"work", "harvest"} and not bool(row["active"]):
            raise FarmingError("FARMING_OPERATION_NOT_AVAILABLE")
        return row

    @staticmethod
    def _require_same_operation(before: sqlite3.Row, after: sqlite3.Row) -> None:
        if any(before[field] != after[field] for field in ("resource_node_id", "item_id")):
            raise FarmingError("FARMING_OPERATION_NOT_AVAILABLE")

    def validate_references_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> None:
        action = str(parameters.get("action") or "")
        self._actor_location_db(db, campaign_id, actor_id)
        if action == "status":
            return
        supported = {"work", "pause", "resume", "prepare_soil", "plant", "irrigate", "harvest"}
        operation_id = parameters.get("extractor_id") if action in supported else None
        if not isinstance(operation_id, str) or not operation_id:
            raise FarmingError("FARMING_OPERATION_NOT_AVAILABLE")
        operation = self._owned_operation_db(db, campaign_id, actor_id, action, operation_id)
        try:
            profile = CropLifecycleKernel.profile_from_node(self.e, operation)
            if action in {"prepare_soil", "plant", "irrigate", "harvest"} and profile is None:
                raise CropLifecycleError("CROP_PROFILE_NOT_AVAILABLE")
            if profile is not None and action in {"prepare_soil", "plant", "irrigate", "harvest", "work"}:
                CropLifecycleKernel(self.e).assert_action_ready_db(
                    db, campaign_id, str(operation["resource_node_id"]),
                    owner_kind="character", owner_id=actor_id, action=action,
                    when=self._world_time_db(db, campaign_id), before_action=True,
                )
        except (CropLifecycleError, TypeError, ValueError) as exc:
            raise FarmingError(str(exc)) from None

    def quote_duration(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
        action = str(parameters.get("action") or "")
        if action not in {"status", "work", "pause", "resume", "prepare_soil", "plant", "irrigate", "harvest"}:
            raise FarmingError("FARMING_ACTION_UNSUPPORTED")
        if action in {"status", "pause", "resume"}:
            return 0
        if action in {"work", "harvest"}:
            return WORK_MINUTES
        operation_id = parameters.get("extractor_id")
        if not isinstance(operation_id, str) or not operation_id:
            raise FarmingError("FARMING_OPERATION_NOT_AVAILABLE")
        with self.e._db() as db:
            operation = self._owned_operation_db(db, campaign_id, actor_id, action, operation_id)
            try:
                return CropLifecycleKernel(self.e).action_duration_db(
                    db, campaign_id, str(operation["resource_node_id"]), action
                )
            except (CropLifecycleError, TypeError, ValueError) as exc:
                raise FarmingError(str(exc)) from None

    @staticmethod
    def _inventory_qty_db(db: sqlite3.Connection, campaign_id: str, actor_id: str, item_id: str) -> float:
        row = db.execute(
            """SELECT qty FROM inventories
                 WHERE campaign_id=? AND owner_kind='character' AND owner_id=? AND item_id=?""",
            (campaign_id, actor_id, item_id),
        ).fetchone()
        return float(row["qty"]) if row is not None else 0.0

    def _operate(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        action = str(parameters["action"])
        operation_id = str(parameters["extractor_id"])
        execution_key = str(parameters.get("_server_execution_key") or "")
        if not execution_key:
            raise FarmingError("FARMING_EXECUTION_KEY_REQUIRED")
        request = {"actor_id": actor_id, "action": action, "operation_id": operation_id}
        request_digest = self._digest(request)
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json FROM player_farming_executions
                     WHERE campaign_id=? AND execution_key=?""",
                (campaign_id, execution_key),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise FarmingError("FARMING_IDEMPOTENCY_CONFLICT")
                result = self.e._loads(prior["result_json"])
                result["idempotent_replay"] = True
                return result
            operation = self._owned_operation_db(db, campaign_id, actor_id, action, operation_id)
            if action in {"pause", "resume"}:
                changed = EconomyKernel(self.e).set_production_active_db(
                    db, campaign_id, asset_kind="extractor", asset_id=operation_id,
                    owner_kind="character", owner_id=actor_id,
                    location_id=self._actor_location_db(db, campaign_id, actor_id),
                    active=action == "resume",
                )
                revision = (
                    self.e._next_revision(db, campaign_id) if changed["changed"] else
                    int(db.execute("SELECT revision FROM campaigns WHERE id=?", (campaign_id,)).fetchone()[0])
                )
                if changed["changed"]:
                    self.e._insert_event(
                        db, campaign_id, revision, "player_farming_control",
                        "A character changed their extractor's operating state.",
                        actor_id=actor_id, payload={"extractor_id": operation_id, "active": changed["active"]},
                        sensitivity="PRIVATE", scope_type="ENTITY",
                        principal_kind="character", principal_id=actor_id,
                    )
                result = {"action": action, "extractor_id": operation_id,
                          "active": changed["active"], "changed": changed["changed"],
                          "duration_minutes": 0, "revision": revision, "idempotent_replay": False}
                db.execute(
                    "INSERT INTO player_farming_executions(campaign_id,execution_key,request_digest,result_json,created_at) "
                    "VALUES(?,?,?,?,?)",
                    (campaign_id, execution_key, request_digest, self.e._dumps(result), self.e._now()),
                )
                return result
            if action in {"prepare_soil", "plant", "irrigate"}:
                crop = CropLifecycleKernel(self.e)
                node_id = str(operation["resource_node_id"])
                try:
                    _node, profile, _cycle = crop.assert_action_ready_db(
                        db, campaign_id, node_id, owner_kind="character", owner_id=actor_id,
                        action=action, when=self._world_time_db(db, campaign_id), before_action=True,
                    )
                    duration = crop.action_duration_db(db, campaign_id, node_id, action)
                except (CropLifecycleError, TypeError, ValueError) as exc:
                    raise FarmingError(str(exc)) from None
                economy = EconomyKernel(self.e)
                consumed: list[dict[str, Any]] = []
                if action == "plant":
                    item_id, qty = str(profile["seed_item_id"]), float(profile["seed_qty"])
                    if economy._inventory_qty_db(db, campaign_id, "character", actor_id, item_id) + 1e-9 < qty:
                        raise FarmingError("CROP_SEED_REQUIRED")
                elif action == "irrigate":
                    item_id, qty = str(profile["water_item_id"]), float(profile["water_qty"])
                    if economy._inventory_qty_db(db, campaign_id, "character", actor_id, item_id) + 1e-9 < qty:
                        raise FarmingError("CROP_WATER_REQUIRED")
                simulation = SimulationKernel(self.e).advance_db(
                    db, campaign_id, duration, reason=f"player farming {action}"
                )
                operation_after = self._owned_operation_db(db, campaign_id, actor_id, action, operation_id)
                self._require_same_operation(operation, operation_after)
                when = self._world_time_db(db, campaign_id)
                try:
                    _node, profile, _cycle = crop.assert_action_ready_db(
                        db, campaign_id, node_id, owner_kind="character", owner_id=actor_id,
                        action=action, when=when,
                    )
                    if action == "prepare_soil":
                        crop_state = crop.prepare_soil_db(
                            db, campaign_id, node_id, owner_kind="character", owner_id=actor_id,
                            extractor_id=operation_id, when=when,
                        )
                    else:
                        item_id = str(profile["seed_item_id"] if action == "plant" else profile["water_item_id"])
                        qty = float(profile["seed_qty"] if action == "plant" else profile["water_qty"])
                        if economy._inventory_qty_db(db, campaign_id, "character", actor_id, item_id) + 1e-9 < qty:
                            raise FarmingError("CROP_SEED_REQUIRED" if action == "plant" else "CROP_WATER_REQUIRED")
                        inventory_after = economy._adjust_inventory_db(
                            db, campaign_id, "character", actor_id, item_id, -qty
                        )
                        consumed.append({"item_id": item_id, "qty": qty, "inventory_after": inventory_after})
                        crop_state = (
                            crop.plant_db(
                                db, campaign_id, node_id, owner_kind="character", owner_id=actor_id, when=when
                            )
                            if action == "plant"
                            else crop.irrigate_db(
                                db, campaign_id, node_id, owner_kind="character", owner_id=actor_id, when=when
                            )
                        )
                except (CropLifecycleError, TypeError, ValueError) as exc:
                    raise FarmingError(str(exc)) from None
                revision = self.e._next_revision(db, campaign_id)
                self.e._insert_event(
                    db, campaign_id, revision, "player_crop_lifecycle",
                    "A character advanced an owned crop cycle.", actor_id=actor_id,
                    payload={"action": action, "extractor_id": operation_id,
                             "resource_node_id": node_id, "cycle_no": crop_state["cycle_no"]},
                    world_time_override=when.isoformat(), sensitivity="PRIVATE", scope_type="ENTITY",
                    principal_kind="character", principal_id=actor_id,
                )
                simulation_tally = simulation.get("simulation")
                simulation_tally = simulation_tally if isinstance(simulation_tally, Mapping) else {}
                result = {
                    "action": action, "extractor_id": operation_id, "resource_node_id": node_id,
                    "duration_minutes": duration, "world_time": when.isoformat(), "revision": revision,
                    "consumed": consumed, "crop": crop_state,
                    "simulation": {key: simulation_tally.get(key, 0) for key in ("economy_extraction", "stock")},
                    "idempotent_replay": False,
                }
                db.execute(
                    "INSERT INTO player_farming_executions(campaign_id,execution_key,request_digest,result_json,created_at) "
                    "VALUES(?,?,?,?,?)",
                    (campaign_id, execution_key, request_digest, self.e._dumps(result), self.e._now()),
                )
                return result
            item_id = str(operation["item_id"])
            try:
                operation_crop_profile = CropLifecycleKernel.profile_from_node(
                    self.e, operation
                )
            except (CropLifecycleError, TypeError, ValueError) as exc:
                raise FarmingError(str(exc)) from None
            explicit_crop_work = bool(
                operation_crop_profile is not None
                and action in {"work", "harvest"}
            )
            before = {
                "node_qty": float(operation["qty"]),
                "inventory_qty": self._inventory_qty_db(db, campaign_id, actor_id, item_id),
            }

            simulation = SimulationKernel(self.e).advance_db(
                db, campaign_id, WORK_MINUTES, reason=f"player farming {action}"
            )
            # Revalidate after the simulation, because its cascades are allowed to
            # move/incapacitate an actor or alter the selected operation.
            operation_after = self._owned_operation_db(db, campaign_id, actor_id, action, operation_id)
            self._require_same_operation(operation, operation_after)
            world_time = str(db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"])
            explicit_extraction: dict[str, Any] | None = None
            if explicit_crop_work:
                when = self._world_time_db(db, campaign_id)
                crop = CropLifecycleKernel(self.e)
                try:
                    crop.assert_action_ready_db(
                        db, campaign_id, str(operation_after["resource_node_id"]),
                        owner_kind="character", owner_id=actor_id,
                        action=action, when=when,
                    )
                except (CropLifecycleError, TypeError, ValueError) as exc:
                    raise FarmingError(str(exc)) from None
                revision = int(
                    db.execute(
                        "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()["revision"]
                )

                def emit_extraction(
                    event_type: str,
                    summary: str,
                    payload: dict[str, Any],
                    region: str | None,
                    event_when: datetime,
                ) -> None:
                    self.e._insert_event(
                        db, campaign_id, revision, event_type, summary,
                        region=region, payload=payload,
                        world_time_override=event_when.isoformat(),
                    )

                try:
                    explicit_extraction = EconomyKernel(
                        self.e
                    ).extract_character_crop_work_db(
                        db, campaign_id, revision, when,
                        extractor_id=operation_id,
                        owner_id=actor_id,
                        location_id=str(operation_after["location_id"]),
                        worked_minutes=WORK_MINUTES,
                        emit=emit_extraction,
                    )
                except (CropLifecycleError, TypeError, ValueError) as exc:
                    raise FarmingError(str(exc)) from None
                if not bool(explicit_extraction.get("extracted")):
                    raise FarmingError("CROP_HARVEST_PRODUCED_NO_OUTPUT")
                operation_after = self._owned_operation_db(
                    db, campaign_id, actor_id, action, operation_id
                )
            after_node = float(operation_after["qty"])
            after_inventory = self._inventory_qty_db(db, campaign_id, actor_id, str(operation_after["item_id"]))
            result = {
                "action": action, "extractor_id": operation_id,
                "resource_node_id": str(operation_after["resource_node_id"]),
                "item_id": str(operation_after["item_id"]),
                "stock_before": before["node_qty"], "stock_after": after_node,
                "inventory_before": before["inventory_qty"], "inventory_after": after_inventory,
            }
            if explicit_extraction is not None:
                result["extraction"] = explicit_extraction
            try:
                crop_profile = CropLifecycleKernel.profile_from_node(self.e, operation_after)
                if crop_profile is not None:
                    result["crop"] = CropLifecycleKernel(self.e).project_db(
                        db, campaign_id, str(operation_after["resource_node_id"]),
                        owner_kind="character", owner_id=actor_id,
                        when=self._world_time_db(db, campaign_id),
                    )
            except (CropLifecycleError, TypeError, ValueError) as exc:
                raise FarmingError(str(exc)) from None
            simulation_tally = simulation.get("simulation")
            simulation_tally = simulation_tally if isinstance(simulation_tally, Mapping) else {}
            extraction_count = int(bool(explicit_extraction))
            result.update({
                "duration_minutes": WORK_MINUTES,
                "world_time": world_time,
                "simulation": {
                    key: (
                        simulation_tally.get(key, 0) + extraction_count
                        if key == "economy_extraction" else
                        simulation_tally.get(key, 0)
                    )
                    for key in ("economy_extraction", "economy_production", "stock")
                },
                "idempotent_replay": False,
            })
            db.execute(
                """INSERT INTO player_farming_executions(campaign_id,execution_key,request_digest,result_json,created_at)
                     VALUES(?,?,?,?,?)""",
                (campaign_id, execution_key, request_digest, self.e._dumps(result), self.e._now()),
            )
            return result

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise FarmingError("FARMING_CHARACTER_REQUIRED")
        action = str(payload.get("action") or "")
        if action == "status":
            return self.options_for_actor(campaign_id, actor_id)
        if action in {"work", "pause", "resume", "prepare_soil", "plant", "irrigate", "harvest"}:
            return self._operate(campaign_id, actor_id, payload)
        raise FarmingError("FARMING_ACTION_UNSUPPORTED")


def _resolve(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    if actor_kind != "character" or not actor_id:
        raise ValueError("farming action is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerFarmingKernel(engine).validate_references_db(db, campaign_id, actor_id, canonical)
    return canonical


def _quote(engine: Any, campaign_id: str, _actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> int:
    return PlayerFarmingKernel(engine).quote_duration(campaign_id, actor_id, parameters)


def _execute(engine: Any, campaign_id: str, actor_kind: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    return PlayerFarmingKernel(engine).dispatch(campaign_id, actor_kind=actor_kind, actor_id=actor_id, payload=parameters)


def _project(engine: Any, campaign_id: str, actor_kind: str, actor_id: str) -> dict[str, Any]:
    if actor_kind != "character" or not actor_id:
        raise ValueError("farming projection requires a character")
    return PlayerFarmingKernel(engine).options_for_actor(campaign_id, actor_id)


FARMING_PROVIDER = PublicActionProvider(
    capability_id="player.farming.interact",
    version=FARMING_PROVIDER_VERSION,
    domain="economy_finite_resource_production",
    mode="SIMULATED",
    contract_type=FarmingContract,
    reference_resolver_name="player.farming.resolve",
    time_quote_name="player.farming.quote",
    executor_name="player.farming.execute",
    context_projection_name="player.farming.project",
    reference_resolver=_resolve,
    time_quote=_quote,
    executor=_execute,
    context_projector=_project,
    discovery=DiscoveryProjection(
        description="Inspect and run local character-owned finite extractors, including explicitly authored crop cycles.",
        discovery="status lists visible local owned extractors opted into farm_public_action_enabled and returns only their server-derived available actions.",
        projection="Return local owned stocks, crop phase, recorded field hazards, lost_qty and current weather when present. Do not infer losses from the forecast.",
        time="status and pause/resume take zero minutes; work/harvest take 60 minutes; authored crop preparation, planting, and irrigation durations are bounded server values.",
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=893,
    write_domains=("resource_nodes", "inventories", "economy_extractors", "economy_crop_cycles", "economy_crop_damage", "economy_producers", "world_time", "events"),
    metadata={"discovery_entry_actions": ["status"]},
)


__all__ = ["FARMING_PROVIDER", "FARMING_PROVIDER_VERSION", "FARMING_SCHEMA", "FarmingContract", "FarmingError", "PlayerFarmingKernel"]
