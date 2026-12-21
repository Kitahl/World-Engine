"""Actor-bound, voluntary player organizations over the canonical faction kernel.

This module is intentionally an adapter.  Factions, organization profiles,
roles, and memberships remain owned by :mod:`world_engine.organizations`; the
only new persistence here is a command receipt/cooldown table.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar

from .item_logistics import ItemLogisticsKernel
from .organizations import MAX_AGENCY_OBJECTIVES, OrganizationKernel
from .public_visibility import animal_actor, public_visibility_sql
from .simulation import SimulationKernel

PLAYER_ORGANIZATION_VERSION = "WE-PLAYER-ORGANIZATIONS-1.2"
INVITATION_MINUTES = 5
# Minutes and venue fee in gp, paid by the host from personal funds.
GATHERINGS = {
    "hold_meeting": (15, 1),
    "hold_ceremony": (30, 2),
    "hold_performance": (60, 3),
    "hold_festival": (120, 5),
}
MAX_GROUP_MEMBERS = 32
MAX_PLAYER_ASSOCIATIONS = 3
MAX_NPC_MEMBERSHIPS = 3
PLAYER_OBJECTIVE_PREFIX = "player-objective:"
PLAYER_MISSION_OBJECTIVE_PREFIX = "player-collective-mission:"
PLAYER_OBJECTIVE_PRIORITY = 50.0
SEEK_PAID_WORK_OBJECTIVE = "seek_paid_work"
PUBLISH_INSTITUTION_MISSION_OBJECTIVE = "publish_institution_mission"
INSTITUTION_MISSION_OPTION_PREFIX = PUBLISH_INSTITUTION_MISSION_OBJECTIVE + ":"
MAX_PUBLIC_SUPPLY_TARGETS = 50
PUBLIC_SUPPLY_BLOCKERS = frozenset({
    "authorization_unavailable",
    "reserve_budget_unavailable",
    "price_limit_exceeded",
    "route_capacity_unavailable",
    "route_unavailable",
    "source_conflict",
    "market_stock_unavailable",
    "market_unavailable",
    "procurement_unavailable",
})


PLAYER_ORGANIZATION_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS player_organization_commands (
    campaign_id TEXT NOT NULL,
    command_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('form','join','create_role','assign_role','set_rules','step_down','invite','leave','disband','resource_status','set_resource_policy','contribute_money','contribute_item','contribute_labor','grant_money','grant_item','supply_pause','supply_resume','delegate_objective','withdraw_objective',
        'hold_meeting','hold_ceremony','hold_performance','hold_festival')),
    faction_id TEXT,
    target_npc_id TEXT,
    duration_minutes INTEGER NOT NULL CHECK(duration_minutes BETWEEN 0 AND 1440),
    result_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    world_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id,command_id),
    FOREIGN KEY(campaign_id,actor_id)
        REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,faction_id)
        REFERENCES factions(campaign_id,id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id,target_npc_id)
        REFERENCES npcs(campaign_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_player_organization_invite_cooldown
    ON player_organization_commands(
        campaign_id,faction_id,target_npc_id,action,duration_minutes,world_time
    );
"""


class PlayerOrganizationError(ValueError):
    """Stable rejection at the player-organization boundary."""


def _json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _utc(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise PlayerOrganizationError("campaign world time is invalid") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class PlayerOrganizationKernel:
    """Minimal join/form/invite/members/leave/disband flow for informal groups."""

    _FIELDS: ClassVar[dict[str, frozenset[str]]] = {
        **{action: frozenset({"faction_id"}) for action in GATHERINGS},
        "options": frozenset(),
        "form": frozenset({"name", "purpose"}),
        "join": frozenset({"faction_id"}),
        "create_role": frozenset({"faction_id", "role_id", "title", "rank", "succession_enabled"}),
        "assign_role": frozenset({"faction_id", "role_id", "npc_id"}),
        "set_rules": frozenset({"faction_id", "rules"}),
        "step_down": frozenset({"faction_id", "npc_id"}),
        "invite": frozenset({"faction_id", "npc_id"}),
        "members": frozenset({"faction_id"}),
        "leave": frozenset({"faction_id"}),
        "disband": frozenset({"faction_id"}),
        "resource_status": frozenset({"faction_id"}),
        "supply_status": frozenset({"faction_id"}),
        "supply_pause": frozenset({"faction_id", "target_id"}),
        "supply_resume": frozenset({"faction_id", "target_id"}),
        "set_resource_policy": frozenset({
            "faction_id", "currency_key", "max_money_contribution",
            "max_item_contribution_qty", "max_labor_minutes",
            "max_money_benefit", "max_item_benefit_qty",
        }),
        "contribute_money": frozenset({"faction_id", "currency_key", "amount"}),
        "contribute_item": frozenset({"faction_id", "item_id", "qty"}),
        "contribute_labor": frozenset({"faction_id", "minutes"}),
        "grant_money": frozenset({"faction_id", "member_id", "currency_key", "amount"}),
        "grant_item": frozenset({"faction_id", "member_id", "item_id", "qty"}),
        "objective_options": frozenset({"faction_id", "role_id"}),
        "objective_status": frozenset({"faction_id"}),
        "delegate_objective": frozenset({"faction_id", "role_id", "objective_option_id"}),
        "withdraw_objective": frozenset({"faction_id", "objective_id"}),
    }
    _READ_ACTIONS = frozenset({
        "options", "members", "resource_status", "supply_status", "objective_options",
        "objective_status",
    })
    _MUTATION_ACTIONS = frozenset({
        *GATHERINGS,
        "form", "join", "create_role", "assign_role", "set_rules", "step_down",
        "invite", "leave", "disband", "set_resource_policy",
        "contribute_money", "contribute_item", "contribute_labor",
        "grant_money", "grant_item",
        "supply_pause", "supply_resume",
        "delegate_objective", "withdraw_objective",
    })

    def __init__(self, engine: Any):
        self.e = engine
        self.organizations = OrganizationKernel(engine)

    @staticmethod
    def install_schema_db(db: sqlite3.Connection) -> None:
        # SQLite cannot widen a CHECK constraint in place. Preserve prior
        # idempotency receipts while adding bounded resource actions/time.
        existing = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='player_organization_commands'"
        ).fetchone()
        schema_sql = str(existing["sql"] or "") if existing is not None else ""
        required_actions = {
            *(f"'{action}'" for action in GATHERINGS),
            "'join'", "'create_role'", "'assign_role'", "'set_rules'", "'step_down'",
            "'resource_status'", "'set_resource_policy'", "'contribute_money'",
            "'contribute_item'", "'contribute_labor'", "'grant_money'", "'grant_item'",
            "'supply_pause'", "'supply_resume'",
            "'delegate_objective'", "'withdraw_objective'",
        }
        if existing is not None and (
            not all(action in schema_sql for action in required_actions)
            or "BETWEEN 0 AND 1440" not in schema_sql.upper()
        ):
            db.execute("DROP INDEX IF EXISTS idx_player_organization_invite_cooldown")
            db.execute("ALTER TABLE player_organization_commands RENAME TO player_organization_commands_legacy")
            statement = ""
            for line in PLAYER_ORGANIZATION_SCHEMA.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    sql = statement.strip()
                    statement = ""
                    if sql:
                        db.execute(sql)
            db.execute(
                """INSERT INTO player_organization_commands(
                       campaign_id,command_id,request_digest,actor_id,action,faction_id,
                       target_npc_id,duration_minutes,result_json,revision,world_time,created_at)
                   SELECT campaign_id,command_id,request_digest,actor_id,action,faction_id,
                          target_npc_id,duration_minutes,result_json,revision,world_time,created_at
                     FROM player_organization_commands_legacy"""
            )
            db.execute("DROP TABLE player_organization_commands_legacy")
            return
        statement = ""
        for line in PLAYER_ORGANIZATION_SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                sql = statement.strip()
                statement = ""
                if sql:
                    db.execute(sql)
        if statement.strip():
            raise RuntimeError("incomplete player organization schema statement")

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise PlayerOrganizationError(f"{field} must be a canonical identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerOrganizationError(
                f"{field} must be a canonical identifier"
            ) from exc

    @staticmethod
    def _text(
        value: Any, field: str, maximum: int, *, multiline: bool = False
    ) -> str:
        if not isinstance(value, str) or not value.strip():
            raise PlayerOrganizationError(f"{field} must be bounded non-empty text")
        result = value.strip()
        allowed_controls = {"\n", "\r", "\t"} if multiline else set()
        if len(result) > maximum or any(
            ord(char) < 32 and char not in allowed_controls for char in result
        ):
            raise PlayerOrganizationError(f"{field} must be bounded non-empty text")
        return result

    def _validate_payload(
        self, payload: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any], str | None]:
        if not isinstance(payload, Mapping):
            raise TypeError("player organization parameters must be an object")
        values = dict(payload)
        action = values.pop("action", None)
        execution_key = values.pop("_server_execution_key", None)
        if not isinstance(action, str) or action not in self._FIELDS:
            raise PlayerOrganizationError("player organization action is not supported")
        if set(values) != self._FIELDS[action]:
            raise PlayerOrganizationError(
                "player organization parameters are not exact"
            )
        if "faction_id" in values:
            values["faction_id"] = self._id(values["faction_id"], "faction_id")
        if "npc_id" in values:
            values["npc_id"] = self._id(values["npc_id"], "npc_id")
        if "role_id" in values:
            values["role_id"] = self._id(values["role_id"], "role_id")
        if "member_id" in values:
            values["member_id"] = self._id(values["member_id"], "member_id")
        if "currency_key" in values:
            values["currency_key"] = self._id(values["currency_key"], "currency_key")
        if "item_id" in values:
            values["item_id"] = self._id(values["item_id"], "item_id")
        if "target_id" in values:
            values["target_id"] = self._id(values["target_id"], "target_id")
        if "objective_option_id" in values:
            values["objective_option_id"] = self._id(
                values["objective_option_id"], "objective_option_id"
            )
        if "objective_id" in values:
            values["objective_id"] = self._id(values["objective_id"], "objective_id")
        if action == "form":
            values["name"] = self._text(values["name"], "name", 120)
            values["purpose"] = self._text(
                values["purpose"], "purpose", 500, multiline=True
            )
        if action == "create_role":
            values["title"] = self._text(values["title"], "title", 120)
            if type(values["rank"]) is not int or not 0 <= values["rank"] <= 100:
                raise PlayerOrganizationError("rank must be an integer between 0 and 100")
            if type(values["succession_enabled"]) is not bool:
                raise PlayerOrganizationError("succession_enabled must be boolean")
        if action == "set_rules":
            rules = values["rules"]
            if not isinstance(rules, list) or len(rules) > 20:
                raise PlayerOrganizationError("rules must contain at most 20 entries")
            values["rules"] = [self._text(rule, "rule", 200) for rule in rules]
        if action == "contribute_labor":
            if type(values["minutes"]) is not int or not 1 <= values["minutes"] <= 1440:
                raise PlayerOrganizationError(
                    "minutes must be an integer between 1 and 1440"
                )
        if action == "set_resource_policy":
            # The domain kernel applies the remaining money/item bounds.  The
            # public adapter additionally keeps a policy's usable labor quote
            # within a single server-owned day.
            if (
                isinstance(values["max_labor_minutes"], bool)
                or not isinstance(values["max_labor_minutes"], (int, float))
                or not 0 < values["max_labor_minutes"] <= 1440
            ):
                raise PlayerOrganizationError(
                    "max_labor_minutes must be between 0 and 1440"
                )
        if execution_key is not None and (
            not isinstance(execution_key, str)
            or not execution_key.strip()
            or len(execution_key) > 512
        ):
            raise PlayerOrganizationError(
                "_server_execution_key must be bounded non-empty text"
            )
        return action, values, execution_key

    def _character_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        *,
        capable: bool,
    ) -> sqlite3.Row:
        row = db.execute(
            """SELECT id,name,location,status,hp FROM characters
               WHERE campaign_id=? AND id=?""",
            (campaign_id, actor_id),
        ).fetchone()
        if row is None:
            raise KeyError("unknown campaign character")
        if capable and (
            str(row["status"]) != "alive" or int(row["hp"]) <= 0
        ):
            raise PlayerOrganizationError(
                "only a living capable character may manage an organization"
            )
        return row

    @staticmethod
    def _world_time_db(db: sqlite3.Connection, campaign_id: str) -> str:
        row = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        if row is None:
            raise KeyError("unknown campaign")
        return str(row["world_time"])

    @staticmethod
    def _require_selected_save_db(
        db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> None:
        # Legacy/direct-engine campaigns have no slot and remain supported.  As
        # soon as any save slot exists, mutation authority follows the globally
        # selected, active slot rather than a merely active campaign row.
        if db.execute("SELECT 1 FROM save_slots LIMIT 1").fetchone() is None:
            return
        selected = db.execute(
            """SELECT s.campaign_id,s.active_character_id,s.status
               FROM save_slot_selection AS selection
               JOIN save_slots AS s ON s.slot_id=selection.active_slot_id
               WHERE selection.singleton_id=1"""
        ).fetchone()
        if (
            selected is None
            or str(selected["status"]) != "active"
            or str(selected["campaign_id"]) != campaign_id
            or str(selected["active_character_id"] or "") != actor_id
        ):
            raise PermissionError(
                "PLAYER_ORGANIZATION_ACTOR_NOT_SELECTED_SAVE_CHARACTER"
            )

    def _in_combat_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> bool:
        for row in db.execute(
            """SELECT participants_json FROM combats
               WHERE campaign_id=? AND status='active'""",
            (campaign_id,),
        ):
            participants = self.e._loads(row["participants_json"] or "[]")
            if any(
                isinstance(item, Mapping)
                and item.get("kind") == actor_kind
                and item.get("id") == actor_id
                for item in participants
            ):
                return True
        return False

    def _require_actor_ready_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> sqlite3.Row:
        actor = self._character_db(
            db, campaign_id, actor_id, capable=True
        )
        self._require_selected_save_db(db, campaign_id, actor_id)
        if self._in_combat_db(db, campaign_id, "character", actor_id):
            raise PlayerOrganizationError(
                "organization interaction is not available during active combat"
            )
        return actor

    def _association_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        row = db.execute(
            """SELECT p.*,f.name AS faction_name,f.region AS faction_region
               FROM organization_profiles AS p
               JOIN factions AS f
                 ON f.campaign_id=p.campaign_id AND f.id=p.faction_id
               WHERE p.campaign_id=? AND p.faction_id=?""",
            (campaign_id, faction_id),
        ).fetchone()
        if row is None or str(row["kind"]) != "informal_association":
            raise KeyError("player-founded association is not available")
        state = self.e._loads(row["state_json"] or "{}")
        if (
            not isinstance(state, Mapping)
            or "player_founded_association" not in state
            or set(state) - {"player_founded_association", "agency_objectives"}
        ):
            raise KeyError("player-founded association is not available")
        scope = state["player_founded_association"]
        required = {
            "version",
            "founder_kind",
            "founder_id",
            "location_id",
            "name",
            "purpose",
        }
        if (
            not isinstance(scope, Mapping)
            or not required.issubset(scope)
            or set(scope) - (required | {"rules"})
            or type(scope["version"]) is not int
            or scope["version"] != 1
            or scope["founder_kind"] != "character"
        ):
            raise KeyError("player-founded association is not available")
        if "rules" in scope and (
            not isinstance(scope["rules"], list)
            or len(scope["rules"]) > 20
            or any(not isinstance(rule, str) or not rule.strip() or len(rule) > 200 for rule in scope["rules"])
        ):
            raise KeyError("player-founded association has invalid rules")
        for key in ("founder_id", "location_id"):
            self._id(scope[key], f"association.{key}")
        if str(row["visibility"]) != "public":
            raise KeyError("player-founded association is not available")
        return row, dict(scope)

    @staticmethod
    def _active_membership_db(
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_kind: str,
        actor_id: str,
    ) -> sqlite3.Row:
        row = db.execute(
            """SELECT * FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind=?
                 AND actor_id=? AND status='active'""",
            (campaign_id, faction_id, actor_kind, actor_id),
        ).fetchone()
        if row is None:
            raise PermissionError("actor is not an active member of this association")
        return row

    def _require_public_member_db(self, db, campaign_id, faction_id, kind, member_id):
        member = self._active_membership_db(db, campaign_id, faction_id, kind, member_id)
        if member["visibility"] != "public":
            raise PermissionError("actor is not an active member of this association")
        return member

    @staticmethod
    def _public_stock_db(db, campaign_id, kind, owner_id, item_id=None):
        """Match the desktop's definition and stack visibility before publishing stock."""
        return db.execute(
            f"""SELECT i.item_id, i.qty FROM inventories i JOIN item_defs d
                ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=? AND i.qty>0
                  AND (? IS NULL OR i.item_id=?)
                  AND {public_visibility_sql('d.metadata_json')}
                  AND {public_visibility_sql('i.metadata_json')}
                ORDER BY i.item_id""", (campaign_id, kind, owner_id, item_id, item_id))

    def _require_member_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        association = self._association_db(db, campaign_id, faction_id)
        if str(association[0]["status"]) != "active":
            raise PlayerOrganizationError("association is inactive")
        self._active_membership_db(
            db, campaign_id, faction_id, "character", actor_id
        )
        return association

    def _is_leader_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> bool:
        return self.organizations._is_resource_leader_db(
            db, campaign_id, faction_id, "character", actor_id
        )

    def _require_leader_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        association = self._require_member_db(
            db, campaign_id, faction_id, actor_id
        )
        if not self._is_leader_db(db, campaign_id, faction_id, actor_id):
            raise PermissionError("only the association leader may do that")
        return association

    def _local_npc_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: Mapping[str, Any],
        npc_id: str,
    ) -> sqlite3.Row:
        row = db.execute(
            f"""SELECT id,name,location,status,hp,stats_json FROM npcs
               WHERE campaign_id=? AND id=?
                  AND {public_visibility_sql("stats_json")}""",
            (campaign_id, npc_id),
        ).fetchone()
        if (
            row is None
            or str(row["location"]) != str(actor["location"])
            or str(row["status"]) != "alive"
            or int(row["hp"]) <= 0
            or self._in_combat_db(db, campaign_id, "npc", npc_id)
        ):
            raise PlayerOrganizationError(
                "NPC is not available for this local invitation"
            )
        return row

    @staticmethod
    def _check_invitation_target_db(db, campaign_id, faction_id, npc_id):
        if db.execute(
            """SELECT 1 FROM organization_memberships WHERE campaign_id=? AND faction_id=?
               AND actor_kind='npc' AND actor_id=? AND status='active' AND visibility!='public'""",
            (campaign_id, faction_id, npc_id),
        ).fetchone():
            raise PlayerOrganizationError("NPC is not available for this local invitation")

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Read-only, actor-scoped reference validation for the public router."""
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, values, _execution_key = self._validate_payload(parameters)
        actor = self._character_db(db, campaign_id, actor_id, capable=False)
        if action == "form":
            if db.execute(
                "SELECT 1 FROM locations WHERE campaign_id=? AND id=?",
                (campaign_id, str(actor["location"])),
            ).fetchone() is None:
                raise PlayerOrganizationError(
                    "character must be at a canonical location to form a group"
                )
        elif action in GATHERINGS:
            self._gathering_db(db, campaign_id, actor_id, values["faction_id"], action)
        elif action == "invite":
            self._require_leader_db(
                db, campaign_id, values["faction_id"], actor_id
            )
            self._local_npc_db(db, campaign_id, actor, values["npc_id"])
            self._check_invitation_target_db(db, campaign_id, values["faction_id"], values["npc_id"])
        elif action == "join":
            self._require_join_db(db, campaign_id, actor, actor_id, values["faction_id"])
        elif action in {
            "members", "leave", "resource_status", "contribute_money",
            "contribute_item", "contribute_labor", "objective_status",
        }:
            self._require_member_db(
                db, campaign_id, values["faction_id"], actor_id
            )
        elif action == "objective_options":
            self._objective_options_db(
                db,
                campaign_id,
                values["faction_id"],
                values["role_id"],
                actor_id,
            )
        elif action in {
            "create_role", "assign_role", "set_rules", "step_down", "disband",
            "set_resource_policy", "grant_money", "grant_item",
            "supply_status", "supply_pause", "supply_resume",
            "delegate_objective", "withdraw_objective",
        }:
            self._require_leader_db(
                db, campaign_id, values["faction_id"], actor_id
            )
            if action in {"supply_pause", "supply_resume"} and db.execute(
                f"""SELECT 1 FROM item_logistics_targets
                   WHERE campaign_id=? AND id=? AND owner_kind='faction'
                     AND owner_id=? AND {public_visibility_sql('state_json')}""",
                (campaign_id, values["target_id"], values["faction_id"]),
            ).fetchone() is None:
                raise KeyError("supply target is not available")
            if action in {"assign_role", "step_down"}:
                self._local_npc_db(db, campaign_id, actor, values["npc_id"])
                self._require_public_member_db(db, campaign_id, values["faction_id"], "npc", values["npc_id"])
            if action in {"create_role", "assign_role", "step_down"}:
                role_id = "founder" if action == "step_down" else values["role_id"]
                self._public_role_db(
                    db, campaign_id, values["faction_id"], role_id,
                    allow_missing=action == "create_role",
                )
            if action in {"grant_money", "grant_item"}:
                # This public surface deliberately grants only to another
                # player character who is already an active member.  It never
                # grants through an NPC's inventory or treats a request as NPC
                # consent.
                if values["member_id"] == actor_id:
                    raise PermissionError("a grant requires another member")
                self._require_public_member_db(
                    db, campaign_id, values["faction_id"], "character",
                    values["member_id"],
                )
            if action == "delegate_objective":
                options = self._objective_options_db(
                    db,
                    campaign_id,
                    values["faction_id"],
                    values["role_id"],
                    actor_id,
                )
                if not any(
                    item["objective_option_id"] == values["objective_option_id"]
                    for item in options["options"]
                ):
                    raise PlayerOrganizationError(
                        "organization objective option is no longer available"
                    )
            if action == "withdraw_objective":
                _profile, _state, objectives = self._player_objectives_db(
                    db, campaign_id, values["faction_id"]
                )
                if not any(
                    item["id"] == values["objective_id"] for item in objectives
                ):
                    raise PlayerOrganizationError(
                        "organization objective is not publicly withdrawable"
                    )
        if action in {"contribute_item", "grant_item"}:
            source = ("character", actor_id) if action == "contribute_item" else ("faction", values["faction_id"])
            if not self._public_stock_db(db, campaign_id, *source, values["item_id"]).fetchone():
                raise PlayerOrganizationError("association item is unavailable")
        return {"action": action, **values}

    def _latest_attempt_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        npc_id: str,
    ) -> sqlite3.Row | None:
        return db.execute(
            """SELECT world_time FROM player_organization_commands
               WHERE campaign_id=? AND faction_id=? AND target_npc_id=?
                 AND action='invite' AND duration_minutes=5
               ORDER BY world_time DESC,command_id DESC LIMIT 1""",
            (campaign_id, faction_id, npc_id),
        ).fetchone()

    def _cooldown_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        npc_id: str,
    ) -> tuple[bool, str]:
        now = _utc(self._world_time_db(db, campaign_id))
        prior = self._latest_attempt_db(db, campaign_id, faction_id, npc_id)
        cooling = prior is not None and _utc(prior["world_time"]).date() == now.date()
        return cooling, (now.date() + timedelta(days=1)).isoformat()

    def quote_duration(
        self,
        campaign_id: str,
        actor_id: str,
        parameters: Mapping[str, Any],
    ) -> int:
        """Quote provider-owned time; a same-day cooldown rejection costs zero."""
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, values, _execution_key = self._validate_payload(parameters)
        if action == "contribute_labor":
            with self.e._db() as db:
                self.validate_references_db(db, campaign_id, actor_id, parameters)
            return int(values["minutes"])
        if action in GATHERINGS:
            with self.e._db() as db:
                self.validate_references_db(db, campaign_id, actor_id, parameters)
            return GATHERINGS[action][0]
        if action != "invite":
            return 0
        with self.e._db() as db:
            self.validate_references_db(db, campaign_id, actor_id, parameters)
            already = db.execute(
                """SELECT 1 FROM organization_memberships
                   WHERE campaign_id=? AND faction_id=? AND actor_kind='npc'
                     AND actor_id=? AND status='active'""",
                (campaign_id, values["faction_id"], values["npc_id"]),
            ).fetchone()
            if already:
                return 0
            cooling, _next_day = self._cooldown_db(
                db, campaign_id, values["faction_id"], values["npc_id"]
            )
            return 0 if cooling else INVITATION_MINUTES

    def _member_count_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> int:
        return int(
            db.execute(
                """SELECT COUNT(*) FROM organization_memberships
                   WHERE campaign_id=? AND faction_id=? AND status='active'""",
                (campaign_id, faction_id),
            ).fetchone()[0]
        )

    def _project_group_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        row, scope = self._require_member_db(
            db, campaign_id, faction_id, actor_id
        )
        return {
            "faction_id": faction_id,
            "name": str(row["faction_name"]),
            "purpose": str(scope["purpose"]),
            "location_id": str(scope["location_id"]),
            "member_count": self._member_count_db(db, campaign_id, faction_id),
            "leader": self._is_leader_db(
                db, campaign_id, faction_id, actor_id
            ),
        }

    @staticmethod
    def _objective_id(
        campaign_id: str, faction_id: str, role_id: str, objective_kind: str
    ) -> str:
        return PLAYER_OBJECTIVE_PREFIX + _digest(
            {
                "campaign_id": campaign_id,
                "faction_id": faction_id,
                "role_id": role_id,
                "objective_kind": objective_kind,
            }
        )[:24]

    @staticmethod
    def preauthorized_mission_objective_id(
        campaign_id: str, faction_id: str, role_id: str, policy_id: str
    ) -> str:
        """Return the reserved objective ID for a trusted mission-policy author.

        Authors register the immutable Agency policy against this ID, then may
        remove the authoring-time objective.  The public adapter can later
        restore only that exact typed objective; players never author policy
        data, mission templates, effects, funding amounts, or planning keys.
        """
        return PLAYER_MISSION_OBJECTIVE_PREFIX + _digest(
            {
                "campaign_id": campaign_id,
                "faction_id": faction_id,
                "role_id": role_id,
                "policy_id": policy_id,
            }
        )[:24]

    @staticmethod
    def _institution_mission_option_id(policy_id: str) -> str:
        return INSTITUTION_MISSION_OPTION_PREFIX + policy_id

    @staticmethod
    def _institution_mission_policy_id(objective_option_id: str) -> str | None:
        if not objective_option_id.startswith(INSTITUTION_MISSION_OPTION_PREFIX):
            return None
        policy_id = objective_option_id[len(INSTITUTION_MISSION_OPTION_PREFIX):]
        return policy_id or None

    def _objective_role_target_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
    ) -> tuple[Mapping[str, Any], sqlite3.Row | None, str]:
        role = self._public_role_db(db, campaign_id, faction_id, role_id)
        if role["holder_id"] and not db.execute(
            f"""SELECT 1 FROM organization_memberships m LEFT JOIN npcs n
                ON n.campaign_id=m.campaign_id AND n.id=m.actor_id AND m.actor_kind='npc'
                WHERE m.campaign_id=? AND m.faction_id=? AND m.actor_kind=? AND m.actor_id=?
                  AND m.status='active' AND m.visibility='public'
                  AND (m.actor_kind='character' OR {public_visibility_sql('n.stats_json')})""",
            (campaign_id, faction_id, role["holder_kind"], role["holder_id"]),
        ).fetchone():
            role = dict(role, holder_kind=None, holder_id=None)
        if str(role["holder_kind"] or "") != "npc" or not role["holder_id"]:
            return role, None, "npc_role_holder_required"
        holder_id = str(role["holder_id"])
        member = db.execute(
            """SELECT m.eligible_role_ids_json,n.status,n.hp
               FROM organization_memberships AS m
               JOIN npcs AS n ON n.campaign_id=m.campaign_id AND n.id=m.actor_id
               WHERE m.campaign_id=? AND m.faction_id=? AND m.actor_kind='npc'
                 AND m.actor_id=? AND m.status='active'""",
            (campaign_id, faction_id, holder_id),
        ).fetchone()
        if member is None or str(member["status"]) != "alive" or int(member["hp"]) <= 0:
            return role, None, "npc_role_holder_unavailable"
        eligible = self.e._loads(member["eligible_role_ids_json"] or "[]")
        if not isinstance(eligible, list) or role_id not in eligible:
            return role, None, "npc_role_holder_ineligible"
        return role, member, "available"

    @staticmethod
    def _public_role_db(db, campaign_id, faction_id, role_id, *, allow_missing=False):
        role = db.execute(
            f"""SELECT id,title,holder_kind,holder_id,{public_visibility_sql('state_json')} AS visible
                FROM organization_roles WHERE campaign_id=? AND faction_id=? AND id=?""",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        if role is None and allow_missing:
            return None
        if role is None or not role["visible"]:
            raise PlayerOrganizationError("organization role is not available")
        return role

    def _player_objectives_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
    ) -> tuple[sqlite3.Row, dict[str, Any], list[dict[str, Any]]]:
        profile = self.organizations._profile_db(db, campaign_id, faction_id)
        state = self.e._loads(profile["state_json"] or "{}")
        if not isinstance(state, Mapping):
            raise PlayerOrganizationError("organization objective state is invalid")
        try:
            objectives = self.organizations._agency_objectives_db(
                db, campaign_id, faction_id, state
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise PlayerOrganizationError(
                "organization objective state is invalid"
            ) from exc
        public_owned = [
            item for item in objectives
            if self._public_objective_kind_db(
                db, campaign_id, faction_id, item
            ) is not None
        ]
        return profile, dict(state), public_owned

    def _public_objective_kind_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        objective: Mapping[str, Any],
    ) -> str | None:
        if (
            str(objective["id"]).startswith(PLAYER_OBJECTIVE_PREFIX)
            and objective["desired_state"] == {"employment_reserved": True}
            and float(objective["priority"]) == PLAYER_OBJECTIVE_PRIORITY
        ):
            return SEEK_PAID_WORK_OBJECTIVE
        if (
            not str(objective["id"]).startswith(PLAYER_MISSION_OBJECTIVE_PREFIX)
            or float(objective["priority"]) != PLAYER_OBJECTIVE_PRIORITY
        ):
            return None
        rows = db.execute(
            """SELECT id,role_id,objective_id FROM agency_institution_mission_policies
               WHERE campaign_id=? AND faction_id=? AND objective_id=? AND enabled=1
               ORDER BY id LIMIT 2""",
            (campaign_id, faction_id, str(objective["id"])),
        ).fetchall()
        if len(rows) != 1:
            return None
        policy = rows[0]
        expected_id = self.preauthorized_mission_objective_id(
            campaign_id, faction_id, str(policy["role_id"]), str(policy["id"])
        )
        expected_desired = {
            f"institution_mission.{policy['id']}": True,
        }
        if (
            str(objective["id"]) != expected_id
            or str(objective["role_id"]) != str(policy["role_id"])
            or objective["desired_state"] != expected_desired
        ):
            return None
        return PUBLISH_INSTITUTION_MISSION_OBJECTIVE

    def _eligible_institution_mission_policies_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        holder_id: str,
    ) -> list[sqlite3.Row]:
        """Return only currently executable, trusted-author mission policies."""
        from .agency import AgencyKernel
        from .mechanisms import MechanismKernel

        agency = AgencyKernel(self.e)
        if not agency._table_exists_db(db, "agency_institution_mission_policies"):
            return []
        actor = db.execute(
            "SELECT faction_id FROM npcs WHERE campaign_id=? AND id=?",
            (campaign_id, holder_id),
        ).fetchone()
        # Institution-mission affordances deliberately require both an
        # eligible organization role and canonical faction allegiance.  Public
        # membership/assignment never rewrites an NPC's allegiance.
        if actor is None or str(actor["faction_id"] or "") != faction_id:
            return []
        world_time = self._world_time_db(db, campaign_id)
        rows = db.execute(
            """SELECT p.* FROM agency_institution_mission_policies AS p
               JOIN institution_mission_templates AS t
                 ON t.campaign_id=p.campaign_id AND t.id=p.template_id AND t.active=1
               WHERE p.campaign_id=? AND p.faction_id=? AND p.role_id=?
                 AND p.enabled=1 ORDER BY p.id LIMIT ?""",
            (campaign_id, faction_id, role_id, MAX_AGENCY_OBJECTIVES),
        ).fetchall()
        eligible: list[sqlite3.Row] = []
        for policy in rows:
            policy_id = str(policy["id"])
            option_id = self._institution_mission_option_id(policy_id)
            if len(option_id) > 100 or str(policy["objective_id"]) != (
                self.preauthorized_mission_objective_id(
                    campaign_id, faction_id, role_id, policy_id
                )
            ):
                continue
            allowed, _reason = agency._institution_mission_actor_allowed_db(
                db, campaign_id, policy, holder_id
            )
            if not allowed:
                continue
            try:
                operator = MechanismKernel(self.e)._get_operator_db(
                    db, campaign_id, str(policy["operator_id"])
                )
                goal_key = f"institution_mission.{policy_id}"
                if (
                    not operator.get("enabled")
                    or str(operator.get("source_kind")) != "faction"
                    or str(operator.get("source_id")) != faction_id
                    or operator.get("planning_effects")
                    != {goal_key: {"set": True}}
                    or operator.get("effects") != [{
                        "op": "institution.mission.propose",
                        "binding": "actor",
                        "policy_id": policy_id,
                    }]
                ):
                    continue
                preflight = agency._institution_mission_effect_db(
                    db,
                    campaign_id,
                    operator["effects"][0],
                    {"actor": {"kind": "npc", "id": holder_id}},
                    phase="preflight",
                    revision=None,
                    world_time=world_time,
                )
            except (KeyError, PermissionError, TypeError, ValueError):
                continue
            if preflight.get("passed") is True:
                eligible.append(policy)
        return eligible

    def _objective_scheduler_status_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        objective: Mapping[str, Any],
    ) -> str:
        role_id = str(objective["role_id"])
        role = db.execute(
            """SELECT holder_kind,holder_id FROM organization_roles
               WHERE campaign_id=? AND faction_id=? AND id=?""",
            (campaign_id, faction_id, role_id),
        ).fetchone()
        if role is None or not role["holder_id"]:
            return "pending_role_holder"
        if str(role["holder_kind"] or "") != "npc":
            return "npc_role_holder_required"
        holder_id = str(role["holder_id"])
        goal_id = self.organizations._goal_id(
            campaign_id, faction_id, str(objective["id"]), holder_id
        )
        goal = db.execute(
            """SELECT status,source_kind,metadata_json FROM agency_goals
               WHERE campaign_id=? AND id=?""",
            (campaign_id, goal_id),
        ).fetchone()
        if goal is None:
            return "pending_scheduler"
        metadata = self.e._loads(goal["metadata_json"] or "{}")
        origin = metadata.get("organization_origin") if isinstance(metadata, Mapping) else None
        if (
            str(goal["source_kind"]) != "organization"
            or not isinstance(origin, Mapping)
            or str(origin.get("faction_id") or "") != faction_id
            or str(origin.get("objective_id") or "") != str(objective["id"])
            or str(origin.get("role_id") or "") != role_id
            or str(origin.get("holder_id") or "") != holder_id
        ):
            raise PlayerOrganizationError("organization objective ownership is invalid")
        return str(goal["status"])

    def _objective_status_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        self._require_member_db(db, campaign_id, faction_id, actor_id)
        _profile, _state, objectives = self._player_objectives_db(
            db, campaign_id, faction_id
        )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "objective_status",
            "faction_id": faction_id,
            "objectives": [
                {
                    "objective_id": str(item["id"]),
                    "objective_kind": self._public_objective_kind_db(
                        db, campaign_id, faction_id, item
                    ),
                    "role_id": str(item["role_id"]),
                    "scheduler_status": self._objective_scheduler_status_db(
                        db, campaign_id, faction_id, item
                    ),
                }
                for item in objectives
            ],
            "duration_minutes": 0,
        }

    def _objective_options_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        role_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        self._require_leader_db(db, campaign_id, faction_id, actor_id)
        role, member, availability = self._objective_role_target_db(
            db, campaign_id, faction_id, role_id
        )
        options: list[dict[str, Any]] = []
        holder_id = str(role["holder_id"] or "")
        if member is not None:
            from .agency import AgencyKernel
            from .npc_life import EMPLOYMENT_RESERVE_OPERATOR

            available = AgencyKernel(self.e)._discover_affordances_db(
                db,
                campaign_id,
                "npc",
                holder_id,
                world_time=self._world_time_db(db, campaign_id),
            )
            can_seek_paid_work = any(
                str(item.get("provider") or "") == "employment"
                and str(item.get("operator_id") or "") == EMPLOYMENT_RESERVE_OPERATOR
                and isinstance(item.get("operator"), Mapping)
                and item["operator"].get("planning_effects")
                == {"employment_reserved": True}
                for item in available
            )
            if can_seek_paid_work:
                options.append(
                    {
                        "objective_option_id": SEEK_PAID_WORK_OBJECTIVE,
                        "objective_kind": SEEK_PAID_WORK_OBJECTIVE,
                        "description": "Seek currently eligible paid work.",
                    }
                )
            for policy in self._eligible_institution_mission_policies_db(
                db, campaign_id, faction_id, role_id, holder_id
            ):
                options.append(
                    {
                        "objective_option_id": self._institution_mission_option_id(
                            str(policy["id"])
                        ),
                        "objective_kind": PUBLISH_INSTITUTION_MISSION_OBJECTIVE,
                        "description": (
                            "Publish one preauthorized, faction-funded public mission "
                            "for a currently observed local need."
                        ),
                    }
                )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "objective_options",
            "faction_id": faction_id,
            "role": {
                "role_id": role_id,
                "title": str(role["title"]),
                "holder_kind": str(role["holder_kind"] or "") or None,
                "holder_id": holder_id or None,
            },
            "availability": availability if options else (
                "no_server_authorized_objective" if availability == "available" else availability
            ),
            "options": options,
            "maximum_objectives": MAX_AGENCY_OBJECTIVES,
            "duration_minutes": 0,
        }

    def _members_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        group = self._project_group_db(
            db, campaign_id, faction_id, actor_id
        )
        rows = db.execute(
            f"""SELECT m.actor_kind,m.actor_id,
                      CASE WHEN m.actor_kind='character' THEN c.name ELSE n.name END AS name,
                      CASE WHEN r.holder_id IS NULL THEN 0 ELSE 1 END AS is_leader
               FROM organization_memberships AS m
               LEFT JOIN characters AS c ON m.actor_kind='character'
                 AND c.campaign_id=m.campaign_id AND c.id=m.actor_id
               LEFT JOIN npcs AS n ON m.actor_kind='npc'
                 AND n.campaign_id=m.campaign_id AND n.id=m.actor_id
               LEFT JOIN organization_roles AS r
                 ON r.campaign_id=m.campaign_id AND r.faction_id=m.faction_id
                AND r.id='founder' AND r.holder_kind=m.actor_kind
                AND r.holder_id=m.actor_id
               WHERE m.campaign_id=? AND m.faction_id=? AND m.status='active'
                 AND m.visibility='public'
                 AND (m.actor_kind='character' OR {public_visibility_sql('n.stats_json')})
               ORDER BY is_leader DESC,m.actor_kind,m.actor_id LIMIT 33""",
            (campaign_id, faction_id),
        ).fetchall()
        if len(rows) > MAX_GROUP_MEMBERS:
            raise PlayerOrganizationError("association member bound exceeded")
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "members",
            "organization": group,
            "members": [
                {
                    "actor_kind": str(row["actor_kind"]),
                    "actor_id": str(row["actor_id"]),
                    "name": str(row["name"] or row["actor_id"]),
                    "leader": bool(row["is_leader"]),
                }
                for row in rows
            ],
        }

    @staticmethod
    def _resource_receipt_key(command_id: str) -> str:
        # A derived, printable key keeps the OrganizationKernel's receipt
        # namespace independent from the public command key while remaining
        # deterministically replayable inside this one write transaction.
        return "player-org-resource:" + _digest(command_id)

    def _resource_status_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        organization = self._project_group_db(
            db, campaign_id, faction_id, actor_id
        )
        policy = db.execute(
            """SELECT currency_key,max_money_contribution,max_item_contribution_qty,
                      max_labor_minutes,max_money_benefit,max_item_benefit_qty
                 FROM organization_resource_policies
                WHERE campaign_id=? AND faction_id=?""",
            (campaign_id, faction_id),
        ).fetchone()
        resources = self.organizations._resource_snapshot_db(db, campaign_id, faction_id)
        resources["item_store"] = [dict(row) for row in self._public_stock_db(db, campaign_id, "faction", faction_id)]
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "resource_status",
            "organization": organization,
            "resources": resources,
            # Policy limits are relevant to an active member's own allowed
            # contribution.  The policy author is intentionally omitted.
            "policy": dict(policy) if policy is not None else None,
            "supply_controls": {
                "available": self._is_leader_db(
                    db, campaign_id, faction_id, actor_id
                ),
                "status_action": "supply_status",
                "pause_action": "supply_pause",
                "resume_action": "supply_resume",
                "existing_targets_only": True,
            },
        }

    @staticmethod
    def _public_supply_target(row: Mapping[str, Any]) -> dict[str, Any]:
        data = dict(row)
        blocker = str(data.get("last_blocker") or "") or None
        if blocker is not None and blocker not in PUBLIC_SUPPLY_BLOCKERS:
            blocker = "procurement_unavailable"
        return {
            "target_id": str(data["id"]),
            "enabled": bool(data["enabled"]),
            "location_id": str(data["location_id"]),
            "item_id": str(data["item_id"]),
            "schedule": {
                "cadence_hours": int(data["cadence_hours"]),
                "next_due_world_time": str(data["next_due_world_time"]),
            },
            "blocker": blocker,
        }

    def _supply_status_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        actor_id: str,
    ) -> dict[str, Any]:
        self._require_leader_db(db, campaign_id, faction_id, actor_id)
        rows = db.execute(
            f"""SELECT id,enabled,location_id,item_id,cadence_hours,
                      next_due_world_time,last_blocker
                 FROM item_logistics_targets
                WHERE campaign_id=? AND owner_kind='faction' AND owner_id=?
                  AND {public_visibility_sql('state_json')}
                ORDER BY id LIMIT ?""",
            (campaign_id, faction_id, MAX_PUBLIC_SUPPLY_TARGETS + 1),
        ).fetchall()
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "supply_status",
            "faction_id": faction_id,
            "targets": [
                self._public_supply_target(row)
                for row in rows[:MAX_PUBLIC_SUPPLY_TARGETS]
            ],
            "targets_truncated": len(rows) > MAX_PUBLIC_SUPPLY_TARGETS,
            "duration_minutes": 0,
        }

    def _supply_mutation_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        action: str,
        values: Mapping[str, Any],
    ) -> dict[str, Any]:
        faction_id = str(values["faction_id"])
        target_id = str(values["target_id"])
        self._require_leader_db(db, campaign_id, faction_id, actor_id)
        target, changed = ItemLogisticsKernel(self.e).set_target_enabled_db(
            db,
            campaign_id,
            target_id,
            owner_kind="faction",
            owner_id=faction_id,
            enabled=action == "supply_resume",
        )
        revision = int(
            db.execute(
                "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()["revision"]
        )
        if changed:
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "player_organization_supply_control",
                "Association supply target state changed",
                region=str(target["location_id"]),
                actor_id=actor_id,
                payload={
                    "faction_id": faction_id,
                    "target_id": target_id,
                    "enabled": bool(target["enabled"]),
                },
                world_time_override=self._world_time_db(db, campaign_id),
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="character",
                principal_id=actor_id,
            )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": action,
            "faction_id": faction_id,
            "target": self._public_supply_target(target),
            "changed": changed,
            "duration_minutes": 0,
            "revision": revision,
        }

    def _finish_resource_result(
        self,
        result: Mapping[str, Any],
        action: str,
        duration_minutes: int,
    ) -> dict[str, Any]:
        public = dict(result)
        public["version"] = PLAYER_ORGANIZATION_VERSION
        public["action"] = action
        public["duration_minutes"] = duration_minutes
        return public

    def _resource_mutation_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        action: str,
        values: Mapping[str, Any],
        command_id: str,
    ) -> dict[str, Any]:
        faction_id = str(values["faction_id"])
        receipt_key = self._resource_receipt_key(command_id)
        fingerprint = self.organizations._resource_fingerprint(action, values)
        replay, revision, world_time = self.organizations._resource_replay_or_revision_db(
            db, campaign_id, faction_id, "character", actor_id, receipt_key, fingerprint
        )
        if replay is not None:
            return self._finish_resource_result(replay, action, 0)
        if action == "set_resource_policy":
            policy, changed = self.organizations._set_resource_policy_db(
                db, campaign_id, faction_id, "character", actor_id,
                currency_key=values["currency_key"],
                max_money_contribution=values["max_money_contribution"],
                max_item_contribution_qty=values["max_item_contribution_qty"],
                max_labor_minutes=values["max_labor_minutes"],
                max_money_benefit=values["max_money_benefit"],
                max_item_benefit_qty=values["max_item_benefit_qty"],
                revision=revision, world_time=world_time,
            )
            return self._finish_resource_result(
                {"faction_id": faction_id, "policy": policy, "changed": changed,
                 "revision": revision}, action, 0,
            )
        if action == "contribute_money":
            result = self.organizations._contribute_money_db(
                db, campaign_id, faction_id, "character", actor_id,
                values["currency_key"], values["amount"], receipt_key=receipt_key,
                fingerprint=fingerprint, revision=revision, world_time=world_time,
            )
        elif action == "contribute_item":
            result = self.organizations._contribute_item_db(
                db, campaign_id, faction_id, "character", actor_id,
                values["item_id"], values["qty"], receipt_key=receipt_key,
                fingerprint=fingerprint, revision=revision, world_time=world_time,
            )
        elif action == "grant_money":
            result = self.organizations._grant_money_benefit_db(
                db, campaign_id, faction_id, "character", actor_id, "character",
                values["member_id"], values["currency_key"], values["amount"],
                receipt_key=receipt_key, fingerprint=fingerprint, revision=revision,
                world_time=world_time,
            )
        elif action == "grant_item":
            result = self.organizations._grant_item_benefit_db(
                db, campaign_id, faction_id, "character", actor_id, "character",
                values["member_id"], values["item_id"], values["qty"],
                receipt_key=receipt_key, fingerprint=fingerprint, revision=revision,
                world_time=world_time,
            )
        else:  # pragma: no cover - caller holds the closed resource action set
            raise AssertionError("unknown resource mutation")
        return self._finish_resource_result(result, action, 0)

    def _contribute_labor_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        values: Mapping[str, Any],
        command_id: str,
    ) -> dict[str, Any]:
        """Advance authoritative time before labor credit; rollback is atomic."""
        faction_id = str(values["faction_id"])
        minutes = int(values["minutes"])
        receipt_key = self._resource_receipt_key(command_id)
        fingerprint = self.organizations._resource_fingerprint(
            "contribute_labor", values
        )
        replay = self.organizations._replay_resource_receipt_db(
            db, campaign_id, faction_id, "character", actor_id, receipt_key, fingerprint
        )
        if replay is not None:
            return self._finish_resource_result(replay, "contribute_labor", minutes)
        campaign = SimulationKernel(self.e).advance_db(
            db, campaign_id, minutes,
            reason="A player contributed labor to their informal association.",
        )
        # Simulation may alter capability, save selection, membership, or
        # leadership.  Revalidate after the exact server-owned minutes pass.
        self._require_actor_ready_db(db, campaign_id, actor_id)
        self._require_member_db(db, campaign_id, faction_id, actor_id)
        result = self.organizations._contribute_labor_db(
            db, campaign_id, faction_id, "character", actor_id, minutes,
            receipt_key=receipt_key, fingerprint=fingerprint,
            revision=int(campaign["revision"]), world_time=str(campaign["world_time"]),
        )
        return self._finish_resource_result(result, "contribute_labor", minutes)

    def _gathering_db(self, db, cid, aid, fid, action):
        from .economy import EconomyKernel

        actor = self._require_actor_ready_db(db, cid, aid)
        _, scope = self._require_leader_db(db, cid, fid, aid)
        if actor["location"] != scope["location_id"]:
            raise PlayerOrganizationError("Gatherings require the association's home location.")
        if EconomyKernel(self.e)._balance_db(db, cid, "character", aid, "gp") < GATHERINGS[action][1]:
            raise PlayerOrganizationError("Insufficient personal funds for the venue.")
        members = db.execute(
            """SELECT actor_id FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind='npc'
                 AND status='active' AND visibility='public' ORDER BY actor_id LIMIT ?""",
            (cid, fid, MAX_GROUP_MEMBERS),
        )
        guests = set()
        for member in members:
            try:
                npc = self._local_npc_db(db, cid, actor, member["actor_id"])
            except PlayerOrganizationError:
                continue
            stats = self.e._loads(npc["stats_json"])
            consent = stats.get("gathering_consent")
            if isinstance(consent, list) and action[5:] in consent and not animal_actor(stats):
                guests.add(npc["id"])
        if not guests:
            raise PlayerOrganizationError("No willing members are available to attend.")
        return actor["location"], guests

    def _hold_gathering_db(self, db, cid, aid, fid, action):
        from .economy import EconomyKernel
        from .npc_life import NpcLifeKernel

        location, guests = self._gathering_db(db, cid, aid, fid, action)
        minutes, fee = GATHERINGS[action]
        kind = action[5:]
        campaign = SimulationKernel(self.e).advance_db(
            db, cid, minutes, reason=f"An association held a {kind}.",
        )
        # Never count late arrivals, absent members or withdrawn consent.
        end_location, present = self._gathering_db(db, cid, aid, fid, action)
        guests.intersection_update(present)
        if not guests or end_location != location:
            raise PlayerOrganizationError("Gathering participants became unavailable.")
        EconomyKernel(self.e)._transfer_balance_db(db, cid, "character", aid, "location", location, "gp", fee)
        result = {"action": action, "faction_id": fid, "location_id": location,
                  "attendance": 1 + len(guests), "cost_gp": fee, "duration_minutes": minutes,
                  "revision": campaign["revision"], "outcome": "held"}
        event = self.e._insert_event(
            db, cid, campaign["revision"], "organization_gathering",
            f"An association held a {kind} with {result['attendance']} participants.",
            region=location, actor_id=aid, payload={**result, "perceivable": False},
            sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=aid,
        )
        life = NpcLifeKernel(self.e)
        for guest in sorted(guests):
            life.append_memory_db(db, cid, guest, {
                "kind": "organization_gathering", "gathering": kind, "faction_id": fid,
                "character_id": aid, "world_time": campaign["world_time"], "event_id": event,
            })
        return result

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> dict[str, Any]:
        actor = self._character_db(
            db, campaign_id, actor_id, capable=False
        )
        memberships = db.execute(
            """SELECT faction_id FROM organization_memberships
               WHERE campaign_id=? AND actor_kind='character' AND actor_id=?
                 AND status='active' ORDER BY faction_id LIMIT 101""",
            (campaign_id, actor_id),
        ).fetchall()
        groups: list[dict[str, Any]] = []
        for membership in memberships:
            try:
                groups.append(
                    self._project_group_db(
                        db,
                        campaign_id,
                        str(membership["faction_id"]),
                        actor_id,
                    )
                )
            except (KeyError, PermissionError, PlayerOrganizationError):
                # Other/private organization memberships are deliberately not
                # projected through this player-founded association surface.
                continue
        candidates = db.execute(
            f"""SELECT id,name FROM npcs WHERE campaign_id=? AND location=?
                  AND status='alive' AND hp>0
                  AND {public_visibility_sql("stats_json")}
                  ORDER BY name,id LIMIT 51""",
            (campaign_id, str(actor["location"])),
        ).fetchall()
        active_founded = sum(1 for group in groups if group["leader"])
        gatherings = []
        for group in groups:
            if not group["leader"] or group["location_id"] != actor["location"]:
                continue
            for action, (minutes, fee) in GATHERINGS.items():
                try:
                    self._gathering_db(db, campaign_id, actor_id, group["faction_id"], action)
                except (PermissionError, PlayerOrganizationError):
                    continue
                gatherings.append({
                    "label": f"Hold a {action[5:]} · {group['name']} · {minutes} min · pay {fee} gp personally",
                    "capability": "player.organizations.interact",
                    "parameters": {"action": action, "faction_id": group["faction_id"]},
                })
        return {
            "gatherings": {"actions": gatherings},
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "options",
            "formation": {
                "available": active_founded < MAX_PLAYER_ASSOCIATIONS,
                "maximum_led_associations": MAX_PLAYER_ASSOCIATIONS,
                "name_is_flavor_only": True,
                "purpose_is_flavor_only": True,
            },
            "invitation_policy": {
                "duration_minutes": INVITATION_MINUTES,
                "maximum_attempts_per_pair_per_world_day": 1,
                "cooldown_rejection_duration_minutes": 0,
                "npc_consent_required": True,
            },
            "objective_delegation": {
                "available_to_leaders": any(group["leader"] for group in groups),
                "objective_options_action": "objective_options",
                "objective_status_action": "objective_status",
                "delegation_action": "delegate_objective",
                "withdrawal_action": "withdraw_objective",
                "npc_role_holder_required": True,
                "maximum_objectives_per_organization": MAX_AGENCY_OBJECTIVES,
            },
            "supply_controls": {
                "available_to_leaders": any(group["leader"] for group in groups),
                "status_action": "supply_status",
                "pause_action": "supply_pause",
                "resume_action": "supply_resume",
                "existing_faction_targets_only": True,
            },
            "organizations": groups,
            "local_npcs": [
                {"npc_id": str(row["id"]), "name": str(row["name"])}
                for row in candidates[:50]
            ],
            "local_npcs_truncated": len(candidates) > 50,
        }

    def _form_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: Mapping[str, Any],
        actor_id: str,
        values: Mapping[str, Any],
        command_id: str,
    ) -> dict[str, Any]:
        location = db.execute(
            """SELECT id,region FROM locations WHERE campaign_id=? AND id=?""",
            (campaign_id, str(actor["location"])),
        ).fetchone()
        if location is None:
            raise PlayerOrganizationError(
                "character must be at a canonical location to form a group"
            )
        led_count = int(
            db.execute(
                """SELECT COUNT(*) FROM organization_roles AS r
                   JOIN organization_profiles AS p
                     ON p.campaign_id=r.campaign_id AND p.faction_id=r.faction_id
                   WHERE r.campaign_id=? AND r.id='founder'
                     AND r.holder_kind='character' AND r.holder_id=?
                     AND p.kind='informal_association' AND p.status='active'""",
                (campaign_id, actor_id),
            ).fetchone()[0]
        )
        if led_count >= MAX_PLAYER_ASSOCIATIONS:
            raise PlayerOrganizationError(
                "character already leads the maximum number of informal associations"
            )
        faction_id = "player-org:" + _digest(
            {
                "campaign_id": campaign_id,
                "actor_id": actor_id,
                "command_id": command_id,
            }
        )[:32]
        if db.execute(
            "SELECT 1 FROM factions WHERE campaign_id=? AND id=?",
            (campaign_id, faction_id),
        ).fetchone():
            raise PlayerOrganizationError("derived association identity collision")
        world_time = self._world_time_db(db, campaign_id)
        revision = self.e._next_revision(db, campaign_id)
        db.execute(
            """INSERT INTO factions(
                   campaign_id,id,name,region,reputation,reserve_score,goals_json,
                   state_json,leader_id,updated_at)
               VALUES(?,?,?,?,0,0,'[]','{}',?,?)""",
            (
                campaign_id,
                faction_id,
                values["name"],
                str(location["region"]),
                actor_id,
                self.e._now(),
            ),
        )
        scope = {
            "version": 1,
            "founder_kind": "character",
            "founder_id": actor_id,
            "location_id": str(location["id"]),
            "name": values["name"],
            "purpose": values["purpose"],
        }
        self.organizations._save_profile_db(
            db,
            campaign_id,
            faction_id,
            kind="informal_association",
            objectives=[],
            visibility="public",
            state={"player_founded_association": scope},
            revision=revision,
            world_time=world_time,
        )
        self.organizations._save_role_db(
            db,
            campaign_id,
            faction_id,
            "founder",
            title="Founder",
            rank=1,
            succession_enabled=False,
            state={},
            revision=revision,
            world_time=world_time,
        )
        self.organizations._set_membership_db(
            db,
            campaign_id,
            faction_id,
            "character",
            actor_id,
            eligible_role_ids=["founder"],
            visibility="public",
            state={"founder": True},
            revision=revision,
            world_time=world_time,
        )
        self.organizations._assign_role_db(
            db,
            campaign_id,
            faction_id,
            "founder",
            "character",
            actor_id,
            revision=revision,
            world_time=world_time,
        )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "form",
            "success": True,
            "duration_minutes": 0,
            "revision": revision,
            "organization": self._project_group_db(
                db, campaign_id, faction_id, actor_id
            ),
        }

    @staticmethod
    def _valid_generated_marker(stats: Mapping[str, Any]) -> bool:
        namespace = stats.get("generated_namespace")
        if isinstance(namespace, str) and bool(namespace.strip()) and len(namespace) <= 100:
            return True
        embedding = stats.get("population_embedding")
        return bool(
            isinstance(embedding, Mapping)
            and set(embedding)
            == {"version", "origin", "cohort_id", "age_band"}
            and type(embedding["version"]) is int
            and embedding["version"] == 1
            and embedding["origin"] in {"cohort_materialization", "named_birth"}
            and embedding["age_band"] in {"child", "adult", "elder", "mixed"}
        )

    def _npc_willingness_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        faction_id: str,
        npc: Mapping[str, Any],
        actor_id: str,
    ) -> tuple[bool, str, str]:
        active_memberships = int(
            db.execute(
                """SELECT COUNT(*) FROM organization_memberships
                   WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?
                     AND status='active'""",
                (campaign_id, str(npc["id"])),
            ).fetchone()[0]
        )
        if active_memberships >= MAX_NPC_MEMBERSHIPS:
            return (
                False,
                "npc_membership_limit",
                "They already have too many active organization commitments.",
            )
        held_elsewhere = db.execute(
            """SELECT 1 FROM organization_roles AS r
               JOIN organization_profiles AS p
                 ON p.campaign_id=r.campaign_id AND p.faction_id=r.faction_id
               WHERE r.campaign_id=? AND r.holder_kind='npc' AND r.holder_id=?
                 AND r.faction_id<>? AND p.status='active' LIMIT 1""",
            (campaign_id, str(npc["id"]), faction_id),
        ).fetchone()
        if held_elsewhere:
            return (
                False,
                "npc_role_obligation",
                "They will not abandon an existing organization role.",
            )
        stats = self.e._loads(npc["stats_json"] or "{}")
        if not isinstance(stats, Mapping):
            return (
                False,
                "willingness_metadata_invalid",
                "Their willingness record is invalid, so the invitation cannot be accepted.",
            )
        authored = stats.get("player_organization_willingness")
        if authored is not None:
            if (
                not isinstance(authored, Mapping)
                or set(authored) != {"version", "status"}
                or type(authored["version"]) is not int
                or authored["version"] != 1
                or authored["status"] not in {"willing", "unwilling"}
            ):
                return (
                    False,
                    "willingness_metadata_invalid",
                    "Their willingness record is invalid, so the invitation cannot be accepted.",
                )
            if authored["status"] == "willing":
                return True, "authored_willing", "They voluntarily accept the invitation."
            return False, "authored_unwilling", "They decline the invitation."
        if not self._valid_generated_marker(stats):
            return (
                False,
                "no_authoritative_willingness",
                "They have not expressed willingness to join this association.",
            )
        relation = db.execute(
            """SELECT trust,fear,respect,affection FROM relationships
               WHERE campaign_id=? AND source_id=? AND target_id=?""",
            (campaign_id, str(npc["id"]), actor_id),
        ).fetchone()
        trust = int(relation["trust"]) if relation else 0
        fear = int(relation["fear"]) if relation else 0
        respect = int(relation["respect"]) if relation else 0
        affection = int(relation["affection"]) if relation else 0
        if fear > 25:
            return False, "generated_relationship_fear_high", "They feel too threatened to consent freely."
        if affection < -10:
            return False, "generated_relationship_hostile", "They are too hostile to join voluntarily."
        if trust < 0:
            return False, "generated_relationship_trust_low", "They do not trust you enough to join."
        if respect < 0:
            return False, "generated_relationship_respect_low", "They do not respect your proposal enough to join."
        return (
            True,
            "generated_neutral_willing",
            "With no conflicting obligation or hostile relationship, they voluntarily join this low-stakes informal association.",
        )

    def _invite_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        values: Mapping[str, Any],
    ) -> dict[str, Any]:
        faction_id = str(values["faction_id"])
        npc_id = str(values["npc_id"])
        actor = self._require_actor_ready_db(db, campaign_id, actor_id)
        self._require_leader_db(db, campaign_id, faction_id, actor_id)
        self._local_npc_db(db, campaign_id, actor, npc_id)
        if db.execute(
            """SELECT 1 FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind='npc'
                 AND actor_id=? AND status='active'""",
            (campaign_id, faction_id, npc_id),
        ).fetchone():
            return {
                "version": PLAYER_ORGANIZATION_VERSION,
                "action": "invite",
                "accepted": True,
                "outcome": "already_member",
                "reason": "They are already a member of this association.",
                "faction_id": faction_id,
                "npc_id": npc_id,
                "duration_minutes": 0,
            }
        cooling, next_day = self._cooldown_db(
            db, campaign_id, faction_id, npc_id
        )
        if cooling:
            return {
                "version": PLAYER_ORGANIZATION_VERSION,
                "action": "invite",
                "accepted": False,
                "outcome": "invite_cooldown",
                "reason": "You may make one invitation attempt to this person per world day.",
                "faction_id": faction_id,
                "npc_id": npc_id,
                "duration_minutes": 0,
                "next_attempt_world_day": next_day,
            }
        if self._member_count_db(db, campaign_id, faction_id) >= MAX_GROUP_MEMBERS:
            raise PlayerOrganizationError("association has reached its member limit")

        # Invitation time and all consequences share this transaction.  The
        # post-advance checks make movement, death, combat, save selection, and
        # leadership changes during simulation authoritative before consent is
        # recorded.
        campaign = SimulationKernel(self.e).advance_db(
            db,
            campaign_id,
            INVITATION_MINUTES,
            reason="A player invited a local NPC to an informal association.",
        )
        actor = self._require_actor_ready_db(db, campaign_id, actor_id)
        self._require_leader_db(db, campaign_id, faction_id, actor_id)
        npc = self._local_npc_db(db, campaign_id, actor, npc_id)
        self._check_invitation_target_db(db, campaign_id, faction_id, npc_id)
        if self._member_count_db(db, campaign_id, faction_id) >= MAX_GROUP_MEMBERS:
            raise PlayerOrganizationError("association has reached its member limit")
        accepted, outcome, reason = self._npc_willingness_db(
            db, campaign_id, faction_id, npc, actor_id
        )
        revision = int(campaign["revision"])
        world_time = str(campaign["world_time"])
        if accepted:
            self.organizations._set_membership_db(
                db,
                campaign_id,
                faction_id,
                "npc",
                npc_id,
                eligible_role_ids=[],
                visibility="public",
                state={"joined_voluntarily": True},
                revision=revision,
                world_time=world_time,
            )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "invite",
            "accepted": accepted,
            "outcome": outcome,
            "reason": reason,
            "faction_id": faction_id,
            "npc_id": npc_id,
            "duration_minutes": INVITATION_MINUTES,
            "next_attempt_world_day": (
                _utc(world_time).date() + timedelta(days=1)
            ).isoformat(),
            "revision": revision,
        }

    def _leave_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        faction_id: str,
    ) -> dict[str, Any]:
        self._require_member_db(db, campaign_id, faction_id, actor_id)
        if self._is_leader_db(db, campaign_id, faction_id, actor_id):
            raise PlayerOrganizationError(
                "the leader must use disband instead of leaving the association leaderless"
            )
        revision = self.e._next_revision(db, campaign_id)
        world_time = self._world_time_db(db, campaign_id)
        membership, _changed = self.organizations._end_membership_db(
            db,
            campaign_id,
            faction_id,
            "character",
            actor_id,
            revision=revision,
            world_time=world_time,
        )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "leave",
            "success": True,
            "faction_id": faction_id,
            "membership_status": membership["status"],
            "duration_minutes": 0,
            "revision": revision,
        }

    def _create_role_db(self, db, campaign_id, actor_id, values):
        self._require_leader_db(db, campaign_id, values["faction_id"], actor_id)
        revision = self.e._next_revision(db, campaign_id)
        world_time = self._world_time_db(db, campaign_id)
        role, _changed = self.organizations._save_role_db(
            db, campaign_id, values["faction_id"], values["role_id"], title=values["title"],
            rank=values["rank"], succession_enabled=values["succession_enabled"], state={},
            revision=revision, world_time=world_time,
        )
        return {"version": PLAYER_ORGANIZATION_VERSION, "action": "create_role", "role": role, "duration_minutes": 0, "revision": revision}

    def _assign_role_db(self, db, campaign_id, actor_id, values):
        self._require_leader_db(db, campaign_id, values["faction_id"], actor_id)
        member = self._active_membership_db(db, campaign_id, values["faction_id"], "npc", values["npc_id"])
        eligible = self.e._loads(member["eligible_role_ids_json"] or "[]")
        if not isinstance(eligible, list):
            raise PlayerOrganizationError("member role eligibility is invalid")
        if values["role_id"] not in eligible:
            eligible.append(values["role_id"])
        revision = self.e._next_revision(db, campaign_id)
        world_time = self._world_time_db(db, campaign_id)
        self.organizations._set_membership_db(db, campaign_id, values["faction_id"], "npc", values["npc_id"], eligible_role_ids=eligible, visibility="public", state=self.e._loads(member["state_json"] or "{}"), revision=revision, world_time=world_time)
        role, _changed = self.organizations._assign_role_db(db, campaign_id, values["faction_id"], values["role_id"], "npc", values["npc_id"], revision=revision, world_time=world_time)
        return {"version": PLAYER_ORGANIZATION_VERSION, "action": "assign_role", "role": role, "duration_minutes": 0, "revision": revision}

    def _set_rules_db(self, db, campaign_id, actor_id, values):
        row, scope = self._require_leader_db(db, campaign_id, values["faction_id"], actor_id)
        state = self.e._loads(row["state_json"] or "{}")
        state["player_founded_association"] = {**scope, "rules": list(values["rules"])}
        revision = self.e._next_revision(db, campaign_id)
        profile, _changed = self.organizations._save_profile_db(db, campaign_id, values["faction_id"], kind="informal_association", objectives=[], visibility="public", state=state, revision=revision, world_time=self._world_time_db(db, campaign_id))
        return {"version": PLAYER_ORGANIZATION_VERSION, "action": "set_rules", "rules": list(values["rules"]), "profile": profile, "duration_minutes": 0, "revision": revision}

    def _delegate_objective_db(self, db, campaign_id, actor_id, values):
        """Persist one closed objective for the current eligible NPC role holder."""
        options = self._objective_options_db(
            db,
            campaign_id,
            values["faction_id"],
            values["role_id"],
            actor_id,
        )
        if not any(
            item["objective_option_id"] == values["objective_option_id"]
            for item in options["options"]
        ):
            raise PlayerOrganizationError(
                "organization objective option is no longer available"
            )
        faction_id = values["faction_id"]
        role_id = values["role_id"]
        profile, state, _public_owned = self._player_objectives_db(
            db, campaign_id, faction_id
        )
        objectives = self.organizations._agency_objectives_db(
            db, campaign_id, faction_id, state
        )
        objective_kind = values["objective_option_id"]
        if objective_kind == SEEK_PAID_WORK_OBJECTIVE:
            objective = {
                "id": self._objective_id(
                    campaign_id, faction_id, role_id, SEEK_PAID_WORK_OBJECTIVE
                ),
                "role_id": role_id,
                "desired_state": {"employment_reserved": True},
                "priority": PLAYER_OBJECTIVE_PRIORITY,
            }
        else:
            policy_id = self._institution_mission_policy_id(objective_kind)
            if policy_id is None:
                raise PlayerOrganizationError(
                    "organization objective option is not supported"
                )
            policy = db.execute(
                """SELECT * FROM agency_institution_mission_policies
                   WHERE campaign_id=? AND id=? AND faction_id=? AND role_id=?
                     AND enabled=1""",
                (campaign_id, policy_id, faction_id, role_id),
            ).fetchone()
            if policy is None:
                raise PlayerOrganizationError(
                    "organization objective option is no longer available"
                )
            objective_kind = PUBLISH_INSTITUTION_MISSION_OBJECTIVE
            objective = {
                "id": self.preauthorized_mission_objective_id(
                    campaign_id, faction_id, role_id, policy_id
                ),
                "role_id": role_id,
                "desired_state": {f"institution_mission.{policy_id}": True},
                "priority": PLAYER_OBJECTIVE_PRIORITY,
            }
        previous = next(
            (item for item in objectives if item["id"] == objective["id"]), None
        )
        if previous is None and len(objectives) >= MAX_AGENCY_OBJECTIVES:
            raise PlayerOrganizationError("organization objective capacity is full")
        next_objectives = [
            item for item in objectives if item["id"] != objective["id"]
        ]
        next_objectives.append(objective)
        next_state = {**state, "agency_objectives": next_objectives}
        changed = previous != objective
        if changed:
            revision = self.e._next_revision(db, campaign_id)
            self.organizations._save_profile_db(
                db,
                campaign_id,
                faction_id,
                kind=str(profile["kind"]),
                objectives=self.e._loads(profile["objectives_json"] or "[]"),
                visibility=str(profile["visibility"]),
                state=next_state,
                revision=revision,
                world_time=self._world_time_db(db, campaign_id),
            )
        else:
            revision = int(
                db.execute(
                    "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()[0]
            )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "delegate_objective",
            "success": True,
            "changed": changed,
            "faction_id": faction_id,
            "objective": {
                "objective_id": objective["id"],
                "objective_kind": objective_kind,
                "role_id": role_id,
                "scheduler_status": self._objective_scheduler_status_db(
                    db, campaign_id, faction_id, objective
                ),
            },
            "duration_minutes": 0,
            "revision": revision,
        }

    def _withdraw_objective_db(self, db, campaign_id, actor_id, values):
        """Remove only objectives created by this bounded public adapter."""
        faction_id = values["faction_id"]
        self._require_leader_db(db, campaign_id, faction_id, actor_id)
        profile, state, public_owned = self._player_objectives_db(
            db, campaign_id, faction_id
        )
        objective = next(
            (item for item in public_owned if item["id"] == values["objective_id"]),
            None,
        )
        if objective is None:
            raise PlayerOrganizationError(
                "organization objective is not publicly withdrawable"
            )
        objective_kind = self._public_objective_kind_db(
            db, campaign_id, faction_id, objective
        )
        objectives = self.organizations._agency_objectives_db(
            db, campaign_id, faction_id, state
        )
        next_state = {
            **state,
            "agency_objectives": [
                item for item in objectives if item["id"] != values["objective_id"]
            ],
        }
        revision = self.e._next_revision(db, campaign_id)
        self.organizations._save_profile_db(
            db,
            campaign_id,
            faction_id,
            kind=str(profile["kind"]),
            objectives=self.e._loads(profile["objectives_json"] or "[]"),
            visibility=str(profile["visibility"]),
            state=next_state,
            revision=revision,
            world_time=self._world_time_db(db, campaign_id),
        )
        result = {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "withdraw_objective",
            "success": True,
            "faction_id": faction_id,
            "objective_id": values["objective_id"],
            "objective_kind": objective_kind,
            "scheduler_status": self._objective_scheduler_status_db(
                db, campaign_id, faction_id, objective
            ),
            "duration_minutes": 0,
            "revision": revision,
        }
        if objective_kind == SEEK_PAID_WORK_OBJECTIVE:
            result["existing_employment_unchanged"] = True
        else:
            result["existing_mission_offer_unchanged"] = True
        return result

    def _step_down_db(self, db, campaign_id, actor_id, values):
        self._require_leader_db(db, campaign_id, values["faction_id"], actor_id)
        member = self._active_membership_db(db, campaign_id, values["faction_id"], "npc", values["npc_id"])
        eligible = self.e._loads(member["eligible_role_ids_json"] or "[]")
        if not isinstance(eligible, list):
            raise PlayerOrganizationError("member role eligibility is invalid")
        if "founder" not in eligible:
            eligible.append("founder")
        revision = self.e._next_revision(db, campaign_id)
        when = self._world_time_db(db, campaign_id)
        self.organizations._set_membership_db(db, campaign_id, values["faction_id"], "npc", values["npc_id"], eligible_role_ids=eligible, visibility="public", state=self.e._loads(member["state_json"] or "{}"), revision=revision, world_time=when)
        role, _changed = self.organizations._assign_role_db(db, campaign_id, values["faction_id"], "founder", "npc", values["npc_id"], revision=revision, world_time=when)
        return {"version": PLAYER_ORGANIZATION_VERSION, "action": "step_down", "success": True, "faction_id": values["faction_id"], "leader": {"actor_kind": "npc", "actor_id": values["npc_id"]}, "role": role, "duration_minutes": 0, "revision": revision}

    def _require_join_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: Mapping[str, Any],
        actor_id: str,
        faction_id: str,
    ) -> None:
        """Use the total active count, including members omitted from the roster."""
        row, scope = self._association_db(db, campaign_id, faction_id)
        if str(row["status"]) != "active":
            raise PlayerOrganizationError("association is inactive")
        if str(actor["location"]) != str(scope["location_id"]):
            raise PlayerOrganizationError("association is not available at this location")
        if db.execute(
            """SELECT 1 FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND actor_kind='character'
                 AND actor_id=? AND status='active'""",
            (campaign_id, faction_id, actor_id),
        ).fetchone():
            raise PlayerOrganizationError("actor is already an active member")
        if self._member_count_db(db, campaign_id, faction_id) >= MAX_GROUP_MEMBERS:
            raise PlayerOrganizationError("association has reached its member limit")

    def _join_db(self, db, campaign_id, actor, actor_id, faction_id):
        self._require_join_db(db, campaign_id, actor, actor_id, faction_id)
        revision = self.e._next_revision(db, campaign_id)
        world_time = self._world_time_db(db, campaign_id)
        membership, _changed = self.organizations._set_membership_db(
            db, campaign_id, faction_id, "character", actor_id,
            eligible_role_ids=[], visibility="public", state={"joined": True},
            revision=revision, world_time=world_time,
        )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "join",
            "success": True,
            "faction_id": faction_id,
            "membership_status": membership["status"],
            "duration_minutes": 0,
            "revision": revision,
        }

    def _collateral_blockers_db(
        self, db: sqlite3.Connection, campaign_id: str, faction_id: str
    ) -> list[str]:
        """Inspect the canonical ledgers and dependency tables used by factions."""
        blockers: list[str] = []
        scalar_checks = (
            ("balance", "SELECT 1 FROM owner_balances WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND ABS(amount)>0.000000001 LIMIT 1"),
            ("inventory", "SELECT 1 FROM inventories WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND qty>0 LIMIT 1"),
            ("equipment", "SELECT 1 FROM equipment_units WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? LIMIT 1"),
            ("homestead", "SELECT 1 FROM homesteads WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? LIMIT 1"),
            ("owned_asset", "SELECT 1 FROM ownership WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? LIMIT 1"),
            ("logistics_target", "SELECT 1 FROM item_logistics_targets WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND enabled=1 LIMIT 1"),
            ("active_project", "SELECT 1 FROM politics_projects WHERE campaign_id=? AND owner_faction_id=? AND status IN ('planned','active') LIMIT 1"),
            ("reserved_commitment", "SELECT 1 FROM politics_commitments WHERE campaign_id=? AND actor_kind='faction' AND actor_id=? AND status='reserved' LIMIT 1"),
            ("pending_obligation", "SELECT 1 FROM politics_obligations WHERE campaign_id=? AND status='pending' AND (debtor_faction_id=? OR beneficiary_faction_id=?) LIMIT 1"),
            ("territorial_control", "SELECT 1 FROM politics_territorial_control WHERE campaign_id=? AND controller_faction_id=? LIMIT 1"),
            ("active_market", "SELECT 1 FROM economy_markets WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND active=1 LIMIT 1"),
            ("active_producer", "SELECT 1 FROM economy_producers WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND active=1 LIMIT 1"),
            ("active_extractor", "SELECT 1 FROM economy_extractors WHERE campaign_id=? AND owner_kind='faction' AND owner_id=? AND active=1 LIMIT 1"),
            ("active_carrier_route", "SELECT 1 FROM economy_routes WHERE campaign_id=? AND carrier_owner_kind='faction' AND carrier_owner_id=? AND active=1 LIMIT 1"),
            ("active_military_force", "SELECT 1 FROM politics_forces WHERE campaign_id=? AND faction_id=? AND status IN ('mobilized','deployed','routed') LIMIT 1"),
            ("active_jurisdiction", "SELECT 1 FROM politics_jurisdictions WHERE campaign_id=? AND authority_faction_id=? LIMIT 1"),
        )
        for code, sql in scalar_checks:
            parameters = (
                (campaign_id, faction_id, faction_id)
                if code == "pending_obligation"
                else (campaign_id, faction_id)
            )
            if db.execute(sql, parameters).fetchone():
                blockers.append(code)
        jobs = db.execute(
            """SELECT 1 FROM npc_jobs WHERE campaign_id=?
               AND status IN ('open','active') AND json_valid(metadata_json)
               AND json_extract(metadata_json,'$.employment_terms.employer_kind')='faction'
               AND json_extract(metadata_json,'$.employment_terms.employer_id')=?
               LIMIT 1""",
            (campaign_id, faction_id),
        ).fetchone()
        if jobs:
            blockers.append("active_job")
        if db.execute(
            """SELECT 1 FROM economy_shipments WHERE campaign_id=?
               AND status='in_transit'
               AND ((from_owner_kind='faction' AND from_owner_id=?)
                 OR (to_owner_kind='faction' AND to_owner_id=?)) LIMIT 1""",
            (campaign_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("in_transit_shipment")
        if db.execute(
            """SELECT 1 FROM politics_proposals WHERE campaign_id=?
               AND status='pending'
               AND (proposer_faction_id=? OR recipient_faction_id=?) LIMIT 1""",
            (campaign_id, faction_id, faction_id),
        ).fetchone():
            blockers.append("pending_proposal")
        return blockers

    def _disband_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        faction_id: str,
    ) -> dict[str, Any]:
        _row, scope = self._require_leader_db(
            db, campaign_id, faction_id, actor_id
        )
        blockers = self._collateral_blockers_db(db, campaign_id, faction_id)
        if blockers:
            raise PlayerOrganizationError(
                "association disband is blocked by collateral: " + ",".join(blockers)
            )
        memberships = db.execute(
            """SELECT actor_kind,actor_id FROM organization_memberships
               WHERE campaign_id=? AND faction_id=? AND status='active'
               ORDER BY actor_kind,actor_id LIMIT 33""",
            (campaign_id, faction_id),
        ).fetchall()
        if len(memberships) > MAX_GROUP_MEMBERS:
            raise PlayerOrganizationError("association member bound exceeded")
        revision = self.e._next_revision(db, campaign_id)
        world_time = self._world_time_db(db, campaign_id)
        for membership in memberships:
            self.organizations._end_membership_db(
                db,
                campaign_id,
                faction_id,
                str(membership["actor_kind"]),
                str(membership["actor_id"]),
                revision=revision,
                world_time=world_time,
            )
        db.execute(
            """UPDATE organization_profiles SET status='inactive',updated_at=?
               WHERE campaign_id=? AND faction_id=? AND status='active'""",
            (self.e._now(), campaign_id, faction_id),
        )
        db.execute(
            """UPDATE factions SET leader_id=NULL,updated_at=?
               WHERE campaign_id=? AND id=?""",
            (self.e._now(), campaign_id, faction_id),
        )
        self.organizations._audit_db(
            db,
            campaign_id,
            faction_id,
            revision,
            world_time,
            "organization_dissolved",
            {
                "location_id": scope["location_id"],
                "player_founded": True,
            },
        )
        return {
            "version": PLAYER_ORGANIZATION_VERSION,
            "action": "disband",
            "success": True,
            "faction_id": faction_id,
            "status": "inactive",
            "memberships_ended": len(memberships),
            "duration_minutes": 0,
            "revision": revision,
        }

    def _store_receipt_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        command_id: str,
        request_digest: str,
        actor_id: str,
        action: str,
        values: Mapping[str, Any],
        result: Mapping[str, Any],
    ) -> None:
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        db.execute(
            """INSERT INTO player_organization_commands(
                   campaign_id,command_id,request_digest,actor_id,action,
                   faction_id,target_npc_id,duration_minutes,result_json,
                   revision,world_time,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                campaign_id,
                command_id,
                request_digest,
                actor_id,
                action,
                result.get("faction_id") or values.get("faction_id"),
                values.get("npc_id"),
                int(result.get("duration_minutes", 0)),
                _json(dict(result)),
                int(campaign["revision"]),
                str(campaign["world_time"]),
                self.e._now(),
            ),
        )

    def dispatch(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character":
            raise PlayerOrganizationError(
                "player organizations require actor_kind=character"
            )
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, values, execution_key = self._validate_payload(payload)
        if action in self._READ_ACTIONS:
            with self.e._db() as db:
                if action == "options":
                    return self._options_db(db, campaign_id, actor_id)
                if action == "resource_status":
                    return self._resource_status_db(
                        db, campaign_id, values["faction_id"], actor_id
                    )
                if action == "supply_status":
                    return self._supply_status_db(
                        db, campaign_id, values["faction_id"], actor_id
                    )
                if action == "objective_options":
                    return self._objective_options_db(
                        db,
                        campaign_id,
                        values["faction_id"],
                        values["role_id"],
                        actor_id,
                    )
                if action == "objective_status":
                    return self._objective_status_db(
                        db, campaign_id, values["faction_id"], actor_id
                    )
                return self._members_db(
                    db, campaign_id, values["faction_id"], actor_id
                )
        if (
            not isinstance(execution_key, str)
            or not execution_key.strip()
            or len(execution_key) > 512
        ):
            raise PlayerOrganizationError(
                "organization mutations require a bounded server execution key"
            )
        command_id = "player-organization:" + _digest(execution_key)
        request_digest = _digest(
            {
                "actor_kind": actor_kind,
                "actor_id": actor_id,
                "action": action,
                "parameters": values,
            }
        )
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_digest,result_json
                   FROM player_organization_commands
                   WHERE campaign_id=? AND command_id=?""",
                (campaign_id, command_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_digest"]) != request_digest:
                    raise PlayerOrganizationError(
                        "PLAYER_ORGANIZATION_IDEMPOTENCY_CONFLICT"
                    )
                return self.e._loads(prior["result_json"])
            actor = self._require_actor_ready_db(db, campaign_id, actor_id)
            self.validate_references_db(
                db, campaign_id, actor_id, {"action": action, **values}
            )
            if action == "form":
                result = self._form_db(
                    db, campaign_id, actor, actor_id, values, command_id
                )
            elif action == "join":
                result = self._join_db(
                    db, campaign_id, actor, actor_id, values["faction_id"]
                )
            elif action in GATHERINGS:
                result = self._hold_gathering_db(db, campaign_id, actor_id, values["faction_id"], action)
            elif action == "create_role":
                result = self._create_role_db(db, campaign_id, actor_id, values)
            elif action == "assign_role":
                result = self._assign_role_db(db, campaign_id, actor_id, values)
            elif action == "set_rules":
                result = self._set_rules_db(db, campaign_id, actor_id, values)
            elif action == "step_down":
                result = self._step_down_db(db, campaign_id, actor_id, values)
            elif action == "delegate_objective":
                result = self._delegate_objective_db(
                    db, campaign_id, actor_id, values
                )
            elif action == "withdraw_objective":
                result = self._withdraw_objective_db(
                    db, campaign_id, actor_id, values
                )
            elif action == "invite":
                result = self._invite_db(
                    db, campaign_id, actor_id, values
                )
            elif action == "leave":
                result = self._leave_db(
                    db, campaign_id, actor_id, values["faction_id"]
                )
            elif action == "disband":
                result = self._disband_db(
                    db, campaign_id, actor_id, values["faction_id"]
                )
            elif action == "contribute_labor":
                result = self._contribute_labor_db(
                    db, campaign_id, actor_id, values, command_id
                )
            elif action in {"supply_pause", "supply_resume"}:
                result = self._supply_mutation_db(
                    db, campaign_id, actor_id, action, values
                )
            elif action in {
                "set_resource_policy", "contribute_money", "contribute_item",
                "grant_money", "grant_item",
            }:
                result = self._resource_mutation_db(
                    db, campaign_id, actor_id, action, values, command_id
                )
            else:  # pragma: no cover - closed action set above
                raise AssertionError("unreachable player organization action")
            if "revision" not in result:
                campaign = db.execute(
                    "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()
                result["revision"] = int(campaign["revision"])
            self._store_receipt_db(
                db,
                campaign_id,
                command_id,
                request_digest,
                actor_id,
                action,
                values,
                result,
            )
            return result
