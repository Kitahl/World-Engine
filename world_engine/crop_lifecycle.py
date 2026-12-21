"""Authoritative, opt-in crop cycles over existing finite resource nodes.

The authored profile is immutable configuration in ``resource_nodes.metadata_json``.
Cycle state is stored separately and yield is materialized only by the shared
economy-extractor gate.  Player adapters must never mint crop yield directly.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from .action_time import MAX_PLAYER_TIME_ADVANCE_MINUTES

CROP_PROFILE_KEY = "crop_profile_v1"
STARTER_FARM_PROFILE_VERSION = "WE-STARTER-FARM-1.1"
_EPSILON = 1e-9
_MAX_QUANTITY = 1_000_000_000.0
_MAX_GROWTH_DURATION_MINUTES = 5_256_000
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_PROFILE_KEYS = frozenset(
    {
        "seed_item_id",
        "seed_qty",
        "water_item_id",
        "water_qty",
        "prepare_minutes",
        "plant_minutes",
        "irrigate_minutes",
        "growth_minutes",
        "yield_qty",
    }
)


def new_game_starter_farm() -> dict[str, str]:
    """Select the versioned, new-game-only starter-plot authoring profile."""

    return {"contract": STARTER_FARM_PROFILE_VERSION}


def normalize_starter_farm_profile(value: Any) -> dict[str, str]:
    if (
        not isinstance(value, Mapping)
        or set(value) != {"contract"}
        or value["contract"] not in ("WE-STARTER-FARM-1.0", STARTER_FARM_PROFILE_VERSION)
    ):
        raise ValueError(
            "unsupported starter farm profile; use an explicit versioned profile"
        )
    return {"contract": value["contract"]}


def starter_crop_profile(*, seed_item_id: str, water_item_id: str) -> dict[str, Any]:
    """Return fixed play-scale terms for the generated starter plot.

    Seven days is an abstract campaign growth interval, not a claim about any
    real crop.  The action durations are bounded authoring values and the
    public farming provider remains authoritative for time and consumption.
    """

    return {
        "seed_item_id": seed_item_id,
        "seed_qty": 1.0,
        "water_item_id": water_item_id,
        "water_qty": 2.0,
        "prepare_minutes": 120,
        "plant_minutes": 60,
        "irrigate_minutes": 30,
        "growth_minutes": 7 * 24 * 60,
        "yield_qty": 5.0,
    }


CROP_LIFECYCLE_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS economy_crop_cycles (
    campaign_id TEXT NOT NULL,
    resource_node_id TEXT NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('fallow','prepared','planted')),
    cycle_no INTEGER NOT NULL DEFAULT 0 CHECK(cycle_no >= 0),
    owner_kind TEXT NOT NULL CHECK(owner_kind IN ('character','npc','faction','location')),
    owner_id TEXT NOT NULL,
    bound_extractor_id TEXT NOT NULL,
    prepared_world_time TEXT,
    planted_world_time TEXT,
    matures_world_time TEXT,
    watered_qty REAL NOT NULL DEFAULT 0 CHECK(watered_qty >= 0),
    yield_materialized INTEGER NOT NULL DEFAULT 0 CHECK(yield_materialized IN (0,1)),
    profile_digest TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,resource_node_id),
    FOREIGN KEY(campaign_id,resource_node_id)
        REFERENCES resource_nodes(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_economy_crop_cycles_owner
    ON economy_crop_cycles(campaign_id,owner_kind,owner_id,phase,resource_node_id);
CREATE TABLE IF NOT EXISTS economy_crop_damage (
    campaign_id TEXT NOT NULL, resource_node_id TEXT NOT NULL,
    last_boundary TEXT NOT NULL, lost_qty REAL NOT NULL, hazards TEXT NOT NULL,
    PRIMARY KEY(campaign_id,resource_node_id),
    FOREIGN KEY(campaign_id,resource_node_id)
        REFERENCES economy_crop_cycles(campaign_id,resource_node_id) ON DELETE CASCADE
);
'''


class CropLifecycleError(ValueError):
    """Fail-closed crop profile or lifecycle error."""


class CropLifecycleKernel:
    def __init__(self, engine: Any) -> None:
        self.e = engine

    @staticmethod
    def _utc(value: datetime | str) -> datetime:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _identifier(value: Any, field: str) -> str:
        if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
            raise CropLifecycleError(f"CROP_PROFILE_INVALID_{field.upper()}")
        return value

    @staticmethod
    def _quantity(value: Any, field: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise CropLifecycleError(f"CROP_PROFILE_INVALID_{field.upper()}")
        result = float(value)
        if not math.isfinite(result) or not 0 < result <= _MAX_QUANTITY:
            raise CropLifecycleError(f"CROP_PROFILE_INVALID_{field.upper()}")
        return result

    @staticmethod
    def _duration(value: Any, field: str, *, maximum: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise CropLifecycleError(f"CROP_PROFILE_INVALID_{field.upper()}")
        if not 1 <= value <= maximum:
            raise CropLifecycleError(f"CROP_PROFILE_INVALID_{field.upper()}")
        return value

    @classmethod
    def normalize_profile(
        cls,
        raw: Any,
        *,
        regen_per_day: Any,
        qty_max: Any,
    ) -> dict[str, Any]:
        """Validate one closed crop profile independently of persistence shape."""

        if not isinstance(raw, dict) or set(raw) != _PROFILE_KEYS:
            raise CropLifecycleError("CROP_PROFILE_INVALID_SHAPE")
        try:
            regeneration = float(regen_per_day or 0.0)
        except (TypeError, ValueError, OverflowError):
            raise CropLifecycleError("CROP_PROFILE_REGEN_MUST_BE_ZERO") from None
        if not math.isfinite(regeneration) or abs(regeneration) > _EPSILON:
            raise CropLifecycleError("CROP_PROFILE_REGEN_MUST_BE_ZERO")
        profile = {
            "seed_item_id": cls._identifier(raw["seed_item_id"], "seed_item_id"),
            "seed_qty": cls._quantity(raw["seed_qty"], "seed_qty"),
            "water_item_id": cls._identifier(raw["water_item_id"], "water_item_id"),
            "water_qty": cls._quantity(raw["water_qty"], "water_qty"),
            # Provider-owned actions must fit the canonical one-call simulation
            # advance bound. Growth is only used to derive a future timestamp and
            # may therefore be authored over a longer horizon.
            "prepare_minutes": cls._duration(
                raw["prepare_minutes"], "prepare_minutes",
                maximum=MAX_PLAYER_TIME_ADVANCE_MINUTES,
            ),
            "plant_minutes": cls._duration(
                raw["plant_minutes"], "plant_minutes",
                maximum=MAX_PLAYER_TIME_ADVANCE_MINUTES,
            ),
            "irrigate_minutes": cls._duration(
                raw["irrigate_minutes"], "irrigate_minutes",
                maximum=MAX_PLAYER_TIME_ADVANCE_MINUTES,
            ),
            "growth_minutes": cls._duration(
                raw["growth_minutes"], "growth_minutes",
                maximum=_MAX_GROWTH_DURATION_MINUTES,
            ),
            "yield_qty": cls._quantity(raw["yield_qty"], "yield_qty"),
        }
        capacity = float(qty_max or 0.0)
        if not math.isfinite(capacity) or profile["yield_qty"] > capacity + _EPSILON:
            raise CropLifecycleError("CROP_PROFILE_YIELD_EXCEEDS_CAPACITY")
        return profile

    @staticmethod
    def node_has_crop_profile_marker(engine: Any, node: Mapping[str, Any]) -> bool:
        """Recognize crop-managed stock without accepting malformed metadata.

        Invalid JSON is treated as managed/blocked so a corrupt opted-in crop
        cannot fall through to autonomous generic extraction.  A valid outer
        metadata object is crop-managed only when it carries the explicit key.
        Profile validity remains the responsibility of ``normalize_profile``.
        """

        try:
            metadata = engine._loads(str(dict(node).get("metadata_json") or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            return True
        return isinstance(metadata, dict) and CROP_PROFILE_KEY in metadata

    @classmethod
    def profile_from_node(cls, engine: Any, node: Mapping[str, Any]) -> dict[str, Any] | None:
        node_data = dict(node)
        metadata = engine._loads(str(node_data.get("metadata_json") or "{}"))
        if not isinstance(metadata, dict) or CROP_PROFILE_KEY not in metadata:
            return None
        return cls.normalize_profile(
            metadata[CROP_PROFILE_KEY],
            regen_per_day=node_data.get("regen_per_day"),
            qty_max=node_data.get("qty_max"),
        )

    @staticmethod
    def profile_digest(profile: Mapping[str, Any]) -> str:
        encoded = json.dumps(dict(profile), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _node_db(self, db: sqlite3.Connection, campaign_id: str, node_id: str) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM resource_nodes WHERE campaign_id=? AND id=?",
            (campaign_id, node_id),
        ).fetchone()
        if row is None:
            raise CropLifecycleError("CROP_NODE_NOT_AVAILABLE")
        return row

    @staticmethod
    def _cycle_db(db: sqlite3.Connection, campaign_id: str, node_id: str) -> sqlite3.Row | None:
        return db.execute(
            "SELECT * FROM economy_crop_cycles WHERE campaign_id=? AND resource_node_id=?",
            (campaign_id, node_id),
        ).fetchone()

    def _profile_db(
        self, db: sqlite3.Connection, campaign_id: str, node_id: str
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        node = self._node_db(db, campaign_id, node_id)
        profile = self.profile_from_node(self.e, node)
        if profile is None:
            raise CropLifecycleError("CROP_PROFILE_NOT_AVAILABLE")
        for item_id in (profile["seed_item_id"], profile["water_item_id"]):
            if db.execute(
                "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, item_id)
            ).fetchone() is None:
                raise CropLifecycleError("CROP_PROFILE_ITEM_NOT_AVAILABLE")
        return node, profile

    def action_duration_db(
        self, db: sqlite3.Connection, campaign_id: str, node_id: str, action: str
    ) -> int:
        _node, profile = self._profile_db(db, campaign_id, node_id)
        key = {
            "prepare_soil": "prepare_minutes",
            "plant": "plant_minutes",
            "irrigate": "irrigate_minutes",
        }.get(action)
        if key is None:
            raise CropLifecycleError("CROP_ACTION_UNSUPPORTED")
        return int(profile[key])

    @staticmethod
    def _owner_matches(cycle: sqlite3.Row, owner_kind: str, owner_id: str) -> bool:
        return str(cycle["owner_kind"]) == owner_kind and str(cycle["owner_id"]) == owner_id

    def _growth_minutes_db(
        self, db: sqlite3.Connection, campaign_id: str, node: sqlite3.Row,
        profile: Mapping[str, Any], planted: datetime,
    ) -> int:
        from .environment import EnvironmentKernel

        multipliers = self.e._loads(node["season_mult_json"] or "{}")
        growth = int(profile["growth_minutes"])
        if multipliers == {}:
            return growth
        if not isinstance(multipliers, dict):
            raise CropLifecycleError("CROP_SEASON_FACTOR_INVALID")
        season = EnvironmentKernel(self.e).season_for_time_db(
            db, campaign_id, self._utc(planted), scope_type="location",
            scope_id=str(node["location_id"]),
        )
        value = multipliers.get(season, 1)
        if type(value) not in (int, float):
            raise CropLifecycleError("CROP_SEASON_FACTOR_INVALID")
        try:
            factor = float(value)
        except OverflowError:
            raise CropLifecycleError("CROP_SEASON_FACTOR_INVALID") from None
        if not math.isfinite(factor) or factor < 0:
            raise CropLifecycleError("CROP_SEASON_FACTOR_INVALID")
        if factor == 0:
            raise CropLifecycleError("CROP_PLANTING_OUT_OF_SEASON")
        # Divide by the authored decimal exactly. A binary float quotient
        # such as 10080 / 0.7 can sit just above a whole minute.
        from decimal import Decimal
        numerator, denominator = Decimal(str(value)).as_integer_ratio()
        adjusted = (growth * denominator + numerator - 1) // numerator
        if adjusted > _MAX_GROWTH_DURATION_MINUTES:
            raise CropLifecycleError("CROP_SEASON_GROWTH_OUT_OF_RANGE")
        return max(1, adjusted)

    def assert_action_ready_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        node_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        action: str,
        when: datetime,
        before_action: bool = False,
    ) -> tuple[sqlite3.Row, dict[str, Any], sqlite3.Row | None]:
        node, profile = self._profile_db(db, campaign_id, node_id)
        cycle = self._cycle_db(db, campaign_id, node_id)
        digest = self.profile_digest(profile)
        if action == "prepare_soil":
            if float(node["qty"]) > _EPSILON:
                raise CropLifecycleError("CROP_STOCK_MUST_BE_EMPTY")
            if cycle is not None and str(cycle["phase"]) != "fallow":
                raise CropLifecycleError("CROP_CYCLE_ALREADY_ACTIVE")
            return node, profile, cycle
        if cycle is None or not self._owner_matches(cycle, owner_kind, owner_id):
            raise CropLifecycleError("CROP_CYCLE_NOT_OWNED")
        if str(cycle["profile_digest"]) != digest:
            raise CropLifecycleError("CROP_PROFILE_CHANGED")
        phase = str(cycle["phase"])
        if action == "plant":
            if phase != "prepared" or float(node["qty"]) > _EPSILON:
                raise CropLifecycleError("CROP_NOT_PREPARED")
            planted = when + timedelta(minutes=int(profile["plant_minutes"])) if before_action else when
            self._growth_minutes_db(db, campaign_id, node, profile, planted)
        elif action == "irrigate":
            if phase != "planted" or bool(cycle["yield_materialized"]):
                raise CropLifecycleError("CROP_NOT_GROWING")
            if float(cycle["watered_qty"]) + _EPSILON >= float(profile["water_qty"]):
                raise CropLifecycleError("CROP_ALREADY_IRRIGATED")
        elif action in {"harvest", "work"}:
            mature_at = cycle["matures_world_time"]
            if (
                phase != "planted"
                or mature_at is None
                or self._utc(when) < self._utc(str(mature_at))
                or float(cycle["watered_qty"]) + _EPSILON < float(profile["water_qty"])
            ):
                raise CropLifecycleError("CROP_NOT_READY_TO_HARVEST")
            if bool(cycle["yield_materialized"]) and float(node["qty"]) <= _EPSILON:
                raise CropLifecycleError("CROP_ALREADY_HARVESTED")
        else:
            raise CropLifecycleError("CROP_ACTION_UNSUPPORTED")
        return node, profile, cycle

    def prepare_soil_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        node_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        extractor_id: str,
        when: datetime,
    ) -> dict[str, Any]:
        _node, profile, prior = self.assert_action_ready_db(
            db, campaign_id, node_id, owner_kind=owner_kind, owner_id=owner_id,
            action="prepare_soil", when=when,
        )
        cycle_no = (int(prior["cycle_no"]) if prior is not None else 0) + 1
        db.execute("DELETE FROM economy_crop_damage WHERE campaign_id=? AND resource_node_id=?",
                   (campaign_id, node_id))
        now = self._utc(when).isoformat()
        db.execute(
            """INSERT INTO economy_crop_cycles(
                   campaign_id,resource_node_id,phase,cycle_no,owner_kind,owner_id,
                   bound_extractor_id,prepared_world_time,planted_world_time,
                   matures_world_time,watered_qty,yield_materialized,profile_digest,updated_at)
                 VALUES(?,?,'prepared',?,?,?,?,?,NULL,NULL,0,0,?,?)
                 ON CONFLICT(campaign_id,resource_node_id) DO UPDATE SET
                   phase='prepared',cycle_no=excluded.cycle_no,owner_kind=excluded.owner_kind,
                   owner_id=excluded.owner_id,bound_extractor_id=excluded.bound_extractor_id,
                   prepared_world_time=excluded.prepared_world_time,planted_world_time=NULL,
                   matures_world_time=NULL,watered_qty=0,yield_materialized=0,
                   profile_digest=excluded.profile_digest,updated_at=excluded.updated_at""",
            (
                campaign_id, node_id, cycle_no, owner_kind, owner_id, extractor_id,
                now, self.profile_digest(profile), self.e._now(),
            ),
        )
        return self.project_db(db, campaign_id, node_id, owner_kind=owner_kind, owner_id=owner_id, when=when)

    def plant_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        node_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        when: datetime,
    ) -> dict[str, Any]:
        node, profile, _cycle = self.assert_action_ready_db(
            db, campaign_id, node_id, owner_kind=owner_kind, owner_id=owner_id,
            action="plant", when=when,
        )
        planted = self._utc(when)
        matures = planted + timedelta(minutes=self._growth_minutes_db(db, campaign_id, node, profile, planted))
        db.execute(
            """UPDATE economy_crop_cycles
                  SET phase='planted',planted_world_time=?,matures_world_time=?,
                      watered_qty=0,yield_materialized=0,updated_at=?
                WHERE campaign_id=? AND resource_node_id=?""",
            (planted.isoformat(), matures.isoformat(), self.e._now(), campaign_id, node_id),
        )
        return self.project_db(db, campaign_id, node_id, owner_kind=owner_kind, owner_id=owner_id, when=when)

    def irrigate_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        node_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        when: datetime,
    ) -> dict[str, Any]:
        _node, profile, _cycle = self.assert_action_ready_db(
            db, campaign_id, node_id, owner_kind=owner_kind, owner_id=owner_id,
            action="irrigate", when=when,
        )
        db.execute(
            """UPDATE economy_crop_cycles SET watered_qty=?,updated_at=?
                WHERE campaign_id=? AND resource_node_id=?""",
            (float(profile["water_qty"]), self.e._now(), campaign_id, node_id),
        )
        return self.project_db(db, campaign_id, node_id, owner_kind=owner_kind, owner_id=owner_id, when=when)

    @staticmethod
    def _damage_db(db, campaign_id, node_id):
        return db.execute("SELECT * FROM economy_crop_damage WHERE campaign_id=? AND resource_node_id=?",
                          (campaign_id, node_id)).fetchone()

    def apply_hazards_db(self, db, campaign_id: str, when: datetime) -> None:
        """Sample each planted field once per economy hour, after environment effects."""
        from .environment import EnvironmentKernel

        environment = EnvironmentKernel(self.e)
        local = {}
        for cycle in db.execute(
            "SELECT * FROM economy_crop_cycles WHERE campaign_id=? AND phase='planted'", (campaign_id,)
        ):
            node_id = cycle["resource_node_id"]
            previous = self._damage_db(db, campaign_id, node_id)
            if previous and self._utc(previous["last_boundary"]) >= when:
                continue
            try:
                node, profile = self._profile_db(db, campaign_id, node_id)
            except CropLifecycleError:
                continue
            if self.profile_digest(profile) != cycle["profile_digest"]:
                continue
            location = node["location_id"]
            if location not in local:
                # A burning character or a diseased visitor is not a field hazard.
                effects = dict(db.execute(
                    """SELECT e.effect_type,MAX(e.intensity) FROM environment_effects e
                       JOIN environment_targets t ON t.campaign_id=e.campaign_id AND t.target_key=e.target_key
                       WHERE e.campaign_id=? AND e.active=1 AND t.active=1 AND t.target_type='location'
                         AND t.location_id=? GROUP BY e.effect_type""", (campaign_id, location)))
                rates = {k: effects[k] * rate for k, rate in
                         (("fire", .25), ("drought", .06), ("blight", .08), ("heat", .05), ("cold", .05))
                         if effects.get(k, 0) > 0}
                if effects.get("water", 0) >= .5:
                    rates["flood"] = .08
                weather = environment._weather_for_target_db(db, campaign_id, node)
                if weather:
                    temperature = weather["temperature_c"]
                    if temperature < -5 or temperature > 40 or (
                        weather["condition"] == "storm" and weather["severity"] >= .6
                    ):
                        rates["severe weather"] = .05
                    if 20 <= temperature <= 35 and weather["humidity"] >= .8:
                        rates["pests"] = .01
                local[location] = rates
            rates = dict(local[location])
            mature = self._utc(cycle["matures_world_time"])
            if when >= mature + timedelta(hours=24):
                rates["spoilage"] = .025
            if not rates:
                continue
            lost = previous["lost_qty"] if previous else 0.0
            potential = profile["yield_qty"]
            # Leave a harvestable remainder. A complete loss would strand a planted cycle.
            remaining = node["qty"] if cycle["yield_materialized"] else potential - lost
            loss = min(potential * sum(rates.values()), remaining - potential * .05)
            if loss <= _EPSILON:
                continue
            if cycle["yield_materialized"]:
                db.execute("UPDATE resource_nodes SET qty=qty-?, updated_at=? WHERE campaign_id=? AND id=?",
                           (loss, self.e._now(), campaign_id, node_id))
            causes = set(previous["hazards"].split(",")) if previous else set()
            db.execute("""INSERT INTO economy_crop_damage VALUES(?,?,?,?,?)
                          ON CONFLICT(campaign_id,resource_node_id) DO UPDATE SET
                          last_boundary=excluded.last_boundary,lost_qty=excluded.lost_qty,hazards=excluded.hazards""",
                       (campaign_id, node_id, when.isoformat(), lost + loss, ",".join(sorted(causes.union(rates)))))

    def prepare_extraction_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        extractor: Mapping[str, Any],
        node: Mapping[str, Any],
        when: datetime,
    ) -> dict[str, Any]:
        """Materialize one eligible yield, or fail closed for this extractor.

        This is the sole crop-yield materializer and is called by the canonical
        extractor loop for every owner kind.
        """
        try:
            profile = self.profile_from_node(self.e, node)
        except (CropLifecycleError, TypeError, ValueError):
            return {"crop": True, "allowed": False, "reason": "invalid_profile"}
        if profile is None:
            return {"crop": False, "allowed": True}
        node_id = str(node["id"])
        cycle = self._cycle_db(db, campaign_id, node_id)
        if cycle is None:
            return {"crop": True, "allowed": False, "reason": "no_cycle"}
        if not self._owner_matches(cycle, str(extractor["owner_kind"]), str(extractor["owner_id"])):
            return {"crop": True, "allowed": False, "reason": "owner_mismatch"}
        if str(cycle["profile_digest"]) != self.profile_digest(profile):
            return {"crop": True, "allowed": False, "reason": "profile_changed"}
        mature_at = cycle["matures_world_time"]
        if (
            str(cycle["phase"]) != "planted"
            or mature_at is None
            or self._utc(when) < self._utc(str(mature_at))
            or float(cycle["watered_qty"]) + _EPSILON < float(profile["water_qty"])
        ):
            return {"crop": True, "allowed": False, "reason": "not_ready"}
        if not bool(cycle["yield_materialized"]):
            if float(node["qty"]) > _EPSILON:
                return {"crop": True, "allowed": False, "reason": "unexpected_stock"}
            damage = self._damage_db(db, campaign_id, node_id)
            db.execute(
                "UPDATE resource_nodes SET qty=?,updated_at=? WHERE campaign_id=? AND id=?",
                (float(profile["yield_qty"]) - (damage["lost_qty"] if damage else 0.0),
                 self.e._now(), campaign_id, node_id),
            )
            db.execute(
                """UPDATE economy_crop_cycles SET yield_materialized=1,updated_at=?
                    WHERE campaign_id=? AND resource_node_id=?""",
                (self.e._now(), campaign_id, node_id),
            )
            return {"crop": True, "allowed": True, "yield_materialized": True}
        return {
            "crop": True,
            "allowed": float(node["qty"]) > _EPSILON,
            "yield_materialized": False,
        }

    def finalize_extraction_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        extractor: Mapping[str, Any],
        node_id: str,
        remaining_qty: float,
    ) -> None:
        if remaining_qty > _EPSILON:
            return
        cycle = self._cycle_db(db, campaign_id, node_id)
        if (
            cycle is not None
            and self._owner_matches(cycle, str(extractor["owner_kind"]), str(extractor["owner_id"]))
            and bool(cycle["yield_materialized"])
        ):
            db.execute(
                """UPDATE economy_crop_cycles SET phase='fallow',updated_at=?
                    WHERE campaign_id=? AND resource_node_id=?""",
                (self.e._now(), campaign_id, node_id),
            )

    def project_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        node_id: str,
        *,
        owner_kind: str,
        owner_id: str,
        when: datetime,
    ) -> dict[str, Any]:
        node, profile = self._profile_db(db, campaign_id, node_id)
        cycle = self._cycle_db(db, campaign_id, node_id)
        if cycle is None:
            phase = "fallow"
            cycle_no = 0
            watered = 0.0
            matures = None
            materialized = False
            owned = True
        else:
            phase = str(cycle["phase"])
            cycle_no = int(cycle["cycle_no"])
            watered = float(cycle["watered_qty"])
            matures = cycle["matures_world_time"]
            materialized = bool(cycle["yield_materialized"])
            owned = self._owner_matches(cycle, owner_kind, owner_id)
        mature = bool(
            phase == "planted"
            and matures is not None
            and self._utc(when) >= self._utc(str(matures))
        )
        ready = bool(
            owned
            and mature
            and watered + _EPSILON >= float(profile["water_qty"])
            and (not materialized or float(node["qty"]) > _EPSILON)
        )
        planting_blocker = None
        if phase == "prepared" and owned:
            try:
                planted = when + timedelta(minutes=int(profile["plant_minutes"]))
                self._growth_minutes_db(db, campaign_id, node, profile, planted)
            except CropLifecycleError as exc:
                planting_blocker = str(exc)
        damage = self._damage_db(db, campaign_id, node_id) if owned else None
        return {
            "phase": "mature" if mature else phase,
            "hazards": damage["hazards"].split(",") if damage else [],
            "lost_qty": round(damage["lost_qty"], 8) if damage else 0.0,
            "cycle_no": cycle_no,
            "owned_cycle": owned,
            "matures_world_time": str(matures) if matures is not None else None,
            "watered_qty": watered,
            "water_required": float(profile["water_qty"]),
            "ready_to_harvest": ready,
            "planting_blocker": planting_blocker,
            "yield_materialized": materialized,
            "profile": dict(profile),
        }


__all__ = [
    "CROP_LIFECYCLE_SCHEMA",
    "CROP_PROFILE_KEY",
    "STARTER_FARM_PROFILE_VERSION",
    "CropLifecycleError",
    "CropLifecycleKernel",
    "new_game_starter_farm",
    "normalize_starter_farm_profile",
    "starter_crop_profile",
]
