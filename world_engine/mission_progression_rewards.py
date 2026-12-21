"""Receipt-safe XP completion rewards for opted-in institution templates."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from .world_systems import WorldSystemsKernel

_REWARD_KEY = "completion_progression_reward"
_MAX_XP = 100_000


def completion_xp(template: Mapping[str, Any]) -> int | None:
    metadata = template.get("metadata")
    if metadata is None:
        return None
    if not isinstance(metadata, Mapping):
        raise ValueError("institution mission metadata must be an object")
    reward = metadata.get(_REWARD_KEY)
    if reward is None:
        return None
    if not isinstance(reward, Mapping) or set(reward) != {"xp"}:
        raise ValueError("institution completion progression reward must contain only xp")
    value = reward["xp"]
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _MAX_XP:
        raise ValueError("institution completion XP must be an integer from 1 to 100000")
    return value


def snapshot_completion_xp_db(engine, db, campaign_id: str, proposal_id: str,
                              character_id: str, template: Mapping[str, Any]) -> dict[str, Any] | None:
    amount = completion_xp(template)
    if amount is None:
        return None
    existing = db.execute(
        """SELECT * FROM institution_mission_progression_snapshots
           WHERE campaign_id=? AND proposal_id=?""", (campaign_id, proposal_id)
    ).fetchone()
    if existing:
        if str(existing["character_id"]) != character_id or int(existing["xp_award"]) != amount:
            raise ValueError("institution completion reward snapshot conflicts with acceptance")
        return dict(existing)
    systems = WorldSystemsKernel(engine)
    character, progression = systems._progression_db(db, campaign_id, character_id)
    if str(progression["mode"]) != "xp":
        raise ValueError("institution completion XP requires XP progression mode at acceptance")
    before = systems._progression_report(character, progression)
    xp_after = int(before["xp"]) + amount
    entitlement = {
        "xp_before": int(before["xp"]), "xp_after": xp_after,
        "eligible_level": systems.level_for_xp(xp_after),
        "current_level": int(before["current_level"]),
    }
    db.execute(
        """INSERT INTO institution_mission_progression_snapshots(
               campaign_id,proposal_id,character_id,xp_award,acceptance_report_json,created_at)
           VALUES(?,?,?,?,?,?)""",
        (campaign_id, proposal_id, character_id, amount, engine._dumps(entitlement), engine._now()),
    )
    return {"proposal_id": proposal_id, "character_id": character_id,
            "xp_award": amount, "acceptance_report": entitlement}


def award_snapshotted_completion_xp_db(engine, db, campaign_id: str, proposal_id: str,
                                       character_id: str, settlement_receipt_id: str) -> dict[str, Any] | None:
    snapshot = db.execute(
        """SELECT * FROM institution_mission_progression_snapshots
           WHERE campaign_id=? AND proposal_id=?""", (campaign_id, proposal_id)
    ).fetchone()
    if not snapshot:
        return None
    if str(snapshot["character_id"]) != character_id:
        raise ValueError("institution completion reward recipient conflicts with acceptance")
    prior = db.execute(
        """SELECT * FROM institution_mission_progression_receipts
           WHERE campaign_id=? AND proposal_id=?""", (campaign_id, proposal_id)
    ).fetchone()
    if prior:
        ignored = int(prior["xp_award"]) == 0 and int(prior["xp_before"]) == int(prior["xp_after"])
        return {"xp_awarded": 0, "replayed": True, "receipt_id": str(prior["id"]),
                **({"xp_ignored_reason": "milestone_mode"} if ignored else {})}
    systems = WorldSystemsKernel(engine)
    character, progression = systems._progression_db(db, campaign_id, character_id)
    before = int(progression["xp"])
    amount = int(snapshot["xp_award"])
    milestone_mode = str(progression["mode"]) == "milestone"
    awarded = 0 if milestone_mode else amount
    after = before + awarded
    eligible = int(character["level"]) if milestone_mode else systems.level_for_xp(after)
    if not milestone_mode:
        pending = eligible if eligible > int(character["level"]) else None
        db.execute(
            """UPDATE character_progression SET xp=?,pending_level=?,updated_at=?
               WHERE campaign_id=? AND character_id=?""",
            (after, pending, engine._now(), campaign_id, character_id),
        )
    receipt_id = "imxp_" + hashlib.sha256(
        f"{campaign_id}:{proposal_id}:xp".encode()
    ).hexdigest()[:24]
    material = {"proposal_id": proposal_id, "character_id": character_id,
                "xp_award": awarded, "xp_before": before, "xp_after": after,
                "eligible_level": eligible, "settlement_receipt_id": settlement_receipt_id,
                **({"xp_ignored_reason": "milestone_mode"} if milestone_mode else {})}
    digest = hashlib.sha256(
        json.dumps(material, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    db.execute(
        """INSERT INTO institution_mission_progression_receipts(
               campaign_id,id,proposal_id,settlement_receipt_id,xp_award,xp_before,xp_after,
               result_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
        (campaign_id, receipt_id, proposal_id, settlement_receipt_id, awarded, before, after,
         digest, engine._now()),
    )
    return {"xp_awarded": awarded, "xp_before": before, "xp_after": after,
            "eligible_level": eligible, "receipt_id": receipt_id,
            **({"xp_ignored_reason": "milestone_mode"} if milestone_mode else {})}
