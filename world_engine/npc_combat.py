"""Bounded server-owned responses for public duels and frozen-side parties."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import nullcontext
from heapq import heappop, heappush
from math import isfinite
from typing import Any

from .action_errors import ActionContractError
from .rules import RulesKernel

PUBLIC_PARTY_SKIP_REASONS = frozenset({
    "actor_missing",
    "actor_not_capable",
    "actor_not_local",
    "role_inactive",
    "party_awaiting_death_save",
})


class _TransactionBoundEngine:
    """Expose an existing write transaction to public RulesKernel methods."""

    def __init__(self, engine: Any, db: sqlite3.Connection):
        self._engine = engine
        self._transaction = db

    def __getattr__(self, name: str) -> Any:
        return getattr(self._engine, name)

    def _write_db(self):
        return nullcontext(self._transaction)


class NpcCombatKernel:
    """Resolve only authored NPC attacks; this is intentionally not a general AI."""

    MAX_CANDIDATES = 16
    MAX_PURSUIT_EXPANSIONS = 4096

    def __init__(self, engine: Any):
        self.e = engine

    @staticmethod
    def duel_participants(
        combat: Mapping[str, Any], controlled_actor_id: str,
    ) -> tuple[str, str] | None:
        participants = combat.get("participants")
        if not isinstance(participants, list) or len(participants) != 2:
            return None
        characters = [
            str(item.get("id") or "") for item in participants
            if isinstance(item, Mapping) and item.get("kind") == "character"
        ]
        npcs = [
            str(item.get("id") or "") for item in participants
            if isinstance(item, Mapping) and item.get("kind") == "npc"
        ]
        if len(characters) != 1 or len(npcs) != 1 or characters[0] != controlled_actor_id:
            return None
        return characters[0], npcs[0]

    def _candidates_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str,
    ) -> list[dict[str, Any]]:
        rows = db.execute(
            """SELECT a.* FROM rule_activities a
               JOIN rule_actor_objects owned
                 ON owned.campaign_id=a.campaign_id AND owned.object_id=a.object_id
               WHERE a.campaign_id=? AND owned.actor_kind='npc' AND owned.actor_id=?
                 AND a.enabled=1 AND a.activity_type='attack'
               ORDER BY a.id LIMIT ?""",
            (campaign_id, npc_id, self.MAX_CANDIDATES),
        ).fetchall()
        rules = RulesKernel(self.e)
        usable: list[dict[str, Any]] = []
        for row in rows:
            # Authored/generated rows are untrusted at this boundary.  A malformed
            # owned row must not prevent a later valid, server-owned action from
            # resolving; no state has been changed while decoding.
            try:
                activity = rules._decode_activity(row)
                targeting = activity.get("targeting")
                is_simple_single_target = (
                    isinstance(targeting, Mapping)
                    and targeting.get("mode") == "single"
                    # Stored canonical activities use a JSON integer.  Do not
                    # coerce malformed authoring data into a usable action.
                    and targeting.get("max_targets", 1) == 1
                    and not isinstance(targeting.get("max_targets", 1), bool)
                    and isinstance(activity.get("damage"), list)
                    and bool(activity["damage"])
                    and not activity.get("effects")
                    and not activity.get("special")
                    and not activity.get("world_event_type")
                )
            except (TypeError, ValueError):
                continue
            if not is_simple_single_target:
                continue
            usable.append(activity)
        return usable

    @staticmethod
    def _project_result(
        result: Mapping[str, Any],
        target_kind: str,
        target_id: str,
        movement: Mapping[str, Any] | None = None,
        *, actor_id: str | None = None, side: str | None = None,
    ) -> dict[str, Any]:
        outcomes = result.get("results")
        outcome = outcomes[0] if isinstance(outcomes, list) and outcomes else {}
        attack = outcome.get("attack") if isinstance(outcome, Mapping) else {}
        damage = outcome.get("damage") if isinstance(outcome, Mapping) else {}
        projected = {
            "status": "responded",
            "target": {"kind": target_kind, "id": target_id},
            "hit": bool(outcome.get("hit")) if isinstance(outcome, Mapping) else False,
            "critical": bool(outcome.get("critical")) if isinstance(outcome, Mapping) else False,
            "attack_total": int(attack.get("total", 0)) if isinstance(attack, Mapping) else 0,
            "damage_applied": int(damage.get("applied_total", 0)) if isinstance(damage, Mapping) else 0,
            "target_died": bool(damage.get("died")) if isinstance(damage, Mapping) else False,
        }
        if movement is not None:
            projected["movement"] = {
                "position": dict(movement["position"]),
                "path": list(movement["path"]),
                "movement_cost": int(movement["movement_cost"]),
                "movement_remaining": int(movement["movement_remaining"]),
            }
        if actor_id is not None:
            projected["actor"] = {"kind": "npc", "id": actor_id}
        if side is not None:
            projected["side"] = side
        return projected

    @staticmethod
    def _movement_only_result(
        target_kind: str, target_id: str, movement: Mapping[str, Any],
        *, actor_id: str | None = None, side: str | None = None,
    ) -> dict[str, Any]:
        result = {
            "status": "responded",
            "reason": "pursuit_movement_only",
            "target": {"kind": target_kind, "id": target_id},
            "hit": False,
            "critical": False,
            "attack_total": 0,
            "damage_applied": 0,
            "target_died": False,
            "movement": {
                "position": dict(movement["position"]),
                "path": list(movement["path"]),
                "movement_cost": int(movement["movement_cost"]),
                "movement_remaining": int(movement["movement_remaining"]),
            },
        }
        if actor_id is not None:
            result["actor"] = {"kind": "npc", "id": actor_id}
        if side is not None:
            result["side"] = side
        return result

    def _pursuit_path_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        combat: Mapping[str, Any],
        npc_id: str,
        target_kind: str,
        target_id: str,
        targeting: Mapping[str, Any],
    ) -> tuple[list[dict[str, int]], int] | str | None:
        """Find the least-cost authoritative-grid path to a legal attack cell."""
        combat_id = str(combat["id"])
        source = db.execute(
            """SELECT x,y FROM combat_positions
               WHERE campaign_id=? AND combat_id=? AND actor_kind='npc' AND actor_id=?""",
            (campaign_id, combat_id, npc_id),
        ).fetchone()
        target = db.execute(
            """SELECT x,y,cover FROM combat_positions
               WHERE campaign_id=? AND combat_id=? AND actor_kind=? AND actor_id=?""",
            (campaign_id, combat_id, target_kind, target_id),
        ).fetchone()
        if not source or not target or str(target["cover"] or "none") == "total":
            return None

        normal = targeting.get("range_cells")
        long_range = targeting.get("long_range_cells")
        raw_limit = long_range if long_range is not None else normal
        if isinstance(raw_limit, bool):
            return None
        try:
            range_limit = float(raw_limit) if raw_limit is not None else float("inf")
        except (TypeError, ValueError):
            return None
        if range_limit < 0 or not (isfinite(range_limit) or range_limit == float("inf")):
            return None

        width = int(combat["grid_width"])
        height = int(combat["grid_height"])
        start = (int(source["x"]), int(source["y"]))
        target_cell = (int(target["x"]), int(target["y"]))
        terrain_rows = db.execute(
            """SELECT x,y,blocks_los,difficult FROM combat_terrain
               WHERE campaign_id=? AND combat_id=?""",
            (campaign_id, combat_id),
        ).fetchall()
        blocked = {
            (int(row["x"]), int(row["y"]))
            for row in terrain_rows if bool(row["blocks_los"])
        }
        difficult = {
            (int(row["x"]), int(row["y"]))
            for row in terrain_rows if bool(row["difficult"])
        }
        occupied = {
            (int(row["x"]), int(row["y"]))
            for row in db.execute(
                """SELECT x,y FROM combat_positions
                   WHERE campaign_id=? AND combat_id=?
                     AND NOT (actor_kind='npc' AND actor_id=?)""",
                (campaign_id, combat_id, npc_id),
            ).fetchall()
        }

        def can_attack(cell: tuple[int, int]) -> bool:
            distance = max(abs(cell[0] - target_cell[0]), abs(cell[1] - target_cell[1]))
            if distance > range_limit:
                return False
            line = self.e._grid_line_cells(*cell, *target_cell)[1:-1]
            return not any(point in blocked for point in line)

        # A geometrically legal start means the direct attempt failed for a
        # non-spatial reason; movement must not turn that into a free response.
        if can_attack(start):
            return None

        best: dict[tuple[int, int], int] = {start: 0}
        previous: dict[tuple[int, int], tuple[int, int]] = {}
        queue: list[tuple[int, int, int, int]] = [
            (0, max(abs(start[0] - target_cell[0]), abs(start[1] - target_cell[1])), start[1], start[0]),
        ]
        goal: tuple[int, int] | None = None
        expansions = 0
        while queue:
            cost, _distance, y, x = heappop(queue)
            cell = (x, y)
            if cost != best.get(cell):
                continue
            expansions += 1
            if expansions > self.MAX_PURSUIT_EXPANSIONS:
                return "search_cap"
            if cell != start and can_attack(cell):
                goal = cell
                break
            for dx, dy in (
                (-1, -1), (0, -1), (1, -1),
                (-1, 0),             (1, 0),
                (-1, 1),  (0, 1),   (1, 1),
            ):
                neighbor = (x + dx, y + dy)
                if not (0 <= neighbor[0] < width and 0 <= neighbor[1] < height):
                    continue
                if neighbor in blocked or neighbor in occupied:
                    continue
                step_cost = 2 if neighbor in difficult else 1
                new_cost = cost + step_cost
                if new_cost >= best.get(neighbor, new_cost + 1):
                    continue
                best[neighbor] = new_cost
                previous[neighbor] = cell
                distance = max(
                    abs(neighbor[0] - target_cell[0]),
                    abs(neighbor[1] - target_cell[1]),
                )
                heappush(queue, (new_cost, distance, neighbor[1], neighbor[0]))
        if goal is None:
            return None

        cells: list[tuple[int, int]] = []
        cursor = goal
        while cursor != start:
            cells.append(cursor)
            cursor = previous[cursor]
        cells.reverse()
        path = [
            {"x": x, "y": y, "cost": 2 if (x, y) in difficult else 1}
            for x, y in cells
        ]
        return path, best[goal]

    @staticmethod
    def _affordable_prefix(
        path: list[dict[str, int]], movement_remaining: int,
    ) -> list[dict[str, int]]:
        spent = 0
        affordable: list[dict[str, int]] = []
        for cell in path:
            step_cost = int(cell["cost"])
            if spent + step_cost > movement_remaining:
                break
            affordable.append({"x": int(cell["x"]), "y": int(cell["y"])})
            spent += step_cost
        return affordable

    def _public_party_target_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        combat: Mapping[str, Any],
        npc_id: str,
        party: Mapping[str, Any],
    ) -> tuple[dict[str, str] | None, str | None, str | None]:
        """Select a visible committed opponent without accepting a caller target."""
        party_refs = party.get("party")
        opponents = party.get("opponents")
        if not isinstance(party_refs, frozenset) or not isinstance(opponents, tuple):
            return None, None, "party_context_invalid"
        actor_ref = ("npc", npc_id)
        if actor_ref in party_refs:
            side = "player"
            skipped_ids = {
                str(item.get("npc_id") or "")
                for item in party.get("skipped_companions", ())
                if isinstance(item, Mapping)
            }
            if npc_id in skipped_ids:
                return None, side, "role_inactive"
            raw_targets = [dict(item) for item in opponents if isinstance(item, Mapping)]
        else:
            side = "opposition"
            opponent_ids = {
                str(item.get("id") or "") for item in opponents
                if isinstance(item, Mapping) and item.get("kind") == "npc"
            }
            if npc_id not in opponent_ids:
                return None, None, "actor_not_on_frozen_side"
            raw_targets = [
                {"kind": str(kind), "id": str(actor_id)}
                for kind, actor_id in party_refs
            ]
        combat_id = str(combat["id"])
        source = db.execute(
            """SELECT x,y FROM combat_positions
               WHERE campaign_id=? AND combat_id=? AND actor_kind='npc' AND actor_id=?""",
            (campaign_id, combat_id, npc_id),
        ).fetchone()
        if source is None:
            return None, side, "actor_position_unavailable"
        ranked: list[tuple[int, str, str, dict[str, str]]] = []
        downed_character = False
        incomplete_targets = False
        rules = RulesKernel(self.e)
        for target in raw_targets:
            kind = str(target.get("kind") or "")
            target_id = str(target.get("id") or "")
            if kind not in {"character", "npc"} or not target_id:
                incomplete_targets = True
                continue
            try:
                actor = self.e._get_actor_db(db, campaign_id, kind, target_id)
            except (KeyError, TypeError, ValueError):
                incomplete_targets = True
                continue
            if (
                str(actor.get("status") or "") != "alive"
                or str(actor.get("location") or "") != str(combat.get("location") or "")
            ):
                continue
            position = db.execute(
                """SELECT x,y FROM combat_positions
                   WHERE campaign_id=? AND combat_id=? AND actor_kind=? AND actor_id=?""",
                (campaign_id, combat_id, kind, target_id),
            ).fetchone()
            if position is None or not (
                0 <= int(position["x"]) < int(combat["grid_width"])
                and 0 <= int(position["y"]) < int(combat["grid_height"])
            ):
                incomplete_targets = True
                continue
            if int(actor.get("hp", 0)) <= 0:
                if (
                    side == "opposition"
                    and (kind, target_id) == ("character", party.get("character_id"))
                    and rules._character_awaits_death_save_db(db, campaign_id, actor)
                ):
                    downed_character = True
                continue
            distance = max(
                abs(int(source["x"]) - int(position["x"])),
                abs(int(source["y"]) - int(position["y"])),
            )
            ranked.append((distance, kind, target_id, {"kind": kind, "id": target_id}))
        if not ranked:
            if downed_character and not incomplete_targets and (
                0 <= int(source["x"]) < int(combat["grid_width"])
                and 0 <= int(source["y"]) < int(combat["grid_height"])
            ):
                return None, side, "party_awaiting_death_save"
            return None, side, "no_capable_committed_opponent"
        ranked.sort(key=lambda item: item[:3])
        return ranked[0][3], side, None

    def resolve_public_party_response_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        combat: Mapping[str, Any],
        controlled_actor_id: str,
        party: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Resolve one current NPC turn from frozen public sides and owned actions.

        This is intentionally a server-only primitive.  It accepts no action,
        target, bonus, damage, equipment, or movement selection from the
        caller; the selected NPC can use only its canonical owned activity.
        """
        current = combat.get("current_turn") or {}
        npc_id = str(current.get("id") or "")
        if (current.get("kind"), npc_id) != ("npc", npc_id) or not npc_id:
            raise ActionContractError("PUBLIC_NPC_RESPONSE_NOT_CURRENT_TURN", stage="feasibility")
        participants = {
            (str(item.get("kind") or ""), str(item.get("id") or ""))
            for item in combat.get("participants", [])
            if isinstance(item, Mapping)
        }
        if ("npc", npc_id) not in participants:
            return {"status": "unsupported", "reason": "actor_not_participant", "actor": {"kind": "npc", "id": npc_id}}
        try:
            npc = self.e._get_actor_db(db, campaign_id, "npc", npc_id)
        except (KeyError, TypeError, ValueError):
            return {"status": "skipped", "reason": "actor_missing", "actor": {"kind": "npc", "id": npc_id}}
        if str(npc.get("status") or "") != "alive" or int(npc.get("hp", 0)) <= 0:
            return {"status": "skipped", "reason": "actor_not_capable", "actor": {"kind": "npc", "id": npc_id}}
        if str(npc.get("location") or "") != str(combat.get("location") or ""):
            return {"status": "skipped", "reason": "actor_not_local", "actor": {"kind": "npc", "id": npc_id}}
        target, side, skipped_reason = self._public_party_target_db(
            db, campaign_id, combat, npc_id, party,
        )
        if skipped_reason == "party_awaiting_death_save" and not self._candidates_db(
            db, campaign_id, npc_id,
        ):
            return {"status": "unsupported", "reason": "no_usable_owned_offensive_action", "actor": {"kind": "npc", "id": npc_id}, "side": side}
        if skipped_reason in PUBLIC_PARTY_SKIP_REASONS:
            return {"status": "skipped", "reason": skipped_reason, "actor": {"kind": "npc", "id": npc_id}, "side": side}
        if skipped_reason is not None or target is None or side is None:
            return {"status": "unsupported", "reason": skipped_reason or "party_target_unavailable", "actor": {"kind": "npc", "id": npc_id}}
        candidates = self._candidates_db(db, campaign_id, npc_id)
        if not candidates:
            return {"status": "unsupported", "reason": "no_usable_owned_offensive_action", "actor": {"kind": "npc", "id": npc_id}, "side": side}
        rules = RulesKernel(self.e)
        movement_rules = RulesKernel(_TransactionBoundEngine(self.e, db))
        rejected = 0
        found_path = False
        movement_blocked = False
        for index, activity in enumerate(candidates):
            name = f"npc_party_combat_candidate_{index}"
            db.execute(f"SAVEPOINT {name}")
            try:
                result = rules.resolve_activity(
                    campaign_id, str(activity["id"]), "npc", npc_id,
                    targets=[target], combat_id=str(combat["id"]), _db=db,
                )
            except (ActionContractError, KeyError, PermissionError, TypeError, ValueError):
                db.execute(f"ROLLBACK TO {name}")
                db.execute(f"RELEASE {name}")
                rejected += 1
                continue
            db.execute(f"RELEASE {name}")
            return self._project_result(result, target["kind"], target["id"], actor_id=npc_id, side=side)
        for index, activity in enumerate(candidates):
            planned = self._pursuit_path_db(
                db, campaign_id, combat, npc_id, target["kind"], target["id"], activity["targeting"],
            )
            if planned == "search_cap":
                return {"status": "unsupported", "reason": "pursuit_search_cap_reached", "actor": {"kind": "npc", "id": npc_id}, "side": side, "candidates_rejected": rejected}
            if planned is None:
                continue
            found_path = True
            path, total_cost = planned
            state = db.execute(
                """SELECT movement_remaining FROM rule_turn_state
                   WHERE campaign_id=? AND combat_id=? AND actor_kind='npc' AND actor_id=?""",
                (campaign_id, str(combat["id"]), npc_id),
            ).fetchone()
            if not state:
                state = rules.reset_turn_state_db(
                    db, campaign_id, str(combat["id"]), "npc", npc_id, int(combat["round"]),
                )
            remaining = int(state["movement_remaining"])
            name = f"npc_party_combat_pursuit_{index}"
            db.execute(f"SAVEPOINT {name}")
            try:
                if total_cost <= remaining:
                    move = movement_rules.move_in_combat(
                        campaign_id, "npc", npc_id, str(combat["id"]),
                        [{"x": cell["x"], "y": cell["y"]} for cell in path],
                    )
                    result = rules.resolve_activity(
                        campaign_id, str(activity["id"]), "npc", npc_id,
                        targets=[target], combat_id=str(combat["id"]), _db=db,
                    )
                    db.execute(f"RELEASE {name}")
                    return self._project_result(result, target["kind"], target["id"], move, actor_id=npc_id, side=side)
                goal = path[-1]
                db.execute(
                    """UPDATE combat_positions SET x=?,y=?
                       WHERE campaign_id=? AND combat_id=? AND actor_kind='npc' AND actor_id=?""",
                    (goal["x"], goal["y"], campaign_id, str(combat["id"]), npc_id),
                )
                rules.resolve_activity(
                    campaign_id, str(activity["id"]), "npc", npc_id,
                    targets=[target], combat_id=str(combat["id"]), _db=db,
                )
                db.execute(f"ROLLBACK TO {name}")
                affordable = self._affordable_prefix(path, remaining)
                if not affordable:
                    db.execute(f"RELEASE {name}")
                    movement_blocked = True
                    continue
                move = movement_rules.move_in_combat(
                    campaign_id, "npc", npc_id, str(combat["id"]), affordable,
                )
            except (ActionContractError, KeyError, PermissionError, TypeError, ValueError):
                db.execute(f"ROLLBACK TO {name}")
                db.execute(f"RELEASE {name}")
                rejected += 1
                continue
            db.execute(f"RELEASE {name}")
            return self._movement_only_result(target["kind"], target["id"], move, actor_id=npc_id, side=side)
        if found_path and movement_blocked:
            reason = "insufficient_movement_to_pursue"
        elif not found_path:
            reason = "no_reachable_attack_position"
        else:
            reason = "no_usable_owned_offensive_action"
        return {"status": "unsupported", "reason": reason, "actor": {"kind": "npc", "id": npc_id}, "side": side, "candidates_rejected": rejected}

    def resolve_public_duel_response_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        combat: Mapping[str, Any],
        controlled_actor_id: str,
    ) -> dict[str, Any]:
        """Resolve one NPC turn or return a safe, explicit unsupported result.

        Every candidate runs in a savepoint. A rejected feasibility candidate
        rolls back all action-economy, resource, event, and RNG-ledger writes
        before the next authored candidate is attempted.
        """
        duel = self.duel_participants(combat, controlled_actor_id)
        if duel is None:
            raise ActionContractError("PUBLIC_COMBAT_DUEL_REQUIRED", stage="authorization")
        character_id, npc_id = duel
        current = combat.get("current_turn") or {}
        if (current.get("kind"), current.get("id")) != ("npc", npc_id):
            raise ActionContractError("PUBLIC_NPC_RESPONSE_NOT_CURRENT_TURN", stage="feasibility")
        npc = self.e._get_actor_db(db, campaign_id, "npc", npc_id)
        character = self.e._get_actor_db(db, campaign_id, "character", character_id)
        if str(npc.get("status") or "alive") != "alive" or int(npc.get("hp", 0)) <= 0:
            return {"status": "unsupported", "reason": "npc_not_capable"}
        if str(character.get("status") or "alive") == "dead":
            return {"status": "unsupported", "reason": "opponent_not_capable"}

        candidates = self._candidates_db(db, campaign_id, npc_id)
        if not candidates:
            return {"status": "unsupported", "reason": "no_usable_owned_offensive_action"}
        rules = RulesKernel(self.e)
        movement_rules = RulesKernel(_TransactionBoundEngine(self.e, db))
        rejected = 0
        found_path = False
        movement_blocked = False
        for index, activity in enumerate(candidates):
            name = f"npc_combat_candidate_{index}"
            db.execute(f"SAVEPOINT {name}")
            try:
                result = rules.resolve_activity(
                    campaign_id,
                    str(activity["id"]),
                    "npc",
                    npc_id,
                    targets=[{"kind": "character", "id": character_id}],
                    combat_id=str(combat["id"]),
                    _db=db,
                )
            except (ActionContractError, KeyError, PermissionError, TypeError, ValueError):
                db.execute(f"ROLLBACK TO {name}")
                db.execute(f"RELEASE {name}")
                rejected += 1
                continue
            db.execute(f"RELEASE {name}")
            return self._project_result(result, "character", character_id)
        for index, activity in enumerate(candidates):
            planned = self._pursuit_path_db(
                db,
                campaign_id,
                combat,
                npc_id,
                "character",
                character_id,
                activity["targeting"],
            )
            if planned == "search_cap":
                return {
                    "status": "unsupported",
                    "reason": "pursuit_search_cap_reached",
                    "candidates_rejected": rejected,
                }
            if planned is None:
                continue
            found_path = True
            path, total_cost = planned
            state = db.execute(
                """SELECT movement_remaining FROM rule_turn_state
                   WHERE campaign_id=? AND combat_id=? AND actor_kind='npc' AND actor_id=?""",
                (campaign_id, str(combat["id"]), npc_id),
            ).fetchone()
            if not state:
                state = rules.reset_turn_state_db(
                    db, campaign_id, str(combat["id"]), "npc", npc_id, int(combat["round"]),
                )
            remaining = int(state["movement_remaining"])
            name = f"npc_combat_pursuit_{index}"
            db.execute(f"SAVEPOINT {name}")
            try:
                if total_cost <= remaining:
                    move = movement_rules.move_in_combat(
                        campaign_id,
                        "npc",
                        npc_id,
                        str(combat["id"]),
                        [{"x": cell["x"], "y": cell["y"]} for cell in path],
                    )
                    result = rules.resolve_activity(
                        campaign_id,
                        str(activity["id"]),
                        "npc",
                        npc_id,
                        targets=[{"kind": "character", "id": character_id}],
                        combat_id=str(combat["id"]),
                        _db=db,
                    )
                    db.execute(f"RELEASE {name}")
                    return self._project_result(result, "character", character_id, move)

                # Prove the same owned candidate is executable from the legal
                # endpoint before committing a movement-only turn. The entire
                # hypothetical resolution, including RNG/resources, is rolled
                # back before authoritative movement is applied.
                goal = path[-1]
                db.execute(
                    """UPDATE combat_positions SET x=?,y=?
                       WHERE campaign_id=? AND combat_id=? AND actor_kind='npc' AND actor_id=?""",
                    (goal["x"], goal["y"], campaign_id, str(combat["id"]), npc_id),
                )
                rules.resolve_activity(
                    campaign_id,
                    str(activity["id"]),
                    "npc",
                    npc_id,
                    targets=[{"kind": "character", "id": character_id}],
                    combat_id=str(combat["id"]),
                    _db=db,
                )
                db.execute(f"ROLLBACK TO {name}")
                affordable = self._affordable_prefix(path, remaining)
                if not affordable:
                    db.execute(f"RELEASE {name}")
                    movement_blocked = True
                    continue
                move = movement_rules.move_in_combat(
                    campaign_id, "npc", npc_id, str(combat["id"]), affordable,
                )
            except (ActionContractError, KeyError, PermissionError, TypeError, ValueError):
                db.execute(f"ROLLBACK TO {name}")
                db.execute(f"RELEASE {name}")
                rejected += 1
                continue
            db.execute(f"RELEASE {name}")
            return self._movement_only_result("character", character_id, move)
        if found_path and movement_blocked:
            return {
                "status": "unsupported",
                "reason": "insufficient_movement_to_pursue",
                "candidates_rejected": rejected,
            }
        if not found_path:
            return {
                "status": "unsupported",
                "reason": "no_reachable_attack_position",
                "candidates_rejected": rejected,
            }
        return {
            "status": "unsupported",
            "reason": "no_usable_owned_offensive_action",
            "candidates_rejected": rejected,
        }
