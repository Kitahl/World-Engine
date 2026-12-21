"""Bounded, transaction-owned memory of actual character observations.

An arrival proves a visit, and a wildlife observation proves only what the
character saw at that time and place. Neither creates current-world knowledge
about everyone, secrets, routes, or future creature locations. Read/plan paths
must never call these writers.
"""

from __future__ import annotations

from typing import Any


def record_wildlife_observations_db(
    engine: Any,
    db: Any,
    campaign_id: str,
    actor_id: str,
    location_id: str,
    creatures: list[dict[str, str]],
    *,
    world_time: str,
) -> dict[str, Any]:
    """Persist first-seen actor-local wildlife memories in this transaction.

    ``creatures`` must come from the wilderness kernel's live, same-transaction
    visibility query. The stable proposition is historical and location-bound;
    seeing the same creature again never updates the first observation, emits
    another event, or advances campaign revision.
    """
    from .turn_router import TurnRouter

    router = TurnRouter(engine)
    actor_key = f"character:{actor_id}"
    pending: list[tuple[str, dict[str, str]]] = []
    seen_fact_ids: set[str] = set()
    for creature in creatures:
        value = {
            "npc_id": str(creature["npc_id"]),
            "name": str(creature["name"]),
            "location_id": location_id,
            "observed_at": world_time,
        }
        fact_id = "wildlife_seen_" + router._digest(
            [actor_key, value["npc_id"], location_id]
        )[:24]
        if fact_id in seen_fact_ids:
            continue
        seen_fact_ids.add(fact_id)
        if db.execute(
            "SELECT 1 FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
            (campaign_id, actor_key, fact_id),
        ).fetchone():
            continue
        pending.append((fact_id, value))

    if not pending:
        return {"observations": [], "observations_created": 0, "revision": None}

    actor = db.execute(
        "SELECT name,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
        (campaign_id, actor_id),
    ).fetchone()
    if (
        actor is None
        or str(actor["status"]) != "alive"
        or int(actor["hp"]) <= 0
        or str(actor["location"]) != location_id
    ):
        raise ValueError("wildlife observation actor is no longer available")
    if not db.execute(
        "SELECT 1 FROM we4_entities WHERE campaign_id=? AND entity_key=?",
        (campaign_id, actor_key),
    ).fetchone():
        router._upsert_entity_db(
            db,
            campaign_id,
            "character",
            actor_id,
            str(actor["name"]),
            status="alive",
            source_table="characters",
        )

    revision = engine._next_revision(db, campaign_id)
    source_event_id = engine._insert_event(
        db,
        campaign_id,
        revision,
        "wilderness_wildlife_observed",
        "Character recorded visible local wildlife",
        region=location_id,
        actor_id=actor_id,
        payload={"observations": [value for _fact_id, value in pending]},
        world_time_override=world_time,
        sensitivity="PRIVATE",
        scope_type="ENTITY",
        principal_kind="character",
        principal_id=actor_id,
    )
    now = engine._now()
    provenance = {
        "basis": "direct_local_wildlife_observation",
        "source_event_id": source_event_id,
        "scope": "own_observation_only",
    }
    for fact_id, value in pending:
        db.execute(
            """INSERT INTO we4_facts
               (campaign_id,fact_id,subject_key,predicate,object_type,object_value_json,
                confidence,status,source_event_id,valid_from,provenance_json,created_at,updated_at)
               VALUES(?,?,?,'observed_wilderness_creature','literal',?,1,'active',?,?,?,?,?)""",
            (
                campaign_id,
                fact_id,
                actor_key,
                engine._dumps(value),
                source_event_id,
                world_time,
                engine._dumps(provenance),
                now,
                now,
            ),
        )
        db.execute(
            """INSERT INTO we4_beliefs
               (campaign_id,believer_key,fact_id,belief_value_json,confidence,source_key,
                acquired_world_time,last_confirmed_world_time,status,provenance_json,updated_at)
               VALUES(?,?,?,?,1,?,?,?,'believes',?,?)""",
            (
                campaign_id,
                actor_key,
                fact_id,
                engine._dumps(value),
                actor_key,
                world_time,
                world_time,
                engine._dumps(provenance),
                now,
            ),
        )
        router._upsert_belief_claim_db(
            db,
            campaign_id,
            {
                "believer_key": actor_key,
                "fact_id": fact_id,
                "belief_value": value,
                "confidence": 1.0,
                "status": "believes",
                "acquired_world_time": world_time,
            },
            {
                "subject_key": actor_key,
                "predicate": "observed_wilderness_creature",
                "source_event_id": source_event_id,
            },
            revision,
        )
    return {
        "observations": [value for _fact_id, value in pending],
        "observations_created": len(pending),
        "revision": revision,
    }


def record_arrival_db(
    engine: Any, db: Any, campaign_id: str, actor_id: str, location_id: str,
    *, revision: int, world_time: str, source_event_id: int,
) -> None:
    from .turn_router import TurnRouter

    # Trusted callers may use coarse locations not yet authored as entities.
    # Do not materialize a place merely to record a visit.
    if not db.execute(
        "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
        (campaign_id, location_id),
    ).fetchone():
        return
    actor = db.execute(
        "SELECT name,status,hp FROM characters WHERE campaign_id=? AND id=?",
        (campaign_id, actor_id),
    ).fetchone()
    if not actor or actor["status"] != "alive" or actor["hp"] <= 0:
        return
    router = TurnRouter(engine)
    actor_key = f"character:{actor_id}"
    if not db.execute(
        "SELECT 1 FROM we4_entities WHERE campaign_id=? AND entity_key=?",
        (campaign_id, actor_key),
    ).fetchone():
        router._upsert_entity_db(
            db, campaign_id, "character", actor_id, actor["name"],
            status="alive", source_table="characters",
        )
    provenance = {
        "basis": "visited", "source_event_id": source_event_id,
        "scope": "own_arrival_only",
    }
    db.execute(
        """INSERT OR IGNORE INTO spatial_discoveries
           (campaign_id,viewer_id,location_id,discovered_at,metadata_json)
           VALUES(?,?,?,?,?)""",
        (campaign_id, actor_id, location_id, world_time, engine._dumps(provenance)),
    )
    fact_id = "visit_" + router._digest([actor_key, location_id])[:24]
    # Stable historical proposition: a revisit is not a new fact or a claim
    # that this remains the character's current location.
    if db.execute(
        "SELECT 1 FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
        (campaign_id, actor_key, fact_id),
    ).fetchone():
        return
    value = {"location_id": location_id, "visited_at": world_time}
    now = engine._now()
    db.execute(
        """INSERT OR IGNORE INTO we4_facts
           (campaign_id,fact_id,subject_key,predicate,object_type,object_value_json,
            confidence,status,source_event_id,valid_from,provenance_json,created_at,updated_at)
           VALUES(?,?,?,'visited_location','literal',?,1,'active',?,?,?,?,?)""",
        (campaign_id, fact_id, actor_key, engine._dumps(value), source_event_id,
         world_time, engine._dumps(provenance), now, now),
    )
    db.execute(
        """INSERT INTO we4_beliefs
           (campaign_id,believer_key,fact_id,belief_value_json,confidence,source_key,
            acquired_world_time,last_confirmed_world_time,status,provenance_json,updated_at)
           VALUES(?,?,?,?,1,?,?,?,'believes',?,?)""",
        (campaign_id, actor_key, fact_id, engine._dumps(value), actor_key,
         world_time, world_time, engine._dumps(provenance), now),
    )
    router._upsert_belief_claim_db(
        db, campaign_id,
        {"believer_key": actor_key, "fact_id": fact_id, "belief_value": value,
         "confidence": 1.0, "status": "believes", "acquired_world_time": world_time},
        {"subject_key": actor_key, "predicate": "visited_location",
         "source_event_id": source_event_id},
        revision,
    )
    # No WORLD claim, transfer or extra event/revision/time charge: only the
    # arriving character acquires this memory in the movement transaction.
