"""Contact-driven changes to aggregate *public* culture affiliations.

The adapter deliberately knows nothing about NPC beliefs, secrets, or knowledge.
It consumes only delivered shipments/migration records and Population's frozen
public aggregate snapshots.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from .population import (
    PUBLIC_AFFILIATION_DIMENSIONS,
    PUBLIC_AFFILIATION_MAX_LABELS,
    PopulationKernel,
)

MAX_CANDIDATES = 16
MAX_CONTACTS_PER_SCOPE = 4_096
DIMENSIONS = frozenset(PUBLIC_AFFILIATION_DIMENSIONS)

# This compound query intentionally has no SQL ORDER BY: SQLite otherwise
# materializes the full lookback before applying the contact budget.  Once the
# bounded result is known to be complete, _contacts_db applies a deterministic
# Python order before it contributes to any decision digest.
CONTACT_QUERY = """SELECT CASE WHEN s.to_location_id=? THEN s.from_location_id ELSE s.to_location_id END AS source,
                      'shipment' AS contact_kind,s.id AS contact_id,e.world_time AS contact_time
                 FROM events e JOIN economy_shipments s
                   ON s.campaign_id=e.campaign_id AND s.id=json_extract(e.payload_json,'$.shipment_id')
                WHERE e.campaign_id=? AND e.event_type='economy_shipment_delivered'
                  AND e.world_time>=? AND e.world_time<=? AND s.status='delivered'
                  AND s.from_location_id<>s.to_location_id
                  AND (s.from_location_id=? OR s.to_location_id=?)
               UNION ALL
               SELECT CASE WHEN destination_location_id=? THEN origin_location_id ELSE destination_location_id END,
                      'migration',CAST(id AS TEXT),world_time
                 FROM population_flows
                WHERE campaign_id=? AND kind='migration' AND count>0
                  AND origin_location_id<>destination_location_id
                  AND world_time>=? AND world_time<=?
                  AND (origin_location_id=? OR destination_location_id=?)
               LIMIT ?"""


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("culture time must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _stable_id(value: Mapping[str, Any]) -> str:
    return "civ-culture:" + _digest(value)[:40]


class CivilizationCultureKernel:
    """A finite public-affiliation blend after an observed cross-location contact."""

    def __init__(self, engine):
        self.e = engine

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        """Root installs this alongside civilization schema before any boundary."""
        PopulationKernel(self.e).install_public_affiliation_schema_db(db)
        # Event time is authoritative for a delivery: ETA is never a culture
        # contact timestamp.  The partial index starts the shipment leg from
        # its finite campaign/type/time range before joining one shipment id.
        db.execute(
            """CREATE INDEX IF NOT EXISTS idx_events_culture_shipment_contact
               ON events(campaign_id,event_type,world_time,
                         json_extract(payload_json,'$.shipment_id'))
               WHERE event_type='economy_shipment_delivered'"""
        )
        db.execute(
            """CREATE INDEX IF NOT EXISTS idx_population_flows_culture_contact
               ON population_flows(campaign_id,world_time,
                                   origin_location_id,destination_location_id,id)
               WHERE kind='migration' AND count>0"""
        )

    def _scope_db(
        self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any],
    ) -> tuple[str, str, str, dict[str, Any]]:
        if not isinstance(scope, Mapping) or set(scope) != {"id", "domain", "faction_id", "location_id", "policy"}:
            raise ValueError("culture scope fields are invalid")
        if scope["domain"] != "culture":
            raise ValueError("culture adapter requires culture domain")
        scope_id = self.e._clean_id(scope["id"])
        faction_id = self.e._clean_id(scope["faction_id"])
        location_id = self.e._clean_id(scope["location_id"])
        policy = dict(scope["policy"]) if isinstance(scope["policy"], Mapping) else None
        if policy is None:
            raise ValueError("culture policy must be an object")
        for table, identifier in (("factions", faction_id), ("locations", location_id)):
            if not db.execute(f"SELECT 1 FROM {table} WHERE campaign_id=? AND id=?", (campaign_id, identifier)).fetchone():
                raise KeyError(f"unknown culture {table[:-1]}")
        return scope_id, faction_id, location_id, policy

    @staticmethod
    def _distribution(raw: Any, labels: tuple[str, ...], field: str) -> dict[str, float]:
        normalized = PopulationKernel._public_affiliation_distribution(raw, field)
        if set(normalized) - set(labels):
            raise ValueError(f"{field} contains a label outside the policy")
        output = {label: float(normalized.get(label, 0.0)) for label in labels}
        if abs(sum(output.values()) - 1.0) > 1e-9:
            raise ValueError(f"{field} shares must sum to one")
        return output

    def _policy(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        allowed = {"enabled", "lookback_days", "blend_rate", "dimensions"}
        if not isinstance(raw, Mapping) or set(raw) - allowed:
            raise ValueError("culture policy fields are invalid")
        enabled = raw.get("enabled", True)
        days = raw.get("lookback_days", 7)
        rate = raw.get("blend_rate", 0.1)
        dimensions = raw.get("dimensions", {})
        if not isinstance(enabled, bool):
            raise ValueError("culture enabled must be boolean")
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
            raise ValueError("culture lookback_days must be 1..30")
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(float(rate)) or not 0.0 <= float(rate) <= 1.0:
            raise ValueError("culture blend_rate must be finite and between zero and one")
        if not isinstance(dimensions, Mapping) or set(dimensions) - DIMENSIONS:
            raise ValueError("culture dimensions are invalid")
        parsed: dict[str, dict[str, Any]] = {}
        for dimension, value in sorted(dimensions.items()):
            if not isinstance(value, Mapping) or set(value) != {"labels", "initial_distribution"}:
                raise ValueError("each culture dimension requires labels and initial_distribution")
            labels = value["labels"]
            if not isinstance(labels, list) or not 1 <= len(labels) <= PUBLIC_AFFILIATION_MAX_LABELS:
                raise ValueError("culture labels must contain 1..8 entries")
            if not all(isinstance(label, str) and label.strip() and len(label) <= 100 for label in labels):
                raise ValueError("culture labels must be unique non-empty strings")
            if len(set(labels)) != len(labels):
                raise ValueError("culture labels must be unique non-empty strings")
            ordered = tuple(sorted(labels))
            initial = self._distribution(value["initial_distribution"], ordered, f"culture {dimension} initial_distribution")
            if set(value["initial_distribution"]) != set(ordered):
                raise ValueError("culture initial_distribution must explicitly contain every allowed label")
            parsed[dimension] = {"labels": ordered, "initial_distribution": initial}
        return {"enabled": enabled, "lookback_days": days, "blend_rate": float(rate), "dimensions": parsed}

    def prepare_boundary_db(self, db: sqlite3.Connection, campaign_id: str, when: datetime) -> dict[str, Any]:
        """Freeze source data before the coordinator begins any scope batches."""
        return PopulationKernel(self.e).prepare_public_affiliation_boundary_db(db, campaign_id, _utc(when))

    def _contacts_db(
        self, db: sqlite3.Connection, campaign_id: str, location_id: str, when: datetime, lookback_days: int,
    ) -> dict[str, list[str]]:
        since = (when - timedelta(days=lookback_days)).isoformat()
        end = when.isoformat()
        rows = db.execute(
            CONTACT_QUERY,
            (location_id, campaign_id, since, end, location_id, location_id,
             location_id, campaign_id, since, end, location_id, location_id,
             MAX_CONTACTS_PER_SCOPE + 1),
        ).fetchall()
        if len(rows) > MAX_CONTACTS_PER_SCOPE:
            # Never silently use a prefix: that would privilege whichever SQL
            # arm happened to run first and make a public affiliation decision
            # depend on storage layout rather than complete observed contact.
            raise ValueError("CIVILIZATION_CONTACT_BUDGET_EXCEEDED")
        contacts: dict[str, list[str]] = {}
        for row in sorted(
            rows,
            key=lambda row: (
                str(row["source"]), str(row["contact_kind"]),
                str(row["contact_time"]), str(row["contact_id"]),
            ),
        ):
            source = str(row["source"])
            contacts.setdefault(source, []).append(f"{row['contact_kind']}:{row['contact_id']}:{row['contact_time']}")
        return contacts

    @staticmethod
    def _target_distribution(snapshot: dict[str, Any] | None, dimension: str, config: Mapping[str, Any]) -> tuple[dict[str, float], str]:
        if snapshot is None:
            raise ValueError("culture boundary was not prepared")
        payload = snapshot.get("payload")
        if not isinstance(payload, Mapping):
            raise ValueError("culture snapshot payload is invalid")
        raw = payload.get("dimensions", {}).get(dimension) if isinstance(payload.get("dimensions"), Mapping) else None
        if raw is None:
            return dict(config["initial_distribution"]), "initial:" + _digest(config["initial_distribution"])
        return CivilizationCultureKernel._distribution(raw, config["labels"], "culture snapshot distribution"), str(snapshot["input_digest"])

    @staticmethod
    def _source_distribution(snapshot: dict[str, Any] | None, dimension: str, config: Mapping[str, Any]) -> tuple[dict[str, float], str] | None:
        """Return only an observed source projection; never invent one from a target policy."""
        if snapshot is None:
            raise ValueError("culture boundary was not prepared")
        payload = snapshot.get("payload")
        if not isinstance(payload, Mapping):
            raise ValueError("culture snapshot payload is invalid")
        raw = payload.get("dimensions", {}).get(dimension) if isinstance(payload.get("dimensions"), Mapping) else None
        if raw is None:
            return None
        return CivilizationCultureKernel._distribution(raw, config["labels"], "culture source snapshot distribution"), str(snapshot["input_digest"])

    def propose_db(self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any], when: datetime) -> list[dict[str, Any]]:
        """Read only a pre-frozen boundary; this method intentionally writes nothing."""
        scope_id, _faction_id, location_id, raw_policy = self._scope_db(db, campaign_id, scope)
        policy = self._policy(raw_policy)
        when = _utc(when)
        if not policy["enabled"] or not policy["dimensions"]:
            return []
        population = PopulationKernel(self.e)
        target_snapshot = population.public_affiliation_snapshot_db(db, campaign_id, location_id, when)
        if target_snapshot is None:
            # If there are no local cohorts, neither a default nor contact can
            # legitimately materialize a public aggregate.
            return []
        contacts = self._contacts_db(db, campaign_id, location_id, when, policy["lookback_days"])
        candidates: list[dict[str, Any]] = []
        for source_location_id, contact_rows in sorted(contacts.items()):
            source_snapshot = population.public_affiliation_snapshot_db(db, campaign_id, source_location_id, when)
            if source_snapshot is None:
                continue
            contact_digest = _digest(contact_rows)
            changes: dict[str, dict[str, Any]] = {}
            for dimension, config in sorted(policy["dimensions"].items()):
                target, target_digest = self._target_distribution(target_snapshot, dimension, config)
                try:
                    source_observation = self._source_distribution(source_snapshot, dimension, config)
                except ValueError:
                    # A source outside this explicit public label vocabulary is
                    # not silently relabelled or projected into the policy.
                    continue
                if source_observation is None:
                    continue
                source, source_digest = source_observation
                result = {label: (1.0 - policy["blend_rate"]) * target[label] + policy["blend_rate"] * source[label] for label in config["labels"]}
                result = self._distribution(result, config["labels"], "culture blended distribution")
                if all(abs(result[label] - target[label]) <= 1e-12 for label in config["labels"]):
                    continue
                changes[dimension] = {
                    "target_distribution": target, "source_distribution": source,
                    "result_distribution": result, "target_snapshot_digest": target_digest,
                    "source_snapshot_digest": source_digest,
                }
            if not changes:
                continue
            # One elected contact applies every eligible public dimension in the
            # same savepoint, so alphabetic dimension ordering cannot starve faith.
            arguments = {
                "boundary": when.isoformat(), "source_location_id": source_location_id,
                "dimensions": changes, "contacts_digest": contact_digest,
                "contact_count": len(contact_rows),
            }
            candidate_id = _stable_id({"scope_id": scope_id, "kind": "adopt_public_affiliations", "arguments": arguments})
            candidates.append({
                "id": candidate_id, "kind": "adopt_public_affiliations", "score": float(len(contact_rows)),
                "evidence": [f"location:{location_id}", f"contact:{source_location_id}", f"contacts:{contact_digest[:16]}"],
                "arguments": arguments,
            })
        return sorted(candidates, key=lambda item: (-float(item["score"]), item["id"]))[:MAX_CANDIDATES]

    def execute_db(
        self, db: sqlite3.Connection, campaign_id: str, scope: Mapping[str, Any], candidate: Mapping[str, Any], *,
        revision: int, when: datetime, decision_key: str, emit: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        scope_id, faction_id, location_id, raw_policy = self._scope_db(db, campaign_id, scope)
        policy = self._policy(raw_policy)
        when = _utc(when)
        if not policy["enabled"] or not policy["dimensions"]:
            return {"status": "noop", "reason": "culture policy disabled"}
        if not isinstance(candidate, Mapping) or set(candidate) != {"id", "kind", "score", "evidence", "arguments"}:
            raise ValueError("culture candidate fields are invalid")
        if candidate.get("kind") != "adopt_public_affiliations":
            raise ValueError("culture candidate kind is invalid")
        eligible = {item["id"]: item for item in self.propose_db(db, campaign_id, scope, when)}
        expected = eligible.get(candidate.get("id"))
        if expected is None or _json(dict(candidate)) != _json(expected):
            return {"status": "blocked", "reason": "culture candidate is no longer eligible"}
        arguments = expected["arguments"]
        observed = {
            "scope_id": scope_id, "candidate_id": expected["id"], "boundary": arguments["boundary"],
            "source_location_id": arguments["source_location_id"], "dimensions": arguments["dimensions"],
            "contacts_digest": arguments["contacts_digest"], "contact_count": arguments["contact_count"],
        }
        distributions = {dimension: change["result_distribution"] for dimension, change in arguments["dimensions"].items()}
        result = PopulationKernel(self.e).apply_public_affiliation_distributions_db(
            db, campaign_id, scope_id=scope_id, location_id=location_id,
            distributions=distributions,
            boundary=when, decision_key=decision_key, revision=revision, observed=observed,
        )
        if result["status"] == "adopted" and emit is not None and not result.get("replayed"):
            emit(
                "civilization_public_affiliation_adopted", "Public affiliation distribution updated after observed contact",
                {"scope_id": scope_id, "location_id": location_id, "source_location_id": arguments["source_location_id"],
                 "dimensions": result["distributions"], "perceivable": False},
                location_id, when, sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="faction", principal_id=faction_id,
            )
        return result
