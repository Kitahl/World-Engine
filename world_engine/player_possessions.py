"""Public possessions over the canonical ``inventories`` ledger.

Storage never gets its own quantity table: a configured locker, home, cache or
warehouse is represented by its storage id as the existing ``location`` owner
in ``inventories``.  This module owns only access, leases and provenance.
"""
from __future__ import annotations

import hashlib
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible, public_location, public_visibility_sql
from .simulation import SimulationKernel

POSSESSIONS_VERSION = "WE-POSSESSIONS-1.1"
_KINDS = {"container", "home", "cache", "warehouse"}
_STATES = {"owned", "shared", "lost", "abandoned"}
_MUTATIONS = {"store", "retrieve", "gift", "rent", "mark", "dispatch", "lend", "reclaim", "restitute"}
_SHIPPING_SERVICE_KIND = "freight"
_SHIPPING_OFFER_VERSION = "player-shipping-offer.v1"
_SHIPPING_OWNER = "player.possessions.shipping.v1"
_MAX_SHIPPING_OFFERS = 24
_MAX_SHIPPING_ITEMS = 32

POSSESSIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS player_property_holds (
 campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, npc_id TEXT NOT NULL,
 item_id TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('borrowed','stolen')),
 qty REAL NOT NULL CHECK(qty>=0),
 PRIMARY KEY(campaign_id,character_id,npc_id,item_id,state),
 FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS property_hold_npc ON player_property_holds(campaign_id,npc_id,item_id);
CREATE TABLE IF NOT EXISTS player_property_expiry (
 campaign_id TEXT NOT NULL, storage_id TEXT NOT NULL, item_id TEXT NOT NULL,
 expires_at TEXT NOT NULL, PRIMARY KEY(campaign_id,storage_id,item_id),
 FOREIGN KEY(campaign_id,storage_id) REFERENCES player_possession_storages(campaign_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_possession_storages (
 campaign_id TEXT NOT NULL,id TEXT NOT NULL,location_id TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('container','home','cache','warehouse')),
 label TEXT NOT NULL,visibility TEXT NOT NULL DEFAULT 'public' CHECK(visibility IN ('public','private')),
 controller_character_id TEXT,capacity_kg REAL,
 terms_json TEXT NOT NULL DEFAULT '{}',state_json TEXT NOT NULL DEFAULT '{}',updated_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,id), FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_possession_access (
 campaign_id TEXT NOT NULL,storage_id TEXT NOT NULL,character_id TEXT NOT NULL,
 expires_world_time TEXT,source TEXT NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,storage_id,character_id),
 FOREIGN KEY(campaign_id,storage_id) REFERENCES player_possession_storages(campaign_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS player_possession_claims (
 campaign_id TEXT NOT NULL,holder_kind TEXT NOT NULL,holder_id TEXT NOT NULL,item_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('owned','shared','lost','abandoned','borrowed')),
 owner_kind TEXT,owner_id TEXT,terms_json TEXT NOT NULL DEFAULT '{}',updated_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,holder_kind,holder_id,item_id)
);
CREATE TABLE IF NOT EXISTS player_possession_commands (
 campaign_id TEXT NOT NULL,command_id TEXT NOT NULL,request_digest TEXT NOT NULL,result_json TEXT NOT NULL,
 created_at TEXT NOT NULL, PRIMARY KEY(campaign_id,command_id)
);
CREATE TABLE IF NOT EXISTS player_possession_provenance (
 campaign_id TEXT NOT NULL,id INTEGER PRIMARY KEY AUTOINCREMENT,holder_kind TEXT NOT NULL,holder_id TEXT NOT NULL,
 item_id TEXT NOT NULL,event_kind TEXT NOT NULL,state TEXT NOT NULL,owner_kind TEXT,owner_id TEXT,
 terms_json TEXT NOT NULL DEFAULT '{}',world_time TEXT NOT NULL,created_at TEXT NOT NULL
);
"""


def _digest(value: Any) -> str:
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _shipping_settlement_world_time(value: datetime | str) -> datetime:
    """Return the first canonical UTC economy boundary at or after an ETA."""
    eta = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if eta.tzinfo is None:
        raise ValueError("shipment ETA must be timezone-aware")
    eta = eta.astimezone(timezone.utc)
    settlement = eta.replace(minute=0, second=0, microsecond=0)
    if settlement < eta:
        settlement += timedelta(hours=1)
    return settlement


class PlayerPossessionKernel:
    def __init__(self, engine: Any) -> None: self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        for statement in POSSESSIONS_SCHEMA.split(";"):
            if statement.strip(): db.execute(statement)

    def _id(self, value: Any, field: str) -> str:
        try: return self.e._clean_id(str(value))
        except (TypeError, ValueError) as exc: raise ValueError(f"{field} must be an identifier") from exc

    def _actor_db(self, db, campaign_id, actor_id):
        actor = self.e._get_character_db(db, campaign_id, actor_id)
        if str(actor.get("status") or "alive") != "alive" or int(actor.get("hp") or 0) <= 0: raise ValueError("actor is not capable")
        slot = db.execute("SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'", (campaign_id,)).fetchone()
        if slot is not None and str(slot["active_character_id"] or "") != actor_id: raise PermissionError("active save actor mismatch")
        return actor

    def _storage_db(self, db, campaign_id, actor, storage_id, *, mutate: bool):
        row = db.execute("SELECT * FROM player_possession_storages WHERE campaign_id=? AND id=?", (campaign_id, storage_id)).fetchone()
        if row is None or str(row["location_id"]) != str(actor.get("location") or ""): raise KeyError("storage is not available")
        try:
            state = self.e._loads(row["state_json"] or "{}")
        except (TypeError, ValueError):
            # State is trusted data, but a malformed or retired storage must not
            # become an observable distinction through the public surface.
            raise KeyError("storage is not available") from None
        if not isinstance(state, Mapping) or state.get("active") is False:
            raise KeyError("storage is not available")
        controller = row["controller_character_id"]
        access = db.execute("SELECT expires_world_time FROM player_possession_access WHERE campaign_id=? AND storage_id=? AND character_id=?", (campaign_id, storage_id, actor["id"])).fetchone()
        now = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"]
        leased = access is not None and (access["expires_world_time"] is None or str(access["expires_world_time"]) > str(now))
        visible = str(row["visibility"]) == "public" or str(controller or "") == str(actor["id"]) or leased
        if not visible: raise PermissionError("storage is not available")
        return row, leased

    def _storage_projection_db(self, db, campaign_id, actor, row, leased=False):
        items = []
        for stock in db.execute(
            f"""SELECT i.item_id,d.name,i.qty,x.expires_at FROM inventories i
                JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                LEFT JOIN player_property_expiry x ON x.campaign_id=i.campaign_id AND x.storage_id=i.owner_id
                  AND x.item_id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind='location' AND i.owner_id=? AND i.qty>0
                  AND {public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}
                ORDER BY i.item_id""",
            (campaign_id, row["id"]),
        ):
            if self._may_retrieve_db(db, campaign_id, actor["id"], row, stock["item_id"]):
                items.append({"item_id": stock["item_id"], "name": stock["name"], "qty": stock["qty"],
                              **({"expires_world_time": stock["expires_at"]} if stock["expires_at"] else {})})
        terms = self.e._loads(row["terms_json"] or "{}")
        return {"storage_id": str(row["id"]), "label": str(row["label"]), "kind": str(row["kind"]), "items": items, "leased": leased,
                "terms": {k: terms[k] for k in ("rent_amount", "currency_key", "rent_minutes") if k in terms}}

    def _controlled_destination_storage_db(self, db, campaign_id, actor_id, storage_id):
        """Resolve controlled storage or a genuinely paid, still-active rental.

        Renting public storage never transfers its controller or grants title to
        its contents.  The returned expiry is therefore an authorization bound,
        not an ownership claim; ``None`` identifies the unchanged controller
        path used by existing private player storage.
        """
        row = db.execute(
            "SELECT * FROM player_possession_storages WHERE campaign_id=? AND id=?",
            (campaign_id, storage_id),
        ).fetchone()
        if row is None:
            raise KeyError("shipping destination is not available")
        try:
            state = self.e._loads(row["state_json"] or "{}")
        except (TypeError, ValueError):
            raise KeyError("shipping destination is not available") from None
        if not isinstance(state, Mapping) or state.get("active") is False:
            raise KeyError("shipping destination is not available")
        if str(row["controller_character_id"] or "") == actor_id:
            return row, None
        if str(row["visibility"] or "") != "public":
            raise KeyError("shipping destination is not available")
        access = db.execute(
            "SELECT expires_world_time,source FROM player_possession_access "
            "WHERE campaign_id=? AND storage_id=? AND character_id=?",
            (campaign_id, storage_id, actor_id),
        ).fetchone()
        if (
            access is None
            or str(access["source"] or "") != "public_rental"
            or access["expires_world_time"] is None
        ):
            raise KeyError("shipping destination is not available")
        try:
            expiry = datetime.fromisoformat(str(access["expires_world_time"]))
            now = datetime.fromisoformat(str(db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()["world_time"]))
        except (TypeError, ValueError):
            raise KeyError("shipping destination is not available") from None
        if expiry.tzinfo is None or now.tzinfo is None or expiry <= now:
            raise KeyError("shipping destination is not available")
        return row, expiry

    def _authored_public_rental_destination_db(
        self, db, campaign_id, actor_id, storage_id
    ):
        """Resolve discovery metadata for an authored public freight depot.

        This does not grant storage access.  It only lets a local freight
        office advertise the public place where its required lease is sold.
        """
        row = db.execute(
            "SELECT * FROM player_possession_storages WHERE campaign_id=? AND id=?",
            (campaign_id, storage_id),
        ).fetchone()
        if (
            row is None
            or str(row["id"]) != str(row["location_id"])
            or str(row["kind"]) != "warehouse"
            or str(row["visibility"]) != "public"
            or row["controller_character_id"] is not None
        ):
            raise KeyError("shipping destination is not available")
        try:
            storage_state = self.e._loads(row["state_json"] or "{}")
            terms = self.e._loads(row["terms_json"] or "{}")
        except (TypeError, ValueError):
            raise KeyError("shipping destination is not available") from None
        if (
            not isinstance(storage_state, Mapping)
            or storage_state.get("active") is False
            or storage_state.get("authored_public_rental") is not True
            or not isinstance(terms, Mapping)
            or set(terms) != {"rent_amount", "rent_minutes", "currency_key"}
        ):
            raise KeyError("shipping destination is not available")
        try:
            depot_service_id = self._id(
                storage_state.get("depot_service_id"), "depot_service_id"
            )
            freight_setup_id = self._id(
                storage_state.get("freight_setup_id"), "freight_setup_id"
            )
            rent_amount = float(terms["rent_amount"])
            rent_minutes = terms["rent_minutes"]
            currency_key = self._id(terms["currency_key"], "currency_key")
        except (KeyError, TypeError, ValueError, OverflowError):
            raise KeyError("shipping destination is not available") from None
        if (
            not math.isfinite(rent_amount)
            or isinstance(terms["rent_amount"], bool)
            or rent_amount <= 0
            or rent_amount > EconomyKernel.MAX_PRICE
            or isinstance(rent_minutes, bool)
            or not isinstance(rent_minutes, int)
            or rent_minutes <= 0
            or rent_minutes > 525_600
            or currency_key != "gp"
        ):
            raise KeyError("shipping destination is not available")

        location = db.execute(
            "SELECT id,name,state_json FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, storage_id),
        ).fetchone()
        depot = db.execute(
            "SELECT * FROM town_services WHERE campaign_id=? AND id=? AND kind='freight_depot'",
            (campaign_id, depot_service_id),
        ).fetchone()
        if location is None or depot is None:
            raise KeyError("shipping destination is not available")
        parent = db.execute(
            "SELECT id,name,state_json FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, depot["location_id"]),
        ).fetchone()
        try:
            location_state = self.e._loads(location["state_json"] or "{}")
            parent_state = self.e._loads(parent["state_json"] or "{}") if parent else None
            depot_state = self.e._loads(depot["state_json"] or "{}")
        except (TypeError, ValueError):
            raise KeyError("shipping destination is not available") from None
        building = depot_state.get("building") if isinstance(depot_state, Mapping) else None
        rental = depot_state.get("freight_depot") if isinstance(depot_state, Mapping) else None
        interior = (
            location_state.get("constructed_interior")
            if isinstance(location_state, Mapping)
            else None
        )
        if (
            parent is None
            or not public_location(location_state)
            or not public_location(parent_state)
            or not is_publicly_visible(depot_state)
            or depot_state.get("active") is False
            or depot_state.get("private") is True
            or not isinstance(building, Mapping)
            or str(building.get("access") or "").strip().lower() not in {"public", "visible"}
            or str(building.get("interior_location_id") or "") != storage_id
            or not isinstance(interior, Mapping)
            or interior.get("active") is not True
            or str(interior.get("status") or "") != "active"
            or str(interior.get("parent_location_id") or "") != str(parent["id"])
            or not isinstance(rental, Mapping)
            or set(rental) != {"version", "currency_key", "rent_amount", "rent_minutes"}
            or rental.get("version") != "player-freight-depot.v1"
            or rental.get("currency_key") != currency_key
            or rental.get("rent_amount") != terms["rent_amount"]
            or rental.get("rent_minutes") != rent_minutes
            or db.execute(
                "SELECT 1 FROM economy_markets WHERE campaign_id=? AND location_id=?",
                (campaign_id, storage_id),
            ).fetchone() is not None
            or not self.e._actor_can_enter_location_db(
                db, campaign_id, "character", actor_id, str(parent["id"])
            )
            or not self.e._actor_can_enter_location_db(
                db, campaign_id, "character", actor_id, storage_id
            )
        ):
            raise KeyError("shipping destination is not available")
        return row, {
            "parent_location_id": str(parent["id"]),
            "parent_name": str(parent["name"]),
            "depot_service_id": depot_service_id,
            "freight_setup_id": freight_setup_id,
            "depot_name": str(depot["name"]),
            "rent_amount": rent_amount,
            "rent_minutes": rent_minutes,
            "currency_key": currency_key,
        }

    def _shipping_title_available_db(self, db, campaign_id, actor_id, storage, item_id):
        """Reject a shipment that would merge two owners into one canonical stack."""
        held = EconomyKernel(self.e)._inventory_qty_db(
            db, campaign_id, "location", str(storage["id"]), item_id
        )
        claim = db.execute(
            "SELECT state,owner_kind,owner_id,terms_json FROM player_possession_claims "
            "WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",
            (campaign_id, storage["id"], item_id),
        ).fetchone()
        if claim is None:
            owned = held <= 0
        else:
            owned = (
            str(claim["state"]) == "owned"
            and str(claim["owner_kind"] or "") == "character"
            and str(claim["owner_id"] or "") == actor_id
        )
        if not owned:
            return False
        # A location/item stack has one title.  Even an actor's own pending
        # shipment reserves that stack until it reaches a terminal state; this
        # also prevents a foreign shipment from silently merging on arrival.
        return db.execute(
            "SELECT 1 FROM economy_shipments WHERE campaign_id=? AND "
            "to_owner_kind='location' AND to_owner_id=? AND item_id=? "
            "AND status='in_transit' LIMIT 1",
            (campaign_id, storage["id"], item_id),
        ).fetchone() is None

    @staticmethod
    def _visible_stock_db(db, campaign_id, kind, owner, item_id):
        return db.execute(
            f"""SELECT 1 FROM inventories i JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=? AND i.item_id=? AND i.qty>0
                  AND {public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}""",
            (campaign_id, kind, owner, item_id),
        ).fetchone() is not None

    def _actor_may_ship_item_db(self, db, campaign_id, actor_id, item_id):
        if not self._visible_stock_db(db, campaign_id, "character", actor_id, item_id):
            return False
        claim = db.execute(
            "SELECT state,owner_kind,owner_id FROM player_possession_claims "
            "WHERE campaign_id=? AND holder_kind='character' AND holder_id=? AND item_id=?",
            (campaign_id, actor_id, item_id),
        ).fetchone()
        return claim is None or (
            str(claim["state"]) == "owned"
            and str(claim["owner_kind"] or "") == "character"
            and str(claim["owner_id"] or "") == actor_id
        )

    def _decode_shipping_offer_db(
        self, db, campaign_id, actor, row, *, allow_rental_requirement=False
    ):
        try:
            state = self.e._loads(row["state_json"] or "{}")
        except (TypeError, ValueError):
            raise KeyError("shipping offer is not available") from None
        if (
            not isinstance(state, Mapping)
            or not is_publicly_visible(state)
            or state.get("active") is False
            or state.get("private") is True
        ):
            raise KeyError("shipping offer is not available")
        if str(state.get("access") or "").strip().lower() == "private_owner" and not (
            str(state.get("owner_kind") or "").strip().lower() == "character"
            and str(state.get("owner_id") or "") == str(actor["id"])
        ):
            raise KeyError("shipping offer is not available")
        raw = state.get("shipping_offer")
        allowed = {
            "version", "route_id", "destination_storage_id", "item_ids",
            "max_qty", "currency_key",
        }
        if not isinstance(raw, Mapping) or set(raw) != allowed:
            raise KeyError("shipping offer is not available")
        if raw.get("version") != _SHIPPING_OFFER_VERSION:
            raise KeyError("shipping offer is not available")
        try:
            route_id = self._id(raw.get("route_id"), "route_id")
            storage_id = self._id(
                raw.get("destination_storage_id"), "destination_storage_id"
            )
            currency_key = self._id(raw.get("currency_key"), "currency_key")
        except ValueError:
            raise KeyError("shipping offer is not available") from None
        item_ids = raw.get("item_ids")
        if (
            not isinstance(item_ids, list)
            or not 1 <= len(item_ids) <= _MAX_SHIPPING_ITEMS
            or any(not isinstance(value, str) for value in item_ids)
        ):
            raise KeyError("shipping offer is not available")
        try:
            normalized_items = [self._id(value, "item_id") for value in item_ids]
        except ValueError:
            raise KeyError("shipping offer is not available") from None
        if len(set(normalized_items)) != len(normalized_items):
            raise KeyError("shipping offer is not available")
        max_qty = raw.get("max_qty")
        if (
            isinstance(max_qty, bool)
            or not isinstance(max_qty, (int, float))
            or not math.isfinite(float(max_qty))
            or not 0 < float(max_qty) <= EconomyKernel.MAX_QUANTITY
        ):
            raise KeyError("shipping offer is not available")
        rental_requirement = None
        authorized = True
        try:
            storage, lease_expiry = self._controlled_destination_storage_db(
                db, campaign_id, str(actor["id"]), storage_id
            )
        except KeyError:
            if not allow_rental_requirement:
                raise
            storage, rental_requirement = self._authored_public_rental_destination_db(
                db, campaign_id, str(actor["id"]), storage_id
            )
            lease_expiry = None
            authorized = False
        source_location = str(row["location_id"])
        if source_location != str(actor.get("location") or ""):
            raise KeyError("shipping offer is not available")
        try:
            route = EconomyKernel(self.e)._route_details_db(
                db,
                campaign_id,
                source_location,
                str(storage["location_id"]),
                route_id,
            )
        except (KeyError, TypeError, ValueError):
            raise KeyError("shipping offer is not available") from None
        if float(route.get("travel_hours") or 0) <= 0:
            raise KeyError("shipping offer is not available")
        if rental_requirement is not None:
            try:
                route_state = self.e._loads(route.get("state_json") or "{}")
            except (TypeError, ValueError):
                raise KeyError("shipping offer is not available") from None
            if (
                not isinstance(route_state, Mapping)
                or route_state.get("public_player_freight") is not True
                or str(route_state.get("freight_setup_id") or "")
                != rental_requirement["freight_setup_id"]
            ):
                raise KeyError("shipping offer is not available")
        if float(route.get("cost_per_qty") or 0) > 0 and not (
            route.get("carrier_owner_kind") and route.get("carrier_owner_id")
        ):
            raise KeyError("shipping offer is not available")
        try:
            departure = datetime.fromisoformat(str(db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()["world_time"]))
            if allow_rental_requirement:
                # Options forecasts the known provider-owned dispatch minute.
                # Execute calls this after that minute has already advanced.
                departure += timedelta(minutes=1)
            scheduled_arrival = departure + timedelta(
                hours=float(route["travel_hours"])
            )
            settlement = _shipping_settlement_world_time(scheduled_arrival)
        except (TypeError, ValueError, OverflowError):
            raise KeyError("shipping offer is not available") from None
        if scheduled_arrival.tzinfo is None:
            raise KeyError("shipping offer is not available")
        if lease_expiry is not None and lease_expiry <= settlement:
            if not allow_rental_requirement:
                raise KeyError("shipping offer is not available")
            storage, rental_requirement = self._authored_public_rental_destination_db(
                db, campaign_id, str(actor["id"]), storage_id
            )
            authorized = False
        return {
            "service_id": str(row["id"]),
            "name": str(row["name"]),
            "source_location_id": source_location,
            "destination_storage_id": storage_id,
            "destination_location_id": str(storage["location_id"]),
            "destination_label": str(storage["label"]),
            "item_ids": normalized_items,
            "max_qty": float(max_qty),
            "currency_key": currency_key,
            "route": route,
            "storage": storage,
            "authorized": authorized,
            "rental_requirement": rental_requirement,
            "estimated_arrival_world_time": scheduled_arrival.isoformat(),
            "settlement_world_time": settlement.isoformat(),
        }

    def _shipping_offer_db(self, db, campaign_id, actor, service_id):
        row = db.execute(
            "SELECT * FROM town_services WHERE campaign_id=? AND id=? AND kind=?",
            (campaign_id, service_id, _SHIPPING_SERVICE_KIND),
        ).fetchone()
        if row is None:
            raise KeyError("shipping offer is not available")
        return self._decode_shipping_offer_db(db, campaign_id, actor, row)

    def _shipping_catalog_db(self, db, campaign_id, actor):
        from .equipment import EquipmentKernel

        economy = EconomyKernel(self.e)
        equipment = EquipmentKernel(self.e)
        now = datetime.fromisoformat(str(db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()["world_time"]))
        offers = []
        requirements = []
        rows = db.execute(
            f"SELECT * FROM town_services WHERE campaign_id=? AND location_id=? "
            f"AND kind=? AND {public_visibility_sql('state_json')} ORDER BY id",
            (campaign_id, actor.get("location"), _SHIPPING_SERVICE_KIND),
        )
        for row in rows:
            try:
                offer = self._decode_shipping_offer_db(
                    db, campaign_id, actor, row, allow_rental_requirement=True
                )
                route = offer["route"]
                if not offer["authorized"]:
                    rental = offer["rental_requirement"]
                    requirements.append({
                        "service_id": offer["service_id"],
                        "name": offer["name"],
                        "status": "destination_rental_required",
                        "destination": {
                            "location_id": rental["parent_location_id"],
                            "name": rental["parent_name"],
                            "depot_location_id": offer["destination_location_id"],
                            "depot_service_id": rental["depot_service_id"],
                            "depot_name": rental["depot_name"],
                            "storage_id": offer["destination_storage_id"],
                            "storage_label": offer["destination_label"],
                        },
                        "rental": {
                            "action": "rent",
                            "storage_id": offer["destination_storage_id"],
                            "rent_amount": rental["rent_amount"],
                            "currency_key": rental["currency_key"],
                            "rent_minutes": rental["rent_minutes"],
                        },
                        "travel_hours": float(route["travel_hours"]),
                        "estimated_arrival_world_time": offer[
                            "estimated_arrival_world_time"
                        ],
                        "settlement_world_time": offer["settlement_world_time"],
                        "settlement_cadence": "canonical_utc_hour",
                    })
                    if len(requirements) >= _MAX_SHIPPING_OFFERS:
                        break
                    continue
                route_available = economy._route_capacity_available_db(
                    db,
                    campaign_id,
                    route.get("id"),
                    now,
                    route.get("capacity_qty_per_day"),
                )
                items = []
                for item_id in offer["item_ids"]:
                    balance = equipment.physical_item_balance_db(
                        db, campaign_id, "character", str(actor["id"]), item_id
                    )
                    stock = float(balance["available"])
                    if stock <= 0 or not self._actor_may_ship_item_db(
                        db, campaign_id, str(actor["id"]), item_id
                    ) or not self._shipping_title_available_db(
                        db, campaign_id, str(actor["id"]), offer["storage"], item_id
                    ):
                        continue
                    item = db.execute(
                        "SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
                        (campaign_id, item_id),
                    ).fetchone()
                    maximum = min(stock, offer["max_qty"], route_available)
                    if maximum > 0:
                        items.append({
                            "item_id": item_id,
                            "name": str(item["name"]) if item is not None else item_id,
                            "available_qty": stock,
                            "max_qty": maximum,
                        })
                if not items:
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            offers.append({
                "service_id": offer["service_id"],
                "name": offer["name"],
                "destination": {
                    "storage_id": offer["destination_storage_id"],
                    "label": offer["destination_label"],
                    "location_id": offer["destination_location_id"],
                },
                "items": items,
                "currency_key": offer["currency_key"],
                "cost_per_qty": float(route.get("cost_per_qty") or 0),
                "travel_hours": float(route["travel_hours"]),
                "risk": float(route.get("risk") or 0),
                "estimated_arrival_world_time": offer[
                    "estimated_arrival_world_time"
                ],
                "settlement_world_time": offer["settlement_world_time"],
                "settlement_cadence": "canonical_utc_hour",
            })
            if len(offers) >= _MAX_SHIPPING_OFFERS:
                break
        return offers, requirements

    def _may_retrieve_db(self, db, campaign_id, actor_id, storage, item_id):
        """Seeing or renting a container never transfers another person's goods."""
        claim = db.execute(
            "SELECT state,owner_kind,owner_id FROM player_possession_claims "
            "WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",
            (campaign_id, storage["id"], item_id),
        ).fetchone()
        if claim is None:
            return str(storage["controller_character_id"] or "") == actor_id
        return str(claim["state"]) in {"shared", "abandoned"} or (
            str(claim["owner_kind"] or "") == "character"
            and str(claim["owner_id"] or "") == actor_id
        )

    def _validate_storage_transfer_db(self, db, campaign_id, actor_id, storage, item_id, action):
        held = EconomyKernel(self.e)._inventory_qty_db(db, campaign_id, "location", storage["id"], item_id)
        if action == "retrieve":
            if held <= 0 or not self._may_retrieve_db(db, campaign_id, actor_id, storage, item_id):
                raise KeyError("stored item is not available")
        elif held > 0:
            # A canonical stack has one ownership claim. Do not overwrite it by
            # mixing a second person's goods into that stack.
            claim = db.execute(
                "SELECT state,owner_kind,owner_id FROM player_possession_claims "
                "WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",
                (campaign_id, storage["id"], item_id),
            ).fetchone()
            owned = claim is not None and claim["state"] == "owned" and claim["owner_kind"] == "character" and claim["owner_id"] == actor_id
            if not owned and not (claim is None and storage["controller_character_id"] == actor_id):
                raise KeyError("stored item is not available")

    def _claim_db(self, db, campaign_id, *, holder_kind, holder_id, item_id, state, owner_kind, owner_id, terms, event_kind):
        if state not in _STATES | {"borrowed"}: raise ValueError("invalid possession state")
        encoded = self.e._dumps(dict(terms or {}))
        db.execute("""INSERT INTO player_possession_claims(campaign_id,holder_kind,holder_id,item_id,state,owner_kind,owner_id,terms_json,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,holder_kind,holder_id,item_id) DO UPDATE SET state=excluded.state,owner_kind=excluded.owner_kind,owner_id=excluded.owner_id,terms_json=excluded.terms_json,updated_at=excluded.updated_at""",
                   (campaign_id,holder_kind,holder_id,item_id,state,owner_kind,owner_id,encoded,self.e._now()))
        now = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"]
        db.execute("INSERT INTO player_possession_provenance(campaign_id,holder_kind,holder_id,item_id,event_kind,state,owner_kind,owner_id,terms_json,world_time,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (campaign_id,holder_kind,holder_id,item_id,event_kind,state,owner_kind,owner_id,encoded,now,self.e._now()))

    def _provenance_db(self, db, campaign_id, *, holder_kind, holder_id, item_id, event_kind, state, owner_kind, owner_id, terms):
        encoded = self.e._dumps(dict(terms or {}))
        world_time = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()["world_time"]
        db.execute(
            "INSERT INTO player_possession_provenance(campaign_id,holder_kind,holder_id,item_id,event_kind,state,owner_kind,owner_id,terms_json,world_time,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (campaign_id, holder_kind, holder_id, item_id, event_kind, state,
             owner_kind, owner_id, encoded, world_time, self.e._now()),
        )

    def _reserve_shipping_title_db(self, db, campaign_id, actor_id, offer, item_id, shipment_id):
        storage = offer["storage"]
        if not self._shipping_title_available_db(
            db, campaign_id, actor_id, storage, item_id
        ):
            raise KeyError("shipping destination item stack is not available")
        previous_qty = EconomyKernel(self.e)._inventory_qty_db(
            db, campaign_id, "location", str(storage["id"]), item_id
        )
        previous = db.execute(
            "SELECT state,owner_kind,owner_id,terms_json FROM player_possession_claims "
            "WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",
            (campaign_id, storage["id"], item_id),
        ).fetchone()
        previous_claim = None
        if previous is not None:
            previous_terms = self.e._loads(previous["terms_json"] or "{}")
            if not isinstance(previous_terms, Mapping):
                raise ValueError("shipping destination title is malformed")
            previous_claim = {
                "state": str(previous["state"]),
                "owner_kind": str(previous["owner_kind"] or ""),
                "owner_id": str(previous["owner_id"] or ""),
                "terms": dict(previous_terms),
            }
        terms = {
            "shipping": {
                "owner": _SHIPPING_OWNER,
                "shipment_id": shipment_id,
                "service_id": offer["service_id"],
                "previous_quantity": previous_qty,
                "previous_claim": previous_claim,
            }
        }
        # The in-transit shipment row is the reservation.  Record the expected
        # title transition as provenance, but do not create an ownership claim
        # before goods exist at the destination: cancellation or loss must not
        # let a placeholder claim capture unrelated stock.
        self._provenance_db(
            db, campaign_id, holder_kind="location", holder_id=str(storage["id"]),
            item_id=item_id, state="owned", owner_kind="character", owner_id=actor_id,
            terms=terms, event_kind="shipment_dispatched",
        )

    def _shipping_shipment_db(self, db, campaign_id, actor_id, shipment_id):
        row = db.execute(
            "SELECT * FROM economy_shipments WHERE campaign_id=? AND id=?",
            (campaign_id, shipment_id),
        ).fetchone()
        if row is None:
            raise KeyError("shipment is not available")
        try:
            state = self.e._loads(row["state_json"] or "{}")
        except (TypeError, ValueError):
            raise KeyError("shipment is not available") from None
        if not isinstance(state, Mapping) or state.get("owner") != _SHIPPING_OWNER:
            raise KeyError("shipment is not available")
        if str(state.get("actor_id") or "") != actor_id:
            raise KeyError("shipment is not available")
        command_id = str(state.get("command_id") or "")
        command = db.execute(
            "SELECT request_digest,result_json FROM player_possession_commands "
            "WHERE campaign_id=? AND command_id=?",
            (campaign_id, command_id),
        ).fetchone()
        if command is None or not str(command["request_digest"] or ""):
            raise ValueError("shipment command binding is missing")
        result = self.e._loads(command["result_json"])
        if not isinstance(result, Mapping) or any(
            str(result.get(key) or "") != expected
            for key, expected in (
                ("shipment_id", str(row["id"])),
                ("actor_id", actor_id),
                ("service_id", str(state.get("service_id") or "")),
                ("destination_storage_id", str(row["to_owner_id"])),
            )
        ):
            raise ValueError("shipment command binding conflicts")
        return row, dict(state)

    def _shipping_status_db(self, db, campaign_id, actor_id, shipment_id):
        row, _state = self._shipping_shipment_db(
            db, campaign_id, actor_id, shipment_id
        )
        try:
            settlement = _shipping_settlement_world_time(row["eta_world_time"])
        except (TypeError, ValueError):
            raise ValueError("shipment ETA is malformed") from None
        claim = db.execute(
            "SELECT state,owner_kind,owner_id FROM player_possession_claims "
            "WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",
            (campaign_id, row["to_owner_id"], row["item_id"]),
        ).fetchone()
        shipment_status = str(row["status"])
        title_state = shipment_status if shipment_status in {"lost", "cancelled"} else (
            "reserved" if shipment_status == "in_transit" else
            "owned" if claim is not None
            and str(claim["owner_kind"] or "") == "character"
            and str(claim["owner_id"] or "") == actor_id else None
        )
        return {
            "version": POSSESSIONS_VERSION,
            "action": "shipment_status",
            "shipment_id": str(row["id"]),
            "service_id": str(_state["service_id"]),
            "item_id": str(row["item_id"]),
            "qty": float(row["qty"]),
            "source_location_id": str(row["from_location_id"]),
            "destination_storage_id": str(row["to_owner_id"]),
            "destination_location_id": str(row["to_location_id"]),
            "status": str(row["status"]),
            "eta_world_time": str(row["eta_world_time"]),
            "settlement_world_time": settlement.isoformat(),
            "settlement_cadence": "canonical_utc_hour",
            "currency_key": str(row["currency_key"]),
            "shipping_cost": float(row["shipping_cost"]),
            "title_state": title_state,
            "duration_minutes": 0,
        }

    def reconcile_shipping_shipment_db(self, db, shipment, status):
        """Reconcile one marked shipment in Economy's delivery transaction."""
        row = dict(shipment)
        if status not in {"delivered", "lost"} or str(row.get("status")) != status:
            raise ValueError("shipping reconciliation status conflicts")
        campaign_id = str(row["campaign_id"])
        try:
            state = self.e._loads(row["state_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise ValueError("shipping marker is malformed") from exc
        required_state = {
            "owner", "actor_id", "service_id", "command_id",
            "destination_storage_id",
        }
        if not isinstance(state, Mapping) or set(state) != required_state or state.get("owner") != _SHIPPING_OWNER:
            raise ValueError("shipping marker is invalid")
        actor_id = self._id(state.get("actor_id"), "actor_id")
        if (
            str(row["from_owner_kind"]) != "character"
            or str(row["from_owner_id"]) != actor_id
            or str(row["to_owner_kind"]) != "location"
            or str(row["to_owner_id"]) != str(state["destination_storage_id"])
        ):
            raise ValueError("shipping owner binding conflicts")
        # This verifies the stored public receipt independently of the marker;
        # a marker alone must never authorize ownership mutations.
        self._shipping_shipment_db(db, campaign_id, actor_id, str(row["id"]))
        provenance = db.execute(
            "SELECT terms_json FROM player_possession_provenance WHERE campaign_id=? "
            "AND holder_kind='location' AND holder_id=? AND item_id=? "
            "AND event_kind='shipment_dispatched' AND owner_kind='character' "
            "AND owner_id=? ORDER BY id DESC LIMIT 1",
            (campaign_id, row["to_owner_id"], row["item_id"], actor_id),
        ).fetchone()
        claim = db.execute(
            "SELECT state,owner_kind,owner_id,terms_json FROM player_possession_claims "
            "WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",
            (campaign_id, row["to_owner_id"], row["item_id"]),
        ).fetchone()
        if provenance is None:
            raise ValueError("shipping title binding is missing")
        provenance_terms = self.e._loads(provenance["terms_json"] or "{}")
        shipping = provenance_terms.get("shipping") if isinstance(provenance_terms, Mapping) else None
        if (
            not isinstance(shipping, Mapping)
            or str(shipping.get("owner") or "") != _SHIPPING_OWNER
            or str(shipping.get("shipment_id") or "") != str(row["id"])
        ):
            raise ValueError("shipping title binding conflicts")
        previous_qty = float(shipping.get("previous_quantity", 0))
        if not math.isfinite(previous_qty) or previous_qty < 0:
            raise ValueError("shipping previous quantity is malformed")
        previous_claim = shipping.get("previous_claim")
        if previous_claim is not None and not isinstance(previous_claim, Mapping):
            raise ValueError("shipping previous title is malformed")
        current_qty = EconomyKernel(self.e)._inventory_qty_db(
            db, campaign_id, "location", str(row["to_owner_id"]), str(row["item_id"])
        )
        prior_to_arrival = current_qty - (float(row["qty"]) if status == "delivered" else 0)
        if prior_to_arrival < -1e-9:
            raise ValueError("shipping delivery inventory is missing")
        same_owner = claim is not None and (
            str(claim["state"]) == "owned"
            and str(claim["owner_kind"] or "") == "character"
            and str(claim["owner_id"] or "") == actor_id
        )
        # Quantity is live, not frozen at dispatch: the owner may legally store
        # or retrieve their existing destination stock while freight travels.
        # A delivered quantity can merge only into an empty/unclaimed stack or
        # the same actor's still-owned stack.  Loss mutates no destination stock
        # or title, so it records provenance without policing unrelated changes.
        if status == "delivered" and (
            (claim is not None and not same_owner)
            or (prior_to_arrival > 1e-9 and not same_owner)
        ):
            raise ValueError("shipping destination title changed in transit")
        if db.execute(
            "SELECT 1 FROM player_possession_provenance WHERE campaign_id=? "
            "AND holder_kind='location' AND holder_id=? AND item_id=? AND event_kind=? "
            "AND json_extract(terms_json,'$.shipment_id')=? LIMIT 1",
            (campaign_id, row["to_owner_id"], row["item_id"],
             f"shipment_{status}", row["id"]),
        ).fetchone() is None:
            terminal = {
                "holder_kind": "location", "holder_id": str(row["to_owner_id"]),
                "item_id": str(row["item_id"]), "event_kind": f"shipment_{status}",
                "state": "owned" if status == "delivered" else "lost",
                "owner_kind": "character", "owner_id": actor_id,
                "terms": {"shipment_id": str(row["id"]), "service_id": str(state["service_id"])},
            }
            if status == "delivered" and not same_owner:
                self._claim_db(db, campaign_id, **terminal)
            else:
                self._provenance_db(db, campaign_id, **terminal)

    def _transfer_db(self, db, campaign_id, source_kind, source_id, target_kind, target_id, item_id, qty):
        economy = EconomyKernel(self.e)
        economy._adjust_inventory_db(db, campaign_id, source_kind, source_id, item_id, -qty)
        economy._adjust_inventory_db(db, campaign_id, target_kind, target_id, item_id, qty)

    def save_storage_db(self, db: sqlite3.Connection, campaign_id: str, storage_id: str, *, location_id: str, kind: str, label: str, visibility: str="public", controller_character_id: str|None=None, terms: Mapping[str,Any]|None=None, state: Mapping[str,Any]|None=None) -> dict[str,Any]:
        """Save a trusted storage inside the caller's already-open transaction.

        ``state=None`` preserves state for an existing storage while giving a
        newly-created storage the safe active default.  Supplying ``state`` is
        an explicit trusted lifecycle update; its fields are retained and it
        receives ``active=True`` only when that field was omitted.
        """
        if not db.in_transaction:
            raise RuntimeError("storage save requires an outer transaction")
        storage_id, location_id = self._id(storage_id,"storage_id"), self._id(location_id,"location_id")
        kind, visibility = str(kind).lower(), str(visibility).lower()
        if kind not in _KINDS or visibility not in {"public","private"} or not isinstance(label,str) or not label.strip(): raise ValueError("invalid storage configuration")
        controller = self._id(controller_character_id,"controller_character_id") if controller_character_id else None
        term_map = dict(terms or {})
        if state is not None and not isinstance(state, Mapping): raise ValueError("storage state must be a mapping")
        state_map = None if state is None else dict(state)
        if state_map is not None:
            state_map.setdefault("active", True)
            if not isinstance(state_map["active"], bool): raise ValueError("storage state active must be boolean")
        if storage_id != location_id or not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?",(campaign_id,location_id)).fetchone(): raise KeyError("storage_id must name its existing location asset")
        if controller and not db.execute("SELECT 1 FROM characters WHERE campaign_id=? AND id=?",(campaign_id,controller)).fetchone(): raise KeyError("unknown storage controller")
        if state_map is None:
            # Do not accidentally reactivate a destroyed storage through an
            # ordinary metadata refresh.  Older rows with '{}' remain active
            # because reads treat a missing active flag as true.
            db.execute("""INSERT INTO player_possession_storages(campaign_id,id,location_id,kind,label,visibility,controller_character_id,terms_json,state_json,updated_at)
                          VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,id) DO UPDATE SET location_id=excluded.location_id,kind=excluded.kind,label=excluded.label,visibility=excluded.visibility,controller_character_id=excluded.controller_character_id,terms_json=excluded.terms_json,updated_at=excluded.updated_at""",
                       (campaign_id,storage_id,location_id,kind,label.strip()[:120],visibility,controller,self.e._dumps(term_map),self.e._dumps({"active": True}),self.e._now()))
        else:
            db.execute("""INSERT INTO player_possession_storages(campaign_id,id,location_id,kind,label,visibility,controller_character_id,terms_json,state_json,updated_at)
                          VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,id) DO UPDATE SET location_id=excluded.location_id,kind=excluded.kind,label=excluded.label,visibility=excluded.visibility,controller_character_id=excluded.controller_character_id,terms_json=excluded.terms_json,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                       (campaign_id,storage_id,location_id,kind,label.strip()[:120],visibility,controller,self.e._dumps(term_map),self.e._dumps(state_map),self.e._now()))
        return {"storage_id":storage_id,"location_id":location_id,"kind":kind}

    def save_storage(self, campaign_id: str, storage_id: str, *, location_id: str, kind: str, label: str, visibility: str="public", controller_character_id: str|None=None, terms: Mapping[str,Any]|None=None, state: Mapping[str,Any]|None=None) -> dict[str,Any]:
        """Trusted setup hook; public turns cannot create or edit storages."""
        with self.e._write_db() as db:
            return self.save_storage_db(
                db, campaign_id, storage_id, location_id=location_id, kind=kind,
                label=label, visibility=visibility,
                controller_character_id=controller_character_id, terms=terms,
                state=state,
            )

    def validate_references_db(self, db, campaign_id, actor_id, parameters):
        actor=self._actor_db(db,campaign_id,actor_id); action=str(parameters["action"])
        if action in {"options","status"}: return
        if action == "shipment_status":
            self._shipping_shipment_db(
                db, campaign_id, actor_id,
                self._id(parameters.get("shipment_id"), "shipment_id"),
            )
            return
        if action == "dispatch":
            from .equipment import EquipmentKernel

            service_id = self._id(parameters.get("service_id"), "service_id")
            item_id = self._id(parameters.get("item_id"), "item_id")
            offer = self._shipping_offer_db(db, campaign_id, actor, service_id)
            if item_id not in offer["item_ids"]:
                raise KeyError("shipping item is not available")
            qty = parameters.get("qty")
            if (
                isinstance(qty, bool) or not isinstance(qty, (int, float))
                or not math.isfinite(float(qty)) or float(qty) <= 0
                or float(qty) > float(offer["max_qty"])
            ):
                raise ValueError("shipping quantity is not available")
            economy = EconomyKernel(self.e)
            stock = float(EquipmentKernel(self.e).physical_item_balance_db(
                db, campaign_id, "character", actor_id, item_id
            )["available"])
            if stock + 1e-9 < float(qty) or not self._actor_may_ship_item_db(
                db, campaign_id, actor_id, item_id
            ):
                raise ValueError("shipping inventory is not available")
            route = offer["route"]
            now = datetime.fromisoformat(str(db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()["world_time"]))
            capacity = economy._route_capacity_available_db(
                db, campaign_id, route.get("id"), now,
                route.get("capacity_qty_per_day"),
            )
            if float(qty) > capacity + 1e-9:
                raise ValueError("shipping route capacity is not available")
            if not self._shipping_title_available_db(
                db, campaign_id, actor_id, offer["storage"], item_id
            ):
                raise ValueError("shipping destination item stack is not available")
            return
        if action in {"store","retrieve","rent","mark"}:
            storage, _ = self._storage_db(db,campaign_id,actor,str(parameters["storage_id"]),mutate=False)
            if action != "rent":
                source = ("character", actor_id) if action == "store" else ("location", storage["id"])
                if not self._visible_stock_db(db, campaign_id, *source, parameters["item_id"]):
                    raise KeyError("property unavailable")
            if action in {"store", "retrieve"}:
                self._validate_storage_transfer_db(db, campaign_id, actor_id, storage, str(parameters["item_id"]), action)
            elif action == "mark" and db.execute(
                "SELECT 1 FROM economy_shipments WHERE campaign_id=? AND "
                "to_owner_kind='location' AND to_owner_id=? AND item_id=? "
                "AND status='in_transit' LIMIT 1",
                (campaign_id, storage["id"], str(parameters["item_id"])),
            ).fetchone():
                raise ValueError("property state cannot change while freight is in transit")
        if action in {"gift", "lend", "reclaim", "restitute"}:
            source = ("npc", parameters["npc_id"]) if action == "reclaim" else ("character", actor_id)
            if not self._visible_stock_db(db, campaign_id, *source, parameters["item_id"]):
                raise KeyError("property unavailable")
            npc=db.execute(f"SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=? AND {public_visibility_sql('stats_json')}",(campaign_id,parameters["npc_id"])).fetchone()
            if npc is None or str(npc["location"] or "") != str(actor.get("location") or "") or str(npc["status"] or "alive")!="alive" or int(npc["hp"])<=0: raise KeyError("counterparty is not available")
            if action != "gift":
                from .property_lifecycle import validate_handover_db
                validate_handover_db(self.e, db, campaign_id, actor_id, parameters)

    def quote_duration(self,campaign_id,actor_id,parameters): return 0 if parameters.get("action") in {"options","status","shipment_status"} else 1

    def interact(self,campaign_id,action,actor_kind,actor_id,params):
        if actor_kind!="character" or not actor_id: raise ValueError("possessions requires a character actor")
        action=str(action).lower(); values=dict(params); values.pop("action",None); key=values.pop("_server_execution_key",None)
        if action not in {"options","status","shipment_status"} and (not isinstance(key,str) or not key): raise ValueError("possessions mutation requires a server execution key")
        if action == "shipment_status":
            if set(values) != {"shipment_id"}:
                raise ValueError("shipment_status requires only shipment_id")
            with self.e._db() as db:
                self._actor_db(db,campaign_id,actor_id)
                return self._shipping_status_db(
                    db, campaign_id, actor_id,
                    self._id(values["shipment_id"], "shipment_id"),
                )
        if action in {"options","status"}:
            if values:
                raise ValueError(f"{action} takes no parameters")
            with self.e._db() as db:
                actor=self._actor_db(db,campaign_id,actor_id)
                rows=db.execute("SELECT * FROM player_possession_storages WHERE campaign_id=? AND location_id=? ORDER BY id",(campaign_id,actor.get("location"))).fetchall()
                stores=[]
                for row in rows:
                    try: _, leased=self._storage_db(db,campaign_id,actor,str(row["id"]),mutate=False); stores.append(self._storage_projection_db(db,campaign_id,actor,row,leased))
                    except (KeyError,PermissionError): pass
                claims=[dict(r) for r in db.execute("SELECT item_id,state,owner_kind,owner_id,terms_json FROM player_possession_claims WHERE campaign_id=? AND holder_kind='character' AND holder_id=? ORDER BY item_id",(campaign_id,actor_id))]
                for claim in claims: claim["terms"]=self.e._loads(claim.pop("terms_json"))
                shipping_offers, shipping_requirements = self._shipping_catalog_db(
                    db, campaign_id, actor
                )
                from .property_lifecycle import project_db
                extra = project_db(self.e, db, campaign_id, actor, stores)
                return {"version":POSSESSIONS_VERSION,"action":action,"location_id":actor.get("location"),"storages":stores,"claims":claims,"shipping_offers":shipping_offers,"shipping_requirements":shipping_requirements,"duration_minutes":0, **extra}
        command_id="possessions:"+_digest(key); digest=_digest({"actor":actor_id,"action":action,"parameters":values})
        with self.e._write_db() as db:
            prior=db.execute("SELECT request_digest,result_json FROM player_possession_commands WHERE campaign_id=? AND command_id=?",(campaign_id,command_id)).fetchone()
            if prior:
                if str(prior["request_digest"])!=digest: raise ValueError("PLAYER_POSSESSIONS_IDEMPOTENCY_CONFLICT")
                return self.e._loads(prior["result_json"])
            actor=self._actor_db(db,campaign_id,actor_id)
            advanced = None
            if action == "dispatch":
                # Pay the provider-owned minute first, then bind the departure
                # to the resulting canonical campaign time.  Every operation
                # remains in this transaction, so a later rejection restores
                # time, money, inventory, title and route capacity together.
                advanced = SimulationKernel(self.e).advance_db(
                    db, campaign_id, 1,
                    reason="A character arranged freight transport.",
                )
                actor=self._actor_db(db,campaign_id,actor_id)
            self.validate_references_db(db,campaign_id,actor_id,{"action":action,**values})
            item_id=values.get("item_id"); qty=float(values.get("qty",1.0))
            if action in _MUTATIONS and action not in {"rent"} and (not isinstance(item_id,str) or not math.isfinite(qty) or qty<=0): raise ValueError("item_id and positive qty are required")
            if action in {"store","retrieve"}:
                storage,_=self._storage_db(db,campaign_id,actor,str(values["storage_id"]),mutate=True); src=("character",actor_id) if action=="store" else ("location",str(storage["location_id"])); dst=("location",str(storage["location_id"])) if action=="store" else ("character",actor_id)
                self._transfer_db(db,campaign_id,*src,*dst,item_id,qty); self._claim_db(db,campaign_id,holder_kind=dst[0],holder_id=dst[1],item_id=item_id,state="owned",owner_kind="character",owner_id=actor_id,terms={},event_kind=action); outcome={"storage_id":str(storage["id"]),"item_id":item_id,"qty":qty}
                from .property_lifecycle import storage_clock_db
                outcome.update(storage_clock_db(self.e, db, campaign_id, storage["id"], item_id, action))
            elif action in {"lend", "reclaim", "restitute"}:
                from .property_lifecycle import handover_db
                outcome = handover_db(self, db, campaign_id, actor_id, action, values["npc_id"], item_id, qty)
            elif action == "gift":
                npc_id=str(values["npc_id"]); source=("character",actor_id); target=("npc",npc_id)
                self._transfer_db(db,campaign_id,*source,*target,item_id,qty)
                self._claim_db(db,campaign_id,holder_kind=target[0],holder_id=target[1],item_id=item_id,state="owned",owner_kind=target[0],owner_id=target[1],terms={},event_kind=action); outcome={"npc_id":npc_id,"item_id":item_id,"qty":qty,"state":"owned"}
            elif action=="rent":
                storage,_=self._storage_db(db,campaign_id,actor,str(values["storage_id"]),mutate=True); terms=self.e._loads(storage["terms_json"] or "{}")
                amount=float(terms.get("rent_amount",0)); minutes=int(terms.get("rent_minutes",0)); currency=str(terms.get("currency_key","gp"))
                if amount<=0 or minutes<=0: raise ValueError("storage has no public rental terms")
                EconomyKernel(self.e)._transfer_balance_db(db,campaign_id,"character",actor_id,"location",str(storage["location_id"]),currency,amount)
                # The purchased interval begins when this one-minute action
                # completes, not before its provider-owned time is paid.
                now=datetime.fromisoformat(str(db.execute("SELECT world_time FROM campaigns WHERE id=?",(campaign_id,)).fetchone()["world_time"])); expiry=(now+timedelta(minutes=minutes+1)).isoformat()
                db.execute("INSERT INTO player_possession_access(campaign_id,storage_id,character_id,expires_world_time,source,updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT(campaign_id,storage_id,character_id) DO UPDATE SET expires_world_time=excluded.expires_world_time,source=excluded.source,updated_at=excluded.updated_at",(campaign_id,str(storage["id"]),actor_id,expiry,"public_rental",self.e._now())); outcome={"storage_id":str(storage["id"]),"amount":amount,"currency_key":currency,"expires_world_time":expiry}
            elif action=="mark":
                storage,_=self._storage_db(db,campaign_id,actor,str(values["storage_id"]),mutate=True); state=str(values.get("state") or "").lower()
                claim=db.execute("SELECT state,owner_kind,owner_id FROM player_possession_claims WHERE campaign_id=? AND holder_kind='location' AND holder_id=? AND item_id=?",(campaign_id,str(storage["id"]),item_id)).fetchone()
                held=EconomyKernel(self.e)._inventory_qty_db(db,campaign_id,"location",str(storage["id"]),item_id)
                if (state not in {"shared","lost","abandoned"} or held <= 0 or claim is None
                        or claim["state"] != "owned" or claim["owner_kind"] != "character"
                        or claim["owner_id"] != actor_id):
                    raise PermissionError("property claim transition is not available")
                self._claim_db(db, campaign_id, holder_kind="location", holder_id=storage["id"], item_id=item_id,
                               state=state, owner_kind=None if state == "abandoned" else "character",
                               owner_id=None if state == "abandoned" else actor_id, terms={}, event_kind="marked")
                outcome={"storage_id":str(storage["id"]),"item_id":item_id,"state":state}
            elif action=="dispatch":
                offer=self._shipping_offer_db(
                    db,campaign_id,actor,self._id(values["service_id"],"service_id")
                )
                shipment_id="player-shipment:"+_digest(command_id)[:32]
                self._reserve_shipping_title_db(
                    db,campaign_id,actor_id,offer,str(item_id),shipment_id
                )
                shipment=EconomyKernel(self.e)._create_shipment_db(
                    db,campaign_id,shipment_id,
                    from_owner_kind="character",from_owner_id=actor_id,
                    to_owner_kind="location",to_owner_id=offer["destination_storage_id"],
                    from_location_id=str(actor.get("location") or ""),
                    to_location_id=offer["destination_location_id"],
                    item_id=str(item_id),qty=qty,
                    route_id=str(offer["route"]["id"]),
                    currency_key=offer["currency_key"],goods_value=0.0,
                    state={
                        "owner":_SHIPPING_OWNER,"actor_id":actor_id,
                        "service_id":offer["service_id"],"command_id":command_id,
                        "destination_storage_id":offer["destination_storage_id"],
                    },
                )
                outcome={
                    "shipment_id":shipment_id,"actor_id":actor_id,
                    "service_id":offer["service_id"],"item_id":str(item_id),
                    "qty":qty,"status":"in_transit",
                    "source_location_id":str(actor.get("location") or ""),
                    "destination_storage_id":offer["destination_storage_id"],
                    "destination_location_id":offer["destination_location_id"],
                    "eta_world_time":shipment["eta_world_time"],
                    "settlement_world_time":_shipping_settlement_world_time(
                        shipment["eta_world_time"]
                    ).isoformat(),
                    "settlement_cadence":"canonical_utc_hour",
                    "currency_key":offer["currency_key"],
                    "shipping_cost":shipment["shipping_cost"],
                }
            else: raise ValueError("unknown possessions action")
            # This provider owns time. Keep its clock advance, inventory changes
            # and replay receipt in the same transaction; otherwise a successful
            # transfer leaves the router with an unpaid time commitment.
            if advanced is None:
                advanced = SimulationKernel(self.e).advance_db(
                    db, campaign_id, 1, reason="A character managed possessions."
                )
            revision=int(advanced["revision"])
            self.e._insert_event(
                db, campaign_id, revision, "player_possessions",
                f"Player possessions action: {action}.",
                region=actor.get("location"), actor_id=actor_id,
                payload={"action": action, **outcome}, sensitivity="PRIVATE",
                scope_type="ENTITY", principal_kind="character", principal_id=actor_id,
            )
            result={"version":POSSESSIONS_VERSION,"action":action,"success":True,"revision":revision,"duration_minutes":1,**outcome}
            db.execute("INSERT INTO player_possession_commands(campaign_id,command_id,request_digest,result_json,created_at) VALUES(?,?,?,?,?)",(campaign_id,command_id,digest,self.e._dumps(result),self.e._now()))
            return result
