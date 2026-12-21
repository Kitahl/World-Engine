"""Small, server-owned player interaction mechanics.

This module deliberately owns only the transactional domain effects for a few
ordinary interactions.  HTTP/PBEM admission, save binding and turn
idempotency live at the public-turn boundary; every write below still
revalidates the actor, target and local service under one SQLite write lock.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar

from .business_services import PLAYER_LODGING_PAYMENT, lodging_owner_db, lodging_sales_open
from .economy import EconomyKernel
from .equipment import EquipmentKernel
from .player_checks import _check_modifier
from .public_visibility import animal_actor, PERSON_STATS_SQL, is_publicly_visible, public_visibility_sql
from .simulation import record_relationship_event


class PlayerInteractionError(ValueError):
    """Stable domain rejection for a player interaction."""


class PlayerInteractionKernel:
    """Atomic local player interactions backed by canonical world state."""

    VERSION = "WE-PLAYER-INTERACTIONS-1.2"
    _DURATIONS: ClassVar[dict[str, int]] = {
        "gift": 1, "sneak": 1, "pickpocket": 1, "report_crime": 5,
        "investigate_crime": 30, "claim_bounty": 5, "surrender_crime": 5,
        "inspect": 0, "open": 1, "close": 1, "push": 1, "pull": 1,
        "carry": 1, "place": 1, "activate": 1, "options": 0,
    }
    _OBJECT_OPERATIONS = frozenset({"inspect", "open", "close", "push", "pull", "carry", "place", "activate"})
    _OBJECT_REACH_METERS = 3.0
    # Gift gratitude is deliberately small and directional: it changes how the
    # NPC feels about the player, never the reverse relationship. At or below
    # the guarded threshold, an accepted transfer does not imply warmth.
    _GIFT_AFFECTION_DELTA = 1
    _GIFT_GRATITUDE_COOLDOWN = timedelta(hours=24)
    _GUARDED_AFFECTION_MAX = -25
    _RECEPTIVE_AFFECTION_MIN = 25
    _MAX_LODGING_RESERVATIONS = 100
    _MAX_LODGING_MINUTES = 1_440
    _MAX_GIFT_QUANTITY = 1_000_000.0
    _CURRENCY_TRANSFER_LIMIT = 1.0
    _ITEM_TRANSFER_LIMIT = 1.0

    def __init__(self, engine: Any):
        self.e = engine

    @staticmethod
    def _mapping(value: Any, field: str) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise PlayerInteractionError(f"{field} must be an object")
        return dict(value)

    def _id(self, value: Any, field: str) -> str:
        if not isinstance(value, str):
            raise PlayerInteractionError(f"{field} must be an identifier")
        try:
            return self.e._clean_id(value)
        except (TypeError, ValueError) as exc:
            raise PlayerInteractionError(f"{field} must be an identifier") from exc

    @staticmethod
    def _positive_number(value: Any, field: str, *, maximum: float) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PlayerInteractionError(f"{field} must be a finite positive number")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise PlayerInteractionError(f"{field} must be a finite positive number") from exc
        if not math.isfinite(number) or not 0 < number <= maximum:
            raise PlayerInteractionError(f"{field} is out of range")
        return number

    @staticmethod
    def _world_time(value: Any) -> datetime:
        try:
            parsed = datetime.fromisoformat(str(value))
        except (TypeError, ValueError) as exc:
            raise PlayerInteractionError("campaign world time is invalid") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _campaign_time_db(self, db: sqlite3.Connection, campaign_id: str) -> datetime:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if row is None:
            raise KeyError("unknown campaign")
        return self._world_time(row["world_time"])

    def _character_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> dict[str, Any]:
        actor = self.e._get_character_db(db, campaign_id, actor_id)
        if str(actor.get("status") or "alive") != "alive" or int(actor.get("hp") or 0) <= 0:
            raise PlayerInteractionError("controlled character is not able to interact")
        return actor

    def _public_actor_ready_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str) -> None:
        from .action_references import interaction_block_db

        reason = interaction_block_db(self.e, db, campaign_id, actor_id, "player.interact")
        if reason:
            raise PlayerInteractionError(reason)

    def _local_living_npc_db(
        self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], npc_id: str
    ) -> dict[str, Any]:
        try:
            npc = self.e._get_npc_db(db, campaign_id, npc_id)
        except (KeyError, TypeError, ValueError) as exc:
            # Direct-provider callers receive the same non-enumerating result
            # for absent and non-local NPCs.  The public reference resolver
            # collapses this domain error into ACTION_REFERENCE_NOT_AVAILABLE.
            raise PlayerInteractionError(
                "NPC is not available for this local interaction"
            ) from exc
        stats = npc.get("stats")
        if (
            not is_publicly_visible(stats)
            or animal_actor(stats)
            or str(npc.get("location") or "") != str(actor.get("location") or "")
            or str(npc.get("status") or "alive") != "alive"
            or int(npc.get("hp") or 0) <= 0
        ):
            raise PlayerInteractionError("NPC is not available for this local interaction")
        return npc

    @staticmethod
    def _public_service(row: sqlite3.Row, state: Mapping[str, Any]) -> bool:
        return (
            is_publicly_visible(state)
            and state.get("private") is not True
            and str(state.get("access") or "").strip().lower() != "private_owner"
            and state.get("active") is not False
            and str(row["kind"]).strip().lower() == "lodging"
        )

    def _lodging_spec_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: Mapping[str, Any],
        service_id: str,
        *,
        require_capacity: bool,
        manage_owned: bool = False,
    ) -> tuple[sqlite3.Row, dict[str, Any], dict[str, Any], list[dict[str, str]]]:
        row = db.execute(
            "SELECT * FROM town_services WHERE campaign_id=? AND id=?",
            (campaign_id, service_id),
        ).fetchone()
        if row is None or str(row["location_id"]) != str(actor.get("location") or ""):
            raise PlayerInteractionError("lodging service is not available here")
        state = self.e._loads(row["state_json"] or "{}")
        if not isinstance(state, Mapping) or not self._public_service(row, state):
            raise PlayerInteractionError("lodging service is not available here")
        lodging = state.get("lodging")
        if not isinstance(lodging, Mapping):
            raise PlayerInteractionError("lodging service has no authored rental terms")
        allowed = {"price", "currency_key", "capacity", "duration_minutes", "credit_owner", "reservations"}
        if set(lodging) - allowed:
            raise PlayerInteractionError("lodging service terms are malformed")
        price = self._positive_number(lodging.get("price"), "lodging.price", maximum=EconomyKernel.MAX_PRICE)
        currency_key = self._id(lodging.get("currency_key"), "lodging.currency_key")
        capacity_raw = lodging.get("capacity")
        duration_raw = lodging.get("duration_minutes")
        if isinstance(capacity_raw, bool) or not isinstance(capacity_raw, int) or not 1 <= capacity_raw <= self._MAX_LODGING_RESERVATIONS:
            raise PlayerInteractionError("lodging.capacity is out of range")
        if isinstance(duration_raw, bool) or not isinstance(duration_raw, int) or not 1 <= duration_raw <= self._MAX_LODGING_MINUTES:
            raise PlayerInteractionError("lodging.duration_minutes is out of range")
        credit = self._mapping(lodging.get("credit_owner"), "lodging.credit_owner")
        if set(credit) != {"kind", "id"}:
            raise PlayerInteractionError("lodging.credit_owner is malformed")
        owner_kind = str(credit["kind"] or "").lower()
        owner_id = self._id(credit.get("id"), "lodging.credit_owner.id")
        if owner_kind not in EconomyKernel.OWNER_KINDS:
            raise PlayerInteractionError("lodging.credit_owner.kind is invalid")
        EconomyKernel(self.e)._validate_owner_db(db, campaign_id, owner_kind, owner_id)
        provider_id = state.get("provider_npc_id")
        operator_id = str(row["operator_id"] or "")
        if owner_kind == "character":
            owner = lodging_owner_db(db, campaign_id, row, state)
            is_owner = owner is not None and owner["id"] == actor["id"]
            can_use = is_owner if manage_owned else not is_owner and lodging_sales_open(state)
            if (
                owner is None
                or str(state.get("access") or "").strip().lower() == "private_owner"
                or not can_use
            ):
                raise PlayerInteractionError("lodging service is not available here")
        elif manage_owned:
            raise PlayerInteractionError("lodging service is not available here")
        authorized_credit = (
            owner_kind == "character"
            or (owner_kind == "location" and owner_id == str(row["location_id"]))
            or (
                owner_kind == "npc"
                and owner_id == operator_id
                and provider_id == operator_id
            )
        )
        if not authorized_credit:
            raise PlayerInteractionError(
                "lodging credit owner is not authorized by this service"
            )
        if owner_kind == "npc":
            self._local_living_npc_db(db, campaign_id, actor, owner_id)
        now = self._campaign_time_db(db, campaign_id)
        raw_reservations = lodging.get("reservations", [])
        if not isinstance(raw_reservations, list) or len(raw_reservations) > self._MAX_LODGING_RESERVATIONS:
            raise PlayerInteractionError("lodging reservations are malformed")
        active: list[dict[str, str]] = []
        for raw in raw_reservations:
            if not isinstance(raw, Mapping) or set(raw) != {"actor_id", "ends_at"}:
                raise PlayerInteractionError("lodging reservations are malformed")
            reserved_actor = self._id(raw.get("actor_id"), "lodging reservation actor")
            ends_at = self._world_time(raw.get("ends_at"))
            if ends_at > now:
                active.append({"actor_id": reserved_actor, "ends_at": ends_at.isoformat()})
        if require_capacity and len(active) >= capacity_raw:
            raise PlayerInteractionError("lodging service is fully occupied")
        terms = {
            "price": price,
            "currency_key": currency_key,
            "capacity": capacity_raw,
            "duration_minutes": duration_raw,
            "credit_owner": {"kind": owner_kind, "id": owner_id},
        }
        return row, dict(state), terms, active

    def _validate_parameters(self, parameters: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        payload = self._mapping(parameters, "parameters")
        action = payload.get("action")
        allowed: dict[str, set[str]] = {
            "gift": {"action", "npc_id", "item_id", "qty"},
            "sneak": {"action", "npc_id"},
            "pickpocket": {"action", "npc_id"},
            "report_crime": {"action", "crime_id"},
            "investigate_crime": {"action", "crime_id"}, "claim_bounty": {"action", "crime_id"}, "surrender_crime": {"action", "crime_id"},
            "rent_lodging": {"action", "service_id"},
            "inspect": {"action", "object_id"},
            "open": {"action", "object_id"},
            "close": {"action", "object_id"},
            "push": {"action", "object_id", "direction"},
            "pull": {"action", "object_id", "direction"},
            "carry": {"action", "object_id"},
            "place": {"action", "object_id", "item_id"},
            "activate": {"action", "object_id"},
            "options": {"action"},
        }
        if not isinstance(action, str) or action not in allowed:
            raise PlayerInteractionError("interaction action is not supported")
        if set(payload) - allowed[action]:
            raise PlayerInteractionError("interaction parameters contain unsupported fields")
        if action in {"gift", "sneak", "pickpocket"}:
            payload["npc_id"] = self._id(payload.get("npc_id"), "npc_id")
        if action == "gift":
            payload["item_id"] = self._id(payload.get("item_id"), "item_id")
            payload["qty"] = self._positive_number(
                payload.get("qty"), "qty", maximum=self._MAX_GIFT_QUANTITY
            )
        if action == "rent_lodging":
            payload["service_id"] = self._id(payload.get("service_id"), "service_id")
        if action in {"report_crime", "investigate_crime", "claim_bounty", "surrender_crime"}:
            payload["crime_id"] = self._id(payload.get("crime_id"), "crime_id")
        if action in self._OBJECT_OPERATIONS:
            payload["object_id"] = self._id(payload.get("object_id"), "object_id")
        if action in {"push", "pull"}:
            if payload.get("direction") not in {"north", "south", "east", "west"}:
                raise PlayerInteractionError("object direction is invalid")
        if action == "place":
            payload["item_id"] = self._id(payload.get("item_id"), "item_id")
        return action, payload

    def _public_object_spec_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: Mapping[str, Any],
        object_id: str,
    ) -> tuple[sqlite3.Row, dict[str, Any], dict[str, Any]]:
        """Resolve one explicitly public, reachable scene feature.

        Feature state is the authoritative property store.  Portable quantities
        deliberately stay in the existing location/character inventories, so a
        scene feature never becomes a parallel item ledger.
        """
        row = db.execute(
            """SELECT sf.*,se.x AS actor_x,se.y AS actor_y,se.z AS actor_z
               FROM scene_features sf
               JOIN scenes s ON s.campaign_id=sf.campaign_id AND s.id=sf.scene_id
               JOIN scene_entities se ON se.campaign_id=s.campaign_id
                 AND se.scene_id=s.id AND se.actor_kind='character' AND se.actor_id=?
               WHERE sf.campaign_id=? AND sf.id=? AND s.status='active'
                 AND s.location_id=?
               ORDER BY sf.scene_id LIMIT 1""",
            (str(actor["id"]), campaign_id, object_id, str(actor.get("location") or "")),
        ).fetchone()
        if row is None:
            raise PlayerInteractionError("object is not available for this local interaction")
        state = self.e._loads(row["state_json"] or "{}")
        if not is_publicly_visible(state) or state.get("private") is True or state.get("active") is False:
            raise PlayerInteractionError("object is not available for this local interaction")
        spec = state.get("player_object")
        if not isinstance(spec, Mapping):
            raise PlayerInteractionError("object is not available for this local interaction")
        allowed = {"visibility", "hidden", "private", "active", "operations", "is_open", "activated", "item_id"}
        if set(spec) - allowed:
            raise PlayerInteractionError("object is not available for this local interaction")
        operations = spec.get("operations")
        if (
            not is_publicly_visible(spec)
            or spec.get("private") is True
            or spec.get("active") is False
            or not isinstance(operations, list)
            or not operations
            or len(operations) > len(self._OBJECT_OPERATIONS)
            or len({str(item) for item in operations}) != len(operations)
            or not {str(item) for item in operations} <= self._OBJECT_OPERATIONS
            or not isinstance(spec.get("is_open", False), bool)
            or not isinstance(spec.get("activated", False), bool)
        ):
            raise PlayerInteractionError("object is not available for this local interaction")
        distance = math.dist(
            (float(row["x"]), float(row["y"]), float(row["z"])),
            (float(row["actor_x"]), float(row["actor_y"]), float(row["actor_z"])),
        )
        if not math.isfinite(distance) or distance > self._OBJECT_REACH_METERS:
            raise PlayerInteractionError("object is not available for this local interaction")
        return row, dict(state), dict(spec)

    def _visible_stock_db(self, db, campaign_id, kind, owner, item_id=None):
        """Public definition and source stack. Never transfer a hidden or bound stack."""
        return db.execute(
            f"""SELECT i.item_id,d.name,d.metadata_json FROM inventories i
                JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=? AND i.qty>0
                  AND (? IS NULL OR i.item_id=?)
                  AND {public_visibility_sql("d.metadata_json")}
                  AND {public_visibility_sql("i.metadata_json")}
                  AND json_extract(i.metadata_json,'$.bound') IS NOT 1
                ORDER BY i.item_id""",
            (campaign_id, kind, owner, item_id, item_id),
        )

    def _can_carry_db(self, db, campaign_id, location, spec):
        item_id = spec.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            return False
        row = self._visible_stock_db(db, campaign_id, "location", location, item_id).fetchone()
        if not row or self.e._loads(row["metadata_json"]).get("portable") is not True:
            return False
        balance = EquipmentKernel(self.e).physical_item_balance_db(db, campaign_id, "location", location, item_id)
        return balance["available"] >= 1

    def _public_object_projection(
        self, db, location, row: sqlite3.Row, spec: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Return only authored public affordances, never arbitrary feature state."""
        result: dict[str, Any] = {
            "id": str(row["id"]),
            "kind": str(row["kind"]),
            "operations": sorted(str(item) for item in spec["operations"]),
            "is_open": bool(spec.get("is_open", False)),
            "activated": bool(spec.get("activated", False)),
        }
        if "carry" in spec["operations"]:
            if self._can_carry_db(db, row["campaign_id"], location, spec):
                result["item_id"] = str(spec["item_id"])
            else:
                result["operations"].remove("carry")
        return result

    def validate_references_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Read-only reference/availability validation used by the public resolver."""
        action, payload = self._validate_parameters(parameters)
        actor = self._character_db(db, campaign_id, self._id(actor_id, "actor_id"))
        if action in {"gift", "sneak", "pickpocket"}:
            self._local_living_npc_db(db, campaign_id, actor, payload["npc_id"])
        elif action == "rent_lodging":
            _row, _state, terms, active = self._lodging_spec_db(
                db, campaign_id, actor, payload["service_id"], require_capacity=False
            )
            payload["duration_minutes"] = terms["duration_minutes"]
            payload["occupancy"] = len(active)
            payload["available_beds"] = max(0, terms["capacity"] - len(active))
            payload["price"] = terms["price"]
            payload["currency_key"] = terms["currency_key"]
        elif action in self._OBJECT_OPERATIONS:
            row, _state, spec = self._public_object_spec_db(
                db, campaign_id, actor, payload["object_id"]
            )
            if action not in {str(item) for item in spec["operations"]}:
                raise PlayerInteractionError("object action is not available")
            if action == "carry":
                if not self._can_carry_db(db, campaign_id, actor["location"], spec):
                    raise PlayerInteractionError("object cannot be carried")
                payload["item_id"] = self._id(spec["item_id"], "object item_id")
        if action in {"gift", "place"}:
            held = self._visible_stock_db(
                db, campaign_id, "character", actor["id"], payload["item_id"],
            ).fetchone()
            if held is None:
                raise PlayerInteractionError("item is not available")
        if action == "report_crime":
            self._reportable_crime_db(db, campaign_id, actor, payload["crime_id"])
        if action in {"investigate_crime", "claim_bounty", "surrender_crime"}:
            self._justice_crime_db(db, campaign_id, actor, payload["crime_id"], action)
        return {"action": action, **payload}

    def _reportable_crime_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], crime_id: str) -> dict[str, Any]:
        row = db.execute("SELECT * FROM crimes WHERE campaign_id=? AND id=?", (campaign_id, crime_id)).fetchone()
        if row is None or str(row["jurisdiction"] or "") != str(actor.get("location") or ""):
            raise PlayerInteractionError("crime is not available for a local report")
        witnesses = self.e._loads(row["witnesses_json"] or "[]")
        if not isinstance(witnesses, list) or str(actor["id"]) not in {str(value) for value in witnesses}:
            raise PlayerInteractionError("crime is not available for a local report")
        metadata = self.e._loads(row["metadata_json"] or "{}")
        if not is_publicly_visible(metadata) or metadata.get("private") is True:
            raise PlayerInteractionError("crime report state is malformed")
        return {"id": str(row["id"]), "offense": str(row["offense"]), "status": str(row["status"]), "metadata": dict(metadata)}

    def _justice_crime_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], crime_id: str, action: str) -> dict[str, Any]:
        row = db.execute("SELECT * FROM crimes WHERE campaign_id=? AND id=?", (campaign_id, crime_id)).fetchone()
        if row is None or str(row["jurisdiction"] or "") != str(actor.get("location") or ""):
            raise PlayerInteractionError("crime is not available for local justice")
        metadata = self.e._loads(row["metadata_json"] or "{}")
        witnesses = self.e._loads(row["witnesses_json"] or "[]")
        if not is_publicly_visible(metadata) or metadata.get("private") is True or not isinstance(witnesses, list):
            raise PlayerInteractionError("crime justice state is malformed")
        if action == "investigate_crime" and (str(row["status"]) not in {"reported", "investigated"} or float(row["evidence"]) <= 0):
            raise PlayerInteractionError("crime has no reportable local evidence")
        if action == "claim_bounty":
            investigators = metadata.get("public_investigators", [])
            if str(actor["id"]) not in investigators or str(row["status"]) not in {"investigated", "bounty_claimed"}:
                raise PlayerInteractionError("bounty is not available to this investigator")
        if action == "surrender_crime" and (str(row["offender_kind"]) != "character" or str(row["offender_id"]) != str(actor["id"]) or str(row["status"]) not in {"reported", "investigated"}):
            raise PlayerInteractionError("crime is not available for surrender")
        return {"row": row, "metadata": dict(metadata), "witnesses": witnesses}

    def _funded_bounty_db(self, db, campaign_id, case):
        """Return only an eligible case's offered amount, never the treasury balance."""
        row = case["row"]
        bounty = float(row["bounty"])
        if (row["status"] != "investigated" or case["metadata"].get("bounty_claimed_by")
                or not math.isfinite(bounty) or bounty <= 0
                or EconomyKernel(self.e)._balance_db(
                    db, campaign_id, "location", row["jurisdiction"], "gp") < bounty):
            raise PlayerInteractionError("bounty is unavailable")
        return bounty

    def _gift_response_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        actor_id: str,
    ) -> str:
        row = db.execute(
            """SELECT affection FROM relationships
               WHERE campaign_id=? AND source_id=? AND target_id=?""",
            (campaign_id, npc_id, actor_id),
        ).fetchone()
        affection = int(row["affection"]) if row is not None else 0
        if affection <= self._GUARDED_AFFECTION_MAX:
            return "guarded"
        if affection >= self._RECEPTIVE_AFFECTION_MIN:
            return "receptive"
        return "neutral"

    def _gift_gratitude_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        npc_id: str,
        actor_id: str,
        revision: int,
    ) -> tuple[str, str]:
        """Apply at most one small NPC-to-player affection gain per world day."""

        response = self._gift_response_db(db, campaign_id, npc_id, actor_id)
        if response == "guarded":
            return "accepted_guardedly", "unchanged_guarded"

        now = self._campaign_time_db(db, campaign_id)
        recent = db.execute(
            """SELECT world_time FROM relationship_events
               WHERE campaign_id=? AND source_id=? AND target_id=?
                 AND event_type='player_gift_gratitude'
               ORDER BY id DESC LIMIT 1""",
            (campaign_id, npc_id, actor_id),
        ).fetchone()
        if recent is not None:
            last = self._world_time(recent["world_time"])
            if now - last < self._GIFT_GRATITUDE_COOLDOWN:
                return "accepted", "unchanged_recent"

        row = db.execute(
            """SELECT trust,fear,respect,affection,notes_json FROM relationships
               WHERE campaign_id=? AND source_id=? AND target_id=?""",
            (campaign_id, npc_id, actor_id),
        ).fetchone()
        base = (
            dict(row)
            if row is not None
            else {
                "trust": 0,
                "fear": 0,
                "respect": 0,
                "affection": 0,
                "notes_json": "{}",
            }
        )
        before = int(base["affection"])
        after = self.e._clamp100(before + self._GIFT_AFFECTION_DELTA)
        applied = after - before
        db.execute(
            """INSERT INTO relationships(
                   campaign_id,source_id,target_id,trust,fear,respect,affection,
                   notes_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,source_id,target_id) DO UPDATE SET
                   affection=excluded.affection,updated_at=excluded.updated_at""",
            (
                campaign_id,
                npc_id,
                actor_id,
                int(base["trust"]),
                int(base["fear"]),
                int(base["respect"]),
                after,
                str(base["notes_json"] or "{}"),
                self.e._now(),
            ),
        )
        record_relationship_event(
            self.e,
            db,
            campaign_id,
            npc_id,
            actor_id,
            {"trust": 0, "fear": 0, "respect": 0, "affection": applied},
            "NPC response to an accepted player gift.",
            revision,
            event_type="player_gift_gratitude",
            world_time=now.isoformat(),
        )
        return (
            "appreciated",
            "warmer" if applied else "unchanged_ceiling",
        )

    def _options_db(
        self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], *, expanded=False,
    ) -> dict[str, Any]:
        """Desktop searches can match the full authorized set before limiting the display."""
        location_id = str(actor.get("location") or "")
        npcs = [
            {
                "id": str(row["id"]),
                "name": str(row["name"]),
                "gift_response": self._gift_response_db(
                    db, campaign_id, str(row["id"]), str(actor["id"])
                ),
            }
            for row in db.execute(
                f"""SELECT id,name FROM npcs WHERE campaign_id=? AND location=?
                   AND status='alive' AND hp>0
                   AND {public_visibility_sql("stats_json")}
                   AND {PERSON_STATS_SQL}
                   ORDER BY id LIMIT ?""",
                (campaign_id, location_id, -1 if expanded else 50),
            )
        ]
        services: list[dict[str, Any]] = []
        crimes: list[dict[str, str]] = []
        objects: list[dict[str, Any]] = []
        object_rows = db.execute(
            """SELECT sf.id
               FROM scene_features sf
               JOIN scenes s ON s.campaign_id=sf.campaign_id AND s.id=sf.scene_id
               JOIN scene_entities se ON se.campaign_id=s.campaign_id
                 AND se.scene_id=s.id AND se.actor_kind='character' AND se.actor_id=?
               WHERE sf.campaign_id=? AND s.status='active' AND s.location_id=?
               ORDER BY sf.id""",
            (str(actor["id"]), campaign_id, location_id),
        )
        for row in object_rows:
            try:
                resolved, _state, spec = self._public_object_spec_db(
                    db, campaign_id, actor, str(row["id"])
                )
            except (PlayerInteractionError, TypeError, ValueError):
                continue
            projected = self._public_object_projection(db, location_id, resolved, spec)
            if projected["operations"]:
                objects.append(projected)
            if not expanded and len(objects) >= 64:
                break
        justice_actions = []
        for row in db.execute(
            """SELECT id,offense,status FROM crimes WHERE campaign_id=? AND jurisdiction=?
               ORDER BY updated_at DESC,id DESC LIMIT ?""",
            (campaign_id, location_id, -1 if expanded else 100),
        ):
            try:
                self._reportable_crime_db(db, campaign_id, actor, row["id"])
            except (TypeError, ValueError):
                pass
            else:
                crimes.append(dict(row))
            for action in ("investigate_crime", "claim_bounty", "surrender_crime"):
                try:
                    case = self._justice_crime_db(db, campaign_id, actor, row["id"], action)
                    entry = {"crime_id": row["id"], "offense": row["offense"], "action": action}
                    if action == "claim_bounty":
                        entry["bounty_gp"] = self._funded_bounty_db(db, campaign_id, case)
                except (TypeError, ValueError):
                    continue
                justice_actions.append(entry)
        transferable = []
        equipment = EquipmentKernel(self.e)
        for item in self._visible_stock_db(db, campaign_id, "character", actor["id"]):
            stock = equipment.physical_item_balance_db(db, campaign_id, "character", actor["id"], item["item_id"])
            if stock["available"] > 0:
                transferable.append({"item_id": item["item_id"], "name": item["name"], "available": stock["available"]})
            if not expanded and len(transferable) >= 50:
                break
        for row in db.execute(
            "SELECT * FROM town_services WHERE campaign_id=? AND location_id=? ORDER BY id LIMIT ?",
            (campaign_id, location_id, -1 if expanded else 50),
        ):
            state = self.e._loads(row["state_json"] or "{}")
            if not isinstance(state, Mapping) or not self._public_service(row, state):
                continue
            try:
                _row, _state, terms, active = self._lodging_spec_db(
                    db, campaign_id, actor, str(row["id"]), require_capacity=False
                )
            except (KeyError, PlayerInteractionError, TypeError, ValueError):
                continue
            services.append({
                "id": str(row["id"]), "kind": "lodging", "name": str(row["name"]),
                "price": terms["price"], "currency_key": terms["currency_key"],
                "duration_minutes": terms["duration_minutes"],
                "available_beds": max(0, terms["capacity"] - len(active)),
            })
        return {
            "version": self.VERSION,
            "action": "options",
            "duration_minutes": 0,
            "location_id": location_id,
            "npcs": npcs,
            "services": services,
            "objects": objects,
            "reportable_crimes": crimes,
            "justice_actions": justice_actions,
            "transferable_items": transferable,
        }

    def _report_crime_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
        crime = self._reportable_crime_db(db, campaign_id, actor, str(payload["crime_id"]))
        metadata = dict(crime["metadata"])
        reports = metadata.get("player_reports", [])
        if not isinstance(reports, list) or len(reports) > 100:
            raise PlayerInteractionError("crime report state is malformed")
        reporter = str(actor["id"])
        if reporter in {str(value) for value in reports}:
            return {"version": self.VERSION, "action": "report_crime", "success": True, "outcome": "already_reported", "crime_id": crime["id"], "status": crime["status"], "duration_minutes": self._DURATIONS["report_crime"]}
        reports.append(reporter)
        metadata["player_reports"] = reports
        status = "reported" if crime["status"] == "open" else crime["status"]
        db.execute("UPDATE crimes SET status=?,metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?", (status, self.e._dumps(metadata), self.e._now(), campaign_id, crime["id"]))
        revision = self.e._next_revision(db, campaign_id)
        self.e._insert_event(db, campaign_id, revision, "crime_report", "A local witness reported an available crime.", region=actor.get("location"), actor_id=actor["id"], target_id=crime["id"], payload={"crime_id": crime["id"], "offense": crime["offense"], "report_count": len(reports)})
        return {"version": self.VERSION, "action": "report_crime", "success": True, "outcome": "reported", "crime_id": crime["id"], "offense": crime["offense"], "status": status, "report_count": len(reports), "revision": revision, "duration_minutes": self._DURATIONS["report_crime"]}

    def _justice_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
        action = str(payload["action"]); detail = self._justice_crime_db(db, campaign_id, actor, str(payload["crime_id"]), action); row, metadata = detail["row"], detail["metadata"]
        actor_id, crime_id = str(actor["id"]), str(row["id"])
        if action == "investigate_crime":
            investigators = metadata.get("public_investigators", [])
            if not isinstance(investigators, list) or len(investigators) >= 100: raise PlayerInteractionError("crime justice state is malformed")
            if actor_id not in investigators: investigators.append(actor_id)
            metadata["public_investigators"] = investigators
            metadata["public_suspect_id"] = str(row["offender_id"])
            status, outcome = "investigated", "suspect_identified"
        elif action == "claim_bounty":
            claimed = metadata.get("bounty_claimed_by", [])
            if not isinstance(claimed, list) or claimed: raise PlayerInteractionError("bounty has already been claimed")
            bounty = float(row["bounty"])
            if bounty <= 0: raise PlayerInteractionError("crime has no bounty")
            EconomyKernel(self.e)._transfer_balance_db(db, campaign_id, "location", str(row["jurisdiction"]), "character", actor_id, "gp", bounty)
            metadata["bounty_claimed_by"] = [actor_id]; status, outcome = "bounty_claimed", "bounty_paid"
        else:
            status, outcome = "surrendered", "surrendered"
        db.execute("UPDATE crimes SET status=?,metadata_json=?,updated_at=? WHERE campaign_id=? AND id=?", (status, self.e._dumps(metadata), self.e._now(), campaign_id, crime_id))
        revision = self.e._next_revision(db, campaign_id)
        self.e._insert_event(db, campaign_id, revision, f"crime_{action}", f"Local crime justice action: {action}.", region=actor.get("location"), actor_id=actor_id, target_id=crime_id, payload={"crime_id": crime_id, "outcome": outcome})
        result = {"version": self.VERSION, "action": action, "success": True, "crime_id": crime_id, "status": status, "outcome": outcome, "revision": revision, "duration_minutes": self._DURATIONS[action]}
        if action == "investigate_crime": result["suspect_id"] = str(row["offender_id"])
        if action == "claim_bounty": result["bounty"] = float(row["bounty"])
        return result

    def _quote_db(self, db: sqlite3.Connection, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        canonical = self.validate_references_db(db, campaign_id, actor_id, parameters)
        action = canonical["action"]
        actor = self._character_db(db, campaign_id, actor_id)
        if action == "options":
            return self._options_db(db, campaign_id, actor)
        result: dict[str, Any] = {
            "version": self.VERSION,
            "action": action,
            "duration_minutes": int(canonical["duration_minutes"] if "duration_minutes" in canonical else self._DURATIONS[action]),
        }
        if action in {"gift", "sneak", "pickpocket"}:
            result["npc_id"] = canonical["npc_id"]
        if action == "gift":
            result.update(item_id=canonical["item_id"], qty=canonical["qty"])
        if action == "claim_bounty":
            case = self._justice_crime_db(db, campaign_id, actor, canonical["crime_id"], action)
            result["bounty_gp"] = self._funded_bounty_db(db, campaign_id, case)
        if action == "rent_lodging":
            result.update(
                service_id=canonical["service_id"], occupancy=canonical["occupancy"],
                available_beds=canonical["available_beds"], price=canonical["price"],
                currency_key=canonical["currency_key"],
            )
        if action in self._OBJECT_OPERATIONS:
            row, _state, spec = self._public_object_spec_db(db, campaign_id, actor, canonical["object_id"])
            result["object"] = self._public_object_projection(db, actor["location"], row, spec)
            if action in {"push", "pull"}:
                result["direction"] = canonical["direction"]
            if action == "place":
                result["item_id"] = canonical["item_id"]
        return result

    def _object_interaction_db(
        self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        action = str(payload["action"])
        row, state, spec = self._public_object_spec_db(db, campaign_id, actor, str(payload["object_id"]))
        if action not in {str(item) for item in spec["operations"]}:
            raise PlayerInteractionError("object action is not available")
        object_id = str(row["id"])
        if action == "inspect":
            return {
                "version": self.VERSION, "action": action, "success": True,
                "object": self._public_object_projection(db, actor["location"], row, spec),
                "duration_minutes": self._DURATIONS[action],
            }
        x, y = float(row["x"]), float(row["y"])
        outcome = action
        if action == "open":
            outcome = "already_open" if spec.get("is_open") else "opened"
            spec["is_open"] = True
        elif action == "close":
            outcome = "already_closed" if not spec.get("is_open") else "closed"
            spec["is_open"] = False
        elif action == "activate":
            outcome = "already_activated" if spec.get("activated") else "activated"
            spec["activated"] = True
        elif action in {"push", "pull"}:
            delta = {"north": (0.0, 1.0), "south": (0.0, -1.0), "east": (1.0, 0.0), "west": (-1.0, 0.0)}[str(payload["direction"])]
            if action == "pull":
                delta = (-delta[0], -delta[1])
            x, y = x + delta[0], y + delta[1]
            outcome = "moved"
        elif action == "carry":
            item_id = str(payload["item_id"])
            EconomyKernel(self.e)._adjust_inventory_db(db, campaign_id, "location", str(actor["location"]), item_id, -1.0)
            EconomyKernel(self.e)._adjust_inventory_db(db, campaign_id, "character", str(actor["id"]), item_id, 1.0)
            outcome = "carried"
        elif action == "place":
            item_id = str(payload["item_id"])
            EconomyKernel(self.e)._adjust_inventory_db(db, campaign_id, "character", str(actor["id"]), item_id, -1.0)
            EconomyKernel(self.e)._adjust_inventory_db(db, campaign_id, "location", str(actor["location"]), item_id, 1.0)
            outcome = "placed"
        else:
            raise AssertionError("unknown object interaction")
        state["player_object"] = spec
        db.execute(
            """UPDATE scene_features SET x=?,y=?,state_json=?,updated_at=?
               WHERE campaign_id=? AND scene_id=? AND id=?""",
            (x, y, self.e._dumps(state), self.e._now(), campaign_id, row["scene_id"], object_id),
        )
        revision = self.e._next_revision(db, campaign_id)
        self.e._insert_event(
            db, campaign_id, revision, "scene_object_interaction",
            f"Player {action}ed a reachable scene object.",
            region=actor.get("location"), actor_id=actor["id"], target_id=object_id,
            payload={"object_id": object_id, "action": action, "outcome": outcome},
        )
        updated = db.execute(
            "SELECT * FROM scene_features WHERE campaign_id=? AND scene_id=? AND id=?",
            (campaign_id, row["scene_id"], object_id),
        ).fetchone()
        return {
            "version": self.VERSION, "action": action, "success": True,
            "outcome": outcome, "object": self._public_object_projection(db, actor["location"], updated, spec),
            "revision": revision, "duration_minutes": self._DURATIONS[action],
        }

    def quote(self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
        """Return only currently-authorized local choices and server time cost."""
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        with self.e._db() as db:
            self._public_actor_ready_db(db, campaign_id, actor_id)
            return self._quote_db(db, campaign_id, actor_id, parameters)

    @staticmethod
    def _npc_awareness_modifier(npc: Mapping[str, Any]) -> int:
        stats = npc.get("stats") if isinstance(npc.get("stats"), Mapping) else {}
        for key in ("perception_mod", "wis_mod", "wisdom_mod"):
            value = stats.get(key)
            if isinstance(value, bool):
                continue
            try:
                numeric = int(value)
            except (TypeError, ValueError):
                continue
            return max(-10, min(30, numeric))
        return 0

    def _opposed_stealth_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, npc: Mapping[str, Any], namespace: str, *, skill: str
    ) -> tuple[dict[str, Any], bool]:
        # _check_modifier is the canonical character skill/proficiency calculator.
        modifier, _basis = _check_modifier(self.e, campaign_id, actor_id, ability="dex", skill=skill)
        actor_roll = self.e._resolve_check_db(db, campaign_id, modifier, 10, "normal", namespace=f"{namespace}:stealth")
        observer_roll = self.e._resolve_check_db(
            db,
            campaign_id,
            self._npc_awareness_modifier(npc),
            10,
            "normal",
            namespace=f"{namespace}:observer",
        )
        detected = int(observer_roll["total"]) >= int(actor_roll["total"])
        return actor_roll, detected

    def _pickpocket_asset_db(
        self, db: sqlite3.Connection, campaign_id: str, npc_id: str
    ) -> tuple[str, str, str, float] | None:
        items = db.execute(
            """SELECT i.item_id,i.qty,i.metadata_json,d.name,
                      d.metadata_json AS definition_metadata
               FROM inventories i JOIN item_defs d ON d.campaign_id=i.campaign_id AND d.id=i.item_id
               WHERE i.campaign_id=? AND i.owner_kind='npc'
               AND owner_id=? AND qty>0 ORDER BY item_id LIMIT 100""",
            (campaign_id, npc_id),
        ).fetchall()
        equipment = EquipmentKernel(self.e)
        for item in items:
            definition = self.e._loads(item["definition_metadata"] or "{}")
            inventory = self.e._loads(item["metadata_json"] or "{}")
            if not is_publicly_visible(definition) or definition.get("portable") is not True:
                continue
            if not is_publicly_visible(inventory) or inventory.get("bound") is True:
                continue
            physical = equipment.physical_item_balance_db(db, campaign_id, "npc", npc_id, str(item["item_id"]))
            if float(physical["available"]) + 1e-9 < self._ITEM_TRANSFER_LIMIT:
                continue
            return (
                "item",
                str(item["item_id"]),
                str(item["name"]),
                self._ITEM_TRANSFER_LIMIT,
            )
        currency = db.execute(
            """SELECT currency_key,amount FROM owner_balances WHERE campaign_id=? AND owner_kind='npc'
               AND owner_id=? AND amount>0 ORDER BY currency_key LIMIT 1""",
            (campaign_id, npc_id),
        ).fetchone()
        if currency is not None:
            key = str(currency["currency_key"])
            return (
                "currency",
                key,
                key,
                min(self._CURRENCY_TRANSFER_LIMIT, float(currency["amount"])),
            )
        return None

    def _record_detected_theft_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor: Mapping[str, Any],
        npc: Mapping[str, Any],
        revision: int,
    ) -> str:
        crime_id = f"pickpocket:{actor['id']}:{revision}"
        db.execute(
            """INSERT INTO crimes(campaign_id,id,offender_kind,offender_id,jurisdiction,offense,severity,evidence,witnesses_json,bounty,status,metadata_json,world_time,updated_at)
               VALUES(?,?,?,?,?,'theft',1,1,?,0,'open','{}',?,?)""",
            (
                campaign_id,
                crime_id,
                "character",
                actor["id"],
                str(actor.get("location") or ""),
                self.e._dumps([str(npc["id"])]),
                self._campaign_time_db(db, campaign_id).isoformat(),
                self.e._now(),
            ),
        )
        return crime_id

    def _gift_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
        npc = self._local_living_npc_db(db, campaign_id, actor, str(payload["npc_id"]))
        economy = EconomyKernel(self.e)
        qty = float(payload["qty"])
        try:
            economy._adjust_inventory_db(db, campaign_id, "character", str(actor["id"]), str(payload["item_id"]), -qty)
            economy._adjust_inventory_db(db, campaign_id, "npc", str(npc["id"]), str(payload["item_id"]), qty)
        except (KeyError, TypeError, ValueError) as exc:
            # Preserve the Economy/Equipment transaction guard but do not expose
            # its implementation detail (for example, equipped-unit accounting).
            raise PlayerInteractionError("gift transfer is not feasible") from exc
        self.e._canonize_materialized_npc_db(db, campaign_id, str(npc["id"]), "accepted player gift")
        revision = self.e._next_revision(db, campaign_id)
        outcome, relationship_effect = self._gift_gratitude_db(
            db,
            campaign_id,
            str(npc["id"]),
            str(actor["id"]),
            revision,
        )
        self.e._insert_event(
            db, campaign_id, revision, "gift", "Player transferred an item to a local NPC.",
            region=actor.get("location"), actor_id=actor["id"], target_id=npc["id"],
            payload={
                "item_id": payload["item_id"],
                "qty": qty,
                "outcome": outcome,
                "relationship_effect": relationship_effect,
            },
        )
        return {"version": self.VERSION, "action": "gift", "success": True, "revision": revision,
                "npc_id": npc["id"], "item_id": payload["item_id"], "qty": qty,
                "outcome": outcome, "relationship_effect": relationship_effect,
                "duration_minutes": self._DURATIONS["gift"]}

    def _sneak_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
        npc = self._local_living_npc_db(db, campaign_id, actor, str(payload["npc_id"]))
        check, detected = self._opposed_stealth_db(
            db, campaign_id, str(actor["id"]), npc, "sneak", skill="stealth"
        )
        revision = self.e._next_revision(db, campaign_id)
        self.e._insert_event(
            db, campaign_id, revision, "sneak", "Player made a local stealth attempt.",
            region=actor.get("location"), actor_id=actor["id"], target_id=npc["id"],
            payload={"detected": detected, "check": check},
        )
        return {"version": self.VERSION, "action": "sneak", "success": not detected,
                "detected": detected, "check": check, "revision": revision, "npc_id": npc["id"],
                "duration_minutes": self._DURATIONS["sneak"]}

    def _pickpocket_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
        npc = self._local_living_npc_db(db, campaign_id, actor, str(payload["npc_id"]))
        asset = self._pickpocket_asset_db(db, campaign_id, str(npc["id"]))
        check, detected = self._opposed_stealth_db(
            db, campaign_id, str(actor["id"]), npc, "pickpocket", skill="sleight_of_hand"
        )
        revision = self.e._next_revision(db, campaign_id)
        if detected:
            crime_id = self._record_detected_theft_db(db, campaign_id, actor, npc, revision)
            self.e._insert_event(
                db, campaign_id, revision, "pickpocket_detected", "A local NPC detected a theft attempt.",
                region=actor.get("location"), actor_id=actor["id"], target_id=npc["id"],
                payload={"detected": True, "crime_id": crime_id, "check": check},
            )
            return {"version": self.VERSION, "action": "pickpocket", "success": False,
                    "detected": True, "check": check, "crime_id": crime_id, "revision": revision,
                    "npc_id": npc["id"], "duration_minutes": self._DURATIONS["pickpocket"]}
        if asset is None:
            self.e._insert_event(
                db,
                campaign_id,
                revision,
                "pickpocket_failed",
                "Player completed an unsuccessful local theft attempt.",
                region=actor.get("location"),
                actor_id=actor["id"],
                target_id=npc["id"],
                payload={"detected": False, "check": check},
            )
            return {
                "version": self.VERSION,
                "action": "pickpocket",
                "success": False,
                "detected": False,
                "reason": "unsuccessful",
                "check": check,
                "revision": revision,
                "npc_id": npc["id"],
                "duration_minutes": self._DURATIONS["pickpocket"],
            }
        kind, key, name, amount = asset
        economy = EconomyKernel(self.e)
        if kind == "item":
            economy._adjust_inventory_db(db, campaign_id, "npc", str(npc["id"]), key, -amount)
            economy._adjust_inventory_db(db, campaign_id, "character", str(actor["id"]), key, amount)
            from .property_lifecycle import hold_db
            hold_db(self.e, db, campaign_id, actor["id"], npc["id"], key, "stolen", amount)
        else:
            economy._transfer_balance_db(db, campaign_id, "npc", str(npc["id"]), "character", str(actor["id"]), key, amount)
        self.e._canonize_materialized_npc_db(db, campaign_id, str(npc["id"]), "player pickpocket interaction")
        transferred_asset = {
            "kind": kind,
            "amount": amount,
            "name": name,
            ("item_id" if kind == "item" else "currency_key"): key,
        }
        self.e._insert_event(
            db, campaign_id, revision, "pickpocket", "Player completed a local theft.",
            region=actor.get("location"), actor_id=actor["id"], target_id=npc["id"],
            payload={"asset": transferred_asset, "check": check},
        )
        return {"version": self.VERSION, "action": "pickpocket", "success": True,
                "detected": False, "check": check, "revision": revision, "npc_id": npc["id"],
                "asset_kind": kind, "amount": amount, "asset": transferred_asset,
                "duration_minutes": self._DURATIONS["pickpocket"]}

    def _rent_lodging_db(self, db: sqlite3.Connection, campaign_id: str, actor: Mapping[str, Any], payload: Mapping[str, Any]) -> dict[str, Any]:
        row, state, terms, active = self._lodging_spec_db(
            db, campaign_id, actor, str(payload["service_id"]), require_capacity=True
        )
        now = self._campaign_time_db(db, campaign_id)
        ends_at = now + timedelta(minutes=int(terms["duration_minutes"]))
        active.append({"actor_id": str(actor["id"]), "ends_at": ends_at.isoformat()})
        lodging = dict(state["lodging"])
        lodging["reservations"] = active
        state["lodging"] = lodging
        economy = EconomyKernel(self.e)
        credit = terms["credit_owner"]
        economy._transfer_balance_db(
            db, campaign_id, "character", str(actor["id"]), credit["kind"], credit["id"],
            terms["currency_key"], float(terms["price"]),
        )
        db.execute(
            "UPDATE town_services SET state_json=?,updated_at=? WHERE campaign_id=? AND id=?",
            (self.e._dumps(state), self.e._now(), campaign_id, row["id"]),
        )
        revision = self.e._next_revision(db, campaign_id)
        self.e._insert_event(
            db, campaign_id, revision, "lodging_rental", "Player rented an authored local lodging service.",
            region=actor.get("location"), actor_id=actor["id"],
            payload={"service_id": row["id"], "price": terms["price"], "currency_key": terms["currency_key"],
                     "duration_minutes": terms["duration_minutes"], "ends_at": ends_at.isoformat()},
        )
        result = {"version": self.VERSION, "action": "rent_lodging", "success": True,
                  "revision": revision, "service_id": row["id"], "price": terms["price"],
                  "currency_key": terms["currency_key"], "duration_minutes": terms["duration_minutes"],
                  "ends_at": ends_at.isoformat(), "occupancy": len(active)}
        if credit["kind"] == "character":
            economy._record_tx_db(
                db, campaign_id, revision, kind=PLAYER_LODGING_PAYMENT, world_time=now.isoformat(),
                actor_kind="character", actor_id=str(actor["id"]), buyer_kind="character", buyer_id=str(actor["id"]),
                seller_kind="character", seller_id=credit["id"], qty=1,
                unit_price=float(terms["price"]), total=float(terms["price"]),
                currency_key=terms["currency_key"], result=result, metadata={"service_id": row["id"]},
            )
        return result

    def dispatch(self, campaign_id: str, *, actor_kind: str, actor_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Execute one interaction in a single write transaction.

        The caller must already have validated public principal/save authority;
        this method nevertheless requires a controlled character and repeats all
        mutable world-state checks while holding the transaction lock.
        """
        if actor_kind != "character":
            raise PlayerInteractionError("controlled character required")
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        action, canonical = self._validate_parameters(payload)
        if action == "options":
            return self.quote(campaign_id, actor_id, canonical)
        with self.e._write_db() as db:
            actor = self._character_db(db, campaign_id, actor_id)
            self._public_actor_ready_db(db, campaign_id, actor_id)
            # Recheck the same availability rules that the read-only quote used.
            canonical = self.validate_references_db(db, campaign_id, actor_id, canonical)
            if action == "gift":
                return self._gift_db(db, campaign_id, actor, canonical)
            if action == "sneak":
                return self._sneak_db(db, campaign_id, actor, canonical)
            if action == "pickpocket":
                return self._pickpocket_db(db, campaign_id, actor, canonical)
            if action == "rent_lodging":
                return self._rent_lodging_db(db, campaign_id, actor, canonical)
            if action == "report_crime":
                return self._report_crime_db(db, campaign_id, actor, canonical)
            if action in {"investigate_crime", "claim_bounty", "surrender_crime"}:
                return self._justice_db(db, campaign_id, actor, canonical)
            if action in self._OBJECT_OPERATIONS:
                return self._object_interaction_db(db, campaign_id, actor, canonical)
        raise AssertionError("unreachable interaction action")
