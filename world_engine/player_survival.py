"""Opt-in, server-authoritative survival needs for player characters.

This module deliberately owns no inventory, weather, or actor-condition model.
It consumes the simulation inventory ledger, reads authored item metadata and the
environment's current weather rows, and applies only namespaced entries to the
existing character condition list.  It is not wired into the global scheduler:
``advance_db`` is a transaction-owned callback for that integration point.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .public_visibility import is_publicly_visible, public_visibility_sql

if TYPE_CHECKING:
    from .engine import WorldEngine


SURVIVAL_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_survival (
    campaign_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    hunger REAL NOT NULL DEFAULT 0 CHECK(hunger BETWEEN 0 AND 100),
    thirst REAL NOT NULL DEFAULT 0 CHECK(thirst BETWEEN 0 AND 100),
    fatigue REAL NOT NULL DEFAULT 0 CHECK(fatigue BETWEEN 0 AND 100),
    exposure REAL NOT NULL DEFAULT 0 CHECK(exposure BETWEEN 0 AND 100),
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, character_id),
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS player_survival_operations (
    campaign_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    operation_type TEXT NOT NULL CHECK(operation_type IN ('consume','advance')),
    request_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, character_id, operation_id),
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);
"""


_DEFAULT_CONFIG = {
    "hunger_per_hour": 1.0,
    "thirst_per_hour": 1.5,
    "fatigue_per_hour": 0.5,
    "exposure_per_hour": 3.0,
    "condition_threshold": 75.0,
}
_NEEDS = ("hunger", "thirst", "fatigue", "exposure")
_CONDITIONS = {
    "hunger": "survival_hungry",
    "thirst": "survival_thirsty",
    "fatigue": "survival_fatigued",
    "exposure": "survival_exposed",
}
_FALLBACK_WEATHER_STRESS = {
    "clear": 0.0,
    "cloudy": 0.05,
    "fog": 0.1,
    "wind": 0.2,
    "rain": 0.35,
    "snow": 0.65,
    "storm": 0.75,
    "heatwave": 0.8,
    "cold_snap": 0.8,
}
_SURVIVAL_ITEM_KEYS = frozenset({"nutrition", "hydration", "protection", "carry_protection", "treatment"})
_PROTECTION_KEYS = frozenset({"all", "cold", "heat", *_FALLBACK_WEATHER_STRESS})


class PlayerSurvivalKernel:
    """Small durable survival domain kernel.

    Public methods are trusted server operations.  The public action router
    should authenticate actor ownership and supply an execution key as
    ``operation_id``; it must never accept caller-authored nutrition, weather,
    protection, or resulting need values.
    """

    def __init__(self, engine: WorldEngine) -> None:
        self.e = engine

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        # The engine has a transaction-preserving script executor.  SQLite's
        # executescript would commit the surrounding initialization transaction.
        for statement in SURVIVAL_SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)

    def _now(self) -> str:
        return self.e._now()

    def _decode(self, row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
        data = dict(row)
        data["enabled"] = bool(data["enabled"])
        data["config"] = self.e._loads(data.pop("config_json") or "{}")
        return data

    @staticmethod
    def _unit(value: Any, *, field: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a finite number") from exc
        if not math.isfinite(number) or not 0.0 <= number <= 1.0:
            raise ValueError(f"{field} must be 0..1")
        return number

    @staticmethod
    def _bounded(value: Any, *, field: str, lower: float, upper: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a finite number") from exc
        if not math.isfinite(number) or not lower <= number <= upper:
            raise ValueError(f"{field} must be {lower:g}..{upper:g}")
        return number

    def _config(self, raw: Mapping[str, Any] | None) -> dict[str, float]:
        data = dict(_DEFAULT_CONFIG)
        for key, value in dict(raw or {}).items():
            if key not in data:
                raise ValueError(f"unsupported survival config field: {key}")
            data[key] = self._bounded(
                value,
                field=f"survival config {key}",
                lower=1.0 if key == "condition_threshold" else 0.0,
                upper=100.0,
            )
        return data

    def _state_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM player_survival WHERE campaign_id=? AND character_id=?",
            (campaign_id, character_id),
        ).fetchone()
        if not row:
            raise ValueError("player survival is not configured for this character")
        return row

    def configure(
        self,
        campaign_id: str,
        character_id: str,
        *,
        enabled: bool = True,
        initial: Mapping[str, Any] | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        character_id = self.e._clean_id(character_id)
        self.e._ensure_campaign_exists(campaign_id)
        with self.e._write_db() as db:
            return self.configure_db(
                db,
                campaign_id,
                character_id,
                enabled=enabled,
                initial=initial,
                config=config,
            )

    def configure_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        *,
        enabled: bool = True,
        initial: Mapping[str, Any] | None = None,
        config: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Configure survival in an existing caller-owned transaction.

        Authoring promotion uses this seam so player survival appears together
        with the generated character, item definitions, and inventory ledger.
        It is intentionally idempotent for an identical promotion retry and is
        never called for legacy saves or an explicit toggle-off new game.
        """
        campaign_id = self.e._clean_id(campaign_id)
        character_id = self.e._clean_id(character_id)
        initial = dict(initial or {})
        unknown = set(initial) - set(_NEEDS)
        if unknown:
            raise ValueError(f"unsupported survival initial field: {min(unknown)}")
        clean_initial = {key: self._bounded(initial.get(key, 0.0), field=key, lower=0.0, upper=100.0) for key in _NEEDS}
        clean_config = self._config(config)
        self.e._get_character_db(db, campaign_id, character_id)
        db.execute(
            """INSERT INTO player_survival(campaign_id,character_id,enabled,hunger,thirst,fatigue,exposure,config_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,character_id) DO UPDATE SET enabled=excluded.enabled,
               hunger=excluded.hunger,thirst=excluded.thirst,fatigue=excluded.fatigue,
               exposure=excluded.exposure,config_json=excluded.config_json,updated_at=excluded.updated_at""",
            (campaign_id, character_id, int(bool(enabled)), *(clean_initial[key] for key in _NEEDS), self.e._dumps(clean_config), self._now()),
        )
        row = self._state_db(db, campaign_id, character_id)
        return self._decode(row)

    def project(self, campaign_id: str, character_id: str) -> dict[str, Any] | None:
        campaign_id = self.e._clean_id(campaign_id)
        character_id = self.e._clean_id(character_id)
        with self.e._db() as db:
            row = db.execute(
                "SELECT * FROM player_survival WHERE campaign_id=? AND character_id=?",
                (campaign_id, character_id),
            ).fetchone()
        if not row:
            return None
        state = self._decode(row)
        # Explicitly project no internal operation log, metadata, or inventory.
        return {key: state[key] for key in ("enabled", *_NEEDS)}

    def project_actor_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str) -> dict[str, Any] | None:
        row = db.execute(
            "SELECT * FROM player_survival WHERE campaign_id=? AND character_id=?",
            (campaign_id, character_id),
        ).fetchone()
        if not row:
            return None
        state = self._decode(row)
        from .player_health import health_db
        result = {key: state[key] for key in ("enabled", *_NEEDS)}
        if state["enabled"]:
            result.update(health_db(self.e, db, campaign_id, character_id))
        return result

    @staticmethod
    def _require_character_actor(actor_kind: str) -> None:
        if str(actor_kind) != "character":
            raise ValueError("player survival requires actor_kind=character")

    def status_for_actor(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
    ) -> dict[str, Any]:
        """Safe actor-bound status for a later authenticated public adapter."""
        self._require_character_actor(actor_kind)
        campaign_id = self.e._clean_id(campaign_id)
        actor_id = self.e._clean_id(actor_id)
        with self.e._db() as db:
            self.e._get_character_db(db, campaign_id, actor_id)
            status = self.project_actor_db(db, campaign_id, actor_id)
        return status if status is not None else {"enabled": False}

    def _read_operation_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str, operation_id: str, operation_type: str, request: Mapping[str, Any]
    ) -> dict[str, Any] | None:
        prior = db.execute(
            "SELECT operation_type,request_json,result_json FROM player_survival_operations WHERE campaign_id=? AND character_id=? AND operation_id=?",
            (campaign_id, character_id, operation_id),
        ).fetchone()
        if not prior:
            return None
        expected = self.e._dumps(dict(request))
        if str(prior["operation_type"]) != operation_type or str(prior["request_json"]) != expected:
            raise ValueError("survival operation_id was already used with a different request")
        return self.e._loads(prior["result_json"])

    def _record_operation_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str, operation_id: str, operation_type: str, request: Mapping[str, Any], result: Mapping[str, Any]
    ) -> None:
        db.execute(
            """INSERT INTO player_survival_operations(campaign_id,character_id,operation_id,operation_type,request_json,result_json,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (campaign_id, character_id, operation_id, operation_type, self.e._dumps(dict(request)), self.e._dumps(dict(result)), self._now()),
        )

    def _item_survival_metadata_db(self, db: sqlite3.Connection, campaign_id: str, item_id: str) -> dict[str, Any]:
        row = db.execute(
            "SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, item_id),
        ).fetchone()
        if not row:
            raise ValueError("survival consumption requires a canonical item definition")
        metadata = self.e._loads(row["metadata_json"] or "{}")
        if not is_publicly_visible(metadata):
            raise ValueError("Item unavailable")
        return self.validate_item_survival_metadata(metadata.get("survival", {}))

    @staticmethod
    def _visible_consumption_stock_db(
        db: sqlite3.Connection, campaign_id: str, character_id: str, item_id: str
    ) -> sqlite3.Row | None:
        return db.execute(
            f"""SELECT i.qty FROM inventories i JOIN item_defs d
                  ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind='character' AND i.owner_id=?
                  AND i.item_id=? AND i.qty>0
                  AND {public_visibility_sql('d.metadata_json')}
                  AND {public_visibility_sql('i.metadata_json')}""",
            (campaign_id, character_id, item_id),
        ).fetchone()

    def validate_item_survival_metadata(self, raw: Any) -> dict[str, Any]:
        """Validate the closed authored ``metadata.survival`` vocabulary.

        It intentionally accepts no generic ``effects`` field: food and drink
        can only reduce hunger/thirst by these authored numeric values.
        """
        if not isinstance(raw, dict):
            raise TypeError("item survival metadata must be an object")
        unknown = set(raw) - _SURVIVAL_ITEM_KEYS
        if unknown:
            raise ValueError(f"unsupported item survival metadata field: {min(unknown)}")
        result: dict[str, Any] = {}
        for key in ("nutrition", "hydration"):
            if key in raw:
                result[key] = self._bounded(raw[key], field=f"item survival {key}", lower=0.0, upper=100.0)
        if "treatment" in raw:
            from .player_health import AILMENTS
            if raw["treatment"] not in AILMENTS or len(raw) != 1:
                raise ValueError("Invalid treatment supply")
            result["treatment"] = raw["treatment"]
        if "carry_protection" in raw:
            if not isinstance(raw["carry_protection"], bool):
                raise ValueError("item survival carry_protection must be boolean")
            result["carry_protection"] = raw["carry_protection"]
        if "protection" in raw:
            protection = raw["protection"]
            if not isinstance(protection, dict) or len(protection) > len(_PROTECTION_KEYS):
                raise ValueError("item survival protection must be a bounded object")
            unknown_protection = set(protection) - _PROTECTION_KEYS
            if unknown_protection:
                raise ValueError(f"unsupported item survival protection field: {min(unknown_protection)}")
            result["protection"] = {
                str(key): self._unit(value, field="item survival protection")
                for key, value in sorted(protection.items())
            }
        return result

    def _apply_conditions_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str, values: Mapping[str, float], threshold: float) -> list[str]:
        actor = self.e._get_character_db(db, campaign_id, character_id)
        conditions = {str(value) for value in actor.get("conditions", [])}
        for need, condition in _CONDITIONS.items():
            if values[need] >= threshold:
                conditions.add(condition)
            else:
                conditions.discard(condition)
        db.execute(
            "UPDATE characters SET conditions_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(sorted(conditions)), self._now(), campaign_id, character_id),
        )
        return sorted(condition for condition in conditions if condition in set(_CONDITIONS.values()))

    def _store_state_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str, values: Mapping[str, float]) -> None:
        db.execute(
            "UPDATE player_survival SET hunger=?,thirst=?,fatigue=?,exposure=?,updated_at=? WHERE campaign_id=? AND character_id=?",
            (*(round(float(values[key]), 6) for key in _NEEDS), self._now(), campaign_id, character_id),
        )

    def consume(
        self, campaign_id: str, character_id: str, *, item_id: str, quantity: float, operation_id: str
    ) -> dict[str, Any]:
        campaign_id = self.e._clean_id(campaign_id)
        character_id = self.e._clean_id(character_id)
        item_id = self.e._clean_id(item_id)
        quantity = self._bounded(quantity, field="quantity", lower=0.000001, upper=1_000_000.0)
        operation_id = self.e._clean_id(operation_id)
        request = {"item_id": item_id, "quantity": quantity}
        with self.e._write_db() as db:
            state = self._state_db(db, campaign_id, character_id)
            prior = self._read_operation_db(db, campaign_id, character_id, operation_id, "consume", request)
            if prior is not None:
                return prior
            if not bool(state["enabled"]):
                raise ValueError("player survival is disabled for this character")
            item = self._item_survival_metadata_db(db, campaign_id, item_id)
            nutrition = self._bounded(item.get("nutrition", 0.0), field="item survival nutrition", lower=0.0, upper=100.0)
            hydration = self._bounded(item.get("hydration", 0.0), field="item survival hydration", lower=0.0, upper=100.0)
            treatment = item.get("treatment")
            if treatment and quantity != 1:
                raise ValueError("Treatment requires one unit")
            if not treatment and nutrition <= 0.0 and hydration <= 0.0:
                raise ValueError("item has no authored survival nutrition or hydration")
            inventory = self._visible_consumption_stock_db(db, campaign_id, character_id, item_id)
            if not inventory or float(inventory["qty"]) + 1e-9 < quantity:
                raise ValueError("insufficient canonical inventory quantity")
            remaining = max(0.0, float(inventory["qty"]) - quantity)
            # Preserve equipment/reservation constraints enforced by the canonical
            # inventory writer before reducing a ledger balance.
            from .equipment import EquipmentKernel
            from .item_constraints import validate_inventory_quantity_db

            balance = EquipmentKernel(self.e).physical_item_balance_db(db, campaign_id, "character", character_id, item_id)
            if remaining + 1e-9 < int(balance["bound_units"]) + float(balance.get("reserved_quantity", 0.0)):
                raise ValueError("inventory quantity cannot invalidate bound equipment units")
            validate_inventory_quantity_db(self.e, db, campaign_id, "character", character_id, item_id, remaining)
            db.execute(
                "UPDATE inventories SET qty=?,updated_at=? WHERE campaign_id=? AND owner_kind='character' AND owner_id=? AND item_id=?",
                (remaining, self._now(), campaign_id, character_id, item_id),
            )
            values = {need: float(state[need]) for need in _NEEDS}
            from .player_health import treat_db
            care = treat_db(self.e, db, campaign_id, character_id, treatment) if treatment else {}
            values["hunger"] = max(0.0, values["hunger"] - nutrition * quantity)
            values["thirst"] = max(0.0, values["thirst"] - hydration * quantity)
            config = self._config(self.e._loads(state["config_json"] or "{}"))
            conditions = self._apply_conditions_db(db, campaign_id, character_id, values, config["condition_threshold"])
            self._store_state_db(db, campaign_id, character_id, values)
            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "player_survival_consumed",
                "A character consumed supplies.",
                actor_id=character_id,
                payload={
                    "item_id": item_id,
                    "quantity": quantity,
                    "perceivable": False,
                },
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="character",
                principal_id=character_id,
            )
            result = {
                "item_id": item_id,
                **care,
                "consumed_quantity": quantity,
                "remaining_quantity": remaining,
                "needs": values,
                "conditions": conditions,
                "revision": revision,
                "event_id": event_id,
            }
            self._record_operation_db(db, campaign_id, character_id, operation_id, "consume", request, result)
            return result

    def consume_for_actor(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        item_id: str,
        quantity: float,
        operation_id: str,
    ) -> dict[str, Any]:
        """Consume a server-resolved canonical inventory quantity for its owner.

        The only accepted mutable inputs are the canonical inventory item ID and
        quantity.  Nutrition, hydration, condition changes, and any resulting
        state remain authored/server-derived in :meth:`consume`.
        """
        self._require_character_actor(actor_kind)
        campaign_id = self.e._clean_id(campaign_id)
        actor_id = self.e._clean_id(actor_id)
        with self.e._db() as db:
            self.e._get_character_db(db, campaign_id, actor_id)
        return self.consume(
            campaign_id,
            actor_id,
            item_id=item_id,
            quantity=quantity,
            operation_id=operation_id,
        )

    def _weather_stress_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str) -> tuple[float, dict[str, Any]]:
        character = self.e._get_character_db(db, campaign_id, character_id)
        location_id = str(character.get("location") or "")
        if location_id:
            # Share the environment's existing indoor/shelter authority. A
            # second exposure meter must not treat a protected interior as
            # outdoors merely because its region still has harsh weather.
            from .environment import EnvironmentKernel

            if EnvironmentKernel(self.e)._location_is_sheltered_db(db, campaign_id, location_id):
                return 0.0, {"condition": "sheltered", "source": "location_shelter"}
        weather = None
        if location_id:
            weather = db.execute(
                "SELECT * FROM environment_weather WHERE campaign_id=? AND scope_type='location' AND scope_id=?",
                (campaign_id, location_id),
            ).fetchone()
        if not weather:
            weather = db.execute(
                "SELECT * FROM environment_weather WHERE campaign_id=? AND scope_type='world' ORDER BY generated_world_time DESC LIMIT 1",
                (campaign_id,),
            ).fetchone()
        if weather:
            condition = str(weather["condition"]).lower()
            temperature = float(weather["temperature_c"])
            severity = self._bounded(weather["severity"], field="weather severity", lower=0.0, upper=1.0)
            thermal = max(0.0, (-5.0 - temperature) / 25.0, (temperature - 35.0) / 20.0)
            stress = min(1.0, max(_FALLBACK_WEATHER_STRESS.get(condition, 0.15), severity * 0.6, thermal))
            return stress, {"condition": condition, "temperature_c": temperature, "severity": severity, "source": "environment_weather"}
        campaign = db.execute("SELECT weather FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        condition = str(campaign["weather"] if campaign else "clear").lower()
        climate = db.execute(
            "SELECT climate,season FROM regional_climate WHERE campaign_id=? AND scope_type='location' AND scope_id=?",
            (campaign_id, location_id),
        ).fetchone() if location_id else None
        stress = _FALLBACK_WEATHER_STRESS.get(condition, 0.15)
        if climate and str(climate["climate"]).lower() in {"arctic", "desert"}:
            stress = max(stress, 0.35)
        return min(1.0, stress), {"condition": condition, "climate": str(climate["climate"]) if climate else None, "source": "campaign_weather"}

    def _protection_db(self, db: sqlite3.Connection, campaign_id: str, character_id: str, weather: Mapping[str, Any]) -> float:
        equipped = {
            str(row["item_id"])
            for row in db.execute(
                """SELECT item_id FROM equipment_units
                   WHERE campaign_id=? AND owner_kind='character' AND owner_id=? AND equipped=1
                   ORDER BY item_id""",
                (campaign_id, character_id),
            ).fetchall()
        }
        rows = db.execute(
            """SELECT i.item_id,d.metadata_json FROM inventories i
               JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
               WHERE i.campaign_id=? AND i.owner_kind='character' AND i.owner_id=? AND i.qty>0
               ORDER BY i.item_id""",
            (campaign_id, character_id),
        ).fetchall()
        protection = 0.0
        condition = str(weather.get("condition") or "").lower()
        temperature = weather.get("temperature_c")
        thermal_kind = "cold" if isinstance(temperature, (int, float)) and float(temperature) < -5 else "heat"
        for row in rows:
            survival = self.validate_item_survival_metadata(
                self.e._loads(row["metadata_json"] or "{}").get("survival", {})
            )
            # Ordinary backpack ownership never protects.  A unit must be
            # canonically equipped, unless the item explicitly declares that
            # it protects while carried (for example, a sealed bedroll).
            if str(row["item_id"]) not in equipped and not survival.get("carry_protection", False):
                continue
            authored = survival.get("protection", {})
            candidates = [authored.get("all", 0.0), authored.get(condition, 0.0), authored.get(thermal_kind, 0.0)]
            protection = max(protection, *(self._unit(value, field="item survival protection") for value in candidates))
        return protection

    def advance_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        minutes: int,
        *,
        operation_id: str,
        start_world_time: str,
        end_world_time: str,
    ) -> dict[str, Any]:
        """Advance enabled character needs in an existing write transaction.

        The scheduler must supply its authoritative start/end interval.  This
        method neither advances campaign time nor writes caller-authored weather.
        An operation id should be derived from that interval, e.g.
        ``survival:{start}:{end}``, so retrying a transaction callback is safe.
        """
        campaign_id = self.e._clean_id(campaign_id)
        operation_id = self.e._clean_id(operation_id)
        minutes = int(minutes)
        if not 0 <= minutes <= 60 * 24 * 365:
            raise ValueError("minutes must be 0..525600")
        # Parse to reject caller-crafted/non-canonical interval labels.  The
        # integration passes the values read/computed from the campaign clock.
        start = datetime.fromisoformat(start_world_time)
        end = datetime.fromisoformat(end_world_time)
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        actual_minutes = int((end.astimezone(timezone.utc) - start.astimezone(timezone.utc)).total_seconds() // 60)
        if actual_minutes != minutes:
            raise ValueError("survival interval does not match elapsed minutes")
        results: list[dict[str, Any]] = []
        for state in db.execute(
            "SELECT * FROM player_survival WHERE campaign_id=? AND enabled=1 ORDER BY character_id",
            (campaign_id,),
        ).fetchall():
            character_id = str(state["character_id"])
            request = {"minutes": minutes, "start_world_time": start.isoformat(), "end_world_time": end.isoformat()}
            scoped_id = f"{operation_id}:{character_id}"
            prior = self._read_operation_db(db, campaign_id, character_id, scoped_id, "advance", request)
            if prior is not None:
                results.append(prior)
                continue
            values = {need: float(state[need]) for need in _NEEDS}
            hours = minutes / 60.0
            config = self._config(self.e._loads(state["config_json"] or "{}"))
            values["hunger"] = min(100.0, values["hunger"] + config["hunger_per_hour"] * hours)
            values["thirst"] = min(100.0, values["thirst"] + config["thirst_per_hour"] * hours)
            from .player_health import health_db
            burden = health_db(self.e, db, campaign_id, character_id, start_world_time)
            fatigue_rate = config["fatigue_per_hour"] + burden.get("fatigue_per_day", 0) / 24
            values["fatigue"] = min(100.0, values["fatigue"] + fatigue_rate * hours)
            stress, weather = self._weather_stress_db(db, campaign_id, character_id)
            protection = self._protection_db(db, campaign_id, character_id, weather)
            values["exposure"] = min(100.0, values["exposure"] + config["exposure_per_hour"] * hours * stress * (1.0 - protection))
            conditions = self._apply_conditions_db(db, campaign_id, character_id, values, config["condition_threshold"])
            self._store_state_db(db, campaign_id, character_id, values)
            result = {"character_id": character_id, "minutes": minutes, "needs": values, "conditions": conditions, "weather": weather, "protection": protection}
            self._record_operation_db(db, campaign_id, character_id, scoped_id, "advance", request, result)
            results.append(result)
        return {"campaign_id": campaign_id, "minutes": minutes, "advanced": results}
