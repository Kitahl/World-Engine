"""Setting-authored, costed research and local production adoption.

This adapter owns only adoption provenance. Politics owns research projects,
escrow, and elapsed progress; Economy owns the producer rate that an adopted
technique changes. There is deliberately no universal technology tree or
automatic diffusion in this module.
"""
# Operator contract violations must be ValueError so the coordinator records a
# blocked decision instead of aborting the world boundary.
# ruff: noqa: TRY004
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from .economy import EconomyKernel
from .politics import PoliticsKernel

MAX_CANDIDATES = 16
MAX_POLICY_ITEMS = 16
MAX_JSON_BYTES = 32_768

_RESEARCH_START = "research.start"
_RESEARCH_ADOPT = "research.adopt"
_KINDS = {_RESEARCH_START, _RESEARCH_ADOPT}

DEVELOPMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS civilization_adoptions (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    program_id TEXT NOT NULL,
    faction_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    research_project_id TEXT NOT NULL,
    effect_kind TEXT NOT NULL CHECK(effect_kind='economy.producer_rate_multiplier'),
    effect_json TEXT NOT NULL,
    adopted_world_time TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,scope_id,program_id),
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,location_id)
        REFERENCES locations(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,research_project_id)
        REFERENCES politics_projects(campaign_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_civilization_adoption_location
    ON civilization_adoptions(campaign_id,location_id,program_id);
"""


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(parsed, datetime) or parsed.tzinfo is None:
        raise ValueError("civilization development time must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _json(value: Any) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    if len(encoded.encode("utf-8")) > MAX_JSON_BYTES:
        raise ValueError("civilization development document exceeds its size bound")
    return encoded


def _number(
    value: Any,
    field: str,
    *,
    minimum: float = 0.0,
    maximum: float = 1_000_000_000.0,
    positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be numeric")
    result = float(value)
    if (
        not math.isfinite(result)
        or result < minimum
        or result > maximum
        or (positive and result <= 0)
    ):
        raise ValueError(f"{field} must be finite and bounded")
    return result


class CivilizationDevelopmentKernel:
    """Closed research programs for the civilization coordinator."""

    def __init__(self, engine) -> None:
        self.e = engine

    def install_schema_db(self, db: sqlite3.Connection) -> None:
        self.e._execute_script_db(db, DEVELOPMENT_SCHEMA)

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be an identifier")
        return self.e._clean_id(value)

    @staticmethod
    def _closed(
        value: Mapping[str, Any], allowed: set[str], required: set[str], field: str
    ) -> None:
        if set(value) - allowed or required - set(value):
            raise ValueError(f"{field} fields do not match the closed contract")

    def _ids(self, raw: Any, field: str, *, required: bool = False) -> list[str]:
        if (
            not isinstance(raw, list)
            or len(raw) > MAX_POLICY_ITEMS
            or (required and not raw)
        ):
            qualifier = "1-16" if required else "at most 16"
            raise ValueError(f"{field} must contain {qualifier} identifiers")
        values = [self._id(item, field) for item in raw]
        if len(values) != len(set(values)):
            raise ValueError(f"{field} identifiers must be unique")
        return sorted(values)

    def _scope(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
    ) -> tuple[str, str, str, Mapping[str, Any], bool, bool]:
        if not isinstance(scope, Mapping) or set(scope) != {
            "id",
            "domain",
            "faction_id",
            "location_id",
            "policy",
        }:
            raise ValueError("civilization development scope fields do not match")
        if scope["domain"] != "research":
            raise ValueError("civilization development requires a research scope")
        campaign_id = self._id(campaign_id, "campaign_id")
        scope_id = self._id(scope["id"], "scope.id")
        faction_id = self._id(scope["faction_id"], "scope.faction_id")
        location_id = self._id(scope["location_id"], "scope.location_id")
        policy = scope["policy"]
        if not isinstance(policy, Mapping):
            raise ValueError("civilization development policy must be an object")
        self._closed(
            policy,
            {
                "allowed_kinds",
                "allow_location_producers",
                "municipal_budget",
                "programs",
            },
            {"allowed_kinds", "allow_location_producers", "programs"},
            "civilization development policy",
        )
        allowed = policy["allowed_kinds"]
        if (
            not isinstance(allowed, list)
            or len(allowed) > len(_KINDS)
            or any(item not in _KINDS for item in allowed)
            or len(set(allowed)) != len(allowed)
        ):
            raise ValueError("development allowed_kinds contains unsupported decisions")
        allow_location = policy["allow_location_producers"]
        if not isinstance(allow_location, bool):
            raise ValueError("allow_location_producers must be boolean")
        municipal_budget = policy.get("municipal_budget", False)
        if not isinstance(municipal_budget, bool):
            raise ValueError("municipal_budget must be boolean")
        programs = policy["programs"]
        if not isinstance(programs, list) or len(programs) > MAX_POLICY_ITEMS:
            raise ValueError("development programs must contain at most 16 objects")
        if any(not isinstance(item, Mapping) for item in programs):
            raise ValueError("development program entries must be objects")
        for table, identifier, label in (
            ("factions", faction_id, "sponsor faction"),
            ("locations", location_id, "research location"),
        ):
            if not db.execute(
                f"SELECT 1 FROM {table} WHERE campaign_id=? AND id=?",
                (campaign_id, identifier),
            ).fetchone():
                raise KeyError(f"unknown {label}: {identifier}")
        return (
            scope_id,
            faction_id,
            location_id,
            policy,
            allow_location,
            municipal_budget,
        )

    @staticmethod
    def _candidate_id(kind: str, material: Mapping[str, Any]) -> str:
        digest = hashlib.sha256(_json(dict(material)).encode("utf-8")).hexdigest()
        return f"{kind}:{digest[:32]}"

    @staticmethod
    def _project_id(
        campaign_id: str, scope_id: str, program_id: str
    ) -> str:
        digest = hashlib.sha256(
            _json([campaign_id, scope_id, program_id]).encode("utf-8")
        ).hexdigest()
        return f"civresearch:{digest[:32]}"

    @staticmethod
    def _adoption_id(
        campaign_id: str, scope_id: str, program_id: str
    ) -> str:
        digest = hashlib.sha256(
            _json([campaign_id, scope_id, program_id, "adoption"]).encode("utf-8")
        ).hexdigest()
        return f"civadopt:{digest[:32]}"

    @staticmethod
    def _candidate(
        candidate_id: str,
        kind: str,
        score: float,
        evidence: list[dict[str, Any]],
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = {
            "id": candidate_id,
            "kind": kind,
            "score": _number(
                score, "development candidate score", maximum=1_000_000_000_000.0
            ),
            "evidence": evidence,
            "arguments": arguments,
        }
        _json(result)
        return result

    def _requirements(
        self,
        raw: Any,
        faction_id: str,
        location_id: str,
        *,
        municipal_budget: bool,
    ) -> list[dict[str, Any]]:
        if not isinstance(raw, list) or not raw or len(raw) > MAX_POLICY_ITEMS:
            raise ValueError("research requirements must contain 1-16 entries")
        result: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, Mapping):
                raise ValueError("research requirement must be an object")
            self._closed(
                item,
                {"resource_kind", "resource_key", "amount"},
                {"resource_kind", "resource_key", "amount"},
                "research requirement",
            )
            kind = str(item["resource_kind"])
            if kind not in {
                "currency",
                "inventory",
                "labor",
                "manpower",
                "route_capacity",
            }:
                raise ValueError("unsupported research resource kind")
            municipal_resource = municipal_budget and kind in {
                "currency",
                "inventory",
            }
            result.append(
                {
                    "resource_kind": kind,
                    "resource_key": self._id(
                        item["resource_key"], "research resource_key"
                    ),
                    "amount": _number(
                        item["amount"], "research resource amount", positive=True
                    ),
                    "actor_kind": "location" if municipal_resource else "faction",
                    "actor_id": location_id if municipal_resource else faction_id,
                    **(
                        {"location_id": location_id}
                        if kind in {"labor", "manpower"}
                        else {}
                    ),
                }
            )
        if not any(item["resource_kind"] == "labor" for item in result):
            raise ValueError("research requires explicit labor to create elapsed progress")
        return result

    @staticmethod
    def _requirements_funded(
        db: sqlite3.Connection,
        campaign_id: str,
        requirements: list[dict[str, Any]],
        politics: PoliticsKernel,
    ) -> bool:
        totals: dict[tuple[str, str, str, str, str | None], float] = {}
        for item in requirements:
            key = (
                item["resource_kind"],
                item["resource_key"],
                item["actor_kind"],
                item["actor_id"],
                item.get("location_id"),
            )
            totals[key] = totals.get(key, 0.0) + float(item["amount"])
        for (kind, key, actor_kind, actor_id, location_id), amount in totals.items():
            available = politics.available_resource_db(
                db,
                campaign_id,
                kind,
                key,
                actor_kind,
                actor_id,
                location_id=location_id,
            )
            if available + 1e-9 < amount:
                return False
        return True

    def _prerequisites(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        location_id: str,
        program: Mapping[str, Any],
    ) -> tuple[bool, list[dict[str, Any]]]:
        foundational = program["foundational"]
        if not isinstance(foundational, bool):
            raise ValueError("research foundational must be boolean")
        project_ids = self._ids(
            program["prerequisite_project_ids"], "prerequisite_project_ids"
        )
        adoption_ids = self._ids(
            program["prerequisite_adoption_ids"], "prerequisite_adoption_ids"
        )
        if not foundational and not project_ids and not adoption_ids:
            raise ValueError("advanced research requires a completed prerequisite")
        evidence: list[dict[str, Any]] = []
        for project_id in project_ids:
            row = db.execute(
                """SELECT owner_faction_id,location_id,status FROM politics_projects
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, project_id),
            ).fetchone()
            if (
                not row
                or str(row["owner_faction_id"]) != faction_id
                or str(row["location_id"]) != location_id
                or str(row["status"]) != "completed"
            ):
                return False, []
            evidence.append({"kind": "politics.completed_project", "id": project_id})
        for adoption_id in adoption_ids:
            row = db.execute(
                """SELECT faction_id,location_id FROM civilization_adoptions
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, adoption_id),
            ).fetchone()
            if (
                not row
                or str(row["faction_id"]) != faction_id
                or str(row["location_id"]) != location_id
            ):
                return False, []
            evidence.append({"kind": "civilization.local_adoption", "id": adoption_id})
        return True, evidence

    def _producer_targets(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        location_id: str,
        producer_ids: list[str],
        *,
        allow_location: bool,
        multiplier: float,
        maximum_rate: float,
    ) -> list[dict[str, Any]]:
        if allow_location:
            control = db.execute(
                """SELECT controller_faction_id,control,occupation_state
                   FROM politics_territorial_control
                   WHERE campaign_id=? AND location_id=?""",
                (campaign_id, location_id),
            ).fetchone()
            if (
                not control
                or str(control["controller_faction_id"]) != faction_id
                or str(control["occupation_state"]) == "contested"
                or float(control["control"]) <= 0
            ):
                return []
        placeholders = ",".join("?" for _ in producer_ids)
        rows = db.execute(
            f"""SELECT id,location_id,owner_kind,owner_id,batches_per_day,active
                FROM economy_producers
                WHERE campaign_id=? AND id IN ({placeholders}) ORDER BY id""",
            (campaign_id, *producer_ids),
        ).fetchall()
        if [str(row["id"]) for row in rows] != producer_ids:
            return []
        targets: list[dict[str, Any]] = []
        for row in rows:
            owner_kind = str(row["owner_kind"])
            owner_id = str(row["owner_id"])
            eligible_owner = (
                owner_kind == "faction" and owner_id == faction_id
            ) or (
                allow_location
                and owner_kind == "location"
                and owner_id == location_id
            )
            current = _number(
                row["batches_per_day"], "producer batches_per_day"
            )
            target = min(maximum_rate, current * multiplier)
            if (
                not bool(row["active"])
                or str(row["location_id"]) != location_id
                or not eligible_owner
                or target <= current + 1e-9
            ):
                return []
            targets.append(
                {
                    "producer_id": str(row["id"]),
                    "location_id": location_id,
                    "owner_kind": owner_kind,
                    "owner_id": owner_id,
                    "expected_rate": current,
                    "new_rate": target,
                }
            )
        return targets

    def _program_candidates(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope_id: str,
        faction_id: str,
        location_id: str,
        policy: Mapping[str, Any],
        allow_location: bool,
        municipal_budget: bool,
    ) -> list[dict[str, Any]]:
        allowed = set(policy["allowed_kinds"])
        politics = PoliticsKernel(self.e)
        candidates: list[dict[str, Any]] = []
        seen_programs: set[str] = set()
        for raw in policy["programs"]:
            self._closed(
                raw,
                {
                    "id",
                    "foundational",
                    "name",
                    "project_kind",
                    "work_required",
                    "requirements",
                    "prerequisite_project_ids",
                    "prerequisite_adoption_ids",
                    "producer_ids",
                    "rate_multiplier",
                    "maximum_batches_per_day",
                    "visibility",
                    "base_score",
                },
                {
                    "id",
                    "foundational",
                    "name",
                    "project_kind",
                    "work_required",
                    "requirements",
                    "prerequisite_project_ids",
                    "prerequisite_adoption_ids",
                    "producer_ids",
                    "rate_multiplier",
                    "maximum_batches_per_day",
                },
                "research program",
            )
            program_id = self._id(raw["id"], "research program id")
            if program_id in seen_programs:
                raise ValueError("research program ids must be unique")
            seen_programs.add(program_id)
            name = raw["name"]
            if not isinstance(name, str) or not name.strip():
                raise ValueError("research program name must be non-empty")
            project_kind = self._id(raw["project_kind"], "research project_kind")
            if project_kind == "construction.v1":
                raise ValueError("research cannot create a construction project")
            work_required = _number(
                raw["work_required"], "research work_required", positive=True
            )
            requirements = self._requirements(
                raw["requirements"],
                faction_id,
                location_id,
                municipal_budget=municipal_budget,
            )
            ready, prerequisite_evidence = self._prerequisites(
                db, campaign_id, faction_id, location_id, raw
            )
            if not ready:
                continue
            producer_ids = self._ids(
                raw["producer_ids"], "research producer_ids", required=True
            )
            multiplier = _number(
                raw["rate_multiplier"],
                "research rate_multiplier",
                minimum=1.000001,
                maximum=4.0,
            )
            maximum_rate = _number(
                raw["maximum_batches_per_day"],
                "maximum_batches_per_day",
                positive=True,
            )
            targets = self._producer_targets(
                db,
                campaign_id,
                faction_id,
                location_id,
                producer_ids,
                allow_location=allow_location,
                multiplier=multiplier,
                maximum_rate=maximum_rate,
            )
            if not targets:
                continue
            visibility = str(raw.get("visibility", "private")).lower()
            if visibility not in {"public", "private"}:
                raise ValueError("research visibility must be public or private")
            base_score = _number(raw.get("base_score", 0), "research base_score")
            project_id = self._project_id(campaign_id, scope_id, program_id)
            adoption_id = self._adoption_id(campaign_id, scope_id, program_id)
            adoption = db.execute(
                """SELECT 1 FROM civilization_adoptions
                   WHERE campaign_id=? AND id=?""",
                (campaign_id, adoption_id),
            ).fetchone()
            if adoption:
                continue
            project = db.execute(
                """SELECT owner_faction_id,location_id,status,project_kind,metadata_json
                   FROM politics_projects WHERE campaign_id=? AND id=?""",
                (campaign_id, project_id),
            ).fetchone()
            material = {
                "scope_id": scope_id,
                "program_id": program_id,
                "project_id": project_id,
                "adoption_id": adoption_id,
            }
            if project is None:
                if _RESEARCH_START not in allowed or not self._requirements_funded(
                    db, campaign_id, requirements, politics
                ):
                    continue
                arguments = {
                    "project_id": project_id,
                    "owner_faction_id": faction_id,
                    "location_id": location_id,
                    "project_kind": project_kind,
                    "name": name.strip()[:200],
                    "work_required": work_required,
                    "requirements": requirements,
                    "metadata": {
                        "civilization_research": {
                            "scope_id": scope_id,
                            "program_id": program_id,
                        }
                    },
                }
                candidates.append(
                    self._candidate(
                        self._candidate_id(_RESEARCH_START, material),
                        _RESEARCH_START,
                        base_score,
                        prerequisite_evidence
                        + [
                            {"kind": "economy.local_producer", "id": producer_id}
                            for producer_id in producer_ids
                        ],
                        arguments,
                    )
                )
                continue
            metadata = self.e._loads(project["metadata_json"] or "{}")
            project_origin = (
                metadata.get("civilization_research", {})
                if isinstance(metadata, Mapping)
                else {}
            )
            valid_project = (
                str(project["owner_faction_id"]) == faction_id
                and str(project["location_id"]) == location_id
                and str(project["project_kind"]) == project_kind
                and project_origin
                == {"scope_id": scope_id, "program_id": program_id}
            )
            if (
                _RESEARCH_ADOPT not in allowed
                or not valid_project
                or str(project["status"]) != "completed"
            ):
                continue
            arguments = {
                "adoption_id": adoption_id,
                "scope_id": scope_id,
                "program_id": program_id,
                "faction_id": faction_id,
                "location_id": location_id,
                "research_project_id": project_id,
                "effect_kind": "economy.producer_rate_multiplier",
                "producer_targets": targets,
                "visibility": visibility,
                "name": name.strip()[:200],
            }
            candidates.append(
                self._candidate(
                    self._candidate_id(_RESEARCH_ADOPT, material),
                    _RESEARCH_ADOPT,
                    base_score + 1,
                    prerequisite_evidence
                    + [{"kind": "politics.completed_project", "id": project_id}],
                    arguments,
                )
            )
        return candidates

    def propose_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        when: datetime | str,
    ) -> list[dict[str, Any]]:
        """Return currently funded local research or adoption candidates."""
        _utc(when)
        (
            scope_id,
            faction_id,
            location_id,
            policy,
            allow_location,
            municipal_budget,
        ) = self._scope(db, campaign_id, scope)
        candidates = self._program_candidates(
            db,
            campaign_id,
            scope_id,
            faction_id,
            location_id,
            policy,
            allow_location,
            municipal_budget,
        )
        candidates.sort(
            key=lambda item: (-float(item["score"]), item["kind"], item["id"])
        )
        return candidates[:MAX_CANDIDATES]

    def execute_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        scope: Mapping[str, Any],
        candidate: Mapping[str, Any],
        *,
        revision: int,
        when: datetime | str,
        decision_key: str,
        emit=None,
    ) -> dict[str, Any]:
        """Revalidate and execute one elected development candidate."""
        when = _utc(when)
        decision_key = self._id(decision_key, "decision_key")
        if not isinstance(candidate, Mapping):
            raise ValueError("civilization development candidate must be an object")
        canonical = next(
            (
                item
                for item in self.propose_db(db, campaign_id, scope, when)
                if item["id"] == candidate.get("id")
            ),
            None,
        )
        if canonical is None:
            raise ValueError("civilization development candidate is no longer eligible")
        if _json(dict(candidate)) != _json(canonical):
            raise ValueError("civilization development candidate changed after proposal")
        kind = str(canonical["kind"])
        arguments = dict(canonical["arguments"])
        faction_id = self._id(scope["faction_id"], "scope.faction_id")
        if kind == _RESEARCH_START:
            politics = PoliticsKernel(self.e)
            created = politics.dispatch_db(
                db,
                "create_project",
                campaign_id,
                {
                    "principal_kind": "faction",
                    "principal_id": faction_id,
                    "request_key": f"civilization:{decision_key}:create",
                    **arguments,
                },
                revision=revision,
                world_time=when,
                emit=emit,
            )
            started = politics.dispatch_db(
                db,
                "start_project",
                campaign_id,
                {
                    "principal_kind": "faction",
                    "principal_id": faction_id,
                    "request_key": f"civilization:{decision_key}:start",
                    "project_id": arguments["project_id"],
                },
                revision=revision,
                world_time=when,
                emit=emit,
            )
            return {
                "status": "started",
                "kind": kind,
                "candidate_id": canonical["id"],
                "create": created,
                "project": started,
            }
        if kind == _RESEARCH_ADOPT:
            changes = []
            economy = EconomyKernel(self.e)
            for target in arguments["producer_targets"]:
                changes.append(
                    economy._apply_civilization_producer_rate_db(
                        db,
                        campaign_id,
                        target["producer_id"],
                        expected_location_id=target["location_id"],
                        expected_owner_kind=target["owner_kind"],
                        expected_owner_id=target["owner_id"],
                        expected_rate=target["expected_rate"],
                        new_rate=target["new_rate"],
                    )
                )
            effect = {
                "producer_rates": [
                    {
                        "producer_id": item["id"],
                        "previous_batches_per_day": item[
                            "previous_batches_per_day"
                        ],
                        "batches_per_day": item["batches_per_day"],
                    }
                    for item in changes
                ]
            }
            db.execute(
                """INSERT INTO civilization_adoptions(
                       campaign_id,id,scope_id,program_id,faction_id,location_id,
                       research_project_id,effect_kind,effect_json,
                       adopted_world_time,revision)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    campaign_id,
                    arguments["adoption_id"],
                    arguments["scope_id"],
                    arguments["program_id"],
                    arguments["faction_id"],
                    arguments["location_id"],
                    arguments["research_project_id"],
                    arguments["effect_kind"],
                    _json(effect),
                    when.isoformat(),
                    int(revision),
                ),
            )
            if emit is not None:
                visibility = str(arguments["visibility"])
                event_options = (
                    {"sensitivity": "PUBLIC", "scope_type": "WORLD"}
                    if visibility == "public"
                    else {
                        "sensitivity": "PRIVATE",
                        "scope_type": "ENTITY",
                        "principal_kind": "faction",
                        "principal_id": faction_id,
                    }
                )
                emit(
                    "civilization_research_adopted",
                    f"{arguments['name']} was adopted",
                    {
                        "adoption_id": arguments["adoption_id"],
                        "program_id": arguments["program_id"],
                        "faction_id": faction_id,
                        "location_id": arguments["location_id"],
                        "producer_count": len(changes),
                    },
                    arguments["location_id"],
                    when,
                    **event_options,
                )
            return {
                "status": "adopted",
                "kind": kind,
                "candidate_id": canonical["id"],
                "adoption_id": arguments["adoption_id"],
                "producer_count": len(changes),
            }
        raise ValueError("unsupported civilization development candidate")
