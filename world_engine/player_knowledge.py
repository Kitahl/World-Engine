"""Actor-scoped public knowledge journal and local speech.

This adapter is deliberately a projection over the canonical epistemic backend.
It creates no facts and accepts no caller-authored claim value.  Journal entries
are the controlled character's beliefs. Deliberate lies negate Boolean beliefs.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .knowledge_transfer import transfer_denial_db, transfer_information_db
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .public_visibility import (
    PERSON_STATS_SQL,
    is_publicly_visible,
    public_visibility_sql,
)
from .simulation import SimulationKernel

PLAYER_KNOWLEDGE_VERSION = "WE-PLAYER-KNOWLEDGE-1.0"
TELL_DURATION_MINUTES = 5
MAX_KNOWN_INFORMATION = 100
MAX_LOCAL_RECIPIENTS = 50
SPEECH = {"tell": ("speech", 1.0), "share_secret": ("confidence", 1.0),
          "spread_rumor": ("rumor", .5), "lie": ("denial", .75), "contradict": ("correction", 1.0)}

Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]


class _ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, validate_default=True, allow_inf_nan=False
    )


class _KnowledgeRead(_ContractModel):
    action: Literal["options", "journal"]


class _KnowledgeTell(_ContractModel):
    action: Literal["tell", "share_secret", "spread_rumor", "lie", "contradict"]
    npc_id: Identifier
    fact_id: Identifier


KnowledgeContract = Annotated[
    _KnowledgeRead | _KnowledgeTell,
    Field(discriminator="action"),
]


class PlayerKnowledgeError(ValueError):
    """Stable rejection at the public knowledge boundary."""


class PlayerKnowledgeKernel:
    """Read one character's beliefs and transmit them to a local NPC."""

    def __init__(self, engine: Any) -> None:
        from .turn_router import TurnRouter

        self.e = engine
        self.router = TurnRouter(engine)

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(str(value or ""))
        except (TypeError, ValueError) as exc:
            raise PlayerKnowledgeError(f"{field} is unavailable") from exc

    def _actor_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> sqlite3.Row:
        actor = db.execute(
            """SELECT id,location,status,hp FROM characters
                 WHERE campaign_id=? AND id=?""",
            (campaign_id, actor_id),
        ).fetchone()
        if (
            actor is None
            or str(actor["status"] or "") != "alive"
            or int(actor["hp"] or 0) <= 0
            or not str(actor["location"] or "")
        ):
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        slot = db.execute(
            """SELECT active_character_id FROM save_slots
                 WHERE campaign_id=? AND status='active'""",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PLAYER_KNOWLEDGE_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")
        return actor

    def _require_not_in_combat_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> None:
        from .action_references import _active_actor_combat_ids_db

        if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
            raise PlayerKnowledgeError("knowledge interaction is unavailable")

    def _local_npc_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        *,
        location_id: str,
    ) -> sqlite3.Row:
        npc = db.execute(
            f"""SELECT id,name,location,status,hp,stats_json FROM npcs
                 WHERE campaign_id=? AND id=?
                   AND {public_visibility_sql("stats_json")} AND {PERSON_STATS_SQL}""",
            (campaign_id, npc_id),
        ).fetchone()
        if (
            npc is None
            or str(npc["location"] or "") != location_id
            or str(npc["status"] or "") != "alive"
            or int(npc["hp"] or 0) <= 0
        ):
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        stats = self.e._loads(npc["stats_json"] or "{}")
        if (
            not is_publicly_visible(stats)
        ):
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        return npc

    def _belief_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        fact_id: str,
        *,
        require_tellable: bool,
        world_time: str | None = None,
    ) -> sqlite3.Row:
        row = db.execute(
            """SELECT b.fact_id,b.belief_value_json,b.confidence,b.status,b.provenance_json,
                      b.acquired_world_time,b.last_confirmed_world_time,
                      f.subject_key,f.predicate,f.object_type,f.status AS fact_status,
                      f.valid_from,f.valid_to
                 FROM we4_beliefs b
                 JOIN we4_facts f
                   ON f.campaign_id=b.campaign_id AND f.fact_id=b.fact_id
                WHERE b.campaign_id=? AND b.believer_key=? AND b.fact_id=?""",
            (campaign_id, f"character:{actor_id}", fact_id),
        ).fetchone()
        if row is None:
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        if require_tellable:
            when = datetime.fromisoformat(
                world_time
                or str(
                    db.execute(
                        "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()["world_time"]
                )
            )
            valid_from = (
                datetime.fromisoformat(str(row["valid_from"]))
                if row["valid_from"]
                else None
            )
            valid_to = (
                datetime.fromisoformat(str(row["valid_to"]))
                if row["valid_to"]
                else None
            )
            if (
                str(row["status"]) != "believes"
                or float(row["confidence"]) < 0.1
                or str(row["fact_status"]) == "retracted"
                or (valid_from is not None and valid_from > when)
                or (valid_to is not None and valid_to <= when)
            ):
                raise PlayerKnowledgeError("knowledge interaction is unavailable")
        return row

    def _source_kind(self, row):
        source = self.e._loads(row["provenance_json"])
        if isinstance(source, dict) and source.get("source") == "player_discovery":
            kind = source.get("claim_kind")
            if kind in ("fact", "secret", "rumor"):
                return kind
        if isinstance(source, dict) and source.get("channel") == "rumor":
            return "rumor"
        return "belief"

    def _speech_options(self, row):
        actions = ["tell", "spread_rumor"]
        if self._source_kind(row) == "secret":
            actions.append("share_secret")
        value = self.e._loads(row["belief_value_json"])
        if type(value) is bool or (isinstance(value, dict) and set(value) == {"value"} and type(value["value"]) is bool):
            actions.append("lie")
        return actions

    def _journal_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> dict[str, Any]:
        actor = self._actor_db(db, campaign_id, actor_id)
        rows = db.execute(
            """SELECT b.fact_id,b.belief_value_json,b.confidence,b.status,b.provenance_json,
                      b.acquired_world_time,b.last_confirmed_world_time,
                      f.subject_key,f.predicate,f.object_type,f.status AS fact_status,
                      f.valid_from,f.valid_to
                 FROM we4_beliefs b
                 JOIN we4_facts f
                   ON f.campaign_id=b.campaign_id AND f.fact_id=b.fact_id
                WHERE b.campaign_id=? AND b.believer_key=?
                ORDER BY b.updated_at DESC,b.fact_id
                LIMIT ?""",
            (campaign_id, f"character:{actor_id}", MAX_KNOWN_INFORMATION + 1),
        ).fetchall()
        world_time = str(
            db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()[
                "world_time"
            ]
        )
        entries: list[dict[str, Any]] = []
        history = db.execute(
            """SELECT fact_id,channel,world_time FROM we4_information_transfers
               WHERE campaign_id=? AND sender_key=? AND json_extract(payload_json,'$.public_action')='player.knowledge.interact'
               ORDER BY world_time DESC,rowid DESC LIMIT 50""", (campaign_id, f"character:{actor_id}"),
        ).fetchall()
        channels = {channel: action for action, (channel, _) in SPEECH.items()}
        statements = {}
        for sent in history:
            if sent["channel"] in channels:
                statements.setdefault(sent["fact_id"], []).append(
                    {"action": channels[sent["channel"]], "world_time": sent["world_time"]})
        for row in rows[:MAX_KNOWN_INFORMATION]:
            recent = statements.get(row["fact_id"], [])
            actions = self._speech_options(row) if row["status"] == "believes" and row["confidence"] >= .1 else []
            if "lie" in actions and any(item["action"] == "lie" for item in recent):
                actions.append("contradict")
            entries.append(
                {
                    "fact_id": str(row["fact_id"]),
                    "subject_key": str(row["subject_key"]),
                    "predicate": str(row["predicate"]),
                    "object_type": str(row["object_type"]),
                    "belief_value": self.e._loads(str(row["belief_value_json"])),
                    "uncertainty": {
                        "status": str(row["status"]),
                        "confidence": float(row["confidence"]),
                    },
                    "acquired_world_time": str(row["acquired_world_time"]),
                    "last_confirmed_world_time": (
                        str(row["last_confirmed_world_time"])
                        if row["last_confirmed_world_time"]
                        else None
                    ),
                    "epistemic_authority": "BELIEF",
                    "source_kind": self._source_kind(row),
                    "statements": recent,
                    "speech_actions": actions,
                }
            )
        return {
            "version": PLAYER_KNOWLEDGE_VERSION,
            "action": "journal",
            "location_id": str(actor["location"]),
            "world_time": world_time,
            "entries": entries,
            "entries_truncated": len(rows) > MAX_KNOWN_INFORMATION,
            "duration_minutes": 0,
            "limits": (
                "Entries are the controlled character's beliefs, including uncertainty; "
                "they are not assertions of canonical truth."
            ),
        }

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> dict[str, Any]:
        journal = self._journal_db(db, campaign_id, actor_id)
        self._require_not_in_combat_db(db, campaign_id, actor_id)
        rows = db.execute(
            f"""SELECT id,name,stats_json FROM npcs
                WHERE campaign_id=? AND location=? AND status='alive' AND hp>0
                  AND {public_visibility_sql("stats_json")} AND {PERSON_STATS_SQL}
                ORDER BY name,id LIMIT ?""",
            (campaign_id, journal["location_id"], MAX_LOCAL_RECIPIENTS + 1),
        ).fetchall()
        return {
            "version": PLAYER_KNOWLEDGE_VERSION,
            "action": "options",
            "location_id": journal["location_id"],
            "known_information": journal["entries"],
            "known_information_truncated": journal["entries_truncated"],
            "local_recipients": [
                {"npc_id": str(row["id"]), "name": str(row["name"])}
                for row in rows[:MAX_LOCAL_RECIPIENTS]
            ],
            "local_recipients_truncated": len(rows) > MAX_LOCAL_RECIPIENTS,
            "duration_minutes": 0,
            "limits": {
                "knowledge": journal["limits"],
                "tell": (
                    "Tell copies only a currently held qualifying belief to one living "
                    "local person. It accepts no claim text, truth value, or outcome."
                ),
            },
        }

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        with self.e._db() as db:
            return self._options_db(db, campaign_id, actor_id)

    def journal_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        with self.e._db() as db:
            return self._journal_db(db, campaign_id, actor_id)

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        action = str(parameters.get("action") or "")
        actor = self._actor_db(db, campaign_id, actor_id)
        self._require_not_in_combat_db(db, campaign_id, actor_id)
        if action in {"options", "journal"}:
            return {"action": action, "actor_id": actor_id}
        if action not in SPEECH:
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        npc_id = self._id(parameters.get("npc_id"), "NPC")
        fact_id = self._id(parameters.get("fact_id"), "fact")
        self._local_npc_db(
            db,
            campaign_id,
            npc_id,
            location_id=str(actor["location"]),
        )
        belief = self._belief_db(
            db, campaign_id, actor_id, fact_id, require_tellable=True
        )
        actions = self._speech_options(belief)
        if action == "contradict" and "lie" in actions:
            # Only the speaker's last statement can authorize a correction.
            # The listener's private knowledge is never consulted.
            prior = db.execute(
                """SELECT channel,payload_json FROM we4_information_transfers
                   WHERE campaign_id=? AND sender_key=? AND receiver_key=? AND fact_id=?
                   ORDER BY world_time DESC,rowid DESC LIMIT 1""",
                (campaign_id, f"character:{actor_id}", f"npc:{npc_id}", fact_id),
            ).fetchone()
            if prior and prior["channel"] == "denial":
                payload = self.e._loads(prior["payload_json"])
                value = self.e._loads(belief["belief_value_json"])
                current = value if type(value) is bool else value["value"]
                if payload.get("public_action") == "player.knowledge.interact" and payload.get("stated") is not current and type(payload.get("stated")) is bool:
                    actions.append("contradict")
        if action not in actions:
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        return {
            "action": action,
            "actor_id": actor_id,
            "npc_id": npc_id,
            "fact_id": fact_id,
        }

    def quote_duration(
        self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> int:
        if str(parameters.get("action") or "") in {"options", "journal"}:
            return 0
        with self.e._db() as db:
            self.validate_references_db(db, campaign_id, actor_id, parameters)
        return TELL_DURATION_MINUTES

    @staticmethod
    def _public_tell_result(
        transfer_result: Mapping[str, Any], npc_id: str, *, action: str, replay: bool
    ) -> dict[str, Any]:
        transfer = transfer_result["transfer"]
        return {
            "version": PLAYER_KNOWLEDGE_VERSION,
            "action": action,
            "fact_id": str(transfer["fact_id"]),
            "npc_id": npc_id,
            "transmitted": True,
            "duration_minutes": TELL_DURATION_MINUTES,
            "world_time": str(transfer["world_time"]),
            "revision": int(transfer_result["revision"]),
            "idempotent_replay": replay,
            "limits": (
                "The character made a statement. The NPC's private "
                "interpretation is not disclosed; this does not establish canonical "
                "truth or compel an NPC action."
            ),
        }

    def dispatch(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise PlayerKnowledgeError("knowledge interaction is unavailable")
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        values = dict(payload)
        action = str(values.pop("action", ""))
        execution_key = values.pop("_server_execution_key", None)
        if action == "options":
            if values:
                raise PlayerKnowledgeError("knowledge parameters are not exact")
            return self.options_for_actor(campaign_id, actor_id)
        if action == "journal":
            if values:
                raise PlayerKnowledgeError("knowledge parameters are not exact")
            return self.journal_for_actor(campaign_id, actor_id)
        if (
            action not in SPEECH
            or set(values) != {"npc_id", "fact_id"}
            or not isinstance(execution_key, str)
            or not execution_key
        ):
            raise PlayerKnowledgeError("knowledge parameters are not exact")
        npc_id = self._id(values["npc_id"], "NPC")
        fact_id = self._id(values["fact_id"], "fact")
        transfer_id = self._id(execution_key, "server execution key")
        channel, credibility = SPEECH[action]
        transfer = transfer_denial_db if action == "lie" else transfer_information_db
        transfer_payload = {
            "public_action": "player.knowledge.interact",
            "character_id": actor_id,
            "npc_id": npc_id,
        }

        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT world_time,payload_json FROM we4_information_transfers
                    WHERE campaign_id=? AND transfer_id=?""",
                (campaign_id, transfer_id),
            ).fetchone()
            if prior is not None:
                if action == "lie":
                    transfer_payload["stated"] = self.e._loads(prior["payload_json"]).get("stated")
                replay = transfer(
                    self.router,
                    db,
                    campaign_id,
                    fact_id,
                    {"type": "npc", "id": npc_id},
                    sender={"type": "character", "id": actor_id},
                    transfer_id=transfer_id,
                    world_time=str(prior["world_time"]),
                    channel=channel, credibility=credibility,
                    payload=transfer_payload,
                )
                return self._public_tell_result(replay, npc_id, action=action, replay=True)

            # Selection is not a reservation. Time simulation may move or
            # incapacitate either participant or expire the fact, so all live
            # prerequisites are checked again after the authoritative advance.
            self.validate_references_db(
                db,
                campaign_id,
                actor_id,
                {"action": action, "npc_id": npc_id, "fact_id": fact_id},
            )
            simulation = SimulationKernel(self.e).advance_db(
                db,
                campaign_id,
                TELL_DURATION_MINUTES,
                reason="A character spoke to a local NPC.",
            )
            world_time = str(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"]
            )
            self.validate_references_db(
                db,
                campaign_id,
                actor_id,
                {"action": action, "npc_id": npc_id, "fact_id": fact_id},
            )
            if action == "lie":
                held = self._belief_db(db, campaign_id, actor_id, fact_id, require_tellable=True)
                value = self.e._loads(held["belief_value_json"])
                transfer_payload["stated"] = not (value if type(value) is bool else value["value"])
            result = transfer(
                self.router,
                db,
                campaign_id,
                fact_id,
                {"type": "npc", "id": npc_id},
                sender={"type": "character", "id": actor_id},
                transfer_id=transfer_id,
                revision=int(simulation["revision"]),
                world_time=world_time,
                channel=channel, credibility=credibility,
                payload=transfer_payload,
            )
            return self._public_tell_result(result, npc_id, action=action, replay=False)


def _resolve(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    if actor_kind != "character" or not actor_id:
        raise ValueError("knowledge interaction is unavailable")
    canonical = dict(parameters)
    with engine._db() as db:
        PlayerKnowledgeKernel(engine).validate_references_db(
            db, campaign_id, actor_id, canonical
        )
    return canonical


def _quote(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    return PlayerKnowledgeKernel(engine).quote_duration(
        campaign_id, actor_id, parameters
    )


def _execute(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    return PlayerKnowledgeKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str
) -> dict[str, Any]:
    return _execute(
        engine, campaign_id, actor_kind, actor_id, {"action": "options"}
    )


KNOWLEDGE_PROVIDER = PublicActionProvider(
    capability_id="player.knowledge.interact",
    version="1.0.0",
    domain="actor_scoped_knowledge",
    mode="SIMULATED",
    contract_type=KnowledgeContract,
    reference_resolver_name="player.knowledge.resolve",
    time_quote_name="player.knowledge.quote",
    executor_name="player.knowledge.execute",
    context_projection_name="player.knowledge.project",
    reference_resolver=_resolve,
    time_quote=_quote,
    executor=_execute,
    context_projector=_project,
    discovery=DiscoveryProjection(
        description="Review beliefs and your statements. Share secrets, spread rumors, lie or correct your own lie.",
        discovery="Use speech_actions for a held belief. Pass fact_id and npc_id. A correction requires the original listener.",
        projection="Return only the controlled character's belief values and uncertainty. Never project canonical fact values, foreign beliefs, private NPC state, or raw transfer provenance.",
        time="Options and journal take zero minutes. Each statement takes five minutes including the belief transfer.",
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=895,
    write_domains=("events", "we4_beliefs", "we4_information_transfers", "world_time"),
    metadata={"discovery_entry_actions": ["options", "journal"]},
)


__all__ = [
    "KNOWLEDGE_PROVIDER",
    "MAX_KNOWN_INFORMATION",
    "MAX_LOCAL_RECIPIENTS",
    "PLAYER_KNOWLEDGE_VERSION",
    "TELL_DURATION_MINUTES",
    "KnowledgeContract",
    "PlayerKnowledgeError",
    "PlayerKnowledgeKernel",
]
