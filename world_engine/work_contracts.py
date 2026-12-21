"""Authored player work extensions. NPC reservations retain their own terms."""

from decimal import Decimal

from .public_visibility import is_publicly_visible

KEY = "player_work_contract"


def _identifier(engine, value):
    if not isinstance(value, str) or engine._clean_id(value) != value:
        raise ValueError("invalid work reference")
    return value


def mentor_db(engine, db, cid, location, mentor_id, rule_id):
    mentor = db.execute(
        """SELECT n.name,n.stats_json,r.metadata_json FROM npcs n
           JOIN rule_actor_objects a ON a.campaign_id=n.campaign_id AND a.actor_kind='npc' AND a.actor_id=n.id
           JOIN rule_objects r ON r.campaign_id=a.campaign_id AND r.id=a.object_id
           WHERE n.campaign_id=? AND n.id=? AND n.location=? AND n.hp>0 AND n.status='alive'
             AND a.object_id=? AND r.object_kind='other'""", (cid, mentor_id, location, rule_id)
    ).fetchone()
    if (mentor and is_publicly_visible(engine._loads(mentor["stats_json"]))
            and is_publicly_visible(engine._loads(mentor["metadata_json"]))):
        return mentor["name"]
    return None


def contract_db(kernel, db, cid, job, terms, contract):
    if not is_publicly_visible(contract):
        raise ValueError("unavailable work contract")
    mode = contract.get("mode")
    if mode == "contract" and set(contract) == {"mode"}:
        return dict(contract)
    if mode == "piecework" and set(contract) == {
        "mode", "input_item_id", "output_item_id", "pieces", "piece_rate",
    }:
        pieces, rate = contract["pieces"], contract["piece_rate"]
        if (type(pieces) is not int or not 1 <= pieces <= 1000
                or type(rate) not in (int, float) or not 0 < rate <= kernel.economy.MAX_PRICE
                or Decimal(str(rate)) * pieces != Decimal(str(terms["wage_amount"]))
                or contract["input_item_id"] == contract["output_item_id"]):
            raise ValueError("invalid piecework")
        for key in ("input_item_id", "output_item_id"):
            item = _identifier(kernel.e, contract[key])
            row = db.execute("SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?", (cid, item)).fetchone()
            if not row or not is_publicly_visible(kernel.e._loads(row[0])):
                raise ValueError("unavailable piecework")
        if kernel.economy._inventory_qty_db(db, cid, terms["employer_kind"], terms["employer_id"],
                                            contract["input_item_id"]) < pieces:
            raise ValueError("unavailable materials")
        return dict(contract)
    if mode == "apprenticeship" and set(contract) == {
        "mode", "mentor_id", "rule_object_id", "required_shifts",
    }:
        count = contract["required_shifts"]
        if type(count) is not int or not 1 <= count <= 100:
            raise ValueError("invalid practice requirement")
        name = mentor_db(kernel.e, db, cid, job["location_id"],
                         _identifier(kernel.e, contract["mentor_id"]),
                         _identifier(kernel.e, contract["rule_object_id"]))
        if name:
            return {"mode": mode, "mentor_name": name, "rule_object_id": contract["rule_object_id"],
                    "required_shifts": count}
    raise ValueError("invalid work contract")


def finish_db(kernel, db, row, job, snapshot, when):
    """Resolve one supervised shift or one batch inside the wage transaction."""
    cid, actor = row["campaign_id"], row["character_id"]
    spec = snapshot["contract"]
    if spec["mode"] == "piecework":
        owner = (row["employer_kind"], row["employer_id"])
        qty = spec["pieces"]
        if kernel.economy._inventory_qty_db(db, cid, *owner, spec["input_item_id"]) < qty:
            return "failed"
        db.execute("SAVEPOINT piecework_batch")
        try:
            kernel.economy._adjust_inventory_db(db, cid, *owner, spec["input_item_id"], -qty)
            kernel.economy._adjust_inventory_db(db, cid, *owner, spec["output_item_id"], qty)
        except ValueError:
            db.execute("ROLLBACK TO piecework_batch")
            return "failed"
        finally:
            db.execute("RELEASE piecework_batch")
        spec["produced"] = qty
    elif spec["mode"] == "apprenticeship":
        rule = spec["rule_object_id"]
        if not mentor_db(kernel.e, db, cid, job["location_id"], snapshot["mentor_id"], rule):
            return "dismissed"
        count = db.execute(
            """SELECT count(*) FROM player_job_shifts WHERE campaign_id=? AND character_id=?
               AND job_id=? AND status IN ('completed','payment_due')
               AND json_extract(contract_json,'$.term_id')=?""",
            (cid, actor, row["job_id"], snapshot["term_id"]),
        ).fetchone()[0] + 1
        spec.update(practice_shifts=count, qualified=count >= spec["required_shifts"])
        if count == spec["required_shifts"]:
            from .rules import RulesKernel
            RulesKernel(kernel.e).grant_object_db(
                db, cid, "character", actor, rule, source="player_apprenticeship",
                metadata={"shift_id": row["id"], "job_id": row["job_id"]},
                revision=kernel.e._next_revision(db, cid), when=when, preserve_existing=True,
            )
    db.execute("UPDATE player_job_shifts SET contract_json=? WHERE campaign_id=? AND id=?",
               (kernel.e._dumps(snapshot), cid, row["id"]))
    return None
