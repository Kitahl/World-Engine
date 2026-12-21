"""Choose bounded, autonomous use of an NPC's owned food or drink."""

from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agency import AgencyKernel


_DECISION_KEY = "survival_decision"
_REVIEW_INTERVAL = timedelta(days=1)
_MAX_ACTORS = 32
_MAX_ITEMS = 16
_MIN_PRESSURE = 60.0
_NEED_EFFECTS = {"hunger": "nutrition", "thirst": "hydration"}
_STATUS_SQL = "json_extract(CASE WHEN json_valid(s.state_json) THEN s.state_json ELSE '{}' END,'$.survival_decision.status')"
_LAST_REVIEW_SQL = "json_extract(CASE WHEN json_valid(s.state_json) THEN s.state_json ELSE '{}' END,'$.survival_decision.reviewed_world_time')"
_NEXT_REVIEW_SQL = "json_extract(CASE WHEN json_valid(s.state_json) THEN s.state_json ELSE '{}' END,'$.survival_decision.next_review_world_time')"


def creature_exclusion_db(db: sqlite3.Connection, actor_id_sql: str) -> str:
    """Exclude NPCs claimed by the creature scheduler when that schema exists."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='creature_state'"
    ).fetchone():
        return "1"
    # Only internal callers supply actor_id_sql, using fixed SQL column names.
    return f"""NOT EXISTS (
        SELECT 1 FROM creature_state creature
        WHERE creature.campaign_id=? AND creature.actor_kind='npc'
          AND creature.actor_id={actor_id_sql}
    )"""


class NpcSurvivalDecisions:
    """Select one goal per review. Agency and MOP plan, authorize and resolve it."""

    def __init__(self, agency: AgencyKernel) -> None:
        self.agency = agency
        self.e = agency.e

    def _candidate_actors_sql_db(
        self, db: sqlite3.Connection, campaign_id: str
    ) -> tuple[str, tuple[str, ...]]:
        creature_clause = creature_exclusion_db(db, "n.id")
        params = (campaign_id, campaign_id) if creature_clause != "1" else (campaign_id,)
        query = f"""
            FROM npcs n
            LEFT JOIN agency_actor_state s
              ON s.campaign_id=n.campaign_id AND s.actor_kind='npc' AND s.actor_id=n.id
            LEFT JOIN item_actor_profiles profile
              ON profile.campaign_id=n.campaign_id AND profile.actor_kind='npc'
                 AND profile.actor_id=n.id
            WHERE n.campaign_id=?
              AND (
                {creature_clause} AND (n.status='alive' AND profile.enabled=1 AND EXISTS (
                    SELECT 1 FROM npc_needs needs
                    WHERE needs.campaign_id=n.campaign_id AND needs.npc_id=n.id
                      AND needs.need IN ('hunger','thirst')
                      AND NOT EXISTS (
                          SELECT 1 FROM item_need_policies policy
                          WHERE policy.campaign_id=needs.campaign_id
                            AND policy.npc_id=needs.npc_id AND policy.need=needs.need
                      )
                )) OR {_STATUS_SQL}='chosen'
              )
        """
        return query, params

    def has_activity_db(self, db: sqlite3.Connection, campaign_id: str) -> bool:
        if not self.agency._table_exists_db(db, "item_actor_profiles"):
            return False
        query, params = self._candidate_actors_sql_db(db, campaign_id)
        return db.execute(f"SELECT 1 {query} LIMIT 1", params).fetchone() is not None

    def read_db(self, db: sqlite3.Connection, campaign_id: str, npc_id: str) -> dict:
        row = db.execute(
            """SELECT state_json FROM agency_actor_state
               WHERE campaign_id=? AND actor_kind='npc' AND actor_id=?""",
            (campaign_id, npc_id),
        ).fetchone()
        state = self.agency._loads(row["state_json"], {}) if row else {}
        value = state.get(_DECISION_KEY) if isinstance(state, dict) else None
        return value if isinstance(value, dict) else {}

    def _write_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, decision: dict
    ) -> None:
        db.execute(
            """INSERT INTO agency_actor_state(
                   campaign_id,actor_kind,actor_id,last_appraised_event_id,
                   last_step_world_time,state_json,updated_at)
               VALUES(?,'npc',?,0,NULL,json_object('survival_decision',json(?)),?)
               ON CONFLICT(campaign_id,actor_kind,actor_id) DO UPDATE SET
                   state_json=json_set(
                       CASE WHEN json_valid(agency_actor_state.state_json)
                              AND json_type(agency_actor_state.state_json)='object'
                            THEN agency_actor_state.state_json ELSE '{}' END,
                       '$.survival_decision',json(?)),
                   updated_at=excluded.updated_at""",
            (campaign_id, npc_id, self.e._dumps(decision), self.e._now(), self.e._dumps(decision)),
        )

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor: sqlite3.Row
    ) -> tuple[list[dict], str]:
        from .environment import EnvironmentKernel
        from .item_constraints import validate_inventory_quantity_db
        from .item_management import CONSUMPTION_MINUTES
        from .item_policies import ItemPolicyKernel
        from .player_survival import PlayerSurvivalKernel
        from .public_visibility import public_visibility_sql

        npc_id = str(actor["id"])
        if actor["status"] != "alive" or actor["hp"] <= 0:
            return [], "actor_incapacitated"
        if self.agency._creature_bound_db(db, campaign_id, npc_id):
            return [], "creature_control"
        needs = {
            str(row["need"]): float(row["value"])
            for row in db.execute(
                """SELECT need,value FROM npc_needs n
                   WHERE campaign_id=? AND npc_id=? AND value>=?
                     AND need IN ('hunger','thirst') AND NOT EXISTS (
                         SELECT 1 FROM item_need_policies p
                         WHERE p.campaign_id=n.campaign_id AND p.npc_id=n.npc_id
                           AND p.need=n.need
                     )""",
                (campaign_id, npc_id, _MIN_PRESSURE),
            )
        }
        if not needs:
            return [], "pressure_below_threshold"
        try:
            profile = ItemPolicyKernel(self.e).get_item_actor_profile_db(
                db, campaign_id, "npc", npc_id
            )
        except (TypeError, ValueError):
            return [], "invalid_actor_profile"
        if (
            not profile or not profile["enabled"]
            or "humanoid" not in profile["body_tags"]
            or not profile["manipulators"].get("mouth")
        ):
            return [], "profile_unavailable"
        accepted_tags = set(profile["diet"]["accepted_item_tags"])
        items = db.execute(
            f"""SELECT i.item_id,i.qty,d.base_price,d.tags_json,d.metadata_json
                FROM inventories i JOIN item_defs d
                  ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind='npc' AND i.owner_id=?
                  AND i.qty>=1 AND {public_visibility_sql('d.metadata_json')}
                  AND {public_visibility_sql('i.metadata_json')}
                  AND EXISTS (
                      SELECT 1 FROM json_each(
                          CASE WHEN json_valid(d.tags_json) THEN d.tags_json ELSE '[]' END
                      ) tag WHERE tag.value IN (SELECT value FROM json_each(?))
                  )
                  AND CASE WHEN json_valid(d.metadata_json)
                           THEN json_type(d.metadata_json,'$.survival')='object'
                           ELSE 0 END
                ORDER BY d.id LIMIT ?""",
            (campaign_id, npc_id, self.e._dumps(sorted(accepted_tags)), _MAX_ITEMS),
        ).fetchall()
        if not items:
            return [], "no_owned_compatible_supply"
        environment = EnvironmentKernel(self.e)
        hazard = max(
            environment.consideration_value_db(
                db, campaign_id, str(actor["location"]), effect
            )
            for effect in ("fire", "smoke")
        )
        time_cost = CONSUMPTION_MINUTES * 0.5
        risk_cost = CONSUMPTION_MINUTES * 8.0 * hazard
        survival = PlayerSurvivalKernel(self.e)
        options = []
        for item in items:
            item_id = str(item["item_id"])
            quantity = float(item["qty"])
            try:
                relief = survival.validate_item_survival_metadata(
                    self.e._loads(item["metadata_json"])["survival"]
                )
                # The existing NPC consumable operator reduces one need. Keep
                # authored multi-effect items on their explicit domain paths.
                if sum(bool(relief.get(key)) for key in _NEED_EFFECTS.values()) != 1:
                    continue
                validate_inventory_quantity_db(
                    self.e, db, campaign_id, "npc", npc_id, item_id, quantity - 1.0
                )
            except (KeyError, TypeError, ValueError):
                continue
            price = max(0.0, float(item["base_price"]))
            supply_cost = min(10.0, math.log1p(price)) + 3.0 / quantity
            for need, pressure in needs.items():
                amount = float(relief.get(_NEED_EFFECTS[need], 0.0))
                if amount <= 0.0:
                    continue
                benefit = min(pressure, amount) * pressure / 100.0
                options.append({
                    "item_id": item_id, "need": need, "pressure": pressure,
                    "quantity": 1.0, "relief": amount, "benefit": round(benefit, 8),
                    "supply_cost": round(supply_cost, 8),
                    "time_cost": time_cost, "duration_minutes": CONSUMPTION_MINUTES,
                    "risk_cost": round(risk_cost, 8),
                    "utility": round(benefit - supply_cost - time_cost - risk_cost, 8),
                })
        options.sort(key=lambda option: (-option["utility"], option["item_id"], option["need"]))
        return options, "no_feasible_supply" if not options else "utility_not_positive"

    def abandon_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, decision: dict,
        boundary: datetime, reason: str
    ) -> None:
        goal_id = decision["goal_id"]
        now = self.e._now()
        db.execute(
            """UPDATE agency_goals SET status='abandoned',updated_at=?
               WHERE campaign_id=? AND id=? AND status='active'""",
            (now, campaign_id, goal_id),
        )
        db.execute(
            """UPDATE agency_plan_steps SET status='skipped',last_error=?,updated_at=?
               WHERE campaign_id=? AND status='pending' AND plan_id IN (
                   SELECT id FROM agency_plans WHERE campaign_id=? AND goal_id=? AND status='active'
               )""",
            (reason, now, campaign_id, campaign_id, goal_id),
        )
        db.execute(
            """UPDATE agency_plans SET status='abandoned',updated_at=?
               WHERE campaign_id=? AND goal_id=? AND status='active'""",
            (now, campaign_id, goal_id),
        )
        # Plans are only intentions. MOP charges stock atomically at execution.
        # Abandoning a plan therefore releases the intent without a ledger refund.
        self._write_db(db, campaign_id, npc_id, {
            **decision, "status": "abandoned", "reason": reason,
            "reviewed_world_time": boundary.isoformat(),
            "next_review_world_time": (boundary + _REVIEW_INTERVAL).isoformat(),
        })

    def review_goal_db(
        self, db: sqlite3.Connection, campaign_id: str, actor: sqlite3.Row,
        goal_id: str, boundary: datetime
    ) -> bool:
        npc_id = str(actor["id"])
        decision = self.read_db(db, campaign_id, npc_id)
        if decision.get("status") != "chosen" or decision.get("goal_id") != goal_id:
            return True
        options, reason = self._options_db(db, campaign_id, actor)
        best = options[0] if options and options[0]["utility"] > 0 else None
        prior_option = decision["option"]
        if best is not None:
            identity = ("item_id", "need", "quantity", "relief")
            if all(best[key] == prior_option[key] for key in identity):
                self._write_db(db, campaign_id, npc_id, {
                    **decision,
                    "reviewed_world_time": boundary.isoformat(),
                    "next_review_world_time": (boundary + _REVIEW_INTERVAL).isoformat(),
                    "last_rechecked_location": str(actor["location"]),
                })
                return True
            reason = "opportunity_changed"
        self.abandon_db(db, campaign_id, npc_id, decision, boundary, reason)
        return False

    def abandon_goal_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, goal_id: str,
        boundary: datetime, reason: str,
    ) -> bool:
        decision = self.read_db(db, campaign_id, npc_id)
        if decision.get("status") != "chosen" or decision.get("goal_id") != goal_id:
            return False
        self.abandon_db(db, campaign_id, npc_id, decision, boundary, reason)
        return True

    def record_outcome_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str, goal_id: str,
        boundary: datetime, outcome: dict,
    ) -> bool:
        if outcome["status"] not in {"completed", "failed", "needs_replan"}:
            return False
        decision = self.read_db(db, campaign_id, npc_id)
        if decision.get("status") != "chosen" or decision.get("goal_id") != goal_id:
            return False
        if outcome["status"] == "completed":
            self._write_db(db, campaign_id, npc_id, {
                **decision, "status": "completed", "reviewed_world_time": boundary.isoformat(),
                "next_review_world_time": (boundary + _REVIEW_INTERVAL).isoformat(),
                "execution_id": outcome.get("execution_id"),
                "activity_committed_until": outcome.get("activity_committed_until"),
            })
        else:
            self.abandon_db(db, campaign_id, npc_id, decision, boundary, "execution_invalidated")
        return True

    def step_db(
        self, db: sqlite3.Connection, campaign_id: str, boundary: datetime,
    ) -> int:
        from .item_management import ItemManagementKernel

        if not self.agency._table_exists_db(db, "item_actor_profiles"):
            return 0
        query, params = self._candidate_actors_sql_db(db, campaign_id)
        actors = db.execute(
            f"""SELECT n.* {query}
                 AND COALESCE({_NEXT_REVIEW_SQL},'')<=?
                 ORDER BY COALESCE({_STATUS_SQL}='chosen',0) DESC,{_LAST_REVIEW_SQL},n.id
                 LIMIT ?""",
            (*params, boundary.isoformat(), _MAX_ACTORS),
        ).fetchall()
        created = 0
        for actor in actors:
            npc_id = str(actor["id"])
            prior = self.read_db(db, campaign_id, npc_id)
            if prior.get("status") == "chosen":
                goal = db.execute(
                    "SELECT status FROM agency_goals WHERE campaign_id=? AND id=?",
                    (campaign_id, prior["goal_id"]),
                ).fetchone()
                if not goal or goal["status"] != "active":
                    self.abandon_db(db, campaign_id, npc_id, prior, boundary, "goal_inactive")
                else:
                    self.review_goal_db(db, campaign_id, actor, prior["goal_id"], boundary)
                continue
            decision: dict[str, Any] = {
                "status": "inaction", "location": str(actor["location"]),
                "reviewed_world_time": boundary.isoformat(),
                "next_review_world_time": (boundary + _REVIEW_INTERVAL).isoformat(),
            }
            existing = db.execute(
                """SELECT 1 FROM agency_goals
                   WHERE campaign_id=? AND actor_kind='npc' AND actor_id=? AND status='active'""",
                (campaign_id, npc_id),
            ).fetchone()
            if existing or self.agency._npc_action_busy_db(db, campaign_id, npc_id, boundary):
                self._write_db(db, campaign_id, npc_id, {**decision, "reason": "prior_commitment"})
                continue
            options, reason = self._options_db(db, campaign_id, actor)
            decision.update(reason=reason, candidates_considered=len(options))
            if options and options[0]["utility"] > 0:
                option = options[0]
                request_id = f"agency-survival:{npc_id}:{boundary.isoformat()}"
                db.execute("SAVEPOINT agency_survival_registration")
                try:
                    goal = ItemManagementKernel(self.e).request_consumption_db(
                        db, campaign_id, request_id, npc_id, options=[{
                            "item_id": option["item_id"], "need": option["need"],
                            "quantity": option["quantity"], "relief": option["relief"],
                            "utility": option["utility"], "min_need": _MIN_PRESSURE,
                        }],
                    )
                    if goal["status"] != "active":
                        raise ValueError("survival episode has already resolved")
                except (KeyError, TypeError, ValueError):
                    db.execute("ROLLBACK TO SAVEPOINT agency_survival_registration")
                    decision["reason"] = "registration_rejected"
                else:
                    decision.update(
                        status="chosen", reason="highest_positive_utility", goal_id=goal["id"],
                        option=option, chooser=f"npc:{npc_id}", asset_owner=f"npc:{npc_id}",
                        authorization="owned_compatible_supply", resolver="item_management",
                    )
                    created += 1
                finally:
                    db.execute("RELEASE SAVEPOINT agency_survival_registration")
            self._write_db(db, campaign_id, npc_id, decision)
        return created
