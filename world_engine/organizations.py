from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .engine import WorldEngine


MAX_OBJECTIVES = 32
MAX_ELIGIBLE_ROLES = 32
MAX_JSON_BYTES = 8_192
MAX_RANK = 1_000_000
MAX_AGENCY_OBJECTIVES = 16
MAX_AGENCY_DESIRED_KEYS = 32
MAX_ORGANIZATION_PROFILES_PER_STEP = 16
MAX_ORGANIZATION_GOALS_PER_PROFILE = 256
MAX_RESOURCE_AMOUNT = 1_000_000_000.0
MAX_RESOURCE_ITEM_QTY = 1_000_000.0
MAX_RESOURCE_LABOR_MINUTES = 1_440.0
MAX_RESOURCE_RECEIPT_KEY_LENGTH = 160
MAX_GOVERNMENT_ROLES_PER_ACTOR = 32

ORGANIZATIONS_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS organization_profiles (
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','inactive')),
    objectives_json TEXT NOT NULL DEFAULT '[]',
    visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('public','private')),
    state_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,faction_id),
    FOREIGN KEY(campaign_id,faction_id) REFERENCES factions(campaign_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS organization_roles (
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    rank INTEGER NOT NULL DEFAULT 0,
    succession_enabled INTEGER NOT NULL DEFAULT 0 CHECK(succession_enabled IN (0,1)),
    holder_kind TEXT CHECK(holder_kind IN ('npc','character')),
    holder_id TEXT,
    state_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,faction_id,id),
    FOREIGN KEY(campaign_id,faction_id) REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE,
    CHECK((holder_kind IS NULL AND holder_id IS NULL) OR (holder_kind IS NOT NULL AND holder_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS organization_memberships (
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('npc','character')),
    actor_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','ended')),
    eligible_role_ids_json TEXT NOT NULL DEFAULT '[]',
    visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('public','private')),
    state_json TEXT NOT NULL DEFAULT '{}',
    joined_world_time TEXT NOT NULL,
    left_world_time TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,faction_id,actor_kind,actor_id),
    FOREIGN KEY(campaign_id,faction_id) REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_organization_roles_holder
    ON organization_roles(campaign_id,holder_kind,holder_id,faction_id,id);
CREATE INDEX IF NOT EXISTS idx_organization_memberships_actor
    ON organization_memberships(campaign_id,actor_kind,actor_id,status,faction_id);

-- Organizations deliberately use the faction's canonical Economy balances and
-- inventories.  These tables only define the organization-specific authority,
-- idempotency, and non-material labor accounting around those ledgers.
CREATE TABLE IF NOT EXISTS organization_resource_policies (
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    currency_key TEXT NOT NULL,
    max_money_contribution REAL NOT NULL CHECK(max_money_contribution > 0),
    max_item_contribution_qty REAL NOT NULL CHECK(max_item_contribution_qty > 0),
    max_labor_minutes REAL NOT NULL CHECK(max_labor_minutes > 0),
    max_money_benefit REAL NOT NULL CHECK(max_money_benefit > 0),
    max_item_benefit_qty REAL NOT NULL CHECK(max_item_benefit_qty > 0),
    set_by_kind TEXT NOT NULL CHECK(set_by_kind IN ('npc','character')),
    set_by_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,faction_id),
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS organization_resource_labor (
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    available_minutes REAL NOT NULL DEFAULT 0 CHECK(available_minutes >= 0),
    contributed_minutes REAL NOT NULL DEFAULT 0 CHECK(contributed_minutes >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,faction_id),
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS organization_resource_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('npc','character')),
    actor_id TEXT NOT NULL,
    receipt_key TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    action TEXT NOT NULL,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(campaign_id,faction_id,actor_kind,actor_id,receipt_key),
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES organization_profiles(campaign_id,faction_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_organization_resource_receipts_recent
    ON organization_resource_receipts(campaign_id,faction_id,id DESC);
"""


class OrganizationKernel:
    """Faction-backed organizations; never a second faction, job, or ledger system."""

    def __init__(self, engine: WorldEngine):
        self.e = engine

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        statement = ""
        for line in ORGANIZATIONS_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise RuntimeError("incomplete organizations schema statement")
        profile_columns = {
            str(row["name"])
            for row in db.execute("PRAGMA table_info(organization_profiles)")
        }
        if "status" not in profile_columns:
            db.execute(
                "ALTER TABLE organization_profiles ADD COLUMN status TEXT "
                "NOT NULL DEFAULT 'active' CHECK(status IN ('active','inactive'))"
            )

    # Bounded/audited organization mutation primitives.
    # compatibility methods above while callers migrate to the *_db forms.
    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{field} must be a text identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a canonical identifier") from exc

    def _json_object(
        self, value: Mapping[str, Any] | None, field: str
    ) -> tuple[dict[str, Any], str]:
        if value is None:
            value = {}
        if not isinstance(value, Mapping):
            raise TypeError(f"{field} must be an object")

        def normalize(item: Any) -> Any:
            if isinstance(item, float):
                if not math.isfinite(item) or abs(item) > 10**12:
                    raise ValueError(f"{field} cannot contain an unbounded number")
                return item
            if isinstance(item, Mapping):
                if len(item) > 128:
                    raise ValueError(f"{field} has too many keys")
                if not all(
                    isinstance(key, str) and key and len(key) <= 160 for key in item
                ):
                    raise ValueError(f"{field} keys must be bounded non-empty text")
                return {key: normalize(child) for key, child in item.items()}
            if isinstance(item, (list, tuple)):
                if len(item) > 256:
                    raise ValueError(f"{field} has too many items")
                return [normalize(child) for child in item]
            if isinstance(item, str):
                if len(item) > 4_000:
                    raise ValueError(f"{field} text is too long")
                return item
            if item is None or isinstance(item, bool):
                return item
            if isinstance(item, int) and abs(item) <= 10**12:
                return item
            raise TypeError(f"{field} contains an unsupported value")

        normalized = normalize(value)
        assert isinstance(normalized, dict)
        encoded = self.e._dumps(normalized)
        if len(encoded.encode("utf-8")) > MAX_JSON_BYTES:
            raise ValueError(f"{field} is too large")
        return normalized, encoded

    def _bounded_ids(self, raw: Any, field: str) -> list[str]:
        if not isinstance(raw, (list, tuple)):
            raise TypeError(f"{field} must be an array")
        if len(raw) > MAX_ELIGIBLE_ROLES:
            raise ValueError(f"{field} has too many items")
        values = [self._id(value, field) for value in raw]
        if len(values) != len(set(values)):
            raise ValueError(f"{field} must be unique")
        return sorted(values)

    def _bounded_objectives(self, raw: Any) -> tuple[list[str], str]:
        if not isinstance(raw, (list, tuple)):
            raise TypeError("objectives must be an array")
        if len(raw) > MAX_OBJECTIVES:
            raise ValueError("objectives has too many items")
        values = []
        for item in raw:
            if not isinstance(item, str) or not item.strip() or len(item) > 300:
                raise ValueError("objectives must contain bounded non-empty text")
            values.append(item.strip())
        encoded = self.e._dumps(values)
        if len(encoded.encode("utf-8")) > MAX_JSON_BYTES:
            raise ValueError("objectives is too large")
        return values, encoded

    def form_faction_organization_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str, *,
        sponsor_faction_id: str,
        name: str, location_id: str, kind: str, member_ids: list[str],
        roles: list[Mapping[str, Any]], leader_role_id: str,
        objectives: list[str], agency_objectives: list[Mapping[str, Any]],
        currency_key: str, contribution_each: float, visibility: str,
        revision: int, world_time: str,
    ) -> dict[str, Any]:
        """Form a faction-backed organization from explicit local NPC members.

        This is not a second polity or ledger system. The caller owns the outer
        transaction and receipt. Membership does not rewrite primary faction or
        grant territory; contributions use Economy's owner_balances ledger.
        """
        if not db.in_transaction:
            raise RuntimeError("organization formation requires an outer transaction")
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        sponsor_faction_id = self._id(sponsor_faction_id, "sponsor_faction_id")
        location_id = self._id(location_id, "location_id")
        leader_role_id = self._id(leader_role_id, "leader_role_id")
        currency_key = self._id(currency_key, "currency_key")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
            raise ValueError("organization faction name must be bounded non-empty text")
        if db.execute(
            "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone():
            raise ValueError("organization faction already exists")
        if not db.execute(
            "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, sponsor_faction_id),
        ).fetchone():
            raise KeyError(f"unknown sponsor faction: {sponsor_faction_id}")
        location = db.execute(
            "SELECT region FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone()
        if not location:
            raise KeyError(f"unknown location: {location_id}")

        members = sorted({self._id(item, "member_id") for item in member_ids})
        if not 2 <= len(members) <= 32:
            raise ValueError("organization formation requires 2-32 distinct NPC members")
        amount = float(contribution_each)
        if not math.isfinite(amount) or amount <= 0 or amount > 1_000_000_000:
            raise ValueError("contribution_each must be finite, positive, and bounded")
        placeholders = ",".join("?" for _ in members)
        rows = db.execute(
            f"""SELECT id,status,hp,location FROM npcs
                WHERE campaign_id=? AND id IN ({placeholders}) ORDER BY id""",
            (campaign_id, *members),
        ).fetchall()
        if [str(row["id"]) for row in rows] != members:
            raise KeyError("organization member references an unknown NPC")
        if any(
            str(row["status"]) != "alive" or int(row["hp"]) <= 0
            or str(row["location"]) != location_id for row in rows
        ):
            raise ValueError("organization members must be living capable local NPCs")

        if not 1 <= len(roles) <= MAX_ELIGIBLE_ROLES:
            raise ValueError("organization formation requires 1-32 roles")
        role_ids: list[str] = []
        normalized_roles: list[dict[str, Any]] = []
        for raw in roles:
            if not isinstance(raw, Mapping):
                raise TypeError("organization roles must be objects")
            if set(raw) - {"id", "title", "rank", "succession_enabled", "state"}:
                raise ValueError("organization role contains unsupported fields")
            role_id = self._id(raw.get("id"), "role_id")
            if role_id in role_ids:
                raise ValueError("organization role ids must be unique")
            role_ids.append(role_id)
            normalized_roles.append({
                "id": role_id, "title": raw.get("title"),
                "rank": raw.get("rank", 0),
                "succession_enabled": raw.get("succession_enabled", False),
                "state": raw.get("state") or {},
            })
        if leader_role_id not in role_ids:
            raise ValueError("leader_role_id must reference a formation role")
        objective_values, objectives_json = self._bounded_objectives(objectives)
        profile_state = {
            "agency_objectives": [dict(item) for item in agency_objectives],
            "civilization_formation": {
                "location_id": location_id,
                "founder_count": len(members),
                "currency_key": currency_key,
                "contribution_each": amount,
                "sponsor_faction_id": sponsor_faction_id,
            },
        }
        _state_value, faction_state_json = self._json_object(
            {
                "organization_formation": {
                    "sponsor_faction_id": sponsor_faction_id,
                    "location_id": location_id,
                }
            },
            "faction state",
        )
        from .economy import EconomyKernel

        economy = EconomyKernel(self.e)
        for member_id in members:
            if economy._balance_db(
                db, campaign_id, "npc", member_id, currency_key
            ) + 1e-9 < amount:
                raise ValueError("organization founder lacks the required contribution")

        leader_id = members[0]
        db.execute(
            """INSERT INTO factions(
                   campaign_id,id,name,region,reputation,reserve_score,goals_json,
                   state_json,leader_id,updated_at)
               VALUES(?,?,?,?,0,0,?,?,?,?)""",
            (
                campaign_id, faction_id, name.strip(), str(location["region"]),
                objectives_json, faction_state_json, leader_id, self.e._now(),
            ),
        )
        # Agency objectives refer to role ids, so establish the profile and its
        # role vocabulary before validating/storing the objective bindings.
        initial_profile_state = dict(profile_state)
        initial_profile_state["agency_objectives"] = []
        self._save_profile_db(
            db, campaign_id, faction_id, kind=kind, objectives=objective_values,
            visibility=visibility, state=initial_profile_state, revision=revision,
            world_time=world_time,
        )
        for role in normalized_roles:
            self._save_role_db(
                db, campaign_id, faction_id, role["id"],
                title=role["title"], rank=role["rank"],
                succession_enabled=role["succession_enabled"],
                state=role["state"], revision=revision, world_time=world_time,
            )
        profile, _changed = self._save_profile_db(
            db, campaign_id, faction_id, kind=kind, objectives=objective_values,
            visibility=visibility, state=profile_state, revision=revision,
            world_time=world_time,
        )
        for member_id in members:
            self._set_membership_db(
                db, campaign_id, faction_id, "npc", member_id,
                eligible_role_ids=role_ids, visibility=visibility,
                state={"founder": True}, revision=revision, world_time=world_time,
            )
            economy._transfer_balance_db(
                db, campaign_id, "npc", member_id, "faction", faction_id,
                currency_key, amount,
            )
        leader_role, _changed = self._assign_role_db(
            db, campaign_id, faction_id, leader_role_id, "npc", leader_id,
            revision=revision, world_time=world_time,
        )
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_formed",
            {
                "location_id": location_id,
                "kind": str(profile["kind"]),
                "founder_count": len(members),
            },
        )
        return {
            "faction_id": faction_id,
            "sponsor_faction_id": sponsor_faction_id,
            "location_id": location_id,
            "profile": profile,
            "member_ids": members,
            "leader_id": leader_id,
            "leader_role": leader_role,
            "currency_key": currency_key,
            "contribution_total": amount * len(members),
        }

    def organization_dissolution_blockers_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        *,
        sponsor_faction_id: str,
        location_id: str,
    ) -> list[str]:
        """Return canonical reasons a civilization-formed organization stays active."""
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        sponsor_faction_id = self._id(sponsor_faction_id, "sponsor_faction_id")
        location_id = self._id(location_id, "location_id")
        profile = self._profile_db(db, campaign_id, faction_id)
        state = self.e._loads(profile["state_json"] or "{}")
        formation = (
            state.get("civilization_formation", {})
            if isinstance(state, Mapping)
            else {}
        )
        if not isinstance(formation, Mapping) or (
            formation.get("sponsor_faction_id"), formation.get("location_id")
        ) != (sponsor_faction_id, location_id):
            raise PermissionError(
                "organization was not formed by this civilization scope"
            )
        if str(profile["status"]) != "active":
            return ["organization_inactive"]

        blockers: list[str] = []
        living = db.execute(
            """SELECT 1 FROM organization_memberships AS m
               JOIN npcs AS n ON n.campaign_id=m.campaign_id AND n.id=m.actor_id
               WHERE m.campaign_id=? AND m.faction_id=? AND m.actor_kind='npc'
                 AND m.status='active' AND n.status='alive'
               UNION ALL
               SELECT 1 FROM organization_memberships AS m
               JOIN characters AS c
                 ON c.campaign_id=m.campaign_id AND c.id=m.actor_id
               WHERE m.campaign_id=? AND m.faction_id=?
                 AND m.actor_kind='character' AND m.status='active'
                 AND c.status='alive'
               LIMIT 1""",
            (campaign_id, faction_id, campaign_id, faction_id),
        ).fetchone()
        if living:
            blockers.append("living_active_member")

        checks = (
            (
                "active_job",
                """SELECT 1 FROM npc_jobs
                   WHERE campaign_id=? AND status IN ('open','active')
                     AND json_valid(metadata_json)
                     AND json_extract(metadata_json,'$.employment_terms.employer_kind')='faction'
                     AND json_extract(metadata_json,'$.employment_terms.employer_id')=?
                   LIMIT 1""",
            ),
            (
                "active_job_reservation",
                """SELECT 1 FROM npc_job_reservations AS r
                   JOIN npc_jobs AS j
                     ON j.campaign_id=r.campaign_id AND j.id=r.job_id
                   WHERE r.campaign_id=? AND r.status='active'
                     AND json_valid(j.metadata_json)
                     AND json_extract(j.metadata_json,'$.employment_terms.employer_kind')='faction'
                     AND json_extract(j.metadata_json,'$.employment_terms.employer_id')=?
                   LIMIT 1""",
            ),
            (
                "active_project",
                """SELECT 1 FROM politics_projects WHERE campaign_id=?
                   AND owner_faction_id=? AND status IN ('planned','active') LIMIT 1""",
            ),
            (
                "reserved_commitment",
                """SELECT 1 FROM politics_commitments WHERE campaign_id=?
                   AND actor_kind='faction' AND actor_id=? AND status='reserved'
                   LIMIT 1""",
            ),
            (
                "pending_obligation",
                """SELECT 1 FROM politics_obligations WHERE campaign_id=?
                   AND debtor_faction_id=? AND status='pending' LIMIT 1""",
            ),
            (
                "territorial_control",
                """SELECT 1 FROM politics_territorial_control WHERE campaign_id=?
                   AND controller_faction_id=? LIMIT 1""",
            ),
            (
                "active_market",
                """SELECT 1 FROM economy_markets WHERE campaign_id=?
                   AND owner_kind='faction' AND owner_id=? AND active=1 LIMIT 1""",
            ),
            (
                "active_producer",
                """SELECT 1 FROM economy_producers WHERE campaign_id=?
                   AND owner_kind='faction' AND owner_id=? AND active=1 LIMIT 1""",
            ),
            (
                "active_extractor",
                """SELECT 1 FROM economy_extractors WHERE campaign_id=?
                   AND owner_kind='faction' AND owner_id=? AND active=1 LIMIT 1""",
            ),
            (
                "active_carrier_route",
                """SELECT 1 FROM economy_routes WHERE campaign_id=?
                   AND carrier_owner_kind='faction' AND carrier_owner_id=?
                   AND active=1 LIMIT 1""",
            ),
            (
                "active_military_force",
                """SELECT 1 FROM politics_forces WHERE campaign_id=?
                   AND faction_id=?
                   AND status IN ('mobilized','deployed','routed') LIMIT 1""",
            ),
            (
                "active_jurisdiction",
                """SELECT 1 FROM politics_jurisdictions WHERE campaign_id=?
                   AND authority_faction_id=? LIMIT 1""",
            ),
        )
        for code, sql in checks:
            if db.execute(sql, (campaign_id, faction_id)).fetchone():
                blockers.append(code)
        if db.execute(
            """SELECT 1 FROM economy_shipments WHERE campaign_id=?
               AND status='in_transit'
               AND ((from_owner_kind='faction' AND from_owner_id=?)
                 OR (to_owner_kind='faction' AND to_owner_id=?)) LIMIT 1""",
            (campaign_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("in_transit_shipment")
        if db.execute(
            """SELECT 1 FROM politics_proposals WHERE campaign_id=?
               AND status='pending'
               AND (proposer_faction_id=? OR recipient_faction_id=?) LIMIT 1""",
            (campaign_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("pending_proposal")
        if db.execute(
            """SELECT 1 FROM politics_raids WHERE campaign_id=?
               AND status='planned'
               AND (attacker_faction_id=? OR target_faction_id=?) LIMIT 1""",
            (campaign_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("planned_raid")
        if db.execute(
            """SELECT 1 FROM politics_wars AS w WHERE w.campaign_id=?
               AND w.status IN ('active','armistice')
               AND (
                 w.attacker_faction_id=? OR w.defender_faction_id=?
                 OR EXISTS (
                   SELECT 1 FROM politics_war_participants AS p
                   WHERE p.campaign_id=w.campaign_id AND p.war_id=w.id
                     AND p.faction_id=? AND p.status='active'
                 )
               ) LIMIT 1""",
            (campaign_id, faction_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("active_war")
        if db.execute(
            """SELECT 1 FROM politics_legal_cases WHERE campaign_id=?
               AND status='open'
               AND (
                 authority_faction_id=?
                 OR (offender_kind='faction' AND offender_id=?)
               ) LIMIT 1""",
            (campaign_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("open_legal_case")
        return blockers

    def dissolve_formed_organization_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        *,
        sponsor_faction_id: str,
        location_id: str,
        revision: int,
        world_time: str,
    ) -> dict[str, Any]:
        """Inactivate an empty formed organization without deleting its identity/assets."""
        if not db.in_transaction:
            raise RuntimeError("organization dissolution requires an outer transaction")
        blockers = self.organization_dissolution_blockers_db(
            db,
            campaign_id,
            faction_id,
            sponsor_faction_id=sponsor_faction_id,
            location_id=location_id,
        )
        if blockers:
            raise ValueError(
                "organization dissolution blocked: " + ",".join(blockers)
            )
        memberships = db.execute(
            """SELECT actor_kind,actor_id FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND status='active'
               ORDER BY actor_kind,actor_id LIMIT 257""",
            (campaign_id, faction_id),
        ).fetchall()
        if len(memberships) > 256:
            raise ValueError("organization membership dissolution bound exceeded")
        for membership in memberships:
            self._end_membership_db(
                db,
                campaign_id,
                faction_id,
                str(membership["actor_kind"]),
                str(membership["actor_id"]),
                revision=revision,
                world_time=world_time,
            )
        roles = db.execute(
            """SELECT id FROM organization_roles WHERE campaign_id=?
               AND faction_id=? AND holder_kind IS NOT NULL ORDER BY id LIMIT 257""",
            (campaign_id, faction_id),
        ).fetchall()
        if len(roles) > 256:
            raise ValueError("organization role dissolution bound exceeded")
        for role in roles:
            self._assign_role_db(
                db,
                campaign_id,
                faction_id,
                str(role["id"]),
                None,
                None,
                revision=revision,
                world_time=world_time,
            )
        self._abandon_owned_goals_db(db, campaign_id, faction_id)
        db.execute(
            """UPDATE organization_profiles SET status='inactive',updated_at=?
               WHERE campaign_id=? AND faction_id=? AND status='active'""",
            (self.e._now(), campaign_id, faction_id),
        )
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_dissolved",
            {"location_id": location_id, "sponsor_faction_id": sponsor_faction_id},
        )
        return {
            "status": "inactive",
            "faction_id": faction_id,
            "sponsor_faction_id": sponsor_faction_id,
            "location_id": location_id,
            "memberships_ended": len(memberships),
            "roles_vacated": len(roles),
        }

    @staticmethod
    def _objective_digest(objective: Mapping[str, Any]) -> str:
        return hashlib.sha256(
            json.dumps(
                dict(objective),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()

    def _agency_objectives_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        state: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        raw = state.get("agency_objectives", [])
        if not isinstance(raw, (list, tuple)):
            raise TypeError("state.agency_objectives must be an array")
        if len(raw) > MAX_AGENCY_OBJECTIVES:
            raise ValueError(
                f"state.agency_objectives may contain at most {MAX_AGENCY_OBJECTIVES} entries"
            )
        role_ids = self._roles_db(db, campaign_id, faction_id)
        seen: set[str] = set()
        result: list[dict[str, Any]] = []
        for index, item in enumerate(raw):
            if not isinstance(item, Mapping):
                raise TypeError(f"state.agency_objectives[{index}] must be an object")
            if set(item) != {"id", "role_id", "desired_state", "priority"}:
                raise ValueError(
                    "agency objectives require exactly id, role_id, desired_state and priority"
                )
            objective_id = self._id(item["id"], f"state.agency_objectives[{index}].id")
            if objective_id in seen:
                raise ValueError("state.agency_objectives ids must be unique")
            seen.add(objective_id)
            role_id = self._id(
                item["role_id"], f"state.agency_objectives[{index}].role_id"
            )
            if role_id not in role_ids:
                raise KeyError(f"agency objective references unknown role: {role_id}")
            desired_raw = item["desired_state"]
            if not isinstance(desired_raw, Mapping):
                raise TypeError("agency objective desired_state must be an object")
            if not 1 <= len(desired_raw) <= MAX_AGENCY_DESIRED_KEYS:
                raise ValueError(
                    f"agency objective desired_state must have 1-{MAX_AGENCY_DESIRED_KEYS} keys"
                )
            desired: dict[str, bool | int | float | str] = {}
            for key, value in desired_raw.items():
                desired_key = self._id(key, "agency objective desired_state key")
                if isinstance(value, bool):
                    normalized_value: bool | int | float | str = value
                elif isinstance(value, int):
                    if abs(value) > 10**12:
                        raise ValueError(
                            "agency objective integer value is outside bounds"
                        )
                    normalized_value = value
                elif isinstance(value, float):
                    if not math.isfinite(value) or abs(value) > 10**12:
                        raise ValueError(
                            "agency objective numeric value must be finite and bounded"
                        )
                    normalized_value = value
                elif isinstance(value, str) and len(value) <= 300:
                    normalized_value = value
                else:
                    raise TypeError(
                        "agency objective desired_state values must be bounded scalars"
                    )
                desired[desired_key] = normalized_value
            priority = item["priority"]
            if isinstance(priority, bool) or not isinstance(priority, (int, float)):
                raise TypeError("agency objective priority must be numeric")
            priority = float(priority)
            if not math.isfinite(priority) or not -1_000 <= priority <= 1_000:
                raise ValueError(
                    "agency objective priority must be between -1000 and 1000"
                )
            result.append(
                {
                    "id": objective_id,
                    "role_id": role_id,
                    "desired_state": desired,
                    "priority": priority,
                }
            )
        return sorted(result, key=lambda row: (-float(row["priority"]), str(row["id"])))

    def _campaign_time_db(self, db: sqlite3.Connection, campaign_id: str) -> str:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return str(row["world_time"])

    def _actor_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        active: bool,
    ) -> None:
        if actor_kind not in {"npc", "character"}:
            raise ValueError("actor_kind must be npc or character")
        table = "npcs" if actor_kind == "npc" else "characters"
        row = db.execute(
            f"SELECT status,hp FROM {table} WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown {actor_kind}: {actor_id}")
        if active and str(row["status"]) != "alive":
            raise ValueError("active organization membership requires a living actor")
        if active and actor_kind == "npc" and int(row["hp"]) <= 0:
            raise ValueError("active NPC organization membership requires positive hp")

    def _audit_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        revision: int,
        world_time: str,
        event_type: str,
        payload: Mapping[str, Any],
    ) -> None:
        self.e._insert_event(
            db,
            campaign_id,
            revision,
            event_type,
            "Private organization state changed.",
            payload={"faction_id": faction_id, "perceivable": False, **dict(payload)},
            world_time_override=world_time,
            sensitivity="PRIVATE",
            scope_type="ENTITY",
            principal_kind="faction",
            principal_id=faction_id,
        )

    def _save_profile_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        *,
        kind: str,
        objectives: Any = (),
        visibility: str = "private",
        state: Mapping[str, Any] | None = None,
        revision: int,
        world_time: str,
    ) -> tuple[dict[str, Any], bool]:
        if not isinstance(kind, str) or not kind.strip() or len(kind.strip()) > 100:
            raise ValueError("kind must be bounded non-empty text")
        _objectives_value, objectives_json = self._bounded_objectives(objectives)
        visibility_value = self._visibility(visibility)
        self._faction_db(db, campaign_id, faction_id)
        state_value, _state_json = self._json_object(state, "state")
        if "agency_objectives" in state_value:
            state_value["agency_objectives"] = self._agency_objectives_db(
                db, campaign_id, faction_id, state_value
            )
        _state_value, state_json = self._json_object(state_value, "state")
        old = db.execute(
            "SELECT * FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
            (campaign_id, faction_id),
        ).fetchone()
        target = (kind.strip(), objectives_json, visibility_value, state_json)
        if (
            old
            and (
                str(old["kind"]),
                str(old["objectives_json"]),
                str(old["visibility"]),
                str(old["state_json"]),
            )
            == target
        ):
            return self._decode_profile(old), False
        db.execute(
            """INSERT INTO organization_profiles(campaign_id,faction_id,kind,objectives_json,visibility,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,?) ON CONFLICT(campaign_id,faction_id) DO UPDATE SET
                   kind=excluded.kind,objectives_json=excluded.objectives_json,visibility=excluded.visibility,state_json=excluded.state_json,updated_at=excluded.updated_at""",
            (campaign_id, faction_id, *target, self.e._now()),
        )
        if old:
            old_state = self.e._loads(old["state_json"] or "{}")
            old_objectives = {
                str(item.get("id")): item
                for item in old_state.get("agency_objectives", [])
                if isinstance(item, Mapping) and item.get("id")
            }
            new_objectives = {
                str(item["id"]): item
                for item in state_value.get("agency_objectives", [])
            }
            for objective_id, old_objective in old_objectives.items():
                new_objective = new_objectives.get(objective_id)
                if new_objective is None or self._objective_digest(
                    old_objective
                ) != self._objective_digest(new_objective):
                    self._abandon_owned_goals_db(
                        db,
                        campaign_id,
                        faction_id,
                        objective_id=objective_id,
                    )
        row = self._profile_db(db, campaign_id, faction_id)
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_profile_saved",
            {"kind": target[0]},
        )
        return self._decode_profile(row), True

    def save_profile(
        self,
        campaign_id: str,
        faction_id: str,
        *,
        kind: str,
        objectives: Any = (),
        visibility: str = "private",
        state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        campaign_id, faction_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(faction_id, "faction_id"),
        )
        with self.e._write_db() as db:
            old = db.execute(
                "SELECT * FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
                (campaign_id, faction_id),
            ).fetchone()
            # Probe in a savepoint so public idempotency never consumes a revision.
            db.execute("SAVEPOINT organization_profile_probe")
            try:
                _data, changed = self._save_profile_db(
                    db,
                    campaign_id,
                    faction_id,
                    kind=kind,
                    objectives=objectives,
                    visibility=visibility,
                    state=state,
                    revision=0,
                    world_time=self._campaign_time_db(db, campaign_id),
                )
            finally:
                db.execute("ROLLBACK TO organization_profile_probe")
                db.execute("RELEASE organization_profile_probe")
            if not changed:
                assert old is not None
                return self._decode_profile(old)
            revision, world_time = (
                self.e._next_revision(db, campaign_id),
                self._campaign_time_db(db, campaign_id),
            )
            return self._save_profile_db(
                db,
                campaign_id,
                faction_id,
                kind=kind,
                objectives=objectives,
                visibility=visibility,
                state=state,
                revision=revision,
                world_time=world_time,
            )[0]

    def _save_role_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        *,
        title: str,
        rank: int = 0,
        succession_enabled: bool = False,
        state: Mapping[str, Any] | None = None,
        revision: int,
        world_time: str,
    ) -> tuple[dict[str, Any], bool]:
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            raise ValueError("title must be bounded non-empty text")
        if not isinstance(rank, int) or isinstance(rank, bool):
            raise TypeError("rank must be an integer")
        if not -MAX_RANK <= rank <= MAX_RANK:
            raise ValueError("rank is outside the supported range")
        _state_value, state_json = self._json_object(state, "state")
        succession = self._bool(succession_enabled, "succession_enabled")
        profile = self._profile_db(db, campaign_id, faction_id)
        if str(profile["status"]) != "active":
            raise ValueError("inactive organization cannot define roles")
        old = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        target = (title.strip(), rank, succession, state_json)
        if (
            old
            and (
                str(old["title"]),
                int(old["rank"]),
                bool(old["succession_enabled"]),
                str(old["state_json"]),
            )
            == target
        ):
            return self._decode_role(old), False
        db.execute(
            """INSERT INTO organization_roles(campaign_id,faction_id,id,title,rank,succession_enabled,holder_kind,holder_id,state_json,updated_at)
                   VALUES(?,?,?,?,?,?,NULL,NULL,?,?) ON CONFLICT(campaign_id,faction_id,id) DO UPDATE SET
                   title=excluded.title,rank=excluded.rank,succession_enabled=excluded.succession_enabled,state_json=excluded.state_json,updated_at=excluded.updated_at""",
            (
                campaign_id,
                faction_id,
                role_id,
                target[0],
                target[1],
                int(target[2]),
                target[3],
                self.e._now(),
            ),
        )
        row = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_role_saved",
            {"role_id": role_id},
        )
        return self._decode_role(row), True

    def save_role(
        self,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        *,
        title: str,
        rank: int = 0,
        succession_enabled: bool = False,
        state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        campaign_id, faction_id, role_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(faction_id, "faction_id"),
            self._id(role_id, "role_id"),
        )
        with self.e._write_db() as db:
            old = db.execute(
                "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
                (campaign_id, faction_id, role_id),
            ).fetchone()
            db.execute("SAVEPOINT organization_role_probe")
            try:
                _data, changed = self._save_role_db(
                    db,
                    campaign_id,
                    faction_id,
                    role_id,
                    title=title,
                    rank=rank,
                    succession_enabled=succession_enabled,
                    state=state,
                    revision=0,
                    world_time=self._campaign_time_db(db, campaign_id),
                )
            finally:
                db.execute("ROLLBACK TO organization_role_probe")
                db.execute("RELEASE organization_role_probe")
            if not changed:
                assert old is not None
                return self._decode_role(old)
            revision, world_time = (
                self.e._next_revision(db, campaign_id),
                self._campaign_time_db(db, campaign_id),
            )
            return self._save_role_db(
                db,
                campaign_id,
                faction_id,
                role_id,
                title=title,
                rank=rank,
                succession_enabled=succession_enabled,
                state=state,
                revision=revision,
                world_time=world_time,
            )[0]

    def _set_membership_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        eligible_role_ids: Any,
        visibility: str = "private",
        state: Mapping[str, Any] | None = None,
        revision: int,
        world_time: str,
    ) -> tuple[dict[str, Any], bool]:
        if actor_kind not in {"npc", "character"}:
            raise ValueError("actor_kind must be npc or character")
        eligible = self._bounded_ids(eligible_role_ids, "eligible_role_ids")
        _state_value, state_json = self._json_object(state, "state")
        visibility_value = self._visibility(visibility)
        profile = self._profile_db(db, campaign_id, faction_id)
        if str(profile["status"]) != "active":
            raise ValueError("inactive organization cannot accept memberships")
        self._actor_db(db, campaign_id, actor_kind, actor_id, active=True)
        if not set(eligible).issubset(self._roles_db(db, campaign_id, faction_id)):
            raise KeyError("eligible_role_ids contains an unknown organization role")
        held = {
            str(row["id"])
            for row in db.execute(
                "SELECT id FROM organization_roles WHERE campaign_id=? AND faction_id=? AND holder_kind=? AND holder_id=?",
                (campaign_id, faction_id, actor_kind, actor_id),
            )
        }
        if not held.issubset(eligible):
            raise ValueError(
                "cannot remove eligibility for a role held by this member; vacate it first"
            )
        eligible_json = self.e._dumps(eligible)
        old = db.execute(
            "SELECT * FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        if (
            old
            and str(old["status"]) == "active"
            and (
                str(old["eligible_role_ids_json"]),
                str(old["visibility"]),
                str(old["state_json"]),
            )
            == (eligible_json, visibility_value, state_json)
        ):
            return self._decode_membership(old), False
        joined = (
            world_time
            if old is None or str(old["status"]) == "ended"
            else str(old["joined_world_time"])
        )
        db.execute(
            """INSERT INTO organization_memberships(campaign_id,faction_id,actor_kind,actor_id,status,eligible_role_ids_json,visibility,state_json,joined_world_time,left_world_time,updated_at)
                   VALUES(?,?,?,?, 'active', ?,?,?,?,NULL,?) ON CONFLICT(campaign_id,faction_id,actor_kind,actor_id) DO UPDATE SET
                   status='active',eligible_role_ids_json=excluded.eligible_role_ids_json,visibility=excluded.visibility,state_json=excluded.state_json,
                   joined_world_time=excluded.joined_world_time,left_world_time=NULL,updated_at=excluded.updated_at""",
            (
                campaign_id,
                faction_id,
                actor_kind,
                actor_id,
                eligible_json,
                visibility_value,
                state_json,
                joined,
                self.e._now(),
            ),
        )
        row = db.execute(
            "SELECT * FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_membership_set",
            {"actor_kind": actor_kind, "actor_id": actor_id},
        )
        return self._decode_membership(row), True

    def set_membership(
        self,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        eligible_role_ids: Any,
        visibility: str = "private",
        state: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        campaign_id, faction_id, actor_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(faction_id, "faction_id"),
            self._id(actor_id, "actor_id"),
        )
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        with self.e._write_db() as db:
            old = db.execute(
                "SELECT * FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
                (campaign_id, faction_id, actor_kind, actor_id),
            ).fetchone()
            db.execute("SAVEPOINT organization_membership_probe")
            try:
                _data, changed = self._set_membership_db(
                    db,
                    campaign_id,
                    faction_id,
                    actor_kind,
                    actor_id,
                    eligible_role_ids=eligible_role_ids,
                    visibility=visibility,
                    state=state,
                    revision=0,
                    world_time=self._campaign_time_db(db, campaign_id),
                )
            finally:
                db.execute("ROLLBACK TO organization_membership_probe")
                db.execute("RELEASE organization_membership_probe")
            if not changed:
                assert old is not None
                return self._decode_membership(old)
            revision, world_time = (
                self.e._next_revision(db, campaign_id),
                self._campaign_time_db(db, campaign_id),
            )
            return self._set_membership_db(
                db,
                campaign_id,
                faction_id,
                actor_kind,
                actor_id,
                eligible_role_ids=eligible_role_ids,
                visibility=visibility,
                state=state,
                revision=revision,
                world_time=world_time,
            )[0]

    def _abandon_owned_goals_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        *,
        role_id: str | None = None,
        holder_kind: str | None = None,
        holder_id: str | None = None,
        objective_id: str | None = None,
    ) -> int:
        rows = db.execute(
            """SELECT id,metadata_json FROM agency_goals
               WHERE campaign_id=? AND source_kind='organization'
                 AND status IN ('active','blocked')
                 AND json_extract(
                   CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                   '$.organization_origin.faction_id'
                 )=?
               ORDER BY id LIMIT ?""",
            (campaign_id, faction_id, MAX_ORGANIZATION_GOALS_PER_PROFILE + 1),
        ).fetchall()
        if len(rows) > MAX_ORGANIZATION_GOALS_PER_PROFILE:
            raise ValueError("organization-owned active goal bound exceeded")
        abandoned = 0
        for row in rows:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            origin = metadata.get("organization_origin")
            if not isinstance(origin, Mapping):
                continue
            if role_id is not None and origin.get("role_id") != role_id:
                continue
            if holder_kind is not None and origin.get("holder_kind") != holder_kind:
                continue
            if holder_id is not None and origin.get("holder_id") != holder_id:
                continue
            if objective_id is not None and origin.get("objective_id") != objective_id:
                continue
            goal_id = str(row["id"])
            db.execute(
                """UPDATE agency_goals SET status='abandoned',updated_at=?
                   WHERE campaign_id=? AND id=? AND status IN ('active','blocked')""",
                (self.e._now(), campaign_id, goal_id),
            )
            db.execute(
                """UPDATE agency_plans SET status='abandoned',updated_at=?
                   WHERE campaign_id=? AND goal_id=? AND status='active'""",
                (self.e._now(), campaign_id, goal_id),
            )
            abandoned += 1
        return abandoned

    def _assign_role_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        holder_kind: str | None,
        holder_id: str | None,
        *,
        revision: int,
        world_time: str,
    ) -> tuple[dict[str, Any], bool]:
        if (holder_kind is None) != (holder_id is None):
            raise ValueError("holder_kind and holder_id must be supplied together")
        role = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        if role is None:
            raise KeyError(f"unknown organization role: {role_id}")
        if holder_kind is None:
            kind, actor = None, None
        else:
            if str(self._profile_db(db, campaign_id, faction_id)["status"]) != "active":
                raise ValueError("inactive organization cannot assign role holders")
            if not isinstance(holder_kind, str):
                raise TypeError("holder_kind must be text")
            kind, actor = holder_kind.lower(), self._id(holder_id, "holder_id")
            self._actor_db(db, campaign_id, kind, actor, active=True)
            membership = db.execute(
                "SELECT eligible_role_ids_json FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=? AND status='active'",
                (campaign_id, faction_id, kind, actor),
            ).fetchone()
            if membership is None:
                raise ValueError(
                    "role holder must be an active member explicitly eligible for that role"
                )
            try:
                eligible = self._bounded_ids(
                    self.e._loads(membership["eligible_role_ids_json"] or "[]"),
                    "eligible_role_ids",
                )
            except (TypeError, ValueError) as exc:
                raise ValueError("stored membership eligibility is invalid") from exc
            if role_id not in eligible:
                raise ValueError(
                    "role holder must be explicitly eligible for that role"
                )
        if (role["holder_kind"], role["holder_id"]) == (kind, actor):
            return self._decode_role(role), False
        if kind is not None:
            role_state = self.e._loads(role["state_json"] or "{}")
            if isinstance(role_state, Mapping) and role_state.get("government") is True:
                held_governments = int(db.execute(
                    """SELECT COUNT(*) FROM organization_roles
                       WHERE campaign_id=? AND holder_kind=? AND holder_id=?
                         AND json_valid(state_json)
                         AND json_extract(state_json,'$.government')=1""",
                    (campaign_id, kind, actor),
                ).fetchone()[0])
                if held_governments >= MAX_GOVERNMENT_ROLES_PER_ACTOR:
                    raise ValueError("actor government office bound exceeded")
        if role["holder_kind"] is not None:
            self._abandon_owned_goals_db(
                db,
                campaign_id,
                faction_id,
                role_id=role_id,
                holder_kind=str(role["holder_kind"]),
                holder_id=str(role["holder_id"]),
            )
        db.execute(
            "UPDATE organization_roles SET holder_kind=?,holder_id=?,updated_at=? WHERE campaign_id=? AND faction_id=? AND id=?",
            (kind, actor, self.e._now(), campaign_id, faction_id, role_id),
        )
        row = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_role_assigned",
            {"role_id": role_id, "holder_kind": kind, "holder_id": actor},
        )
        return self._decode_role(row), True

    def _transfer_government_role_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        recipient_character_id: str,
        *,
        expected_incumbent_id: str,
        revision: int,
        world_time: str,
    ) -> dict[str, Any]:
        """Align one canonical government role and faction leader in-place.

        This transaction-only helper grants no membership, territory, assets,
        orders, or command mode.  The caller must first establish the
        recipient's normal membership and exact role eligibility.
        """
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        role_id = self._id(role_id, "role_id")
        recipient_character_id = self._id(
            recipient_character_id, "recipient_character_id"
        )
        expected_incumbent_id = self._id(
            expected_incumbent_id, "expected_incumbent_id"
        )
        profile = self._profile_db(db, campaign_id, faction_id)
        if str(profile["status"]) != "active" or str(profile["kind"]) != "polity":
            raise ValueError("government transfer requires an active polity")
        try:
            profile_state = self.e._loads(profile["state_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise ValueError("stored polity profile state is invalid") from exc
        polity = (
            profile_state.get("civilization_polity")
            if isinstance(profile_state, Mapping)
            else None
        )
        if (
            not isinstance(polity, Mapping)
            or polity.get("contract") != "WE-CIV-POLITY-1.0"
            or str(polity.get("government_role_id") or "") != role_id
        ):
            raise ValueError("government transfer role is not the polity government role")
        role = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        if role is None:
            raise KeyError(f"unknown organization role: {role_id}")
        try:
            role_state = self.e._loads(role["state_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise ValueError("stored government role state is invalid") from exc
        if (
            not isinstance(role_state, Mapping)
            or role_state.get("government") is not True
            or not bool(role["succession_enabled"])
            or str(role["holder_kind"] or "") != "npc"
            or str(role["holder_id"] or "") != expected_incumbent_id
        ):
            raise ValueError("government role no longer matches the expected incumbent")
        faction = db.execute(
            "SELECT leader_id FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if faction is None or str(faction["leader_id"] or "") != expected_incumbent_id:
            raise ValueError("faction leader no longer matches the expected incumbent")
        if db.execute(
            "SELECT 1 FROM npcs WHERE campaign_id=? AND id=? AND status='alive' AND hp>0",
            (campaign_id, expected_incumbent_id),
        ).fetchone() is None:
            raise ValueError("expected government incumbent is not living and capable")
        if db.execute(
            "SELECT 1 FROM characters WHERE campaign_id=? AND id=? AND status='alive' AND hp>0",
            (campaign_id, recipient_character_id),
        ).fetchone() is None:
            raise ValueError("government recipient is not living and capable")
        membership = db.execute(
            """SELECT eligible_role_ids_json FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind='character'
                 AND actor_id=? AND status='active'""",
            (campaign_id, faction_id, recipient_character_id),
        ).fetchone()
        if membership is None:
            raise ValueError("government recipient must be an active member")
        try:
            eligible = self._bounded_ids(
                self.e._loads(membership["eligible_role_ids_json"] or "[]"),
                "eligible_role_ids",
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("stored government recipient eligibility is invalid") from exc
        if role_id not in eligible:
            raise ValueError("government recipient is not eligible for the offered role")
        assigned, changed = self._assign_role_db(
            db,
            campaign_id,
            faction_id,
            role_id,
            "character",
            recipient_character_id,
            revision=revision,
            world_time=world_time,
        )
        if not changed:
            raise ValueError("government role transfer did not change the incumbent")
        updated = db.execute(
            """UPDATE factions SET leader_id=?,updated_at=?
               WHERE campaign_id=? AND id=? AND leader_id=?""",
            (
                recipient_character_id,
                self.e._now(),
                campaign_id,
                faction_id,
                expected_incumbent_id,
            ),
        )
        if updated.rowcount != 1:
            raise ValueError("faction leader changed during government transfer")
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_government_transferred",
            {
                "role_id": role_id,
                "from_kind": "npc",
                "from_id": expected_incumbent_id,
                "to_kind": "character",
                "to_id": recipient_character_id,
            },
        )
        return {
            "role": assigned,
            "faction": {
                "campaign_id": campaign_id,
                "id": faction_id,
                "leader_id": recipient_character_id,
            },
        }

    def _fill_vacant_government_role_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        recipient_character_id: str,
        *,
        revision: int,
        world_time: str,
    ) -> dict[str, Any]:
        """Fill an explicit polity vacancy after recorded character consent.

        This grants only office authority already established by the caller.
        It never grants assets, territory, forces, orders, or command mode.
        """
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        role_id = self._id(role_id, "role_id")
        recipient_character_id = self._id(
            recipient_character_id, "recipient_character_id"
        )
        profile = self._profile_db(db, campaign_id, faction_id)
        if str(profile["status"]) != "active" or str(profile["kind"]) != "polity":
            raise ValueError("government vacancy requires an active polity")
        state = self.e._loads(profile["state_json"] or "{}")
        polity = state.get("civilization_polity") if isinstance(state, Mapping) else None
        if (
            not isinstance(polity, Mapping)
            or polity.get("contract") != "WE-CIV-POLITY-1.0"
            or str(polity.get("government_role_id") or "") != role_id
        ):
            raise ValueError("vacancy role is not the polity government role")
        role = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        role_state = self.e._loads(role["state_json"] or "{}") if role else {}
        if (
            role is None
            or not isinstance(role_state, Mapping)
            or role_state.get("government") is not True
            or not bool(role["succession_enabled"])
            or role["holder_kind"] is not None
            or role["holder_id"] is not None
        ):
            raise ValueError("government role is not a fillable vacancy")
        faction = db.execute(
            "SELECT leader_id FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if faction is None or faction["leader_id"] is not None:
            raise ValueError("faction leadership is not vacant")
        recipient = db.execute(
            "SELECT status,hp FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, recipient_character_id),
        ).fetchone()
        if (
            recipient is None
            or str(recipient["status"]) != "alive"
            or int(recipient["hp"]) <= 0
        ):
            raise ValueError("government recipient is not living and capable")
        membership = db.execute(
            """SELECT eligible_role_ids_json FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind='character'
                 AND actor_id=? AND status='active'""",
            (campaign_id, faction_id, recipient_character_id),
        ).fetchone()
        eligible = (
            self.e._loads(membership["eligible_role_ids_json"] or "[]")
            if membership else []
        )
        if not isinstance(eligible, list) or role_id not in eligible:
            raise ValueError("government recipient lacks exact role eligibility")
        assigned, changed = self._assign_role_db(
            db, campaign_id, faction_id, role_id, "character",
            recipient_character_id, revision=revision, world_time=world_time,
        )
        if not changed:
            raise ValueError("government vacancy fill did not change the holder")
        updated = db.execute(
            """UPDATE factions SET leader_id=?,updated_at=?
               WHERE campaign_id=? AND id=? AND leader_id IS NULL""",
            (recipient_character_id, self.e._now(), campaign_id, faction_id),
        )
        if updated.rowcount != 1:
            raise ValueError("faction leader changed during vacancy fill")
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_government_vacancy_filled",
            {"role_id": role_id, "holder_kind": "character",
             "holder_id": recipient_character_id},
        )
        return {"role": assigned,
                "faction": {"campaign_id": campaign_id, "id": faction_id,
                            "leader_id": recipient_character_id}}

    def assign_role(
        self,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        holder_kind: str | None,
        holder_id: str | None,
    ) -> dict[str, Any]:
        campaign_id, faction_id, role_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(faction_id, "faction_id"),
            self._id(role_id, "role_id"),
        )
        with self.e._write_db() as db:
            role = db.execute(
                "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?",
                (campaign_id, faction_id, role_id),
            ).fetchone()
            if role is not None and (role["holder_kind"], role["holder_id"]) == (
                holder_kind,
                holder_id,
            ):
                return self._decode_role(role)
            revision, world_time = (
                self.e._next_revision(db, campaign_id),
                self._campaign_time_db(db, campaign_id),
            )
            return self._assign_role_db(
                db,
                campaign_id,
                faction_id,
                role_id,
                holder_kind,
                holder_id,
                revision=revision,
                world_time=world_time,
            )[0]

    def public_profile_snapshot(
        self, campaign_id: str, faction_id: str
    ) -> dict[str, Any] | None:
        profile = self.get_profile(campaign_id, faction_id)
        if profile["visibility"] != "public" or profile["status"] != "active":
            return None
        return {
            "campaign_id": profile["campaign_id"],
            "faction_id": profile["faction_id"],
            "kind": profile["kind"],
        }

    def _end_membership_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        revision: int,
        world_time: str,
    ) -> tuple[dict[str, Any], bool]:
        membership = db.execute(
            "SELECT * FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        if membership is None:
            raise KeyError("unknown organization membership")
        if str(membership["status"]) == "ended":
            return self._decode_membership(membership), False
        held_roles = db.execute(
            """SELECT id FROM organization_roles WHERE campaign_id=? AND faction_id=?
               AND holder_kind=? AND holder_id=? ORDER BY id""",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchall()
        for role in held_roles:
            self._abandon_owned_goals_db(
                db,
                campaign_id,
                faction_id,
                role_id=str(role["id"]),
                holder_kind=actor_kind,
                holder_id=actor_id,
            )
        db.execute(
            "UPDATE organization_memberships SET status='ended',left_world_time=?,updated_at=? WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
            (world_time, self.e._now(), campaign_id, faction_id, actor_kind, actor_id),
        )
        db.execute(
            "UPDATE organization_roles SET holder_kind=NULL,holder_id=NULL,updated_at=? WHERE campaign_id=? AND faction_id=? AND holder_kind=? AND holder_id=?",
            (self.e._now(), campaign_id, faction_id, actor_kind, actor_id),
        )
        row = db.execute(
            "SELECT * FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        self._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_membership_ended",
            {"actor_kind": actor_kind, "actor_id": actor_id},
        )
        return self._decode_membership(row), True

    def end_membership(
        self, campaign_id: str, faction_id: str, actor_kind: str, actor_id: str
    ) -> dict[str, Any]:
        campaign_id, faction_id, actor_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(faction_id, "faction_id"),
            self._id(actor_id, "actor_id"),
        )
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        with self.e._write_db() as db:
            old = db.execute(
                "SELECT * FROM organization_memberships WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?",
                (campaign_id, faction_id, actor_kind, actor_id),
            ).fetchone()
            if old is None:
                raise KeyError("unknown organization membership")
            if str(old["status"]) == "ended":
                return self._decode_membership(old)
            revision, world_time = (
                self.e._next_revision(db, campaign_id),
                self._campaign_time_db(db, campaign_id),
            )
            return self._end_membership_db(
                db,
                campaign_id,
                faction_id,
                actor_kind,
                actor_id,
                revision=revision,
                world_time=world_time,
            )[0]

    def validate_faction_employment_terms_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        terms: Mapping[str, Any],
    ) -> None:
        """Verify an existing NPC-life job uses the linked faction employer."""
        if not isinstance(terms, Mapping):
            raise TypeError("terms must be an object")
        faction_id = self._id(faction_id, "faction_id")
        self._profile_db(db, campaign_id, faction_id)
        if (
            str(terms.get("employer_kind")) != "faction"
            or terms.get("employer_id") != faction_id
        ):
            raise ValueError(
                "organization jobs must use the linked faction as the canonical employer"
            )

    # Organization resources -------------------------------------------------
    # The backing faction is the organization resource owner.  Do not add an
    # organization-specific money or item ledger: Economy's owner balances and
    # inventories are already authoritative and enforce their own constraints.

    @staticmethod
    def _resource_amount(value: Any, field: str, maximum: float) -> float:
        if isinstance(value, bool):
            raise TypeError(f"{field} must be finite numeric data")
        try:
            amount = float(value)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"{field} must be finite numeric data") from exc
        if not math.isfinite(amount) or not 0 < amount <= maximum:
            raise ValueError(f"{field} must be greater than zero and bounded")
        return amount

    def _receipt_key(self, value: Any) -> str:
        if not isinstance(value, str):
            raise TypeError("idempotency_key must be text")
        key = value.strip()
        if not key or len(key) > MAX_RESOURCE_RECEIPT_KEY_LENGTH:
            raise ValueError("idempotency_key must be bounded non-empty text")
        if any(ord(char) < 33 or ord(char) > 126 for char in key):
            raise ValueError("idempotency_key must be printable ASCII text")
        return key

    def _require_active_organization_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> sqlite3.Row:
        profile = self._profile_db(db, campaign_id, faction_id)
        if str(profile["status"]) != "active":
            raise ValueError("organization is inactive")
        return profile

    def _require_active_member_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> sqlite3.Row:
        if actor_kind not in {"npc", "character"}:
            raise ValueError("actor_kind must be npc or character")
        self._require_active_organization_db(db, campaign_id, faction_id)
        self._actor_db(db, campaign_id, actor_kind, actor_id, active=True)
        membership = db.execute(
            """SELECT * FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?
                 AND status='active'""",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        if membership is None:
            raise PermissionError("actor is not an active organization member")
        return membership

    def _require_resource_leader_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> None:
        """Require active membership and the organization's canonical leader."""
        self._require_active_member_db(
            db, campaign_id, faction_id, actor_kind, actor_id
        )
        if not self._is_resource_leader_db(db, campaign_id, faction_id, actor_kind, actor_id):
            raise PermissionError("organization resource policy requires a leader role")

    def _is_resource_leader_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str,
    ) -> bool:
        """One leadership definition for public discovery and resource execution.

        Player-founded associations transfer the designated founder seat with
        step_down. Appointing a higher-ranked officer is not an implicit coup.
        Other organization types retain highest-occupied-rank leadership,
        including co-leaders and vacant higher seats.
        """
        profile = db.execute(
            "SELECT kind,state_json FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if profile is not None and profile["kind"] == "informal_association":
            state = self.e._loads(profile["state_json"] or "{}")
            scope = state.get("player_founded_association") if isinstance(state, Mapping) else None
            if isinstance(scope, Mapping) and scope.get("version") == 1:
                return db.execute(
                    """SELECT 1 FROM organization_roles
                       WHERE campaign_id=? AND faction_id=? AND id='founder'
                         AND holder_kind=? AND holder_id=?""",
                    (campaign_id, faction_id, actor_kind, actor_id),
                ).fetchone() is not None
        row = db.execute(
            """SELECT rank FROM organization_roles
               WHERE campaign_id=? AND faction_id=? AND holder_kind=? AND holder_id=?
               ORDER BY rank DESC,id ASC LIMIT 1""",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        if row is None:
            return False
        highest = db.execute(
            """SELECT MAX(rank) AS rank FROM organization_roles
               WHERE campaign_id=? AND faction_id=? AND holder_kind IS NOT NULL""",
            (campaign_id, faction_id),
        ).fetchone()
        return highest is not None and int(row["rank"]) == int(highest["rank"])

    def _resource_policy_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> sqlite3.Row:
        policy = db.execute(
            "SELECT * FROM organization_resource_policies WHERE campaign_id=? AND faction_id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if policy is None:
            raise ValueError("organization resource policy is not configured")
        return policy

    def _decode_resource_policy(self, row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def _set_resource_policy_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        currency_key: str,
        max_money_contribution: Any,
        max_item_contribution_qty: Any,
        max_labor_minutes: Any,
        max_money_benefit: Any,
        max_item_benefit_qty: Any,
        revision: int,
        world_time: str,
    ) -> tuple[dict[str, Any], bool]:
        currency_key = self._id(currency_key, "currency_key")
        money_contribution = self._resource_amount(
            max_money_contribution, "max_money_contribution", MAX_RESOURCE_AMOUNT
        )
        item_contribution = self._resource_amount(
            max_item_contribution_qty,
            "max_item_contribution_qty",
            MAX_RESOURCE_ITEM_QTY,
        )
        labor_limit = self._resource_amount(
            max_labor_minutes, "max_labor_minutes", MAX_RESOURCE_LABOR_MINUTES
        )
        money_benefit = self._resource_amount(
            max_money_benefit, "max_money_benefit", MAX_RESOURCE_AMOUNT
        )
        item_benefit = self._resource_amount(
            max_item_benefit_qty,
            "max_item_benefit_qty",
            MAX_RESOURCE_ITEM_QTY,
        )
        self._require_resource_leader_db(
            db, campaign_id, faction_id, actor_kind, actor_id
        )
        target = (
            currency_key,
            money_contribution,
            item_contribution,
            labor_limit,
            money_benefit,
            item_benefit,
            actor_kind,
            actor_id,
        )
        old = db.execute(
            "SELECT * FROM organization_resource_policies WHERE campaign_id=? AND faction_id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if old and tuple(old[column] for column in (
            "currency_key", "max_money_contribution", "max_item_contribution_qty",
            "max_labor_minutes", "max_money_benefit", "max_item_benefit_qty",
            "set_by_kind", "set_by_id",
        )) == target:
            return self._decode_resource_policy(old), False
        db.execute(
            """INSERT INTO organization_resource_policies(
                   campaign_id,faction_id,currency_key,max_money_contribution,
                   max_item_contribution_qty,max_labor_minutes,max_money_benefit,
                   max_item_benefit_qty,set_by_kind,set_by_id,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,faction_id) DO UPDATE SET
                   currency_key=excluded.currency_key,
                   max_money_contribution=excluded.max_money_contribution,
                   max_item_contribution_qty=excluded.max_item_contribution_qty,
                   max_labor_minutes=excluded.max_labor_minutes,
                   max_money_benefit=excluded.max_money_benefit,
                   max_item_benefit_qty=excluded.max_item_benefit_qty,
                   set_by_kind=excluded.set_by_kind,set_by_id=excluded.set_by_id,
                   updated_at=excluded.updated_at""",
            (campaign_id, faction_id, *target, self.e._now()),
        )
        row = self._resource_policy_db(db, campaign_id, faction_id)
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_resource_policy_saved",
            {"currency_key": currency_key},
        )
        return self._decode_resource_policy(row), True

    def set_resource_policy(
        self,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
        *,
        currency_key: str = "gp",
        max_money_contribution: Any = 1_000.0,
        max_item_contribution_qty: Any = 100.0,
        max_labor_minutes: Any = 480.0,
        max_money_benefit: Any = 1_000.0,
        max_item_benefit_qty: Any = 100.0,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        actor_id = self._id(actor_id, "actor_id")
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        with self.e._write_db() as db:
            db.execute("SAVEPOINT organization_resource_policy_probe")
            try:
                policy, changed = self._set_resource_policy_db(
                    db, campaign_id, faction_id, actor_kind, actor_id,
                    currency_key=currency_key,
                    max_money_contribution=max_money_contribution,
                    max_item_contribution_qty=max_item_contribution_qty,
                    max_labor_minutes=max_labor_minutes,
                    max_money_benefit=max_money_benefit,
                    max_item_benefit_qty=max_item_benefit_qty,
                    revision=0, world_time=self._campaign_time_db(db, campaign_id),
                )
            finally:
                db.execute("ROLLBACK TO organization_resource_policy_probe")
                db.execute("RELEASE organization_resource_policy_probe")
            if not changed:
                return policy
            revision = self.e._next_revision(db, campaign_id)
            return self._set_resource_policy_db(
                db, campaign_id, faction_id, actor_kind, actor_id,
                currency_key=currency_key,
                max_money_contribution=max_money_contribution,
                max_item_contribution_qty=max_item_contribution_qty,
                max_labor_minutes=max_labor_minutes,
                max_money_benefit=max_money_benefit,
                max_item_benefit_qty=max_item_benefit_qty,
                revision=revision, world_time=self._campaign_time_db(db, campaign_id),
            )[0]

    def _resource_fingerprint(self, action: str, payload: Mapping[str, Any]) -> str:
        return hashlib.sha256(
            self.e._dumps({"action": action, **dict(payload)}).encode("utf-8")
        ).hexdigest()

    def _replay_resource_receipt_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str, receipt_key: str, fingerprint: str,
    ) -> dict[str, Any] | None:
        old = db.execute(
            """SELECT request_fingerprint,result_json FROM organization_resource_receipts
               WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?
                 AND receipt_key=?""",
            (campaign_id, faction_id, actor_kind, actor_id, receipt_key),
        ).fetchone()
        if old is None:
            return None
        if str(old["request_fingerprint"]) != fingerprint:
            raise ValueError("ORGANIZATION_RESOURCE_IDEMPOTENCY_CONFLICT")
        result = self.e._loads(old["result_json"])
        if not isinstance(result, dict):
            raise TypeError("organization resource receipt is invalid")
        return result

    def _store_resource_receipt_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str, receipt_key: str, fingerprint: str,
        action: str, result: Mapping[str, Any], revision: int, world_time: str,
    ) -> None:
        _result_value, result_json = self._json_object(result, "resource receipt")
        db.execute(
            """INSERT INTO organization_resource_receipts(
                   campaign_id,faction_id,actor_kind,actor_id,receipt_key,
                   request_fingerprint,action,result_json,revision,world_time,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (campaign_id, faction_id, actor_kind, actor_id, receipt_key,
             fingerprint, action, result_json, revision, world_time, self.e._now()),
        )

    def _assert_fungible_item_db(
        self, db: sqlite3.Connection, campaign_id: str, item_id: str
    ) -> None:
        if not db.execute(
            "SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, item_id),
        ).fetchone():
            raise KeyError(f"unknown item: {item_id}")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='equipment_units'"
        ).fetchone() and db.execute(
            "SELECT 1 FROM equipment_units WHERE campaign_id=? AND item_id=? LIMIT 1",
            (campaign_id, item_id),
        ).fetchone():
            raise ValueError("organization resources accept fungible items only")

    def _resource_snapshot_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> dict[str, Any]:
        self._require_active_organization_db(db, campaign_id, faction_id)
        treasury = [
            {"currency_key": str(row["currency_key"]), "amount": float(row["amount"])}
            for row in db.execute(
                """SELECT currency_key,amount FROM owner_balances
                   WHERE campaign_id=? AND owner_kind='faction' AND owner_id=?
                     AND amount > 0 ORDER BY currency_key""",
                (campaign_id, faction_id),
            )
        ]
        item_store = [
            {"item_id": str(row["item_id"]), "qty": float(row["qty"])}
            for row in db.execute(
                """SELECT item_id,qty FROM inventories
                   WHERE campaign_id=? AND owner_kind='faction' AND owner_id=?
                     AND qty > 0 ORDER BY item_id""",
                (campaign_id, faction_id),
            )
        ]
        labor = db.execute(
            """SELECT available_minutes,contributed_minutes FROM organization_resource_labor
               WHERE campaign_id=? AND faction_id=?""",
            (campaign_id, faction_id),
        ).fetchone()
        return {
            "campaign_id": campaign_id,
            "faction_id": faction_id,
            "treasury": treasury,
            "item_store": item_store,
            "available_labor_minutes": float(labor["available_minutes"]) if labor else 0.0,
            "contributed_labor_minutes": float(labor["contributed_minutes"]) if labor else 0.0,
        }

    def get_resource_snapshot(
        self, campaign_id: str, faction_id: str
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        with self.e._db() as db:
            return self._resource_snapshot_db(db, campaign_id, faction_id)

    def public_resource_snapshot(
        self, campaign_id: str, faction_id: str
    ) -> dict[str, Any] | None:
        """Return public aggregate resources only; never members, receipts, or policy authors."""
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        with self.e._db() as db:
            profile = self._profile_db(db, campaign_id, faction_id)
            if str(profile["status"]) != "active" or str(profile["visibility"]) != "public":
                return None
            return self._resource_snapshot_db(db, campaign_id, faction_id)

    def get_resource_policy(
        self, campaign_id: str, faction_id: str
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        with self.e._db() as db:
            self._require_active_organization_db(db, campaign_id, faction_id)
            return self._decode_resource_policy(
                self._resource_policy_db(db, campaign_id, faction_id)
            )

    def _resource_replay_or_revision_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str, receipt_key: str, fingerprint: str,
    ) -> tuple[dict[str, Any] | None, int, str]:
        replay = self._replay_resource_receipt_db(
            db, campaign_id, faction_id, actor_kind, actor_id, receipt_key, fingerprint
        )
        if replay is not None:
            return replay, 0, ""
        revision = self.e._next_revision(db, campaign_id)
        return None, revision, self._campaign_time_db(db, campaign_id)

    def _contribute_money_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str, currency_key: str, amount: Any, *,
        receipt_key: str, fingerprint: str, revision: int, world_time: str,
    ) -> dict[str, Any]:
        from .economy import EconomyKernel

        if not db.in_transaction:
            raise RuntimeError("organization contribution requires an outer transaction")
        amount_value = self._resource_amount(amount, "money contribution", MAX_RESOURCE_AMOUNT)
        self._require_active_member_db(
            db, campaign_id, faction_id, actor_kind, actor_id
        )
        policy = self._resource_policy_db(db, campaign_id, faction_id)
        if currency_key != str(policy["currency_key"]):
            raise ValueError("money contribution currency is not allowed by policy")
        if amount_value > float(policy["max_money_contribution"]) + 1e-9:
            raise ValueError("money contribution exceeds organization policy")
        economy = EconomyKernel(self.e)
        economy._transfer_balance_db(
            db, campaign_id, actor_kind, actor_id, "faction", faction_id,
            currency_key, amount_value,
        )
        result = {
            "action": "contribute_money", "campaign_id": campaign_id,
            "faction_id": faction_id, "actor_kind": actor_kind, "actor_id": actor_id,
            "currency_key": currency_key, "amount": amount_value,
            "member_balance": economy._balance_db(
                db, campaign_id, actor_kind, actor_id, currency_key
            ),
            "organization_balance": economy._balance_db(
                db, campaign_id, "faction", faction_id, currency_key
            ),
            "revision": revision,
        }
        self._store_resource_receipt_db(
            db, campaign_id, faction_id, actor_kind, actor_id, receipt_key,
            fingerprint, "contribute_money", result, revision, world_time,
        )
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_money_contributed",
            {"actor_kind": actor_kind, "actor_id": actor_id,
             "currency_key": currency_key, "amount": amount_value},
        )
        return result

    def contribute_money(
        self, campaign_id: str, faction_id: str, actor_kind: str, actor_id: str,
        currency_key: str, amount: Any, *, idempotency_key: str,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        actor_id = self._id(actor_id, "actor_id")
        currency_key = self._id(currency_key, "currency_key")
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        key = self._receipt_key(idempotency_key)
        amount_value = self._resource_amount(amount, "money contribution", MAX_RESOURCE_AMOUNT)
        fingerprint = self._resource_fingerprint(
            "contribute_money", {"currency_key": currency_key, "amount": amount_value}
        )
        with self.e._write_db() as db:
            replay, revision, world_time = self._resource_replay_or_revision_db(
                db, campaign_id, faction_id, actor_kind, actor_id, key, fingerprint
            )
            if replay is not None:
                return replay
            return self._contribute_money_db(
                db, campaign_id, faction_id, actor_kind, actor_id, currency_key,
                amount_value, receipt_key=key, fingerprint=fingerprint,
                revision=revision, world_time=world_time,
            )

    def _contribute_item_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str, item_id: str, qty: Any, *, receipt_key: str,
        fingerprint: str, revision: int, world_time: str,
    ) -> dict[str, Any]:
        from .economy import EconomyKernel

        if not db.in_transaction:
            raise RuntimeError("organization contribution requires an outer transaction")
        qty_value = self._resource_amount(qty, "item contribution", MAX_RESOURCE_ITEM_QTY)
        self._require_active_member_db(
            db, campaign_id, faction_id, actor_kind, actor_id
        )
        policy = self._resource_policy_db(db, campaign_id, faction_id)
        if qty_value > float(policy["max_item_contribution_qty"]) + 1e-9:
            raise ValueError("item contribution exceeds organization policy")
        self._assert_fungible_item_db(db, campaign_id, item_id)
        economy = EconomyKernel(self.e)
        economy._adjust_inventory_db(
            db, campaign_id, actor_kind, actor_id, item_id, -qty_value
        )
        economy._adjust_inventory_db(
            db, campaign_id, "faction", faction_id, item_id, qty_value
        )
        result = {
            "action": "contribute_item", "campaign_id": campaign_id,
            "faction_id": faction_id, "actor_kind": actor_kind, "actor_id": actor_id,
            "item_id": item_id, "qty": qty_value,
            "member_qty": economy._inventory_qty_db(
                db, campaign_id, actor_kind, actor_id, item_id
            ),
            "organization_qty": economy._inventory_qty_db(
                db, campaign_id, "faction", faction_id, item_id
            ),
            "revision": revision,
        }
        self._store_resource_receipt_db(
            db, campaign_id, faction_id, actor_kind, actor_id, receipt_key,
            fingerprint, "contribute_item", result, revision, world_time,
        )
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_item_contributed",
            {"actor_kind": actor_kind, "actor_id": actor_id,
             "item_id": item_id, "qty": qty_value},
        )
        return result

    def contribute_item(
        self, campaign_id: str, faction_id: str, actor_kind: str, actor_id: str,
        item_id: str, qty: Any, *, idempotency_key: str,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        actor_id = self._id(actor_id, "actor_id")
        item_id = self._id(item_id, "item_id")
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        key = self._receipt_key(idempotency_key)
        qty_value = self._resource_amount(qty, "item contribution", MAX_RESOURCE_ITEM_QTY)
        fingerprint = self._resource_fingerprint(
            "contribute_item", {"item_id": item_id, "qty": qty_value}
        )
        with self.e._write_db() as db:
            replay, revision, world_time = self._resource_replay_or_revision_db(
                db, campaign_id, faction_id, actor_kind, actor_id, key, fingerprint
            )
            if replay is not None:
                return replay
            return self._contribute_item_db(
                db, campaign_id, faction_id, actor_kind, actor_id, item_id, qty_value,
                receipt_key=key, fingerprint=fingerprint, revision=revision,
                world_time=world_time,
            )

    def _contribute_labor_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        actor_kind: str, actor_id: str, minutes: Any, *, receipt_key: str,
        fingerprint: str, revision: int, world_time: str,
    ) -> dict[str, Any]:
        if not db.in_transaction:
            raise RuntimeError("organization contribution requires an outer transaction")
        minutes_value = self._resource_amount(
            minutes, "labor contribution", MAX_RESOURCE_LABOR_MINUTES
        )
        self._require_active_member_db(
            db, campaign_id, faction_id, actor_kind, actor_id
        )
        policy = self._resource_policy_db(db, campaign_id, faction_id)
        if minutes_value > float(policy["max_labor_minutes"]) + 1e-9:
            raise ValueError("labor contribution exceeds organization policy")
        db.execute(
            """INSERT INTO organization_resource_labor(
                   campaign_id,faction_id,available_minutes,contributed_minutes,updated_at)
               VALUES(?,?,?,?,?)
               ON CONFLICT(campaign_id,faction_id) DO UPDATE SET
                   available_minutes=organization_resource_labor.available_minutes + excluded.available_minutes,
                   contributed_minutes=organization_resource_labor.contributed_minutes + excluded.contributed_minutes,
                   updated_at=excluded.updated_at""",
            (campaign_id, faction_id, minutes_value, minutes_value, self.e._now()),
        )
        labor = db.execute(
            """SELECT available_minutes,contributed_minutes FROM organization_resource_labor
               WHERE campaign_id=? AND faction_id=?""",
            (campaign_id, faction_id),
        ).fetchone()
        result = {
            "action": "contribute_labor", "campaign_id": campaign_id,
            "faction_id": faction_id, "actor_kind": actor_kind, "actor_id": actor_id,
            "minutes": minutes_value,
            "available_labor_minutes": float(labor["available_minutes"]),
            "contributed_labor_minutes": float(labor["contributed_minutes"]),
            "revision": revision,
        }
        self._store_resource_receipt_db(
            db, campaign_id, faction_id, actor_kind, actor_id, receipt_key,
            fingerprint, "contribute_labor", result, revision, world_time,
        )
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_labor_contributed",
            {"actor_kind": actor_kind, "actor_id": actor_id,
             "minutes": minutes_value},
        )
        return result

    def contribute_labor(
        self, campaign_id: str, faction_id: str, actor_kind: str, actor_id: str,
        minutes: Any, *, idempotency_key: str,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        actor_id = self._id(actor_id, "actor_id")
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        key = self._receipt_key(idempotency_key)
        minutes_value = self._resource_amount(
            minutes, "labor contribution", MAX_RESOURCE_LABOR_MINUTES
        )
        fingerprint = self._resource_fingerprint(
            "contribute_labor", {"minutes": minutes_value}
        )
        with self.e._write_db() as db:
            replay, revision, world_time = self._resource_replay_or_revision_db(
                db, campaign_id, faction_id, actor_kind, actor_id, key, fingerprint
            )
            if replay is not None:
                return replay
            return self._contribute_labor_db(
                db, campaign_id, faction_id, actor_kind, actor_id, minutes_value,
                receipt_key=key, fingerprint=fingerprint, revision=revision,
                world_time=world_time,
            )

    def _grant_money_benefit_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        leader_kind: str, leader_id: str, member_kind: str, member_id: str,
        currency_key: str, amount: Any, *, receipt_key: str, fingerprint: str,
        revision: int, world_time: str,
    ) -> dict[str, Any]:
        from .economy import EconomyKernel

        if not db.in_transaction:
            raise RuntimeError("organization benefit requires an outer transaction")
        amount_value = self._resource_amount(amount, "money benefit", MAX_RESOURCE_AMOUNT)
        self._require_resource_leader_db(
            db, campaign_id, faction_id, leader_kind, leader_id
        )
        self._require_active_member_db(
            db, campaign_id, faction_id, member_kind, member_id
        )
        policy = self._resource_policy_db(db, campaign_id, faction_id)
        if currency_key != str(policy["currency_key"]):
            raise ValueError("money benefit currency is not allowed by policy")
        if amount_value > float(policy["max_money_benefit"]) + 1e-9:
            raise ValueError("money benefit exceeds organization policy")
        economy = EconomyKernel(self.e)
        economy._transfer_balance_db(
            db, campaign_id, "faction", faction_id, member_kind, member_id,
            currency_key, amount_value,
        )
        result = {
            "action": "grant_money_benefit", "campaign_id": campaign_id,
            "faction_id": faction_id, "leader_kind": leader_kind,
            "leader_id": leader_id, "member_kind": member_kind, "member_id": member_id,
            "currency_key": currency_key, "amount": amount_value,
            "member_balance": economy._balance_db(
                db, campaign_id, member_kind, member_id, currency_key
            ),
            "organization_balance": economy._balance_db(
                db, campaign_id, "faction", faction_id, currency_key
            ),
            "revision": revision,
        }
        self._store_resource_receipt_db(
            db, campaign_id, faction_id, leader_kind, leader_id, receipt_key,
            fingerprint, "grant_money_benefit", result, revision, world_time,
        )
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_money_benefit_granted",
            {"leader_kind": leader_kind, "leader_id": leader_id,
             "member_kind": member_kind, "member_id": member_id,
             "currency_key": currency_key, "amount": amount_value},
        )
        return result

    def grant_money_benefit(
        self, campaign_id: str, faction_id: str, leader_kind: str, leader_id: str,
        member_kind: str, member_id: str, currency_key: str, amount: Any, *,
        idempotency_key: str,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        leader_id = self._id(leader_id, "leader_id")
        member_id = self._id(member_id, "member_id")
        currency_key = self._id(currency_key, "currency_key")
        if not isinstance(leader_kind, str) or not isinstance(member_kind, str):
            raise TypeError("leader_kind and member_kind must be text")
        leader_kind, member_kind = leader_kind.lower(), member_kind.lower()
        key = self._receipt_key(idempotency_key)
        amount_value = self._resource_amount(amount, "money benefit", MAX_RESOURCE_AMOUNT)
        fingerprint = self._resource_fingerprint(
            "grant_money_benefit",
            {"member_kind": member_kind, "member_id": member_id,
             "currency_key": currency_key, "amount": amount_value},
        )
        with self.e._write_db() as db:
            replay, revision, world_time = self._resource_replay_or_revision_db(
                db, campaign_id, faction_id, leader_kind, leader_id, key, fingerprint
            )
            if replay is not None:
                return replay
            return self._grant_money_benefit_db(
                db, campaign_id, faction_id, leader_kind, leader_id,
                member_kind, member_id, currency_key, amount_value, receipt_key=key,
                fingerprint=fingerprint, revision=revision, world_time=world_time,
            )

    def _grant_item_benefit_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        leader_kind: str, leader_id: str, member_kind: str, member_id: str,
        item_id: str, qty: Any, *, receipt_key: str, fingerprint: str,
        revision: int, world_time: str,
    ) -> dict[str, Any]:
        from .economy import EconomyKernel

        if not db.in_transaction:
            raise RuntimeError("organization benefit requires an outer transaction")
        qty_value = self._resource_amount(qty, "item benefit", MAX_RESOURCE_ITEM_QTY)
        self._require_resource_leader_db(
            db, campaign_id, faction_id, leader_kind, leader_id
        )
        self._require_active_member_db(
            db, campaign_id, faction_id, member_kind, member_id
        )
        policy = self._resource_policy_db(db, campaign_id, faction_id)
        if qty_value > float(policy["max_item_benefit_qty"]) + 1e-9:
            raise ValueError("item benefit exceeds organization policy")
        self._assert_fungible_item_db(db, campaign_id, item_id)
        economy = EconomyKernel(self.e)
        economy._adjust_inventory_db(
            db, campaign_id, "faction", faction_id, item_id, -qty_value
        )
        economy._adjust_inventory_db(
            db, campaign_id, member_kind, member_id, item_id, qty_value
        )
        result = {
            "action": "grant_item_benefit", "campaign_id": campaign_id,
            "faction_id": faction_id, "leader_kind": leader_kind,
            "leader_id": leader_id, "member_kind": member_kind, "member_id": member_id,
            "item_id": item_id, "qty": qty_value,
            "member_qty": economy._inventory_qty_db(
                db, campaign_id, member_kind, member_id, item_id
            ),
            "organization_qty": economy._inventory_qty_db(
                db, campaign_id, "faction", faction_id, item_id
            ),
            "revision": revision,
        }
        self._store_resource_receipt_db(
            db, campaign_id, faction_id, leader_kind, leader_id, receipt_key,
            fingerprint, "grant_item_benefit", result, revision, world_time,
        )
        self._audit_db(
            db, campaign_id, faction_id, revision, world_time,
            "organization_item_benefit_granted",
            {"leader_kind": leader_kind, "leader_id": leader_id,
             "member_kind": member_kind, "member_id": member_id,
             "item_id": item_id, "qty": qty_value},
        )
        return result

    def grant_item_benefit(
        self, campaign_id: str, faction_id: str, leader_kind: str, leader_id: str,
        member_kind: str, member_id: str, item_id: str, qty: Any, *,
        idempotency_key: str,
    ) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        faction_id = self._id(faction_id, "faction_id")
        leader_id = self._id(leader_id, "leader_id")
        member_id = self._id(member_id, "member_id")
        item_id = self._id(item_id, "item_id")
        if not isinstance(leader_kind, str) or not isinstance(member_kind, str):
            raise TypeError("leader_kind and member_kind must be text")
        leader_kind, member_kind = leader_kind.lower(), member_kind.lower()
        key = self._receipt_key(idempotency_key)
        qty_value = self._resource_amount(qty, "item benefit", MAX_RESOURCE_ITEM_QTY)
        fingerprint = self._resource_fingerprint(
            "grant_item_benefit",
            {"member_kind": member_kind, "member_id": member_id,
             "item_id": item_id, "qty": qty_value},
        )
        with self.e._write_db() as db:
            replay, revision, world_time = self._resource_replay_or_revision_db(
                db, campaign_id, faction_id, leader_kind, leader_id, key, fingerprint
            )
            if replay is not None:
                return replay
            return self._grant_item_benefit_db(
                db, campaign_id, faction_id, leader_kind, leader_id,
                member_kind, member_id, item_id, qty_value, receipt_key=key,
                fingerprint=fingerprint, revision=revision, world_time=world_time,
            )

    @staticmethod
    def _goal_id(
        campaign_id: str, faction_id: str, objective_id: str, holder_id: str
    ) -> str:
        digest = hashlib.sha256(
            f"{campaign_id}\0{faction_id}\0{objective_id}\0{holder_id}".encode()
        ).hexdigest()[:24]
        return f"organization:{digest}"

    def has_agency_objective_activity_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> bool:
        row = db.execute(
            """SELECT 1 FROM organization_profiles WHERE campaign_id=?
               AND status='active'
               AND json_valid(state_json)
               AND json_type(state_json,'$.agency_objectives')='array'
               AND json_array_length(state_json,'$.agency_objectives')>0 LIMIT 1""",
            (campaign_id,),
        ).fetchone()
        return row is not None

    def _set_owned_goal_status_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        goal_id: str,
        status: str,
    ) -> bool:
        changed = db.execute(
            """UPDATE agency_goals SET status=?,updated_at=?
               WHERE campaign_id=? AND id=? AND source_kind='organization' AND status<>?""",
            (status, self.e._now(), campaign_id, goal_id, status),
        ).rowcount
        if changed and status != "active":
            db.execute(
                """UPDATE agency_plans SET status='abandoned',updated_at=?
                   WHERE campaign_id=? AND goal_id=? AND status='active'""",
                (self.e._now(), campaign_id, goal_id),
            )
        return bool(changed)

    def synthesize_agency_goals_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        boundary: datetime,
        revision: int,
        emit: Callable[..., Any],
    ) -> dict[str, int]:
        """Reconcile a bounded rotating window of typed role objectives."""
        if boundary.tzinfo is None:
            boundary = boundary.replace(tzinfo=timezone.utc)
        boundary = boundary.astimezone(timezone.utc)
        count = int(
            db.execute(
                "SELECT COUNT(*) n FROM organization_profiles WHERE campaign_id=? AND status='active'",
                (campaign_id,),
            ).fetchone()["n"]
        )
        profiles: list[sqlite3.Row] = []
        if count:
            offset = (
                boundary.date().toordinal() * MAX_ORGANIZATION_PROFILES_PER_STEP
            ) % count
            profiles.extend(
                db.execute(
                    """SELECT * FROM organization_profiles WHERE campaign_id=?
                       AND status='active'
                       ORDER BY faction_id LIMIT ? OFFSET ?""",
                    (
                        campaign_id,
                        MAX_ORGANIZATION_PROFILES_PER_STEP,
                        offset,
                    ),
                ).fetchall()
            )
            remaining = MAX_ORGANIZATION_PROFILES_PER_STEP - len(profiles)
            if remaining and offset:
                profiles.extend(
                    db.execute(
                        """SELECT * FROM organization_profiles WHERE campaign_id=?
                           AND status='active'
                           ORDER BY faction_id LIMIT ?""",
                        (campaign_id, remaining),
                    ).fetchall()
                )
        created = reconciled = blocked = 0
        from .agency import AgencyKernel

        agency = AgencyKernel(self.e)
        for profile in profiles:
            faction_id = str(profile["faction_id"])
            try:
                state = self.e._loads(profile["state_json"] or "{}")
                if not isinstance(state, Mapping):
                    raise TypeError("stored organization state must be an object")
                objectives = self._agency_objectives_db(
                    db, campaign_id, faction_id, state
                )
            except (KeyError, TypeError, ValueError):
                blocked += 1
                emit(
                    "organization_agency_objectives_invalid",
                    "Organization objective activation was blocked.",
                    {
                        "faction_id": faction_id,
                        "code": "invalid_typed_objectives",
                        "perceivable": False,
                    },
                    None,
                    boundary,
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind="faction",
                    principal_id=faction_id,
                )
                continue
            objective_ids = {str(item["id"]) for item in objectives}
            active_owned = db.execute(
                """SELECT id,actor_kind,actor_id,status,metadata_json FROM agency_goals
                   WHERE campaign_id=? AND source_kind='organization'
                     AND status IN ('active','blocked')
                     AND json_extract(
                       CASE WHEN json_valid(metadata_json) THEN metadata_json ELSE '{}' END,
                       '$.organization_origin.faction_id'
                     )=? ORDER BY id LIMIT ?""",
                (campaign_id, faction_id, MAX_ORGANIZATION_GOALS_PER_PROFILE + 1),
            ).fetchall()
            if len(active_owned) > MAX_ORGANIZATION_GOALS_PER_PROFILE:
                blocked += 1
                continue
            for goal in active_owned:
                metadata = self.e._loads(goal["metadata_json"] or "{}")
                origin = metadata.get("organization_origin")
                if not isinstance(origin, Mapping):
                    continue
                if str(origin.get("objective_id") or "") not in objective_ids:
                    reconciled += int(
                        self._set_owned_goal_status_db(
                            db, campaign_id, str(goal["id"]), "abandoned"
                        )
                    )
            for objective in objectives:
                objective_id = str(objective["id"])
                role_id = str(objective["role_id"])
                objective_digest = self._objective_digest(objective)
                role = db.execute(
                    """SELECT holder_kind,holder_id FROM organization_roles
                       WHERE campaign_id=? AND faction_id=? AND id=?""",
                    (campaign_id, faction_id, role_id),
                ).fetchone()
                holder_kind = str(role["holder_kind"] or "") if role else ""
                holder_id = str(role["holder_id"] or "") if role else ""
                for goal in active_owned:
                    metadata = self.e._loads(goal["metadata_json"] or "{}")
                    origin = metadata.get("organization_origin")
                    if not isinstance(origin, Mapping):
                        continue
                    if origin.get("objective_id") == objective_id and (
                        origin.get("holder_kind") != holder_kind
                        or origin.get("holder_id") != holder_id
                    ):
                        reconciled += int(
                            self._set_owned_goal_status_db(
                                db, campaign_id, str(goal["id"]), "abandoned"
                            )
                        )
                if holder_kind != "npc" or not holder_id:
                    continue
                membership = db.execute(
                    """SELECT eligible_role_ids_json FROM organization_memberships
                       WHERE campaign_id=? AND faction_id=? AND actor_kind='npc'
                         AND actor_id=? AND status='active'""",
                    (campaign_id, faction_id, holder_id),
                ).fetchone()
                if not membership:
                    blocked += 1
                    continue
                eligible = self.e._loads(membership["eligible_role_ids_json"] or "[]")
                if not isinstance(eligible, list) or role_id not in eligible:
                    blocked += 1
                    continue
                npc = db.execute(
                    """SELECT status,hp,location FROM npcs
                       WHERE campaign_id=? AND id=?""",
                    (campaign_id, holder_id),
                ).fetchone()
                goal_id = self._goal_id(
                    campaign_id, faction_id, objective_id, holder_id
                )
                existing = db.execute(
                    "SELECT * FROM agency_goals WHERE campaign_id=? AND id=?",
                    (campaign_id, goal_id),
                ).fetchone()
                if not npc or str(npc["status"]) != "alive":
                    if existing:
                        reconciled += int(
                            self._set_owned_goal_status_db(
                                db, campaign_id, goal_id, "abandoned"
                            )
                        )
                    continue
                if int(npc["hp"]) <= 0:
                    if existing:
                        reconciled += int(
                            self._set_owned_goal_status_db(
                                db, campaign_id, goal_id, "blocked"
                            )
                        )
                    blocked += 1
                    continue
                origin = {
                    "kind": "organization_objective",
                    "faction_id": faction_id,
                    "objective_id": objective_id,
                    "role_id": role_id,
                    "holder_kind": "npc",
                    "holder_id": holder_id,
                    "objective_digest": objective_digest,
                }
                if existing:
                    metadata = self.e._loads(existing["metadata_json"] or "{}")
                    existing_origin = metadata.get("organization_origin")
                    if (
                        str(existing["source_kind"]) != "organization"
                        or not isinstance(existing_origin, Mapping)
                        or any(
                            existing_origin.get(key) != origin[key]
                            for key in (
                                "faction_id",
                                "objective_id",
                                "role_id",
                                "holder_kind",
                                "holder_id",
                            )
                        )
                    ):
                        blocked += 1
                        continue
                    if existing_origin.get(
                        "objective_digest"
                    ) == objective_digest and str(existing["status"]) in {
                        "active",
                        "completed",
                    }:
                        continue
                source_digest = hashlib.sha256(
                    f"{campaign_id}\0{faction_id}\0{objective_id}".encode()
                ).hexdigest()[:24]
                agency._save_goal_db(
                    db,
                    campaign_id,
                    goal_id,
                    "npc",
                    holder_id,
                    objective["desired_state"],
                    description="Fulfill assigned organization objective",
                    priority=float(objective["priority"]),
                    status="active",
                    source_kind="organization",
                    source_id=f"objective:{source_digest}",
                    visibility="private",
                    metadata={
                        "synthesized": True,
                        "organization_origin": origin,
                    },
                )
                created += 1
                emit(
                    "agency_goal_synthesized",
                    f"{holder_id} received an organization role objective",
                    {
                        "actor_kind": "npc",
                        "actor_id": holder_id,
                        "goal_id": goal_id,
                        "source_kind": "organization",
                        "faction_id": faction_id,
                        "role_id": role_id,
                        "objective_id": objective_id,
                        "perceivable": False,
                    },
                    str(npc["location"]),
                    boundary,
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind="npc",
                    principal_id=holder_id,
                )
        return {"created": created, "reconciled": reconciled, "blocked": blocked}

    def _apply_succession_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        dead_npc_id: str,
        *,
        world_time: str,
        revision: int,
    ) -> list[dict[str, Any]]:
        dead_npc_id = self._id(dead_npc_id, "dead_npc_id")
        dead = db.execute(
            "SELECT status FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, dead_npc_id),
        ).fetchone()
        if dead is None:
            raise KeyError(f"unknown npc: {dead_npc_id}")
        if str(dead["status"]) != "dead":
            raise ValueError(
                "organization succession requires an NPC already marked dead"
            )
        memberships = db.execute(
            "SELECT faction_id FROM organization_memberships WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active' ORDER BY faction_id",
            (campaign_id, dead_npc_id),
        ).fetchall()
        db.execute(
            "UPDATE organization_memberships SET status='ended',left_world_time=?,updated_at=? WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active'",
            (world_time, self.e._now(), campaign_id, dead_npc_id),
        )
        changes: list[dict[str, Any]] = []
        from .political_succession import PoliticalSuccessionKernel
        political_succession = PoliticalSuccessionKernel(self.e)
        changes.extend(political_succession.resolve_actor_death_db(
            db, campaign_id, "npc", dead_npc_id,
            revision=revision, world_time=world_time,
        ))
        for membership in memberships:
            faction_id = str(membership["faction_id"])
            roles = db.execute(
                "SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=? AND holder_kind='npc' AND holder_id=? ORDER BY rank DESC,id",
                (campaign_id, faction_id, dead_npc_id),
            ).fetchall()
            for role in roles:
                if political_succession.is_polity_government_role_db(
                    db, campaign_id, faction_id, str(role["id"]),
                ):
                    # The bounded political owner already resolved this role or
                    # persisted it for a later Politics boundary.
                    continue
                self._abandon_owned_goals_db(
                    db,
                    campaign_id,
                    faction_id,
                    role_id=str(role["id"]),
                    holder_kind="npc",
                    holder_id=dead_npc_id,
                )
                successor = None
                if bool(role["succession_enabled"]):
                    candidate = db.execute(
                        """SELECT m.actor_id FROM organization_memberships AS m
                        JOIN npcs AS n ON n.campaign_id=m.campaign_id AND n.id=m.actor_id
                        JOIN json_each(CASE WHEN json_valid(m.eligible_role_ids_json) AND json_type(m.eligible_role_ids_json)='array' THEN m.eligible_role_ids_json ELSE '[]' END) AS eligible
                        WHERE m.campaign_id=? AND m.faction_id=? AND m.actor_kind='npc' AND m.status='active' AND m.actor_id<>?
                          AND n.status='alive' AND n.hp>0 AND eligible.value=? ORDER BY m.actor_id LIMIT 1""",
                        (campaign_id, faction_id, dead_npc_id, str(role["id"])),
                    ).fetchone()
                    successor = (
                        None if candidate is None else str(candidate["actor_id"])
                    )
                db.execute(
                    "UPDATE organization_roles SET holder_kind=?,holder_id=?,updated_at=? WHERE campaign_id=? AND faction_id=? AND id=?",
                    (
                        "npc" if successor else None,
                        successor,
                        self.e._now(),
                        campaign_id,
                        faction_id,
                        role["id"],
                    ),
                )
                self._audit_db(
                    db,
                    campaign_id,
                    faction_id,
                    revision,
                    world_time,
                    "organization_role_succession",
                    {"role_id": str(role["id"]), "from": dead_npc_id, "to": successor},
                )
                changes.append(
                    {
                        "faction_id": faction_id,
                        "role_id": str(role["id"]),
                        "successor": successor,
                    }
                )
        return changes

    @staticmethod
    def _bool(value: Any, field: str) -> bool:
        if not isinstance(value, bool):
            raise TypeError(f"{field} must be a boolean")
        return value

    @staticmethod
    def _visibility(value: Any) -> str:
        if not isinstance(value, str):
            raise TypeError("visibility must be text")
        result = value.strip().lower()
        if result not in {"public", "private"}:
            raise ValueError("visibility must be public or private")
        return result

    def _faction_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> sqlite3.Row:
        row = db.execute(
            "SELECT id FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown faction: {faction_id}")
        return row

    def _profile_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM organization_profiles WHERE campaign_id=? AND faction_id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown organization profile for faction: {faction_id}")
        return row

    def _roles_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> set[str]:
        return {
            str(row["id"])
            for row in db.execute(
                "SELECT id FROM organization_roles WHERE campaign_id=? AND faction_id=?",
                (campaign_id, faction_id),
            )
        }

    def _decode_profile(self, row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        value["objectives"] = self.e._loads(value.pop("objectives_json") or "[]")
        value["state"] = self.e._loads(value.pop("state_json") or "{}")
        return value

    def _decode_role(self, row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        value["succession_enabled"] = bool(value["succession_enabled"])
        value["state"] = self.e._loads(value.pop("state_json") or "{}")
        return value

    def _decode_membership(self, row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        value["eligible_role_ids"] = self.e._loads(
            value.pop("eligible_role_ids_json") or "[]"
        )
        value["state"] = self.e._loads(value.pop("state_json") or "{}")
        return value

    def get_profile(self, campaign_id: str, faction_id: str) -> dict[str, Any]:
        campaign_id, faction_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(faction_id, "faction_id"),
        )
        with self.e._db() as db:
            return self._decode_profile(self._profile_db(db, campaign_id, faction_id))

    def list_actor_memberships(
        self, campaign_id: str, actor_kind: str, actor_id: str
    ) -> list[dict[str, Any]]:
        campaign_id, actor_id = (
            self._id(campaign_id, "campaign_id"),
            self._id(actor_id, "actor_id"),
        )
        if not isinstance(actor_kind, str):
            raise TypeError("actor_kind must be text")
        actor_kind = actor_kind.lower()
        if actor_kind not in {"npc", "character"}:
            raise ValueError("actor_kind must be npc or character")
        with self.e._db() as db:
            rows = db.execute(
                "SELECT * FROM organization_memberships WHERE campaign_id=? AND actor_kind=? AND actor_id=? ORDER BY faction_id",
                (campaign_id, actor_kind, actor_id),
            ).fetchall()
        return [self._decode_membership(row) for row in rows]
