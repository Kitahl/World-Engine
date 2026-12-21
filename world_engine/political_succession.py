"""Atomic polity vacancies over canonical organization and faction authority.

Ordinary association succession remains owned by :mod:`organizations`.  This
module only owns the exact government role named by an active polity profile,
because that role and ``factions.leader_id`` must never diverge.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any


POLITICAL_SUCCESSION_VERSION = "WE-POLITICAL-SUCCESSION-1.0"
MAX_SUCCESSION_CANDIDATES = 32

POLITICAL_SUCCESSION_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS political_vacancies (
 campaign_id TEXT NOT NULL,vacancy_id TEXT NOT NULL,faction_id TEXT NOT NULL,
 role_id TEXT NOT NULL,former_holder_kind TEXT NOT NULL
   CHECK(former_holder_kind IN ('npc','character')),former_holder_id TEXT NOT NULL,
 cause TEXT NOT NULL CHECK(cause IN ('death','removed','incapable')),
 status TEXT NOT NULL CHECK(status IN ('unfilled','contested','offered','filled')),
 candidate_keys_json TEXT NOT NULL DEFAULT '[]',successor_kind TEXT
   CHECK(successor_kind IS NULL OR successor_kind IN ('npc','character')),
 successor_id TEXT,office_offer_id TEXT,visibility TEXT NOT NULL
   CHECK(visibility IN ('public','private')),opened_world_time TEXT NOT NULL,
 resolved_world_time TEXT,revision INTEGER NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,vacancy_id),
 UNIQUE(campaign_id,faction_id,role_id,former_holder_kind,former_holder_id),
 FOREIGN KEY(campaign_id,faction_id) REFERENCES factions(campaign_id,id) ON DELETE RESTRICT,
 FOREIGN KEY(campaign_id,faction_id,role_id)
   REFERENCES organization_roles(campaign_id,faction_id,id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_political_vacancies_office
 ON political_vacancies(campaign_id,faction_id,role_id,status,opened_world_time,vacancy_id);
CREATE TABLE IF NOT EXISTS political_succession_pending (
 campaign_id TEXT NOT NULL,holder_kind TEXT NOT NULL
   CHECK(holder_kind IN ('npc','character')),holder_id TEXT NOT NULL,
 cause TEXT NOT NULL CHECK(cause IN ('death','removed','incapable')),
 created_world_time TEXT NOT NULL,updated_at TEXT NOT NULL,
 PRIMARY KEY(campaign_id,holder_kind,holder_id),
 FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_political_succession_pending
 ON political_succession_pending(campaign_id,created_world_time,holder_kind,holder_id);
"""


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> str:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        raise ValueError("succession world time must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()


class PoliticalSuccessionKernel:
    """Resolve one government holder loss without inventing an election."""

    def __init__(self, engine: Any):
        self.e = engine

    def _context_db(self, db: sqlite3.Connection, campaign_id: str,
                    faction_id: str, holder_kind: str,
                    holder_id: str) -> tuple[sqlite3.Row, sqlite3.Row, dict[str, Any]] | None:
        profile = db.execute(
            """SELECT * FROM organization_profiles WHERE campaign_id=?
               AND faction_id=? AND kind='polity' AND status='active'""",
            (campaign_id, faction_id),
        ).fetchone()
        if profile is None:
            return None
        state = self.e._loads(profile["state_json"] or "{}")
        polity = state.get("civilization_polity") if isinstance(state, Mapping) else None
        if not isinstance(polity, Mapping) or polity.get("contract") != "WE-CIV-POLITY-1.0":
            return None
        role_id = str(polity.get("government_role_id") or "")
        role = db.execute(
            """SELECT * FROM organization_roles WHERE campaign_id=? AND faction_id=?
               AND id=? AND holder_kind=? AND holder_id=?""",
            (campaign_id, faction_id, role_id, holder_kind, holder_id),
        ).fetchone()
        if role is None or not bool(role["succession_enabled"]):
            return None
        role_state = self.e._loads(role["state_json"] or "{}")
        faction = db.execute(
            "SELECT leader_id FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone()
        if (not isinstance(role_state, Mapping)
                or role_state.get("government") is not True
                or faction is None
                or str(faction["leader_id"] or "") != holder_id):
            return None
        return profile, role, dict(polity)

    def owns_government_death_db(self, db: sqlite3.Connection, campaign_id: str,
                                 faction_id: str, holder_id: str,
                                 holder_kind: str = "npc",
                                 role_id: str | None = None) -> bool:
        """Read-only guard used by the legacy world-layer succession skip."""
        if holder_kind not in {"npc", "character"}:
            return False
        context = self._context_db(
            db, campaign_id, faction_id, holder_kind, holder_id
        )
        return bool(context is not None and (
            role_id is None or str(context[1]["id"]) == role_id
        ))

    def is_polity_government_role_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        role_id: str,
    ) -> bool:
        return db.execute(
            """SELECT 1 FROM organization_roles AS r
               JOIN organization_profiles AS p
                 ON p.campaign_id=r.campaign_id AND p.faction_id=r.faction_id
               WHERE r.campaign_id=? AND r.faction_id=? AND r.id=?
                 AND r.succession_enabled=1 AND p.kind='polity' AND p.status='active'
                 AND json_valid(r.state_json)
                 AND json_extract(r.state_json,'$.government')=1
                 AND json_valid(p.state_json)
                 AND json_extract(p.state_json,'$.civilization_polity.contract')
                   ='WE-CIV-POLITY-1.0'
                 AND json_extract(p.state_json,
                   '$.civilization_polity.government_role_id')=r.id""",
            (campaign_id, faction_id, role_id),
        ).fetchone() is not None

    def reconcile_faction_leader_death_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        dead_npc_id: str, *, revision: int, world_time: str,
    ) -> dict[str, Any] | None:
        """Protect a live canonical government role from legacy leader choice.

        A return value means the faction belongs to the polity authority path
        and the caller must skip relationship/property-style leader selection.
        The matching dead government holder is settled later by Organization;
        an already-live government holder is reasserted as canonical leader.
        """
        profile = db.execute(
            """SELECT state_json FROM organization_profiles WHERE campaign_id=?
               AND faction_id=? AND kind='polity' AND status='active'""",
            (campaign_id, faction_id),
        ).fetchone()
        if profile is None:
            return None
        state = self.e._loads(profile["state_json"] or "{}")
        polity = state.get("civilization_polity") if isinstance(state, Mapping) else None
        if not isinstance(polity, Mapping) or polity.get("contract") != "WE-CIV-POLITY-1.0":
            return None
        role_id = str(polity.get("government_role_id") or "")
        role = db.execute(
            """SELECT holder_kind,holder_id,state_json FROM organization_roles
               WHERE campaign_id=? AND faction_id=? AND id=? AND succession_enabled=1""",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        role_state = self.e._loads(role["state_json"] or "{}") if role else {}
        if role is None or not isinstance(role_state, Mapping) \
                or role_state.get("government") is not True:
            return None
        holder_kind = str(role["holder_kind"] or "")
        holder_id = str(role["holder_id"] or "")
        if holder_kind == "npc" and holder_id == dead_npc_id:
            return {"status": "government_holder_death", "role_id": role_id}
        if holder_kind not in {"npc", "character"} or not holder_id:
            db.execute(
                """UPDATE factions SET leader_id=NULL,updated_at=?
                   WHERE campaign_id=? AND id=? AND leader_id=?""",
                (self.e._now(), campaign_id, faction_id, dead_npc_id),
            )
            return {"status": "government_vacant", "role_id": role_id}
        table = "npcs" if holder_kind == "npc" else "characters"
        holder = db.execute(
            f"SELECT status,hp FROM {table} WHERE campaign_id=? AND id=?",
            (campaign_id, holder_id),
        ).fetchone()
        if holder is None or str(holder["status"]) != "alive" or int(holder["hp"]) <= 0:
            updated = db.execute(
                """UPDATE factions SET leader_id=?,updated_at=?
                   WHERE campaign_id=? AND id=? AND leader_id=?""",
                (holder_id, self.e._now(), campaign_id, faction_id, dead_npc_id),
            )
            if updated.rowcount != 1:
                raise ValueError("faction leader changed during unavailable authority repair")
            cause = ("removed" if holder is None else "death"
                     if str(holder["status"]) == "dead" else "incapable")
            result = self.resolve_government_holder_loss_db(
                db, campaign_id, faction_id, role_id, holder_kind, holder_id,
                cause=cause, revision=revision, world_time=world_time,
            )
            return {"status": "government_holder_unavailable",
                    "role_id": role_id, "vacancy": result}
        updated = db.execute(
            """UPDATE factions SET leader_id=?,updated_at=?
               WHERE campaign_id=? AND id=? AND leader_id=?""",
            (holder_id, self.e._now(), campaign_id, faction_id, dead_npc_id),
        )
        if updated.rowcount != 1:
            raise ValueError("faction leader changed during authority realignment")
        self.e._insert_event(
            db, campaign_id, revision, "political_government_authority_realigned",
            "Canonical polity government authority was restored.",
            actor_id=dead_npc_id, target_id=holder_id,
            region=str(polity.get("founding_location_id") or "") or None,
            payload={"faction_id": faction_id, "role_id": role_id,
                     "holder_kind": holder_kind, "holder_id": holder_id,
                     "perceivable": False}, world_time_override=_utc(world_time),
            sensitivity="PRIVATE", scope_type="ENTITY",
            principal_kind="faction", principal_id=faction_id,
        )
        return {"status": "government_authority_realigned",
                "role_id": role_id, "holder_kind": holder_kind,
                "holder_id": holder_id}

    def _npc_candidates_db(self, db: sqlite3.Connection, campaign_id: str,
                           faction_id: str, role_id: str,
                           former_holder_id: str) -> list[str]:
        rows = db.execute(
            """SELECT DISTINCT m.actor_id FROM organization_memberships AS m
               JOIN npcs AS n ON n.campaign_id=m.campaign_id AND n.id=m.actor_id
               JOIN json_each(CASE WHEN json_valid(m.eligible_role_ids_json)
                 AND json_type(m.eligible_role_ids_json)='array'
                 THEN m.eligible_role_ids_json ELSE '[]' END) AS eligible
               WHERE m.campaign_id=? AND m.faction_id=? AND m.actor_kind='npc'
                 AND m.status='active' AND m.actor_id<>? AND eligible.value=?
                 AND n.status='alive' AND n.hp>0 AND n.faction_id=?
               ORDER BY m.actor_id LIMIT ?""",
            (campaign_id, faction_id, former_holder_id, role_id, faction_id,
             MAX_SUCCESSION_CANDIDATES + 1),
        ).fetchall()
        return [str(row["actor_id"]) for row in rows]

    def resolve_government_holder_loss_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str,
        role_id: str, holder_kind: str, holder_id: str, *, cause: str,
        revision: int, world_time: str,
    ) -> dict[str, Any]:
        """Vacate and possibly fill one polity government role transactionally."""
        if holder_kind not in {"npc", "character"}:
            raise ValueError("government holder kind must be npc or character")
        if cause not in {"death", "removed", "incapable"}:
            raise ValueError("unsupported government vacancy cause")
        when = _utc(world_time)
        context = self._context_db(
            db, campaign_id, faction_id, holder_kind, holder_id
        )
        if context is None:
            raise ValueError("holder is not the canonical polity government authority")
        profile, role, polity = context
        if str(role["id"]) != role_id:
            raise ValueError("government vacancy role mismatch")
        table = "npcs" if holder_kind == "npc" else "characters"
        actor = db.execute(
            f"SELECT status,hp FROM {table} WHERE campaign_id=? AND id=?",
            (campaign_id, holder_id),
        ).fetchone()
        if actor is not None and (
            str(actor["status"]) == "alive" and int(actor["hp"]) > 0
        ):
            raise ValueError("government vacancy requires an unavailable incumbent")

        from .organizations import OrganizationKernel
        from .organization_offices import OrganizationOfficeKernel
        organizations = OrganizationKernel(self.e)
        offices = OrganizationOfficeKernel(self.e)
        organizations._assign_role_db(
            db, campaign_id, faction_id, role_id, None, None,
            revision=revision, world_time=when,
        )
        db.execute(
            """UPDATE organization_memberships SET status='ended',left_world_time=?,updated_at=?
               WHERE campaign_id=? AND faction_id=? AND actor_kind=? AND actor_id=?
                 AND status='active'""",
            (when, self.e._now(), campaign_id, faction_id, holder_kind, holder_id),
        )
        cleared = db.execute(
            """UPDATE factions SET leader_id=NULL,updated_at=?
               WHERE campaign_id=? AND id=? AND leader_id=?""",
            (self.e._now(), campaign_id, faction_id, holder_id),
        )
        if cleared.rowcount != 1:
            raise ValueError("government leader changed during vacancy creation")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='organization_office_offers'"
        ).fetchone():
            db.execute(
                """UPDATE organization_office_offers SET status='cancelled',updated_at=?
                   WHERE campaign_id=? AND faction_id=? AND role_id=?
                     AND expected_holder_id=? AND status='offered'""",
                (self.e._now(), campaign_id, faction_id, role_id, holder_id),
            )

        location_id = str(polity.get("founding_location_id") or "")
        npc_candidates = self._npc_candidates_db(
            db, campaign_id, faction_id, role_id, holder_id
        )
        office_policies = []
        if holder_kind == "npc":
            office_policies = offices._eligible_vacancy_policies_db(
                db, campaign_id, faction_id, role_id, location_id, holder_id,
                when, limit=MAX_SUCCESSION_CANDIDATES + 1,
            )
        candidate_keys = [f"npc:{item}" for item in npc_candidates]
        candidate_keys.extend(
            f"character:{str(row['recipient_id'])}" for row in office_policies
        )
        if len(candidate_keys) > MAX_SUCCESSION_CANDIDATES:
            candidate_keys = candidate_keys[:MAX_SUCCESSION_CANDIDATES]
            status = "contested"
        elif len(candidate_keys) > 1:
            status = "contested"
        elif npc_candidates:
            status = "filled"
        elif office_policies:
            status = "offered"
        else:
            status = "unfilled"
        vacancy_id = "pv_" + _digest({
            "campaign": campaign_id, "faction": faction_id, "role": role_id,
            "holder_kind": holder_kind, "holder_id": holder_id,
        })[:32]
        visibility = str(profile["visibility"])
        db.execute(
            """INSERT INTO political_vacancies(
               campaign_id,vacancy_id,faction_id,role_id,former_holder_kind,
               former_holder_id,cause,status,candidate_keys_json,successor_kind,
               successor_id,office_offer_id,visibility,opened_world_time,
               resolved_world_time,revision,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL,NULL,?,?,NULL,?,?)
               ON CONFLICT(campaign_id,vacancy_id) DO NOTHING""",
            (campaign_id, vacancy_id, faction_id, role_id, holder_kind,
             holder_id, cause, status, _json(candidate_keys), visibility,
             when, revision, self.e._now()),
        )
        successor_id: str | None = None
        office_offer_id: str | None = None
        if status == "filled":
            successor_id = npc_candidates[0]
            organizations._assign_role_db(
                db, campaign_id, faction_id, role_id, "npc", successor_id,
                revision=revision, world_time=when,
            )
            updated = db.execute(
                """UPDATE factions SET leader_id=?,updated_at=?
                   WHERE campaign_id=? AND id=? AND leader_id IS NULL""",
                (successor_id, self.e._now(), campaign_id, faction_id),
            )
            if updated.rowcount != 1:
                raise ValueError("government leader changed during succession")
            db.execute(
                """UPDATE political_vacancies SET successor_kind='npc',successor_id=?,
                   resolved_world_time=?,updated_at=? WHERE campaign_id=? AND vacancy_id=?""",
                (successor_id, when, self.e._now(), campaign_id, vacancy_id),
            )
        elif status == "offered":
            offer = offices._create_vacancy_offer_db(
                db, campaign_id, vacancy_id, office_policies[0],
                former_holder_id=holder_id, revision=revision, world_time=when,
            )
            if offer is None:
                status = "unfilled"
                candidate_keys = []
            else:
                office_offer_id = str(offer["offer_id"])
            db.execute(
                """UPDATE political_vacancies
                   SET status=?,candidate_keys_json=?,office_offer_id=?,updated_at=?
                   WHERE campaign_id=? AND vacancy_id=?""",
                (status, _json(candidate_keys), office_offer_id, self.e._now(),
                 campaign_id, vacancy_id),
            )

        organizations._audit_db(
            db, campaign_id, faction_id, revision, when,
            "political_government_vacancy",
            {"vacancy_id": vacancy_id, "role_id": role_id,
             "former_holder_kind": holder_kind, "former_holder_id": holder_id,
             "status": status, "successor": successor_id,
             "candidate_count": len(candidate_keys)},
        )
        event_options = (
            {"sensitivity": "PUBLIC", "scope_type": "WORLD"}
            if visibility == "public" else
            {"sensitivity": "PRIVATE", "scope_type": "ENTITY",
             "principal_kind": "faction", "principal_id": faction_id}
        )
        self.e._insert_event(
            db, campaign_id, revision, "political_government_vacancy",
            ("A polity government office changed hands."
             if status == "filled" else "A polity government office is vacant."),
            region=location_id or None, actor_id=holder_id,
            target_id=successor_id,
            payload={"faction_id": faction_id, "role_id": role_id,
                     "vacancy_id": vacancy_id, "status": status,
                     "candidate_count": len(candidate_keys),
                     "perceivable": visibility == "public"},
            world_time_override=when, **event_options,
        )
        return {"faction_id": faction_id, "role_id": role_id,
                "successor": successor_id, "vacancy_id": vacancy_id,
                "vacancy_status": status, "office_offer_id": office_offer_id}

    def _held_government_rows_db(
        self, db: sqlite3.Connection, campaign_id: str, holder_kind: str,
        holder_id: str, limit: int,
    ) -> list[sqlite3.Row]:
        return db.execute(
            """SELECT r.faction_id,r.id FROM organization_roles AS r
               JOIN organization_profiles AS p
                 ON p.campaign_id=r.campaign_id AND p.faction_id=r.faction_id
               JOIN factions AS f
                 ON f.campaign_id=r.campaign_id AND f.id=r.faction_id
                AND f.leader_id=r.holder_id
               WHERE r.campaign_id=? AND r.holder_kind=? AND r.holder_id=?
                 AND r.succession_enabled=1 AND p.kind='polity'
                 AND p.status='active' AND json_valid(r.state_json)
                 AND json_extract(r.state_json,'$.government')=1
                 AND json_valid(p.state_json)
                 AND json_extract(p.state_json,'$.civilization_polity.contract')
                   ='WE-CIV-POLITY-1.0'
                 AND json_extract(p.state_json,
                   '$.civilization_polity.government_role_id')=r.id
               ORDER BY r.faction_id,r.id LIMIT ?""",
            (campaign_id, holder_kind, holder_id, limit),
        ).fetchall()

    def resolve_actor_death_db(
        self, db: sqlite3.Connection, campaign_id: str, holder_kind: str,
        holder_id: str, *, revision: int, world_time: str,
        cause: str = "death",
    ) -> list[dict[str, Any]]:
        """Bounded death-hook entrypoint for NPC or character incumbents."""
        if holder_kind not in {"npc", "character"}:
            raise ValueError("government holder kind must be npc or character")
        if cause not in {"death", "removed", "incapable"}:
            raise ValueError("unsupported government vacancy cause")
        when = _utc(world_time)
        changes: list[dict[str, Any]] = []
        rows = self._held_government_rows_db(
            db, campaign_id, holder_kind, holder_id, MAX_SUCCESSION_CANDIDATES
        )
        for row in rows:
            faction_id, role_id = str(row["faction_id"]), str(row["id"])
            changes.append(self.resolve_government_holder_loss_db(
                db, campaign_id, faction_id, role_id, holder_kind, holder_id,
                cause=cause, revision=revision, world_time=when,
            ))
        remaining = bool(self._held_government_rows_db(
            db, campaign_id, holder_kind, holder_id, 1
        ))
        if remaining:
            db.execute(
                """INSERT INTO political_succession_pending(
                   campaign_id,holder_kind,holder_id,cause,created_world_time,updated_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,holder_kind,holder_id) DO UPDATE SET
                     cause=excluded.cause,updated_at=excluded.updated_at""",
                (campaign_id, holder_kind, holder_id, cause, when,
                 self.e._now()),
            )
        else:
            db.execute(
                """DELETE FROM political_succession_pending WHERE campaign_id=?
                   AND holder_kind=? AND holder_id=?""",
                (campaign_id, holder_kind, holder_id),
            )
        return changes

    def drain_pending_db(
        self, db: sqlite3.Connection, campaign_id: str, *, revision: int,
        world_time: str,
    ) -> dict[str, int]:
        """Drain at most one actor / 32 government roles per Politics boundary."""
        pending = db.execute(
            """SELECT holder_kind,holder_id,cause FROM political_succession_pending
               WHERE campaign_id=? ORDER BY created_world_time,holder_kind,holder_id
               LIMIT 1""", (campaign_id,)
        ).fetchone()
        processed = 0
        if pending is not None:
            processed = len(self.resolve_actor_death_db(
                db, campaign_id, str(pending["holder_kind"]),
                str(pending["holder_id"]), revision=revision,
                world_time=world_time, cause=str(pending["cause"]),
            ))
        deferred = int(db.execute(
            """SELECT COUNT(*) FROM political_succession_pending
               WHERE campaign_id=?""", (campaign_id,)
        ).fetchone()[0])
        return {"processed": processed, "deferred": deferred}

    def resolve_character_death_db(
        self, db: sqlite3.Connection, campaign_id: str, character_id: str,
        *, revision: int, world_time: str,
    ) -> list[dict[str, Any]]:
        """Canonical character-death adapter; never selects a character successor."""
        from .creature_policy import release_db
        release_db(self.e, db, campaign_id, "character", character_id)
        return self.resolve_actor_death_db(
            db, campaign_id, "character", character_id,
            revision=revision, world_time=world_time,
        )

    def complete_character_response_db(
        self, db: sqlite3.Connection, campaign_id: str, vacancy_id: str,
        character_id: str, *, accepted: bool, revision: int,
        world_time: str,
    ) -> dict[str, Any] | None:
        """Resolve an offered vacancy after the office provider records consent."""
        vacancy = db.execute(
            """SELECT * FROM political_vacancies WHERE campaign_id=? AND vacancy_id=?
               AND status='offered'""", (campaign_id, vacancy_id)
        ).fetchone()
        if vacancy is None:
            raise ValueError("political vacancy is not available")
        when = _utc(world_time)
        if not accepted:
            db.execute(
                """UPDATE political_vacancies SET status='unfilled',resolved_world_time=?,
                   revision=?,updated_at=? WHERE campaign_id=? AND vacancy_id=?""",
                (when, revision, self.e._now(), campaign_id, vacancy_id),
            )
            return None
        from .organizations import OrganizationKernel
        appointment = OrganizationKernel(self.e)._fill_vacant_government_role_db(
            db, campaign_id, str(vacancy["faction_id"]), str(vacancy["role_id"]),
            character_id, revision=revision, world_time=when,
        )
        db.execute(
            """UPDATE political_vacancies SET status='filled',successor_kind='character',
               successor_id=?,resolved_world_time=?,revision=?,updated_at=?
               WHERE campaign_id=? AND vacancy_id=? AND status='offered'""",
            (character_id, when, revision, self.e._now(), campaign_id, vacancy_id),
        )
        return appointment

    def public_vacancies_db(self, db: sqlite3.Connection,
                            campaign_id: str) -> list[dict[str, Any]]:
        """Bounded public status; never disclose private offer recipients."""
        rows = db.execute(
            """SELECT v.vacancy_id,v.faction_id,v.role_id,
                      CASE WHEN v.status='offered' AND o.expires_world_time IS NOT NULL
                        AND o.expires_world_time<=c.world_time THEN 'unfilled'
                        ELSE v.status END AS projected_status,
                      v.successor_kind,v.successor_id,v.opened_world_time,
                      v.resolved_world_time,r.title
               FROM political_vacancies AS v JOIN organization_roles AS r
                 ON r.campaign_id=v.campaign_id AND r.faction_id=v.faction_id
                AND r.id=v.role_id
               JOIN campaigns AS c ON c.id=v.campaign_id
               LEFT JOIN organization_office_vacancy_offers AS o
                 ON o.campaign_id=v.campaign_id AND o.offer_id=v.office_offer_id
               WHERE v.campaign_id=? AND v.visibility='public'
               ORDER BY v.opened_world_time,v.vacancy_id LIMIT 64""",
            (campaign_id,),
        ).fetchall()
        return [{"vacancy_id": str(row["vacancy_id"]),
                 "faction_id": str(row["faction_id"]),
                 "role": {"id": str(row["role_id"]), "title": str(row["title"])},
                 "status": str(row["projected_status"]),
                 "successor": ({"kind": str(row["successor_kind"]),
                                "id": str(row["successor_id"])}
                               if row["successor_id"] is not None else None),
                 "opened_world_time": str(row["opened_world_time"]),
                 "resolved_world_time": row["resolved_world_time"]}
                for row in rows]


__all__ = ["MAX_SUCCESSION_CANDIDATES", "POLITICAL_SUCCESSION_SCHEMA",
           "POLITICAL_SUCCESSION_VERSION", "PoliticalSuccessionKernel"]
