"""Bounded settlement provisioning over canonical Economy and Population state.

This adapter owns no wallet, inventory, receipt, or scheduler.  CivilizationKernel
owns those concerns and invokes the two methods below inside its savepoint.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from .economy import EconomyKernel
from .population import PopulationKernel

MAX_CANDIDATES = 16


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("civilization economy time must be timezone-aware")
    return value.astimezone(timezone.utc)


def _stable_id(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return "civ-econ:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:40]


class CivilizationEconomyKernel:
    """Choose one finite, local food provisioning action per civilization cycle."""

    def __init__(self, engine):
        self.e = engine

    @staticmethod
    def _number(value: Any, name: str, *, minimum: float = 0.0, maximum: float = 1_000_000_000_000.0) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite")
        result = float(value)
        if result < minimum or result > maximum:
            raise ValueError(f"{name} is out of range")
        return result

    def _scope_db(self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any]) -> tuple[str, str, str, dict[str, Any]]:
        if not isinstance(scope, Mapping) or set(scope) != {"id", "domain", "faction_id", "location_id", "policy"}:
            raise ValueError("civilization economy scope fields are invalid")
        if scope["domain"] != "economy":
            raise ValueError("civilization economy adapter requires economy domain")
        scope_id = self.e._clean_id(scope["id"])
        faction_id = self.e._clean_id(scope["faction_id"])
        location_id = self.e._clean_id(scope["location_id"])
        policy = dict(scope["policy"]) if isinstance(scope["policy"], Mapping) else None
        if policy is None:
            raise ValueError("civilization economy policy must be an object")
        if not db.execute("SELECT 1 FROM factions WHERE campaign_id=? AND id=?", (campaign_id, faction_id)).fetchone():
            raise KeyError("unknown civilization economy faction")
        if not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location_id)).fetchone():
            raise KeyError("unknown civilization economy location")
        return scope_id, faction_id, location_id, policy

    def _policy(self, policy: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {"enabled", "allow_location_budget", "allow_local_public_markets", "currency_key", "food"}
        if set(policy) - allowed:
            raise ValueError("unknown civilization economy policy fields")
        enabled = policy.get("enabled", True)
        budget = policy.get("allow_location_budget")
        local_markets = policy.get("allow_local_public_markets")
        if not isinstance(enabled, bool) or not isinstance(budget, bool) or not isinstance(local_markets, bool):
            raise ValueError("civilization economy policy flags must be booleans")
        currency = policy.get("currency_key")
        if not isinstance(currency, str) or not currency or len(currency) > 40:
            raise ValueError("civilization economy currency_key is invalid")
        food = policy.get("food")
        if not isinstance(food, Mapping):
            raise ValueError("civilization economy food policy is required")
        food = dict(food)
        food_allowed = {"daily_units_per_person", "reserve_floor_days", "max_purchase_units_per_day", "market_demand_takeover"}
        if set(food) - food_allowed:
            raise ValueError("unknown civilization food policy fields")
        daily = self._number(food.get("daily_units_per_person"), "daily_units_per_person", minimum=1e-9)
        floor = self._number(food.get("reserve_floor_days"), "reserve_floor_days")
        maximum = self._number(food.get("max_purchase_units_per_day"), "max_purchase_units_per_day")
        takeover_raw = food.get("market_demand_takeover", [])
        if not isinstance(takeover_raw, list) or len(takeover_raw) > 64:
            raise ValueError("market_demand_takeover must be a bounded list")
        takeovers: list[tuple[str, str]] = []
        for raw in takeover_raw:
            if not isinstance(raw, Mapping) or set(raw) != {"market_id", "item_id"}:
                raise ValueError("market demand takeover entry is invalid")
            takeovers.append((self.e._clean_id(raw["market_id"]), self.e._clean_id(raw["item_id"])))
        if len(set(takeovers)) != len(takeovers):
            raise ValueError("market demand takeover entries must be unique")
        return {"enabled": enabled, "allow_location_budget": budget, "allow_local_public_markets": local_markets, "currency_key": currency, "daily_units_per_person": daily, "reserve_floor_days": floor, "max_purchase_units_per_day": maximum, "takeovers": tuple(takeovers)}

    def _food_market_options_db(self, db: sqlite3.Connection, campaign_id: str, location_id: str, currency_key: str) -> list[dict[str, Any]]:
        economy = EconomyKernel(self.e)
        rows = db.execute(
            """SELECT mi.market_id,mi.item_id,m.owner_kind,m.owner_id
               FROM economy_market_items mi JOIN economy_markets m
                 ON m.campaign_id=mi.campaign_id AND m.id=mi.market_id
               WHERE mi.campaign_id=? AND mi.enabled=1 AND m.active=1
                 AND m.visibility='public' AND m.location_id=? AND m.currency_key=?
               ORDER BY mi.market_id,mi.item_id""",
            (campaign_id, location_id, currency_key),
        ).fetchall()
        options: list[dict[str, Any]] = []
        for row in rows:
            if row["owner_kind"] == "location" and str(row["owner_id"]) == location_id:
                continue
            item = db.execute("SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, row["item_id"])).fetchone()
            if not item:
                continue
            metadata = self.e._loads(item["metadata_json"] or "{}")
            try:
                units = self._number(metadata.get("population_food_units"), "population_food_units", minimum=1e-9)
                quote = economy._quote_db(db, campaign_id, str(row["market_id"]), str(row["item_id"]))
                stock = economy._inventory_qty_db(db, campaign_id, str(row["owner_kind"]), str(row["owner_id"]), str(row["item_id"]))
            except (KeyError, TypeError, ValueError):
                continue
            if stock > 1e-9 and float(quote["buy_price"]) >= 0:
                options.append({"market_id": str(row["market_id"]), "item_id": str(row["item_id"]), "units_per_item": units, "stock": stock, "unit_price": float(quote["buy_price"])})
        return options

    def _takeovers_db(self, db: sqlite3.Connection, campaign_id: str, location_id: str, configured: tuple[tuple[str, str], ...]) -> set[tuple[str, str]]:
        if not configured:
            return set()
        valid = {(str(row["id"]), str(item["item_id"])) for row in db.execute("SELECT id FROM economy_markets WHERE campaign_id=? AND location_id=? AND active=1 AND visibility='public'", (campaign_id, location_id)).fetchall() for item in db.execute("SELECT item_id FROM economy_market_items WHERE campaign_id=? AND market_id=? AND enabled=1", (campaign_id, row["id"])).fetchall()}
        requested = set(configured)
        if not requested <= valid:
            raise ValueError("market demand takeover must reference local public market items")
        return requested

    def _provisioned_today_db(self, db: sqlite3.Connection, campaign_id: str, scope_id: str, when: datetime) -> bool:
        """Prevent an hourly scope from consuming the settlement more than daily."""
        start = when.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        return db.execute(
            """SELECT 1 FROM civilization_decisions
               WHERE campaign_id=? AND scope_id=? AND status='executed'
                 AND world_time>=? AND world_time<? LIMIT 1""",
            (campaign_id, scope_id, start.isoformat(), end.isoformat()),
        ).fetchone() is not None

    def configure_db(self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any], *, enabled: bool) -> dict[str, Any]:
        """Validate an authored scope and atomically reconcile its explicit takeover."""
        if not isinstance(enabled, bool):
            raise ValueError("civilization economy enabled must be boolean")
        scope_id, _faction_id, location_id, raw_policy = self._scope_db(db, campaign_id, scope)
        policy = self._policy(raw_policy)
        # Validate references even while disabled, so enabling cannot reveal a
        # latent remote/private demand takeover.
        configured = self._takeovers_db(db, campaign_id, location_id, policy["takeovers"])
        wanted = configured if enabled and policy["enabled"] else set()
        changed = EconomyKernel(self.e).reconcile_civilization_market_demand_db(
            db, campaign_id, scope_id, location_id, wanted
        )
        return {"status": "configured", "scope_id": scope_id, "takeovers": len(wanted), "changed": changed}


    def propose_db(self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any], when: datetime) -> list[dict[str, Any]]:
        scope_id, faction_id, location_id, raw_policy = self._scope_db(db, campaign_id, scope)
        policy = self._policy(raw_policy)
        when = _utc(when)
        if self._provisioned_today_db(db, campaign_id, scope_id, when):
            return []
        if not policy["enabled"]:
            return []
        population = PopulationKernel(self.e)
        reserve = population.controlled_food_reserve_db(db, campaign_id, location_id, policy["daily_units_per_person"])
        daily_need = float(reserve["daily_need"])
        target_units = daily_need * policy["reserve_floor_days"]
        deficit = max(0.0, target_units - float(reserve["food_units"]))
        candidates: list[dict[str, Any]] = []
        procurement_allowed = (
            policy["allow_location_budget"]
            and policy["allow_local_public_markets"]
        )
        balance = (
            EconomyKernel(self.e)._balance_db(
                db, campaign_id, "location", location_id, policy["currency_key"]
            )
            if procurement_allowed else 0.0
        )
        if procurement_allowed and deficit > 1e-9 and balance > 1e-9:
            for option in self._food_market_options_db(db, campaign_id, location_id, policy["currency_key"]):
                max_qty = min(float(option["stock"]), deficit / float(option["units_per_item"]), policy["max_purchase_units_per_day"] / float(option["units_per_item"]))
                if float(option["unit_price"]) > 1e-9:
                    max_qty = min(max_qty, balance / float(option["unit_price"]))
                if max_qty <= 1e-9:
                    continue
                args = {"market_id": option["market_id"], "item_id": option["item_id"], "qty": round(max_qty, 9)}
                candidate_id = _stable_id({"scope_id": scope_id, "day": when.date().isoformat(), "kind": "provision", **args})
                candidates.append({"id": candidate_id, "kind": "provision", "score": deficit + float(option["units_per_item"]), "evidence": [f"location:{location_id}", f"market:{option['market_id']}", f"item:{option['item_id']}"], "arguments": args})
        if not candidates and (daily_need > 1e-9 or float(reserve["food_units"]) > 1e-9):
            candidate_id = _stable_id({"scope_id": scope_id, "day": when.date().isoformat(), "kind": "provision", "market_id": None, "item_id": None, "qty": 0.0})
            candidates.append({"id": candidate_id, "kind": "provision", "score": max(0.0, daily_need - float(reserve["food_units"])), "evidence": [f"location:{location_id}"], "arguments": {"market_id": None, "item_id": None, "qty": 0.0}})
        return sorted(candidates, key=lambda item: (-float(item["score"]), item["id"]))[:MAX_CANDIDATES]

    def execute_db(self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any], candidate: Mapping[str, Any], *, revision: int, when: datetime, decision_key: str, emit: Callable[..., Any] | None = None) -> dict[str, Any]:
        scope_id, faction_id, location_id, raw_policy = self._scope_db(db, campaign_id, scope)
        policy = self._policy(raw_policy)
        when = _utc(when)
        if not policy["enabled"]:
            raise ValueError("civilization economy policy is not executable")
        if self._provisioned_today_db(db, campaign_id, scope_id, when):
            return {"status": "replayed", "scope_id": scope_id, "location_id": location_id}
        if not isinstance(candidate, Mapping) or set(candidate) != {"id", "kind", "score", "evidence", "arguments"} or candidate.get("kind") != "provision":
            raise ValueError("civilization provisioning candidate is invalid")
        arguments = candidate.get("arguments")
        if not isinstance(arguments, Mapping) or set(arguments) != {"market_id", "item_id", "qty"}:
            raise ValueError("civilization provisioning arguments are invalid")
        expected_id = _stable_id({
            "scope_id": scope_id, "day": when.date().isoformat(), "kind": "provision",
            "market_id": arguments["market_id"], "item_id": arguments["item_id"],
            "qty": round(float(arguments["qty"]), 9),
        })
        if candidate["id"] != expected_id:
            raise ValueError("civilization provisioning candidate identity is invalid")
        market_id, item_id, qty = arguments["market_id"], arguments["item_id"], arguments["qty"]
        if (
            (market_id is not None or item_id is not None)
            and (
                not policy["allow_location_budget"]
                or not policy["allow_local_public_markets"]
            )
        ):
            raise ValueError(
                "civilization procurement requires explicit local budget and market permissions"
            )
        takeovers = self._takeovers_db(db, campaign_id, location_id, policy["takeovers"])
        EconomyKernel(self.e).reconcile_civilization_market_demand_db(db, campaign_id, scope_id, location_id, takeovers)
        procurement_emit: Callable[..., Any] | None = None
        if emit:
            def procurement_emit(event_type, summary, payload, region, event_when, **_ignored):
                private_payload = dict(payload)
                private_payload["perceivable"] = False
                return emit(event_type, summary, private_payload, region, event_when,
                            sensitivity="PRIVATE", scope_type="ENTITY",
                            principal_kind="faction", principal_id=faction_id)

        purchase: dict[str, Any] | None = None
        if market_id is not None or item_id is not None:
            if not isinstance(market_id, str) or not isinstance(item_id, str):
                raise ValueError("civilization provisioning market arguments are invalid")
            qty = self._number(qty, "provisioning qty", minimum=1e-9)
            options = {(row["market_id"], row["item_id"]): row for row in self._food_market_options_db(db, campaign_id, location_id, policy["currency_key"])}
            option = options.get((market_id, item_id))
            if option is None:
                raise ValueError("civilization provisioning market option is no longer eligible")
            reserve = PopulationKernel(self.e).controlled_food_reserve_db(db, campaign_id, location_id, policy["daily_units_per_person"])
            allowed = min(float(option["stock"]), max(0.0, float(reserve["daily_need"]) * policy["reserve_floor_days"] - float(reserve["food_units"])) / float(option["units_per_item"]), policy["max_purchase_units_per_day"] / float(option["units_per_item"]))
            price = float(option["unit_price"])
            if price > 1e-9:
                allowed = min(allowed, EconomyKernel(self.e)._balance_db(db, campaign_id, "location", location_id, policy["currency_key"]) / price)
            if qty > allowed + 1e-9:
                raise ValueError("civilization provisioning qty exceeds current finite capacity")
            purchase = EconomyKernel(self.e).procure_location_from_public_market_db(db, campaign_id, location_id, market_id, item_id, qty, revision=revision, when=when, decision_key=decision_key, emit=procurement_emit)
        elif qty not in (0, 0.0):
            raise ValueError("stock-only provisioning must have zero qty")
        population = PopulationKernel(self.e)
        current = population.controlled_food_reserve_db(db, campaign_id, location_id, policy["daily_units_per_person"])
        consumption = population.consume_controlled_food_db(db, campaign_id, location_id, float(current["daily_need"]), policy["daily_units_per_person"], when)
        result = {"status": "provisioned", "scope_id": scope_id, "location_id": location_id, "purchase": purchase, "consumption": consumption}
        if emit:
            emit("civilization_provisioned", "Settlement provisioned from controlled food reserves",
                 {"scope_id": scope_id, "location_id": location_id, "consumed_food_units": consumption["consumed_food_units"],
                  "unserved_food_units": consumption["unserved_food_units"], "reserve_days": consumption["reserve_days"], "perceivable": False},
                 location_id, when, sensitivity="PRIVATE", scope_type="ENTITY",
                 principal_kind="faction", principal_id=faction_id)
        return result
