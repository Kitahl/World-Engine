from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .agency import AgencyKernel
from .crop_lifecycle import (
    CROP_PROFILE_KEY,
    CropLifecycleError,
    CropLifecycleKernel,
    normalize_starter_farm_profile,
)
from .economy import EconomyKernel
from .incidents import IncidentKernel
from .institution_mission_setup import (
    InstitutionFavorSetupError,
    normalize_institution_favor_profile,
    normalize_institution_favor_setup,
    register_institution_favor_setup_db,
)
from .mechanisms import MechanismKernel
from .npc_life import NpcLifeKernel
from .organizations import OrganizationKernel
from .organization_office_authoring import (
    normalize_organization_office_setup,
    register_organization_office_setup_db,
)
from .setting_rules_setup import (
    normalize_setting_rules_setup,
    register_setting_rules_setup_db,
)
from .player_business import (
    BUSINESS_SALE_OFFER_KEY,
    PlayerBusinessError,
    normalize_business_sale_offer,
)
from .business_setup import normalize_starter_business_profile
from .politics import PoliticsKernel
from .population import PopulationKernel
from .procedural import (
    GENERATION_CONTRACT_VERSION,
    SUPPORTED_GENERATION_CONTRACTS,
    ProceduralWorldGenerator,
    _digest,
)
from .quests import QuestRuntimeKernel
from .rules import RulesKernel
from .simulation import CADENCE_SECONDS, TARGETS
from .spatial import (
    promote_spatial_package_db,
    semantic_digest,
    validate_spatial_package,
)
from .world_systems import weather_weight_validation_errors

if TYPE_CHECKING:
    from .engine import WorldEngine

AUTHORING_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS world_bible (
    campaign_id TEXT PRIMARY KEY,
    bible_json TEXT NOT NULL DEFAULT '{}',
    canon_version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS npc_archetypes (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    needs_json TEXT NOT NULL DEFAULT '{}',
    actions_json TEXT NOT NULL DEFAULT '[]',
    weights_json TEXT NOT NULL DEFAULT '{}',
    routine_json TEXT NOT NULL DEFAULT '{}',
    visual_json TEXT NOT NULL DEFAULT '{}',
    tags_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sim_rule_templates (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    archetype TEXT NOT NULL,
    cadence TEXT NOT NULL DEFAULT 'day',
    target TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 100,
    params_json TEXT NOT NULL DEFAULT '{}',
    tags_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS recipes (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL,
    inputs_json TEXT NOT NULL DEFAULT '{}',
    output_item_id TEXT,
    output_qty REAL NOT NULL DEFAULT 1,
    skill TEXT,
    dc INTEGER NOT NULL DEFAULT 10,
    hours REAL NOT NULL DEFAULT 1,
    station_tag TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS authoring_batches (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'bootstrap',
    status TEXT NOT NULL DEFAULT 'staged',
    payload_json TEXT NOT NULL,
    validation_json TEXT NOT NULL DEFAULT '{}',
    dry_run_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    promoted_at TEXT,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS canon_locks (
    campaign_id TEXT NOT NULL,
    object_kind TEXT NOT NULL,
    object_id TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT 'player touched',
    locked_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,object_kind,object_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS content_gaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    gap_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    scope_id TEXT,
    summary TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','resolved','suppressed')),
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    UNIQUE(campaign_id,gap_key),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_authoring_batches_status ON authoring_batches(campaign_id,status,created_at);
CREATE INDEX IF NOT EXISTS idx_content_gaps_open ON content_gaps(campaign_id,status,id);
CREATE INDEX IF NOT EXISTS idx_npc_archetypes_campaign ON npc_archetypes(campaign_id,id);
"""

_ALLOWED_ARCHETYPES = {"drift", "schedule", "stock", "chance", "spread", "decide"}
_ALLOWED_CURVES = {"linear", "quadratic", "urgent", "threshold"}
_ALLOWED_REPEAT = {"once_per_cascade", "count_limited"}
_ALLOWED_RECIPE_KINDS = {"craft", "alchemy", "smith", "cook", "trap", "harvest", "ritual", "loot"}
_ALLOWED_CLIMATES = {"temperate", "coastal", "arid", "tropical", "arctic", "alpine"}
_ALLOWED_SEASONS = {"spring", "summer", "autumn", "fall", "winter"}
_GENERATED_CLIMATE_FIELDS = {"scope_type", "scope_id", "climate", "season", "weather_weights", "state"}
_GENERATED_CLIMATE_STATE_FIELDS = {
    "auto_weather", "auto_season", "actor_exposure", "generated_namespace",
    "biome", "terrain_biome",
}
_GENERATED_SECTIONS = {
    "_generation", "world_bible", "items", "locations", "location_links",
    "factions", "archetypes", "npcs", "characters", "resource_nodes",
    "quests", "faction_relations", "climates", "recipes", "rules",
    "economy_markets", "economy_market_items", "economy_extractors",
    "economy_producers", "economy_routes", "economy_supply_links",
    "economy_inventories", "economy_balances", "settlement_profiles",
    "population_cohorts", "town_services", "player_freight_setups",
    "institution_favor_setups", "organization_office_setups", "setting_rules_setups",
    "operators",
    # Optional, authored capability grants.  The generator never creates
    # these itself: arbitrary settings must name their own local build terms.
    "player_construction_rights",
    "player_discovery_targets",
    "spatial",
}
_GENERATED_ROW_CAPS = {
    "items": 16, "locations": 20, "location_links": 40, "factions": 8,
    # Up to twenty dedicated, role-safe service providers may accompany the
    # forty configured faction NPCs. They avoid assigning authored characters
    # jobs their supplied descriptions do not support.
    "archetypes": 8, "npcs": 60, "characters": 4, "resource_nodes": 40,
    "quests": 8, "faction_relations": 28, "climates": 20, "recipes": 16,
    "rules": 16, "economy_markets": 20, "economy_market_items": 320,
    "economy_extractors": 40, "economy_producers": 20,
    "economy_routes": 96, "economy_supply_links": 96,
    "economy_inventories": 320, "economy_balances": 32,
    "settlement_profiles": 20, "population_cohorts": 80, "town_services": 20,
    "player_freight_setups": 20, "institution_favor_setups": 1,
    "organization_office_setups": 8,
    "setting_rules_setups": 1,
    "operators": 16, "quest_templates": 8, "agency_affordances": 40,
    "agency_goals": 40, "agency_personality_values": 80,
    "politics_controls": 20, "politics_claims": 40,
    "politics_grievances": 28, "incident_definitions": 16,
    "employment_jobs": 40,
    "player_construction_rights": 100,
    "player_discovery_targets": 200,
}

_RUNTIME_AUTHORING_SECTIONS = (
    "operators", "quest_templates", "agency_affordances", "agency_goals",
    "agency_personality_values", "politics_controls", "politics_claims",
    "politics_grievances", "incident_definitions",
    "employment_jobs",
)
_NESTED_RUNTIME_SECTIONS = tuple(
    section for section in _RUNTIME_AUTHORING_SECTIONS if section != "operators"
)

_ECONOMY_AUTHORING_SECTIONS = (
    "economy_markets", "economy_market_items", "economy_extractors",
    "economy_producers", "economy_routes", "economy_supply_links",
    "economy_inventories", "economy_balances",
)
_POPULATION_AUTHORING_SECTIONS = ("settlement_profiles", "population_cohorts")


def _registered_service_interior_id(campaign_id: str, service_id: str) -> str:
    """Mirror ConstructionKernel's stable registered-service interior identity."""
    from .construction import CONSTRUCTION_INTERIOR_VERSION

    project_id = "registered-service:" + semantic_digest({
        "version": CONSTRUCTION_INTERIOR_VERSION,
        "campaign_id": campaign_id,
        "service_id": service_id,
    })[:40]
    return "constructed-interior:" + semantic_digest({
        "version": CONSTRUCTION_INTERIOR_VERSION,
        "project_id": project_id,
    })


class AuthoringKernel:
    """Safe authoring-time content pipeline.

    The model may propose structured rows, but never owns runtime decisions.
    Rows are staged, validated, dry-run in a scratch DB, then atomically promoted.
    """

    def __init__(self, engine: "WorldEngine"):
        self.e = engine

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def set_world_bible(self, campaign_id: str, bible: dict[str, Any], *, canon_version: int | None = None) -> dict[str, Any]:
        self.e._ensure_campaign_exists(campaign_id)
        with self.e._write_db() as db:
            self._assert_unlocked(db, campaign_id, "world_bible", "global")
            old = db.execute("SELECT canon_version FROM world_bible WHERE campaign_id=?", (campaign_id,)).fetchone()
            version = int(canon_version if canon_version is not None else ((old["canon_version"] + 1) if old else 1))
            db.execute(
                """INSERT INTO world_bible(campaign_id,bible_json,canon_version,updated_at) VALUES(?,?,?,?)
                   ON CONFLICT(campaign_id) DO UPDATE SET bible_json=excluded.bible_json,canon_version=excluded.canon_version,updated_at=excluded.updated_at""",
                (campaign_id, self.e._dumps(bible), version, self.e._now()),
            )
        return self.get_world_bible(campaign_id)

    def get_world_bible(self, campaign_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            row = db.execute("SELECT * FROM world_bible WHERE campaign_id=?", (campaign_id,)).fetchone()
        if not row:
            return {"campaign_id": campaign_id, "canon_version": 0, "bible": {}}
        d = dict(row)
        d["bible"] = self.e._loads(d.pop("bible_json"))
        return d

    def lock(self, campaign_id: str, object_kind: str, object_id: str, reason: str = "player touched") -> dict[str, Any]:
        object_kind = str(object_kind).strip().lower()[:80]
        object_id = str(object_id).strip()[:120]
        if not object_kind or not object_id:
            raise ValueError("object_kind and object_id are required")
        with self.e._write_db() as db:
            db.execute(
                """INSERT INTO canon_locks(campaign_id,object_kind,object_id,reason,locked_at) VALUES(?,?,?,?,?)
                   ON CONFLICT(campaign_id,object_kind,object_id) DO UPDATE SET reason=excluded.reason,locked_at=excluded.locked_at""",
                (campaign_id, object_kind, object_id, reason[:500], self.e._now()),
            )
        return {"campaign_id": campaign_id, "object_kind": object_kind, "object_id": object_id, "locked": True, "reason": reason}

    def _assert_unlocked(self, db: sqlite3.Connection, campaign_id: str, object_kind: str, object_id: str) -> None:
        row = db.execute(
            "SELECT reason FROM canon_locks WHERE campaign_id=? AND object_kind=? AND object_id=?",
            (campaign_id, object_kind, object_id),
        ).fetchone()
        if row:
            raise ValueError(f"canon-locked {object_kind}:{object_id}; explicit revision required ({row['reason']})")

    def stage(self, campaign_id: str, batch_id: str, payload: dict[str, Any], *, mode: str = "bootstrap") -> dict[str, Any]:
        self.e._ensure_campaign_exists(campaign_id)
        batch_id = self.e._clean_id(batch_id)
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        with self.e._write_db() as db:
            db.execute(
                """INSERT INTO authoring_batches(campaign_id,id,mode,status,payload_json,validation_json,dry_run_json,created_at,updated_at,promoted_at)
                   VALUES(?,?,?,'staged',?,'{}','{}',?,?,NULL)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET mode=excluded.mode,status='staged',payload_json=excluded.payload_json,
                   validation_json='{}',dry_run_json='{}',updated_at=excluded.updated_at,promoted_at=NULL""",
                (campaign_id, batch_id, mode[:40], self.e._dumps(payload), self.e._now(), self.e._now()),
            )
        return self.get_batch(campaign_id, batch_id)

    def stage_generated(
        self,
        campaign_id: str,
        batch_id: str,
        generation: dict[str, Any],
        *,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        """Atomically stage one generated payload without advancing its workflow."""
        self.e._ensure_campaign_exists(campaign_id)
        batch_id = self.e._clean_id(batch_id)
        if not isinstance(generation, dict) or not isinstance(generation.get("payload"), dict):
            raise TypeError("generation must contain a payload object")
        payload = json.loads(json.dumps(generation["payload"]))
        metadata = payload.get("_generation")
        if not isinstance(metadata, dict):
            raise TypeError("generated payload metadata is required")
        content_digest = str(metadata.get("content_digest", ""))
        if not content_digest or content_digest != str(generation.get("content_digest", "")):
            raise ValueError("generation content digest mismatch")
        mode = str(metadata.get("mode", ""))
        if mode not in {"bootstrap", "expansion"}:
            raise ValueError("generated mode must be bootstrap or expansion")

        replayed = False
        with self.e._write_db() as db:
            existing = db.execute(
                "SELECT payload_json FROM authoring_batches WHERE campaign_id=? AND id=?",
                (campaign_id, batch_id),
            ).fetchone()
            if existing:
                prior = self.e._loads(existing["payload_json"])
                prior_digest = str((prior.get("_generation") or {}).get("content_digest", ""))
                if prior_digest != content_digest:
                    raise ValueError("authoring batch conflict: batch_id already has different generated content")
                replayed = True
            else:
                campaign = db.execute("SELECT revision FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
                current_revision = int(campaign["revision"])
                if expected_revision is not None and int(expected_revision) != current_revision:
                    raise ValueError(f"stale campaign revision: expected {int(expected_revision)}, current {current_revision}")
                if mode == "bootstrap":
                    material = self._campaign_material_counts_db(db, campaign_id)
                    if any(material.values()):
                        raise ValueError("bootstrap generation requires a materially empty campaign")
                metadata["base_revision"] = current_revision
                now = self.e._now()
                db.execute(
                    """INSERT INTO authoring_batches(campaign_id,id,mode,status,payload_json,validation_json,dry_run_json,created_at,updated_at,promoted_at)
                       VALUES(?,?,?,'staged',?,'{}','{}',?,?,NULL)""",
                    (campaign_id, batch_id, mode, self.e._dumps(payload), now, now),
                )
        batch = self.get_batch(campaign_id, batch_id)
        batch["replayed"] = replayed
        return batch

    @staticmethod
    def _campaign_material_counts_db(db: sqlite3.Connection, campaign_id: str) -> dict[str, int]:
        tables = (
            "world_bible", "item_defs", "locations", "location_links", "factions",
            "npcs", "characters", "resource_nodes", "quests", "faction_relations",
            "regional_climate", "economy_markets", "economy_extractors",
            "economy_producers", "economy_routes", "settlement_profiles",
            "population_cohorts", "town_services",
            "mechanism_operators", "quest_runtime_instances", "agency_affordances",
            "agency_goals", "agency_personality_values", "politics_claims",
            "politics_grievances", "politics_territorial_control",
            "incident_definitions",
            "spatial_atlases",
        )
        available = {
            str(row["name"])
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        return {
            table: (
                int(
                    db.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE campaign_id=?", (campaign_id,)
                    ).fetchone()[0]
                )
                if table in available
                else 0
            )
            for table in tables
        }

    def get_batch(self, campaign_id: str, batch_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            row = db.execute("SELECT * FROM authoring_batches WHERE campaign_id=? AND id=?", (campaign_id, batch_id)).fetchone()
        if not row:
            raise KeyError(f"unknown authoring batch: {batch_id}")
        d = dict(row)
        d["payload"] = self.e._loads(d.pop("payload_json"))
        d["validation"] = self.e._loads(d.pop("validation_json"))
        d["dry_run"] = self.e._loads(d.pop("dry_run_json"))
        return d

    def validate(self, campaign_id: str, batch_id: str) -> dict[str, Any]:
        batch = self.get_batch(campaign_id, batch_id)
        result = self.validate_payload(campaign_id, batch["payload"])
        status = "validated" if result["valid"] else "rejected"
        with self.e._write_db() as db:
            db.execute("UPDATE authoring_batches SET status=?,validation_json=?,updated_at=? WHERE campaign_id=? AND id=?", (status, self.e._dumps(result), self.e._now(), campaign_id, batch_id))
        return result

    def validate_payload(self, campaign_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        errors: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        generation_metadata = payload.get("_generation")
        raw_runtime_payload = (
            generation_metadata.get("runtime")
            if isinstance(generation_metadata, dict)
            else None
        )
        runtime_payload = (
            dict(raw_runtime_payload)
            if isinstance(raw_runtime_payload, dict)
            else {}
        )

        def authored_rows(section: str) -> Any:
            if section in _NESTED_RUNTIME_SECTIONS:
                return runtime_payload.get(section, [])
            return payload.get(section, [])

        def err(path: str, msg: str) -> None:
            errors.append({"path": path, "message": msg})

        def warn(path: str, msg: str) -> None:
            warnings.append({"path": path, "message": msg})

        def finite(
            path: str,
            value: Any,
            *,
            low: float | None = None,
            high: float | None = None,
            positive: bool = False,
        ) -> float | None:
            if isinstance(value, bool):
                err(path, "must be a finite number, not boolean")
                return None
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                err(path, "must be a finite number")
                return None
            if not math.isfinite(number):
                err(path, "must be finite")
                return None
            if positive and number <= 0:
                err(path, "must be >0")
            if low is not None and number < low:
                err(path, f"must be >= {low:g}")
            if high is not None and number > high:
                err(path, f"must be <= {high:g}")
            return number

        # Existing and staged references.
        with self.e._db() as db:
            existing_locations = {r["id"] for r in db.execute("SELECT id FROM locations WHERE campaign_id=?", (campaign_id,))}
            existing_items = {r["id"] for r in db.execute("SELECT id FROM item_defs WHERE campaign_id=?", (campaign_id,))}
            existing_factions = {r["id"] for r in db.execute("SELECT id FROM factions WHERE campaign_id=?", (campaign_id,))}
            existing_npc_rows = db.execute(
                "SELECT id,location FROM npcs WHERE campaign_id=?", (campaign_id,)
            ).fetchall()
            existing_npcs = {r["id"] for r in existing_npc_rows}
            existing_npc_locations = {
                str(r["id"]): str(r["location"]) for r in existing_npc_rows
            }
            existing_character_rows = db.execute(
                "SELECT id,location FROM characters WHERE campaign_id=?", (campaign_id,)
            ).fetchall()
            existing_characters = {r["id"] for r in existing_character_rows}
            existing_character_locations = {
                str(r["id"]): str(r["location"] or "")
                for r in existing_character_rows
            }
            existing_recipes = {r["id"] for r in db.execute("SELECT id FROM recipes WHERE campaign_id=?", (campaign_id,))}
            existing_resource_nodes = {r["id"] for r in db.execute("SELECT id FROM resource_nodes WHERE campaign_id=?", (campaign_id,))}
            existing_markets = {r["id"] for r in db.execute("SELECT id FROM economy_markets WHERE campaign_id=?", (campaign_id,))}
            existing_market_currency_keys = {
                str(r["currency_key"])
                for r in db.execute(
                    "SELECT currency_key FROM economy_markets WHERE campaign_id=?",
                    (campaign_id,),
                )
            }
            existing_balance_keys = {
                (str(r["owner_kind"]), str(r["owner_id"]), str(r["currency_key"]))
                for r in db.execute(
                    """SELECT owner_kind,owner_id,currency_key FROM owner_balances
                       WHERE campaign_id=?""",
                    (campaign_id,),
                )
            }
            existing_services = {
                r["id"]
                for r in db.execute(
                    "SELECT id FROM town_services WHERE campaign_id=?", (campaign_id,)
                )
            }
            existing_facts = {
                str(r["fact_id"])
                for r in db.execute(
                    "SELECT fact_id FROM we4_facts WHERE campaign_id=? AND status<>'retracted'",
                    (campaign_id,),
                )
            }
            existing_discovery_target_ids = {
                str(r["id"])
                for r in db.execute(
                    "SELECT id FROM player_discovery_targets WHERE campaign_id=?",
                    (campaign_id,),
                )
            }
            existing_scene_features = {
                f"{r['scene_id']}:{r['id']}": str(r["location_id"])
                for r in db.execute(
                    """SELECT sf.scene_id,sf.id,s.location_id FROM scene_features sf
                       JOIN scenes s ON s.campaign_id=sf.campaign_id AND s.id=sf.scene_id
                       WHERE sf.campaign_id=?""",
                    (campaign_id,),
                )
            }
            existing_spatial_places = {
                str(r["location_id"])
                for r in db.execute(
                    "SELECT location_id FROM spatial_places WHERE campaign_id=?",
                    (campaign_id,),
                )
            }
            existing_route_rows = db.execute(
                "SELECT id,from_location_id,to_location_id,travel_hours,"
                "capacity_qty_per_day,risk,cost_per_qty,carrier_owner_kind,"
                "carrier_owner_id,active FROM economy_routes WHERE campaign_id=?",
                (campaign_id,),
            ).fetchall()
            existing_routes = {r["id"] for r in existing_route_rows}
            existing_route_details = {
                str(r["id"]): dict(r) for r in existing_route_rows
            }
            existing_storage_rows = db.execute(
                "SELECT id,location_id FROM player_possession_storages "
                "WHERE campaign_id=?",
                (campaign_id,),
            ).fetchall()
            existing_storages = {str(r["id"]) for r in existing_storage_rows}
            existing_storage_locations = {
                str(r["id"]): str(r["location_id"]) for r in existing_storage_rows
            }
            existing_market_locations = {
                str(r["location_id"])
                for r in db.execute(
                    "SELECT location_id FROM economy_markets WHERE campaign_id=?",
                    (campaign_id,),
                )
            }
            existing_stocked_locations = {
                str(r["owner_id"])
                for r in db.execute(
                    "SELECT DISTINCT owner_id FROM inventories WHERE campaign_id=? "
                    "AND owner_kind='location' AND qty>0",
                    (campaign_id,),
                )
            }
            existing_operator_ids = {r["id"] for r in db.execute("SELECT id FROM mechanism_operators WHERE campaign_id=?", (campaign_id,))}
            existing_quest_runtime_ids = {r["quest_id"] for r in db.execute("SELECT quest_id FROM quest_runtime_instances WHERE campaign_id=?", (campaign_id,))}
            existing_affordance_ids = {r["id"] for r in db.execute("SELECT id FROM agency_affordances WHERE campaign_id=?", (campaign_id,))}
            existing_goal_ids = {r["id"] for r in db.execute("SELECT id FROM agency_goals WHERE campaign_id=?", (campaign_id,))}
            existing_personality_keys = {
                (str(r["actor_kind"]), str(r["actor_id"]), str(r["value_key"]))
                for r in db.execute(
                    "SELECT actor_kind,actor_id,value_key FROM agency_personality_values WHERE campaign_id=?",
                    (campaign_id,),
                )
            }
            table_names = {
                str(r["name"])
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            existing_control_locations = (
                {r["location_id"] for r in db.execute("SELECT location_id FROM politics_territorial_control WHERE campaign_id=?", (campaign_id,))}
                if "politics_territorial_control" in table_names else set()
            )
            existing_claim_ids = (
                {r["id"] for r in db.execute("SELECT id FROM politics_claims WHERE campaign_id=?", (campaign_id,))}
                if "politics_claims" in table_names else set()
            )
            existing_grievance_ids = (
                {r["id"] for r in db.execute("SELECT id FROM politics_grievances WHERE campaign_id=?", (campaign_id,))}
                if "politics_grievances" in table_names else set()
            )
            existing_incident_ids = (
                {r["id"] for r in db.execute("SELECT id FROM incident_definitions WHERE campaign_id=?", (campaign_id,))}
                if "incident_definitions" in table_names else set()
            )
            existing_job_ids = (
                {r["id"] for r in db.execute("SELECT id FROM npc_jobs WHERE campaign_id=?", (campaign_id,))}
                if "npc_jobs" in table_names else set()
            )
            existing_climates = {
                (str(r["scope_type"]), str(r["scope_id"]))
                for r in db.execute("SELECT scope_type,scope_id FROM regional_climate WHERE campaign_id=?", (campaign_id,))
            }
            locked = {(r["object_kind"], r["object_id"]) for r in db.execute("SELECT object_kind,object_id FROM canon_locks WHERE campaign_id=?", (campaign_id,))}
            existing_construction_right_rows = db.execute(
                    """SELECT asset_id,owner_id FROM ownership WHERE campaign_id=?
                       AND asset_kind='construction_right'""",
                    (campaign_id,),
                ).fetchall()
            existing_construction_rights = {
                str(r["asset_id"]) for r in existing_construction_right_rows
            }
            existing_construction_right_counts: dict[str, int] = {}
            for _right_row in existing_construction_right_rows:
                _owner = str(_right_row["owner_id"] or "")
                existing_construction_right_counts[_owner] = (
                    existing_construction_right_counts.get(_owner, 0) + 1
                )
            existing_controls = {
                str(r["location_id"]): str(r["controller_faction_id"])
                for r in db.execute(
                    """SELECT location_id,controller_faction_id
                       FROM politics_territorial_control WHERE campaign_id=?""",
                    (campaign_id,),
                )
            } if "politics_territorial_control" in table_names else {}
            campaign = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            material_counts = self._campaign_material_counts_db(db, campaign_id)
        staged_items = {str(x.get("id")) for x in payload.get("items", []) if x.get("id")}
        staged_locations = {str(x.get("id")) for x in payload.get("locations", []) if x.get("id")}
        staged_factions = {str(x.get("id")) for x in payload.get("factions", []) if x.get("id")}
        staged_npcs = {str(x.get("id")) for x in payload.get("npcs", []) if x.get("id")}
        staged_npc_locations = {
            str(x.get("id")): str(x.get("location"))
            for x in payload.get("npcs", [])
            if isinstance(x, dict) and x.get("id") and x.get("location")
        }
        staged_characters = {str(x.get("id")) for x in payload.get("characters", []) if x.get("id")}
        staged_character_locations = {
            str(x.get("id")): str(x.get("location") or "")
            for x in payload.get("characters", [])
            if isinstance(x, dict) and x.get("id")
        }
        staged_recipes = {str(x.get("id")) for x in payload.get("recipes", []) if x.get("id")}
        staged_resource_nodes = {str(x.get("id")) for x in payload.get("resource_nodes", []) if x.get("id")}
        staged_markets = {str(x.get("id")) for x in payload.get("economy_markets", []) if x.get("id")}
        staged_routes = {str(x.get("id")) for x in payload.get("economy_routes", []) if x.get("id")}
        staged_route_details = {
            str(x.get("id")): x
            for x in payload.get("economy_routes", [])
            if isinstance(x, dict) and x.get("id")
        }
        locations = existing_locations | staged_locations
        items = existing_items | staged_items
        factions = existing_factions | staged_factions
        actors = existing_npcs | existing_characters | staged_npcs | staged_characters
        recipes = existing_recipes | staged_recipes
        resource_nodes = existing_resource_nodes | staged_resource_nodes
        markets = existing_markets | staged_markets
        routes = existing_routes | staged_routes
        route_details = {**existing_route_details, **staged_route_details}
        storages = existing_storages
        storage_locations = existing_storage_locations
        staged_services = {
            str(x.get("id")) for x in payload.get("town_services", [])
            if isinstance(x, dict) and x.get("id")
        }
        staged_service_locations = {
            str(x.get("id")): str(x.get("location_id") or "")
            for x in payload.get("town_services", [])
            if isinstance(x, dict) and x.get("id")
        }
        staged_operator_ids = {
            str(row.get("id")) for row in payload.get("operators", [])
            if isinstance(row, dict) and row.get("id")
        }
        operators = existing_operator_ids | staged_operator_ids

        # Optional player construction rights are a trusted authoring document,
        # not a player-facing input.  Keep their document deliberately small:
        # the public provider later accepts only right/blueprint/quote IDs.
        construction_rights = payload.get("player_construction_rights", [])
        if not isinstance(construction_rights, list):
            err("player_construction_rights", "must be an array")
            construction_rights = []
        if len(construction_rights) > 100:
            err("player_construction_rights", "row cap is 100")
        right_ids: set[str] = set()
        right_counts: dict[str, int] = {}
        runtime_controls = {
            str(row.get("location_id") or ""): str(row.get("controller_faction_id") or "")
            for row in authored_rows("politics_controls")
            if isinstance(row, dict)
        }
        character_locations = {
            **existing_character_locations,
            **staged_character_locations,
        }
        try:
            campaign_world_time = datetime.fromisoformat(str(campaign["world_time"]))
            if campaign_world_time.tzinfo is None:
                campaign_world_time = campaign_world_time.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            campaign_world_time = datetime.now(timezone.utc)
        for index, raw_right in enumerate(construction_rights):
            path = f"player_construction_rights[{index}]"
            if not isinstance(raw_right, dict):
                err(path, "must be an object")
                continue
            allowed = {
                "id", "character_id", "sponsor_faction_id", "location_id",
                "blueprint", "construction", "expires_world_time",
            }
            if set(raw_right) != allowed:
                err(path, "fields must be exactly id, character_id, sponsor_faction_id, location_id, blueprint, construction, expires_world_time")
                continue
            right_id = str(raw_right.get("id") or "")
            try:
                if self.e._clean_id(right_id) != right_id:
                    raise ValueError
            except (TypeError, ValueError):
                err(path + ".id", "must be a canonical identifier")
            if not right_id:
                err(path + ".id", "required")
            elif right_id in right_ids or right_id in existing_construction_rights:
                err(path + ".id", "duplicate construction right")
            right_ids.add(right_id)
            character_id = str(raw_right.get("character_id") or "")
            location_id = str(raw_right.get("location_id") or "")
            sponsor_id = str(raw_right.get("sponsor_faction_id") or "")
            if character_id not in (existing_characters | staged_characters):
                err(path + ".character_id", "unknown character")
            elif character_locations.get(character_id) != location_id:
                err(path + ".location_id", "must be the character's current location")
            if location_id not in locations:
                err(path + ".location_id", "unknown location")
            if sponsor_id not in factions:
                err(path + ".sponsor_faction_id", "unknown faction")
            expected_controller = runtime_controls.get(location_id, existing_controls.get(location_id))
            if expected_controller != sponsor_id:
                err(path + ".sponsor_faction_id", "must currently control the construction location")
            right_counts[character_id] = right_counts.get(character_id, 0) + 1
            try:
                from .player_construction import PlayerConstructionKernel
                blueprint = PlayerConstructionKernel(self.e)._normalize_blueprint(raw_right["blueprint"])
                for requirement in blueprint["requirements"]:
                    if requirement["kind"] == "inventory" and requirement["key"] not in items:
                        err(path + ".blueprint.requirements", f"unknown material item: {requirement['key']}")
            except (KeyError, TypeError, ValueError) as exc:
                err(path + ".blueprint", str(exc)[:300])
                blueprint = None
            construction = raw_right.get("construction")
            if not isinstance(construction, dict):
                err(path + ".construction", "must be an object")
            else:
                required = {"map_id", "ward_id", "footprint", "physical", "service"}
                allowed = required | {"interior"}
                if not required <= set(construction) or set(construction) - allowed:
                    err(path + ".construction", "must contain map_id, ward_id, footprint, physical, service and optional interior")
                physical = construction.get("physical")
                service = construction.get("service")
                if not isinstance(physical, dict) or set(physical) != {"map_id", "x", "y", "z", "terrain", "terrain_hp", "material_id"}:
                    err(path + ".construction.physical", "must contain exact physical map/tile/material fields")
                elif blueprint is not None:
                    material_id = str(physical.get("material_id") or "")
                    if material_id not in items:
                        err(path + ".construction.physical.material_id", "unknown material item")
                    if material_id not in blueprint["material_keys"]:
                        err(path + ".construction.physical.material_id", "must be one of the blueprint's inventory materials")
                if not isinstance(service, dict) or set(service) != {"kind", "name", "capacity"}:
                    err(path + ".construction.service", "must contain exactly kind, name, capacity")
                interior = construction.get("interior")
                if interior is not None:
                    interior_allowed = {"name", "description", "storage"}
                    if not isinstance(interior, dict) or set(interior) - interior_allowed:
                        err(path + ".construction.interior", "must contain only name, description and optional storage")
                    elif "storage" in interior:
                        storage = interior.get("storage")
                        if not isinstance(storage, dict) or set(storage) != {"kind", "label"}:
                            err(path + ".construction.interior.storage", "must contain exactly kind and label")
            try:
                expires = datetime.fromisoformat(str(raw_right.get("expires_world_time") or ""))
                if expires.tzinfo is None:
                    raise ValueError
                if expires <= campaign_world_time:
                    err(path + ".expires_world_time", "must be after current campaign world time")
            except (TypeError, ValueError):
                err(path + ".expires_world_time", "must be a timezone-aware ISO timestamp")
        for character_id, count in right_counts.items():
            existing_count = existing_construction_right_counts.get(character_id, 0)
            # The precise per-owner existing bound is rechecked at the atomic
            # issuance seam; this preflight bounds just the staged document.
            if count > 100 or existing_count + count > 100:
                err("player_construction_rights", "construction-right limit exceeded")

        # Actor-scoped discovery is authored data, never a generic player
        # prompt. Keep this document exact so an accidental field cannot become
        # a hidden DC, caller-controlled result, or content-generation channel.
        discovery_targets = payload.get("player_discovery_targets", [])
        if not isinstance(discovery_targets, list):
            err("player_discovery_targets", "must be an array")
            discovery_targets = []
        if len(discovery_targets) > 200:
            err("player_discovery_targets", "row cap is 200")
        discovery_ids: set[str] = set()
        allowed_target_kinds = {"person", "object", "building", "terrain", "clue", "document"}
        allowed_availability = {"public", "search_only", "private"}
        allowed_actions = {"inspect", "read", "search", "listen"}
        allowed_skills = {"acrobatics", "animal_handling", "arcana", "athletics", "deception", "history", "insight", "intimidation", "investigation", "medicine", "nature", "perception", "performance", "persuasion", "religion", "sleight_of_hand", "stealth", "survival"}
        allowed_belief_status = {"believes", "doubts", "rejects", "unknown"}
        allowed_anchor_kinds = {"npc", "town_service", "spatial_place", "scene_feature"}
        allowed_fields = {"id", "location_id", "anchor_kind", "anchor_id", "target_kind", "availability", "actions", "public_title", "public_summary", "readable_text", "check_policy", "linked_fact_id", "belief_status", "belief_confidence", "claim_kind"}
        for index, row in enumerate(discovery_targets):
            path = f"player_discovery_targets[{index}]"
            if not isinstance(row, dict):
                err(path, "must be an object")
                continue
            unknown = sorted(set(row) - allowed_fields)
            if unknown:
                err(path, f"unsupported fields: {', '.join(unknown)}")
            target_id = str(row.get("id") or "")
            if not target_id or self.e._clean_id(target_id) != target_id:
                err(path + ".id", "must be a canonical identifier")
            elif target_id in discovery_ids:
                err(path + ".id", "duplicate target id")
            elif target_id in existing_discovery_target_ids:
                err(path + ".id", "discovery targets are additive and cannot overwrite an existing id")
            discovery_ids.add(target_id)
            location_id = str(row.get("location_id") or "")
            if location_id not in locations:
                err(path + ".location_id", "must reference an existing or staged location")
            kind = str(row.get("target_kind") or "")
            if kind not in allowed_target_kinds:
                err(path + ".target_kind", "invalid target kind")
            availability = str(row.get("availability") or "")
            if availability not in allowed_availability:
                err(path + ".availability", "must be public, search_only, or private")
            actions = row.get("actions")
            if not isinstance(actions, list) or not actions or len(actions) > 4 or any(not isinstance(action, str) or action not in allowed_actions for action in actions) or len(set(actions)) != len(actions):
                err(path + ".actions", "must be a non-empty unique subset of inspect, read, search, listen")
            if availability == "public" and isinstance(actions, list) and not set(actions) & {"inspect", "read"}:
                err(path + ".actions", "public targets require inspect or read")
            if availability == "search_only" and isinstance(actions, list) and not set(actions) & {"search", "listen"}:
                err(path + ".actions", "search_only targets require search or listen")
            for field, maximum in (("public_title", 200), ("public_summary", 500), ("readable_text", 4000)):
                value = row.get(field)
                if field != "readable_text" and (not isinstance(value, str) or not value.strip()):
                    err(path + f".{field}", "required non-empty text")
                elif value is not None and (not isinstance(value, str) or len(value) > maximum):
                    err(path + f".{field}", f"must be text of at most {maximum} characters")
            if "read" in (actions if isinstance(actions, list) else []) and not isinstance(row.get("readable_text"), str):
                err(path + ".readable_text", "required when read is enabled")
            anchor_kind, anchor_id = row.get("anchor_kind"), row.get("anchor_id")
            if (anchor_kind is None) != (anchor_id is None):
                err(path + ".anchor", "anchor_kind and anchor_id must appear together")
            elif anchor_kind is not None:
                if str(anchor_kind) not in allowed_anchor_kinds:
                    err(path + ".anchor_kind", "invalid anchor kind")
                elif str(anchor_kind) == "npc":
                    actual = (existing_npc_locations | staged_npc_locations).get(str(anchor_id))
                    if actual != location_id:
                        err(path + ".anchor_id", "must reference an NPC at the target location")
                elif str(anchor_kind) == "town_service":
                    actual = ({**{sid: "" for sid in existing_services}, **staged_service_locations}).get(str(anchor_id))
                    if str(anchor_id) in existing_services:
                        with self.e._db() as service_db:
                            service_row = service_db.execute("SELECT location_id FROM town_services WHERE campaign_id=? AND id=?", (campaign_id, str(anchor_id))).fetchone()
                        actual = str(service_row["location_id"]) if service_row else ""
                    if actual != location_id:
                        err(path + ".anchor_id", "must reference a town service at the target location")
                elif str(anchor_kind) == "scene_feature":
                    if existing_scene_features.get(str(anchor_id)) != location_id:
                        err(path + ".anchor_id", "must reference a scene feature at the target location")
                elif str(anchor_kind) == "spatial_place" and (str(anchor_id) != location_id or str(anchor_id) not in existing_spatial_places):
                    err(path + ".anchor_id", "must reference an existing spatial place for the target location")
            policy = row.get("check_policy", {})
            if not isinstance(policy, dict) or set(policy) - {"skill", "dc"}:
                err(path + ".check_policy", "must contain only optional skill and dc")
            elif policy:
                if set(policy) != {"skill", "dc"} or str(policy.get("skill")) not in allowed_skills or isinstance(policy.get("dc"), bool) or not isinstance(policy.get("dc"), int) or not 1 <= int(policy.get("dc")) <= 30:
                    err(path + ".check_policy", "requires an allowed skill and integer DC 1..30")
            fact_id = row.get("linked_fact_id")
            if fact_id is not None and str(fact_id) not in existing_facts:
                err(path + ".linked_fact_id", "must reference a pre-existing active fact")
            if fact_id is None and any(field in row for field in ("belief_status", "belief_confidence", "claim_kind")):
                err(path, "belief fields require linked_fact_id")
            if fact_id is not None:
                if str(row.get("belief_status", "believes")) not in allowed_belief_status:
                    err(path + ".belief_status", "invalid belief status")
                confidence = finite(path + ".belief_confidence", row.get("belief_confidence", 0.5), low=0, high=1)
                if not isinstance(row.get("claim_kind", "discovery"), str) or not str(row.get("claim_kind", "discovery")).strip() or len(str(row.get("claim_kind", "discovery"))) > 80:
                    err(path + ".claim_kind", "must be bounded text")

        generation = payload.get("_generation")
        generated_prefix = ""
        if generation is not None:
            if not isinstance(generation, dict):
                err("_generation", "must be an object")
            else:
                unknown_sections = sorted(set(payload) - _GENERATED_SECTIONS)
                if unknown_sections:
                    err("_generation", f"generated payload has unsupported sections: {', '.join(unknown_sections)}")
                starter_business_allowance = 0
                if generation.get("starter_business_profile") is not None:
                    try:
                        normalize_starter_business_profile(
                            generation["starter_business_profile"]
                        )
                    except (TypeError, ValueError):
                        pass
                    else:
                        # The opt-in profile adds one separate producer without
                        # reducing the configured per-location baseline.
                        starter_business_allowance = 1
                # V1.2 splits (rather than creates) a bounded civilian levy per
                # faction. Keep the full per-location civilian baseline at the
                # twenty-location limit, without relaxing older profile caps.
                levy_cohort_allowance = 0
                from .civilization_defaults import CIVILIZATION_PROFILE
                if generation.get("civilization_profile") == {"contract": CIVILIZATION_PROFILE}:
                    generated_factions = authored_rows("factions")
                    if isinstance(generated_factions, list):
                        levy_cohort_allowance = min(
                            len(generated_factions), _GENERATED_ROW_CAPS["factions"]
                        )
                for section, cap in _GENERATED_ROW_CAPS.items():
                    effective_cap = cap + (
                        starter_business_allowance
                        if section == "economy_producers"
                        else levy_cohort_allowance
                        if section == "population_cohorts"
                        else 0
                    )
                    rows = authored_rows(section)
                    if not isinstance(rows, list):
                        err(section, "must be an array")
                    elif len(rows) > effective_cap:
                        err(section, f"generated row cap is {effective_cap}")
                contract = str(generation.get("contract_version", ""))
                if contract not in SUPPORTED_GENERATION_CONTRACTS:
                    err("_generation.contract_version", f"must be one of {', '.join(sorted(SUPPORTED_GENERATION_CONTRACTS))}")
                mode = str(generation.get("mode", ""))
                if mode not in {"bootstrap", "expansion"}:
                    err("_generation.mode", "must be bootstrap or expansion")
                namespace = str(generation.get("namespace", ""))
                generated_prefix = namespace + "__"
                if not namespace or self.e._clean_id(namespace) != namespace:
                    err("_generation.namespace", "must be a canonical identifier")
                if mode == "expansion" and "world_bible" in payload:
                    err("world_bible", "generated expansion cannot replace the global world bible")
                if mode == "bootstrap" and any(material_counts.values()):
                    err("_generation.mode", "bootstrap generation requires a materially empty campaign")
                base_revision = generation.get("base_revision")
                try:
                    revision_matches = base_revision is not None and int(base_revision) == int(campaign["revision"])
                except (TypeError, ValueError):
                    revision_matches = False
                if not revision_matches:
                    err("_generation.base_revision", "campaign revision changed after generation was staged")
                core_payload = {key: value for key, value in payload.items() if key != "_generation"}
                digest_document = {
                    "contract_version": contract,
                    "seed": generation.get("seed"),
                    "namespace": namespace,
                    "mode": mode,
                    "anchor_location_id": generation.get("anchor_location_id"),
                    "config": generation.get("config"),
                    "payload": core_payload,
                }
                if contract == GENERATION_CONTRACT_VERSION:
                    if not isinstance(raw_runtime_payload, dict):
                        err("_generation.runtime", "WEGEN-2.0 requires a runtime object")
                    unknown_runtime = sorted(set(runtime_payload) - set(_NESTED_RUNTIME_SECTIONS))
                    if unknown_runtime:
                        err("_generation.runtime", f"unsupported runtime sections: {', '.join(unknown_runtime)}")
                    digest_document["runtime"] = runtime_payload
                    employment_profile = generation.get("employment_profile")
                    if employment_profile is not None:
                        try:
                            employment_profile = ProceduralWorldGenerator.normalize_employment_profile(employment_profile)
                            digest_document["employment_profile"] = employment_profile
                        except (TypeError, ValueError) as exc:
                            err("_generation.employment_profile", str(exc))
                elif generation.get("runtime") is not None:
                    err("_generation.runtime", "WEGEN-1.x payloads cannot claim WEGEN-2.0 runtime sections")
                if contract != GENERATION_CONTRACT_VERSION and generation.get("employment_profile") is not None:
                    err("_generation.employment_profile", "requires the current generation contract")
                civilization_profile = generation.get("civilization_profile")
                if civilization_profile is not None:
                    try:
                        from .civilization_defaults import normalize_civilization_profile
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError("civilization_profile requires current-contract bootstrap")
                        if (payload.get("spatial") or {}).get("mode") != "original":
                            raise ValueError("civilization_profile requires an original spatial world")
                        digest_document["civilization_profile"] = normalize_civilization_profile(civilization_profile)
                    except (TypeError, ValueError) as exc:
                        err("_generation.civilization_profile", str(exc))
                item_profile = generation.get("item_management_profile")
                if item_profile is not None:
                    try:
                        from .item_defaults import normalize_item_profile
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError("item_management_profile requires current-contract bootstrap")
                        digest_document["item_management_profile"] = normalize_item_profile(item_profile)
                    except (TypeError, ValueError) as exc:
                        err("_generation.item_management_profile", str(exc))
                survival_profile = generation.get("survival_profile")
                if survival_profile is not None:
                    try:
                        from .survival_defaults import validate_generated_survival_payload
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError("survival_profile requires current-contract bootstrap")
                        digest_document["survival_profile"] = validate_generated_survival_payload(
                            payload, survival_profile
                        )
                    except (TypeError, ValueError) as exc:
                        err("_generation.survival_profile", str(exc))
                starter_farm_profile = generation.get("starter_farm_profile")
                if generation.get("wildlife_stock_profile") is not None:
                    if (generation["wildlife_stock_profile"] != "wild_game_v1"
                            or contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap"):
                        err("_generation.wildlife_stock_profile", "unsupported wildlife stock profile")
                    else:
                        digest_document["wildlife_stock_profile"] = "wild_game_v1"
                if starter_farm_profile is not None:
                    try:
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError(
                                "starter_farm_profile requires current-contract bootstrap"
                            )
                        digest_document["starter_farm_profile"] = (
                            normalize_starter_farm_profile(starter_farm_profile)
                        )
                    except (TypeError, ValueError) as exc:
                        err("_generation.starter_farm_profile", str(exc))
                starter_business_profile = generation.get(
                    "starter_business_profile"
                )
                if starter_business_profile is not None:
                    try:
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError(
                                "starter_business_profile requires current-contract bootstrap"
                            )
                        digest_document["starter_business_profile"] = (
                            normalize_starter_business_profile(
                                starter_business_profile
                            )
                        )
                    except (TypeError, ValueError) as exc:
                        err("_generation.starter_business_profile", str(exc))
                institution_favor_profile = generation.get(
                    "institution_favor_profile"
                )
                if institution_favor_profile is not None:
                    try:
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError(
                                "institution_favor_profile requires current-contract bootstrap"
                            )
                        digest_document["institution_favor_profile"] = (
                            normalize_institution_favor_profile(
                                institution_favor_profile
                            )
                        )
                    except (TypeError, ValueError) as exc:
                        err("_generation.institution_favor_profile", str(exc))
                if "creature_start" in generation:
                    from .creature_setup import normalize_start
                    try:
                        if contract != GENERATION_CONTRACT_VERSION or mode != "bootstrap":
                            raise ValueError("Creature profiles require a new game.")
                        digest_document["creature_start"] = normalize_start(generation["creature_start"])
                    except (TypeError, ValueError) as exc:
                        err("_generation.creature_start", str(exc))
                expected_digest = _digest(digest_document)
                if str(generation.get("content_digest", "")) != expected_digest:
                    err("_generation.content_digest", "generated payload digest mismatch")

                for section in (
                    "items", "locations", "factions", "archetypes", "npcs",
                    "characters", "resource_nodes", "quests", "recipes", "rules",
                    "economy_markets", "economy_extractors", "economy_producers",
                    "economy_routes", "economy_supply_links", "population_cohorts",
                    "operators", "agency_affordances", "agency_goals",
                    "politics_claims", "politics_grievances", "incident_definitions",
                    "employment_jobs", "town_services", "player_construction_rights",
                    "player_discovery_targets", "player_freight_setups",
                ):
                    for index, row in enumerate(authored_rows(section)):
                        oid = str(row.get("id", "")) if isinstance(row, dict) else ""
                        if oid and not oid.startswith(generated_prefix):
                            err(f"{section}[{index}].id", f"generated id must use namespace prefix {generated_prefix}")
                for index, template in enumerate(authored_rows("quest_templates")):
                    template_id = str(template.get("template_id", "")) if isinstance(template, dict) else ""
                    quest_id = str((template.get("quest") or {}).get("id", "")) if isinstance(template, dict) else ""
                    if template_id and not template_id.startswith(generated_prefix):
                        err(f"quest_templates[{index}].template_id", f"generated id must use namespace prefix {generated_prefix}")
                    if quest_id and not quest_id.startswith(generated_prefix):
                        err(f"quest_templates[{index}].quest.id", f"generated id must use namespace prefix {generated_prefix}")

        if "world_bible" in payload and not isinstance(payload["world_bible"], dict):
            err("world_bible", "must be an object")
        if "world_bible" in payload and ("world_bible", "global") in locked:
            err("world_bible", "canon-locked world_bible cannot be overwritten")
        if "spatial" in payload:
            try:
                validate_spatial_package(payload["spatial"])
            except (KeyError, TypeError, ValueError) as exc:
                err("spatial", str(exc)[:500])

        if generation is not None:
            existing_by_section = {
                "items": existing_items,
                "locations": existing_locations,
                "factions": existing_factions,
                "npcs": existing_npcs,
                "characters": existing_characters,
                "town_services": existing_services,
            }
            with self.e._db() as db:
                existing_by_section["archetypes"] = {r["id"] for r in db.execute("SELECT id FROM npc_archetypes WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["resource_nodes"] = {r["id"] for r in db.execute("SELECT id FROM resource_nodes WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["quests"] = {r["id"] for r in db.execute("SELECT id FROM quests WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["recipes"] = {r["id"] for r in db.execute("SELECT id FROM recipes WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["rules"] = {r["id"] for r in db.execute("SELECT id FROM sim_rules WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["economy_markets"] = {r["id"] for r in db.execute("SELECT id FROM economy_markets WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["economy_extractors"] = {r["id"] for r in db.execute("SELECT id FROM economy_extractors WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["economy_producers"] = {r["id"] for r in db.execute("SELECT id FROM economy_producers WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["economy_routes"] = {r["id"] for r in db.execute("SELECT id FROM economy_routes WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["economy_supply_links"] = {r["id"] for r in db.execute("SELECT id FROM economy_supply_links WHERE campaign_id=?", (campaign_id,))}
                existing_by_section["population_cohorts"] = {r["id"] for r in db.execute("SELECT id FROM population_cohorts WHERE campaign_id=?", (campaign_id,))}
            kind_for_section = {
                "items": "item", "locations": "location", "factions": "faction",
                "archetypes": "archetype", "npcs": "npc", "characters": "character",
                "resource_nodes": "resource_node", "quests": "quest",
                "recipes": "recipe", "rules": "rule",
                "economy_markets": "economy_market",
                "economy_extractors": "economy_extractor",
                "economy_producers": "economy_producer",
                "economy_routes": "economy_route",
                "economy_supply_links": "economy_supply_link",
                "population_cohorts": "population_cohort",
                "town_services": "service",
            }
            for section, existing_ids in existing_by_section.items():
                seen: set[str] = set()
                for index, row in enumerate(payload.get(section, [])):
                    path = f"{section}[{index}]"
                    if not isinstance(row, dict):
                        err(path, "must be an object")
                        continue
                    oid = str(row.get("id", ""))
                    if not oid:
                        err(path + ".id", "required")
                        continue
                    if self.e._clean_id(oid) != oid:
                        err(path + ".id", "must be a canonical identifier")
                    if oid in seen:
                        err(path + ".id", "duplicate id")
                    seen.add(oid)
                    if oid in existing_ids:
                        err(path + ".id", "generated content is additive and cannot overwrite an existing id")
                    kind = kind_for_section[section]
                    if (kind, oid) in locked:
                        err(path, f"canon-locked {kind} cannot be overwritten")

        seen_links: set[tuple[str, str]] = set()
        staged_graph = {location_id: set() for location_id in staged_locations}
        for index, link in enumerate(payload.get("location_links", [])):
            path = f"location_links[{index}]"
            from_id, to_id = str(link.get("from_id", "")), str(link.get("to_id", ""))
            if not from_id or not to_id:
                err(path, "from_id and to_id are required")
                continue
            if from_id == to_id:
                err(path, "location link endpoints must differ")
            if from_id not in locations:
                err(path + ".from_id", f"unknown location: {from_id}")
            if to_id not in locations:
                err(path + ".to_id", f"unknown location: {to_id}")
            if float(link.get("travel_hours", 0)) < 0:
                err(path + ".travel_hours", "must be >=0")
            pair = (from_id, to_id)
            if pair in seen_links:
                err(path, "duplicate location link")
            seen_links.add(pair)
            lock_id = f"{from_id}->{to_id}"
            if ("location_link", lock_id) in locked:
                err(path, "canon-locked location link cannot be overwritten")
            if from_id in staged_graph and to_id in staged_graph:
                staged_graph[from_id].add(to_id)
                staged_graph[to_id].add(from_id)
        if generation is not None and staged_graph:
            first = next(iter(staged_graph))
            reached = {first}
            pending = [first]
            while pending:
                current = pending.pop()
                for neighbor in staged_graph[current] - reached:
                    reached.add(neighbor)
                    pending.append(neighbor)
            if reached != set(staged_graph):
                err("location_links", "generated location topology must be connected")

        seen_climates: set[tuple[str, str]] = set()
        for index, climate_row in enumerate(payload.get("climates", [])):
            path = f"climates[{index}]"
            if not isinstance(climate_row, dict):
                err(path, "must be an object")
                continue
            if generation is not None:
                unknown = sorted(set(climate_row) - _GENERATED_CLIMATE_FIELDS)
                if unknown:
                    err(path, f"unsupported generated climate fields: {', '.join(unknown)}")
            scope_type = str(climate_row.get("scope_type", ""))
            scope_id = str(climate_row.get("scope_id", ""))
            if scope_type not in {"location", "region", "world"}:
                err(path + ".scope_type", "must be location, region, or world")
            if generation is not None and scope_type != "location":
                err(path + ".scope_type", "generated climates must be location-scoped")
            if not scope_id:
                err(path + ".scope_id", "required")
            elif scope_type == "location" and scope_id not in locations:
                err(path + ".scope_id", f"unknown location: {scope_id}")
            elif generation is not None and scope_id not in staged_locations:
                err(path + ".scope_id", "generated climate must reference a location from the same batch")
            key = (scope_type, scope_id)
            if key in seen_climates:
                err(path, "duplicate climate scope")
            seen_climates.add(key)
            if generation is not None and key in existing_climates:
                err(path, "generated climate is additive and cannot overwrite an existing scope")
            if ("climate", f"{scope_type}:{scope_id}") in locked:
                err(path, "canon-locked climate cannot be overwritten")
            climate_name = str(climate_row.get("climate", "")).lower()
            if climate_name not in _ALLOWED_CLIMATES:
                err(path + ".climate", f"must be one of {', '.join(sorted(_ALLOWED_CLIMATES))}")
            season = str(climate_row.get("season", "summer")).lower()
            if season not in _ALLOWED_SEASONS:
                err(path + ".season", f"must be one of {', '.join(sorted(_ALLOWED_SEASONS))}")
            weights = climate_row.get("weather_weights", {})
            for field, message in weather_weight_validation_errors(weights):
                suffix = f".{field}" if field is not None else ""
                err(path + ".weather_weights" + suffix, message)
            state = climate_row.get("state", {})
            if not isinstance(state, dict):
                err(path + ".state", "must be an object")
            elif generation is not None:
                unknown_state = sorted(set(state) - _GENERATED_CLIMATE_STATE_FIELDS)
                if unknown_state:
                    err(path + ".state", f"unsupported generated climate state fields: {', '.join(unknown_state)}")
                if str(state.get("generated_namespace", "")) + "__" != generated_prefix:
                    err(path + ".state.generated_namespace", "must match the generated namespace")
                for flag in ("auto_weather", "auto_season", "actor_exposure"):
                    if flag in state and not isinstance(state[flag], bool):
                        err(path + f".state.{flag}", "must be boolean")

        for index, faction in enumerate(payload.get("factions", [])):
            path = f"factions[{index}]"
            faction_id = str(faction.get("id", ""))
            if not faction_id or not faction.get("name"):
                err(path, "id and name are required")
            if not -10 <= int(faction.get("reputation", 0)) <= 10:
                err(path + ".reputation", "must be -10..10")
            leader_id = faction.get("leader_id")
            if leader_id and str(leader_id) not in actors:
                err(path + ".leader_id", f"unknown actor: {leader_id}")

        for index, character in enumerate(payload.get("characters", [])):
            path = f"characters[{index}]"
            if not character.get("id") or not character.get("name"):
                err(path, "id and name are required")
            if not 1 <= int(character.get("level", 1)) <= 20:
                err(path + ".level", "must be 1..20")
            max_hp = int(character.get("max_hp", 1))
            hp = int(character.get("hp", max_hp))
            if max_hp < 1 or not 0 <= hp <= max_hp:
                err(path + ".hp", "must satisfy 0 <= hp <= max_hp and max_hp >= 1")
            if not 1 <= int(character.get("ac", 10)) <= 40:
                err(path + ".ac", "must be 1..40")
            if str(character.get("status", "alive")) not in {"alive", "dead", "missing"}:
                err(path + ".status", "must be alive, dead, or missing")
            location = character.get("location")
            if location and str(location) not in locations:
                err(path + ".location", f"unknown location: {location}")

        for index, node in enumerate(payload.get("resource_nodes", [])):
            path = f"resource_nodes[{index}]"
            location_id, item_id = str(node.get("location_id", "")), str(node.get("item_id", ""))
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            if item_id not in items:
                err(path + ".item_id", f"unknown item: {item_id}")
            qty = finite(path + ".qty", node.get("qty", 0), low=0)
            qty_max = finite(path + ".qty_max", node.get("qty_max", 0), positive=True)
            if qty is not None and qty_max is not None and qty > qty_max:
                err(path + ".qty", "must be <= qty_max")
            finite(path + ".regen_per_day", node.get("regen_per_day", 0), low=0)
            metadata = node.get("metadata", {})
            if not isinstance(metadata, dict):
                err(path + ".metadata", "must be an object")
            elif CROP_PROFILE_KEY in metadata:
                try:
                    crop_profile = CropLifecycleKernel.normalize_profile(
                        metadata[CROP_PROFILE_KEY],
                        regen_per_day=node.get("regen_per_day", 0),
                        qty_max=node.get("qty_max", 0),
                    )
                except (CropLifecycleError, TypeError, ValueError, OverflowError) as exc:
                    err(path + f".metadata.{CROP_PROFILE_KEY}", str(exc))
                else:
                    for item_field in ("seed_item_id", "water_item_id"):
                        if crop_profile[item_field] not in items:
                            err(
                                path + f".metadata.{CROP_PROFILE_KEY}.{item_field}",
                                f"unknown item: {crop_profile[item_field]}",
                            )

        for index, quest in enumerate(payload.get("quests", [])):
            path = f"quests[{index}]"
            if not quest.get("id") or not quest.get("title"):
                err(path, "id and title are required")
            if str(quest.get("status", "active")) not in {"inactive", "active", "completed", "failed", "abandoned"}:
                err(path + ".status", "invalid quest status")
            owner_id = quest.get("owner_id")
            if owner_id and str(owner_id) not in actors:
                err(path + ".owner_id", f"unknown actor: {owner_id}")
            for objective_index, objective in enumerate(quest.get("objectives") or []):
                if not isinstance(objective, dict):
                    continue
                target_kind, target_id = objective.get("target_kind"), objective.get("target_id")
                valid_targets = (
                    locations if target_kind == "location"
                    else existing_npcs | staged_npcs if target_kind == "npc"
                    else existing_characters | staged_characters if target_kind == "character"
                    else None
                )
                if target_id and valid_targets is None:
                    err(f"{path}.objectives[{objective_index}].target_kind", "must be location, npc, or character")
                elif target_id and str(target_id) not in valid_targets:
                    err(f"{path}.objectives[{objective_index}].target_id", f"unknown {target_kind}: {target_id}")

        seen_faction_relations: set[tuple[str, str]] = set()
        for index, relation in enumerate(payload.get("faction_relations", [])):
            path = f"faction_relations[{index}]"
            faction_a, faction_b = str(relation.get("faction_a", "")), str(relation.get("faction_b", ""))
            if faction_a == faction_b:
                err(path, "factions must differ")
            if faction_a not in factions:
                err(path + ".faction_a", f"unknown faction: {faction_a}")
            if faction_b not in factions:
                err(path + ".faction_b", f"unknown faction: {faction_b}")
            pair = tuple(sorted((faction_a, faction_b)))
            if pair in seen_faction_relations:
                err(path, "duplicate faction relation")
            seen_faction_relations.add(pair)
            lock_id = "|".join(pair)
            if ("faction_relation", lock_id) in locked:
                err(path, "canon-locked faction relation cannot be overwritten")
            for field in ("tension", "trust"):
                if not -100 <= float(relation.get(field, 0)) <= 100:
                    err(path + f".{field}", "must be -100..100")

        seen_arch: set[str] = set()
        for i, a in enumerate(payload.get("archetypes", [])):
            aid = str(a.get("id", ""))
            p = f"archetypes[{i}]"
            if not aid:
                err(p + ".id", "required")
                continue
            if aid in seen_arch:
                err(p + ".id", "duplicate archetype id")
            seen_arch.add(aid)
            if ("archetype", aid) in locked:
                err(p, "canon-locked archetype cannot be overwritten")
            for need, cfg in (a.get("needs") or {}).items():
                if not isinstance(cfg, dict):
                    err(f"{p}.needs.{need}", "must be an object")
                    continue
                for key in ("value", "baseline"):
                    if key in cfg and not 0 <= float(cfg[key]) <= 100:
                        err(f"{p}.needs.{need}.{key}", "must be 0..100")
                if not 0 <= float(cfg.get("drift_per_day", 0)) <= 1:
                    err(f"{p}.needs.{need}.drift_per_day", "must be 0..1")
                if str(cfg.get("curve", "quadratic")) not in _ALLOWED_CURVES:
                    err(f"{p}.needs.{need}.curve", f"must be one of {sorted(_ALLOWED_CURVES)}")
            for j, action in enumerate(a.get("actions") or []):
                self._validate_action(action, f"{p}.actions[{j}]", locations, err)

        templates = {str(t.get("id")): t for t in payload.get("rule_templates", []) if t.get("id")}
        for i, t in enumerate(payload.get("rule_templates", [])):
            self._validate_rule(t, f"rule_templates[{i}]", err, warn)
        for i, r in enumerate(payload.get("rules", [])):
            merged = dict(templates.get(str(r.get("template_id", "")), {}))
            merged.update(r)
            self._validate_rule(merged, f"rules[{i}]", err, warn)
            rid = str(r.get("id", ""))
            if rid and ("rule", rid) in locked:
                err(f"rules[{i}]", "canon-locked rule cannot be overwritten")

        for i, r in enumerate(payload.get("reactions", [])):
            p = f"reactions[{i}]"
            rid = str(r.get("id", ""))
            if not rid:
                err(p + ".id", "required")
            if rid and ("reaction", rid) in locked:
                err(p, "canon-locked reaction cannot be overwritten")
            if not r.get("trigger_event_type"):
                err(p + ".trigger_event_type", "required")
            if "repeat_policy" not in r:
                err(p + ".repeat_policy", "must be explicit")
            elif r.get("repeat_policy") not in _ALLOWED_REPEAT:
                err(p + ".repeat_policy", f"must be one of {sorted(_ALLOWED_REPEAT)}")
            if r.get("repeat_policy") == "count_limited" and not 1 <= int(r.get("repeat_limit", 0)) <= 8:
                err(p + ".repeat_limit", "must be 1..8")
            prob = float(r.get("probability", 1.0))
            if not 0 <= prob <= 1:
                err(p + ".probability", "must be 0..1")
            effects = r.get("effects") or []
            if not effects:
                err(p + ".effects", "must contain at least one effect")
            self_emit = any(str(e.get("type", "")).lower() == "emit" and str(e.get("event_type", "")) == str(r.get("trigger_event_type", "")) for e in effects if isinstance(e, dict))
            if self_emit and r.get("repeat_policy") != "once_per_cascade" and int(r.get("repeat_limit", 99)) > 3:
                err(p, "self-triggering reaction must be once_per_cascade or count_limited<=3")

        for i, recipe in enumerate(payload.get("recipes", [])):
            p = f"recipes[{i}]"
            kind = str(recipe.get("kind", ""))
            if kind not in _ALLOWED_RECIPE_KINDS:
                err(p + ".kind", f"must be one of {sorted(_ALLOWED_RECIPE_KINDS)}")
            finite(p + ".dc", recipe.get("dc", 10), low=1, high=40)
            finite(p + ".hours", recipe.get("hours", 1), low=0)
            recipe_inputs = recipe.get("inputs") or {}
            if not isinstance(recipe_inputs, dict):
                err(p + ".inputs", "must be an object")
                recipe_inputs = {}
            for item_id, qty in recipe_inputs.items():
                if str(item_id) not in items:
                    err(p + ".inputs", f"unknown item reference: {item_id}")
                finite(p + ".inputs", qty, positive=True)
            out = recipe.get("output_item_id")
            if out and str(out) not in items:
                err(p + ".output_item_id", f"unknown item reference: {out}")
            metadata = recipe.get("metadata") or {}
            if not isinstance(metadata, dict):
                err(p + ".metadata", "must be an object")
            elif "player_craftable" in metadata and not isinstance(
                metadata["player_craftable"], bool
            ):
                err(p + ".metadata.player_craftable", "must be boolean")
            elif metadata.get("player_craftable") is True:
                # Public crafting uses canonical stations, tool ownership and
                # learned qualifications. These are eligibility gates; the
                # recipe DC does not imply a caller-authored success roll.
                inputs = recipe.get("inputs")
                if not isinstance(inputs, dict) or not inputs or len(inputs) > 32:
                    err(p + ".inputs", "player-craftable recipes require 1..32 inputs")
                for field in ("station_tag", "skill"):
                    value = recipe.get(field)
                    if value is not None:
                        try:
                            if not isinstance(value, str) or self.e._clean_id(value) != value:
                                raise ValueError("not canonical")
                        except (TypeError, ValueError):
                            err(p + "." + field, "must be a canonical identifier or null")
                if "required_tool_item_id" in metadata:
                    tool_id = metadata["required_tool_item_id"]
                    if not isinstance(tool_id, str) or tool_id not in items:
                        err(p + ".metadata.required_tool_item_id", "unknown tool item reference")
                    elif isinstance(inputs, dict) and tool_id in inputs:
                        err(p + ".metadata.required_tool_item_id", "required tool cannot also be consumed as an input")
                try:
                    duration_minutes = math.ceil(float(recipe.get("hours", 1)) * 60)
                except (TypeError, ValueError, OverflowError):
                    duration_minutes = 0
                if not 1 <= duration_minutes <= 1440:
                    err(p + ".hours", "player-craftable duration must be 1..1440 minutes")
                if not out:
                    err(p + ".output_item_id", "player-craftable output is required")
                finite(p + ".output_qty", recipe.get("output_qty", 1), positive=True)

        arch_ids = seen_arch | {r["id"] for r in self._existing_archetypes(campaign_id)}
        embedding_requests = [npc for npc in payload.get("npcs", []) if "population_cohort_id" in npc]
        embedding_cohorts: dict[str, dict[str, Any]] = {}
        if embedding_requests:
            if len(embedding_requests) > 40:
                err("npcs", "at most 40 explicit cohort residents may be materialized in one batch")
            with self.e._db() as embedding_db:
                embedding_cohorts = {str(row["id"]): dict(row) for row in embedding_db.execute("SELECT id,location_id,faction_id,count FROM population_cohorts WHERE campaign_id=?", (campaign_id,))}
            embedding_cohorts.update({str(row["id"]): row for row in payload.get("population_cohorts", []) if isinstance(row, dict) and row.get("id")})
        embedding_counts: dict[str, int] = {}
        embedding_ids: set[str] = set()
        for i, npc in enumerate(payload.get("npcs", [])):
            p = f"npcs[{i}]"
            nid = str(npc.get("id", ""))
            if "population_cohort_id" in npc:
                cohort_id = npc["population_cohort_id"]
                if not isinstance(cohort_id, str) or not cohort_id.strip():
                    err(p + ".population_cohort_id", "must be a canonical cohort identifier")
                else:
                    try:
                        if self.e._clean_id(cohort_id) != cohort_id:
                            raise ValueError("not canonical")
                    except ValueError:
                        err(p + ".population_cohort_id", "must be a canonical cohort identifier")
                    cohort = embedding_cohorts.get(cohort_id)
                    if cohort is None:
                        err(p + ".population_cohort_id", "unknown cohort in this campaign or batch")
                    else:
                        if npc.get("location") != cohort.get("location_id") or npc.get("faction_id") != cohort.get("faction_id"):
                            err(p + ".population_cohort_id", "new resident must match cohort location and faction")
                        embedding_counts[cohort_id] = embedding_counts.get(cohort_id, 0) + 1
                        try:
                            count = float(cohort.get("count", 0))
                            if not math.isfinite(count) or count < embedding_counts[cohort_id]:
                                raise ValueError("insufficient whole residents")
                        except (TypeError, ValueError):
                            err(p + ".population_cohort_id", "cohort has insufficient whole residents for this batch")
                if nid in existing_npcs or nid in embedding_ids:
                    err(p + ".id", "cohort materialization requires a new unique NPC identity")
                embedding_ids.add(nid)
                if str(npc.get("status", "alive")) != "alive" or int(npc.get("hp", npc.get("max_hp", 1))) <= 0:
                    err(p, "new cohort resident must be living and capable at materialization")
            if not nid or not npc.get("name"):
                err(p, "id and name are required")
            if nid and ("npc", nid) in locked:
                err(p, "canon-locked NPC cannot be overwritten")
            aid = npc.get("archetype_id")
            if aid and str(aid) not in arch_ids:
                err(p + ".archetype_id", f"unknown archetype: {aid}")
            loc = npc.get("location")
            if loc and str(loc) not in locations:
                err(p + ".location", f"unknown location: {loc}")
            faction_id = npc.get("faction_id")
            if faction_id and str(faction_id) not in factions:
                err(p + ".faction_id", f"unknown faction: {faction_id}")
            if str(npc.get("importance", "minor")) not in {"minor", "supporting", "major"}:
                err(p + ".importance", "must be minor, supporting, or major")
            max_hp = int(npc.get("max_hp", 1))
            hp = int(npc.get("hp", max_hp))
            if max_hp < 1 or not 0 <= hp <= max_hp:
                err(p + ".hp", "must satisfy 0 <= hp <= max_hp and max_hp >= 1")

        existing_link_pairs = set()
        with self.e._db() as db:
            for row in db.execute(
                "SELECT from_id,to_id FROM location_links WHERE campaign_id=?",
                (campaign_id,),
            ):
                existing_link_pairs.add((str(row["from_id"]), str(row["to_id"])))
        staged_link_pairs = set()
        for row in payload.get("location_links", []):
            if not isinstance(row, dict):
                continue
            source = str(row.get("from_id") or "")
            destination = str(row.get("to_id") or "")
            staged_link_pairs.add((source, destination))
            if bool(row.get("bidirectional", True)):
                staged_link_pairs.add((destination, source))

        provider_locations = {**existing_npc_locations, **staged_npc_locations}
        seen_setup_ids: set[str] = set()
        staged_materialized_ids: set[str] = set()
        staged_freight_service_ids: set[str] = set()
        staged_freight_route_ids: set[str] = set()
        for index, setup in enumerate(payload.get("player_freight_setups", [])):
            path = f"player_freight_setups[{index}]"
            if not isinstance(setup, dict):
                err(path, "must be an object")
                continue
            allowed = {
                "id", "source_location_id", "destination_location_id",
                "operator_id", "depot_operator_id", "depot_service_id",
                "depot_name", "storage_label", "shipping_service_id",
                "shipping_service_name", "route_id", "item_ids", "max_qty",
                "currency_key", "rent_amount", "rent_minutes", "travel_hours",
                "capacity_qty_per_day", "risk", "cost_per_qty",
            }
            if set(setup) != allowed:
                err(path, "must contain exactly the typed freight setup fields")
                continue
            identifiers = {
                field: str(setup.get(field) or "")
                for field in (
                    "id", "source_location_id", "destination_location_id",
                    "operator_id", "depot_operator_id", "depot_service_id",
                    "shipping_service_id", "route_id",
                )
            }
            for field, value in identifiers.items():
                try:
                    canonical = self.e._clean_id(value)
                except (TypeError, ValueError):
                    canonical = ""
                if not value or canonical != value:
                    err(path + f".{field}", "must be a canonical identifier")
            setup_id = identifiers["id"]
            if setup_id in seen_setup_ids:
                err(path + ".id", "duplicate freight setup id")
            seen_setup_ids.add(setup_id)
            source_id = identifiers["source_location_id"]
            destination_id = identifiers["destination_location_id"]
            if source_id not in locations:
                err(path + ".source_location_id", "unknown source location")
            if destination_id not in locations:
                err(path + ".destination_location_id", "unknown destination location")
            if source_id == destination_id:
                err(path, "freight setup requires distinct source and destination locations")
            if (source_id, destination_id) not in existing_link_pairs | staged_link_pairs:
                err(path, "source and destination must share a canonical travel link")
            operator_id = identifiers["operator_id"]
            depot_operator_id = identifiers["depot_operator_id"]
            if provider_locations.get(operator_id) != source_id:
                err(path + ".operator_id", "shipping operator must be a local NPC")
            if provider_locations.get(depot_operator_id) != destination_id:
                err(path + ".depot_operator_id", "depot operator must be a local NPC")
            for field in ("depot_name", "shipping_service_name"):
                value = setup.get(field)
                if not isinstance(value, str) or not value.strip() or len(value) > 200:
                    err(path + f".{field}", "must be non-empty text up to 200 characters")
            label = setup.get("storage_label")
            if not isinstance(label, str) or not label.strip() or len(label) > 120:
                err(path + ".storage_label", "must be non-empty text up to 120 characters")
            depot_service_id = identifiers["depot_service_id"]
            shipping_service_id = identifiers["shipping_service_id"]
            route_id = identifiers["route_id"]
            if depot_service_id == shipping_service_id:
                err(path, "depot and shipping services must have distinct ids")
            if (
                depot_service_id in existing_services | staged_services | staged_freight_service_ids
                or shipping_service_id in existing_services | staged_services | staged_freight_service_ids
            ):
                err(path, "freight setup service ids must be new")
            staged_freight_service_ids.update({depot_service_id, shipping_service_id})
            if route_id in routes | staged_freight_route_ids:
                err(path + ".route_id", "freight setup route id must be new")
            staged_freight_route_ids.add(route_id)
            expected_storage_id = _registered_service_interior_id(campaign_id, depot_service_id)
            if expected_storage_id in staged_materialized_ids:
                err(path + ".depot_service_id", "duplicate derived depot interior")
            staged_materialized_ids.add(expected_storage_id)
            if (
                expected_storage_id in existing_locations
                or expected_storage_id in staged_locations
                or expected_storage_id in existing_storages
                or expected_storage_id in existing_market_locations
                or expected_storage_id in existing_stocked_locations
            ):
                err(path + ".depot_service_id", "derived depot interior collides with existing world material")
            item_ids = setup.get("item_ids")
            if (
                not isinstance(item_ids, list)
                or not 1 <= len(item_ids) <= 16
                or any(not isinstance(item_id, str) for item_id in item_ids)
                or len(set(item_ids)) != len(item_ids)
            ):
                err(path + ".item_ids", "must contain 1 to 16 unique item identifiers")
            elif any(item_id not in items for item_id in item_ids):
                err(path + ".item_ids", "all shipping items must exist in this campaign or batch")
            finite(path + ".max_qty", setup.get("max_qty"), positive=True, high=EconomyKernel.MAX_QUANTITY)
            finite(path + ".rent_amount", setup.get("rent_amount"), positive=True, high=EconomyKernel.MAX_PRICE)
            finite(path + ".travel_hours", setup.get("travel_hours"), positive=True, high=EconomyKernel.MAX_TRAVEL_HOURS)
            finite(path + ".capacity_qty_per_day", setup.get("capacity_qty_per_day"), positive=True, high=EconomyKernel.MAX_QUANTITY)
            finite(path + ".risk", setup.get("risk"), low=0, high=1)
            finite(path + ".cost_per_qty", setup.get("cost_per_qty"), positive=True, high=EconomyKernel.MAX_PRICE)
            rent_minutes = setup.get("rent_minutes")
            if isinstance(rent_minutes, bool) or not isinstance(rent_minutes, int) or not 1 <= rent_minutes <= 525_600:
                err(path + ".rent_minutes", "must be an integer from 1 to 525600")
            if setup.get("currency_key") != "gp":
                err(path + ".currency_key", "authored freight uses gp")
            if generation is not None:
                for field in ("id", "depot_service_id", "shipping_service_id", "route_id"):
                    if not identifiers[field].startswith(generated_prefix):
                        err(path + f".{field}", f"generated id must use namespace prefix {generated_prefix}")

        # Optional trusted content: this grants no office during authoring.
        # Live polity/role/control checks remain in the shared DB registrar,
        # which runs identically inside dry-run and atomic promotion.
        office_setups = payload.get("organization_office_setups", [])
        office_policy_ids: set[str] = set()
        office_objective_ids: set[tuple[str, str]] = set()
        if not isinstance(office_setups, list):
            err("organization_office_setups", "must be an array")
        elif len(office_setups) > 8:
            err("organization_office_setups", "row cap is 8")
        else:
            for index, raw_setup in enumerate(office_setups):
                path = f"organization_office_setups[{index}]"
                try:
                    setup = normalize_organization_office_setup(raw_setup)
                except (TypeError, ValueError) as exc:
                    err(path, str(exc))
                    continue
                objective_key = (setup["faction_id"], setup["objective_id"])
                if setup["policy_id"] in office_policy_ids or objective_key in office_objective_ids:
                    err(path, "policy and faction objective identifiers must be unique")
                office_policy_ids.add(setup["policy_id"])
                office_objective_ids.add(objective_key)
                for field, references in (
                    ("faction_id", existing_factions | staged_factions),
                    ("incumbent_npc_id", existing_npcs | staged_npcs),
                    ("recipient_id", existing_characters | staged_characters),
                    ("source_region", locations),
                ):
                    if setup[field] not in references:
                        err(path + "." + field, "must reference this campaign or batch")
                if ("faction", setup["faction_id"]) in locked:
                    err(path + ".faction_id", "canon-locked faction cannot be modified")
                npc_location = staged_npc_locations.get(
                    setup["incumbent_npc_id"], existing_npc_locations.get(setup["incumbent_npc_id"])
                )
                character_location = staged_character_locations.get(
                    setup["recipient_id"], existing_character_locations.get(setup["recipient_id"])
                )
                if npc_location != setup["source_region"] or character_location != setup["source_region"]:
                    err(path, "incumbent and recipient must be local to the source region")
                if generation is not None:
                    for field in ("policy_id", "objective_id"):
                        if not setup[field].startswith(generated_prefix):
                            err(path + "." + field, f"generated id must use namespace prefix {generated_prefix}")

        # Optional mechanics declarations reuse Rules and Training. These are
        # trusted setup records, never a player's free-form gameplay mechanics.
        setting_setups = payload.get("setting_rules_setups", [])
        if not isinstance(setting_setups, list) or len(setting_setups) > 1:
            err("setting_rules_setups", "must be an array with at most one setup")
        else:
            for index, raw_setup in enumerate(setting_setups):
                path = f"setting_rules_setups[{index}]"
                try:
                    setup = normalize_setting_rules_setup(raw_setup)
                except (TypeError, ValueError) as exc:
                    err(path, str(exc))
                    continue
                if generation is not None and not setup["setup_id"].startswith(generated_prefix):
                    err(path + ".setup_id", f"generated id must use namespace prefix {generated_prefix}")
                for binding in setup["progression_bindings"]:
                    character_id = binding["character_id"]
                    if character_id not in existing_characters | staged_characters:
                        err(path + ".progression_bindings", "character must reference this campaign or batch")
                    if ("character", character_id) in locked:
                        err(path + ".progression_bindings", "canon-locked character cannot be modified")
                for grant in setup["educator_grants"]:
                    npc_id = grant["educator_id"]
                    if npc_id not in existing_npcs | staged_npcs:
                        err(path + ".educator_grants", "educator must reference this campaign or batch")
                    if ("npc", npc_id) in locked:
                        err(path + ".educator_grants", "canon-locked NPC cannot be modified")
                for offering in setup["teaching_offerings"]:
                    if offering["location_id"] not in locations:
                        err(path + ".teaching_offerings", "location must reference this campaign or batch")
                    faction_id = offering["provider_faction_id"]
                    if faction_id is not None and faction_id not in existing_factions | staged_factions:
                        err(path + ".teaching_offerings", "provider faction must reference this campaign or batch")

        favor_setups = payload.get("institution_favor_setups", [])
        if favor_setups and (
            not isinstance(generation, dict)
            or generation.get("mode") != "bootstrap"
            or generation.get("institution_favor_profile") is None
        ):
            err(
                "institution_favor_setups",
                "requires an explicit generated bootstrap institution favor profile",
            )
        staged_npc_rows = {
            str(row.get("id")): row
            for row in payload.get("npcs", [])
            if isinstance(row, dict) and row.get("id")
        }
        staged_market_rows = {
            str(row.get("id")): row
            for row in payload.get("economy_markets", [])
            if isinstance(row, dict) and row.get("id")
        }
        for index, raw_setup in enumerate(
            favor_setups if isinstance(favor_setups, list) else []
        ):
            path = f"institution_favor_setups[{index}]"
            try:
                setup = normalize_institution_favor_setup(raw_setup)
            except (InstitutionFavorSetupError, TypeError, ValueError) as exc:
                err(path, str(exc))
                continue
            for field in ("template_id", "policy_id", "role_id", "objective_id"):
                if not setup[field].startswith(generated_prefix):
                    err(
                        path + f".{field}",
                        f"generated id must use namespace prefix {generated_prefix}",
                    )
            if setup["faction_id"] not in staged_factions:
                err(path + ".faction_id", "favor faction must be authored by this batch")
            if setup["source_region"] not in staged_locations:
                err(path + ".source_region", "favor location must be authored by this batch")
            if setup["item_id"] not in staged_items:
                err(path + ".item_id", "favor item must be authored by this batch")
            operator = staged_npc_rows.get(setup["operator_npc_id"])
            if not operator or (
                str(operator.get("location")) != setup["source_region"]
                or str(operator.get("faction_id")) != setup["faction_id"]
            ):
                err(
                    path + ".operator_npc_id",
                    "favor operator must be a local NPC of the authored faction",
                )
            beneficiary = staged_npc_rows.get(setup["beneficiary_npc_id"])
            if not beneficiary or str(beneficiary.get("location")) != setup["source_region"]:
                err(
                    path + ".beneficiary_npc_id",
                    "favor beneficiary must be an authored local NPC",
                )
            market = staged_market_rows.get(setup["market_id"])
            if not market or (
                str(market.get("location_id")) != setup["source_region"]
                or str(market.get("currency_key", "gp")) != setup["currency_key"]
                or str(market.get("visibility", "public")) != "public"
            ):
                err(path + ".market_id", "favor market must be authored, public, and local")
            matching_market_items = [
                row
                for row in payload.get("economy_market_items", [])
                if isinstance(row, dict)
                and str(row.get("market_id")) == setup["market_id"]
                and str(row.get("item_id")) == setup["item_id"]
            ]
            if len(matching_market_items) != 1:
                err(path + ".item_id", "favor item requires one authored market quote")
            balance_key = (
                "faction",
                setup["faction_id"],
                setup["currency_key"],
            )
            if balance_key in existing_balance_keys:
                err(path, "favor setup cannot top up an existing faction purse")
            matching_balances = [
                row
                for row in payload.get("economy_balances", [])
                if isinstance(row, dict)
                and (
                    str(row.get("owner_kind")),
                    str(row.get("owner_id")),
                    str(row.get("currency_key", "gp")),
                )
                == balance_key
            ]
            matching_balance_amount = (
                finite(
                    path + ".reward_balance",
                    matching_balances[0].get("amount"),
                    low=0,
                )
                if len(matching_balances) == 1
                else None
            )
            if (
                len(matching_balances) != 1
                or matching_balance_amount is None
                or matching_balance_amount + 1e-9 < setup["reward_amount"]
            ):
                err(
                    path,
                    "favor setup requires one new sufficient faction reward purse",
                )

        for index, service in enumerate(payload.get("town_services", [])):
            path = f"town_services[{index}]"
            if not isinstance(service, dict):
                err(path, "must be an object")
                continue
            allowed = {
                "id", "location_id", "kind", "name", "operator_id",
                "inventory", "schedule", "state",
            }
            unknown = sorted(set(service) - allowed)
            if unknown:
                err(path, f"unsupported fields: {', '.join(unknown)}")
            service_id = str(service.get("id", ""))
            location_id = str(service.get("location_id", ""))
            provider_id = str(service.get("operator_id", ""))
            if not service_id or not service.get("name"):
                err(path, "id and name are required")
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            service_kind = str(service.get("kind", "")).lower()
            if service_kind not in {"lodging", "freight"}:
                err(path + ".kind", "authored town service must be lodging or freight")
            if provider_id not in existing_npcs | staged_npcs:
                err(path + ".operator_id", f"unknown NPC provider: {provider_id}")
            elif provider_locations.get(provider_id) != location_id:
                err(path + ".operator_id", "provider must be local to the service")
            if service.get("inventory") != []:
                err(path + ".inventory", "authored service inventory must be empty")
            if service.get("schedule") != {}:
                err(path + ".schedule", "authored service schedule must be empty")
            state = service.get("state")
            if not isinstance(state, dict):
                err(path + ".state", "must be an object")
                continue
            state_allowed = (
                {
                    "generated_namespace", "interaction_seed_version", "active",
                    "visibility", "provider_npc_id", "lodging", "building",
                }
                if service_kind == "lodging"
                else {
                    "generated_namespace", "interaction_seed_version", "active",
                    "visibility", "provider_npc_id", "shipping_offer",
                }
            )
            state_unknown = sorted(set(state) - state_allowed)
            if state_unknown:
                err(path + ".state", f"unsupported fields: {', '.join(state_unknown)}")
            namespace = str((generation or {}).get("namespace", ""))
            if state.get("generated_namespace") != namespace:
                err(path + ".state.generated_namespace", "must match generation namespace")
            if state.get("interaction_seed_version") != 1:
                err(path + ".state.interaction_seed_version", "must equal 1")
            if state.get("active") is not True or state.get("visibility") != "public":
                err(path + ".state", "authored service must be active and public")
            if state.get("provider_npc_id") != provider_id:
                err(path + ".state.provider_npc_id", "must match operator_id")
            if service_kind == "freight":
                if set(state) != state_allowed:
                    err(path + ".state", "freight state must contain exactly its typed offer fields")
                offer = state.get("shipping_offer")
                offer_keys = {
                    "version", "route_id", "destination_storage_id", "item_ids",
                    "max_qty", "currency_key",
                }
                if not isinstance(offer, dict) or set(offer) != offer_keys:
                    err(path + ".state.shipping_offer", "must contain the exact shipping offer fields")
                    continue
                if offer.get("version") != "player-shipping-offer.v1":
                    err(path + ".state.shipping_offer.version", "must equal player-shipping-offer.v1")
                route_id = str(offer.get("route_id") or "")
                storage_id = str(offer.get("destination_storage_id") or "")
                route = route_details.get(route_id)
                if route_id not in routes or not isinstance(route, dict):
                    err(path + ".state.shipping_offer.route_id", f"unknown route: {route_id}")
                if storage_id not in storages:
                    err(path + ".state.shipping_offer.destination_storage_id", f"unknown storage: {storage_id}")
                destination_location = storage_locations.get(storage_id)
                if isinstance(route, dict):
                    if (
                        str(route.get("from_location_id") or "") != location_id
                        or str(route.get("to_location_id") or "") != str(destination_location or "")
                    ):
                        err(path + ".state.shipping_offer.route_id", "route must connect the service to the destination storage location")
                    travel = finite(path + ".state.shipping_offer.route_id.travel_hours", route.get("travel_hours"), positive=True)
                    cost = finite(path + ".state.shipping_offer.route_id.cost_per_qty", route.get("cost_per_qty"), positive=True)
                    if travel is not None and travel > EconomyKernel.MAX_TRAVEL_HOURS:
                        err(path + ".state.shipping_offer.route_id.travel_hours", "exceeds the economy travel bound")
                    if cost is not None and cost > EconomyKernel.MAX_PRICE:
                        err(path + ".state.shipping_offer.route_id.cost_per_qty", "exceeds the economy price bound")
                    if not route.get("carrier_owner_kind") or not route.get("carrier_owner_id"):
                        err(path + ".state.shipping_offer.route_id", "paid freight route requires a carrier owner")
                    if route.get("active") is False or route.get("active") == 0:
                        err(path + ".state.shipping_offer.route_id", "freight route must be active")
                item_ids = offer.get("item_ids")
                if (
                    not isinstance(item_ids, list)
                    or not 1 <= len(item_ids) <= 16
                    or any(not isinstance(item_id, str) for item_id in item_ids)
                    or len(set(item_ids)) != len(item_ids)
                ):
                    err(path + ".state.shipping_offer.item_ids", "must contain 1 to 16 unique item identifiers")
                elif any(item_id not in items for item_id in item_ids):
                    err(path + ".state.shipping_offer.item_ids", "all shipping items must exist in this campaign or batch")
                finite(path + ".state.shipping_offer.max_qty", offer.get("max_qty"), positive=True, high=EconomyKernel.MAX_QUANTITY)
                if offer.get("currency_key") != "gp":
                    err(path + ".state.shipping_offer.currency_key", "authored freight uses gp")
                continue
            lodging = state.get("lodging")
            lodging_keys = {
                "price", "currency_key", "capacity", "reservations",
                "duration_minutes", "credit_owner",
            }
            if not isinstance(lodging, dict) or set(lodging) != lodging_keys:
                err(path + ".state.lodging", "must contain the exact lodging contract fields")
            else:
                finite(path + ".state.lodging.price", lodging.get("price"), positive=True)
                if lodging.get("currency_key") != "gp":
                    err(path + ".state.lodging.currency_key", "generated lodging uses gp")
                capacity = lodging.get("capacity")
                if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 12:
                    err(path + ".state.lodging.capacity", "must be an integer from 1 to 12")
                if lodging.get("reservations") != []:
                    err(path + ".state.lodging.reservations", "must start empty")
                duration = lodging.get("duration_minutes")
                if isinstance(duration, bool) or not isinstance(duration, int) or not 1 <= duration <= 1440:
                    err(path + ".state.lodging.duration_minutes", "must be an integer from 1 to 1440")
                if lodging.get("credit_owner") != {"kind": "npc", "id": provider_id}:
                    err(path + ".state.lodging.credit_owner", "must be the local NPC provider")
            building = state.get("building")
            if (
                not isinstance(building, dict)
                or set(building) != {"kind", "access", "description"}
                or building.get("access") != "public"
                or not str(building.get("kind") or "").strip()
                or not str(building.get("description") or "").strip()
            ):
                err(path + ".state.building", "must describe one public service access point")

        operator_documents = payload.get("operators", [])
        if not isinstance(operator_documents, list):
            err("operators", "must be a list")
        else:
            seen_operators: set[str] = set()
            for index, operator in enumerate(operator_documents):
                path = f"operators[{index}]"
                try:
                    normalized = MechanismKernel.validate_operator_document(operator)
                    if normalized["id"] in seen_operators:
                        err(path + ".id", "duplicate operator id")
                    seen_operators.add(normalized["id"])
                    if generation is not None and normalized["id"] in existing_operator_ids:
                        err(path + ".id", "generated content is additive and cannot overwrite an existing id")
                    if ("mechanism_operator", normalized["id"]) in locked:
                        err(path, "canon-locked mechanism operator cannot be overwritten")
                except (TypeError, ValueError) as exc:
                    err(path, str(exc))

        def owner_known(kind: str, owner_id: str) -> bool:
            if kind == "character":
                return owner_id in existing_characters | staged_characters
            if kind == "npc":
                return owner_id in existing_npcs | staged_npcs
            if kind == "faction":
                return owner_id in factions
            if kind == "location":
                return owner_id in locations
            return False

        for index, market in enumerate(payload.get("economy_markets", [])):
            path = f"economy_markets[{index}]"
            if not isinstance(market, dict):
                err(path, "must be an object")
                continue
            if not market.get("id") or not market.get("name"):
                err(path, "id and name are required")
            location_id = str(market.get("location_id", ""))
            owner_kind = str(market.get("owner_kind", "location"))
            owner_id = str(market.get("owner_id") or location_id)
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            if not owner_known(owner_kind, owner_id):
                err(path + ".owner_id", f"unknown {owner_kind}: {owner_id}")
            buy = finite(path + ".buy_markup", market.get("buy_markup", 1), positive=True)
            sell = finite(path + ".sell_discount", market.get("sell_discount", 0.5), low=0)
            if buy is not None and sell is not None and sell > buy:
                err(path + ".sell_discount", "cannot exceed buy_markup")
            if str(market.get("visibility", "public")) not in {"public", "private", "undiscovered"}:
                err(path + ".visibility", "must be public, private, or undiscovered")
            market_state = market.get("state") or {}
            if not isinstance(market_state, dict):
                err(path + ".state", "must be an object")
            elif market_state.get("provider_npc_id") is not None:
                provider_id = str(market_state["provider_npc_id"])
                if provider_id not in existing_npcs | staged_npcs:
                    err(path + ".state.provider_npc_id", f"unknown NPC provider: {provider_id}")
                elif provider_locations.get(provider_id) != location_id:
                    err(path + ".state.provider_npc_id", "provider must be local to the market")

        for index, row in enumerate(payload.get("economy_market_items", [])):
            path = f"economy_market_items[{index}]"
            if str(row.get("market_id", "")) not in markets:
                err(path + ".market_id", f"unknown market: {row.get('market_id')}")
            if str(row.get("item_id", "")) not in items:
                err(path + ".item_id", f"unknown item: {row.get('item_id')}")
            for key in ("target_stock", "reorder_point", "demand_per_day"):
                finite(path + f".{key}", row.get(key, 0), low=0)
            finite(path + ".demand_pressure", row.get("demand_pressure", 0), low=-1, high=1)
            floor = finite(path + ".floor_mult", row.get("floor_mult", 0.25), positive=True)
            ceiling = finite(path + ".ceiling_mult", row.get("ceiling_mult", 4), positive=True)
            if floor is not None and ceiling is not None and ceiling < floor:
                err(path + ".ceiling_mult", "must be >= floor_mult")

        for index, row in enumerate(payload.get("economy_extractors", [])):
            path = f"economy_extractors[{index}]"
            location_id = str(row.get("location_id", ""))
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            owner_kind = str(row.get("owner_kind", ""))
            owner_id = str(row.get("owner_id", ""))
            if not owner_known(owner_kind, owner_id):
                err(path + ".owner_id", f"unknown {owner_kind}: {owner_id}")
            if str(row.get("resource_node_id", "")) not in resource_nodes:
                err(path + ".resource_node_id", f"unknown resource node: {row.get('resource_node_id')}")
            finite(path + ".units_per_day", row.get("units_per_day", 1), low=0)
            finite(path + ".max_units_per_step", row.get("max_units_per_step", 100), positive=True)

        for index, row in enumerate(payload.get("economy_producers", [])):
            path = f"economy_producers[{index}]"
            location_id = str(row.get("location_id", ""))
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            owner_kind = str(row.get("owner_kind", ""))
            owner_id = str(row.get("owner_id", ""))
            if not owner_known(owner_kind, owner_id):
                err(path + ".owner_id", f"unknown {owner_kind}: {owner_id}")
            if str(row.get("recipe_id", "")) not in recipes:
                err(path + ".recipe_id", f"unknown recipe: {row.get('recipe_id')}")
            finite(path + ".batches_per_day", row.get("batches_per_day", 1), low=0)
            finite(path + ".max_batches_per_step", row.get("max_batches_per_step", 24), low=1, high=1000)
            state = row.get("state", {})
            if state is None:
                state = {}
            if not isinstance(state, dict):
                err(path + ".state", "must be an object")
            elif BUSINESS_SALE_OFFER_KEY in state:
                try:
                    offer = normalize_business_sale_offer(
                        state[BUSINESS_SALE_OFFER_KEY],
                        expected_seller_kind=owner_kind,
                        expected_seller_id=owner_id,
                    )
                except (PlayerBusinessError, TypeError, ValueError) as exc:
                    err(path + f".state.{BUSINESS_SALE_OFFER_KEY}", str(exc))
                else:
                    known_currency_keys = {
                        currency_key
                        for _kind, _owner_id, currency_key in existing_balance_keys
                    }
                    known_currency_keys.update(existing_market_currency_keys)
                    known_currency_keys.update(
                        str(balance.get("currency_key", "gp"))
                        for balance in payload.get("economy_balances", [])
                        if isinstance(balance, dict)
                    )
                    known_currency_keys.update(
                        str(market.get("currency_key", "gp"))
                        for market in payload.get("economy_markets", [])
                        if isinstance(market, dict)
                    )
                    if offer["currency_key"] not in known_currency_keys:
                        err(
                            path + f".state.{BUSINESS_SALE_OFFER_KEY}.currency_key",
                            "sale currency must already exist in an authored market or balance",
                        )
                    if owner_kind == "npc" and provider_locations.get(owner_id) != location_id:
                        err(
                            path + f".state.{BUSINESS_SALE_OFFER_KEY}.seller_id",
                            "NPC seller must be local to the producer",
                        )
                    if owner_kind == "location" and owner_id != location_id:
                        err(
                            path + f".state.{BUSINESS_SALE_OFFER_KEY}.seller_id",
                            "location seller must own the producer at that location",
                        )

        for index, row in enumerate(payload.get("economy_routes", [])):
            path = f"economy_routes[{index}]"
            origin = str(row.get("from_location_id", ""))
            destination = str(row.get("to_location_id", ""))
            if origin not in locations:
                err(path + ".from_location_id", f"unknown location: {origin}")
            if destination not in locations:
                err(path + ".to_location_id", f"unknown location: {destination}")
            if origin == destination:
                err(path, "route endpoints must differ")
            finite(path + ".travel_hours", row.get("travel_hours", 0), low=0)
            finite(path + ".capacity_qty_per_day", row.get("capacity_qty_per_day", 100), low=0)
            finite(path + ".risk", row.get("risk", 0), low=0, high=1)
            finite(path + ".cost_per_qty", row.get("cost_per_qty", 0), low=0)

        for index, row in enumerate(payload.get("economy_supply_links", [])):
            path = f"economy_supply_links[{index}]"
            for key in ("source_market_id", "dest_market_id"):
                if str(row.get(key, "")) not in markets:
                    err(path + f".{key}", f"unknown market: {row.get(key)}")
            if str(row.get("item_id", "")) not in items:
                err(path + ".item_id", f"unknown item: {row.get('item_id')}")
            route_id = row.get("route_id")
            if route_id and str(route_id) not in routes:
                err(path + ".route_id", f"unknown route: {route_id}")
            finite(path + ".reorder_point", row.get("reorder_point", 2), low=0)
            finite(path + ".reorder_qty", row.get("reorder_qty", 5), positive=True)
            finite(path + ".source_reserve", row.get("source_reserve", 2), low=0)

        for section, value_key in (("economy_inventories", "qty"), ("economy_balances", "amount")):
            for index, row in enumerate(payload.get(section, [])):
                path = f"{section}[{index}]"
                owner_kind = str(row.get("owner_kind", ""))
                owner_id = str(row.get("owner_id", ""))
                if not owner_known(owner_kind, owner_id):
                    err(path + ".owner_id", f"unknown {owner_kind}: {owner_id}")
                if section == "economy_inventories" and str(row.get("item_id", "")) not in items:
                    err(path + ".item_id", f"unknown item: {row.get('item_id')}")
                finite(path + f".{value_key}", row.get(value_key, 0), low=0)

        for index, row in enumerate(payload.get("settlement_profiles", [])):
            path = f"settlement_profiles[{index}]"
            location_id = str(row.get("location_id", ""))
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            for key in ("housing_capacity", "water_capacity"):
                finite(path + f".{key}", row.get(key, 0), low=0)
            for key in ("sanitation", "healthcare", "prosperity", "stability", "attractiveness"):
                finite(path + f".{key}", row.get(key, 0.5), low=0, high=1)

        for index, row in enumerate(payload.get("population_cohorts", [])):
            path = f"population_cohorts[{index}]"
            if not row.get("id"):
                err(path + ".id", "required")
            location_id = str(row.get("location_id", ""))
            if location_id not in locations:
                err(path + ".location_id", f"unknown location: {location_id}")
            faction_id = row.get("faction_id")
            if faction_id and str(faction_id) not in factions:
                err(path + ".faction_id", f"unknown faction: {faction_id}")
            if str(row.get("age_band", "mixed")) not in {"child", "adult", "elder", "mixed"}:
                err(path + ".age_band", "must be child, adult, elder, or mixed")
            for key in ("count", "birth_rate_annual", "death_rate_annual", "transition_rate_annual"):
                finite(path + f".{key}", row.get(key, 0), low=0)
            for key in ("labor_participation", "health", "wealth"):
                finite(path + f".{key}", row.get(key, 0.5), low=0, high=1)
            finite(path + ".migration_affinity", row.get("migration_affinity", 1), low=0, high=2)

        employment_rows = authored_rows("employment_jobs")
        employment_profile = None
        if isinstance(generation, dict) and generation.get("employment_profile") is not None:
            try:
                employment_profile = ProceduralWorldGenerator.normalize_employment_profile(
                    generation["employment_profile"]
                )
            except (TypeError, ValueError):
                pass
        if employment_rows and employment_profile is None:
            err("_generation.runtime.employment_jobs", "requires a validated employment_profile")
        staged_balances: dict[tuple[str, str, str], float] = {}
        for balance in payload.get("economy_balances", []):
            if not isinstance(balance, dict):
                continue
            try:
                amount = float(balance.get("amount"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(amount):
                staged_balances[(str(balance.get("owner_kind")), str(balance.get("owner_id")), str(balance.get("currency_key")))] = amount
        life = NpcLifeKernel(self.e)
        seen_jobs: set[str] = set()
        seen_job_locations: set[str] = set()
        for index, row in enumerate(employment_rows if isinstance(employment_rows, list) else []):
            path = f"employment_jobs[{index}]"
            if not isinstance(row, dict):
                err(path, "must be an object")
                continue
            allowed = {"id", "kind", "title", "location_id", "priority", "capacity", "requirements", "effects", "metadata", "terms"}
            if set(row) - allowed:
                err(path, f"unsupported fields: {sorted(set(row) - allowed)}")
            job_id = str(row.get("id", ""))
            if not job_id or self.e._clean_id(job_id) != job_id:
                err(path + ".id", "must be a canonical identifier")
            if job_id in seen_jobs:
                err(path + ".id", "duplicate id")
            seen_jobs.add(job_id)
            if job_id in existing_job_ids:
                err(path + ".id", "generated content is additive and cannot overwrite an existing job")
            if ("npc_job", job_id) in locked:
                err(path, "canon-locked job cannot be overwritten")
            location_id = str(row.get("location_id", ""))
            if location_id not in staged_locations:
                err(path + ".location_id", f"job requires a generated local location: {location_id}")
            if location_id in seen_job_locations:
                err(path + ".location_id", "only one generated paid job is allowed per location")
            seen_job_locations.add(location_id)
            if not str(row.get("kind", "")).strip() or not str(row.get("title", "")).strip():
                err(path, "kind and title are required")
            finite(path + ".priority", row.get("priority", 0), low=-1000, high=1000)
            capacity = row.get("capacity")
            if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 40:
                err(path + ".capacity", "must be an integer from 1 to 40")
            if row.get("requirements") != {} or row.get("effects") != []:
                err(path, "generated paid employment requires empty requirements and effects")
            metadata = row.get("metadata")
            if not isinstance(metadata, dict) or set(metadata) != {"generated_namespace", "advertisement"}:
                err(path + ".metadata", "requires only generated_namespace and advertisement")
            else:
                if str(metadata.get("generated_namespace")) != str((generation or {}).get("namespace", "")):
                    err(path + ".metadata.generated_namespace", "must match generation namespace")
                try:
                    advertisement = life._normalized_job_advertisement(metadata.get("advertisement"))
                    if advertisement != {"visibility": "public"}:
                        err(path + ".metadata.advertisement", "generated jobs must be public advertisements")
                except (TypeError, ValueError) as exc:
                    err(path + ".metadata.advertisement", str(exc))
            try:
                terms = life._normalized_employment_terms(row.get("terms"))
                if terms["employer_kind"] != "location" or terms["employer_id"] != location_id:
                    err(path + ".terms", "generated job employer must be its local location")
                if employment_profile is not None:
                    expected_terms = {
                        key: employment_profile[key]
                        for key in ("wage_mode", "wage_amount", "currency_key", "shift_minutes", "max_commute_hours")
                    }
                    if any(terms[key] != expected_terms[key] for key in expected_terms):
                        err(path + ".terms", "must match the generation employment_profile")
                    if capacity != employment_profile["job_capacity"]:
                        err(path + ".capacity", "must match employment_profile.job_capacity")
                funds = staged_balances.get(("location", location_id, terms["currency_key"]))
                due = terms["wage_amount"] * (capacity if isinstance(capacity, int) and not isinstance(capacity, bool) else 1)
                if funds is None or funds + 1e-9 < due:
                    err(path + ".terms", "generated employer lacks one funded shift in the declared currency")
            except (KeyError, TypeError, ValueError) as exc:
                err(path + ".terms", str(exc))
        if employment_profile is not None:
            populated: set[str] = set()
            for row in payload.get("locations", []):
                if not isinstance(row, dict):
                    continue
                try:
                    population = float((row.get("state") or {}).get("population", 0))
                except (AttributeError, TypeError, ValueError):
                    population = 0.0
                if math.isfinite(population) and population > 0:
                    populated.add(str(row.get("id")))
            if seen_job_locations != populated:
                err("_generation.runtime.employment_jobs", "requires exactly one job per generated populated location")
            citizen = next((row for row in payload.get("archetypes", []) if str(row.get("id", "")).endswith("__archetype_citizen")), None)
            wealth = ((citizen or {}).get("needs") or {}).get("wealth") if isinstance(citizen, dict) else None
            try:
                wealth_value = float((wealth or {}).get("value"))
            except (TypeError, ValueError):
                wealth_value = -1
            if not math.isfinite(wealth_value) or wealth_value < 60 or wealth_value != employment_profile["wealth_need"]:
                err("archetypes", "generated citizen wealth need must match employment_profile and be >=60")

        # Runtime-ready generation sections. Static validation resolves staged
        # references without mutating the campaign; scratch promotion then runs
        # the authoritative DB-backed validators before any live promotion.
        entities_by_kind = {
            "character": existing_characters | staged_characters,
            "npc": existing_npcs | staged_npcs,
            "faction": factions,
            "location": locations,
        }
        quest_runtime = QuestRuntimeKernel(self.e)
        seen_runtime_quests: set[str] = set()
        for index, template in enumerate(authored_rows("quest_templates")):
            path = f"quest_templates[{index}]"
            if not isinstance(template, dict):
                err(path, "must be an object")
                continue
            unknown = set(template) - {"template_id", "bindings", "quest", "nodes", "edges", "visibility"}
            if unknown:
                err(path, f"unsupported fields: {sorted(unknown)}")
            try:
                template_id = QuestRuntimeKernel._id(template.get("template_id"), "template_id")
                quest_spec = dict(template.get("quest") or {})
                quest_id = QuestRuntimeKernel._id(quest_spec.get("id"), "quest_id")
                if quest_id in seen_runtime_quests:
                    err(path + ".quest.id", "duplicate runtime quest id")
                seen_runtime_quests.add(quest_id)
                if quest_id in existing_quest_runtime_ids:
                    err(path + ".quest.id", "generated content is additive and cannot overwrite an existing quest runtime")
                if ("quest", quest_id) in locked or ("quest_template", template_id) in locked:
                    err(path, "canon-locked quest runtime cannot be overwritten")
                if str(template.get("visibility", "private")) not in {"public", "private", "secret"}:
                    err(path + ".visibility", "must be public, private, or secret")
                resolved: dict[str, dict[str, str]] = {}
                bindings = template.get("bindings") or {}
                if not isinstance(bindings, dict) or len(bindings) > 16:
                    err(path + ".bindings", "must be an object with at most 16 entries")
                    bindings = {}
                for role, spec in sorted(bindings.items()):
                    if not isinstance(spec, dict):
                        err(path + f".bindings.{role}", "must be an object")
                        continue
                    allowed = set(spec.get("kinds") or ([spec.get("kind")] if spec.get("kind") else []))
                    allowed = {str(kind).lower() for kind in allowed if kind}
                    if not allowed or not allowed <= set(entities_by_kind):
                        err(path + f".bindings.{role}", "requires supported character, npc, faction, or location kind")
                        continue
                    default = spec.get("default")
                    if default is None and bool(spec.get("required", True)):
                        err(path + f".bindings.{role}.default", "generated required binding needs a deterministic default")
                        continue
                    if default is None:
                        continue
                    if isinstance(default, str) and ":" in default:
                        kind, entity_id = default.split(":", 1)
                    elif isinstance(default, dict):
                        kind = str(default.get("kind", "")); entity_id = str(default.get("id", ""))
                    else:
                        kind = next(iter(allowed)) if len(allowed) == 1 else ""
                        entity_id = str(default)
                    if kind not in allowed or entity_id not in entities_by_kind.get(kind, set()):
                        err(path + f".bindings.{role}.default", f"unknown authoritative binding: {kind}:{entity_id}")
                        continue
                    resolved[str(role)] = {"kind": kind, "id": entity_id, "key": f"{kind}:{entity_id}"}
                bound_quest = quest_runtime._substitute(quest_spec, resolved)
                owner = bound_quest.get("owner_id")
                if owner and str(owner) not in actors:
                    err(path + ".quest.owner_id", f"unknown actor: {owner}")
                quest_runtime._validate_graph_data(
                    quest_runtime._substitute(template.get("nodes") or [], resolved),
                    quest_runtime._substitute(template.get("edges") or [], resolved),
                )
            except (KeyError, TypeError, ValueError) as exc:
                err(path, str(exc))

        agency = AgencyKernel(self.e)
        seen_affordances: set[str] = set()
        for index, row in enumerate(authored_rows("agency_affordances")):
            path = f"agency_affordances[{index}]"
            if not isinstance(row, dict):
                err(path, "must be an object"); continue
            affordance_id = str(row.get("id", "")); operator_id = str(row.get("operator_id", ""))
            if not affordance_id or self.e._clean_id(affordance_id) != affordance_id:
                err(path + ".id", "must be a canonical identifier")
            if affordance_id in seen_affordances:
                err(path + ".id", "duplicate id")
            seen_affordances.add(affordance_id)
            if affordance_id in existing_affordance_ids:
                err(path + ".id", "generated content is additive and cannot overwrite an existing id")
            if ("agency_affordance", affordance_id) in locked:
                err(path, "canon-locked agency affordance cannot be overwritten")
            if operator_id not in operators:
                err(path + ".operator_id", f"unknown mechanism operator: {operator_id}")
            source_kind = str(row.get("source_kind", "global")); source_id = row.get("source_id")
            source_sets = {"location": locations, "faction": factions, "npc": existing_npcs | staged_npcs, "character": existing_characters | staged_characters}
            if source_kind != "global" and str(source_id or "") not in source_sets.get(source_kind, set()):
                err(path + ".source_id", f"unknown {source_kind}: {source_id}")
            if row.get("location_id") and str(row["location_id"]) not in locations:
                err(path + ".location_id", f"unknown location: {row['location_id']}")
            if str(row.get("visibility", "public")) not in {"public", "actor", "private", "undiscovered"}:
                err(path + ".visibility", "invalid affordance visibility")
            actor_kinds = row.get("actor_kinds", ["character", "npc"])
            if not isinstance(actor_kinds, list) or not actor_kinds or not set(actor_kinds) <= {"character", "npc"}:
                err(path + ".actor_kinds", "must contain character and/or npc")
            finite(path + ".base_utility", row.get("base_utility", 0), low=-1000, high=1000)
            try:
                agency._normalize_permission(row.get("permission"))
                agency._normalize_belief_requirements(list(row.get("belief_requirements") or []))
            except (TypeError, ValueError) as exc:
                err(path, str(exc))
            for key, value in (row.get("value_modifiers") or {}).items():
                finite(path + f".value_modifiers.{key}", value, low=-100, high=100)

        seen_goals: set[str] = set()
        for index, row in enumerate(authored_rows("agency_goals")):
            path = f"agency_goals[{index}]"
            if not isinstance(row, dict):
                err(path, "must be an object"); continue
            goal_id = str(row.get("id", "")); actor_kind = str(row.get("actor_kind", "")); actor_id = str(row.get("actor_id", ""))
            if not goal_id or self.e._clean_id(goal_id) != goal_id:
                err(path + ".id", "must be a canonical identifier")
            if goal_id in seen_goals:
                err(path + ".id", "duplicate id")
            seen_goals.add(goal_id)
            if goal_id in existing_goal_ids:
                err(path + ".id", "generated content is additive and cannot overwrite an existing id")
            if ("agency_goal", goal_id) in locked:
                err(path, "canon-locked agency goal cannot be overwritten")
            if actor_id not in entities_by_kind.get(actor_kind, set()):
                err(path + ".actor_id", f"unknown {actor_kind}: {actor_id}")
            if not isinstance(row.get("desired_state"), dict) or not row.get("desired_state"):
                err(path + ".desired_state", "must be a non-empty object")
            finite(path + ".priority", row.get("priority", 0), low=-1000, high=1000)
            if str(row.get("status", "active")) not in {"active", "completed", "failed", "abandoned"}:
                err(path + ".status", "invalid agency goal status")
            if str(row.get("visibility", "private")) not in {"public", "private"}:
                err(path + ".visibility", "invalid agency goal visibility")

        seen_personality: set[tuple[str, str, str]] = set()
        for index, row in enumerate(authored_rows("agency_personality_values")):
            path = f"agency_personality_values[{index}]"
            if not isinstance(row, dict):
                err(path, "must be an object"); continue
            key = (str(row.get("actor_kind", "")), str(row.get("actor_id", "")), str(row.get("value_key", "")))
            if key[1] not in entities_by_kind.get(key[0], set()):
                err(path + ".actor_id", f"unknown {key[0]}: {key[1]}")
            if not key[2] or self.e._clean_id(key[2]) != key[2]:
                err(path + ".value_key", "must be a canonical identifier")
            if key in seen_personality:
                err(path, "duplicate personality value")
            seen_personality.add(key)
            if key in existing_personality_keys:
                err(path, "generated content is additive and cannot overwrite an existing personality value")
            finite(path + ".weight", row.get("weight"), low=-10, high=10)

        seen_control_locations: set[str] = set()
        for index, row in enumerate(authored_rows("politics_controls")):
            path = f"politics_controls[{index}]"
            if not isinstance(row, dict):
                err(path, "must be an object")
                continue
            location_id = str(row.get("location_id", "")); faction_id = str(row.get("controller_faction_id", ""))
            if location_id not in locations: err(path + ".location_id", f"unknown location: {location_id}")
            if faction_id not in factions: err(path + ".controller_faction_id", f"unknown faction: {faction_id}")
            if location_id in seen_control_locations: err(path + ".location_id", "duplicate territorial control")
            seen_control_locations.add(location_id)
            if location_id in existing_control_locations: err(path + ".location_id", "generated content is additive and cannot overwrite existing control")
            finite(path + ".control", row.get("control", 1), low=0, high=1)
            if str(row.get("occupation_state", "controlled")) not in {"controlled", "contested", "occupied"}: err(path + ".occupation_state", "invalid occupation state")

        for section, existing_ids, faction_fields in (
            ("politics_claims", existing_claim_ids, ("claimant_faction_id",)),
            ("politics_grievances", existing_grievance_ids, ("aggrieved_faction_id", "against_faction_id")),
        ):
            seen: set[str] = set()
            for index, row in enumerate(authored_rows(section)):
                path = f"{section}[{index}]"
                if not isinstance(row, dict):
                    err(path, "must be an object")
                    continue
                row_id = str(row.get("id", ""))
                if not row_id or self.e._clean_id(row_id) != row_id: err(path + ".id", "must be a canonical identifier")
                if row_id in seen: err(path + ".id", "duplicate id")
                seen.add(row_id)
                if row_id in existing_ids: err(path + ".id", "generated content is additive and cannot overwrite an existing id")
                for field in faction_fields:
                    if str(row.get(field, "")) not in factions: err(path + f".{field}", f"unknown faction: {row.get(field)}")
                if section == "politics_claims":
                    if str(row.get("target_kind")) not in {"faction", "location", "resource", "treaty"}: err(path + ".target_kind", "invalid claim target kind")
                    target_kind = str(row.get("target_kind")); target_id = str(row.get("target_id", ""))
                    refs = {"faction": factions, "location": locations, "resource": resource_nodes}
                    if target_kind in refs and target_id not in refs[target_kind]: err(path + ".target_id", f"unknown {target_kind}: {target_id}")
                    finite(path + ".strength", row.get("strength"), low=0, high=1)
                else:
                    if row.get("aggrieved_faction_id") == row.get("against_faction_id"): err(path, "grievance factions must differ")
                    finite(path + ".severity", row.get("severity"), low=0, high=1)

        def validate_incident_condition(value: Any, path: str) -> None:
            if value in (None, {}, []): return
            if isinstance(value, list):
                for idx, child in enumerate(value): validate_incident_condition(child, f"{path}[{idx}]")
                return
            if not isinstance(value, dict): err(path, "must be an object or list"); return
            keys = set(value) & {"all", "any", "not", "pressure", "entity_count"}
            if len(keys) != 1 or set(value) != keys: err(path, "must contain exactly one supported incident condition"); return
            kind = next(iter(keys)); body = value[kind]
            if kind in {"all", "any"}:
                if not isinstance(body, list) or not body: err(path + f".{kind}", "must be a non-empty list")
                else:
                    for idx, child in enumerate(body): validate_incident_condition(child, f"{path}.{kind}[{idx}]")
            elif kind == "not": validate_incident_condition(body, path + ".not")
            elif not isinstance(body, dict): err(path + f".{kind}", "must be an object")
            elif kind == "pressure":
                if not body.get("key"): err(path + ".pressure.key", "required")
                if str(body.get("op", "gte")) not in {"eq", "ne", "gt", "gte", "lt", "lte", "exists", "missing"}: err(path + ".pressure.op", "invalid comparison")
                if body.get("scope_type", "location") not in {"location", "world"}: err(path + ".pressure.scope_type", "must be location or world")
                if body.get("op", "gte") not in {"exists", "missing"}: finite(path + ".pressure.value", body.get("value", 0))
            else:
                if str(body.get("kind", "")) not in {"npc", "character", "faction", "location", "market", "route"}: err(path + ".entity_count.kind", "invalid entity kind")

        seen_incidents: set[str] = set()
        for index, row in enumerate(authored_rows("incident_definitions")):
            path = f"incident_definitions[{index}]"
            if not isinstance(row, dict): err(path, "must be an object"); continue
            incident_id = str(row.get("id", ""))
            try: IncidentKernel._id(incident_id, "incident id")
            except ValueError as exc: err(path + ".id", str(exc))
            if incident_id in seen_incidents: err(path + ".id", "duplicate id")
            seen_incidents.add(incident_id)
            if incident_id in existing_incident_ids: err(path + ".id", "generated content is additive and cannot overwrite an existing id")
            if ("incident_definition", incident_id) in locked: err(path, "canon-locked incident definition cannot be overwritten")
            scope_mode = str(row.get("scope_mode", "location"))
            if scope_mode not in {"world", "location"}: err(path + ".scope_mode", "must be world or location")
            elif scope_mode == "location" and not locations: err(path + ".scope_mode", "location-scoped incident requires at least one location")
            if str(row.get("operator_id", "")) not in operators: err(path + ".operator_id", f"unknown mechanism operator: {row.get('operator_id')}")
            if str(row.get("sensitivity", "PUBLIC")).upper() not in {"PUBLIC", "PRIVATE", "SECRET"}: err(path + ".sensitivity", "invalid incident sensitivity")
            validate_incident_condition(row.get("eligibility") or {}, path + ".eligibility")
            weights = row.get("weights") or []
            if not isinstance(weights, list): err(path + ".weights", "must be a list")
            else:
                for weight_index, weight in enumerate(weights):
                    if not isinstance(weight, dict) or not weight.get("pressure"): err(f"{path}.weights[{weight_index}]", "pressure is required")
                    else: finite(f"{path}.weights[{weight_index}].coefficient", weight.get("coefficient", 1), low=0)
            bindings = row.get("bindings") or {}
            if not isinstance(bindings, dict) or len(bindings) > 8: err(path + ".bindings", "must be an object with at most 8 entries")
            else:
                for role, spec in bindings.items():
                    if not isinstance(spec, dict) or str(spec.get("kind", "")) not in {"npc", "character", "faction", "location", "market", "route", "quest"}: err(path + f".bindings.{role}", "invalid incident binding")
            for field_name in ("cooldown_minutes", "suppression_minutes"):
                finite(path + f".{field_name}", row.get(field_name, 0), low=0)

        return {
            "valid": not errors,
            "errors": errors,
            "warnings": warnings,
            "counts": {k: len(authored_rows(k)) if isinstance(authored_rows(k), list) else (1 if k in payload else 0) for k in ("archetypes", "rule_templates", "rules", "reactions", "recipes", "items", "locations", "climates", "location_links", "factions", "npcs", "characters", "resource_nodes", "quests", "faction_relations", *_RUNTIME_AUTHORING_SECTIONS, *_ECONOMY_AUTHORING_SECTIONS, *_POPULATION_AUTHORING_SECTIONS, "town_services", "player_freight_setups", "institution_favor_setups", "organization_office_setups", "setting_rules_setups", "world_bible", "spatial")},
        }

    def _validate_action(self, action: dict[str, Any], path: str, locations: set[str], err) -> None:
        if not action.get("id") and not action.get("action_id"):
            err(path + ".id", "required")
        if float(action.get("cost_hours", 8)) < 0:
            err(path + ".cost_hours", "must be >=0")
        if action.get("location") and str(action["location"]) not in locations:
            err(path + ".location", f"unknown location: {action['location']}")
        satisfies = action.get("satisfies") or {}
        for key, value in satisfies.items():
            if not -100 <= float(value) <= 100:
                err(path + ".satisfies", f"{key} must be -100..100")
        for i, c in enumerate(action.get("considerations") or []):
            if abs(float(c.get("weight", 1))) > 20:
                err(f"{path}.considerations[{i}].weight", "absolute weight must be <=20")

    def _validate_rule(self, r: dict[str, Any], path: str, err, warn) -> None:
        archetype = str(r.get("archetype", "")).lower()
        if archetype not in _ALLOWED_ARCHETYPES:
            err(path + ".archetype", f"must be one of {sorted(_ALLOWED_ARCHETYPES)}")
            return
        if str(r.get("cadence", "day")) not in CADENCE_SECONDS:
            err(path + ".cadence", "must be hour, day, or week")
        target = str(r.get("target", ""))
        params = dict(r.get("params") or {})
        if archetype == "drift":
            if target not in TARGETS:
                err(path + ".target", f"unsupported drift target: {target}")
            k = float(params.get("k", 0.1))
            if not 0 < k <= 0.5:
                err(path + ".params.k", "authoring gate requires 0 < k <= 0.5")
            elif k < 0.005:
                warn(path + ".params.k", "very slow drift; allowed because v3.4+ carries fractional residuals, but verify intent in dry-run")
        elif archetype == "stock":
            if target != "resource_nodes.qty":
                err(path + ".target", "stock target must be resource_nodes.qty")
        elif archetype == "chance":
            p = float(params.get("p", params.get("p_day", 0.02)))
            if not 0 <= p <= 0.2:
                err(path + ".params.p", "generated chance probability must be 0..0.2; higher values require explicit manual configuration")
        elif archetype == "spread":
            for key in ("rate", "p", "probability"):
                if key in params and not 0 <= float(params[key]) <= 1:
                    err(path + f".params.{key}", "must be 0..1")
        elif archetype == "decide":
            top_k = int(params.get("top_k", 3))
            temp = float(params.get("temperature", 0.35))
            if not 1 <= top_k <= 8:
                err(path + ".params.top_k", "must be 1..8")
            if not 0 <= temp <= 5:
                err(path + ".params.temperature", "must be 0..5")

    def _existing_archetypes(self, campaign_id: str) -> list[dict[str, Any]]:
        with self.e._db() as db:
            rows = db.execute("SELECT id,name FROM npc_archetypes WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()
        return [dict(r) for r in rows]

    def dry_run(self, campaign_id: str, batch_id: str, *, days: int = 365, origin=...) -> dict[str, Any]:
        """Explicit origin input, including None, binds the rehearsal to that choice."""
        requested_days = int(days)
        rehearse_origin = origin is not ...
        validation = self.validate(campaign_id, batch_id)
        if not validation["valid"]:
            return {"passed": False, "reason": "static_validation_failed", "validation": validation}
        batch = self.get_batch(campaign_id, batch_id)
        generation = batch["payload"].get("_generation")
        if rehearse_origin and origin is not None:
            if not isinstance(generation, dict) or generation.get("mode") != "bootstrap":
                raise ValueError("Origins require a new campaign")
            from .origins import OriginProfile, install_origin_db

            origin = OriginProfile.model_validate(origin).model_copy(deep=True)
        # Climate-enabled generated worlds create bounded hourly physics/weather
        # checkpoints. One simulated year is enough for the promotion gate and
        # prevents an interactive request from producing a multi-minute scratch DB.
        max_days = 365 if isinstance(generation, dict) else 18250
        days = max(1, min(requested_days, max_days))
        fd, temp_name = tempfile.mkstemp(prefix="world_engine_authoring_", suffix=".sqlite3")
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            src = sqlite3.connect(self.e.db_path)
            dst = sqlite3.connect(temp_path)
            src.backup(dst)
            dst.close(); src.close()
            from .engine import WorldEngine
            scratch = WorldEngine(temp_path)
            ak = AuthoringKernel(scratch)
            runtime_gate: dict[str, Any] | None = None
            origin_gate: dict[str, Any] | None = None
            with scratch._write_db() as db:
                ak._promote_payload_db(db, campaign_id, batch["payload"], allow_locked=True, authoring_batch_id=batch_id)
                if rehearse_origin and origin is not None:
                    db.execute("SAVEPOINT authoring_origin")
                    origin_gate = {"name": "origin_installable", "passed": True}
                    try:
                        rev = scratch._next_revision(db, campaign_id)
                        actor_id = batch["payload"]["characters"][0]["id"]
                        install_origin_db(scratch, db, campaign_id, actor_id, origin, rev)
                    except (KeyError, TypeError, ValueError, sqlite3.IntegrityError):
                        db.execute("ROLLBACK TO authoring_origin")
                        origin_gate["passed"] = False
                    finally:
                        db.execute("RELEASE authoring_origin")
                runtime = dict((batch["payload"].get("_generation") or {}).get("runtime") or {})
                if runtime:
                    quest_kernel = QuestRuntimeKernel(scratch)
                    quest_ids = [
                        str((template.get("quest") or {}).get("id"))
                        for template in runtime.get("quest_templates", [])
                    ]
                    for quest_id in quest_ids:
                        quest_kernel.validate_graph_db(db, campaign_id, quest_id)
                    employment_ids = [
                        str(row.get("id"))
                        for row in runtime.get("employment_jobs", [])
                        if isinstance(row, dict) and row.get("id")
                    ]
                    installed_employment = sum(
                        int(
                            db.execute(
                                "SELECT COUNT(*) FROM npc_jobs WHERE campaign_id=? AND id=?",
                                (campaign_id, job_id),
                            ).fetchone()[0]
                        )
                        for job_id in employment_ids
                    )
                    runtime_gate = {
                        "name": "runtime_records_installed",
                        "passed": all(
                            int(db.execute(f"SELECT COUNT(*) n FROM {table} WHERE campaign_id=?", (campaign_id,)).fetchone()["n"]) > 0
                            for table in (
                                "quest_runtime_instances", "agency_affordances",
                                "agency_goals", "politics_territorial_control",
                                "incident_definitions",
                            )
                        ) and installed_employment == len(employment_ids),
                        "quest_graphs": len(quest_ids),
                        "employment_jobs": installed_employment,
                    }
                    # The long-horizon authoring gate validates population,
                    # environment and economy stability. Runtime content was
                    # structurally exercised above; suppress its daily control
                    # loops in the scratch copy to keep the one-year gate bounded.
                    db.execute("UPDATE politics_config SET enabled=0 WHERE campaign_id=?", (campaign_id,))
                    db.execute("UPDATE incident_definitions SET enabled=0 WHERE campaign_id=?", (campaign_id,))
                    db.execute("DELETE FROM agency_personality_values WHERE campaign_id=?", (campaign_id,))
                    db.execute("UPDATE agency_goals SET status='abandoned' WHERE campaign_id=?", (campaign_id,))
                # Validation needs the causal queue and state transitions, not tens of
                # thousands of ordinary NPC decision log rows. Keep sim_decision in
                # the cascade queue but suppress its scratch-ledger persistence.
                for rr in db.execute("SELECT id,params_json FROM sim_rules WHERE campaign_id=? AND archetype='decide'", (campaign_id,)).fetchall():
                    pp = scratch._loads(rr["params_json"] or "{}")
                    pp["_dry_run_silent"] = True
                    db.execute("UPDATE sim_rules SET params_json=? WHERE campaign_id=? AND id=?", (scratch._dumps(pp), campaign_id, rr["id"]))
            if origin_gate and not origin_gate["passed"]:
                result = {"passed": False, "days": 0, "checks": [origin_gate], "warnings": []}
            else:
                before = ak.world_digest(campaign_id)
                remaining = days
                while remaining:
                    chunk = min(365, remaining)
                    scratch.advance_world(campaign_id, chunk * 1440, reason="authoring dry run", simulate=True)
                    remaining -= chunk
                after = ak.world_digest(campaign_id)
                checks = self._dry_run_checks(before, after, days)
                if runtime_gate is not None:
                    checks.append(runtime_gate)
                if origin_gate is not None:
                    checks.append(origin_gate)
                warnings = self._dry_run_warnings(before, after, days)
                result = {"passed": all(c["passed"] for c in checks), "days": days, "before": before, "after": after, "checks": checks, "warnings": warnings}
        finally:
            try:
                temp_path.unlink(missing_ok=True)
                Path(str(temp_path) + "-wal").unlink(missing_ok=True)
                Path(str(temp_path) + "-shm").unlink(missing_ok=True)
            except Exception:
                pass
        if rehearse_origin:
            result["origin_digest"] = _digest(origin.model_dump(mode="json") if origin is not None else None)
        with self.e._write_db() as db:
            if rehearse_origin:
                current = db.execute(
                    "SELECT status,payload_json FROM authoring_batches WHERE campaign_id=? AND id=?",
                    (campaign_id, batch_id),
                ).fetchone()
                if (current is None or current["status"] == "promoted"
                        or self.e._loads(current["payload_json"]) != batch["payload"]):
                    raise ValueError("authoring batch changed during origin rehearsal")
            db.execute("UPDATE authoring_batches SET status=?,dry_run_json=?,updated_at=? WHERE campaign_id=? AND id=?", ("dry_run_passed" if result["passed"] else "dry_run_failed", self.e._dumps(result), self.e._now(), campaign_id, batch_id))
        return result

    @staticmethod
    def _dry_run_checks(before: dict[str, Any], after: dict[str, Any], days: int) -> list[dict[str, Any]]:
        checks: list[dict[str, Any]] = []
        p0, p1 = int(before["population_alive"]), int(after["population_alive"])
        if p0:
            lo = max(1, int(math.floor(p0 * 0.2)))
            hi = max(p0 + 25, int(math.ceil(p0 * 5.0)))
            checks.append({"name": "population_band", "passed": lo <= p1 <= hi, "before": p0, "after": p1, "allowed": [lo, hi]})
        else:
            checks.append({"name": "population_band", "passed": True, "before": 0, "after": p1, "note": "no initial cohort"})
        checks.append({"name": "cascade_termination", "passed": int(after.get("cascade_capped_events", 0)) == int(before.get("cascade_capped_events", 0)), "capped_events": int(after.get("cascade_capped_events", 0)) - int(before.get("cascade_capped_events", 0))})
        saturation = after.get("saturation", {})
        total_rel = max(1, int(after.get("relationships", 0)))
        sat_rel = int(saturation.get("relationships_at_bound", 0))
        checks.append({"name": "relationship_saturation", "passed": sat_rel / total_rel <= 0.5, "saturated": sat_rel, "total": int(after.get("relationships", 0))})
        event_delta = int(after.get("event_count", 0)) - int(before.get("event_count", 0))
        checks.append({"name": "event_budget", "passed": event_delta <= max(10000, days * 200), "events": event_delta})
        return checks

    @staticmethod
    def _dry_run_warnings(before: dict[str, Any], after: dict[str, Any], days: int) -> list[dict[str, Any]]:
        warnings: list[dict[str, Any]] = []
        if int(before.get("relationships", 0)) > 0:
            b = float(before.get("mean_abs_trust", 0)); a = float(after.get("mean_abs_trust", 0))
            if b > 0 and a < b * 0.25:
                warnings.append({"name": "social_entropy", "message": "mean absolute trust fell by more than 75%; review generative social rules", "before": b, "after": a})
        actions = after.get("action_distribution", {}) or {}
        total = sum(int(v) for v in actions.values())
        if total >= 10 and actions:
            top_action, top_n = max(actions.items(), key=lambda kv: int(kv[1]))
            if int(top_n) / total >= 0.95:
                warnings.append({"name": "action_monoculture", "message": "95%+ of agents ended on one action; verify utility diversity", "action": top_action, "share": round(int(top_n)/total, 3)})
        sat = after.get("saturation", {}) or {}
        need_count = int(sat.get("need_count", 0)); at_bound = int(sat.get("needs_at_bound", 0))
        if need_count and at_bound / need_count > 0.5:
            warnings.append({"name": "need_saturation", "message": "more than half of needs saturated at 0/100", "at_bound": at_bound, "total": need_count})
        depleted = [r["item_id"] for r in after.get("resources", []) if float(r.get("capacity", 0)) > 0 and float(r.get("qty", 0)) <= 0]
        if depleted:
            warnings.append({"name": "resource_depletion", "message": "one or more resource stocks ended at zero", "items": depleted[:20]})
        return warnings

    def promote(
        self, campaign_id: str, batch_id: str, *, origin=None, require_origin_rehearsal: bool = False,
    ) -> dict[str, Any]:
        with self.e._write_db() as db:
            batch = db.execute(
                "SELECT mode,status,payload_json,dry_run_json FROM authoring_batches WHERE campaign_id=? AND id=?",
                (campaign_id, batch_id),
            ).fetchone()
            if batch is None:
                raise KeyError(f"unknown authoring batch: {batch_id}")
            dry_run = self.e._loads(batch["dry_run_json"])
            if batch["status"] != "dry_run_passed" or not dry_run.get("passed"):
                raise ValueError("batch must pass static validation and dry-run before promotion")
            if require_origin_rehearsal and "origin_digest" not in dry_run:
                raise ValueError("promotion requires an origin rehearsal")
            if "origin_digest" in dry_run:
                from .origins import OriginProfile

                if origin is not None:
                    origin = OriginProfile.model_validate(origin).model_copy(deep=True)
                if dry_run["origin_digest"] != _digest(origin.model_dump(mode="json") if origin is not None else None):
                    raise ValueError("origin must match its dry-run receipt")
            payload = self.e._loads(batch["payload_json"])
            generation = payload.get("_generation")
            if isinstance(generation, dict):
                campaign = db.execute("SELECT revision FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
                if int(generation.get("base_revision", -1)) != int(campaign["revision"]):
                    raise ValueError("campaign revision changed after generated content was staged")
                if generation.get("mode") == "bootstrap" and any(self._campaign_material_counts_db(db, campaign_id).values()):
                    raise ValueError("bootstrap generation requires a materially empty campaign")
            self._promote_payload_db(db, campaign_id, payload, allow_locked=False, authoring_batch_id=batch_id)
            rev = self.e._next_revision(db, campaign_id)
            if origin is not None:
                if not isinstance(generation, dict) or generation.get("mode") != "bootstrap":
                    raise ValueError("Origins require a new campaign")
                from .origins import install_origin_db
                install_origin_db(self.e, db, campaign_id, payload["characters"][0]["id"], origin, rev)
            self.e._insert_event(db, campaign_id, rev, "authoring_promoted", f"Authoring batch {batch_id} promoted", payload={"batch_id": batch_id, "mode": batch["mode"]})
            db.execute("UPDATE authoring_batches SET status='promoted',promoted_at=?,updated_at=? WHERE campaign_id=? AND id=?", (self.e._now(), self.e._now(), campaign_id, batch_id))
        return self.get_batch(campaign_id, batch_id)

    def _promote_payload_db(self, db: sqlite3.Connection, campaign_id: str, payload: dict[str, Any], *, allow_locked: bool, authoring_batch_id: str | None = None) -> None:
        embedded_npcs = [npc for npc in payload.get("npcs", []) if "population_cohort_id" in npc]
        if len(embedded_npcs) > 40:
            raise ValueError("at most 40 cohort residents per authoring batch")
        seen_embedded_ids: set[str] = set()
        for npc in embedded_npcs:
            npc_id = self.e._clean_id(npc["id"])
            if npc_id in seen_embedded_ids or db.execute("SELECT 1 FROM npcs WHERE campaign_id=? AND id=?", (campaign_id, npc_id)).fetchone():
                raise ValueError("cohort materialization requires a new unique NPC identity")
            seen_embedded_ids.add(npc_id)
        now = self.e._now()
        def unlocked(kind: str, oid: str) -> None:
            if not allow_locked:
                self._assert_unlocked(db, campaign_id, kind, oid)

        if "world_bible" in payload:
            unlocked("world_bible", "global")
            old = db.execute("SELECT canon_version FROM world_bible WHERE campaign_id=?", (campaign_id,)).fetchone()
            version = int(old["canon_version"] + 1 if old else 1)
            db.execute("""INSERT INTO world_bible(campaign_id,bible_json,canon_version,updated_at) VALUES(?,?,?,?)
                        ON CONFLICT(campaign_id) DO UPDATE SET bible_json=excluded.bible_json,canon_version=excluded.canon_version,updated_at=excluded.updated_at""",
                       (campaign_id, self.e._dumps(payload["world_bible"]), version, now))
            generation = payload.get("_generation")
            title = payload["world_bible"].get("title")
            if (
                isinstance(generation, dict)
                and generation.get("mode") == "bootstrap"
                and isinstance(title, str)
                and title.strip()
            ):
                db.execute(
                    "UPDATE campaigns SET name=? WHERE id=?",
                    (title.strip()[:200], campaign_id),
                )

        for item in payload.get("items", []):
            iid = self.e._clean_id(str(item["id"])); unlocked("item", iid)
            db.execute("""INSERT INTO item_defs(campaign_id,id,name,base_price,effect_dice,tags_json,metadata_json,updated_at) VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,base_price=excluded.base_price,effect_dice=excluded.effect_dice,tags_json=excluded.tags_json,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                       (campaign_id, iid, str(item.get("name", iid))[:200], float(item.get("base_price", 0)), item.get("effect_dice"), self.e._dumps(item.get("tags") or []), self.e._dumps(item.get("metadata") or {}), now))

        for loc in payload.get("locations", []):
            lid = self.e._clean_id(str(loc["id"])); unlocked("location", lid)
            db.execute("""INSERT INTO locations(campaign_id,id,name,region,description,x,y,realm_id,tags_json,state_json,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,region=excluded.region,description=excluded.description,x=excluded.x,y=excluded.y,realm_id=excluded.realm_id,tags_json=excluded.tags_json,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                       (campaign_id, lid, str(loc.get("name", lid))[:200], str(loc.get("region", "unknown"))[:200], str(loc.get("description", ""))[:5000], loc.get("x"), loc.get("y"), loc.get("realm_id"), self.e._dumps(loc.get("tags") or []), self.e._dumps(loc.get("state") or {}), now))

        for climate_row in payload.get("climates", []):
            scope_type = str(climate_row["scope_type"])
            scope_id = str(climate_row["scope_id"])
            unlocked("climate", f"{scope_type}:{scope_id}")
            db.execute(
                """INSERT INTO regional_climate(campaign_id,scope_type,scope_id,climate,season,weather_weights_json,magic_theme,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,scope_type,scope_id) DO UPDATE SET climate=excluded.climate,season=excluded.season,weather_weights_json=excluded.weather_weights_json,magic_theme=excluded.magic_theme,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                (
                    campaign_id,
                    scope_type,
                    scope_id,
                    str(climate_row.get("climate", "temperate")),
                    str(climate_row.get("season", "summer")),
                    self.e._dumps(climate_row.get("weather_weights") or {}),
                    climate_row.get("magic_theme"),
                    self.e._dumps(climate_row.get("state") or {}),
                    now,
                ),
            )

        for operator in payload.get("operators", []):
            normalized = MechanismKernel.validate_operator_document(operator)
            unlocked("mechanism_operator", normalized["id"])
            MechanismKernel(self.e)._save_operator_db(db, campaign_id, normalized)

        for link in payload.get("location_links", []):
            from_id = self.e._clean_id(str(link["from_id"])); to_id = self.e._clean_id(str(link["to_id"]))
            rows = [(from_id, to_id)]
            if bool(link.get("bidirectional", True)):
                rows.append((to_id, from_id))
            for source_id, target_id in rows:
                unlocked("location_link", f"{source_id}->{target_id}")
                db.execute(
                    """INSERT INTO location_links(campaign_id,from_id,to_id,travel_hours,road_quality,metadata_json,updated_at)
                       VALUES(?,?,?,?,?,?,?)
                       ON CONFLICT(campaign_id,from_id,to_id) DO UPDATE SET travel_hours=excluded.travel_hours,road_quality=excluded.road_quality,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                    (campaign_id, source_id, target_id, float(link.get("travel_hours", 0)), str(link.get("road_quality", "road"))[:80], self.e._dumps(link.get("metadata") or {}), now),
                )

        for faction in payload.get("factions", []):
            faction_id = self.e._clean_id(str(faction["id"])); unlocked("faction", faction_id)
            db.execute(
                """INSERT INTO factions(campaign_id,id,name,region,reputation,reserve_score,goals_json,state_json,leader_id,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,region=excluded.region,reputation=excluded.reputation,reserve_score=excluded.reserve_score,goals_json=excluded.goals_json,state_json=excluded.state_json,leader_id=excluded.leader_id,updated_at=excluded.updated_at""",
                (campaign_id, faction_id, str(faction.get("name", faction_id))[:200], str(faction.get("region", "unknown"))[:200], int(faction.get("reputation", 0)), int(faction.get("reserve_score", 0)), self.e._dumps(faction.get("goals") or []), self.e._dumps(faction.get("state") or {}), faction.get("leader_id"), now),
            )

        generated_rules = (
            RulesKernel(self.e)
            if isinstance(payload.get("_generation"), dict)
            else None
        )
        for character in payload.get("characters", []):
            character_id = self.e._clean_id(str(character["id"])); unlocked("character", character_id)
            max_hp = max(1, int(character.get("max_hp", 1)))
            hp = max(0, min(int(character.get("hp", max_hp)), max_hp))
            db.execute(
                """INSERT INTO characters(campaign_id,id,name,level,hp,max_hp,ac,location,abilities_json,proficiency_bonus,conditions_json,resources_json,inventory_json,notes_json,status,died_on,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,level=excluded.level,hp=excluded.hp,max_hp=excluded.max_hp,ac=excluded.ac,location=excluded.location,abilities_json=excluded.abilities_json,proficiency_bonus=excluded.proficiency_bonus,conditions_json=excluded.conditions_json,resources_json=excluded.resources_json,inventory_json=excluded.inventory_json,notes_json=excluded.notes_json,status=excluded.status,died_on=excluded.died_on,updated_at=excluded.updated_at""",
                (campaign_id, character_id, str(character.get("name", character_id))[:200], int(character.get("level", 1)), hp, max_hp, int(character.get("ac", 10)), str(character.get("location", "unknown"))[:200], self.e._dumps(character.get("abilities") or {}), int(character.get("proficiency_bonus", 2)), self.e._dumps(character.get("conditions") or []), self.e._dumps(character.get("resources") or {}), self.e._dumps(character.get("inventory") or []), self.e._dumps(character.get("notes") or {}), str(character.get("status", "alive")), character.get("died_on"), now),
            )
            from .creature_setup import player_start
            if generated_rules is not None and not player_start(payload):
                generated_rules._install_generated_starter_combat_db(
                    db, campaign_id, character_id
                )

        archetypes = {str(a["id"]): a for a in payload.get("archetypes", [])}
        for aid, a in archetypes.items():
            aid = self.e._clean_id(aid); unlocked("archetype", aid)
            db.execute("""INSERT INTO npc_archetypes(campaign_id,id,name,needs_json,actions_json,weights_json,routine_json,visual_json,tags_json,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,needs_json=excluded.needs_json,actions_json=excluded.actions_json,weights_json=excluded.weights_json,routine_json=excluded.routine_json,visual_json=excluded.visual_json,tags_json=excluded.tags_json,updated_at=excluded.updated_at""",
                       (campaign_id, aid, str(a.get("name", aid))[:200], self.e._dumps(a.get("needs") or {}), self.e._dumps(a.get("actions") or []), self.e._dumps(a.get("weights") or {}), self.e._dumps(a.get("routine") or {}), self.e._dumps(a.get("visual") or {}), self.e._dumps(a.get("tags") or []), now))

        templates = {str(t["id"]): t for t in payload.get("rule_templates", [])}
        for tid, t in templates.items():
            tid = self.e._clean_id(tid); unlocked("rule_template", tid)
            db.execute("""INSERT INTO sim_rule_templates(campaign_id,id,archetype,cadence,target,priority,params_json,tags_json,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET archetype=excluded.archetype,cadence=excluded.cadence,target=excluded.target,priority=excluded.priority,params_json=excluded.params_json,tags_json=excluded.tags_json,updated_at=excluded.updated_at""",
                       (campaign_id, tid, t["archetype"], t.get("cadence", "day"), t.get("target", ""), int(t.get("priority", 100)), self.e._dumps(t.get("params") or {}), self.e._dumps(t.get("tags") or []), now))

        for r in payload.get("rules", []):
            rid = self.e._clean_id(str(r["id"])); unlocked("rule", rid)
            merged = dict(templates.get(str(r.get("template_id", "")), {})); merged.update(r)
            db.execute("""INSERT INTO sim_rules(campaign_id,id,archetype,enabled,cadence,target,priority,params_json,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET archetype=excluded.archetype,enabled=excluded.enabled,cadence=excluded.cadence,target=excluded.target,priority=excluded.priority,params_json=excluded.params_json,updated_at=excluded.updated_at""",
                       (campaign_id, rid, merged["archetype"], int(bool(merged.get("enabled", True))), merged.get("cadence", "day"), merged.get("target", ""), int(merged.get("priority", 100)), self.e._dumps(merged.get("params") or {}), now))

        for r in payload.get("reactions", []):
            rid = self.e._clean_id(str(r["id"])); unlocked("reaction", rid)
            db.execute("""INSERT INTO sim_reactions(campaign_id,id,trigger_event_type,priority,selector_json,effects_json,probability,repeat_policy,repeat_limit,enabled,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET trigger_event_type=excluded.trigger_event_type,priority=excluded.priority,selector_json=excluded.selector_json,effects_json=excluded.effects_json,probability=excluded.probability,repeat_policy=excluded.repeat_policy,repeat_limit=excluded.repeat_limit,enabled=excluded.enabled,updated_at=excluded.updated_at""",
                       (campaign_id, rid, str(r["trigger_event_type"])[:80], int(r.get("priority", 100)), self.e._dumps(r.get("selector") or {}), self.e._dumps(r.get("effects") or []), float(r.get("probability", 1)), r.get("repeat_policy", "once_per_cascade"), int(r.get("repeat_limit", 1)), int(bool(r.get("enabled", True))), now))

        for recipe in payload.get("recipes", []):
            rid = self.e._clean_id(str(recipe["id"])); unlocked("recipe", rid)
            db.execute("""INSERT INTO recipes(campaign_id,id,kind,inputs_json,output_item_id,output_qty,skill,dc,hours,station_tag,metadata_json,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET kind=excluded.kind,inputs_json=excluded.inputs_json,output_item_id=excluded.output_item_id,output_qty=excluded.output_qty,skill=excluded.skill,dc=excluded.dc,hours=excluded.hours,station_tag=excluded.station_tag,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                       (campaign_id, rid, recipe["kind"], self.e._dumps(recipe.get("inputs") or {}), recipe.get("output_item_id"), float(recipe.get("output_qty", 1)), recipe.get("skill"), int(recipe.get("dc", 10)), float(recipe.get("hours", 1)), recipe.get("station_tag"), self.e._dumps(recipe.get("metadata") or {}), now))

        # Materialise NPC instances from archetypes. The archetype supplies defaults;
        # the instance may override only explicit thin fields.
        for npc in payload.get("npcs", []):
            nid = self.e._clean_id(str(npc["id"])); unlocked("npc", nid)
            aid = npc.get("archetype_id")
            arow = db.execute("SELECT * FROM npc_archetypes WHERE campaign_id=? AND id=?", (campaign_id, aid)).fetchone() if aid else None
            routine = self.e._loads(arow["routine_json"]) if arow else {}
            visual = self.e._loads(arow["visual_json"]) if arow else {}
            deviations = dict(npc.get("deviations") or {})
            routine.update(deviations.get("routine") or {})
            hp = int(npc.get("hp", deviations.get("hp", 8))); max_hp = int(npc.get("max_hp", deviations.get("max_hp", max(1, hp))))
            hp = max(0, min(hp, max_hp))
            stats = self.e._preserve_npc_internal_stats_db(
                db, campaign_id, nid, npc.get("stats"),
            )
            db.execute("""INSERT INTO npcs(campaign_id,id,name,hp,max_hp,ac,location,faction_id,attitude,stats_json,conditions_json,beliefs_json,goals_json,routine_json,memory_json,importance,status,died_on,archetype_id,materialized,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)
                        ON CONFLICT(campaign_id,id) DO UPDATE SET name=excluded.name,hp=excluded.hp,max_hp=excluded.max_hp,ac=excluded.ac,location=excluded.location,faction_id=excluded.faction_id,attitude=excluded.attitude,stats_json=excluded.stats_json,conditions_json=excluded.conditions_json,beliefs_json=excluded.beliefs_json,goals_json=excluded.goals_json,routine_json=excluded.routine_json,memory_json=excluded.memory_json,importance=excluded.importance,status=excluded.status,archetype_id=excluded.archetype_id,materialized=1,updated_at=excluded.updated_at""",
                       (campaign_id, nid, str(npc["name"])[:200], hp, max_hp, int(npc.get("ac", 10)), str(npc.get("location", "unknown"))[:200], npc.get("faction_id"), int(npc.get("attitude", 0)), self.e._dumps(stats), self.e._dumps(npc.get("conditions") or []), self.e._dumps(npc.get("beliefs") or []), self.e._dumps(npc.get("goals") or []), self.e._dumps(routine), self.e._dumps(npc.get("memory") or []), str(npc.get("importance", "minor")), str(npc.get("status", "alive")), npc.get("died_on"), aid, now))
            if arow:
                needs = self.e._loads(arow["needs_json"] or "{}")
                for need, cfg in needs.items():
                    cfg = dict(cfg or {}); cfg.update((deviations.get("needs") or {}).get(need, {}))
                    db.execute("""INSERT INTO npc_needs(campaign_id,npc_id,need,value,baseline,drift_per_day,curve,updated_at) VALUES(?,?,?,?,?,?,?,?)
                                ON CONFLICT(campaign_id,npc_id,need) DO UPDATE SET value=excluded.value,baseline=excluded.baseline,drift_per_day=excluded.drift_per_day,curve=excluded.curve,updated_at=excluded.updated_at""",
                               (campaign_id, nid, need, float(cfg.get("value", cfg.get("baseline", 50))), float(cfg.get("baseline", 50)), float(cfg.get("drift_per_day", 0)), cfg.get("curve", "quadratic"), now))
                actions = self.e._loads(arow["actions_json"] or "[]")
                for action in actions:
                    action_id = self.e._clean_id(str(action.get("id") or action.get("action_id")))
                    db.execute("""INSERT INTO npc_actions(campaign_id,npc_id,action_id,location,base_utility,considerations_json,effects_json,requirements_json,cost_hours,tags_json,enabled,updated_at)
                                VALUES(?,?,?,?,?,?,?,?,?,?,1,?)
                                ON CONFLICT(campaign_id,npc_id,action_id) DO UPDATE SET location=excluded.location,base_utility=excluded.base_utility,considerations_json=excluded.considerations_json,effects_json=excluded.effects_json,requirements_json=excluded.requirements_json,cost_hours=excluded.cost_hours,tags_json=excluded.tags_json,enabled=1,updated_at=excluded.updated_at""",
                               (campaign_id, nid, action_id, action.get("location"), float(action.get("base_utility", 0)), self.e._dumps(action.get("considerations") or []), self.e._dumps(action.get("effects") or []), self.e._dumps(action.get("requirements") or {}), float(action.get("cost_hours", 8)), self.e._dumps(action.get("tags") or []), now))
                visual.update(deviations.get("visual") or {})
                if visual:
                    db.execute("""INSERT INTO visual_profiles(campaign_id,entity_kind,entity_id,profile_json,updated_at) VALUES(?,'npc',?,?,?)
                                ON CONFLICT(campaign_id,entity_kind,entity_id) DO UPDATE SET profile_json=excluded.profile_json,updated_at=excluded.updated_at""",
                               (campaign_id, nid, self.e._dumps(visual), now))

        service_campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        service_revision = int(service_campaign["revision"]) + 1
        service_world_time = datetime.fromisoformat(str(service_campaign["world_time"]))
        for service in payload.get("town_services", []):
            service_id = self.e._clean_id(str(service["id"]))
            unlocked("service", service_id)
            db.execute(
                """INSERT INTO town_services(
                       campaign_id,id,location_id,kind,name,operator_id,
                       inventory_json,schedule_json,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    service_id,
                    self.e._clean_id(str(service["location_id"])),
                    str(service["kind"])[:80],
                    str(service["name"])[:200],
                    self.e._clean_id(str(service["operator_id"])),
                    self.e._dumps(service.get("inventory") or []),
                    self.e._dumps(service.get("schedule") or {}),
                    self.e._dumps(service.get("state") or {}),
                    now,
                ),
            )
            from .construction import ConstructionKernel

            ConstructionKernel(self.e).ensure_registered_service_interior_db(
                db,
                campaign_id,
                service_id,
                revision=service_revision,
                when=service_world_time,
            )

        # Discovery targets are installed only from a trusted authored batch.
        # The optional digest is copied only when the generated payload already
        # carries one; non-generated batches do not receive invented lineage.
        generated_metadata = payload.get("_generation")
        authoring_digest = (
            str(generated_metadata.get("content_digest"))
            if isinstance(generated_metadata, dict) and generated_metadata.get("content_digest")
            else None
        )
        for target in payload.get("player_discovery_targets", []):
            target_id = self.e._clean_id(str(target["id"]))
            if db.execute(
                "SELECT 1 FROM player_discovery_targets WHERE campaign_id=? AND id=?",
                (campaign_id, target_id),
            ).fetchone():
                raise ValueError(f"discovery target already exists: {target_id}")
            db.execute(
                """INSERT INTO player_discovery_targets(
                       campaign_id,id,location_id,anchor_kind,anchor_id,target_kind,availability,
                       actions_json,public_title,public_summary,readable_text,check_policy_json,
                       linked_fact_id,belief_status,belief_confidence,claim_kind,authoring_batch_id,
                       authoring_digest,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id, target_id, self.e._clean_id(str(target["location_id"])),
                    target.get("anchor_kind"), target.get("anchor_id"), str(target["target_kind"]),
                    str(target["availability"]), self.e._dumps(list(target["actions"])),
                    str(target["public_title"])[:200], str(target["public_summary"])[:500],
                    (str(target["readable_text"])[:4000] if target.get("readable_text") is not None else None),
                    self.e._dumps(dict(target.get("check_policy") or {})), target.get("linked_fact_id"),
                    str(target.get("belief_status", "believes")), float(target.get("belief_confidence", 0.5)),
                    str(target.get("claim_kind", "discovery"))[:80], authoring_batch_id, authoring_digest, now, now,
                ),
            )

        for node in payload.get("resource_nodes", []):
            node_id = self.e._clean_id(str(node["id"])); unlocked("resource_node", node_id)
            db.execute(
                """INSERT INTO resource_nodes(campaign_id,id,location_id,item_id,qty,qty_max,regen_per_day,season_mult_json,metadata_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET location_id=excluded.location_id,item_id=excluded.item_id,qty=excluded.qty,qty_max=excluded.qty_max,regen_per_day=excluded.regen_per_day,season_mult_json=excluded.season_mult_json,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
                (campaign_id, node_id, str(node["location_id"])[:200], str(node["item_id"])[:200], float(node.get("qty", 0)), float(node.get("qty_max", 10)), float(node.get("regen_per_day", 0.5)), self.e._dumps(node.get("season_mult") or {}), self.e._dumps(node.get("metadata") or {}), now),
            )

        runtime_quest_ids = {
            str((template.get("quest") or {}).get("id", ""))
            for template in dict((payload.get("_generation") or {}).get("runtime") or {}).get("quest_templates", [])
            if isinstance(template, dict)
        }
        for quest in payload.get("quests", []):
            quest_id = self.e._clean_id(str(quest["id"])); unlocked("quest", quest_id)
            if quest_id in runtime_quest_ids:
                continue
            db.execute(
                """INSERT INTO quests(campaign_id,id,title,status,owner_id,region,objectives_json,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,id) DO UPDATE SET title=excluded.title,status=excluded.status,owner_id=excluded.owner_id,region=excluded.region,objectives_json=excluded.objectives_json,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                (campaign_id, quest_id, str(quest.get("title", quest_id))[:300], str(quest.get("status", "active")), quest.get("owner_id"), quest.get("region"), self.e._dumps(quest.get("objectives") or []), self.e._dumps(quest.get("state") or {}), now),
            )

        for relation in payload.get("faction_relations", []):
            faction_a, faction_b = sorted((self.e._clean_id(str(relation["faction_a"])), self.e._clean_id(str(relation["faction_b"]))))
            unlocked("faction_relation", f"{faction_a}|{faction_b}")
            db.execute(
                """INSERT INTO faction_relations(campaign_id,faction_a,faction_b,stance,tension,trust,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,faction_a,faction_b) DO UPDATE SET stance=excluded.stance,tension=excluded.tension,trust=excluded.trust,state_json=excluded.state_json,updated_at=excluded.updated_at""",
                (campaign_id, faction_a, faction_b, str(relation.get("stance", "neutral"))[:80], float(relation.get("tension", 0)), float(relation.get("trust", 0)), self.e._dumps(relation.get("state") or {}), now),
            )

        favor_setups = [
            normalize_institution_favor_setup(setup)
            for setup in payload.get("institution_favor_setups", [])
        ]
        for setup in favor_setups:
            if db.execute(
                """SELECT 1 FROM owner_balances WHERE campaign_id=?
                   AND owner_kind='faction' AND owner_id=? AND currency_key=?""",
                (
                    campaign_id,
                    setup["faction_id"],
                    setup["currency_key"],
                ),
            ).fetchone():
                raise ValueError(
                    "institution favor promotion cannot top up an existing faction purse"
                )

        economy_records = {
            section: list(payload.get(section, []))
            for section in _ECONOMY_AUTHORING_SECTIONS
            if payload.get(section)
        }
        if economy_records:
            EconomyKernel(self.e).promote_records_db(db, campaign_id, economy_records)

        if favor_setups:
            organization = OrganizationKernel(self.e)
            campaign_row = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?",
                (campaign_id,),
            ).fetchone()
            favor_revision = int(campaign_row["revision"]) + 1
            favor_world_time = str(campaign_row["world_time"])
            for setup in favor_setups:
                if db.execute(
                    """SELECT 1 FROM organization_profiles
                       WHERE campaign_id=? AND faction_id=?""",
                    (campaign_id, setup["faction_id"]),
                ).fetchone():
                    raise ValueError(
                        "institution favor promotion cannot replace an existing organization"
                    )
                organization._save_profile_db(
                    db,
                    campaign_id,
                    setup["faction_id"],
                    kind="local_institution",
                    visibility="public",
                    state={},
                    revision=favor_revision,
                    world_time=favor_world_time,
                )
                organization._save_role_db(
                    db,
                    campaign_id,
                    setup["faction_id"],
                    setup["role_id"],
                    title="Local Favor Steward",
                    revision=favor_revision,
                    world_time=favor_world_time,
                )
                organization._set_membership_db(
                    db,
                    campaign_id,
                    setup["faction_id"],
                    "npc",
                    setup["operator_npc_id"],
                    eligible_role_ids=[setup["role_id"]],
                    visibility="public",
                    revision=favor_revision,
                    world_time=favor_world_time,
                )
                organization._assign_role_db(
                    db,
                    campaign_id,
                    setup["faction_id"],
                    setup["role_id"],
                    "npc",
                    setup["operator_npc_id"],
                    revision=favor_revision,
                    world_time=favor_world_time,
                )
                organization._save_profile_db(
                    db,
                    campaign_id,
                    setup["faction_id"],
                    kind="local_institution",
                    visibility="public",
                    state={
                        "agency_objectives": [
                            {
                                "id": setup["objective_id"],
                                "role_id": setup["role_id"],
                                "priority": 100.0,
                                "desired_state": {
                                    AgencyKernel._institution_mission_goal_key(
                                        setup["policy_id"]
                                    ): True
                                },
                            }
                        ]
                    },
                    revision=favor_revision,
                    world_time=favor_world_time,
                )
                register_institution_favor_setup_db(
                    self.e,
                    db,
                    campaign_id,
                    setup,
                )

        freight_setups = payload.get("player_freight_setups", [])
        if freight_setups:
            if not isinstance(freight_setups, list):
                raise ValueError("player_freight_setups must be an array")
            from .construction import ConstructionKernel
            from .player_possessions import PlayerPossessionKernel

            possession_kernel = PlayerPossessionKernel(self.e)
            construction_kernel = ConstructionKernel(self.e)
            campaign_row = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?",
                (campaign_id,),
            ).fetchone()
            service_revision = int(campaign_row["revision"]) + 1
            service_world_time = datetime.fromisoformat(str(campaign_row["world_time"]))
            generated_metadata = payload.get("_generation")
            generated_namespace = (
                str(generated_metadata.get("namespace"))
                if isinstance(generated_metadata, dict)
                else ""
            )
            for setup in freight_setups:
                setup_id = self.e._clean_id(str(setup["id"]))
                depot_service_id = self.e._clean_id(str(setup["depot_service_id"]))
                shipping_service_id = self.e._clean_id(str(setup["shipping_service_id"]))
                route_id = self.e._clean_id(str(setup["route_id"]))
                source_location_id = self.e._clean_id(str(setup["source_location_id"]))
                destination_location_id = self.e._clean_id(str(setup["destination_location_id"]))
                operator_id = self.e._clean_id(str(setup["operator_id"]))
                depot_operator_id = self.e._clean_id(str(setup["depot_operator_id"]))
                unlocked("player_freight_setup", setup_id)
                unlocked("service", depot_service_id)
                unlocked("service", shipping_service_id)
                unlocked("economy_route", route_id)
                service_metadata = (
                    {
                        "generated_namespace": generated_namespace,
                        "interaction_seed_version": 1,
                    }
                    if generated_namespace
                    else {}
                )
                depot_state = {
                    **service_metadata,
                    "active": True,
                    "visibility": "public",
                    "provider_npc_id": depot_operator_id,
                    "freight_depot": {
                        "version": "player-freight-depot.v1",
                        "currency_key": str(setup["currency_key"]),
                        "rent_amount": float(setup["rent_amount"]),
                        "rent_minutes": int(setup["rent_minutes"]),
                    },
                    "building": {
                        "kind": "freight_depot",
                        "access": "public",
                        "description": "Public access to a dedicated paid freight warehouse.",
                    },
                }
                db.execute(
                    """INSERT INTO town_services(
                           campaign_id,id,location_id,kind,name,operator_id,
                           inventory_json,schedule_json,state_json,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        campaign_id, depot_service_id, destination_location_id,
                        "freight_depot", str(setup["depot_name"])[:200],
                        depot_operator_id, "[]", "{}", self.e._dumps(depot_state), now,
                    ),
                )
                receipt = construction_kernel.ensure_registered_service_interior_db(
                    db,
                    campaign_id,
                    depot_service_id,
                    revision=service_revision,
                    when=service_world_time,
                )
                if receipt is None:
                    raise ValueError("freight depot did not materialize its registered interior")
                storage_id = self.e._clean_id(str(receipt["location_id"]))
                expected_storage_id = _registered_service_interior_id(
                    campaign_id, depot_service_id
                )
                if storage_id != expected_storage_id:
                    raise ValueError("freight depot interior binding changed during promotion")
                unlocked("player_possession_storage", storage_id)
                possession_kernel.save_storage_db(
                    db,
                    campaign_id,
                    storage_id,
                    location_id=storage_id,
                    kind="warehouse",
                    label=str(setup["storage_label"]),
                    visibility="public",
                    controller_character_id=None,
                    terms={
                        "rent_amount": float(setup["rent_amount"]),
                        "rent_minutes": int(setup["rent_minutes"]),
                        "currency_key": str(setup["currency_key"]),
                    },
                    state={
                        "active": True,
                        "authored_public_rental": True,
                        "freight_setup_id": setup_id,
                        "depot_service_id": depot_service_id,
                    },
                )
                EconomyKernel(self.e).save_route_db(
                    db,
                    campaign_id,
                    route_id,
                    source_location_id,
                    storage_id,
                    travel_hours=float(setup["travel_hours"]),
                    capacity_qty_per_day=float(setup["capacity_qty_per_day"]),
                    risk=float(setup["risk"]),
                    cost_per_qty=float(setup["cost_per_qty"]),
                    carrier_owner_kind="npc",
                    carrier_owner_id=operator_id,
                    active=True,
                    state={
                        **({"generated_namespace": generated_namespace} if generated_namespace else {}),
                        "public_player_freight": True,
                        "freight_setup_id": setup_id,
                    },
                    revision=service_revision,
                    when=service_world_time,
                )
                shipping_state = {
                    **service_metadata,
                    "active": True,
                    "visibility": "public",
                    "provider_npc_id": operator_id,
                    "shipping_offer": {
                        "version": "player-shipping-offer.v1",
                        "route_id": route_id,
                        "destination_storage_id": storage_id,
                        "item_ids": list(setup["item_ids"]),
                        "max_qty": float(setup["max_qty"]),
                        "currency_key": str(setup["currency_key"]),
                    },
                }
                db.execute(
                    """INSERT INTO town_services(
                           campaign_id,id,location_id,kind,name,operator_id,
                           inventory_json,schedule_json,state_json,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        campaign_id, shipping_service_id, source_location_id,
                        "freight", str(setup["shipping_service_name"])[:200],
                        operator_id, "[]", "{}", self.e._dumps(shipping_state), now,
                    ),
                )

        population_records = {
            section: list(payload.get(section, []))
            for section in _POPULATION_AUTHORING_SECTIONS
            if payload.get(section)
        }
        if population_records:
            PopulationKernel(self.e).promote_records_db(db, campaign_id, population_records)

        if embedded_npcs:
            campaign = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            for npc in embedded_npcs:
                PopulationKernel(self.e)._embed_newly_authored_npc_from_cohort_db(
                    db, campaign_id, npc["population_cohort_id"], npc["id"],
                    revision=int(campaign["revision"]) + 1, world_time=str(campaign["world_time"]),
                )

        if "spatial" in payload:
            # The validator and this DB-only promoter are the same closed
            # WESPACE boundary used by dry-run and live promotion. The caller's
            # transaction owns commit/rollback, so a late spatial failure cannot
            # leave legacy locations promoted without their authoritative map.
            validate_spatial_package(payload["spatial"])
            promote_spatial_package_db(db, campaign_id, payload["spatial"])

        self._promote_runtime_records_db(
            db, campaign_id, payload, allow_locked=allow_locked
        )
        # This is the sole document-to-right bridge.  It runs only after
        # spatial maps and runtime territorial control have been installed,
        # while the outer promotion transaction can still roll back all prior
        # rows.  It does not invent a blueprint for any setting.
        construction_rights = payload.get("player_construction_rights", [])
        if construction_rights:
            from .player_construction import PlayerConstructionKernel

            if not isinstance(construction_rights, list):
                raise ValueError("player_construction_rights must be an array")
            current = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if current is None:
                raise KeyError("unknown campaign")
            kernel = PlayerConstructionKernel(self.e)
            for raw_right in construction_rights:
                if not isinstance(raw_right, dict):
                    raise ValueError("player construction right must be an object")
                character_id = str(raw_right.get("character_id") or "")
                kernel.issue_right_db(
                    db,
                    campaign_id,
                    character_id,
                    right_id=str(raw_right.get("id") or ""),
                    sponsor_faction_id=str(raw_right.get("sponsor_faction_id") or ""),
                    location_id=str(raw_right.get("location_id") or ""),
                    blueprint=dict(raw_right.get("blueprint") or {}),
                    construction=dict(raw_right.get("construction") or {}),
                    revision=int(current["revision"]) + 1,
                    expires_world_time=str(raw_right.get("expires_world_time") or ""),
                )
        if (payload.get("_generation") or {}).get("civilization_profile") is not None:
            from .civilization_defaults import install_generated_civilization_db
            current = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            install_generated_civilization_db(
                self.e, db, campaign_id, payload, revision=int(current["revision"]) + 1,
                when=datetime.fromisoformat(current["world_time"]),
            )
            # New-world rights only: retain old saves and low-level authoring
            # semantics. This grants a build opportunity, not a free property.
            from .player_housing import install_generated_housing_db
            from .creature_setup import player_start
            if not player_start(payload):
                install_generated_housing_db(
                    self.e, db, campaign_id, payload,
                    revision=int(current["revision"]) + 1,
                    when=datetime.fromisoformat(current["world_time"]),
                )

        # Install after generated civilization has formed any referenced polity.
        # No goal or appointment is written here: the existing NPC planner
        # considers the authored objective at its next normal scheduling boundary.
        office_setups = payload.get("organization_office_setups", [])
        if not isinstance(office_setups, list) or len(office_setups) > 8:
            raise ValueError("organization_office_setups must contain at most 8 rows")
        if office_setups:
            current = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            for raw_setup in office_setups:
                setup = normalize_organization_office_setup(raw_setup)
                unlocked("faction", setup["faction_id"])
                register_organization_office_setup_db(
                    self.e, db, campaign_id, setup,
                    revision=int(current["revision"]) + 1,
                    world_time=str(current["world_time"]),
                )

        if (payload.get("_generation") or {}).get("item_management_profile") is not None:
            from .item_defaults import install_generated_items_db
            current = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            install_generated_items_db(
                self.e, db, campaign_id, payload, revision=int(current["revision"]) + 1,
                when=datetime.fromisoformat(current["world_time"]),
            )

        if (payload.get("_generation") or {}).get("survival_profile") is not None:
            from .survival_defaults import install_generated_survival_db
            current = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            install_generated_survival_db(
                self.e, db, campaign_id, payload, revision=int(current["revision"]) + 1,
                when=datetime.fromisoformat(current["world_time"]),
            )

        generation = payload.get("_generation")
        if isinstance(generation, dict):
            namespace = str(generation.get("namespace") or "")
            generated_rules = RulesKernel(self.e)
            for npc in sorted(
                (row for row in payload.get("npcs", []) if isinstance(row, dict)),
                key=lambda row: str(row.get("id") or ""),
            ):
                generated_rules._install_generated_npc_combat_db(
                    db, campaign_id, str(npc["id"]), namespace
                )

        if isinstance(generation, dict) and "creature_start" in generation:
            from .creature_setup import install_db as install_creatures
            install_creatures(self.e, db, campaign_id, payload)
        setting_setups = payload.get("setting_rules_setups", [])
        if not isinstance(setting_setups, list) or len(setting_setups) > 1:
            raise ValueError("setting_rules_setups must contain at most one setup")
        if setting_setups:
            current = db.execute(
                "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            for raw_setup in setting_setups:
                setup = normalize_setting_rules_setup(raw_setup)
                for binding in setup["progression_bindings"]:
                    unlocked("character", binding["character_id"])
                for grant in setup["educator_grants"]:
                    unlocked("npc", grant["educator_id"])
                register_setting_rules_setup_db(
                    self.e, db, campaign_id, setup,
                    revision=int(current["revision"]) + 1,
                    world_time=str(current["world_time"]),
                )

    def _promote_runtime_records_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        payload: dict[str, Any],
        *,
        allow_locked: bool,
    ) -> None:
        """Install WEGEN-2.0 runtime records inside the caller's transaction.

        This adapter never opens a connection, commits, or advances revision.
        It reuses each domain kernel's validation/DB primitives and fails closed
        on every late additive collision.
        """

        runtime = dict((payload.get("_generation") or {}).get("runtime") or {})

        def rows(section: str) -> list[dict[str, Any]]:
            return list(runtime.get(section, []))

        def unlocked(kind: str, oid: str) -> None:
            if not allow_locked:
                self._assert_unlocked(db, campaign_id, kind, oid)

        now = self.e._now()
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if not campaign:
            raise KeyError(f"unknown campaign: {campaign_id}")
        target_revision = int(campaign["revision"]) + 1
        when = datetime.fromisoformat(str(campaign["world_time"]))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        runtime_start_event_id = int(
            db.execute(
                "SELECT COALESCE(MAX(id),0) FROM events WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()[0]
        )

        employment = NpcLifeKernel(self.e)
        employment_rows = rows("employment_jobs")
        for row in employment_rows:
            job_id = self.e._clean_id(str(row["id"]))
            unlocked("npc_job", job_id)
            if db.execute(
                "SELECT 1 FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id),
            ).fetchone():
                raise ValueError(f"generated employment job already exists: {job_id}")
            employment._create_job_db(
                db, campaign_id, job_id, str(row["kind"]), str(row["title"]),
                location_id=str(row["location_id"]), priority=row.get("priority", 0),
                capacity=row["capacity"], requirements=dict(row.get("requirements") or {}),
                effects=list(row.get("effects") or []), metadata=dict(row["metadata"]),
                world_time=when.isoformat(),
            )
            employment._save_employment_terms_db(
                db, campaign_id, job_id, dict(row["terms"]),
            )
        if employment_rows:
            employment._ensure_employment_operators_db(db, campaign_id)

        quests = QuestRuntimeKernel(self.e)
        for template in rows("quest_templates"):
            template_id = quests._id(template.get("template_id"), "template_id")
            quest_spec = dict(template.get("quest") or {})
            quest_id = quests._id(quest_spec.get("id"), "quest_id")
            unlocked("quest_template", template_id)
            unlocked("quest", quest_id)
            if db.execute(
                "SELECT 1 FROM quests WHERE campaign_id=? AND id=?", (campaign_id, quest_id)
            ).fetchone() or db.execute(
                "SELECT 1 FROM quest_runtime_instances WHERE campaign_id=? AND quest_id=?",
                (campaign_id, quest_id),
            ).fetchone():
                raise ValueError(f"generated quest runtime already exists: {quest_id}")
            resolved = quests._resolve_template_bindings_db(
                db,
                campaign_id,
                dict(template.get("bindings") or {}),
                {},
            )
            bound_quest = quests._substitute(quest_spec, resolved)
            nodes = quests._substitute(list(template.get("nodes") or []), resolved)
            edges = quests._substitute(list(template.get("edges") or []), resolved)
            quests._validate_graph_data(nodes, edges)
            visibility = str(template.get("visibility", "private")).lower()
            if visibility not in {"public", "private", "secret"}:
                raise ValueError("quest template visibility is invalid")
            db.execute(
                """INSERT INTO quests(
                       campaign_id,id,title,status,owner_id,region,objectives_json,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    quest_id,
                    str(bound_quest.get("title") or quest_id)[:300],
                    str(bound_quest.get("status", "active")),
                    bound_quest.get("owner_id"),
                    bound_quest.get("region"),
                    self.e._dumps(bound_quest.get("objectives") or []),
                    self.e._dumps(bound_quest.get("state") or {}),
                    now,
                ),
            )
            for node in nodes:
                db.execute(
                    """INSERT INTO quest_nodes(
                           campaign_id,quest_id,id,node_type,status,trigger_json,success_json,
                           failure_json,deadline_world_time,state_json,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        campaign_id,
                        quest_id,
                        node["id"],
                        str(node.get("node_type", "objective")),
                        str(node.get("status", "inactive")),
                        self.e._dumps(node.get("trigger") or {}),
                        self.e._dumps(node.get("success") or {}),
                        self.e._dumps(node.get("failure") or {}),
                        node.get("deadline_world_time"),
                        self.e._dumps(node.get("state") or {}),
                        now,
                    ),
                )
            for edge in edges:
                db.execute(
                    """INSERT INTO quest_edges(
                           campaign_id,quest_id,from_node,to_node,condition_json,priority,updated_at)
                       VALUES(?,?,?,?,?,?,?)""",
                    (
                        campaign_id,
                        quest_id,
                        edge["from_node"],
                        edge["to_node"],
                        self.e._dumps(edge.get("condition") or {}),
                        int(edge.get("priority", 100)),
                        now,
                    ),
                )
            db.execute(
                """INSERT INTO quest_runtime_instances(
                       campaign_id,quest_id,template_id,bindings_json,visibility,
                       start_event_id,created_world_time,updated_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    quest_id,
                    template_id,
                    self.e._dumps(resolved),
                    visibility,
                    runtime_start_event_id,
                    when.isoformat(),
                    now,
                ),
            )

        agency = AgencyKernel(self.e)
        for row in rows("agency_affordances"):
            affordance_id = str(row["id"])
            unlocked("agency_affordance", affordance_id)
            if db.execute(
                "SELECT 1 FROM agency_affordances WHERE campaign_id=? AND id=?",
                (campaign_id, affordance_id),
            ).fetchone():
                raise ValueError(f"generated agency affordance already exists: {affordance_id}")
            values = dict(row); values.pop("id"); operator_id = str(values.pop("operator_id"))
            agency._save_affordance_db(
                db, campaign_id, affordance_id, operator_id, **values
            )
        for row in rows("agency_goals"):
            goal_id = str(row["id"])
            unlocked("agency_goal", goal_id)
            if db.execute(
                "SELECT 1 FROM agency_goals WHERE campaign_id=? AND id=?",
                (campaign_id, goal_id),
            ).fetchone():
                raise ValueError(f"generated agency goal already exists: {goal_id}")
            values = dict(row); values.pop("id")
            actor_kind = str(values.pop("actor_kind")); actor_id = str(values.pop("actor_id"))
            desired_state = dict(values.pop("desired_state"))
            agency._save_goal_db(
                db, campaign_id, goal_id, actor_kind, actor_id, desired_state, **values
            )
        for row in rows("agency_personality_values"):
            actor_kind = str(row["actor_kind"]); actor_id = str(row["actor_id"])
            value_key = self.e._clean_id(str(row["value_key"])); weight = float(row["weight"])
            agency._actor_db(db, campaign_id, actor_kind, actor_id)
            key = (actor_kind, actor_id, value_key)
            if db.execute(
                """SELECT 1 FROM agency_personality_values
                   WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND value_key=?""",
                (campaign_id, *key),
            ).fetchone():
                raise ValueError(f"generated agency personality value already exists: {key}")
            if not math.isfinite(weight) or not -10 <= weight <= 10:
                raise ValueError("agency personality weight must be finite and -10..10")
            db.execute(
                """INSERT INTO agency_personality_values(
                       campaign_id,actor_kind,actor_id,value_key,weight,metadata_json,updated_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    actor_kind,
                    actor_id,
                    value_key,
                    weight,
                    self.e._dumps(row.get("metadata") or {}),
                    now,
                ),
            )

        politics = PoliticsKernel(self.e)
        if any(rows(section) for section in ("politics_controls", "politics_claims", "politics_grievances")):
            politics.install_schema_db(db)
            politics.seed_defaults_db(db, campaign_id)
        for row in rows("politics_controls"):
            location_id = str(row["location_id"])
            unlocked("politics_control", location_id)
            if db.execute(
                "SELECT 1 FROM politics_territorial_control WHERE campaign_id=? AND location_id=?",
                (campaign_id, location_id),
            ).fetchone():
                raise ValueError(f"generated territorial control already exists: {location_id}")
            politics.set_control_db(
                db,
                campaign_id,
                location_id,
                str(row["controller_faction_id"]),
                control=row.get("control", 1),
                occupation_state=str(row.get("occupation_state", "controlled")),
                reason=str(row.get("reason", "generated world seed")),
                revision=target_revision,
                when=when,
                metadata=dict(row.get("metadata") or {}),
            )
        for row in rows("politics_claims"):
            claim_id = str(row["id"]); unlocked("politics_claim", claim_id)
            if db.execute("SELECT 1 FROM politics_claims WHERE campaign_id=? AND id=?", (campaign_id, claim_id)).fetchone():
                raise ValueError(f"generated politics claim already exists: {claim_id}")
            values = dict(row); values.pop("id")
            politics.add_claim_db(
                db, campaign_id, claim_id, revision=target_revision, when=when, **values
            )
        for row in rows("politics_grievances"):
            grievance_id = str(row["id"]); unlocked("politics_grievance", grievance_id)
            if db.execute("SELECT 1 FROM politics_grievances WHERE campaign_id=? AND id=?", (campaign_id, grievance_id)).fetchone():
                raise ValueError(f"generated politics grievance already exists: {grievance_id}")
            values = dict(row); values.pop("id")
            politics.add_grievance_db(
                db, campaign_id, grievance_id, revision=target_revision, when=when, **values
            )

        incidents = IncidentKernel(self.e)
        location = db.execute(
            "SELECT id FROM locations WHERE campaign_id=? ORDER BY id LIMIT 1", (campaign_id,)
        ).fetchone()
        for row in rows("incident_definitions"):
            definition_id = incidents._id(row.get("id"), "definition_id")
            unlocked("incident_definition", definition_id)
            if db.execute("SELECT 1 FROM incident_definitions WHERE campaign_id=? AND id=?", (campaign_id, definition_id)).fetchone():
                raise ValueError(f"generated incident definition already exists: {definition_id}")
            operator_id = row.get("operator_id")
            if operator_id and not db.execute(
                "SELECT 1 FROM mechanism_operators WHERE campaign_id=? AND id=? AND enabled=1",
                (campaign_id, operator_id),
            ).fetchone():
                raise KeyError(f"unknown incident operator: {operator_id}")
            scope_mode = str(row.get("scope_mode", "location"))
            if scope_mode not in {"world", "location"}:
                raise ValueError("scope_mode must be world or location")
            sensitivity = str(row.get("sensitivity", "PUBLIC")).upper()
            if sensitivity not in {"PUBLIC", "PRIVATE", "SECRET"}:
                raise ValueError("invalid incident sensitivity")
            eligibility = dict(row.get("eligibility") or {})
            if location:
                incidents._eligible_db(
                    db,
                    campaign_id,
                    eligibility,
                    scope_type="location",
                    scope_id=str(location["id"]),
                )
            weights = list(row.get("weights") or [])
            incidents._weight_db(
                db,
                campaign_id,
                weights,
                scope_type="world" if scope_mode == "world" else "location",
                scope_id="global" if scope_mode == "world" else str(location["id"]),
            )
            cooldown = int(row.get("cooldown_minutes", 10080)); suppression = int(row.get("suppression_minutes", 1440))
            if min(cooldown, suppression) < 0:
                raise ValueError("incident cooldowns must be non-negative")
            db.execute(
                """INSERT INTO incident_definitions(
                       campaign_id,id,category,scope_mode,eligibility_json,weights_json,
                       bindings_json,operator_id,event_type,summary_template,
                       cooldown_minutes,suppression_minutes,sensitivity,enabled,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    definition_id,
                    str(row.get("category", "generated"))[:80],
                    scope_mode,
                    self.e._dumps(eligibility),
                    self.e._dumps(weights),
                    self.e._dumps(row.get("bindings") or {}),
                    operator_id,
                    str(row.get("event_type") or "generated_incident")[:80],
                    str(row.get("summary_template") or "Generated incident at {scope_id}.")[:500],
                    cooldown,
                    suppression,
                    sensitivity,
                    int(bool(row.get("enabled", True))),
                    now,
                ),
            )

    def world_digest(self, campaign_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            campaign = db.execute("SELECT world_time,revision FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            population_alive = db.execute("SELECT COUNT(*) n FROM npcs WHERE campaign_id=? AND status='alive'", (campaign_id,)).fetchone()["n"]
            relationships = db.execute("SELECT COUNT(*) n,AVG(ABS(trust)) mean_abs FROM relationships WHERE campaign_id=?", (campaign_id,)).fetchone()
            factions = db.execute("SELECT COUNT(*) n FROM factions WHERE campaign_id=?", (campaign_id,)).fetchone()["n"]
            locations = db.execute("SELECT COUNT(*) n FROM locations WHERE campaign_id=?", (campaign_id,)).fetchone()["n"]
            events = db.execute("SELECT COUNT(*) n FROM events WHERE campaign_id=?", (campaign_id,)).fetchone()["n"]
            capped = db.execute("SELECT COUNT(*) n FROM events WHERE campaign_id=? AND event_type='sim_cascade_capped'", (campaign_id,)).fetchone()["n"]
            rel_bound = db.execute("SELECT COUNT(*) n FROM relationships WHERE campaign_id=? AND (ABS(trust)=100 OR ABS(fear)=100 OR ABS(respect)=100 OR ABS(affection)=100)", (campaign_id,)).fetchone()["n"]
            need_bound = db.execute("SELECT COUNT(*) n FROM npc_needs WHERE campaign_id=? AND (value<=0.000001 OR value>=99.999999)", (campaign_id,)).fetchone()["n"]
            need_count = db.execute("SELECT COUNT(*) n FROM npc_needs WHERE campaign_id=?", (campaign_id,)).fetchone()["n"]
            gaps = db.execute("SELECT COUNT(*) n FROM content_gaps WHERE campaign_id=? AND status='open'", (campaign_id,)).fetchone()["n"]
            event_types = {r["event_type"]: r["n"] for r in db.execute("SELECT event_type,COUNT(*) n FROM events WHERE campaign_id=? GROUP BY event_type ORDER BY event_type", (campaign_id,))}
            action_distribution = {str(r["last_action"] or "none"): int(r["n"]) for r in db.execute("SELECT last_action,COUNT(*) n FROM sim_agent_state WHERE campaign_id=? GROUP BY last_action ORDER BY n DESC,last_action LIMIT 20", (campaign_id,)).fetchall()}
            need_means = {str(r["need"]): round(float(r["avg_value"] or 0),3) for r in db.execute("SELECT need,AVG(value) avg_value FROM npc_needs WHERE campaign_id=? GROUP BY need ORDER BY need LIMIT 20", (campaign_id,)).fetchall()}
            resource_summary = [{"item_id":r["item_id"],"qty":round(float(r["qty"] or 0),3),"capacity":round(float(r["capacity"] or 0),3)} for r in db.execute("SELECT item_id,SUM(qty) qty,SUM(qty_max) capacity FROM resource_nodes WHERE campaign_id=? GROUP BY item_id ORDER BY item_id LIMIT 20", (campaign_id,)).fetchall()]
            faction_summary = [{"id":r["id"],"reputation":int(r["reputation"]),"reserve_score":int(r["reserve_score"]),"leader_id":r["leader_id"]} for r in db.execute("SELECT id,reputation,reserve_score,leader_id FROM factions WHERE campaign_id=? ORDER BY id LIMIT 20", (campaign_id,)).fetchall()]
        return {
            "world_time": campaign["world_time"] if campaign else None,
            "revision": int(campaign["revision"]) if campaign else 0,
            "population_alive": int(population_alive),
            "relationships": int(relationships["n"]),
            "mean_abs_trust": round(float(relationships["mean_abs"] or 0), 4),
            "factions": int(factions),
            "locations": int(locations),
            "event_count": int(events),
            "event_types": event_types,
            "action_distribution": action_distribution,
            "need_means": need_means,
            "resources": resource_summary,
            "faction_summary": faction_summary,
            "cascade_capped_events": int(capped),
            "open_content_gaps": int(gaps),
            "saturation": {"relationships_at_bound": int(rel_bound), "needs_at_bound": int(need_bound), "need_count": int(need_count)},
        }

    def materialization_brief(self, campaign_id: str, location_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            loc = db.execute("SELECT * FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location_id)).fetchone()
            if not loc:
                raise KeyError(f"unknown location: {location_id}")
            state = self.e._loads(loc["state_json"] or "{}")
            pop = state.get("population", state.get("pop"))
            named = db.execute("SELECT COUNT(*) n FROM npcs WHERE campaign_id=? AND location=? AND status='alive'", (campaign_id, location_id)).fetchone()["n"]
            stocks = [dict(r) for r in db.execute("SELECT item_id,qty,qty_max FROM resource_nodes WHERE campaign_id=? AND location_id=? ORDER BY item_id", (campaign_id, location_id))]
            directors = []
            try:
                from .world_layers import WorldLayerKernel
                directors = WorldLayerKernel(self.e).active_directors_db(db, campaign_id, location_id).get("directors", [])
            except Exception:
                directors = []
            bible = db.execute("SELECT bible_json,canon_version FROM world_bible WHERE campaign_id=?", (campaign_id,)).fetchone()
        return {
            "campaign_id": campaign_id,
            "location": {"id": loc["id"], "name": loc["name"], "region": loc["region"], "realm_id": loc["realm_id"], "description": loc["description"], "state": state},
            "aggregates": {"population": pop, "named_npcs": int(named), "stocks": stocks, "directors": directors},
            "world_bible": self.e._loads(bible["bible_json"]) if bible else {},
            "canon_version": int(bible["canon_version"]) if bible else 0,
            "generation_instruction": "Generate only missing named detail consistent with these aggregates. Do not alter aggregates. Prefer archetype references plus deviations over bespoke behavior rows.",
        }

    def log_gap(self, campaign_id: str, gap_key: str, kind: str, summary: str, *, scope_id: str | None = None, context: dict[str, Any] | None = None) -> dict[str, Any]:
        gap_key = self.e._clean_id(gap_key)
        with self.e._write_db() as db:
            db.execute("""INSERT INTO content_gaps(campaign_id,gap_key,kind,scope_id,summary,context_json,status,created_at,resolved_at)
                        VALUES(?,?,?,?,?,?,'open',?,NULL)
                        ON CONFLICT(campaign_id,gap_key) DO UPDATE SET kind=excluded.kind,scope_id=excluded.scope_id,summary=excluded.summary,context_json=excluded.context_json,status='open',resolved_at=NULL""",
                       (campaign_id, gap_key, kind[:80], scope_id, summary[:1000], self.e._dumps(context or {}), self.e._now()))
        return self.get_gap(campaign_id, gap_key)

    def get_gap(self, campaign_id: str, gap_key: str) -> dict[str, Any]:
        with self.e._db() as db:
            row = db.execute("SELECT * FROM content_gaps WHERE campaign_id=? AND gap_key=?", (campaign_id, gap_key)).fetchone()
        if not row:
            raise KeyError(gap_key)
        d = dict(row); d["context"] = self.e._loads(d.pop("context_json")); return d

    def list_gaps(self, campaign_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self.e._db() as db:
            rows = db.execute("SELECT gap_key FROM content_gaps WHERE campaign_id=? AND status='open' ORDER BY id LIMIT ?", (campaign_id, max(1, min(int(limit), 100)))).fetchall()
        return [self.get_gap(campaign_id, r["gap_key"]) for r in rows]

    def resolve_gap(self, campaign_id: str, gap_key: str, status: str = "resolved") -> dict[str, Any]:
        if status not in {"resolved", "suppressed"}:
            raise ValueError("status must be resolved or suppressed")
        with self.e._write_db() as db:
            db.execute("UPDATE content_gaps SET status=?,resolved_at=? WHERE campaign_id=? AND gap_key=?", (status, self.e._now(), campaign_id, gap_key))
        return self.get_gap(campaign_id, gap_key)
