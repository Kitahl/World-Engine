"""Bounded autonomous procurement over canonical economy transactions.

Policies never own money or items. EconomyKernel remains the authority for
wallets, physical inventories, quotes, routes, shipments, and delivery. This
module persists only supply intent, authorization, scheduling, and current
order correlation needed to avoid duplicate purchases.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from .economy import EconomyKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


ITEM_LOGISTICS_VERSION = "WE-ITEM-LOGISTICS-1.0"
MAX_SUPPLY_TARGETS_PER_BOUNDARY = 32
MAX_AUTHORIZED_MEMBERS = 32
MAX_AUTHORIZED_ROLES = 32
MAX_CADENCE_HOURS = 168


ITEM_LOGISTICS_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS item_logistics_targets (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    owner_kind TEXT NOT NULL CHECK(owner_kind IN ('npc','faction')),
    owner_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    target_qty REAL NOT NULL CHECK(target_qty > 0),
    reorder_point REAL NOT NULL CHECK(reorder_point >= 0),
    order_qty REAL NOT NULL CHECK(order_qty > 0),
    source_market_id TEXT NOT NULL,
    route_id TEXT,
    reserve_balance REAL NOT NULL DEFAULT 0 CHECK(reserve_balance >= 0),
    max_unit_price REAL CHECK(max_unit_price IS NULL OR max_unit_price >= 0),
    authorized_member_ids_json TEXT NOT NULL DEFAULT '[]',
    authorized_role_ids_json TEXT NOT NULL DEFAULT '[]',
    cadence_hours INTEGER NOT NULL DEFAULT 24 CHECK(cadence_hours BETWEEN 1 AND 168),
    next_due_world_time TEXT NOT NULL,
    last_processed_world_time TEXT,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
    last_blocker TEXT,
    state_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,item_id) REFERENCES item_defs(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,source_market_id) REFERENCES economy_markets(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_item_logistics_due
    ON item_logistics_targets(campaign_id,enabled,next_due_world_time,id);
CREATE INDEX IF NOT EXISTS idx_item_logistics_owner
    ON item_logistics_targets(campaign_id,owner_kind,owner_id,enabled,id);

CREATE TABLE IF NOT EXISTS item_logistics_orders (
    campaign_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    decision_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('completed','in_transit','blocked','lost','cancelled')),
    shipment_id TEXT,
    operator_kind TEXT,
    operator_id TEXT,
    qty REAL NOT NULL DEFAULT 0 CHECK(qty >= 0),
    currency_key TEXT,
    total REAL NOT NULL DEFAULT 0 CHECK(total >= 0),
    blocker TEXT,
    started_world_time TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,target_id),
    FOREIGN KEY(campaign_id,target_id) REFERENCES item_logistics_targets(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_item_logistics_order_decision
    ON item_logistics_orders(campaign_id,decision_key);
CREATE INDEX IF NOT EXISTS idx_item_logistics_order_shipment
    ON item_logistics_orders(campaign_id,shipment_id,status);
"""


def _utc(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _number(
    value: Any,
    field: str,
    *,
    minimum: float = 0.0,
    maximum: float = 1_000_000_000.0,
    positive: bool = False,
) -> float:
    if isinstance(value, bool):
        raise TypeError(f"{field} must be finite numeric data")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite numeric data") from exc
    if not math.isfinite(result) or result < minimum or result > maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    if positive and result <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return result


class ItemLogisticsKernel:
    """Persist and execute finite NPC/faction supply targets."""

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine
        self.economy = EconomyKernel(engine)

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        statement = ""
        for line in ITEM_LOGISTICS_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise RuntimeError("incomplete item logistics schema statement")

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} must be a text identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a canonical identifier") from exc

    def _ids(self, value: Sequence[Any], field: str, maximum: int) -> list[str]:
        if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
            raise TypeError(f"{field} must be an array")
        if len(value) > maximum:
            raise ValueError(f"{field} exceeds its bound of {maximum}")
        result = sorted({self._id(item, field) for item in value})
        if len(result) != len(value):
            raise ValueError(f"{field} must contain unique identifiers")
        return result

    def _state_json(self, state: Mapping[str, Any] | None) -> str:
        if state is None:
            return "{}"
        if not isinstance(state, Mapping):
            raise TypeError("state must be an object")
        encoded = self.e._dumps(dict(state))
        if len(encoded.encode("utf-8")) > 8_192:
            raise ValueError("state exceeds 8192 bytes")
        return encoded

    def _campaign_time_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> datetime:
        return self.economy._campaign_time_db(db, campaign_id)

    def _decode_target(self, row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["enabled"] = bool(result["enabled"])
        result["authorized_member_ids"] = self.e._loads(
            result.pop("authorized_member_ids_json") or "[]"
        )
        result["authorized_role_ids"] = self.e._loads(
            result.pop("authorized_role_ids_json") or "[]"
        )
        result["state"] = self.e._loads(result.pop("state_json") or "{}")
        return result

    @staticmethod
    def _next_hour_after(value: datetime) -> datetime:
        value = _utc(value)
        return value.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)

    def set_target_enabled_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        target_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        enabled: bool,
    ) -> tuple[dict[str, Any], bool]:
        """Narrowly pause or resume one existing owner-scoped supply target.

        This deliberately does not call :meth:`save_supply_target`: all target
        configuration, attempts, blockers and order correlation remain intact.
        Resuming schedules the next attempt one stored cadence from the current
        campaign time, so paused time is never backfilled.
        """
        if not db.in_transaction:
            raise RuntimeError("supply target control requires an outer transaction")
        campaign_id = self._id(campaign_id, "campaign_id")
        target_id = self._id(target_id, "target_id")
        owner_kind = str(owner_kind).strip().lower()
        if owner_kind not in {"npc", "faction"}:
            raise ValueError("supply target owner_kind must be npc or faction")
        owner_id = self._id(owner_id, "owner_id")
        if type(enabled) is not bool:
            raise TypeError("enabled must be boolean")
        row = db.execute(
            """SELECT * FROM item_logistics_targets
               WHERE campaign_id=? AND id=? AND owner_kind=? AND owner_id=?""",
            (campaign_id, target_id, owner_kind, owner_id),
        ).fetchone()
        if row is None:
            raise KeyError("supply target is not available")
        if bool(row["enabled"]) == enabled:
            return self._decode_target(row), False

        linked = db.execute(
            """SELECT o.status AS order_status,s.status AS shipment_status
                 FROM item_logistics_orders AS o
                 LEFT JOIN economy_shipments AS s
                   ON s.campaign_id=o.campaign_id AND s.id=o.shipment_id
                WHERE o.campaign_id=? AND o.target_id=?""",
            (campaign_id, target_id),
        ).fetchone()
        if linked is not None and (
            str(linked["order_status"] or "") == "in_transit"
            or str(linked["shipment_status"] or "") == "in_transit"
        ):
            raise ValueError("cannot change a supply target with goods in transit")

        if enabled:
            next_due = self._campaign_time_db(db, campaign_id) + timedelta(
                hours=int(row["cadence_hours"])
            )
            db.execute(
                """UPDATE item_logistics_targets
                      SET enabled=1,next_due_world_time=?,updated_at=?
                    WHERE campaign_id=? AND id=? AND owner_kind=? AND owner_id=?""",
                (
                    next_due.isoformat(),
                    self.e._now(),
                    campaign_id,
                    target_id,
                    owner_kind,
                    owner_id,
                ),
            )
        else:
            db.execute(
                """UPDATE item_logistics_targets SET enabled=0,updated_at=?
                    WHERE campaign_id=? AND id=? AND owner_kind=? AND owner_id=?""",
                (self.e._now(), campaign_id, target_id, owner_kind, owner_id),
            )
        updated = db.execute(
            """SELECT * FROM item_logistics_targets
               WHERE campaign_id=? AND id=? AND owner_kind=? AND owner_id=?""",
            (campaign_id, target_id, owner_kind, owner_id),
        ).fetchone()
        assert updated is not None
        return self._decode_target(updated), True

    def _validate_authority_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        location_id: str,
        source_market_id: str,
        route_id: str | None,
        authorized_member_ids: list[str],
        authorized_role_ids: list[str],
    ) -> None:
        if not db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone():
            raise KeyError(f"unknown logistics destination: {location_id}")
        market = db.execute(
            """SELECT location_id,visibility,active FROM economy_markets
               WHERE campaign_id=? AND id=?""",
            (campaign_id, source_market_id),
        ).fetchone()
        if (
            market is None
            or not bool(market["active"])
            or str(market["visibility"]) != "public"
        ):
            raise KeyError(f"unknown or inaccessible source market: {source_market_id}")
        source_location_id = str(market["location_id"])
        if owner_kind == "npc":
            npc = db.execute(
                "SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, owner_id),
            ).fetchone()
            if npc is None:
                raise KeyError(f"unknown npc: {owner_id}")
            if str(npc["status"]) != "alive" or float(npc["hp"]) <= 0:
                raise ValueError("NPC supply owner must be living and capable")
            if location_id != source_location_id:
                raise ValueError("NPC restock supports local markets only")
            if route_id is not None:
                raise ValueError("NPC restock must not specify a route")
            if authorized_role_ids:
                raise ValueError("NPC restock cannot use organization roles")
            if authorized_member_ids != [owner_id]:
                raise ValueError("NPC restock authorization must name only its owner")
            return

        profile = db.execute(
            """SELECT status FROM organization_profiles
               WHERE campaign_id=? AND faction_id=?""",
            (campaign_id, owner_id),
        ).fetchone()
        if profile is None:
            raise KeyError(f"unknown faction organization: {owner_id}")
        if str(profile["status"]) != "active":
            raise ValueError("faction supply requires an active organization")
        if not authorized_member_ids and not authorized_role_ids:
            raise ValueError("faction supply requires an authorized member or role")
        for member_id in authorized_member_ids:
            membership = db.execute(
                """SELECT 1 FROM organization_memberships
                   WHERE campaign_id=? AND faction_id=? AND actor_kind='npc'
                     AND actor_id=? AND status='active'""",
                (campaign_id, owner_id, member_id),
            ).fetchone()
            if membership is None:
                raise ValueError("authorized member must be an active organization NPC")
        for role_id in authorized_role_ids:
            if not db.execute(
                """SELECT 1 FROM organization_roles
                   WHERE campaign_id=? AND faction_id=? AND id=?""",
                (campaign_id, owner_id, role_id),
            ).fetchone():
                raise KeyError(f"unknown authorized organization role: {role_id}")
        if source_location_id != location_id:
            if route_id is not None:
                self.economy._route_details_db(
                    db, campaign_id, source_location_id, location_id, route_id
                )
        elif route_id is not None:
            raise ValueError("local faction supply must not specify a route")

    def save_supply_target(
        self,
        campaign_id: str,
        target_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        location_id: str,
        item_id: str,
        target_qty: float,
        reorder_point: float,
        order_qty: float,
        source_market_id: str,
        route_id: str | None = None,
        reserve_balance: float = 0,
        max_unit_price: float | None = None,
        authorized_member_ids: Sequence[str] = (),
        authorized_role_ids: Sequence[str] = (),
        cadence_hours: int = 24,
        enabled: bool = True,
        state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        target_id = self._id(target_id, "target_id")
        owner_kind = str(owner_kind).strip().lower()
        if owner_kind not in {"npc", "faction"}:
            raise ValueError("supply target owner_kind must be npc or faction")
        owner_id = self._id(owner_id, "owner_id")
        location_id = self._id(location_id, "location_id")
        item_id = self._id(item_id, "item_id")
        source_market_id = self._id(source_market_id, "source_market_id")
        route_id = self._id(route_id, "route_id") if route_id is not None else None
        target_qty = _number(target_qty, "target_qty", positive=True)
        reorder_point = _number(reorder_point, "reorder_point")
        order_qty = _number(order_qty, "order_qty", positive=True)
        if reorder_point > target_qty:
            raise ValueError("reorder_point cannot exceed target_qty")
        reserve_balance = _number(
            reserve_balance, "reserve_balance", maximum=1_000_000_000_000.0
        )
        if max_unit_price is not None:
            max_unit_price = _number(
                max_unit_price, "max_unit_price", maximum=1_000_000_000_000.0
            )
        if isinstance(cadence_hours, bool) or not isinstance(cadence_hours, int):
            raise TypeError("cadence_hours must be an integer")
        if not 1 <= cadence_hours <= MAX_CADENCE_HOURS:
            raise ValueError("cadence_hours must be in 1..168")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be boolean")
        members = self._ids(
            authorized_member_ids,
            "authorized_member_ids",
            MAX_AUTHORIZED_MEMBERS,
        )
        roles = self._ids(
            authorized_role_ids,
            "authorized_role_ids",
            MAX_AUTHORIZED_ROLES,
        )
        if owner_kind == "npc" and not members:
            members = [owner_id]
        state_json = self._state_json(state)
        with self.e._write_db() as db:
            self.install_schema_db(db)
            self.economy._validate_owner_db(db, campaign_id, owner_kind, owner_id)
            if not db.execute(
                "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
                (campaign_id, item_id),
            ).fetchone():
                raise KeyError(f"unknown item: {item_id}")
            self.economy._market_item_db(db, campaign_id, source_market_id, item_id)
            self._validate_authority_db(
                db,
                campaign_id,
                owner_kind=owner_kind,
                owner_id=owner_id,
                location_id=location_id,
                source_market_id=source_market_id,
                route_id=route_id,
                authorized_member_ids=members,
                authorized_role_ids=roles,
            )
            old = db.execute(
                "SELECT * FROM item_logistics_targets WHERE campaign_id=? AND id=?",
                (campaign_id, target_id),
            ).fetchone()
            order = db.execute(
                """SELECT status FROM item_logistics_orders
                   WHERE campaign_id=? AND target_id=?""",
                (campaign_id, target_id),
            ).fetchone()
            values = {
                "owner_kind": owner_kind,
                "owner_id": owner_id,
                "location_id": location_id,
                "item_id": item_id,
                "target_qty": target_qty,
                "reorder_point": reorder_point,
                "order_qty": order_qty,
                "source_market_id": source_market_id,
                "route_id": route_id,
                "reserve_balance": reserve_balance,
                "max_unit_price": max_unit_price,
                "authorized_member_ids_json": self.e._dumps(members),
                "authorized_role_ids_json": self.e._dumps(roles),
                "cadence_hours": cadence_hours,
                "enabled": int(bool(enabled)),
                "state_json": state_json,
            }
            if old is not None:
                unchanged = all(old[key] == value for key, value in values.items())
                if unchanged:
                    return self._decode_target(old)
                if order is not None and str(order["status"]) == "in_transit":
                    raise ValueError("cannot change a supply target with goods in transit")
            world_time = self._campaign_time_db(db, campaign_id)
            next_due = world_time + timedelta(hours=cadence_hours)
            db.execute(
                """INSERT INTO item_logistics_targets(
                       campaign_id,id,owner_kind,owner_id,location_id,item_id,
                       target_qty,reorder_point,order_qty,source_market_id,route_id,
                       reserve_balance,max_unit_price,authorized_member_ids_json,
                       authorized_role_ids_json,cadence_hours,next_due_world_time,
                       enabled,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET
                       owner_kind=excluded.owner_kind,owner_id=excluded.owner_id,
                       location_id=excluded.location_id,item_id=excluded.item_id,
                       target_qty=excluded.target_qty,reorder_point=excluded.reorder_point,
                       order_qty=excluded.order_qty,source_market_id=excluded.source_market_id,
                       route_id=excluded.route_id,reserve_balance=excluded.reserve_balance,
                       max_unit_price=excluded.max_unit_price,
                       authorized_member_ids_json=excluded.authorized_member_ids_json,
                       authorized_role_ids_json=excluded.authorized_role_ids_json,
                       cadence_hours=excluded.cadence_hours,
                       next_due_world_time=excluded.next_due_world_time,
                       enabled=excluded.enabled,last_blocker=NULL,
                       state_json=excluded.state_json,updated_at=excluded.updated_at""",
                (
                    campaign_id, target_id, owner_kind, owner_id, location_id,
                    item_id, target_qty, reorder_point, order_qty, source_market_id,
                    route_id, reserve_balance, max_unit_price, self.e._dumps(members),
                    self.e._dumps(roles), cadence_hours, next_due.isoformat(),
                    int(bool(enabled)), state_json, self.e._now(),
                ),
            )
            if old is not None:
                db.execute(
                    "DELETE FROM item_logistics_orders WHERE campaign_id=? AND target_id=?",
                    (campaign_id, target_id),
                )
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "item_logistics_target_saved",
                "Autonomous supply target configured",
                region=location_id,
                actor_id=owner_id,
                payload={
                    "target_id": target_id,
                    "owner_kind": owner_kind,
                    "owner_id": owner_id,
                    "location_id": location_id,
                    "item_id": item_id,
                    "enabled": bool(enabled),
                    "version": ITEM_LOGISTICS_VERSION,
                },
                world_time_override=world_time.isoformat(),
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind=owner_kind,
                principal_id=owner_id,
            )
            row = db.execute(
                "SELECT * FROM item_logistics_targets WHERE campaign_id=? AND id=?",
                (campaign_id, target_id),
            ).fetchone()
            assert row is not None
            return self._decode_target(row)

    def configure_npc_restock_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        *,
        target_id: str,
        location_id: str,
        item_id: str,
        target_qty: float,
        reorder_point: float,
        order_qty: float,
        source_market_id: str,
        reserve_balance: float = 0,
        max_unit_price: float | None = None,
        cadence_hours: int = 24,
        state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Install an explicit generated NPC restock target in an outer transaction.

        This seam never creates stock, balances, markets, or routes and never
        allocates a second revision. Existing non-identical policy is a conflict,
        so new-game defaults cannot overwrite later authoring.
        """
        campaign_id = self._id(campaign_id, "campaign_id")
        npc_id = self._id(npc_id, "npc_id")
        target_id = self._id(target_id, "target_id")
        location_id = self._id(location_id, "location_id")
        item_id = self._id(item_id, "item_id")
        source_market_id = self._id(source_market_id, "source_market_id")
        target_qty = _number(target_qty, "target_qty", positive=True)
        reorder_point = _number(reorder_point, "reorder_point")
        order_qty = _number(order_qty, "order_qty", positive=True)
        if reorder_point > target_qty:
            raise ValueError("reorder_point cannot exceed target_qty")
        reserve_balance = _number(
            reserve_balance, "reserve_balance", maximum=1_000_000_000_000.0
        )
        if max_unit_price is not None:
            max_unit_price = _number(
                max_unit_price, "max_unit_price", maximum=1_000_000_000_000.0
            )
        if isinstance(cadence_hours, bool) or not isinstance(cadence_hours, int):
            raise TypeError("cadence_hours must be an integer")
        if not 1 <= cadence_hours <= MAX_CADENCE_HOURS:
            raise ValueError("cadence_hours must be in 1..168")
        state_json = self._state_json(state)
        self.install_schema_db(db)
        self.economy._validate_owner_db(db, campaign_id, "npc", npc_id)
        if not db.execute(
            "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, item_id),
        ).fetchone():
            raise KeyError(f"unknown item: {item_id}")
        self.economy._market_item_db(db, campaign_id, source_market_id, item_id)
        self._validate_authority_db(
            db,
            campaign_id,
            owner_kind="npc",
            owner_id=npc_id,
            location_id=location_id,
            source_market_id=source_market_id,
            route_id=None,
            authorized_member_ids=[npc_id],
            authorized_role_ids=[],
        )
        world_time = self._campaign_time_db(db, campaign_id)
        next_due = world_time + timedelta(hours=cadence_hours)
        expected = {
            "owner_kind": "npc",
            "owner_id": npc_id,
            "location_id": location_id,
            "item_id": item_id,
            "target_qty": target_qty,
            "reorder_point": reorder_point,
            "order_qty": order_qty,
            "source_market_id": source_market_id,
            "route_id": None,
            "reserve_balance": reserve_balance,
            "max_unit_price": max_unit_price,
            "authorized_member_ids_json": self.e._dumps([npc_id]),
            "authorized_role_ids_json": "[]",
            "cadence_hours": cadence_hours,
            "enabled": 1,
            "state_json": state_json,
        }
        old = db.execute(
            "SELECT * FROM item_logistics_targets WHERE campaign_id=? AND id=?",
            (campaign_id, target_id),
        ).fetchone()
        if old is not None:
            if not all(old[key] == value for key, value in expected.items()):
                raise ValueError("generated NPC restock target conflicts with stored policy")
            return self._decode_target(old)
        db.execute(
            """INSERT INTO item_logistics_targets(
                   campaign_id,id,owner_kind,owner_id,location_id,item_id,target_qty,
                   reorder_point,order_qty,source_market_id,route_id,reserve_balance,
                   max_unit_price,authorized_member_ids_json,authorized_role_ids_json,
                   cadence_hours,next_due_world_time,enabled,state_json,updated_at)
               VALUES(?,?,'npc',?,?,?,?,?,?,?,NULL,?,?,?,'[]',?,?,1,?,?)""",
            (
                campaign_id, target_id, npc_id, location_id, item_id, target_qty,
                reorder_point, order_qty, source_market_id, reserve_balance,
                max_unit_price, self.e._dumps([npc_id]), cadence_hours,
                next_due.isoformat(), state_json, self.e._now(),
            ),
        )
        row = db.execute(
            "SELECT * FROM item_logistics_targets WHERE campaign_id=? AND id=?",
            (campaign_id, target_id),
        ).fetchone()
        assert row is not None
        return self._decode_target(row)

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        row = db.execute(
            """SELECT 1 FROM item_logistics_targets
               WHERE campaign_id=? AND enabled=1 LIMIT 1""",
            (campaign_id,),
        ).fetchone()
        return row is not None

    def next_boundary_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        start: datetime,
        end: datetime | None = None,
    ) -> datetime | None:
        row = db.execute(
            """SELECT MIN(next_due_world_time) AS due
               FROM item_logistics_targets
               WHERE campaign_id=? AND enabled=1""",
            (campaign_id,),
        ).fetchone()
        if row is None or row["due"] is None:
            return None
        start = _utc(start)
        due = _utc(str(row["due"]))
        candidate = due if due > start else self._next_hour_after(start)
        return candidate if end is None or candidate <= _utc(end) else None

    def _operator_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        target: sqlite3.Row,
        source_location_id: str,
    ) -> str:
        owner_kind, owner_id = str(target["owner_kind"]), str(target["owner_id"])
        if owner_kind == "npc":
            npc = db.execute(
                """SELECT location,status,hp FROM npcs
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, owner_id),
            ).fetchone()
            if (
                npc is None
                or str(npc["status"]) != "alive"
                or float(npc["hp"]) <= 0
                or str(npc["location"] or "") != source_location_id
                or str(target["location_id"]) != source_location_id
            ):
                raise ValueError("authorized_operator_unavailable")
            return owner_id

        profile = db.execute(
            """SELECT status FROM organization_profiles
               WHERE campaign_id=? AND faction_id=?""",
            (campaign_id, owner_id),
        ).fetchone()
        if profile is None or str(profile["status"]) != "active":
            raise ValueError("organization_inactive")
        member_ids = set(self.e._loads(target["authorized_member_ids_json"] or "[]"))
        role_ids = set(self.e._loads(target["authorized_role_ids_json"] or "[]"))
        candidates = db.execute(
            """SELECT m.actor_id
               FROM organization_memberships m JOIN npcs n
                 ON n.campaign_id=m.campaign_id AND n.id=m.actor_id
               WHERE m.campaign_id=? AND m.faction_id=?
                 AND m.actor_kind='npc' AND m.status='active'
                 AND n.status='alive' AND n.hp>0 AND n.location=?
               ORDER BY m.actor_id""",
            (campaign_id, owner_id, source_location_id),
        ).fetchall()
        for candidate in candidates:
            actor_id = str(candidate["actor_id"])
            explicitly_authorized = actor_id in member_ids
            role_authorized = False
            if role_ids:
                placeholders = ",".join("?" for _ in role_ids)
                role_authorized = db.execute(
                    f"""SELECT 1 FROM organization_roles
                        WHERE campaign_id=? AND faction_id=? AND id IN ({placeholders})
                          AND holder_kind='npc' AND holder_id=? LIMIT 1""",
                    (campaign_id, owner_id, *sorted(role_ids), actor_id),
                ).fetchone() is not None
            if explicitly_authorized or role_authorized:
                return actor_id
        raise ValueError("authorized_operator_unavailable")

    @staticmethod
    def _blocker(exc: Exception) -> str:
        text = str(exc).lower()
        if "authorized_operator" in text or "organization_inactive" in text:
            return "authorization_unavailable"
        if "reserved budget" in text or "insufficient funds" in text:
            return "reserve_budget_unavailable"
        if "price" in text and "limit" in text:
            return "price_limit_exceeded"
        if "capacity" in text:
            return "route_capacity_unavailable"
        if "route" in text or "shipment location" in text:
            return "route_unavailable"
        if "own market" in text or "own inventory" in text:
            return "source_conflict"
        if "market stock" in text or "item not traded" in text:
            return "market_stock_unavailable"
        if "market" in text:
            return "market_unavailable"
        return "procurement_unavailable"

    def _reconcile_order_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        target_id: str,
    ) -> str | None:
        order = db.execute(
            """SELECT * FROM item_logistics_orders
               WHERE campaign_id=? AND target_id=?""",
            (campaign_id, target_id),
        ).fetchone()
        if order is None or str(order["status"]) != "in_transit":
            return str(order["status"]) if order is not None else None
        shipment = db.execute(
            """SELECT status FROM economy_shipments
               WHERE campaign_id=? AND id=?""",
            (campaign_id, order["shipment_id"]),
        ).fetchone()
        if shipment is None:
            raise RuntimeError("item logistics order lost its canonical shipment")
        shipment_status = str(shipment["status"])
        # Shipment and order ledgers intentionally use different terminal
        # vocabulary: a delivered shipment completes its linked order.
        status = "completed" if shipment_status == "delivered" else shipment_status
        if status != "in_transit":
            db.execute(
                """UPDATE item_logistics_orders SET status=?,updated_at=?
                   WHERE campaign_id=? AND target_id=?""",
                (status, self.e._now(), campaign_id, target_id),
            )
        return status

    def _process_target_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        target: sqlite3.Row,
        revision: int,
        when: datetime,
        emit: Callable[..., None] | None,
    ) -> str:
        target_id = str(target["id"])
        order_status = self._reconcile_order_db(db, campaign_id, target_id)
        if order_status == "in_transit":
            return "waiting"
        owner_kind, owner_id = str(target["owner_kind"]), str(target["owner_id"])
        recipient_kind = "npc" if owner_kind == "npc" else "location"
        recipient_id = owner_id if owner_kind == "npc" else str(target["location_id"])
        stock = self.economy._inventory_qty_db(
            db, campaign_id, recipient_kind, recipient_id, str(target["item_id"])
        )
        if stock > float(target["reorder_point"]) + 1e-9:
            return "satisfied"
        desired = max(0.0, float(target["target_qty"]) - stock)
        qty = min(float(target["order_qty"]), desired)
        if qty <= 1e-9:
            return "satisfied"
        market = self.economy._market_db(
            db, campaign_id, str(target["source_market_id"])
        )
        source_location_id = str(market["location_id"])
        operator_id = self._operator_db(db, campaign_id, target, source_location_id)
        quote = self.economy._quote_db(
            db, campaign_id, str(target["source_market_id"]), str(target["item_id"])
        )
        qty = min(qty, float(quote["stock"]))
        if qty <= 1e-9:
            raise ValueError("insufficient market stock")
        attempt = int(target["attempt_count"]) + 1
        decision_key = f"item-logistics:{target_id}:{attempt}"
        purchase = self.economy.procure_for_owner_db(
            db,
            campaign_id,
            buyer_kind=owner_kind,
            buyer_id=owner_id,
            recipient_kind=recipient_kind,
            recipient_id=recipient_id,
            destination_location_id=str(target["location_id"]),
            operator_kind="npc",
            operator_id=operator_id,
            market_id=str(target["source_market_id"]),
            item_id=str(target["item_id"]),
            qty=qty,
            route_id=str(target["route_id"]) if target["route_id"] else None,
            reserve_balance=float(target["reserve_balance"]),
            max_unit_price=(
                float(target["max_unit_price"])
                if target["max_unit_price"] is not None
                else None
            ),
            revision=revision,
            when=when,
            decision_key=decision_key,
            reason="autonomous supply target",
            emit=emit,
        )
        db.execute(
            """INSERT INTO item_logistics_orders(
                   campaign_id,target_id,decision_key,status,shipment_id,
                   operator_kind,operator_id,qty,currency_key,total,blocker,
                   started_world_time,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?,?)
               ON CONFLICT(campaign_id,target_id) DO UPDATE SET
                   decision_key=excluded.decision_key,status=excluded.status,
                   shipment_id=excluded.shipment_id,
                   operator_kind=excluded.operator_kind,operator_id=excluded.operator_id,
                   qty=excluded.qty,currency_key=excluded.currency_key,
                   total=excluded.total,blocker=NULL,
                   started_world_time=excluded.started_world_time,
                   updated_at=excluded.updated_at""",
            (
                campaign_id, target_id, decision_key, purchase["status"],
                purchase.get("shipment_id"), "npc", operator_id, qty,
                purchase["currency_key"],
                float(purchase["goods_value"]) + float(purchase["shipping_cost"]),
                when.isoformat(), self.e._now(),
            ),
        )
        db.execute(
            """UPDATE item_logistics_targets SET attempt_count=?,last_blocker=NULL
               WHERE campaign_id=? AND id=?""",
            (attempt, campaign_id, target_id),
        )
        return "shipment" if purchase["status"] == "in_transit" else "purchase"

    def step_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        revision: int,
        when: datetime,
        *,
        emit: Callable[..., None] | None = None,
        max_targets: int = MAX_SUPPLY_TARGETS_PER_BOUNDARY,
    ) -> dict[str, int]:
        when = _utc(when)
        if isinstance(max_targets, bool) or not isinstance(max_targets, int):
            raise TypeError("max_targets must be an integer")
        if not 1 <= max_targets <= MAX_SUPPLY_TARGETS_PER_BOUNDARY:
            raise ValueError(
                f"max_targets must be in 1..{MAX_SUPPLY_TARGETS_PER_BOUNDARY}"
            )
        rows = db.execute(
            """SELECT * FROM item_logistics_targets
               WHERE campaign_id=? AND enabled=1 AND next_due_world_time<=?
               ORDER BY next_due_world_time,last_processed_world_time,id LIMIT ?""",
            (campaign_id, when.isoformat(), max_targets),
        ).fetchall()
        tally = {
            "targets_processed": 0,
            "satisfied": 0,
            "local_purchases": 0,
            "shipments_created": 0,
            "shipments_waiting": 0,
            "blocked": 0,
            "deferred": 0,
        }
        for target in rows:
            target_id = str(target["id"])
            outcome = "blocked"
            blocker = None
            savepoint = "item_logistics_target"
            try:
                db.execute(f"SAVEPOINT {savepoint}")
                outcome = self._process_target_db(
                    db, campaign_id, target, int(revision), when, emit
                )
                db.execute(f"RELEASE SAVEPOINT {savepoint}")
            except (KeyError, ValueError) as exc:
                db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                db.execute(f"RELEASE SAVEPOINT {savepoint}")
                blocker = self._blocker(exc)
                attempt = int(target["attempt_count"]) + 1
                decision_key = f"item-logistics:{target_id}:{attempt}"
                db.execute(
                    """INSERT INTO item_logistics_orders(
                           campaign_id,target_id,decision_key,status,qty,total,
                           blocker,started_world_time,updated_at)
                       VALUES(?,?,?,'blocked',0,0,?,?,?)
                       ON CONFLICT(campaign_id,target_id) DO UPDATE SET
                           decision_key=excluded.decision_key,status='blocked',
                           shipment_id=NULL,operator_kind=NULL,operator_id=NULL,
                           qty=0,currency_key=NULL,total=0,blocker=excluded.blocker,
                           started_world_time=excluded.started_world_time,
                           updated_at=excluded.updated_at""",
                    (
                        campaign_id,
                        target_id,
                        decision_key,
                        blocker,
                        when.isoformat(),
                        self.e._now(),
                    ),
                )
                db.execute(
                    """UPDATE item_logistics_targets
                       SET attempt_count=?,last_blocker=?
                       WHERE campaign_id=? AND id=?""",
                    (attempt, blocker, campaign_id, target_id),
                )
            next_due = when + timedelta(hours=int(target["cadence_hours"]))
            db.execute(
                """UPDATE item_logistics_targets
                   SET next_due_world_time=?,last_processed_world_time=?,updated_at=?
                   WHERE campaign_id=? AND id=?""",
                (
                    next_due.isoformat(),
                    when.isoformat(),
                    self.e._now(),
                    campaign_id,
                    target_id,
                ),
            )
            tally["targets_processed"] += 1
            if outcome == "satisfied":
                tally["satisfied"] += 1
            elif outcome == "purchase":
                tally["local_purchases"] += 1
            elif outcome == "shipment":
                tally["shipments_created"] += 1
            elif outcome == "waiting":
                tally["shipments_waiting"] += 1
            else:
                assert blocker is not None
                tally["blocked"] += 1

        # Bulk deferral is bounded in memory and prevents a due backlog from
        # stalling the scheduler at an equal timestamp. Processed rows already
        # moved to their own cadence, so this touches only overflow rows.
        deferred_to = self._next_hour_after(when)
        cur = db.execute(
            """UPDATE item_logistics_targets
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

    def advance_db(self, *args: Any, **kwargs: Any) -> dict[str, int]:
        return self.step_db(*args, **kwargs)

    def snapshot_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> dict[str, Any]:
        targets = [
            self._decode_target(row)
            for row in db.execute(
                """SELECT * FROM item_logistics_targets
                   WHERE campaign_id=? ORDER BY id LIMIT 256""",
                (campaign_id,),
            ).fetchall()
        ]
        orders = [
            dict(row)
            for row in db.execute(
                """SELECT * FROM item_logistics_orders
                   WHERE campaign_id=? ORDER BY target_id LIMIT 256""",
                (campaign_id,),
            ).fetchall()
        ]
        return {
            "version": ITEM_LOGISTICS_VERSION,
            "campaign_id": campaign_id,
            "targets": targets,
            "orders": orders,
        }

    def snapshot(self, campaign_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            return self.snapshot_db(db, campaign_id)

    def dispatch(
        self,
        operation: str,
        campaign_id: str,
        payload: Mapping[str, Any] | None = None,
    ) -> Any:
        params = dict(payload or {})
        operation = str(operation or "").strip().lower()
        if operation in {"save_supply_target", "save_target"}:
            target_id = params.pop("target_id", params.pop("id", None))
            if target_id is None:
                raise ValueError("save_supply_target requires target_id")
            return self.save_supply_target(campaign_id, target_id, **params)
        if operation == "snapshot":
            if params:
                raise ValueError("snapshot does not accept parameters")
            return self.snapshot(campaign_id)
        raise ValueError(f"unknown item logistics operation: {operation}")
