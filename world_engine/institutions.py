from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .economy import EconomyKernel
from .politics import PoliticsKernel
from .quests import QuestRuntimeKernel

if TYPE_CHECKING:
    from .engine import WorldEngine


INSTITUTIONS_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS institution_mission_templates (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    condition_event_type TEXT NOT NULL,
    template_json TEXT NOT NULL,
    template_digest TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS institution_mission_proposals (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    template_id TEXT NOT NULL,
    source_event_id INTEGER NOT NULL,
    source_identity TEXT NOT NULL,
    patron_kind TEXT NOT NULL CHECK(patron_kind IN ('npc','character','faction','settlement')),
    patron_id TEXT NOT NULL,
    commitment_id TEXT NOT NULL,
    currency_key TEXT NOT NULL,
    amount REAL NOT NULL CHECK(amount > 0),
    quest_id TEXT NOT NULL,
    recipient_kind TEXT CHECK(recipient_kind IN ('character')),
    recipient_id TEXT,
    status TEXT NOT NULL CHECK(status IN ('offered','accepted','paid','cancelled')),
    attempt_count INTEGER NOT NULL CHECK(attempt_count >= 1),
    max_attempts INTEGER NOT NULL CHECK(max_attempts >= 1),
    next_retry_world_time TEXT,
    revision INTEGER NOT NULL,
    created_world_time TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,template_id,source_event_id),
    UNIQUE(campaign_id,quest_id),
    UNIQUE(campaign_id,commitment_id),
    FOREIGN KEY(campaign_id,template_id) REFERENCES institution_mission_templates(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(campaign_id,quest_id) REFERENCES quests(campaign_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(source_event_id) REFERENCES events(id) ON DELETE RESTRICT,
    CHECK((recipient_kind IS NULL AND recipient_id IS NULL) OR (recipient_kind IS NOT NULL AND recipient_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS institution_mission_settlement_receipts (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('paid','refunded')),
    terminal_transition_receipt_id TEXT,
    amount REAL NOT NULL CHECK(amount >= 0),
    currency_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    result_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,proposal_id,kind),
    UNIQUE(campaign_id,terminal_transition_receipt_id),
    FOREIGN KEY(campaign_id,proposal_id) REFERENCES institution_mission_proposals(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,terminal_transition_receipt_id) REFERENCES quest_transition_receipts(campaign_id,receipt_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_institution_mission_pending
    ON institution_mission_proposals(campaign_id,status,next_retry_world_time,id);

CREATE TABLE IF NOT EXISTS institution_mission_choices (
    campaign_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    refused INTEGER NOT NULL CHECK(refused IN (0,1)),
    term_id TEXT,
    PRIMARY KEY(campaign_id,proposal_id,character_id),
    FOREIGN KEY(campaign_id,proposal_id) REFERENCES institution_mission_proposals(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS institution_mission_progression_snapshots (
    campaign_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    xp_award INTEGER NOT NULL CHECK(xp_award > 0),
    acceptance_report_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,proposal_id),
    FOREIGN KEY(campaign_id,proposal_id) REFERENCES institution_mission_proposals(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS institution_mission_progression_receipts (
    campaign_id TEXT NOT NULL,
    id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    settlement_receipt_id TEXT NOT NULL,
    xp_award INTEGER NOT NULL CHECK(xp_award >= 0),
    xp_before INTEGER NOT NULL CHECK(xp_before >= 0),
    xp_after INTEGER NOT NULL CHECK(xp_after >= xp_before),
    result_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,id),
    UNIQUE(campaign_id,proposal_id),
    UNIQUE(campaign_id,settlement_receipt_id),
    FOREIGN KEY(campaign_id,proposal_id) REFERENCES institution_mission_proposals(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,settlement_receipt_id) REFERENCES institution_mission_settlement_receipts(campaign_id,id) ON DELETE CASCADE
);
"""

_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_MAX_ATTEMPTS = 32
_ACCEPTANCE_ACTOR_MARKER = "institution_acceptance_actor"


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class InstitutionKernel:
    """Receipt-backed institution missions; never a wallet or second quest runtime."""

    def __init__(self, engine: WorldEngine):
        self.e = engine
        self.quests = QuestRuntimeKernel(engine)
        self.politics = PoliticsKernel(engine)
        self.economy = EconomyKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        statement = ""
        for char in INSTITUTIONS_SCHEMA:
            statement += char
            if char == ";" and sqlite3.complete_statement(statement):
                if statement.strip():
                    db.execute(statement)
                statement = ""
        if statement.strip():
            raise sqlite3.OperationalError("incomplete institution schema statement")

    @staticmethod
    def _id(value: Any, field: str) -> str:
        if isinstance(value, bool) or not isinstance(value, str):
            raise TypeError(f"{field} must be a text identifier")
        text = value.strip()
        if not _ID_RE.fullmatch(text):
            raise ValueError(f"{field} is invalid")
        return text

    @classmethod
    def _positive_amount(cls, value: Any) -> float:
        if isinstance(value, bool):
            raise TypeError("amount must be numeric")
        try:
            amount = float(value)
        except (TypeError, ValueError) as exc:
            raise TypeError("amount must be numeric") from exc
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("amount must be finite and positive")
        return amount

    @classmethod
    def _attempts(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("max_attempts must be an integer")
        if not 1 <= value <= _MAX_ATTEMPTS:
            raise ValueError(f"max_attempts must be 1..{_MAX_ATTEMPTS}")
        return value

    @staticmethod
    def _require_campaign_db(db: sqlite3.Connection, campaign_id: str) -> None:
        if not db.execute("SELECT 1 FROM campaigns WHERE id=?", (campaign_id,)).fetchone():
            raise KeyError(f"unknown campaign: {campaign_id}")

    @staticmethod
    def _event_condition_leaves(condition: Any) -> list[dict[str, Any]]:
        if condition in (None, {}, []):
            return []
        if not isinstance(condition, dict):
            raise TypeError("quest condition must be an object")
        if "event" in condition:
            body = condition["event"]
            if not isinstance(body, dict):
                raise TypeError("event condition must be an object")
            return [body]
        if "all" in condition or "any" in condition:
            children = condition.get("all", condition.get("any"))
            return [leaf for child in children for leaf in InstitutionKernel._event_condition_leaves(child)]
        if "not" in condition:
            return InstitutionKernel._event_condition_leaves(condition["not"])
        return []

    @classmethod
    def _acceptance_actor_binding(cls, template: Mapping[str, Any]) -> str | None:
        """Return the one server-owned recipient binding declared by a template.

        This marker is deliberately opt-in.  Legacy institution templates do
        not gain a recipient binding, and authored/default bindings may never
        choose the character who will satisfy an acceptance-bound mission.
        """

        bindings = template.get("bindings")
        if not isinstance(bindings, Mapping):
            return None
        roles: list[str] = []
        for raw_role, raw_spec in bindings.items():
            if not isinstance(raw_spec, Mapping):
                continue
            if _ACCEPTANCE_ACTOR_MARKER not in raw_spec:
                continue
            role = cls._id(raw_role, "acceptance actor binding role")
            if raw_spec.get(_ACCEPTANCE_ACTOR_MARKER) is not True:
                raise ValueError("institution acceptance actor marker must be true")
            allowed = raw_spec.get("kinds") or (
                [raw_spec.get("kind")] if raw_spec.get("kind") else []
            )
            if not isinstance(allowed, list) or {
                str(kind).lower() for kind in allowed
            } != {"character"}:
                raise ValueError(
                    "institution acceptance actor binding must allow only characters"
                )
            if raw_spec.get("required", True) is not False or "default" in raw_spec:
                raise ValueError(
                    "institution acceptance actor binding must be optional and have no default"
                )
            roles.append(role)
        if len(roles) > 1:
            raise ValueError(
                "institution mission template may declare only one acceptance actor binding"
            )
        if not roles:
            return None
        role = roles[0]
        expected_actor = f"${role}.id"
        terminal_events = [
            dict((node.get("success") or {}).get("event") or {})
            for node in template.get("nodes") or []
            if bool(dict(node.get("state") or {}).get("terminal"))
        ]
        if not terminal_events or any(
            event.get("actor_id") != expected_actor for event in terminal_events
        ):
            raise ValueError(
                "institution acceptance actor must bind every terminal event actor_id"
            )
        return role

    def _validate_template(self, template: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(template, Mapping):
            raise TypeError("template must be an object")
        normalized = dict(template)
        if str(normalized.get("visibility", "")).lower() != "public":
            raise ValueError("institution mission template must be public")
        quest = normalized.get("quest")
        if not isinstance(quest, Mapping) or str(quest.get("status", "inactive")) != "inactive":
            raise ValueError("institution mission template quest must start inactive")
        nodes = normalized.get("nodes")
        edges = normalized.get("edges")
        self.quests._validate_graph_data(nodes or [], edges or [])
        if "negotiation_terms" in normalized:
            normalized["negotiation_terms"] = self._negotiation_terms(normalized)
            if not any(node.get("deadline_world_time") for node in nodes or []):
                raise ValueError("mission negotiation terms require an authored deadline")
        bindings = normalized.get("bindings")
        if not isinstance(bindings, Mapping) or not isinstance(bindings.get("patron"), Mapping):
            raise ValueError("institution mission template requires a patron binding")
        patron_kinds = bindings["patron"].get("kinds") or [bindings["patron"].get("kind")]
        if not isinstance(patron_kinds, list) or not patron_kinds or any(
            str(kind).lower() not in {"npc", "character", "faction", "settlement"}
            for kind in patron_kinds
        ):
            raise ValueError("institution mission patron binding has no valid owner kind")
        if quest.get("owner_id") != "$patron.id":
            raise ValueError("institution mission quest owner must be its patron binding")
        self._acceptance_actor_binding(normalized)
        from .mission_progression_rewards import completion_xp
        completion_xp(normalized)
        for node in nodes or []:
            state = node.get("state") or {}
            if state.get("terminal"):
                success = node.get("success") or {}
                if set(success) != {"event"}:
                    raise ValueError("institution terminal success must be one exact PUBLIC/WORLD observation")
            for condition in (node.get("trigger") or {}, node.get("success") or {}, node.get("failure") or {}):
                for event in self._event_condition_leaves(condition):
                    if (
                        not isinstance(event.get("event_type"), str)
                        or not event["event_type"].strip()
                        or str(event.get("sensitivity", "")).upper() != "PUBLIC"
                        or str(event.get("scope_type", "")).upper() != "WORLD"
                    ):
                        raise ValueError("institution mission event conditions must be exact PUBLIC/WORLD observations")
        for edge in edges or []:
            for event in self._event_condition_leaves(edge.get("condition") or {}):
                if (
                    not isinstance(event.get("event_type"), str)
                    or not event["event_type"].strip()
                    or str(event.get("sensitivity", "")).upper() != "PUBLIC"
                    or str(event.get("scope_type", "")).upper() != "WORLD"
                ):
                    raise ValueError("institution mission event conditions must be exact PUBLIC/WORLD observations")
        try:
            _canonical(normalized)
        except (TypeError, ValueError) as exc:
            raise ValueError("template must contain finite JSON data") from exc
        return normalized

    @classmethod
    def _negotiation_terms(cls, template: Mapping[str, Any]) -> list[dict[str, Any]]:
        raw = template.get("negotiation_terms", [])
        if not isinstance(raw, list) or len(raw) > 4:
            raise ValueError("mission negotiation supports at most four patron terms")
        terms: list[dict[str, Any]] = []
        seen: set[str] = set()
        for choice in raw:
            if not isinstance(choice, Mapping) or set(choice) != {"term_id", "label", "extend_minutes"}:
                raise ValueError("mission negotiation term fields are invalid")
            term_id = cls._id(choice["term_id"], "term_id")
            label, minutes = choice["label"], choice["extend_minutes"]
            if (
                term_id in seen or not isinstance(label, str) or not 1 <= len(label.strip()) <= 120
                or isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 <= minutes <= 10_080
            ):
                raise ValueError("mission negotiation term is invalid")
            terms.append({"term_id": term_id, "label": label.strip(), "extend_minutes": minutes})
            seen.add(term_id)
        return terms

    def register_mission_template_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        template_id: str,
        template: Mapping[str, Any],
        *,
        condition_event_type: str,
    ) -> dict[str, Any]:
        self._require_campaign_db(db, campaign_id)
        template_id = self._id(template_id, "template_id")
        condition_event_type = self._id(condition_event_type, "condition_event_type")
        normalized = self._validate_template(template)
        if self._id(normalized.get("template_id"), "template.template_id") != template_id:
            raise ValueError("template.template_id must match template_id")
        encoded = _canonical(normalized)
        digest = _digest(normalized)
        existing = db.execute(
            "SELECT * FROM institution_mission_templates WHERE campaign_id=? AND id=?",
            (campaign_id, template_id),
        ).fetchone()
        if existing:
            if str(existing["template_digest"]) != digest or str(existing["condition_event_type"]) != condition_event_type:
                raise ValueError("institution mission template is immutable")
            return self._decode_template(existing)
        now = self.e._now()
        db.execute(
            """INSERT INTO institution_mission_templates(
                   campaign_id,id,condition_event_type,template_json,template_digest,active,created_at,updated_at)
               VALUES(?,?,?,?,?,1,?,?)""",
            (campaign_id, template_id, condition_event_type, encoded, digest, now, now),
        )
        row = db.execute(
            "SELECT * FROM institution_mission_templates WHERE campaign_id=? AND id=?",
            (campaign_id, template_id),
        ).fetchone()
        return self._decode_template(row)

    def _decode_template(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["template"] = self.e._loads(item.pop("template_json"))
        item["active"] = bool(item["active"])
        return item

    def _public_condition_event_db(
        self, db: sqlite3.Connection, campaign_id: str, event_id: Any, event_type: str, not_after: datetime | str | None = None
    ) -> sqlite3.Row:
        if isinstance(event_id, bool) or not isinstance(event_id, int):
            raise TypeError("source_event_id must be an integer")
        parsed_id = event_id
        if parsed_id < 1:
            raise ValueError("source_event_id must be a positive integer")
        row = db.execute(
            """SELECT * FROM events WHERE campaign_id=? AND id=?
               AND sensitivity='PUBLIC' AND scope_type='WORLD'""",
            (campaign_id, parsed_id),
        ).fetchone()
        if not row:
            raise ValueError("condition source must be an exact PUBLIC/WORLD event")
        if str(row["event_type"]) != event_type:
            raise ValueError("condition source event type does not match the preauthorized template")
        if _utc(str(row["world_time"])) > _utc(self._campaign_world_time_db(db, campaign_id)):
            raise ValueError("condition source event cannot be in the future")
        if not_after is not None and _utc(str(row["world_time"])) > _utc(not_after):
            raise ValueError("condition source event cannot be after the proposal time")
        return row

    @staticmethod
    def _campaign_world_time_db(db: sqlite3.Connection, campaign_id: str) -> str:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return str(row["world_time"])

    @staticmethod
    def _validate_commitment_for_proposal(commitment: Mapping[str, Any], proposal: Mapping[str, Any]) -> None:
        expected = {
            "actor_kind": str(proposal["patron_kind"]),
            "actor_id": str(proposal["patron_id"]),
            "resource_kind": "currency",
            "resource_key": str(proposal["currency_key"]),
            "purpose_kind": "institution_mission",
            "purpose_id": str(proposal["id"]),
        }
        if any(str(commitment.get(key)) != value for key, value in expected.items()):
            raise ValueError("mission commitment does not match its proposal")
        if not bool(dict(commitment.get("metadata") or {}).get("escrowed")):
            raise ValueError("mission commitment is not escrowed")
        if abs(float(commitment["amount"]) - float(proposal["amount"])) > 1e-9:
            raise ValueError("mission commitment amount does not match its proposal")

    def _decode_proposal(self, row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def _source_location_db(
        self, db: sqlite3.Connection, campaign_id: str, source: Mapping[str, Any]
    ) -> str:
        """Return the authoritative local region for an institution condition.

        Institution missions are local adapter offers.  A PUBLIC/WORLD event is
        observable across the campaign, but is not itself permission to make an
        unlocated offer from a missing or retired location.
        """
        source_region = self._id(source["region"], "condition source region")
        if not db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, source_region),
        ).fetchone():
            raise ValueError("condition source region must be an existing location")
        return source_region

    def _local_mission_template_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        template: Mapping[str, Any],
        bindings: Mapping[str, Any],
        *,
        source_region: str,
    ) -> dict[str, Any]:
        """Prepare one local adapter instance without changing its template row.

        QuestRuntime deliberately treats omitted event fields as wildcards.  For
        an institution offer, however, an omitted terminal event region means
        the resolved offer location, not the whole campaign.  An explicitly
        authored terminal region is retained so a local offer may deliberately
        target a remote location.
        """
        quest_template = {key: value for key, value in template.items() if key not in {"metadata", "negotiation_terms"}}
        bound = self.quests._bound_template_db(db, campaign_id, quest_template, dict(bindings))
        quest_region = bound["quest"]["region"]
        if quest_region is None:
            resolved_region = source_region
        else:
            resolved_region = self._id(quest_region, "mission quest region")
            if not db.execute(
                "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                (campaign_id, resolved_region),
            ).fetchone():
                raise ValueError("mission quest region must be an existing location")
            if resolved_region != source_region:
                raise ValueError("mission quest region must match condition source region")

        # The registered JSON remains immutable.  This effective template is
        # used only by bind_template_db for this proposal.
        effective = json.loads(_canonical(quest_template))
        effective["quest"]["region"] = resolved_region
        for node, bound_node in zip(effective.get("nodes") or [], bound["nodes"]):
            if not bool(dict(node.get("state") or {}).get("terminal")):
                continue
            event = dict((node.get("success") or {}).get("event") or {})
            if "region" not in event:
                event["region"] = resolved_region
                node["success"] = {"event": event}
                continue
            bound_event = dict((bound_node.get("success") or {}).get("event") or {})
            try:
                terminal_region = self._id(
                    bound_event.get("region"), "institution terminal event region"
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "institution terminal event region must be a nonempty location id"
                ) from exc
            if not db.execute(
                "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                (campaign_id, terminal_region),
            ).fetchone():
                raise ValueError("institution terminal event region must be an existing location")

        return effective
    def propose_mission_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        proposal_id: str,
        *,
        template_id: str,
        source_event_id: int,
        patron_kind: str,
        patron_id: str,
        currency_key: str,
        amount: float,
        bindings: Mapping[str, Any] | None,
        revision: int,
        when: datetime | str,
        max_attempts: int = 3,
        emit: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        self._require_campaign_db(db, campaign_id)
        proposal_id = self._id(proposal_id, "proposal_id")
        template_id = self._id(template_id, "template_id")
        patron_kind = self._id(patron_kind, "patron_kind").lower()
        if patron_kind not in {"npc", "character", "faction", "settlement"}:
            raise ValueError("patron_kind is invalid")
        patron_id = self._id(patron_id, "patron_id")
        currency_key = self._id(currency_key, "currency_key")
        amount = self._positive_amount(amount)
        max_attempts = self._attempts(max_attempts)
        when_dt = _utc(when)
        template_row = db.execute(
            "SELECT * FROM institution_mission_templates WHERE campaign_id=? AND id=? AND active=1",
            (campaign_id, template_id),
        ).fetchone()
        if not template_row:
            raise KeyError("unknown or inactive institution mission template")
        source = self._public_condition_event_db(
            db, campaign_id, source_event_id, str(template_row["condition_event_type"]), when_dt
        )
        prior = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND template_id=? AND source_event_id=?",
            (campaign_id, template_id, int(source["id"])),
        ).fetchone()
        if prior:
            return {**self._decode_proposal(prior), "created": False}
        if db.execute(
            "SELECT 1 FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone():
            raise ValueError("proposal_id already exists")
        template = self.e._loads(template_row["template_json"])
        supplied_bindings = dict(bindings or {})
        acceptance_actor_binding = self._acceptance_actor_binding(template)
        if acceptance_actor_binding and acceptance_actor_binding in supplied_bindings:
            raise ValueError(
                "institution acceptance actor binding is server-owned at acceptance"
            )
        patron_binding = supplied_bindings.get("patron")
        binding_matches = patron_binding == f"{patron_kind}:{patron_id}" or (
            isinstance(patron_binding, Mapping)
            and str(patron_binding.get("kind") or patron_binding.get("type") or "").lower() == patron_kind
            and str(patron_binding.get("id") or patron_binding.get("entity_id") or "") == patron_id
        )
        if not binding_matches:
            raise ValueError("mission patron binding must exactly match the funded patron")
        quest_id = "imq_" + _digest([campaign_id, proposal_id])[:24]
        source_region = self._source_location_db(db, campaign_id, source)
        template = self._local_mission_template_db(
            db,
            campaign_id,
            template,
            supplied_bindings,
            source_region=source_region,
        )
        commitment_id = "imc_" + _digest([campaign_id, proposal_id])[:24]
        self.politics.reserve_db(
            db,
            campaign_id,
            commitment_id,
            actor_kind=patron_kind,
            actor_id=patron_id,
            resource_kind="currency",
            resource_key=currency_key,
            amount=amount,
            purpose_kind="institution_mission",
            purpose_id=proposal_id,
            revision=int(revision),
            when=when_dt,
            metadata={"proposal_id": proposal_id, "template_id": template_id},
        )
        self.quests.bind_template_db(
            db,
            campaign_id,
            template,
            supplied_bindings,
            revision=int(revision),
            when=when_dt,
            quest_id=quest_id,
            emit=emit,
        )
        source_identity = f"event:{int(source['id'])}"
        now = self.e._now()
        db.execute(
            """INSERT INTO institution_mission_proposals(
                   campaign_id,id,template_id,source_event_id,source_identity,patron_kind,patron_id,
                   commitment_id,currency_key,amount,quest_id,recipient_kind,recipient_id,status,
                   attempt_count,max_attempts,next_retry_world_time,revision,created_world_time,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,'offered',1,?,NULL,?,?,?)""",
            (campaign_id, proposal_id, template_id, int(source["id"]), source_identity,
             patron_kind, patron_id, commitment_id, currency_key, amount, quest_id,
             max_attempts, int(revision), when_dt.isoformat(), now),
        )
        self._emit(db, campaign_id, int(revision), when_dt, emit, "institution_mission_offered",
                   f"Public mission offered: {proposal_id}",
                   {"proposal_id": proposal_id, "quest_id": quest_id, "source_event_id": int(source["id"]), "currency_key": currency_key, "amount": amount},
                   actor_id=patron_id)
        row = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone()
        return {**self._decode_proposal(row), "created": True}

    def _bind_acceptance_actor_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        proposal: Mapping[str, Any],
        character_id: str,
        *,
        verify_only: bool = False,
    ) -> None:
        """Bind one opted-in mission instance to its authoritative accepter."""

        template_row = db.execute(
            """SELECT template_json FROM institution_mission_templates
               WHERE campaign_id=? AND id=? AND active=1""",
            (campaign_id, proposal["template_id"]),
        ).fetchone()
        if not template_row:
            raise KeyError("unknown or inactive institution mission template")
        template = self.e._loads(template_row["template_json"])
        role = self._acceptance_actor_binding(template)
        if role is None:
            return
        runtime = db.execute(
            """SELECT bindings_json,start_event_id FROM quest_runtime_instances
               WHERE campaign_id=? AND quest_id=?""",
            (campaign_id, proposal["quest_id"]),
        ).fetchone()
        if not runtime:
            raise KeyError("institution mission quest runtime is missing")
        stored = self.e._loads(runtime["bindings_json"] or "{}")
        if not isinstance(stored, dict):
            raise TypeError("institution mission quest bindings are malformed")
        current = stored.get(role)
        if current is not None:
            if not isinstance(current, Mapping) or (
                str(current.get("kind")) != "character"
                or str(current.get("id")) != character_id
            ):
                raise ValueError(
                    "institution acceptance actor binding conflicts with mission recipient"
                )
            resolved = stored
        else:
            if verify_only:
                raise ValueError("institution acceptance actor binding is missing")

            supplied = {
                name: {"kind": ref.get("kind"), "id": ref.get("id")}
                for name, ref in stored.items()
                if isinstance(ref, Mapping)
            }
            if len(supplied) != len(stored):
                raise ValueError("institution mission quest bindings are malformed")
            supplied[role] = {"kind": "character", "id": character_id}
            resolved = self.quests._resolve_template_bindings_db(
                db,
                campaign_id,
                dict(template.get("bindings") or {}),
                supplied,
            )
        if verify_only:
            return

        # Offered quests are instantiated before a recipient exists.  Establish
        # an instance-local event floor at first acceptance so matching work
        # performed before consent cannot later complete the accepted mission.
        # Accepted replay uses ``verify_only`` above and therefore never moves
        # this floor past legitimate post-acceptance work.
        acceptance_event_floor = int(
            db.execute(
                "SELECT COALESCE(MAX(id),0) FROM events WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()[0]
        )
        db.execute(
            """UPDATE quest_runtime_instances
               SET bindings_json=?,start_event_id=?,updated_at=?
               WHERE campaign_id=? AND quest_id=?""",
            (
                self.e._dumps(resolved),
                max(int(runtime["start_event_id"]), acceptance_event_floor),
                self.e._now(),
                campaign_id,
                proposal["quest_id"],
            ),
        )

    def validate_offer_reference_db(self, db, campaign_id, proposal_id, character_id, *, term_id=None):
        """Resolve only a local, public offer and its authored terms for this actor."""
        row = db.execute(
            """SELECT p.*,q.title AS quest_title,q.region AS quest_region,
                      q.objectives_json AS quest_objectives_json,t.template_json,
                      d.refused,d.term_id AS selected_term_id
                 FROM institution_mission_proposals p
                 JOIN quests q ON q.campaign_id=p.campaign_id AND q.id=p.quest_id
                 JOIN quest_runtime_instances r ON r.campaign_id=p.campaign_id AND r.quest_id=p.quest_id
                 JOIN institution_mission_templates t ON t.campaign_id=p.campaign_id AND t.id=p.template_id
                 JOIN characters ch ON ch.campaign_id=p.campaign_id AND ch.id=?
                 LEFT JOIN institution_mission_choices d ON d.campaign_id=p.campaign_id
                    AND d.proposal_id=p.id AND d.character_id=ch.id
                WHERE p.campaign_id=? AND p.id=? AND p.status='offered' AND q.status='inactive'
                  AND r.visibility='public' AND ch.status='alive' AND ch.hp>0
                  AND (q.region IS NULL OR q.region=ch.location) AND coalesce(d.refused,0)=0
                  AND NOT (p.patron_kind='character' AND p.patron_id=ch.id)""",
            (character_id, campaign_id, proposal_id),
        ).fetchone()
        if row is None:
            raise KeyError("mission offer is unavailable")
        template = self.e._loads(row["template_json"])
        terms = self._negotiation_terms(template)
        if term_id is not None and not any(term["term_id"] == term_id for term in terms):
            raise KeyError("mission terms are unavailable")
        return dict(row), terms

    def choose_public_mission_db(self, db, campaign_id, proposal_id, character_id, *, term_id=None):
        """Record the character's refusal or selection of a patron-authored option."""
        proposal, terms = self.validate_offer_reference_db(
            db, campaign_id, proposal_id, character_id, term_id=term_id,
        )
        self._require_offer_funding_db(db, campaign_id, proposal)
        db.execute(
            """INSERT INTO institution_mission_choices(campaign_id,proposal_id,character_id,refused,term_id)
                 VALUES(?,?,?,?,?) ON CONFLICT(campaign_id,proposal_id,character_id)
                 DO UPDATE SET refused=excluded.refused,term_id=excluded.term_id""",
            (campaign_id, proposal_id, character_id, int(term_id is None), term_id),
        )
        if term_id is None:
            return {"mission_id": proposal_id, "status": "refused"}
        proposal.update(negotiation_terms=terms, selected_term_id=term_id)
        return {"mission_id": proposal_id, "status": "terms_selected", "mission": self.project_mission(proposal)}

    def _require_offer_funding_db(self, db, campaign_id, proposal):
        commitment = self.politics.get_commitment_db(db, campaign_id, str(proposal["commitment_id"]))
        self._validate_commitment_for_proposal(commitment, proposal)
        remaining = float(commitment["amount"]) - float(commitment["consumed"]) - float(commitment["released"])
        if commitment["status"] != "reserved" or remaining + 1e-9 < float(proposal["amount"]):
            raise ValueError("mission funding is not reserved")

    def accept_public_mission_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        proposal_id: str,
        *,
        character_id: str,
        revision: int,
        when: datetime | str,
        emit: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        proposal_id = self._id(proposal_id, "proposal_id")
        character_id = self._id(character_id, "character_id")
        when_dt = _utc(when)
        proposal = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone()
        if not proposal:
            raise KeyError("unknown institution mission proposal")
        if str(proposal["status"]) == "accepted":
            if str(proposal["recipient_kind"]) == "character" and str(proposal["recipient_id"]) == character_id:
                self._bind_acceptance_actor_db(
                    db,
                    campaign_id,
                    proposal,
                    character_id,
                    verify_only=True,
                )
                return {**self._decode_proposal(proposal), "accepted": False}
            raise ValueError("mission is already accepted by another character")
        if str(proposal["status"]) != "offered":
            raise ValueError("mission is not available for acceptance")
        character = db.execute(
            "SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if not character or str(character["status"]) != "alive" or int(character["hp"]) <= 0:
            raise ValueError("mission recipient must be an alive, capable character")
        quest = db.execute(
            """SELECT q.status,q.region,r.visibility FROM quests q JOIN quest_runtime_instances r
                 ON r.campaign_id=q.campaign_id AND r.quest_id=q.id
               WHERE q.campaign_id=? AND q.id=?""",
            (campaign_id, proposal["quest_id"]),
        ).fetchone()
        if not quest or str(quest["status"]) != "inactive" or str(quest["visibility"]) != "public":
            raise ValueError("mission quest is not an inactive public quest")
        if quest["region"] is not None and str(character["location"] or "") != str(quest["region"]):
            raise ValueError("mission recipient must be at the public mission location")

        offer, terms = self.validate_offer_reference_db(db, campaign_id, proposal_id, character_id)
        self._require_offer_funding_db(db, campaign_id, offer)
        if offer["selected_term_id"] is not None:
            selected = next(term for term in terms if term["term_id"] == offer["selected_term_id"])
            self.quests.extend_pending_deadlines_db(db, campaign_id, proposal["quest_id"], selected["extend_minutes"])
        from .mission_progression_rewards import snapshot_completion_xp_db
        snapshot_completion_xp_db(
            self.e, db, campaign_id, proposal_id, character_id,
            self.e._loads(offer["template_json"]),
        )
        self._bind_acceptance_actor_db(db, campaign_id, proposal, character_id)
        db.execute(
            """UPDATE institution_mission_proposals SET recipient_kind='character',recipient_id=?,
                   status='accepted',revision=?,updated_at=? WHERE campaign_id=? AND id=?""",
            (character_id, int(revision), self.e._now(), campaign_id, proposal_id),
        )
        db.execute(
            "UPDATE quests SET status='active',updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._now(), campaign_id, proposal["quest_id"]),
        )
        self._emit(db, campaign_id, int(revision), when_dt, emit, "institution_mission_accepted",
                   f"Public mission accepted: {proposal_id}",
                   {"proposal_id": proposal_id, "quest_id": proposal["quest_id"]}, actor_id=character_id)
        row = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone()
        return {**self._decode_proposal(row), "accepted": True}
    def project_mission(self, proposal: Mapping[str, Any]) -> dict[str, Any]:
        """Return the deliberately small public projection of a mission row.

        Callers must supply a row obtained through this kernel's campaign-scoped
        queries; commitment, source, retry, and receipt state are never public.
        """
        objectives = proposal.get("quest_objectives")
        if objectives is None:
            objectives = self.e._loads(str(proposal.get("quest_objectives_json") or "[]"))
        if not isinstance(objectives, list):
            objectives = []
        return {
            "proposal_id": str(proposal["id"]),
            "quest_id": str(proposal["quest_id"]),
            "title": str(proposal.get("quest_title") or ""),
            "region": proposal.get("quest_region"),
            "objectives": [str(item) for item in objectives if isinstance(item, str)],
            "currency_key": str(proposal["currency_key"]),
            "amount": float(proposal["amount"]),
            "status": str(proposal["status"]),
            **({"offered_reward": {"xp": int(proposal["offered_completion_xp"])}
                } if proposal.get("offered_completion_xp") is not None else {}),
            **({"accepted_reward": {"xp": int(proposal["accepted_completion_xp"])}
                } if proposal.get("accepted_completion_xp") is not None else {}),
            **({"negotiation_terms": proposal["negotiation_terms"]} if proposal.get("negotiation_terms") else {}),
            **({"selected_term_id": proposal["selected_term_id"]} if proposal.get("selected_term_id") else {}),
        }

    def available_missions_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        character_id: str,
        when: datetime | str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List only funded local public offers visible to one capable character."""
        self._require_campaign_db(db, campaign_id)
        character_id = self._id(character_id, "character_id")
        when_dt = _utc(when)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("limit must be an integer from 1 to 50")
        character = db.execute(
            "SELECT status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, character_id),
        ).fetchone()
        if not character or str(character["status"]) != "alive" or int(character["hp"]) <= 0:
            return []
        rows = db.execute(
            """SELECT p.*,q.title AS quest_title,q.region AS quest_region,
                      q.objectives_json AS quest_objectives_json,r.visibility AS quest_visibility,
                      c.actor_kind AS commitment_actor_kind,c.actor_id AS commitment_actor_id,
                      c.resource_kind AS commitment_resource_kind,c.resource_key AS commitment_resource_key,
                      c.amount AS commitment_amount,c.consumed AS commitment_consumed,
                      c.released AS commitment_released,c.status AS commitment_status,
                      c.purpose_kind AS commitment_purpose_kind,c.purpose_id AS commitment_purpose_id,
                      c.metadata_json AS commitment_metadata_json,
                      t.template_json AS institution_template_json,d.term_id AS selected_term_id
               FROM institution_mission_proposals p
               JOIN quests q ON q.campaign_id=p.campaign_id AND q.id=p.quest_id
               JOIN quest_runtime_instances r ON r.campaign_id=p.campaign_id AND r.quest_id=p.quest_id
               JOIN politics_commitments c ON c.campaign_id=p.campaign_id AND c.id=p.commitment_id
               JOIN institution_mission_templates t
                 ON t.campaign_id=p.campaign_id AND t.id=p.template_id
               LEFT JOIN institution_mission_choices d ON d.campaign_id=p.campaign_id
                 AND d.proposal_id=p.id AND d.character_id=?
               WHERE p.campaign_id=? AND p.status='offered' AND q.status='inactive'
                 AND r.visibility='public' AND c.status='reserved'
                 AND coalesce(d.refused,0)=0
                 AND NOT (p.patron_kind='character' AND p.patron_id=?)
                 AND p.created_world_time<=?
               ORDER BY p.created_world_time,p.id LIMIT ?""",
            (character_id, campaign_id, character_id, when_dt.isoformat(), limit * 4),
        ).fetchall()
        offers: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            if item.get("quest_region") is not None and str(character["location"] or "") != str(item["quest_region"]):
                continue
            commitment = {
                "actor_kind": item["commitment_actor_kind"],
                "actor_id": item["commitment_actor_id"],
                "resource_kind": item["commitment_resource_kind"],
                "resource_key": item["commitment_resource_key"],
                "amount": item["commitment_amount"],
                "consumed": item["commitment_consumed"],
                "released": item["commitment_released"],
                "status": item["commitment_status"],
                "purpose_kind": item["commitment_purpose_kind"],
                "purpose_id": item["commitment_purpose_id"],
                "metadata": self.e._loads(item["commitment_metadata_json"] or "{}"),
            }
            try:
                self._validate_commitment_for_proposal(commitment, item)
            except (KeyError, TypeError, ValueError):
                continue
            remaining = float(commitment["amount"]) - float(commitment["consumed"]) - float(commitment["released"])
            if remaining + 1e-9 < float(item["amount"]):
                continue
            from .mission_progression_rewards import completion_xp
            template = self.e._loads(item["institution_template_json"])
            offered_xp = completion_xp(template)
            if offered_xp is not None:
                item["offered_completion_xp"] = offered_xp
            item["negotiation_terms"] = self._negotiation_terms(template)
            offers.append(self.project_mission(item))
            if len(offers) >= limit:
                break
        return offers

    def project_mission_db(
        self, db: sqlite3.Connection, campaign_id: str, proposal_id: str, *, character_id: str
    ) -> dict[str, Any]:
        """Project an accepted mission only to the character that accepted it."""
        proposal_id = self._id(proposal_id, "proposal_id")
        character_id = self._id(character_id, "character_id")
        row = db.execute(
            """SELECT p.*,q.title AS quest_title,q.region AS quest_region,
                      q.objectives_json AS quest_objectives_json,r.visibility AS quest_visibility
                      ,s.xp_award AS accepted_completion_xp,d.term_id AS selected_term_id
               FROM institution_mission_proposals p
               JOIN quests q ON q.campaign_id=p.campaign_id AND q.id=p.quest_id
               JOIN quest_runtime_instances r ON r.campaign_id=p.campaign_id AND r.quest_id=p.quest_id
               LEFT JOIN institution_mission_progression_snapshots s
                 ON s.campaign_id=p.campaign_id AND s.proposal_id=p.id
               LEFT JOIN institution_mission_choices d ON d.campaign_id=p.campaign_id
                 AND d.proposal_id=p.id AND d.character_id=p.recipient_id
               WHERE p.campaign_id=? AND p.id=? AND p.recipient_kind='character'
                 AND p.recipient_id=? AND r.visibility='public'""",
            (campaign_id, proposal_id, character_id),
        ).fetchone()
        if not row:
            raise KeyError("no public mission projection for this character")
        projection = self.project_mission(dict(row))
        quest = self.quests.public_projection_db(db, campaign_id, projection["quest_id"])
        projection.update(quest_status=quest["status"], objective_progress=quest["nodes"])
        return projection

    def active_missions_db(self, db, campaign_id, character_id) -> list[dict[str, Any]]:
        rows = db.execute(
            """SELECT p.id FROM institution_mission_proposals p JOIN quest_runtime_instances r
                 ON r.campaign_id=p.campaign_id AND r.quest_id=p.quest_id
                WHERE p.campaign_id=? AND p.recipient_kind='character' AND p.recipient_id=?
                  AND p.status='accepted' AND r.visibility='public' ORDER BY p.id LIMIT 30""",
            (campaign_id, character_id),
        ).fetchall()
        return [self.project_mission_db(db, campaign_id, row["id"], character_id=character_id) for row in rows]


    def defer_mission_retry_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        proposal_id: str,
        *,
        next_retry_world_time: datetime | str,
        revision: int,
    ) -> dict[str, Any]:
        proposal_id = self._id(proposal_id, "proposal_id")
        due = _utc(next_retry_world_time)
        row = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone()
        if not row:
            raise KeyError("unknown institution mission proposal")
        if str(row["status"]) != "offered":
            raise ValueError("only offered missions may be retried")
        if int(row["attempt_count"]) >= int(row["max_attempts"]):
            raise ValueError("mission retry limit reached")
        db.execute(
            """UPDATE institution_mission_proposals SET attempt_count=attempt_count+1,
                   next_retry_world_time=?,revision=?,updated_at=? WHERE campaign_id=? AND id=?""",
            (due.isoformat(), int(revision), self.e._now(), campaign_id, proposal_id),
        )
        return self._decode_proposal(db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone())

    def settle_mission_terminal_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        quest_transition_receipt: Mapping[str, Any],
        *,
        revision: int,
        when: datetime | str,
        emit: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        receipt = dict(quest_transition_receipt)
        transition = str(receipt.get("transition_kind"))
        terminal = {"quest_completed": "completed", "quest_failed": "failed"}.get(transition)
        if str(receipt.get("campaign_id")) != campaign_id or terminal is None:
            raise ValueError("terminal receipt must be this campaign's quest transition")
        receipt_id = self._id(receipt.get("receipt_id"), "terminal_transition_receipt_id")
        canonical = db.execute(
            """SELECT campaign_id,receipt_id,quest_id,transition_kind,after_status FROM quest_transition_receipts
               WHERE campaign_id=? AND receipt_id=?""",
            (campaign_id, receipt_id),
        ).fetchone()
        if not canonical:
            raise KeyError("unknown canonical quest terminal receipt")
        if (
            str(canonical["transition_kind"]) != transition
            or str(canonical["after_status"]) != terminal
            or str(canonical["quest_id"]) != str(receipt.get("quest_id"))
        ):
            raise ValueError("terminal receipt does not canonically end this quest")
        proposal = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND quest_id=?",
            (campaign_id, self._id(receipt.get("quest_id"), "quest_id")),
        ).fetchone()
        if not proposal:
            return {"matched": False, "paid": False}
        quest = db.execute(
            "SELECT status FROM quests WHERE campaign_id=? AND id=?",
            (campaign_id, proposal["quest_id"]),
        ).fetchone()
        if not quest or str(quest["status"]) != terminal:
            raise ValueError(
                "canonical terminal receipt does not match the mission quest status"
            )
        if terminal == "failed":
            if proposal["status"] not in {"accepted", "cancelled"}:
                return {"matched": True, "paid": False}
            return {"matched": True, "paid": False, **self.cancel_mission_db(
                db, campaign_id, str(proposal["id"]), revision=revision, when=when, emit=emit,
                terminal_transition_receipt_id=receipt_id,
            )}
        prior = db.execute(
            """SELECT * FROM institution_mission_settlement_receipts
               WHERE campaign_id=? AND proposal_id=? AND kind='paid'""",
            (campaign_id, proposal["id"]),
        ).fetchone()
        if prior:
            return {"matched": True, "paid": False, "replayed": True, "receipt": dict(prior)}
        if str(proposal["status"]) != "accepted" or proposal["recipient_kind"] != "character" or not proposal["recipient_id"]:
            raise ValueError("completed institution mission lacks an accepted character recipient")
        character = db.execute(
            "SELECT id FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, proposal["recipient_id"]),
        ).fetchone()
        # Receiving an already-earned reward is a passive ledger consequence,
        # not a character action. Incapacity cannot stall the entire scheduler.
        # A deceased character's existing account retains its assets; this does
        # not resurrect it or decide inheritance outside its owning domain.
        if not character:
            raise ValueError("completed institution mission recipient no longer exists")
        commitment = self.politics.get_commitment_db(db, campaign_id, str(proposal["commitment_id"]))
        self._validate_commitment_for_proposal(commitment, proposal)
        if str(commitment["status"]) != "reserved" or float(commitment["amount"]) - float(commitment["consumed"]) - float(commitment["released"]) + 1e-9 < float(proposal["amount"]):
            raise ValueError("mission funding is not reserved")
        when_dt = _utc(when)
        settlement_id = "imsp_" + _digest([campaign_id, proposal["id"], "paid"])[:24]
        self.politics.release_commitment_db(db, campaign_id, str(proposal["commitment_id"]), float(proposal["amount"]))
        if (proposal["patron_kind"], proposal["patron_id"]) != ("character", proposal["recipient_id"]):
            self.economy._transfer_balance_db(
                db, campaign_id, str(proposal["patron_kind"]), str(proposal["patron_id"]),
                "character", str(proposal["recipient_id"]), str(proposal["currency_key"]), float(proposal["amount"]),
            )
        material = {"proposal_id": proposal["id"], "terminal_transition_receipt_id": receipt_id,
                    "kind": "paid", "amount": float(proposal["amount"]), "currency_key": proposal["currency_key"]}
        db.execute(
            """INSERT INTO institution_mission_settlement_receipts(
                   campaign_id,id,proposal_id,kind,terminal_transition_receipt_id,amount,currency_key,
                   revision,world_time,result_digest,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (campaign_id, settlement_id, proposal["id"], "paid", receipt_id, float(proposal["amount"]),
             proposal["currency_key"], int(revision), when_dt.isoformat(), _digest(material), self.e._now()),
        )
        from .mission_progression_rewards import award_snapshotted_completion_xp_db
        progression = award_snapshotted_completion_xp_db(
            self.e, db, campaign_id, str(proposal["id"]),
            str(proposal["recipient_id"]), settlement_id,
        )
        if progression is not None:
            material["completion_progression"] = progression
            db.execute(
                """UPDATE institution_mission_settlement_receipts SET result_digest=?
                   WHERE campaign_id=? AND id=?""",
                (_digest(material), campaign_id, settlement_id),
            )
        db.execute(
            "UPDATE institution_mission_proposals SET status='paid',revision=?,updated_at=? WHERE campaign_id=? AND id=?",
            (int(revision), self.e._now(), campaign_id, proposal["id"]),
        )
        event_payload = {"proposal_id": proposal["id"], "quest_id": proposal["quest_id"],
                         "amount": float(proposal["amount"]), "currency_key": proposal["currency_key"]}
        if progression is not None:
            event_payload["completion_progression"] = progression
        self._emit(db, campaign_id, int(revision), when_dt, emit, "institution_mission_paid",
                   f"Mission funded: {proposal['id']}", event_payload,
                   actor_id=str(proposal["recipient_id"]))
        return {"matched": True, "paid": True, "receipt_id": settlement_id}

    def cancel_mission_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        proposal_id: str,
        *,
        revision: int,
        when: datetime | str,
        emit: Callable[..., Any] | None = None,
        terminal_transition_receipt_id: str | None = None,
    ) -> dict[str, Any]:
        proposal_id = self._id(proposal_id, "proposal_id")
        proposal = db.execute(
            "SELECT * FROM institution_mission_proposals WHERE campaign_id=? AND id=?",
            (campaign_id, proposal_id),
        ).fetchone()
        if not proposal:
            raise KeyError("unknown institution mission proposal")
        existing = db.execute(
            """SELECT * FROM institution_mission_settlement_receipts
               WHERE campaign_id=? AND proposal_id=? AND kind='refunded'""",
            (campaign_id, proposal_id),
        ).fetchone()
        if existing:
            return {"cancelled": False, "replayed": True, "receipt": dict(existing)}
        if str(proposal["status"]) in {"paid", "cancelled"}:
            raise ValueError("mission cannot be cancelled")
        when_dt = _utc(when)
        commitment = self.politics.get_commitment_db(db, campaign_id, str(proposal["commitment_id"]))
        self._validate_commitment_for_proposal(commitment, proposal)
        if (
            str(commitment["status"]) != "reserved"
            or float(commitment["amount"]) - float(commitment["consumed"])
            - float(commitment["released"]) + 1e-9 < float(proposal["amount"])
        ):
            raise ValueError("mission funding is not reserved")
        self.politics.release_commitment_db(db, campaign_id, str(proposal["commitment_id"]), float(proposal["amount"]))
        db.execute("UPDATE quests SET status='abandoned',updated_at=? WHERE campaign_id=? AND id=? AND status IN ('inactive','active')",
                   (self.e._now(), campaign_id, proposal["quest_id"]))
        material = {"proposal_id": proposal_id, "kind": "refunded", "amount": float(proposal["amount"]), "currency_key": proposal["currency_key"]}
        if terminal_transition_receipt_id is not None:
            material["terminal_transition_receipt_id"] = terminal_transition_receipt_id
        receipt_id = "imsr_" + _digest([campaign_id, proposal_id, "refunded"])[:24]
        db.execute(
            """INSERT INTO institution_mission_settlement_receipts(
                   campaign_id,id,proposal_id,kind,terminal_transition_receipt_id,amount,currency_key,
                   revision,world_time,result_digest,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (campaign_id, receipt_id, proposal_id, "refunded", terminal_transition_receipt_id, float(proposal["amount"]),
             proposal["currency_key"], int(revision), when_dt.isoformat(), _digest(material), self.e._now()),
        )
        db.execute("UPDATE institution_mission_proposals SET status='cancelled',revision=?,updated_at=? WHERE campaign_id=? AND id=?",
                   (int(revision), self.e._now(), campaign_id, proposal_id))
        self._emit(db, campaign_id, int(revision), when_dt, emit, "institution_mission_refunded",
                   f"Mission funding released: {proposal_id}", {"proposal_id": proposal_id, "amount": float(proposal["amount"]), "currency_key": proposal["currency_key"]}, actor_id=str(proposal["patron_id"]))
        return {"cancelled": True, "receipt_id": receipt_id}

    def _emit(
        self, db: sqlite3.Connection, campaign_id: str, revision: int, when: datetime,
        emit: Callable[..., Any] | None, event_type: str, summary: str, payload: dict[str, Any], *, actor_id: str | None,
    ) -> int:
        if emit:
            value = emit(event_type, summary, payload, None, when, sensitivity="PUBLIC", scope_type="WORLD")
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        return self.e._insert_event(db, campaign_id, revision, event_type, summary, actor_id=actor_id,
                                    payload=payload, world_time_override=when.isoformat(), sensitivity="PUBLIC", scope_type="WORLD")
