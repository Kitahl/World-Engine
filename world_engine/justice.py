"""Bounded, server-authoritative lawful-case domain kernel.

This module is deliberately an internal domain seam.  It does not register
player actions or infer legal outcomes from text.  Every mutation is routed
through an idempotent receipt and every uncertain outcome uses the engine's
campaign-seeded Rules check primitive.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Mapping

from .economy import EconomyKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


JUSTICE_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS justice_jurisdiction_policies (
    campaign_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,location_id),
    FOREIGN KEY(campaign_id,location_id) REFERENCES politics_jurisdictions(campaign_id,location_id) ON DELETE CASCADE
);

-- Violence is legally neutral unless a trusted author explicitly enables a
-- jurisdiction classifier.  This is separate from sentence/evidence policy:
-- configuring how a case proceeds must never silently criminalize combat.
CREATE TABLE IF NOT EXISTS justice_violence_reporting_policies (
    campaign_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,location_id),
    FOREIGN KEY(campaign_id,location_id) REFERENCES politics_jurisdictions(campaign_id,location_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS justice_cases (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    authority_faction_id TEXT NOT NULL,
    offender_kind TEXT NOT NULL CHECK(offender_kind IN ('character','npc','faction')),
    offender_id TEXT NOT NULL,
    source_crime_id TEXT NOT NULL,
    offense TEXT NOT NULL,
    severity REAL NOT NULL CHECK(severity >= 0),
    evidence REAL NOT NULL CHECK(evidence BETWEEN 0 AND 1),
    status TEXT NOT NULL CHECK(status IN ('open','surrendered','arrested','fugitive','adjudicated','dismissed','closed')),
    disposition_json TEXT NOT NULL DEFAULT '{}',
    state_json TEXT NOT NULL DEFAULT '{}',
    opened_world_time TEXT NOT NULL,
    closed_world_time TEXT,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,authority_faction_id) REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,source_crime_id) REFERENCES crimes(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_justice_cases_offender ON justice_cases(campaign_id,offender_kind,offender_id,status);
-- One indexed anti-join probe per candidate crime.  This is deliberately not
-- unique: preserve historical saves even if an old external writer created
-- duplicates, while the intake code still never creates another case.
CREATE INDEX IF NOT EXISTS idx_justice_cases_campaign_source
    ON justice_cases(campaign_id,source_crime_id);

CREATE TABLE IF NOT EXISTS justice_crime_intake_cursors (
    campaign_id TEXT PRIMARY KEY,
    last_world_time TEXT NOT NULL DEFAULT '',
    last_crime_id TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS justice_custody (
    campaign_id TEXT NOT NULL,
    case_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc')),
    actor_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    custody_kind TEXT NOT NULL CHECK(custody_kind IN ('surrender','arrest','detention','imprisonment')),
    begins_world_time TEXT NOT NULL,
    ends_world_time TEXT,
    released_world_time TEXT,
    revision INTEGER NOT NULL,
    PRIMARY KEY(campaign_id,case_id),
    FOREIGN KEY(campaign_id,case_id) REFERENCES justice_cases(campaign_id,id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS justice_action_receipts (
    campaign_id TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK(actor_kind IN ('character','npc','faction','system')),
    actor_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    operation TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,actor_kind,actor_id,request_key),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
'''


class JusticeKernel:
    """A closed lawful-case state machine over existing politics/economy state."""

    MAX_PUBLIC_ACTOR_CASES = 100
    # Intake is deliberately finite: a simulation advance must not turn an
    # unbounded crime history into unbounded work.  A tiny campaign cursor
    # advances past every examined record, including a record not currently
    # eligible; wrapping permits later status/evidence changes to be retried.
    MAX_CRIME_INTAKE_EXAMINED = 128
    MAX_CRIME_INTAKE_CREATED = 32

    POLICY_KEYS = frozenset({
        "evidence_threshold", "arrest_dc", "negotiate_dc", "escape_dc",
        "conceal_dc", "max_restitution", "currency_key", "max_detention_hours",
        "max_imprisonment_days", "allow_exile",
    })
    VIOLENCE_POLICY_KEYS = frozenset({
        "enabled", "protect_all_npcs", "protected_npc_ids",
        "protected_faction_ids", "excluded_npc_ids", "excluded_faction_ids",
        "assault_severity", "homicide_severity", "evidence_confidence",
    })
    MAX_VIOLENCE_POLICY_IDS = 256
    _COMBAT_SOURCE_KINDS = frozenset({"rule_activity"})
    _CASE_STATUSES = frozenset({"open", "surrendered", "arrested", "fugitive", "adjudicated", "dismissed", "closed"})
    _DISPOSITIONS = frozenset({"restitution", "detention", "imprisonment", "exile"})
    _ACTOR_KINDS = frozenset({"character", "npc", "faction"})
    CUSTODY_COMPATIBLE_CAPABILITIES = frozenset({
        "player.justice.status", "player.justice.options", "player.justice.surrender",
        "player.justice.comply", "player.justice.negotiate",
        "player.justice.attempt_escape", "player.justice.attempt_conceal",
        # A sentence with a future end must not deadlock its subject.  The
        # router treats world.advance as the explicit bounded wait operation;
        # it changes no actor-owned state other than elapsed world time.
        "world.advance",
    })

    def __init__(self, engine: "WorldEngine"):
        self.e = engine

    @staticmethod
    def _digest(value: Any) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        self.e._execute_script_db(db, JUSTICE_SCHEMA)
        self._migrate_unbounded_crime_severity_db(db)

    def _migrate_unbounded_crime_severity_db(self, db: sqlite3.Connection) -> None:
        """Widen an early justice table without changing any stored case value.

        ``crimes.severity`` has never been a 0..1 field (the established
        WorldSystems contract and its regression coverage use severity 3).
        The first justice draft accidentally narrowed that source contract.
        SQLite cannot alter a CHECK constraint, so preserve rows while
        rebuilding only this new domain table and its sole dependent table.
        """
        row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='justice_cases'").fetchone()
        ddl = " ".join(str(row["sql"] or "").lower().split()) if row else ""
        if "check(severity between 0 and 1)" not in ddl:
            return
        case_columns = (
            "campaign_id", "id", "location_id", "authority_faction_id", "offender_kind",
            "offender_id", "source_crime_id", "offense", "severity", "evidence", "status",
            "disposition_json", "state_json", "opened_world_time", "closed_world_time",
            "revision", "updated_at",
        )
        custody_columns = (
            "campaign_id", "case_id", "actor_kind", "actor_id", "location_id", "custody_kind",
            "begins_world_time", "ends_world_time", "released_world_time", "revision",
        )
        cases = db.execute("SELECT " + ",".join(case_columns) + " FROM justice_cases").fetchall()
        custody = db.execute("SELECT " + ",".join(custody_columns) + " FROM justice_custody").fetchall()
        # justice_custody is the only FK dependent. Rebuild both inside the
        # caller's transaction, then restore exact values (never clamp).
        db.execute("DROP TABLE justice_custody")
        db.execute("DROP TABLE justice_cases")
        self.e._execute_script_db(db, JUSTICE_SCHEMA)
        case_sql = "INSERT INTO justice_cases(" + ",".join(case_columns) + ") VALUES(" + ",".join("?" for _ in case_columns) + ")"
        for item in cases:
            db.execute(case_sql, tuple(item[column] for column in case_columns))
        custody_sql = "INSERT INTO justice_custody(" + ",".join(custody_columns) + ") VALUES(" + ",".join("?" for _ in custody_columns) + ")"
        for item in custody:
            db.execute(custody_sql, tuple(item[column] for column in custody_columns))

    def _id(self, value: Any, label: str) -> str:
        try:
            return self.e._clean_id(str(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid {label}") from exc

    @staticmethod
    def _finite(value: Any, label: str, *, minimum: float, maximum: float) -> float:
        try:
            out = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid {label}") from exc
        if not math.isfinite(out) or not minimum <= out <= maximum:
            raise ValueError(f"invalid {label}")
        return out

    def validate_policy(self, policy: Mapping[str, Any]) -> dict[str, Any]:
        """Return the only accepted jurisdiction policy shape (no ignored keys)."""
        if not isinstance(policy, Mapping) or set(policy) != self.POLICY_KEYS:
            raise ValueError("justice policy has missing, extra, or unsupported fields")
        out = {
            "evidence_threshold": self._finite(policy["evidence_threshold"], "evidence_threshold", minimum=0, maximum=1),
            "max_restitution": self._finite(policy["max_restitution"], "max_restitution", minimum=0, maximum=1_000_000),
            "max_detention_hours": self._finite(policy["max_detention_hours"], "max_detention_hours", minimum=0, maximum=24 * 30),
            "max_imprisonment_days": self._finite(policy["max_imprisonment_days"], "max_imprisonment_days", minimum=0, maximum=3650),
            "currency_key": self._id(policy["currency_key"], "currency_key"),
            "allow_exile": policy["allow_exile"],
        }
        if not isinstance(out["allow_exile"], bool):
            raise ValueError("invalid allow_exile")
        for key in ("arrest_dc", "negotiate_dc", "escape_dc", "conceal_dc"):
            value = policy[key]
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
                raise ValueError(f"invalid {key}")
            out[key] = value
        return out

    def _validate_policy_ids(self, values: Any, label: str) -> list[str]:
        if not isinstance(values, list) or len(values) > self.MAX_VIOLENCE_POLICY_IDS:
            raise ValueError(f"invalid {label}")
        normalized = []
        for value in values:
            normalized.append(self._id(value, label))
        if len(set(normalized)) != len(normalized):
            raise ValueError(f"duplicate {label}")
        return sorted(normalized)

    def validate_violence_policy(self, policy: Mapping[str, Any]) -> dict[str, Any]:
        """Validate the exact trusted opt-in classifier for reportable violence."""
        if not isinstance(policy, Mapping) or set(policy) != self.VIOLENCE_POLICY_KEYS:
            raise ValueError("violence reporting policy has missing, extra, or unsupported fields")
        enabled = policy["enabled"]
        protect_all = policy["protect_all_npcs"]
        if not isinstance(enabled, bool) or not isinstance(protect_all, bool):
            raise ValueError("invalid violence reporting policy flags")
        return {
            "enabled": enabled,
            "protect_all_npcs": protect_all,
            "protected_npc_ids": self._validate_policy_ids(policy["protected_npc_ids"], "protected_npc_ids"),
            "protected_faction_ids": self._validate_policy_ids(policy["protected_faction_ids"], "protected_faction_ids"),
            "excluded_npc_ids": self._validate_policy_ids(policy["excluded_npc_ids"], "excluded_npc_ids"),
            "excluded_faction_ids": self._validate_policy_ids(policy["excluded_faction_ids"], "excluded_faction_ids"),
            "assault_severity": self._finite(policy["assault_severity"], "assault_severity", minimum=0, maximum=math.inf),
            "homicide_severity": self._finite(policy["homicide_severity"], "homicide_severity", minimum=0, maximum=math.inf),
            "evidence_confidence": self._finite(policy["evidence_confidence"], "evidence_confidence", minimum=0, maximum=1),
        }

    def _campaign_db(self, db: sqlite3.Connection, campaign_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return row

    def _jurisdiction_db(self, db: sqlite3.Connection, campaign_id: str, location_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM politics_jurisdictions WHERE campaign_id=? AND location_id=?", (campaign_id, location_id)).fetchone()
        if not row:
            raise ValueError("location has no configured jurisdiction")
        return row

    def _policy_db(self, db: sqlite3.Connection, campaign_id: str, location_id: str) -> dict[str, Any]:
        row = db.execute("SELECT policy_json FROM justice_jurisdiction_policies WHERE campaign_id=? AND location_id=?", (campaign_id, location_id)).fetchone()
        if not row:
            raise ValueError("jurisdiction has no configured justice policy")
        return self.validate_policy(self.e._loads(str(row["policy_json"])))

    def _violence_policy_db(self, db: sqlite3.Connection, campaign_id: str, location_id: str) -> dict[str, Any] | None:
        row = db.execute(
            "SELECT policy_json FROM justice_violence_reporting_policies WHERE campaign_id=? AND location_id=?",
            (campaign_id, location_id),
        ).fetchone()
        if not row:
            return None
        return self.validate_violence_policy(self.e._loads(str(row["policy_json"])))

    def _actor_db(self, db: sqlite3.Connection, campaign_id: str, kind: str, actor_id: str) -> dict[str, Any]:
        if kind in {"character", "npc"}:
            return self.e._get_actor_db(db, campaign_id, kind, actor_id)
        if kind == "faction":
            return self.e._get_faction_db(db, campaign_id, actor_id)
        raise ValueError("invalid actor_kind")

    def _case_db(self, db: sqlite3.Connection, campaign_id: str, case_id: str) -> dict[str, Any]:
        row = db.execute("SELECT * FROM justice_cases WHERE campaign_id=? AND id=?", (campaign_id, case_id)).fetchone()
        if not row:
            raise KeyError(f"unknown justice case: {case_id}")
        out = dict(row)
        out["disposition"] = self.e._loads(out.pop("disposition_json"))
        out["state"] = self.e._loads(out.pop("state_json"))
        return out

    @staticmethod
    def _ability_modifier(actor: Mapping[str, Any], ability: str) -> int:
        abilities = actor.get("abilities") if isinstance(actor.get("abilities"), Mapping) else {}
        raw = abilities.get(ability, 10)
        try:
            score = int(raw)
        except (TypeError, ValueError):
            score = 10
        return max(-5, min(10, (score - 10) // 2))

    def _assert_offender_principal(self, case: Mapping[str, Any], actor_kind: str, actor_id: str) -> None:
        if case["offender_kind"] != actor_kind or case["offender_id"] != actor_id:
            raise PermissionError("justice operation is offender-scoped")

    def _assert_at_case_location(self, db: sqlite3.Connection, campaign_id: str, case: Mapping[str, Any]) -> None:
        if case["offender_kind"] == "faction":
            return
        actor = self._actor_db(db, campaign_id, str(case["offender_kind"]), str(case["offender_id"]))
        if str(actor.get("location") or "") != str(case["location_id"]):
            raise ValueError("offender is not at the case jurisdiction")

    def _write_case(self, db: sqlite3.Connection, campaign_id: str, case_id: str, *, status: str | None = None, disposition: Mapping[str, Any] | None = None, state: Mapping[str, Any] | None = None, revision: int, closed: bool = False) -> dict[str, Any]:
        prior = self._case_db(db, campaign_id, case_id)
        new_status = status if status is not None else str(prior["status"])
        if new_status not in self._CASE_STATUSES:
            raise ValueError("invalid justice case status")
        new_disposition = dict(prior["disposition"] if disposition is None else disposition)
        new_state = dict(prior["state"] if state is None else state)
        db.execute("UPDATE justice_cases SET status=?,disposition_json=?,state_json=?,closed_world_time=?,revision=?,updated_at=? WHERE campaign_id=? AND id=?", (new_status, self.e._dumps(new_disposition), self.e._dumps(new_state), self._world_time_db(db, campaign_id) if closed else prior["closed_world_time"], revision, self.e._now(), campaign_id, case_id))
        return self._case_db(db, campaign_id, case_id)

    def _world_time_db(self, db: sqlite3.Connection, campaign_id: str) -> str:
        return str(self._campaign_db(db, campaign_id)["world_time"])

    def _set_custody(self, db: sqlite3.Connection, campaign_id: str, case: Mapping[str, Any], *, kind: str, ends_at: str | None, revision: int) -> None:
        if case["offender_kind"] == "faction":
            raise ValueError("factions cannot be held in personal custody")
        db.execute("INSERT INTO justice_custody(campaign_id,case_id,actor_kind,actor_id,location_id,custody_kind,begins_world_time,ends_world_time,released_world_time,revision) VALUES(?,?,?,?,?,?,?,?,NULL,?) ON CONFLICT(campaign_id,case_id) DO UPDATE SET custody_kind=excluded.custody_kind,ends_world_time=excluded.ends_world_time,released_world_time=NULL,revision=excluded.revision", (campaign_id, case["id"], case["offender_kind"], case["offender_id"], case["location_id"], kind, self._world_time_db(db, campaign_id), ends_at, revision))

    def _release_custody(self, db: sqlite3.Connection, campaign_id: str, case_id: str, *, revision: int) -> None:
        db.execute("UPDATE justice_custody SET released_world_time=?,revision=? WHERE campaign_id=? AND case_id=? AND released_world_time IS NULL", (self._world_time_db(db, campaign_id), revision, campaign_id, case_id))

    def _custody_active(self, db: sqlite3.Connection, campaign_id: str, case_id: str) -> bool:
        row = db.execute("SELECT ends_world_time FROM justice_custody WHERE campaign_id=? AND case_id=? AND released_world_time IS NULL", (campaign_id, case_id)).fetchone()
        if not row:
            return False
        ends_at = row["ends_world_time"]
        return ends_at is None or datetime.fromisoformat(str(ends_at)) > datetime.fromisoformat(self._world_time_db(db, campaign_id))

    def _configure_policy_db(self, db: sqlite3.Connection, campaign_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        location_id = self._id(data["location_id"], "location_id")
        self._jurisdiction_db(db, campaign_id, location_id)
        policy = self.validate_policy(data["policy"])
        db.execute("INSERT INTO justice_jurisdiction_policies(campaign_id,location_id,policy_json,revision,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(campaign_id,location_id) DO UPDATE SET policy_json=excluded.policy_json,revision=excluded.revision,updated_at=excluded.updated_at", (campaign_id, location_id, self.e._dumps(policy), revision, self.e._now()))
        return {"location_id": location_id, "policy": policy}

    def _configure_violence_policy_db(self, db: sqlite3.Connection, campaign_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        location_id = self._id(data["location_id"], "location_id")
        self._jurisdiction_db(db, campaign_id, location_id)
        policy = self.validate_violence_policy(data["policy"])
        for npc_id in policy["protected_npc_ids"] + policy["excluded_npc_ids"]:
            if not db.execute(
                "SELECT 1 FROM npcs WHERE campaign_id=? AND id=?",
                (campaign_id, npc_id),
            ).fetchone():
                raise KeyError(f"unknown violence policy npc: {npc_id}")
        for faction_id in policy["protected_faction_ids"] + policy["excluded_faction_ids"]:
            if not db.execute(
                "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
                (campaign_id, faction_id),
            ).fetchone():
                raise KeyError(f"unknown violence policy faction: {faction_id}")
        db.execute(
            """INSERT INTO justice_violence_reporting_policies(
                   campaign_id,location_id,policy_json,revision,updated_at
               ) VALUES(?,?,?,?,?)
               ON CONFLICT(campaign_id,location_id) DO UPDATE SET
                   policy_json=excluded.policy_json,
                   revision=excluded.revision,
                   updated_at=excluded.updated_at""",
            (campaign_id, location_id, self.e._dumps(policy), revision, self.e._now()),
        )
        return {"location_id": location_id, "policy": policy}

    def _open_case_db(self, db: sqlite3.Connection, campaign_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case_id = self._id(data["case_id"], "case_id")
        if db.execute("SELECT 1 FROM justice_cases WHERE campaign_id=? AND id=?", (campaign_id, case_id)).fetchone():
            raise ValueError("justice case already exists")
        crime_id = self._id(data["source_crime_id"], "source_crime_id")
        crime = db.execute("SELECT * FROM crimes WHERE campaign_id=? AND id=?", (campaign_id, crime_id)).fetchone()
        if not crime:
            raise KeyError(f"unknown crime: {crime_id}")
        location_id = self._id(data.get("location_id", crime["jurisdiction"]), "location_id")
        if location_id != str(crime["jurisdiction"]):
            raise ValueError("case jurisdiction must match source crime")
        jurisdiction = self._jurisdiction_db(db, campaign_id, location_id)
        self._policy_db(db, campaign_id, location_id)
        kind, actor_id = str(crime["offender_kind"]), self._id(crime["offender_id"], "offender_id")
        if kind not in self._ACTOR_KINDS:
            raise ValueError("crime offender cannot be tried by justice kernel")
        self._actor_db(db, campaign_id, kind, actor_id)
        evidence = self._finite(crime["evidence"], "crime evidence", minimum=0, maximum=1)
        # Canonical crimes permit an unbounded non-negative severity scale
        # (for example, existing world-system coverage uses 3). Evidence is a
        # separate confidence score and intentionally remains 0..1.
        severity = self._finite(crime["severity"], "crime severity", minimum=0, maximum=math.inf)
        db.execute("INSERT INTO justice_cases(campaign_id,id,location_id,authority_faction_id,offender_kind,offender_id,source_crime_id,offense,severity,evidence,status,opened_world_time,revision,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?, 'open',?,?,?)", (campaign_id, case_id, location_id, jurisdiction["authority_faction_id"], kind, actor_id, crime_id, str(crime["offense"])[:500], severity, evidence, self._world_time_db(db, campaign_id), revision, self.e._now()))
        return self._case_db(db, campaign_id, case_id)

    @staticmethod
    def _intake_case_id(campaign_id: str, crime_id: str) -> str:
        """Return a stable, collision-resistant case identifier for one crime."""
        digest = hashlib.sha256(
            f"{campaign_id}\x00{crime_id}".encode()
        ).hexdigest()
        return f"justice:intake:{digest}"

    def _has_valid_witness_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        witnesses_json: Any,
        *,
        offender_id: str,
        jurisdiction_id: str,
    ) -> bool:
        """Accept only a distinct, living witness present at the crime scene.

        A witness is a detection signal, not public evidence to copy into a
        case or event.  The canonical crime remains the sole witness ledger.
        Witness ids are intentionally untyped in the existing crime contract,
        so an id equal to the offender is rejected across actor tables.  This
        avoids treating a duplicated cross-kind id as a way to self-witness.
        """
        try:
            witnesses = self.e._loads(str(witnesses_json or "[]"))
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        if not isinstance(witnesses, list):
            return False
        for raw_witness_id in witnesses:
            if not isinstance(raw_witness_id, str):
                continue
            try:
                witness_id = self._id(raw_witness_id, "witness_id")
            except ValueError:
                continue
            if witness_id == offender_id:
                continue
            for table in ("characters", "npcs"):
                if db.execute(
                    f"""SELECT 1 FROM {table}
                        WHERE campaign_id=? AND id=? AND location=?
                          AND status='alive' AND hp>0
                        LIMIT 1""",
                    (campaign_id, witness_id, jurisdiction_id),
                ).fetchone():
                    return True
        return False

    def record_combat_outcome_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        *,
        revision: int,
        public_actor_kind: str,
        public_actor_id: str,
        victim_kind: str,
        victim_id: str,
        damage: Mapping[str, Any],
        combat_id: str | None,
        source_kind: str,
        source_id: str,
    ) -> dict[str, Any] | None:
        """Turn one authoritative player damage receipt into an allegation.

        Damage is legally neutral by default.  A record is produced only when a
        trusted, explicit jurisdiction policy protects the victim and does not
        exclude them.  This method does not find guilt, arrest an offender, or
        invent witnesses from general co-location.
        """
        campaign_id = self._id(campaign_id, "campaign_id")
        offender_id = self._id(public_actor_id, "public_actor_id")
        victim_id = self._id(victim_id, "victim_id")
        if public_actor_kind != "character" or victim_kind != "npc" or offender_id == victim_id:
            return None
        if source_kind not in self._COMBAT_SOURCE_KINDS:
            raise ValueError("unsupported combat outcome source")
        source_id = self._id(source_id, "source_id")
        combat_id = self._id(combat_id, "combat_id") if combat_id is not None else None
        offender = self._actor_db(db, campaign_id, "character", offender_id)
        victim = self._actor_db(db, campaign_id, "npc", victim_id)
        location_id = self._id(offender.get("location"), "combat jurisdiction")
        if location_id != str(victim.get("location") or ""):
            return None
        # The common path must be a strict no-op before interpreting a damage
        # receipt or requiring a particular post-damage actor state.  Otherwise
        # an absent policy could make an unrelated valid reaction roll back.
        policy = self._violence_policy_db(db, campaign_id, location_id)
        if not policy or not policy["enabled"]:
            return None
        victim_faction_id = str(victim.get("faction_id") or "")
        if (
            victim_id in set(policy["excluded_npc_ids"])
            or (victim_faction_id and victim_faction_id in set(policy["excluded_faction_ids"]))
        ):
            return None
        protected = bool(
            policy["protect_all_npcs"]
            or victim_id in set(policy["protected_npc_ids"])
            or (victim_faction_id and victim_faction_id in set(policy["protected_faction_ids"]))
        )
        if not protected:
            return None

        if not isinstance(damage, Mapping):
            raise ValueError("combat damage receipt must be an object")
        try:
            applied_total = int(damage["applied_total"])
            old_hp = int(damage["old_hp"])
            new_hp = int(damage["new_hp"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("combat damage receipt is malformed") from exc
        if applied_total <= 0 or old_hp <= 0:
            return None
        if new_hp < 0 or new_hp > old_hp:
            raise ValueError("combat damage receipt has invalid hit points")
        fatal = bool(damage.get("died"))
        persisted_status = str(victim.get("status") or "alive")
        if int(victim.get("hp", -1)) != new_hp:
            raise ValueError("combat damage receipt does not match persisted victim state")
        if fatal:
            if new_hp != 0 or persisted_status != "dead":
                raise ValueError("fatal combat receipt does not match persisted victim death")
        elif persisted_status != "alive":
            # Missing or already-dead NPC state is not a reportable fresh
            # assault.  Canonical callers admit only a living target.
            return None

        participants: list[Mapping[str, Any]] = []
        if combat_id is not None:
            combat = self.e._get_combat_db(db, campaign_id, combat_id)
            if str(combat.get("location") or "") != location_id:
                raise ValueError("combat outcome jurisdiction does not match combat")
            participants = [item for item in combat.get("participants", []) if isinstance(item, Mapping)]
            participant_keys = {
                (str(item.get("kind") or ""), str(item.get("id") or ""))
                for item in participants
            }
            if ("character", offender_id) not in participant_keys or ("npc", victim_id) not in participant_keys:
                raise ValueError("combat outcome actors are not combat participants")

        witness_ids: set[str] = set()
        if not fatal and str(victim.get("status") or "alive") == "alive" and int(victim.get("hp", 0)) > 0:
            witness_ids.add(victim_id)
        for participant in participants:
            kind = str(participant.get("kind") or "")
            actor_id = str(participant.get("id") or "")
            if kind not in {"character", "npc"} or actor_id in {offender_id, victim_id}:
                continue
            actor = self._actor_db(db, campaign_id, kind, self._id(actor_id, "combat witness_id"))
            if (
                str(actor.get("location") or "") == location_id
                and str(actor.get("status") or "alive") == "alive"
                and int(actor.get("hp", 0)) > 0
            ):
                witness_ids.add(actor_id)

        offense = "homicide" if fatal else "assault"
        severity = float(policy["homicide_severity"] if fatal else policy["assault_severity"])
        evidence = float(policy["evidence_confidence"])
        digest = hashlib.sha256(
            "\x00".join((
                campaign_id, str(revision), source_kind, source_id,
                "character", offender_id, "npc", victim_id,
            )).encode("utf-8")
        ).hexdigest()
        crime_id = f"justice:violence:{digest}"
        metadata = {
            "contract": "justice.combat-violence.v1",
            "source_kind": source_kind,
            "source_id": source_id,
            "source_revision": int(revision),
            "combat_id": combat_id,
            "victim_kind": "npc",
            "victim_id": victim_id,
            "applied_damage": applied_total,
            "old_hp": old_hp,
            "new_hp": new_hp,
            "fatal": fatal,
        }
        witnesses = sorted(witness_ids)
        bounty = max(0.0, severity * max(0.1, evidence) * 10.0)
        existing = db.execute(
            "SELECT * FROM crimes WHERE campaign_id=? AND id=?",
            (campaign_id, crime_id),
        ).fetchone()
        if existing is not None:
            exact = bool(
                str(existing["offender_kind"]) == "character"
                and str(existing["offender_id"]) == offender_id
                and str(existing["jurisdiction"]) == location_id
                and str(existing["offense"]) == offense
                and float(existing["severity"]) == severity
                and float(existing["evidence"]) == evidence
                and self.e._loads(str(existing["witnesses_json"])) == witnesses
                and float(existing["bounty"]) == bounty
                and self.e._loads(str(existing["metadata_json"])) == metadata
            )
            if not exact:
                raise ValueError("JUSTICE_COMBAT_CRIME_ID_CONFLICT")
            return {
                "crime_id": crime_id,
                "offense": offense,
                "severity": severity,
                "fatal": fatal,
                "idempotent_replay": True,
            }

        db.execute(
            """INSERT INTO crimes(
                   campaign_id,id,offender_kind,offender_id,jurisdiction,offense,
                   severity,evidence,witnesses_json,bounty,status,metadata_json,
                   world_time,updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,'open',?,?,?)""",
            (
                campaign_id, crime_id, "character", offender_id, location_id,
                offense, severity, evidence, self.e._dumps(witnesses), bounty,
                self.e._dumps(metadata), self._world_time_db(db, campaign_id),
                self.e._now(),
            ),
        )
        crime = db.execute(
            "SELECT * FROM crimes WHERE campaign_id=? AND id=?",
            (campaign_id, crime_id),
        ).fetchone()
        if db.execute(
            "SELECT 1 FROM justice_jurisdiction_policies WHERE campaign_id=? AND location_id=?",
            (campaign_id, location_id),
        ).fetchone():
            try:
                self._intake_crime_db(db, campaign_id, crime, revision=revision)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError, OverflowError):
                # A malformed historical case policy must not roll back the
                # already-authoritative damage or its durable allegation.
                pass
        return {
            "crime_id": crime_id,
            "offense": offense,
            "severity": severity,
            "fatal": fatal,
            "idempotent_replay": False,
        }

    def _intake_crime_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        crime: sqlite3.Row,
        *,
        revision: int,
    ) -> dict[str, Any] | None:
        """Open one eligible canonical crime as a case, or stand down safely.

        This is intentionally narrower than ``_open_case_db``: player or world
        authored crimes need a local report/detection and policy-grade positive
        evidence before the simulation may create a case.  It never arrests,
        adjudicates, sentences, or changes the source crime.
        """
        crime_id = self._id(crime["id"], "crime_id")
        if db.execute(
            "SELECT 1 FROM justice_cases WHERE campaign_id=? AND source_crime_id=? LIMIT 1",
            (campaign_id, crime_id),
        ).fetchone():
            return None
        location_id = self._id(crime["jurisdiction"], "crime jurisdiction")
        jurisdiction = self._jurisdiction_db(db, campaign_id, location_id)
        # Do not rely only on the FK: a malformed historical row must not make
        # the simulation transaction fail while it is being safely skipped.
        authority_id = self._id(jurisdiction["authority_faction_id"], "authority_faction_id")
        self._actor_db(db, campaign_id, "faction", authority_id)
        policy = self._policy_db(db, campaign_id, location_id)

        offender_kind = str(crime["offender_kind"])
        offender_id = self._id(crime["offender_id"], "offender_id")
        if offender_kind not in self._ACTOR_KINDS:
            return None
        self._actor_db(db, campaign_id, offender_kind, offender_id)
        offense = crime["offense"]
        if not isinstance(offense, str) or not offense.strip():
            return None
        status = str(crime["status"])
        detected = status in {"reported", "investigated"} or self._has_valid_witness_db(
            db,
            campaign_id,
            crime["witnesses_json"],
            offender_id=offender_id,
            jurisdiction_id=location_id,
        )
        if not detected:
            return None
        evidence = self._finite(crime["evidence"], "crime evidence", minimum=0, maximum=1)
        if evidence <= 0 or evidence < float(policy["evidence_threshold"]):
            return None
        self._finite(crime["severity"], "crime severity", minimum=0, maximum=math.inf)

        case_id = self._intake_case_id(campaign_id, crime_id)
        # A pre-existing stable ID from another source is a practically
        # impossible hash collision, but it is still a safe stand-down rather
        # than an opportunity to overwrite or duplicate a lawful case.
        existing = db.execute(
            "SELECT source_crime_id FROM justice_cases WHERE campaign_id=? AND id=?",
            (campaign_id, case_id),
        ).fetchone()
        if existing:
            return None
        case = self._open_case_db(
            db,
            campaign_id,
            {"case_id": case_id, "source_crime_id": crime_id, "location_id": location_id},
            revision,
        )
        # Keep this audit event private and system-scoped.  In particular, do
        # not copy witnesses, policy details, or any detection mechanics out
        # of the canonical crime record.
        self.e._insert_event(
            db,
            campaign_id,
            revision,
            "justice_case_intake",
            "A reported or detected crime entered the justice case workflow.",
            region=location_id,
            target_id=case_id,
            payload={"case_id": case_id, "source_crime_id": crime_id, "location_id": location_id},
            sensitivity="PRIVATE",
            scope_type="SYSTEM",
        )
        return case

    def intake_crimes_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        *,
        revision: int,
        max_examined: int | None = None,
        max_created: int | None = None,
    ) -> dict[str, int | bool]:
        """Boundedly bridge canonical crimes into open cases inside a sim txn.

        ``revision`` belongs to the caller's simulation transaction.  This
        method intentionally owns neither a campaign clock nor a revision and
        has no enforcement side effects beyond creating eligible open cases.
        """
        examined_limit = self.MAX_CRIME_INTAKE_EXAMINED if max_examined is None else int(max_examined)
        created_limit = self.MAX_CRIME_INTAKE_CREATED if max_created is None else int(max_created)
        if examined_limit < 0 or created_limit < 0:
            raise ValueError("justice intake limits must be non-negative")
        # The overwhelming common case is a world without a justice system.
        # Avoid touching the (potentially very large) crimes history unless a
        # policy is attached to a real jurisdiction in this campaign.  A stale
        # policy or a stale jurisdiction alone is not sufficient to activate
        # simulation intake.
        configured = db.execute(
            """SELECT 1
                 FROM justice_jurisdiction_policies AS policy
                 INNER JOIN politics_jurisdictions AS jurisdiction
                   ON jurisdiction.campaign_id=policy.campaign_id
                  AND jurisdiction.location_id=policy.location_id
                WHERE policy.campaign_id=?
                LIMIT 1""",
            (campaign_id,),
        ).fetchone()
        if configured is None:
            return {"examined": 0, "created": 0, "skipped": 0, "deferred": False}
        cursor = db.execute(
            "SELECT last_world_time,last_crime_id FROM justice_crime_intake_cursors WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        last_world_time = str(cursor["last_world_time"]) if cursor else ""
        last_crime_id = str(cursor["last_crime_id"]) if cursor else ""

        def _rows_after(world_time: str, crime_id: str) -> list[sqlite3.Row]:
            return db.execute(
                """SELECT * FROM crimes AS crime
                   WHERE crime.campaign_id=?
                     AND NOT EXISTS(
                         SELECT 1 FROM justice_cases AS existing
                         WHERE existing.campaign_id=crime.campaign_id
                           AND existing.source_crime_id=crime.id
                     )
                     AND (
                         crime.world_time>? OR (crime.world_time=? AND crime.id>?)
                     )
                   ORDER BY crime.world_time,crime.id
                   LIMIT ?""",
                (campaign_id, world_time, world_time, crime_id, examined_limit),
            ).fetchall()

        rows = _rows_after(last_world_time, last_crime_id)
        if not rows and (last_world_time or last_crime_id):
            # A completed pass starts a deterministic new pass.  We retain no
            # rejection ledger, so an authored status/evidence correction can
            # become eligible the next time its circular position is reached.
            rows = _rows_after("", "")
        result: dict[str, int | bool] = {
            "examined": 0,
            "created": 0,
            "skipped": 0,
            "deferred": False,
        }
        for crime in rows:
            if int(result["created"]) >= created_limit:
                result["deferred"] = True
                break
            result["examined"] = int(result["examined"]) + 1
            try:
                case = self._intake_crime_db(db, campaign_id, crime, revision=revision)
            except (KeyError, TypeError, ValueError, json.JSONDecodeError, OverflowError):
                # Historical or externally-written malformed records are not a
                # reason to abort unrelated world advancement.
                result["skipped"] = int(result["skipped"]) + 1
            else:
                if case is None:
                    result["skipped"] = int(result["skipped"]) + 1
                else:
                    result["created"] = int(result["created"]) + 1
            # Persist every examined position—not only successful cases—so a
            # malformed or presently ineligible prefix cannot starve later
            # records.  This uses the caller's transaction and no revision.
            db.execute(
                """INSERT INTO justice_crime_intake_cursors(
                       campaign_id,last_world_time,last_crime_id,updated_at
                   ) VALUES(?,?,?,?)
                   ON CONFLICT(campaign_id) DO UPDATE SET
                       last_world_time=excluded.last_world_time,
                       last_crime_id=excluded.last_crime_id,
                       updated_at=excluded.updated_at""",
                (campaign_id, str(crime["world_time"]), str(crime["id"]), self.e._now()),
            )
        if len(rows) >= examined_limit > 0:
            result["deferred"] = True
        return result

    def _surrender_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        self._assert_offender_principal(case, actor_kind, actor_id)
        if case["status"] not in {"open", "fugitive"}:
            raise ValueError("case cannot be surrendered in its current status")
        self._assert_at_case_location(db, campaign_id, case)
        self._set_custody(db, campaign_id, case, kind="surrender", ends_at=None, revision=revision)
        return self._write_case(db, campaign_id, case["id"], status="surrendered", revision=revision)

    def _arrest_db(self, db: sqlite3.Connection, campaign_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        if case["status"] not in {"open", "fugitive"}:
            raise ValueError("case cannot be arrested in its current status")
        policy = self._policy_db(db, campaign_id, str(case["location_id"]))
        if float(case["evidence"]) < float(policy["evidence_threshold"]):
            raise ValueError("evidence threshold not met")
        self._assert_at_case_location(db, campaign_id, case)
        if case["offender_kind"] == "faction":
            raise ValueError("factions cannot be arrested")
        actor = self._actor_db(db, campaign_id, str(case["offender_kind"]), str(case["offender_id"]))
        check = self.e._resolve_check_db(db, campaign_id, self._ability_modifier(actor, "dex"), int(policy["arrest_dc"]), "normal", namespace=f"justice:arrest:{case['id']}")
        if not check["success"]:
            return {"case": case, "arrested": False, "check": check}
        self._set_custody(db, campaign_id, case, kind="arrest", ends_at=None, revision=revision)
        return {"case": self._write_case(db, campaign_id, case["id"], status="arrested", revision=revision), "arrested": True, "check": check}

    def _negotiate_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        self._assert_offender_principal(case, actor_kind, actor_id)
        if case["status"] not in {"open", "surrendered", "arrested"}:
            raise ValueError("case cannot be negotiated in its current status")
        policy = self._policy_db(db, campaign_id, str(case["location_id"]))
        amount = self._finite(data["restitution_amount"], "restitution_amount", minimum=0, maximum=float(policy["max_restitution"]))
        if actor_kind == "faction":
            modifier = 0
        else:
            modifier = self._ability_modifier(self._actor_db(db, campaign_id, actor_kind, actor_id), "cha")
        check = self.e._resolve_check_db(db, campaign_id, modifier, int(policy["negotiate_dc"]), "normal", namespace=f"justice:negotiate:{case['id']}")
        state = dict(case["state"])
        state["negotiation"] = {"accepted": bool(check["success"]), "restitution_amount": amount if check["success"] else None, "check": check}
        return {"case": self._write_case(db, campaign_id, case["id"], state=state, revision=revision), "accepted": bool(check["success"]), "check": check}

    def _negotiate_public_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        """Negotiate with a server-derived offer; players cannot set restitution."""
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        self._assert_offender_principal(case, actor_kind, actor_id)
        policy = self._policy_db(db, campaign_id, str(case["location_id"]))
        # A stable severity-derived offer is intentionally conservative and
        # bounded by the jurisdiction policy.  The player supplies no outcome,
        # amount, duration, disposition, or roll.
        amount = min(float(policy["max_restitution"]), max(0.0, float(case["severity"]) * 10.0))
        result = self._negotiate_db(db, campaign_id, actor_kind, actor_id, {"case_id": case["id"], "restitution_amount": amount}, revision)
        # An accepted server settlement must be payable through public comply,
        # not stranded awaiting an unavailable administrative judge call. The
        # existing evidence/policy gate still owns adjudication; the player
        # neither selects a sentence nor supplies its amount.
        if result["accepted"] and float(case["evidence"]) >= float(policy["evidence_threshold"]):
            result["case"] = self._adjudicate_db(
                db, campaign_id, {"case_id": case["id"], "disposition": {
                    "kind": "restitution", "amount": amount,
                }}, revision,
            )
        return result

    def _attempt_escape_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        self._assert_offender_principal(case, actor_kind, actor_id)
        if not self._custody_active(db, campaign_id, str(case["id"])):
            raise ValueError("escape requires active custody")
        policy = self._policy_db(db, campaign_id, str(case["location_id"]))
        modifier = self._ability_modifier(self._actor_db(db, campaign_id, actor_kind, actor_id), "dex")
        check = self.e._resolve_check_db(db, campaign_id, modifier, int(policy["escape_dc"]), "normal", namespace=f"justice:escape:{case['id']}")
        if check["success"]:
            self._release_custody(db, campaign_id, str(case["id"]), revision=revision)
            return {"case": self._write_case(db, campaign_id, str(case["id"]), status="fugitive", revision=revision), "escaped": True, "check": check}
        return {"case": case, "escaped": False, "check": check}

    def _attempt_conceal_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        self._assert_offender_principal(case, actor_kind, actor_id)
        if actor_kind == "faction" or case["status"] not in {"open", "fugitive"}:
            raise ValueError("case cannot be concealed in its current status")
        policy = self._policy_db(db, campaign_id, str(case["location_id"]))
        modifier = self._ability_modifier(self._actor_db(db, campaign_id, actor_kind, actor_id), "dex")
        check = self.e._resolve_check_db(db, campaign_id, modifier, int(policy["conceal_dc"]), "normal", namespace=f"justice:conceal:{case['id']}")
        state = dict(case["state"])
        state["concealment"] = {"active": bool(check["success"]), "check": check}
        return {"case": self._write_case(db, campaign_id, str(case["id"]), state=state, revision=revision), "concealed": bool(check["success"]), "check": check}

    def _adjudicate_db(self, db: sqlite3.Connection, campaign_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        if case["status"] not in {"open", "surrendered", "arrested"}:
            raise ValueError("case cannot be adjudicated in its current status")
        policy = self._policy_db(db, campaign_id, str(case["location_id"]))
        if float(case["evidence"]) < float(policy["evidence_threshold"]):
            raise ValueError("evidence threshold not met")
        disposition = data.get("disposition")
        if not isinstance(disposition, Mapping) or set(disposition) not in ({"kind", "amount"}, {"kind", "hours"}, {"kind", "days"}, {"kind", "destination_location_id"}):
            raise ValueError("invalid justice disposition")
        kind = str(disposition.get("kind") or "")
        if kind not in self._DISPOSITIONS:
            raise ValueError("invalid justice disposition")
        normalized: dict[str, Any] = {"kind": kind, "applied": False}
        if kind == "restitution":
            amount = self._finite(disposition.get("amount"), "restitution amount", minimum=0, maximum=float(policy["max_restitution"]))
            negotiation = case["state"].get("negotiation") if isinstance(case["state"].get("negotiation"), Mapping) else None
            if negotiation and negotiation.get("accepted") and amount > float(negotiation.get("restitution_amount") or 0):
                raise ValueError("adjudicated restitution exceeds accepted negotiation")
            normalized.update({"amount": amount, "currency_key": policy["currency_key"]})
        elif kind == "detention":
            if case["offender_kind"] == "faction": raise ValueError("factions cannot receive personal detention")
            normalized["hours"] = self._finite(disposition.get("hours"), "detention hours", minimum=0, maximum=float(policy["max_detention_hours"]))
        elif kind == "imprisonment":
            if case["offender_kind"] == "faction": raise ValueError("factions cannot receive imprisonment")
            normalized["days"] = self._finite(disposition.get("days"), "imprisonment days", minimum=0, maximum=float(policy["max_imprisonment_days"]))
        else:
            if not policy["allow_exile"] or case["offender_kind"] == "faction": raise ValueError("exile is not permitted")
            destination = self._id(disposition.get("destination_location_id"), "destination_location_id")
            if destination == case["location_id"] or not db.execute("SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, destination)).fetchone(): raise ValueError("invalid exile destination")
            normalized["destination_location_id"] = destination
        return self._write_case(db, campaign_id, str(case["id"]), status="adjudicated", disposition=normalized, revision=revision)

    def _comply_db(self, db: sqlite3.Connection, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> dict[str, Any]:
        case = self._case_db(db, campaign_id, self._id(data["case_id"], "case_id"))
        self._assert_offender_principal(case, actor_kind, actor_id)
        if case["status"] != "adjudicated" or bool(case["disposition"].get("applied")):
            raise ValueError("case has no pending disposition")
        d = dict(case["disposition"]); kind = d["kind"]
        now = datetime.fromisoformat(self._world_time_db(db, campaign_id))
        if kind == "restitution":
            EconomyKernel(self.e)._transfer_balance_db(db, campaign_id, actor_kind, actor_id, "faction", str(case["authority_faction_id"]), str(d["currency_key"]), float(d["amount"]))
            self._release_custody(db, campaign_id, str(case["id"]), revision=revision)
        elif kind in {"detention", "imprisonment"}:
            duration = timedelta(hours=float(d["hours"])) if kind == "detention" else timedelta(days=float(d["days"]))
            self._set_custody(db, campaign_id, case, kind=kind, ends_at=(now + duration).isoformat(), revision=revision)
        elif kind == "exile":
            table = self.e._actor_table(actor_kind)
            db.execute(f"UPDATE {table} SET location=?,updated_at=? WHERE campaign_id=? AND id=?", (d["destination_location_id"], self.e._now(), campaign_id, actor_id))
            self._release_custody(db, campaign_id, str(case["id"]), revision=revision)
        d["applied"] = True; d["applied_world_time"] = now.isoformat()
        return self._write_case(db, campaign_id, str(case["id"]), status="closed", disposition=d, revision=revision, closed=True)

    def _execute_db(self, db: sqlite3.Connection, operation: str, campaign_id: str, actor_kind: str, actor_id: str, data: dict[str, Any], revision: int) -> Any:
        if operation == "configure_jurisdiction_policy": return self._configure_policy_db(db, campaign_id, data, revision)
        if operation == "configure_violence_reporting_policy": return self._configure_violence_policy_db(db, campaign_id, data, revision)
        if operation == "open_case": return self._open_case_db(db, campaign_id, data, revision)
        if operation == "surrender": return self._surrender_db(db, campaign_id, actor_kind, actor_id, data, revision)
        if operation == "arrest": return self._arrest_db(db, campaign_id, data, revision)
        if operation == "negotiate": return self._negotiate_db(db, campaign_id, actor_kind, actor_id, data, revision)
        if operation == "negotiate_public": return self._negotiate_public_db(db, campaign_id, actor_kind, actor_id, data, revision)
        if operation == "attempt_escape": return self._attempt_escape_db(db, campaign_id, actor_kind, actor_id, data, revision)
        if operation == "attempt_conceal": return self._attempt_conceal_db(db, campaign_id, actor_kind, actor_id, data, revision)
        if operation == "adjudicate": return self._adjudicate_db(db, campaign_id, data, revision)
        if operation == "comply": return self._comply_db(db, campaign_id, actor_kind, actor_id, data, revision)
        raise ValueError("unknown justice operation")

    def dispatch(self, operation: str, campaign_id: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        operation = str(operation or "").strip().lower()
        data = dict(payload or {})
        if operation == "actor_projection":
            return self.actor_projection(campaign_id, actor_kind=str(data.get("actor_kind", "")), actor_id=str(data.get("actor_id", "")))
        actor_kind = str(data.pop("principal_kind", data.pop("actor_kind", ""))).lower()
        actor_id = self._id(data.pop("principal_id", data.pop("actor_id", "")), "principal_id")
        request_key = self._id(data.pop("request_key", ""), "request_key")
        if actor_kind not in self._ACTOR_KINDS | {"system"}: raise ValueError("invalid justice principal_kind")
        campaign_id = self._id(campaign_id, "campaign_id")
        with self.e._write_db() as db:
            campaign = self._campaign_db(db, campaign_id)
            digest = self._digest({"campaign_id": campaign_id, "operation": operation, "actor_kind": actor_kind, "actor_id": actor_id, "payload": data})
            prior = db.execute("SELECT request_digest,result_json FROM justice_action_receipts WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND request_key=?", (campaign_id, actor_kind, actor_id, request_key)).fetchone()
            if prior:
                if str(prior["request_digest"]) != digest: raise ValueError("JUSTICE_IDEMPOTENCY_CONFLICT")
                return {**self.e._loads(prior["result_json"]), "idempotent_replay": True}
            revision = self.e._next_revision(db, campaign_id)
            result = self._execute_db(db, operation, campaign_id, actor_kind, actor_id, data, revision)
            if not isinstance(result, dict): result = {"result": result}
            result = {**result, "campaign_id": campaign_id, "operation": operation, "revision": revision, "world_time": str(campaign["world_time"]), "idempotent_replay": False}
            db.execute("INSERT INTO justice_action_receipts(campaign_id,actor_kind,actor_id,request_key,operation,request_digest,result_json,revision,world_time,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", (campaign_id, actor_kind, actor_id, request_key, operation, digest, self.e._dumps(result), revision, str(campaign["world_time"]), self.e._now()))
            self.e._insert_event(db, campaign_id, revision, "justice_action", f"Justice action completed: {operation}", actor_id=actor_id, region=str(data.get("location_id") or "") or None, payload={"operation": operation, "principal_kind": actor_kind, "principal_id": actor_id}, world_time_override=str(campaign["world_time"]), sensitivity="PRIVATE", scope_type="GM")
            return result

    def actor_projection_db(self, db: sqlite3.Connection, campaign_id: str, *, actor_kind: str, actor_id: str) -> dict[str, Any]:
        if actor_kind not in self._ACTOR_KINDS: raise ValueError("invalid actor_kind")
        self._actor_db(db, campaign_id, actor_kind, actor_id)
        rows = db.execute(
            "SELECT id,location_id,offense,status,disposition_json,opened_world_time,closed_world_time "
            "FROM justice_cases WHERE campaign_id=? AND offender_kind=? AND offender_id=? "
            "ORDER BY opened_world_time DESC,id DESC LIMIT ?",
            (campaign_id, actor_kind, actor_id, self.MAX_PUBLIC_ACTOR_CASES + 1),
        ).fetchall()
        cases_truncated = len(rows) > self.MAX_PUBLIC_ACTOR_CASES
        rows = rows[: self.MAX_PUBLIC_ACTOR_CASES]
        cases = []
        for row in rows:
            case = dict(row); d = self.e._loads(case.pop("disposition_json"));
            # No private witnesses, enforcement capacities, check rolls, or policy details.
            case["disposition"] = {k: d[k] for k in ("kind", "amount", "currency_key", "hours", "days", "destination_location_id", "applied") if k in d}
            cases.append(case)
        return {
            "campaign_id": campaign_id,
            "actor": {"kind": actor_kind, "id": actor_id},
            "cases": cases,
            "cases_truncated": cases_truncated,
        }

    def actor_restrictions_db(self, db: sqlite3.Connection, campaign_id: str, *, actor_kind: str, actor_id: str) -> dict[str, Any]:
        """Small server-side hook for action-time/routing; never a player action."""
        if actor_kind not in {"character", "npc"}:
            return {"in_custody": False, "case_id": None, "ends_world_time": None}
        self._actor_db(db, campaign_id, actor_kind, actor_id)
        row = db.execute("SELECT case_id,ends_world_time FROM justice_custody WHERE campaign_id=? AND actor_kind=? AND actor_id=? AND released_world_time IS NULL ORDER BY begins_world_time DESC LIMIT 1", (campaign_id, actor_kind, actor_id)).fetchone()
        if not row:
            return {"in_custody": False, "case_id": None, "ends_world_time": None}
        ends_at = row["ends_world_time"]
        if ends_at is not None and datetime.fromisoformat(str(ends_at)) <= datetime.fromisoformat(self._world_time_db(db, campaign_id)):
            return {"in_custody": False, "case_id": str(row["case_id"]), "ends_world_time": str(ends_at)}
        return {"in_custody": True, "case_id": str(row["case_id"]), "ends_world_time": str(ends_at) if ends_at else None}

    def custody_authorization_db(self, db: sqlite3.Connection, campaign_id: str, *, actor_kind: str, actor_id: str, capability: str) -> dict[str, Any]:
        """Return a reusable central-routing admission decision for custody.

        Unknown capabilities fail closed while custody is active.  The router
        should invoke this before resolving an incompatible public action, then
        call ``assert_custody_authorized_db`` to make the rejection binding.
        """
        restriction = self.actor_restrictions_db(db, campaign_id, actor_kind=actor_kind, actor_id=actor_id)
        allowed = not restriction["in_custody"] or capability in self.CUSTODY_COMPATIBLE_CAPABILITIES
        return {"allowed": allowed, "reason_code": "ok" if allowed else "justice_custody_restricted", **restriction}

    def assert_custody_authorized_db(self, db: sqlite3.Connection, campaign_id: str, *, actor_kind: str, actor_id: str, capability: str) -> None:
        decision = self.custody_authorization_db(db, campaign_id, actor_kind=actor_kind, actor_id=actor_id, capability=capability)
        if not decision["allowed"]:
            raise PermissionError("justice custody restricts this action")

    def actor_restrictions(self, campaign_id: str, *, actor_kind: str, actor_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            return self.actor_restrictions_db(db, self._id(campaign_id, "campaign_id"), actor_kind=actor_kind, actor_id=self._id(actor_id, "actor_id"))

    def actor_projection(self, campaign_id: str, *, actor_kind: str, actor_id: str) -> dict[str, Any]:
        with self.e._db() as db:
            return self.actor_projection_db(db, self._id(campaign_id, "campaign_id"), actor_kind=actor_kind, actor_id=self._id(actor_id, "actor_id"))
