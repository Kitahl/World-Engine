"""Bounded autonomous stock-target control for existing economy producers.

This module owns policy and decision state only.  EconomyKernel remains the
sole owner of recipe input/output mutations and elapsed production credit.  A
policy may change the rate of one already-authored, NPC-owned producer through
Economy's compare-and-set rate seam; it never writes ``inventories``.

The supported ``producer_clock`` recipe contract is deliberately narrower than
general NPC crafting.  It models an authored station/process that advances on
the existing economy clock.  It does not reserve an NPC's exclusive labour.
The controller therefore refuses to start while the NPC is busy and stops at
the next hourly policy boundary if another commitment appears.  Generic
storage transfers remain unsupported until a canonical timed/reserved transfer
owner exists.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .economy import EconomyKernel
from .item_policies import ItemPolicyKernel
from .npc_life import NpcLifeKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


ITEM_STRATEGY_VERSION = "WE-ITEM-STRATEGY-1.0"
AUTONOMOUS_CRAFTING_CONTRACT = "WE-AUTONOMOUS-CRAFTING-1.0"
MAX_POLICIES_PER_BOUNDARY = 64
MAX_CADENCE_HOURS = 24
MAX_RATE = 1_000.0
EPSILON = 1e-9


ITEM_STRATEGY_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS item_strategy_production_policies (
    campaign_id TEXT NOT NULL,
    policy_id TEXT NOT NULL,
    npc_id TEXT NOT NULL,
    producer_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    target_qty REAL NOT NULL CHECK(target_qty > 0),
    reorder_point REAL NOT NULL CHECK(reorder_point >= 0),
    active_batches_per_day REAL NOT NULL CHECK(active_batches_per_day > 0),
    cadence_hours INTEGER NOT NULL CHECK(cadence_hours BETWEEN 1 AND 24),
    next_due_world_time TEXT NOT NULL,
    last_processed_world_time TEXT,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    managed_rate REAL NOT NULL DEFAULT 0 CHECK(managed_rate >= 0),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
    last_decision TEXT,
    last_receipt_json TEXT NOT NULL DEFAULT '{}',
    policy_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,policy_id),
    UNIQUE(campaign_id,producer_id),
    FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,producer_id) REFERENCES economy_producers(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,item_id) REFERENCES item_defs(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_item_strategy_production_due
    ON item_strategy_production_policies(
        campaign_id,enabled,next_due_world_time,policy_id
    );
"""


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ValueError("item strategy timestamps must be timezone-aware")
    return result.astimezone(timezone.utc)


def _digest(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(
        dict(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ItemStrategyKernel:
    """Control finite NPC stock targets through canonical Economy production."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine
        self.economy = EconomyKernel(engine)
        self.profiles = ItemPolicyKernel(engine)
        self.npc_life = NpcLifeKernel(engine)

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        statement = ""
        for line in ITEM_STRATEGY_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise sqlite3.OperationalError("incomplete item strategy schema")

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} must be a text identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a canonical identifier") from exc

    @staticmethod
    def _number(
        value: Any,
        field: str,
        *,
        minimum: float = 0.0,
        maximum: float = 1_000_000_000.0,
        positive: bool = False,
    ) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{field} must be finite numeric data")
        result = float(value)
        if (
            not math.isfinite(result)
            or result < minimum
            or (positive and result <= minimum)
        ):
            comparison = "greater than" if positive else "at least"
            raise ValueError(f"{field} must be finite and {comparison} {minimum:g}")
        if result > maximum:
            raise ValueError(f"{field} must not exceed {maximum:g}")
        return result

    @staticmethod
    def _next_grid_after(value: datetime, cadence_hours: int) -> datetime:
        """Return the next absolute UTC cadence grid instant, strictly later."""

        value = _utc(value)
        interval = cadence_hours * 3600
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        elapsed = (value - epoch).total_seconds()
        slot = math.floor(elapsed / interval) + 1
        return epoch + timedelta(seconds=slot * interval)

    def _campaign_time_db(self, db: sqlite3.Connection, campaign_id: str) -> datetime:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return _utc(str(row["world_time"]))

    @staticmethod
    def _short_strings(value: Any, field: str) -> list[str]:
        if isinstance(value, (str, bytes)) or not isinstance(value, list):
            raise TypeError(f"{field} must be an array")
        if len(value) > 32:
            raise ValueError(f"{field} must contain at most 32 values")
        result: set[str] = set()
        for item in value:
            if not isinstance(item, str) or not item or len(item) > 80:
                raise ValueError(f"{field} entries must be short identifiers")
            result.add(item)
        return sorted(result)

    @staticmethod
    def _counts(value: Any, field: str) -> dict[str, int]:
        if not isinstance(value, Mapping) or len(value) > 32:
            raise ValueError(f"{field} must be an object of at most 32 counts")
        result: dict[str, int] = {}
        for key, count in value.items():
            if not isinstance(key, str) or not key or len(key) > 80:
                raise ValueError(f"{field} keys must be short identifiers")
            if (
                isinstance(count, bool)
                or not isinstance(count, int)
                or not 1 <= count <= 16
            ):
                raise ValueError(f"{field} values must be integers 1..16")
            result[key] = count
        return dict(sorted(result.items()))

    def _crafting_contract(self, recipe: Mapping[str, Any]) -> dict[str, Any]:
        metadata = self.e._loads(recipe["metadata_json"] or "{}")
        if not isinstance(metadata, Mapping):
            raise TypeError("recipe metadata must be an object")
        raw = metadata.get("autonomous_crafting")
        if not isinstance(raw, Mapping) or set(raw) != {
            "contract",
            "work_mode",
            "required_body_tags",
            "required_manipulators",
        }:
            raise ValueError("recipe requires an explicit autonomous_crafting contract")
        if raw["contract"] != AUTONOMOUS_CRAFTING_CONTRACT:
            raise ValueError("unsupported autonomous_crafting contract")
        if raw["work_mode"] != "producer_clock":
            raise ValueError("autonomous crafting requires producer_clock work mode")
        body_tags = self._short_strings(
            raw["required_body_tags"],
            "autonomous_crafting.required_body_tags",
        )
        manipulators = self._counts(
            raw["required_manipulators"],
            "autonomous_crafting.required_manipulators",
        )
        if not body_tags and not manipulators:
            raise ValueError(
                "autonomous_crafting must declare a body or manipulator requirement"
            )
        return {
            "contract": AUTONOMOUS_CRAFTING_CONTRACT,
            "work_mode": "producer_clock",
            "required_body_tags": body_tags,
            "required_manipulators": manipulators,
        }

    def _compatible_profile_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        contract: Mapping[str, Any],
    ) -> dict[str, Any]:
        profile = self.profiles.get_item_actor_profile_db(
            db, campaign_id, "npc", npc_id
        )
        if profile is None or not profile["enabled"]:
            raise ValueError(
                "NPC production strategy requires an enabled actor profile"
            )
        available_tags = {str(value) for value in profile["body_tags"]}
        required_tags = {str(value) for value in contract["required_body_tags"]}
        if not required_tags.issubset(available_tags):
            raise ValueError("NPC body profile is incompatible with the recipe")
        available_manipulators = profile["manipulators"]
        for key, count in contract["required_manipulators"].items():
            if int(available_manipulators.get(key, 0)) < int(count):
                raise ValueError("NPC manipulators are incompatible with the recipe")
        return profile

    def _station_available_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        station_tag: str | None,
    ) -> str | None:
        if not station_tag:
            return None
        rows = db.execute(
            """SELECT id,state_json FROM town_services
               WHERE campaign_id=? AND location_id=? AND kind=? ORDER BY id LIMIT 65""",
            (campaign_id, location_id, station_tag),
        ).fetchall()
        if len(rows) > 64:
            raise ValueError("local production station search exceeded its bound")
        for row in rows:
            state = self.e._loads(row["state_json"] or "{}")
            if isinstance(state, Mapping) and state.get("active", True) is not False:
                return str(row["id"])
        raise ValueError("required production station is unavailable")

    def _recipe_inputs(self, recipe: Mapping[str, Any]) -> dict[str, float]:
        raw = self.e._loads(recipe["inputs_json"] or "{}")
        if not isinstance(raw, Mapping) or not raw or len(raw) > 32:
            raise ValueError(
                "autonomous recipe inputs must be an object of 1..32 items"
            )
        result: dict[str, float] = {}
        for item_id, quantity in raw.items():
            clean_item = self._id(item_id, "recipe input item_id")
            result[clean_item] = self._number(
                quantity,
                f"recipe input {clean_item}",
                positive=True,
            )
        return dict(sorted(result.items()))

    def _opportunity_costs_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        location_id: str,
        inputs: Mapping[str, float],
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        details: list[dict[str, Any]] = []
        known_total = 0.0
        all_known = True
        currencies: set[str] = set()
        for item_id, quantity in inputs.items():
            markets = db.execute(
                """SELECT m.id FROM economy_markets AS m
                   JOIN economy_market_items AS mi
                     ON mi.campaign_id=m.campaign_id AND mi.market_id=m.id
                  WHERE m.campaign_id=? AND m.location_id=?
                    AND m.visibility='public' AND m.active=1
                    AND mi.item_id=? AND mi.enabled=1
                  ORDER BY m.id LIMIT 64""",
                (campaign_id, location_id, item_id),
            ).fetchall()
            best: dict[str, Any] | None = None
            for market in markets:
                quote = self.economy._quote_db(
                    db, campaign_id, str(market["id"]), item_id
                )
                candidate = {
                    "market_id": str(market["id"]),
                    "currency_key": str(quote["currency_key"]),
                    "unit_price": float(quote["buy_price"]),
                }
                if best is None or (
                    candidate["currency_key"],
                    candidate["unit_price"],
                    candidate["market_id"],
                ) < (
                    best["currency_key"],
                    best["unit_price"],
                    best["market_id"],
                ):
                    best = candidate
            total = None if best is None else round(best["unit_price"] * quantity, 6)
            if total is None:
                all_known = False
            else:
                known_total += total
                currencies.add(str(best["currency_key"]))
            details.append(
                {
                    "item_id": item_id,
                    "quantity": quantity,
                    "quote": best,
                    "total": total,
                }
            )
        summary = (
            {"currency_key": next(iter(currencies)), "total": round(known_total, 6)}
            if all_known and len(currencies) == 1
            else None
        )
        return details, summary

    def _validate_definition_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        producer_id: str,
    ) -> tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row, dict[str, Any], dict[str, float]]:
        npc = db.execute(
            "SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, npc_id),
        ).fetchone()
        if npc is None:
            raise KeyError(f"unknown npc: {npc_id}")
        producer = db.execute(
            "SELECT * FROM economy_producers WHERE campaign_id=? AND id=?",
            (campaign_id, producer_id),
        ).fetchone()
        if producer is None:
            raise KeyError(f"unknown economy producer: {producer_id}")
        if str(producer["owner_kind"]) != "npc" or str(producer["owner_id"]) != npc_id:
            raise ValueError("production strategy requires an NPC-owned producer")
        if not bool(producer["active"]):
            raise ValueError("production strategy requires an active producer")
        if not npc["location"] or str(npc["location"]) != str(producer["location_id"]):
            raise ValueError("NPC and production station must share a location")
        recipe = db.execute(
            "SELECT * FROM recipes WHERE campaign_id=? AND id=?",
            (campaign_id, producer["recipe_id"]),
        ).fetchone()
        if recipe is None or not recipe["output_item_id"]:
            raise ValueError("producer recipe must have an output item")
        output_qty = self._number(
            recipe["output_qty"], "recipe output_qty", positive=True
        )
        contract = self._crafting_contract(recipe)
        self._compatible_profile_db(db, campaign_id, npc_id, contract)
        inputs = self._recipe_inputs(recipe)
        for item_id in [*inputs, str(recipe["output_item_id"])]:
            if (
                db.execute(
                    "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                    (campaign_id, item_id),
                ).fetchone()
                is None
            ):
                raise KeyError(f"unknown recipe item: {item_id}")
        # Force validation now; the value is returned through the recipe row.
        assert output_qty > 0
        return npc, producer, recipe, contract, inputs

    @staticmethod
    def _policy_document(
        *,
        policy_id: str,
        npc_id: str,
        producer_id: str,
        item_id: str,
        target_qty: float,
        reorder_point: float,
        active_batches_per_day: float,
        cadence_hours: int,
    ) -> dict[str, Any]:
        return {
            "contract": ITEM_STRATEGY_VERSION,
            "policy_id": policy_id,
            "npc_id": npc_id,
            "producer_id": producer_id,
            "item_id": item_id,
            "target_qty": target_qty,
            "reorder_point": reorder_point,
            "active_batches_per_day": active_batches_per_day,
            "cadence_hours": cadence_hours,
        }

    def configure_production_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        policy_id: str,
        npc_id: str,
        producer_id: str,
        *,
        target_qty: float,
        reorder_point: float,
        active_batches_per_day: float,
        cadence_hours: int = 1,
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Adopt one idle producer without mutating its stock or rate."""

        self.install_schema_db(db)
        campaign_id = self._id(campaign_id, "campaign_id")
        policy_id = self._id(policy_id, "policy_id")
        npc_id = self._id(npc_id, "npc_id")
        producer_id = self._id(producer_id, "producer_id")
        target_qty = self._number(target_qty, "target_qty", positive=True)
        reorder_point = self._number(reorder_point, "reorder_point")
        if reorder_point >= target_qty:
            raise ValueError("reorder_point must be less than target_qty")
        active_rate = self._number(
            active_batches_per_day,
            "active_batches_per_day",
            positive=True,
            maximum=MAX_RATE,
        )
        if isinstance(cadence_hours, bool) or not isinstance(cadence_hours, int):
            raise TypeError("cadence_hours must be an integer")
        if not 1 <= cadence_hours <= MAX_CADENCE_HOURS:
            raise ValueError(f"cadence_hours must be in 1..{MAX_CADENCE_HOURS}")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        _npc, producer, recipe, _contract, _inputs = self._validate_definition_db(
            db, campaign_id, npc_id, producer_id
        )
        item_id = str(recipe["output_item_id"])
        document = self._policy_document(
            policy_id=policy_id,
            npc_id=npc_id,
            producer_id=producer_id,
            item_id=item_id,
            target_qty=target_qty,
            reorder_point=reorder_point,
            active_batches_per_day=active_rate,
            cadence_hours=cadence_hours,
        )
        digest = _digest(document)
        old = db.execute(
            """SELECT * FROM item_strategy_production_policies
               WHERE campaign_id=? AND policy_id=?""",
            (campaign_id, policy_id),
        ).fetchone()
        if old is not None:
            if str(old["policy_digest"]) != digest or bool(old["enabled"]) != enabled:
                raise ValueError("item strategy policy configuration conflicts")
            result = self._decode_policy(old)
            result.update({"changed": False, "idempotent_replay": True})
            return result
        if abs(float(producer["batches_per_day"])) > EPSILON:
            raise ValueError("production strategy can adopt only an idle producer")
        if abs(float(producer["work_credit"])) > EPSILON:
            raise ValueError(
                "production strategy can adopt only a producer without accrued work"
            )
        collision = db.execute(
            """SELECT policy_id FROM item_strategy_production_policies
               WHERE campaign_id=? AND producer_id=?""",
            (campaign_id, producer_id),
        ).fetchone()
        if collision is not None:
            raise ValueError("economy producer already has an item strategy controller")
        world_time = self._campaign_time_db(db, campaign_id)
        now = self.e._now()
        next_due = self._next_grid_after(world_time, cadence_hours)
        db.execute(
            """INSERT INTO item_strategy_production_policies(
                   campaign_id,policy_id,npc_id,producer_id,item_id,target_qty,
                   reorder_point,active_batches_per_day,cadence_hours,
                   next_due_world_time,enabled,managed_rate,policy_digest,
                   created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                policy_id,
                npc_id,
                producer_id,
                item_id,
                target_qty,
                reorder_point,
                active_rate,
                cadence_hours,
                next_due.isoformat(),
                int(enabled),
                0.0,
                digest,
                now,
                now,
            ),
        )
        row = db.execute(
            """SELECT * FROM item_strategy_production_policies
               WHERE campaign_id=? AND policy_id=?""",
            (campaign_id, policy_id),
        ).fetchone()
        assert row is not None
        result = self._decode_policy(row)
        result.update({"changed": True, "idempotent_replay": False})
        return result

    def configure_production(
        self,
        campaign_id: str,
        policy_id: str,
        npc_id: str,
        producer_id: str,
        *,
        target_qty: float,
        reorder_point: float,
        active_batches_per_day: float,
        cadence_hours: int = 1,
        enabled: bool = True,
    ) -> dict[str, Any]:
        with self.e._write_db() as db:
            result = self.configure_production_db(
                db,
                campaign_id,
                policy_id,
                npc_id,
                producer_id,
                target_qty=target_qty,
                reorder_point=reorder_point,
                active_batches_per_day=active_batches_per_day,
                cadence_hours=cadence_hours,
                enabled=enabled,
            )
            if result["changed"]:
                revision = self.e._next_revision(db, result["campaign_id"])
                when = self._campaign_time_db(db, result["campaign_id"])
                self.e._insert_event(
                    db,
                    result["campaign_id"],
                    revision,
                    "item_strategy_production_configured",
                    "Autonomous production stock target configured",
                    region=None,
                    actor_id=result["npc_id"],
                    payload={
                        "policy_id": result["policy_id"],
                        "producer_id": result["producer_id"],
                        "item_id": result["item_id"],
                        "version": ITEM_STRATEGY_VERSION,
                    },
                    world_time_override=when.isoformat(),
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind="npc",
                    principal_id=result["npc_id"],
                )
                result["revision"] = revision
            return result

    def _decode_policy(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "campaign_id": str(row["campaign_id"]),
            "policy_id": str(row["policy_id"]),
            "npc_id": str(row["npc_id"]),
            "producer_id": str(row["producer_id"]),
            "item_id": str(row["item_id"]),
            "target_qty": float(row["target_qty"]),
            "reorder_point": float(row["reorder_point"]),
            "active_batches_per_day": float(row["active_batches_per_day"]),
            "cadence_hours": int(row["cadence_hours"]),
            "next_due_world_time": str(row["next_due_world_time"]),
            "last_processed_world_time": row["last_processed_world_time"],
            "enabled": bool(row["enabled"]),
            "managed_rate": float(row["managed_rate"]),
            "attempt_count": int(row["attempt_count"]),
            "last_decision": row["last_decision"],
            "last_receipt": self.e._loads(row["last_receipt_json"] or "{}"),
        }

    def _existing_owner_refs_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        item_id: str,
    ) -> dict[str, Any]:
        consumption: list[str] = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_need_policies'"
        ).fetchone():
            for row in db.execute(
                """SELECT id,options_json FROM item_need_policies
                   WHERE campaign_id=? AND npc_id=? AND enabled=1 ORDER BY id LIMIT 64""",
                (campaign_id, npc_id),
            ).fetchall():
                options = self.e._loads(row["options_json"] or "[]")
                if isinstance(options, list) and any(
                    isinstance(option, Mapping)
                    and str(option.get("item_id")) == item_id
                    for option in options
                ):
                    consumption.append(str(row["id"]))
        restock: list[dict[str, Any]] = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_logistics_targets'"
        ).fetchone():
            rows = db.execute(
                """SELECT t.id,o.status FROM item_logistics_targets AS t
                   LEFT JOIN item_logistics_orders AS o
                     ON o.campaign_id=t.campaign_id AND o.target_id=t.id
                  WHERE t.campaign_id=? AND t.owner_kind='npc' AND t.owner_id=?
                    AND t.item_id=? AND t.enabled=1 ORDER BY t.id LIMIT 64""",
                (campaign_id, npc_id, item_id),
            ).fetchall()
            restock = [
                {"target_id": str(row["id"]), "order_status": row["status"]}
                for row in rows
            ]
        maintenance: list[str] = []
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_maintenance_policies'"
        ).fetchone():
            maintenance = [
                str(row["policy_id"])
                for row in db.execute(
                    """SELECT policy_id FROM item_maintenance_policies
                       WHERE campaign_id=? AND npc_id=? AND enabled=1
                       ORDER BY policy_id LIMIT 64""",
                    (campaign_id, npc_id),
                ).fetchall()
            ]
        return {
            "consumption_policy_ids": consumption,
            "restock_targets": restock,
            "maintenance_policy_ids": maintenance,
            "storage": {
                "available": False,
                "reason": "no_canonical_timed_storage_transfer_owner",
            },
        }

    def _runtime_blocker_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        policy: sqlite3.Row,
        producer: sqlite3.Row,
        npc: sqlite3.Row,
        recipe: sqlite3.Row,
        contract: Mapping[str, Any],
        inputs: Mapping[str, float],
        when: datetime,
    ) -> tuple[str | None, str | None, dict[str, float]]:
        if contract.get("contract") != AUTONOMOUS_CRAFTING_CONTRACT or not inputs:
            return "recipe_contract_invalid", None, {}
        if str(npc["status"]) != "alive" or float(npc["hp"]) <= 0:
            return "actor_unavailable", None, {}
        if not npc["location"] or str(npc["location"]) != str(producer["location_id"]):
            return "actor_location_changed", None, {}
        if not bool(producer["active"]):
            return "producer_inactive", None, {}
        economy_config = self.economy._config_db(db, campaign_id)
        if not bool(economy_config["enabled"]) or not bool(
            economy_config["production_enabled"]
        ):
            return "economy_production_disabled", None, {}
        if str(producer["owner_kind"]) != "npc" or str(producer["owner_id"]) != str(
            policy["npc_id"]
        ):
            return "producer_owner_changed", None, {}
        if str(producer["recipe_id"]) != str(recipe["id"]):
            return "producer_recipe_changed", None, {}
        if (
            abs(float(producer["batches_per_day"]) - float(policy["managed_rate"]))
            > EPSILON
        ):
            return "conflicting_rate_controller", None, {}
        try:
            self._compatible_profile_db(
                db, campaign_id, str(policy["npc_id"]), contract
            )
        except (KeyError, TypeError, ValueError):
            return "profile_incompatible", None, {}
        try:
            station_id = self._station_available_db(
                db,
                campaign_id,
                str(producer["location_id"]),
                str(recipe["station_tag"]) if recipe["station_tag"] else None,
            )
        except (KeyError, TypeError, ValueError):
            return "station_unavailable", None, {}
        busy_through = self.npc_life._npc_activity_busy_through_db(
            db, campaign_id, str(policy["npc_id"])
        )
        if busy_through and _utc(busy_through) > when:
            return "actor_committed", station_id, {}
        if db.execute(
            """SELECT 1 FROM equipment_maintenance_jobs
               WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?
                 AND status IN ('active','interrupted') LIMIT 1""",
            (campaign_id, policy["npc_id"]),
        ).fetchone():
            return "actor_in_maintenance", station_id, {}
        available: dict[str, float] = {}
        for item_id in inputs:
            balance = self.economy._inventory_qty_db(
                db, campaign_id, "npc", str(policy["npc_id"]), item_id
            )
            try:
                from .equipment import EquipmentKernel

                balance = float(
                    EquipmentKernel(self.e).physical_item_balance_db(
                        db,
                        campaign_id,
                        "npc",
                        str(policy["npc_id"]),
                        item_id,
                    )["available"]
                )
            except sqlite3.OperationalError:
                pass
            available[item_id] = balance
        if any(
            available[item_id] + EPSILON < quantity
            for item_id, quantity in inputs.items()
        ):
            return "inputs_unavailable", station_id, available
        try:
            from .item_constraints import validate_inventory_quantity_db

            output_item_id = str(recipe["output_item_id"])
            output_qty = self._number(
                recipe["output_qty"], "recipe output_qty", positive=True
            )
            output_stock = self.economy._inventory_qty_db(
                db,
                campaign_id,
                "npc",
                str(policy["npc_id"]),
                output_item_id,
            )
            validate_inventory_quantity_db(
                self.e,
                db,
                campaign_id,
                "npc",
                str(policy["npc_id"]),
                output_item_id,
                output_stock + output_qty,
            )
        except ValueError:
            return "output_capacity_unavailable", station_id, available
        return None, station_id, available

    def plan_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        policy_id: str,
        when: datetime,
    ) -> dict[str, Any]:
        """Return one stale-detectable production decision without mutation."""

        campaign_id = self._id(campaign_id, "campaign_id")
        policy_id = self._id(policy_id, "policy_id")
        when = _utc(when)
        policy = db.execute(
            """SELECT * FROM item_strategy_production_policies
               WHERE campaign_id=? AND policy_id=?""",
            (campaign_id, policy_id),
        ).fetchone()
        if policy is None:
            raise KeyError(f"unknown item strategy policy: {policy_id}")
        producer = db.execute(
            "SELECT * FROM economy_producers WHERE campaign_id=? AND id=?",
            (campaign_id, policy["producer_id"]),
        ).fetchone()
        if producer is None:
            raise RuntimeError("item strategy policy lost its economy producer")
        npc = db.execute(
            "SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, policy["npc_id"]),
        ).fetchone()
        if npc is None:
            raise RuntimeError("item strategy policy lost its NPC")
        recipe = db.execute(
            "SELECT * FROM recipes WHERE campaign_id=? AND id=?",
            (campaign_id, producer["recipe_id"]),
        ).fetchone()
        if recipe is None:
            raise RuntimeError("item strategy producer lost its recipe")
        try:
            contract = self._crafting_contract(recipe)
            inputs = self._recipe_inputs(recipe)
        except (TypeError, ValueError):
            contract = {
                "contract": None,
                "work_mode": None,
                "required_body_tags": [],
                "required_manipulators": {},
            }
            inputs = {}
        stock = self.economy._inventory_qty_db(
            db,
            campaign_id,
            "npc",
            str(policy["npc_id"]),
            str(policy["item_id"]),
        )
        current_rate = float(producer["batches_per_day"])
        blocker, station_id, available_inputs = self._runtime_blocker_db(
            db,
            campaign_id,
            policy,
            producer,
            npc,
            recipe,
            contract,
            inputs,
            when,
        )
        target = float(policy["target_qty"])
        reorder = float(policy["reorder_point"])
        configured_rate = float(policy["active_batches_per_day"])
        output_qty = self._number(
            recipe["output_qty"], "recipe output_qty", positive=True
        )
        desired_rate = current_rate
        decision = (
            "continue_production" if current_rate > EPSILON else "idle_hysteresis"
        )
        executable = False
        if not bool(policy["enabled"]):
            decision = "policy_disabled"
            desired_rate = current_rate
        elif blocker == "conflicting_rate_controller":
            decision = blocker
            desired_rate = current_rate
        elif blocker is not None:
            decision = blocker
            desired_rate = 0.0 if current_rate > EPSILON else current_rate
            executable = abs(desired_rate - current_rate) > EPSILON
        elif stock >= target - EPSILON:
            decision = "target_reached"
            desired_rate = 0.0
            executable = current_rate > EPSILON
        elif current_rate > EPSILON or stock <= reorder + EPSILON:
            shortfall_batches = max(0.0, (target - stock) / output_qty)
            interval_rate_cap = shortfall_batches * 24.0 / int(policy["cadence_hours"])
            desired_rate = min(configured_rate, interval_rate_cap)
            decision = (
                "start_production" if current_rate <= EPSILON else "continue_production"
            )
            executable = abs(desired_rate - current_rate) > EPSILON
        else:
            desired_rate = 0.0
            decision = "idle_hysteresis"
        costs, total_cost = self._opportunity_costs_db(
            db,
            campaign_id,
            str(producer["location_id"]),
            inputs,
        )
        facts = {
            "policy_id": policy_id,
            "policy_digest": str(policy["policy_digest"]),
            "npc_id": str(policy["npc_id"]),
            "npc_location": npc["location"],
            "npc_status": str(npc["status"]),
            "npc_hp": float(npc["hp"]),
            "producer_id": str(producer["id"]),
            "producer_owner_kind": str(producer["owner_kind"]),
            "producer_owner_id": str(producer["owner_id"]),
            "producer_location_id": str(producer["location_id"]),
            "producer_recipe_id": str(producer["recipe_id"]),
            "producer_active": bool(producer["active"]),
            "current_rate": current_rate,
            "managed_rate": float(policy["managed_rate"]),
            "work_credit": float(producer["work_credit"]),
            "item_id": str(policy["item_id"]),
            "stock": stock,
            "inputs": inputs,
            "available_inputs": available_inputs,
            "station_id": station_id,
            "recipe_contract": contract,
            "decision": decision,
            "desired_rate": desired_rate,
            "when": when.isoformat(),
        }
        return {
            "contract_version": ITEM_STRATEGY_VERSION,
            "campaign_id": campaign_id,
            "policy_id": policy_id,
            "actor": {"kind": "npc", "id": str(policy["npc_id"])},
            "producer_id": str(producer["id"]),
            "recipe_id": str(recipe["id"]),
            "item_id": str(policy["item_id"]),
            "stock": stock,
            "target_qty": target,
            "reorder_point": reorder,
            "decision": decision,
            "blocker": blocker,
            "expected_rate": current_rate,
            "desired_rate": desired_rate,
            "executable": executable,
            "input_costs": costs,
            "input_opportunity_cost": total_cost,
            "estimated_cycle_minutes": round(1440.0 / max(desired_rate, EPSILON), 6)
            if desired_rate > EPSILON
            else None,
            "owner_call": (
                {
                    "kernel": "EconomyKernel",
                    "method": "set_producer_rate_db",
                    "producer_id": str(producer["id"]),
                    "expected_rate": current_rate,
                    "new_rate": desired_rate,
                    "effective_world_time": when.isoformat(),
                }
                if executable
                else None
            ),
            "existing_owner_refs": self._existing_owner_refs_db(
                db,
                campaign_id,
                str(policy["npc_id"]),
                str(policy["item_id"]),
            ),
            "plan_digest": _digest(facts),
            "facts": facts,
        }

    def execute_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        plan: Mapping[str, Any],
        *,
        revision: int,
        when: datetime,
        emit: Callable[..., None] | None = None,
    ) -> dict[str, Any]:
        """Revalidate and apply one rate decision through the Economy owner."""

        if not isinstance(plan, Mapping):
            raise TypeError("item strategy plan must be an object")
        policy_id = self._id(plan.get("policy_id"), "plan.policy_id")
        current = self.plan_db(db, campaign_id, policy_id, when)
        if plan.get("plan_digest") != current["plan_digest"]:
            raise ValueError("ITEM_STRATEGY_STALE_PLAN")
        policy = db.execute(
            """SELECT * FROM item_strategy_production_policies
               WHERE campaign_id=? AND policy_id=?""",
            (campaign_id, policy_id),
        ).fetchone()
        assert policy is not None
        changed = False
        next_managed_rate = float(policy["managed_rate"])
        if current["executable"]:
            producer = db.execute(
                "SELECT * FROM economy_producers WHERE campaign_id=? AND id=?",
                (campaign_id, current["producer_id"]),
            ).fetchone()
            assert producer is not None
            if float(current["desired_rate"]) > EPSILON and _utc(
                str(producer["last_processed_world_time"])
            ) != _utc(when):
                raise ValueError("ITEM_STRATEGY_PRODUCTION_NOT_SETTLED")
            self.economy.set_producer_rate_db(
                db,
                campaign_id,
                current["producer_id"],
                expected_location_id=str(producer["location_id"]),
                expected_owner_kind="npc",
                expected_owner_id=str(policy["npc_id"]),
                expected_rate=float(current["expected_rate"]),
                new_rate=float(current["desired_rate"]),
                revision=int(revision),
                effective_world_time=_utc(when),
                emit=emit,
            )
            changed = True
            next_managed_rate = float(current["desired_rate"])
        receipt = {
            "contract_version": ITEM_STRATEGY_VERSION,
            "policy_id": policy_id,
            "producer_id": current["producer_id"],
            "decision": current["decision"],
            "blocker": current["blocker"],
            "previous_rate": float(current["expected_rate"]),
            "managed_rate": next_managed_rate,
            "stock": float(current["stock"]),
            "revision": int(revision),
            "world_time": _utc(when).isoformat(),
            "changed": changed,
        }
        db.execute(
            """UPDATE item_strategy_production_policies
               SET managed_rate=?,attempt_count=attempt_count+1,last_decision=?,
                   last_receipt_json=?,updated_at=?
               WHERE campaign_id=? AND policy_id=?""",
            (
                next_managed_rate,
                current["decision"],
                self.e._dumps(receipt),
                self.e._now(),
                campaign_id,
                policy_id,
            ),
        )
        if changed:
            self.e._insert_event(
                db,
                campaign_id,
                int(revision),
                "item_strategy_production_rate_changed",
                "Autonomous production rate changed",
                region=str(current["facts"]["producer_location_id"]),
                actor_id=str(policy["npc_id"]),
                payload=receipt,
                world_time_override=_utc(when).isoformat(),
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="npc",
                principal_id=str(policy["npc_id"]),
            )
        return receipt

    def step_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        when: datetime,
        *,
        limit: int = MAX_POLICIES_PER_BOUNDARY,
        emit: Callable[..., None] | None = None,
    ) -> dict[str, int]:
        """Process due policies once; overflow is deferred to the next hour."""

        when = _utc(when)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        if not 1 <= limit <= MAX_POLICIES_PER_BOUNDARY:
            raise ValueError(f"limit must be in 1..{MAX_POLICIES_PER_BOUNDARY}")
        rows = db.execute(
            """SELECT policy_id,producer_id,cadence_hours FROM item_strategy_production_policies
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?
               ORDER BY next_due_world_time,last_processed_world_time,policy_id
               LIMIT ?""",
            (campaign_id, when.isoformat(), limit),
        ).fetchall()
        # Settle only due, policy-owned producers at the old rate before
        # observing stock or changing a managed rate. Economy's later step at
        # this exact timestamp is a no-op. Unrelated producers retain their own
        # production clocks until Economy's canonical boundary step.
        for producer_id in sorted({str(row["producer_id"]) for row in rows}):
            self.economy._producer_step_db(
                db,
                campaign_id,
                int(revision),
                when,
                emit,
                producer_id=producer_id,
            )
        tally = {
            "policies_processed": 0,
            "rates_changed": 0,
            "production_started": 0,
            "production_idled": 0,
            "production_continued": 0,
            "blocked": 0,
            "deferred": 0,
        }
        for row in rows:
            policy_id = str(row["policy_id"])
            savepoint = "item_strategy_policy"
            try:
                db.execute(f"SAVEPOINT {savepoint}")
                plan = self.plan_db(db, campaign_id, policy_id, when)
                receipt = self.execute_db(
                    db,
                    campaign_id,
                    plan,
                    revision=int(revision),
                    when=when,
                    emit=emit,
                )
                db.execute(f"RELEASE SAVEPOINT {savepoint}")
            except (KeyError, TypeError, ValueError) as exc:
                db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                db.execute(f"RELEASE SAVEPOINT {savepoint}")
                receipt = {
                    "decision": "execution_blocked",
                    "blocker": str(exc)[:160],
                    "changed": False,
                }
                db.execute(
                    """UPDATE item_strategy_production_policies
                       SET attempt_count=attempt_count+1,last_decision='execution_blocked',
                           last_receipt_json=?,updated_at=?
                       WHERE campaign_id=? AND policy_id=?""",
                    (
                        self.e._dumps(receipt),
                        self.e._now(),
                        campaign_id,
                        policy_id,
                    ),
                )
            next_due = self._next_grid_after(when, int(row["cadence_hours"]))
            db.execute(
                """UPDATE item_strategy_production_policies
                   SET next_due_world_time=?,last_processed_world_time=?,updated_at=?
                   WHERE campaign_id=? AND policy_id=?""",
                (
                    next_due.isoformat(),
                    when.isoformat(),
                    self.e._now(),
                    campaign_id,
                    policy_id,
                ),
            )
            tally["policies_processed"] += 1
            if receipt.get("changed"):
                tally["rates_changed"] += 1
            decision = str(receipt.get("decision"))
            if decision == "start_production":
                tally["production_started"] += 1
            elif (
                decision
                in {
                    "target_reached",
                    "actor_unavailable",
                    "actor_location_changed",
                    "economy_production_disabled",
                    "profile_incompatible",
                    "recipe_contract_invalid",
                    "station_unavailable",
                    "actor_committed",
                    "actor_in_maintenance",
                    "inputs_unavailable",
                    "output_capacity_unavailable",
                }
                and float(receipt.get("managed_rate", 0.0)) <= EPSILON
            ):
                tally["production_idled"] += 1
            elif decision == "continue_production":
                tally["production_continued"] += 1
            if receipt.get("blocker") or decision in {
                "execution_blocked",
                "conflicting_rate_controller",
            }:
                tally["blocked"] += 1
        deferred_to = self._next_grid_after(when, 1)
        cur = db.execute(
            """UPDATE item_strategy_production_policies
               SET next_due_world_time=?,updated_at=?
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?""",
            (
                deferred_to.isoformat(),
                self.e._now(),
                campaign_id,
                when.isoformat(),
            ),
        )
        tally["deferred"] = max(0, int(cur.rowcount))
        return tally

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        return (
            db.execute(
                """SELECT 1 FROM item_strategy_production_policies
               WHERE campaign_id=? AND enabled=1 LIMIT 1""",
                (campaign_id,),
            ).fetchone()
            is not None
        )

    def next_boundary_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        start: datetime,
        end: datetime | None = None,
    ) -> datetime | None:
        row = db.execute(
            """SELECT MIN(next_due_world_time) AS due
               FROM item_strategy_production_policies
               WHERE campaign_id=? AND enabled=1""",
            (campaign_id,),
        ).fetchone()
        if row is None or row["due"] is None:
            return None
        start = _utc(start)
        due = _utc(str(row["due"]))
        candidate = due if due > start else self._next_grid_after(start, 1)
        return candidate if end is None or candidate <= _utc(end) else None

    def disable(self, campaign_id: str, policy_id: str) -> dict[str, Any]:
        """Disable a policy, idling its producer only while the CAS still matches."""

        campaign_id = self._id(campaign_id, "campaign_id")
        policy_id = self._id(policy_id, "policy_id")
        with self.e._write_db() as db:
            policy = db.execute(
                """SELECT * FROM item_strategy_production_policies
                   WHERE campaign_id=? AND policy_id=?""",
                (campaign_id, policy_id),
            ).fetchone()
            if policy is None:
                raise KeyError(f"unknown item strategy policy: {policy_id}")
            producer = db.execute(
                "SELECT * FROM economy_producers WHERE campaign_id=? AND id=?",
                (campaign_id, policy["producer_id"]),
            ).fetchone()
            if producer is None:
                raise RuntimeError("item strategy policy lost its economy producer")
            managed = float(policy["managed_rate"])
            current = float(producer["batches_per_day"])
            if abs(current - managed) > EPSILON:
                raise ValueError("conflicting producer rate controller")
            settled = 0
            if managed > EPSILON:
                when = self._campaign_time_db(db, campaign_id)
                revision = self.e._next_revision(db, campaign_id)
                result = self.economy.set_producer_rate_db(
                    db,
                    campaign_id,
                    str(producer["id"]),
                    expected_location_id=str(producer["location_id"]),
                    expected_owner_kind="npc",
                    expected_owner_id=str(policy["npc_id"]),
                    expected_rate=managed,
                    new_rate=0.0,
                    revision=revision,
                    effective_world_time=when,
                )
                settled = int(result["production_batches_settled"])
            db.execute(
                """UPDATE item_strategy_production_policies
                   SET enabled=0,managed_rate=0,last_decision='disabled',updated_at=?
                   WHERE campaign_id=? AND policy_id=?""",
                (self.e._now(), campaign_id, policy_id),
            )
            return {
                "campaign_id": campaign_id,
                "policy_id": policy_id,
                "enabled": False,
                "producer_id": str(producer["id"]),
                "managed_rate": 0.0,
                "production_batches_settled": settled,
            }


__all__ = [
    "AUTONOMOUS_CRAFTING_CONTRACT",
    "ITEM_STRATEGY_SCHEMA",
    "ITEM_STRATEGY_VERSION",
    "ItemStrategyKernel",
]
