"""Strict same-transaction information transfer over the canonical knowledge tables."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any


def _unit(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be numeric")
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= 1:
        raise ValueError(f"{name} must be finite and between zero and one")
    return number


def _utc(value: str | datetime) -> datetime:
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def transfer_information_db(
    router: Any, db: Any, campaign_id: str, fact_id: str, receiver: Any, **kwargs: Any,
) -> dict[str, Any]:
    """Strict transfers always send the qualifying belief unchanged."""
    return _transfer_db(router, db, campaign_id, fact_id, receiver, negate=False, **kwargs)


def transfer_denial_db(
    router: Any, db: Any, campaign_id: str, fact_id: str, receiver: Any, **kwargs: Any,
) -> dict[str, Any]:
    """A deliberate denial states the opposite of a held Boolean proposition."""
    return _transfer_db(router, db, campaign_id, fact_id, receiver, negate=True, **kwargs)


def _transfer_db(
    router: Any, db: Any, campaign_id: str, fact_id: str, receiver: Any, *,
    negate: bool,
    sender: Any, transfer_id: str, revision: int | None = None,
    world_time: str | datetime | None = None, channel: str = "speech",
    credibility: float = 1.0, distortion: float = 0.0,
    minimum_sender_confidence: float = 0.1, parent_transfer_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive speech only from a held belief, never undisclosed canonical truth.

    The caller owns the outer write transaction. Replay is checked before live
    prerequisites: later death or a changed belief cannot rewrite old history.
    This API intentionally does not claim that a confidently held belief is true.
    """
    e = router.e
    if not db.in_transaction:
        raise RuntimeError("information transfer requires an outer transaction")
    fact_id, transfer_id = e._clean_id(fact_id), e._clean_id(transfer_id)
    sender_key = router._ensure_entity_key_db(db, campaign_id, sender)
    receiver_key = router._ensure_entity_key_db(db, campaign_id, receiver)
    if sender_key == receiver_key:
        raise ValueError("sender and receiver must differ")
    if not isinstance(channel, str) or not channel.strip() or len(channel) > 80:
        raise ValueError("channel must be bounded non-empty text")
    credibility = _unit(credibility, "credibility")
    distortion = _unit(distortion, "distortion")
    threshold = _unit(minimum_sender_confidence, "minimum_sender_confidence")
    if payload is not None and not isinstance(payload, dict):
        raise TypeError("payload must be an object")
    transfer_payload = dict(payload or {})
    if "belief_value" in transfer_payload:
        raise ValueError("strict information transfer cannot override the sender's belief")
    if len(e._dumps(transfer_payload).encode()) > 8192:
        raise ValueError("information payload is too large")
    if parent_transfer_id is not None:
        parent_transfer_id = e._clean_id(parent_transfer_id)
    material = [fact_id, sender_key, receiver_key, channel, credibility, distortion,
                threshold, parent_transfer_id, transfer_payload]
    if negate:
        material.append("deliberate_denial")
    digest = router._digest(material)
    prior = db.execute("SELECT request_digest,result_json FROM we4_information_transfers WHERE campaign_id=? AND transfer_id=?",
                       (campaign_id, transfer_id)).fetchone()
    if prior:
        if prior["request_digest"] != digest or not prior["result_json"]:
            raise ValueError("information transfer idempotency conflict")
        return e._loads(prior["result_json"])
    when = _utc(world_time or router._world_time_db(db, campaign_id))
    fact = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=?", (campaign_id, fact_id)).fetchone()
    if not fact or fact["status"] == "retracted":
        raise ValueError("strict transfer requires a non-retracted fact identity")
    if fact["valid_from"] and _utc(fact["valid_from"]) > when or fact["valid_to"] and _utc(fact["valid_to"]) <= when:
        raise ValueError("fact is outside its validity interval")
    belief = db.execute("SELECT * FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
                        (campaign_id, sender_key, fact_id)).fetchone()
    if (not belief or belief["status"] != "believes"
            or _unit(belief["confidence"], "sender confidence") < threshold
            or _utc(belief["acquired_world_time"]) > when):
        raise PermissionError("sender has no qualifying belief to transmit")
    for key in (sender_key, receiver_key):
        kind, entity_id = key.split(":", 1)
        if kind in {"npc", "character"}:
            actor = e._get_actor_db(db, campaign_id, kind, entity_id)
            if actor.get("status") != "alive" or int(actor.get("hp", 0)) <= 0:
                raise ValueError("information participants must be alive and capable")
    if parent_transfer_id:
        parent = db.execute("SELECT fact_id,receiver_key FROM we4_information_transfers WHERE campaign_id=? AND transfer_id=?",
                            (campaign_id, parent_transfer_id)).fetchone()
        if not parent or parent["fact_id"] != fact_id or parent["receiver_key"] != sender_key:
            raise ValueError("parent transfer must deliver this fact to this sender")
    value = e._loads(belief["belief_value_json"])
    if negate:
        if type(value) is bool:
            value = not value
        elif isinstance(value, dict) and set(value) == {"value"} and type(value["value"]) is bool:
            value = {"value": not value["value"]}
        else:
            raise ValueError("denial requires a held Boolean proposition")
    confidence = float(belief["confidence"]) * credibility * (1 - distortion)
    when_text = when.isoformat()
    db.execute("""INSERT INTO we4_information_transfers(campaign_id,transfer_id,fact_id,sender_key,receiver_key,
                  world_time,channel,credibility,distortion,parent_transfer_id,payload_json,created_at,request_digest)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (campaign_id, transfer_id, fact_id, sender_key, receiver_key, when_text, channel,
                credibility, distortion, parent_transfer_id, e._dumps(transfer_payload), e._now(), digest))
    db.execute("""INSERT INTO we4_beliefs(campaign_id,believer_key,fact_id,belief_value_json,confidence,source_key,
                  acquired_world_time,last_confirmed_world_time,status,provenance_json,updated_at)
                  VALUES(?,?,?,?,?,?,?,NULL,'believes',?,?)
                  ON CONFLICT(campaign_id,believer_key,fact_id) DO UPDATE SET
                  belief_value_json=excluded.belief_value_json,confidence=excluded.confidence,
                  source_key=excluded.source_key,acquired_world_time=excluded.acquired_world_time,
                  last_confirmed_world_time=NULL,
                  status='believes',provenance_json=excluded.provenance_json,updated_at=excluded.updated_at""",
               (campaign_id, receiver_key, fact_id, e._dumps(value), confidence, sender_key, when_text,
                e._dumps({"transfer_id": transfer_id, "channel": channel, "sender_belief_required": True}), e._now()))
    row = db.execute("SELECT * FROM we4_information_transfers WHERE campaign_id=? AND transfer_id=?", (campaign_id, transfer_id)).fetchone()
    transfer = dict(row)
    transfer.pop("request_digest", None)
    transfer.pop("result_json", None)
    transfer["payload"] = e._loads(transfer.pop("payload_json"))
    received = router._decode_belief_row(db.execute("SELECT * FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
                                                  (campaign_id, receiver_key, fact_id)).fetchone())
    revision = e._next_revision(db, campaign_id) if revision is None else int(revision)
    receiver_kind, receiver_id = receiver_key.split(":", 1)
    e._insert_event(db, campaign_id, revision, "information_transfer", "Information received",
                    actor_id=sender_key, target_id=receiver_key, payload={"transfer": transfer, "receiver_belief": received, "perceivable": False},
                    sensitivity="PRIVATE", scope_type="ENTITY", principal_kind=receiver_kind, principal_id=receiver_id,
                    world_time_override=when_text)
    result = {"transfer": transfer, "receiver_belief": received, "revision": revision}
    db.execute("UPDATE we4_information_transfers SET result_json=? WHERE campaign_id=? AND transfer_id=?",
               (e._dumps(result), campaign_id, transfer_id))
    return result
