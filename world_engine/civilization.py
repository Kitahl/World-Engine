"""Durable civilization decisions over the existing domain authorities.

Policies are operator/authoring data. They are never accepted as player action
parameters. This module owns decision scheduling and receipts, not world assets.
All mutation methods use the caller's transaction and logical boundary time.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

CIVILIZATION_VERSION = "WECIV-1.0"
CIVILIZATION_SCHEMA_STAGE = 28
MAX_SCOPES_PER_BATCH = 64
MAX_CANDIDATES_PER_SCOPE = 16
MAX_POLICY_BYTES = 32_768
MAX_RECEIPT_BYTES = 131_072
MAX_BOUNDARIES = 8_784
DOMAINS = ("economy", "settlement", "society", "strategy", "research", "culture")

CIVILIZATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS civilization_scopes (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    domain TEXT NOT NULL CHECK(domain IN ('economy','settlement','society','strategy','research','culture')),
    faction_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    policy_digest TEXT NOT NULL,
    generation INTEGER NOT NULL DEFAULT 1 CHECK(generation > 0),
    cadence_minutes INTEGER NOT NULL CHECK(cadence_minutes BETWEEN 60 AND 525600),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    next_due_world_time TEXT NOT NULL,
    last_decision_world_time TEXT,
    created_world_time TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id,faction_id) REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_civilization_scope_due
    ON civilization_scopes(campaign_id,enabled,next_due_world_time,id);
CREATE TABLE IF NOT EXISTS civilization_decisions (
    campaign_id TEXT NOT NULL,
    decision_key TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    generation INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    policy_digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('executed','blocked','noop')),
    candidate_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY(campaign_id,decision_key),
    UNIQUE(campaign_id,scope_id,generation,world_time),
    FOREIGN KEY(campaign_id,scope_id) REFERENCES civilization_scopes(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_civilization_decision_scope
    ON civilization_decisions(campaign_id,scope_id,world_time);
"""


def _utc(value: datetime | str) -> datetime:
    when = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(when, datetime):
        raise ValueError("civilization time must be an ISO datetime")
    if when.tzinfo is None:
        raise ValueError("civilization time must include a timezone")
    return when.astimezone(timezone.utc)


def _json(value: Any, *, limit: int = MAX_RECEIPT_BYTES) -> str:
    result = json.dumps(value, sort_keys=True, ensure_ascii=False,
                        separators=(",", ":"), allow_nan=False)
    if len(result.encode("utf-8")) > limit:
        raise ValueError("civilization document exceeds its size bound")
    return result


class _BlockedResult(Exception):
    def __init__(self, result: dict[str, Any]):
        self.result = result


class CivilizationKernel:
    def __init__(self, engine):
        self.e = engine

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        self.e._execute_script_db(db, CIVILIZATION_SCHEMA)
        from .civilization_culture import CivilizationCultureKernel
        CivilizationCultureKernel(self.e).install_schema_db(db)

    def _id(self, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("civilization IDs must be strings")
        return self.e._clean_id(value)

    @staticmethod
    def _next_boundary(when: datetime, cadence: int) -> datetime:
        """Use the campaign calendar's absolute minute grid, not request tails."""
        origin = datetime(1, 1, 1, tzinfo=timezone.utc)
        minutes = int((when - origin).total_seconds() // 60)
        return origin + timedelta(minutes=(minutes // cadence + 1) * cadence)

    def configure_scope_db(
        self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any],
        *, revision: int, when: datetime,
    ) -> dict[str, Any]:
        db.execute("SAVEPOINT civilization_configuration")
        try:
            result = self._configure_scope_db(db, campaign_id, scope, revision=revision, when=when)
            db.execute("RELEASE SAVEPOINT civilization_configuration")
            return result
        except BaseException:
            db.execute("ROLLBACK TO SAVEPOINT civilization_configuration")
            db.execute("RELEASE SAVEPOINT civilization_configuration")
            raise

    def _configure_scope_db(
        self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any],
        *, revision: int, when: datetime,
    ) -> dict[str, Any]:
        """Install explicit policy; repeated identical configuration is inert.

        Changing a policy starts a new generation at the next cadence boundary.
        Disabling a scope does not cancel projects or confiscate committed assets.
        """
        campaign_id = self._id(campaign_id)
        when = _utc(when)
        allowed = {"id", "domain", "faction_id", "location_id", "policy",
                   "cadence_minutes", "enabled"}
        if not isinstance(scope, Mapping) or set(scope) - allowed:
            raise ValueError("unknown civilization scope fields")
        scope_id = self._id(scope.get("id"))
        faction_id = self._id(scope.get("faction_id"))
        location_id = self._id(scope.get("location_id"))
        domain = scope.get("domain")
        if domain not in DOMAINS:
            raise ValueError("unknown civilization decision domain")
        policy = scope.get("policy")
        if not isinstance(policy, Mapping):
            raise ValueError("civilization policy must be an object")
        policy_json = _json(dict(policy), limit=MAX_POLICY_BYTES)
        digest = hashlib.sha256(policy_json.encode("utf-8")).hexdigest()
        cadence = scope.get("cadence_minutes", 1440)
        if isinstance(cadence, bool) or not isinstance(cadence, int) or not 60 <= cadence <= 525600:
            raise ValueError("civilization cadence must be an integer between 60 and 525600 minutes")
        enabled = scope.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("civilization enabled must be a boolean")
        if domain == "economy" and enabled and db.execute(
            "SELECT 1 FROM civilization_scopes WHERE campaign_id=? AND domain='economy' "
            "AND location_id=? AND enabled=1 AND id<>? LIMIT 1",
            (campaign_id, location_id, scope_id),
        ).fetchone():
            raise ValueError("only one enabled economy scope may provision a settlement")
        if domain == "culture" and enabled and db.execute(
            "SELECT 1 FROM civilization_scopes WHERE campaign_id=? AND domain='culture' "
            "AND location_id=? AND enabled=1 AND id<>? LIMIT 1",
            (campaign_id, location_id, scope_id),
        ).fetchone():
            raise ValueError("only one enabled culture scope may update a settlement")
        for table, identifier in (("factions", faction_id), ("locations", location_id)):
            if not db.execute(f"SELECT 1 FROM {table} WHERE campaign_id=? AND id=?",
                              (campaign_id, identifier)).fetchone():
                raise ValueError(f"civilization scope references an unknown {table} record")
        old = db.execute("SELECT * FROM civilization_scopes WHERE campaign_id=? AND id=?",
                         (campaign_id, scope_id)).fetchone()
        identity = (domain, faction_id, location_id, digest, cadence, int(enabled))
        if old and tuple(old[key] for key in ("domain", "faction_id", "location_id",
                                             "policy_digest", "cadence_minutes", "enabled")) == identity:
            return {"status": "replayed", "scope_id": scope_id,
                    "generation": int(old["generation"]),
                    "next_due_world_time": old["next_due_world_time"]}
        generation = int(old["generation"]) + 1 if old else 1
        if old and old["domain"] == "economy":
            # Disabling the scope must restore demand even though it will no
            # longer execute. The Economy owner preserves the original rates.
            from .economy import EconomyKernel
            EconomyKernel(self.e).reconcile_civilization_market_demand_db(
                db, campaign_id, scope_id, old["location_id"], set()
            )
        next_due = self._next_boundary(when, cadence).isoformat()
        db.execute(
            """INSERT INTO civilization_scopes
               (campaign_id,id,domain,faction_id,location_id,policy_json,policy_digest,
                generation,cadence_minutes,enabled,next_due_world_time,
                last_decision_world_time,created_world_time,revision)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,?,?)
               ON CONFLICT(campaign_id,id) DO UPDATE SET domain=excluded.domain,
               faction_id=excluded.faction_id,location_id=excluded.location_id,
               policy_json=excluded.policy_json,policy_digest=excluded.policy_digest,
               generation=excluded.generation,cadence_minutes=excluded.cadence_minutes,
               enabled=excluded.enabled,next_due_world_time=excluded.next_due_world_time,
               last_decision_world_time=NULL,revision=excluded.revision""",
            (campaign_id, scope_id, domain, faction_id, location_id, policy_json,
             digest, generation, cadence, int(enabled), next_due,
             when.isoformat(), revision),
        )
        if domain == "economy":
            from .civilization_economy import CivilizationEconomyKernel
            CivilizationEconomyKernel(self.e).configure_db(db, campaign_id,
                {"id": scope_id, "domain": domain, "faction_id": faction_id,
                 "location_id": location_id, "policy": dict(policy)}, enabled=enabled)
        return {"status": "configured", "scope_id": scope_id, "generation": generation,
                "next_due_world_time": next_due}

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        return db.execute(
            "SELECT 1 FROM civilization_scopes WHERE campaign_id=? AND enabled=1 LIMIT 1",
            (campaign_id,),
        ).fetchone() is not None

    def due_boundaries_db(
        self, db: sqlite3.Connection, campaign_id: str,
        start: datetime, end: datetime,
    ) -> list[datetime]:
        start, end = _utc(start), _utc(end)
        if end <= start:
            return []
        # Cadence and next-due pairs avoid a per-person or per-tick world scan.
        rows = db.execute(
            """SELECT DISTINCT next_due_world_time,cadence_minutes
               FROM civilization_scopes WHERE campaign_id=? AND enabled=1
               AND next_due_world_time<=? ORDER BY next_due_world_time,cadence_minutes""",
            (campaign_id, end.isoformat()),
        ).fetchall()
        result: set[datetime] = set()
        for row in rows:
            due = _utc(row["next_due_world_time"])
            if due <= start:
                # Processing an overdue scope at a later time would fabricate
                # historical observations. Require a repair rather than skipping it.
                raise ValueError("CIVILIZATION_OVERDUE_SCOPE_REQUIRES_RECONCILIATION")
            step = timedelta(minutes=int(row["cadence_minutes"]))
            while due <= end:
                result.add(due)
                if len(result) > MAX_BOUNDARIES:
                    raise ValueError("CIVILIZATION_BOUNDARY_BUDGET_EXCEEDED")
                due += step
        return sorted(result)

    def next_boundary_db(self, db, campaign_id: str, start: datetime, end: datetime):
        """One indexed wake-up; newly created scopes are found during catch-up."""
        row = db.execute(
            "SELECT MIN(next_due_world_time) FROM civilization_scopes "
            "WHERE campaign_id=? AND enabled=1", (campaign_id,),
        ).fetchone()
        if not row or row[0] is None:
            return None
        due = _utc(row[0])
        if due <= _utc(start):
            raise ValueError("CIVILIZATION_OVERDUE_SCOPE_REQUIRES_RECONCILIATION")
        return due if due <= _utc(end) else None

    def _adapter(self, domain: str):
        if domain in {"settlement", "strategy"}:
            from .civilization_adapters import CivilizationRoutingAdapter
            return CivilizationRoutingAdapter(self.e, domain)
        if domain == "economy":
            from .civilization_economy import CivilizationEconomyKernel
            return CivilizationEconomyKernel(self.e)
        if domain == "society":
            from .civilization_society import CivilizationSocietyKernel
            return CivilizationSocietyKernel(self.e)
        if domain == "research":
            from .civilization_development import CivilizationDevelopmentKernel
            return CivilizationDevelopmentKernel(self.e)
        if domain == "culture":
            from .civilization_culture import CivilizationCultureKernel
            return CivilizationCultureKernel(self.e)
        raise ValueError("unknown civilization adapter")

    def _authority_db(self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any]) -> None:
        control = db.execute(
            """SELECT controller_faction_id,control,occupation_state
               FROM politics_territorial_control WHERE campaign_id=? AND location_id=?""",
            (campaign_id, scope["location_id"]),
        ).fetchone()
        if (not control or control["controller_faction_id"] != scope["faction_id"]
                or control["occupation_state"] == "contested" or float(control["control"]) <= 0):
            raise PermissionError("civilization scope lacks effective local authority")

    @staticmethod
    def _candidates(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list) or len(value) > MAX_CANDIDATES_PER_SCOPE:
            raise ValueError("civilization candidate batch exceeds its contract")
        output = []
        seen: set[str] = set()
        for raw in value:
            if not isinstance(raw, Mapping) or set(raw) != {"id", "kind", "score", "evidence", "arguments"}:
                raise ValueError("civilization candidate fields do not match the contract")
            candidate = dict(raw)
            for key in ("id", "kind"):
                if not isinstance(candidate[key], str) or not 1 <= len(candidate[key]) <= 200:
                    raise ValueError("civilization candidate identifiers are invalid")
            score = candidate["score"]
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1e12:
                raise ValueError("civilization candidate score must be finite and bounded")
            if not isinstance(candidate["arguments"], Mapping) or not isinstance(candidate["evidence"], list):
                raise ValueError("civilization candidate arguments/evidence are invalid")
            if len(candidate["evidence"]) > 32 or candidate["id"] in seen:
                raise ValueError("civilization candidate evidence/identity exceeds its contract")
            seen.add(candidate["id"])
            _json(candidate, limit=MAX_POLICY_BYTES)
            output.append(candidate)
        return sorted(output, key=lambda item: (-item["score"], item["kind"], item["id"]))

    def step_db(
        self, db: sqlite3.Connection, campaign_id: str, revision: int,
        when: datetime, *, emit: Callable[..., Any] | None = None,
        max_scopes: int = MAX_SCOPES_PER_BATCH,
    ) -> dict[str, Any]:
        when = _utc(when)
        if isinstance(max_scopes, bool) or not isinstance(max_scopes, int) or not 1 <= max_scopes <= MAX_SCOPES_PER_BATCH:
            raise ValueError("civilization scope batch must be 1..64")
        rows = db.execute(
            """SELECT * FROM civilization_scopes WHERE campaign_id=? AND enabled=1
               AND next_due_world_time<=?
               ORDER BY next_due_world_time,
                 CASE domain WHEN 'economy' THEN 0 WHEN 'settlement' THEN 1
                 WHEN 'society' THEN 2 WHEN 'strategy' THEN 3 WHEN 'research' THEN 4 ELSE 5 END,id
               LIMIT ?""",
            (campaign_id, when.isoformat(), max_scopes),
        ).fetchall()
        tally = {"scopes_examined": 0, "candidates": 0, "elected": 0,
                 "executed": 0, "blocked": 0, "noop": 0, "replayed": 0}
        if any(row["domain"] == "culture" for row in rows):
            # Persistent immutable boundary inputs are shared across scope
            # batches. Preparation is deliberately outside pure proposals.
            self._adapter("culture").prepare_boundary_db(db, campaign_id, when)
        for row in rows:
            due = _utc(row["next_due_world_time"])
            if due != when:
                raise ValueError("CIVILIZATION_OVERDUE_SCOPE_REQUIRES_RECONCILIATION")
            tally["scopes_examined"] += 1
            key_payload = [campaign_id, row["id"], row["generation"], when.isoformat()]
            decision_key = "civ:" + hashlib.sha256(_json(key_payload).encode()).hexdigest()[:40]
            prior = db.execute(
                "SELECT policy_digest FROM civilization_decisions WHERE campaign_id=? AND decision_key=?",
                (campaign_id, decision_key),
            ).fetchone()
            if prior:
                if prior["policy_digest"] != row["policy_digest"]:
                    raise ValueError("CIVILIZATION_DECISION_POLICY_MISMATCH")
                tally["replayed"] += 1
            else:
                candidate: dict[str, Any] = {}
                result: dict[str, Any] = {"status": "noop", "reason": "no_eligible_candidate"}
                status = "noop"
                pending_events: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

                def buffered_emit(*args, **kwargs):
                    # SQL savepoints cannot roll back the reaction deque.
                    # Adapters do not consume returned event IDs.
                    if len(pending_events) >= 64:
                        raise ValueError("civilization event batch exceeds its contract")
                    pending_events.append((copy.deepcopy(args), copy.deepcopy(kwargs)))
                    return None

                db.execute("SAVEPOINT civilization_attempt")
                try:
                    policy = json.loads(row["policy_json"])
                    if not isinstance(policy, dict) or hashlib.sha256(_json(policy, limit=MAX_POLICY_BYTES).encode()).hexdigest() != row["policy_digest"]:
                        raise ValueError("civilization policy integrity mismatch")
                    scope = {"id": row["id"], "domain": row["domain"],
                             "faction_id": row["faction_id"], "location_id": row["location_id"],
                             "policy": policy}
                    self._authority_db(db, campaign_id, scope)
                    adapter = self._adapter(row["domain"])
                    if row["domain"] == "settlement" and "blueprints" in policy:
                        from .civic_decisions import AutonomousSettlementKernel
                        adapter = AutonomousSettlementKernel(self.e)
                    before_proposal_changes = db.total_changes
                    candidates = self._candidates(adapter.propose_db(db, campaign_id, scope, when))
                    if db.total_changes != before_proposal_changes:
                        raise ValueError("civilization proposal must not mutate world state")
                    tally["candidates"] += len(candidates)
                    if not candidates and isinstance(getattr(adapter, "inaction", None), dict):
                        result = adapter.inaction
                        if result.get("status") == "blocked":
                            raise _BlockedResult(result)
                    rejected = []
                    for candidate in candidates:
                        tally["elected"] += 1
                        pending_events.clear()
                        db.execute("SAVEPOINT civilization_candidate")
                        try:
                            result = adapter.execute_db(
                                db, campaign_id, scope, candidate, revision=revision,
                                when=when, decision_key=decision_key,
                                emit=buffered_emit if emit is not None else None,
                            )
                            if not isinstance(result, dict):
                                raise ValueError("civilization execution did not return a result object")
                            if result.get("status") in {"blocked", "failed", "noop"}:
                                raise _BlockedResult(result)
                            if result.get("status") not in {"executed", "completed", "started", "formed",
                                                           "proposed", "purchased", "provisioned", "adopted",
                                                           "settled", "replayed"}:
                                raise ValueError("civilization execution returned an unknown status")
                            _json(result)
                            db.execute("RELEASE SAVEPOINT civilization_candidate")
                        except (_BlockedResult, ValueError, KeyError, PermissionError, TypeError) as exc:
                            db.execute("ROLLBACK TO SAVEPOINT civilization_candidate")
                            db.execute("RELEASE SAVEPOINT civilization_candidate")
                            pending_events.clear()
                            reason = str(exc.result.get("reason", "candidate declined")) if isinstance(exc, _BlockedResult) else str(exc)
                            rejected.append({"id": candidate["id"], "kind": candidate["kind"],
                                             "reason": reason[:1000]})
                            continue
                        except BaseException:
                            db.execute("ROLLBACK TO SAVEPOINT civilization_candidate")
                            db.execute("RELEASE SAVEPOINT civilization_candidate")
                            raise
                        status = "executed"
                        if rejected:
                            result = {**result, "rejected_candidates": rejected + result.get("rejected_candidates", [])}
                        break
                    else:
                        if rejected:
                            raise _BlockedResult({"status": "blocked", "reason": "no_executable_candidate",
                                                  "rejected_candidates": rejected})
                    _json(result)
                    db.execute("RELEASE SAVEPOINT civilization_attempt")
                except (_BlockedResult, ValueError, KeyError, PermissionError, TypeError) as exc:
                    db.execute("ROLLBACK TO SAVEPOINT civilization_attempt")
                    db.execute("RELEASE SAVEPOINT civilization_attempt")
                    if isinstance(exc, _BlockedResult):
                        result = exc.result
                        status = "noop" if result.get("status") == "noop" else "blocked"
                    else:
                        status = "blocked"
                        # This detail is private operator evidence. Public state
                        # is emitted only by the executing domain's projections.
                        result = {"status": "blocked", "reason": str(exc)[:1000],
                                  "error_type": type(exc).__name__}
                except BaseException:
                    db.execute("ROLLBACK TO SAVEPOINT civilization_attempt")
                    db.execute("RELEASE SAVEPOINT civilization_attempt")
                    raise
                db.execute(
                    """INSERT INTO civilization_decisions
                       (campaign_id,decision_key,scope_id,generation,world_time,
                        policy_digest,status,candidate_json,result_json,revision)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (campaign_id, decision_key, row["id"], row["generation"],
                     when.isoformat(), row["policy_digest"], status,
                     _json(candidate), _json(result), revision),
                )
                tally[status] += 1
                if status == "executed" and emit is not None:
                    for args, kwargs in pending_events:
                        emit(*args, **kwargs)
            next_due = when + timedelta(minutes=int(row["cadence_minutes"]))
            db.execute(
                """UPDATE civilization_scopes SET next_due_world_time=?,
                   last_decision_world_time=?,revision=? WHERE campaign_id=? AND id=?""",
                (next_due.isoformat(), when.isoformat(), revision, campaign_id, row["id"]),
            )
        remaining = db.execute(
            """SELECT COUNT(*) AS n,MIN(next_due_world_time) AS next_due
               FROM civilization_scopes WHERE campaign_id=? AND enabled=1
               AND next_due_world_time<=?""",
            (campaign_id, when.isoformat()),
        ).fetchone()
        next_row = db.execute(
            "SELECT MIN(next_due_world_time) FROM civilization_scopes WHERE campaign_id=? AND enabled=1",
            (campaign_id,),
        ).fetchone()
        return {**tally, "remaining_due": int(remaining["n"]),
                "next_due_world_time": next_row[0] if next_row else None}
