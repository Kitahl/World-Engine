"""Public, actor-bound crafting over the canonical recipe and inventory ledgers.

This is intentionally a thin player adapter: recipes remain authored records,
and :class:`EconomyKernel` remains the sole inventory transformation authority.
Stations, tools, and qualifications are resolved from the engine's canonical
location, service, equipment, Rules, and institution-training records; this
adapter never accepts caller-authored substitutes for those prerequisites.
"""
from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping
from typing import Any

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible

PLAYER_CRAFTING_VERSION = "WE-PLAYER-CRAFTING-1.0"
MAX_PUBLIC_RECIPES = 100
_EPSILON = 1e-9
_RECIPE_KNOWLEDGE_TAG = "recipe_knowledge"
_RECIPE_TAG_PREFIX = "recipe:"


class PlayerCraftingError(ValueError):
    """Stable player-crafting rejection without private authoring details."""


def _finite_positive(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise PlayerCraftingError(f"{field} must be positive and finite")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PlayerCraftingError(f"{field} must be positive and finite") from exc
    if not math.isfinite(number) or number <= 0:
        raise PlayerCraftingError(f"{field} must be positive and finite")
    return number


class PlayerCraftingKernel:
    """Safe public discovery and exactly-one-batch recipe execution."""

    def __init__(self, engine: Any) -> None:
        self.e = engine
        self.economy = EconomyKernel(engine)

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(str(value or ""))
        except (TypeError, ValueError) as exc:
            raise PlayerCraftingError(f"{field} must be a canonical identifier") from exc

    def _actor_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> sqlite3.Row:
        actor_id = self._id(actor_id, "actor_id")
        row = db.execute(
            "SELECT id,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if row is None or str(row["status"] or "") != "alive" or int(row["hp"] or 0) <= 0:
            raise PlayerCraftingError("crafting is unavailable")
        location_id = str(row["location"] or "")
        if not location_id or db.execute(
            "SELECT 1 FROM locations WHERE campaign_id=? AND id=?", (campaign_id, location_id)
        ).fetchone() is None:
            raise PlayerCraftingError("crafting is unavailable")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PLAYER_CRAFTING_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")
        return row

    def _require_not_in_combat_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> None:
        from .action_references import _active_actor_combat_ids_db

        if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
            raise PlayerCraftingError("crafting is unavailable")

    def _station_available_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        location_id: str,
        station_tag: str,
    ) -> bool:
        """Resolve one authored station tag without inventing a station model."""

        location = db.execute(
            "SELECT tags_json,state_json FROM locations WHERE campaign_id=? AND id=?",
            (campaign_id, location_id),
        ).fetchone()
        if location is None:
            return False
        try:
            tags = self.e._loads(location["tags_json"] or "[]")
        except (TypeError, ValueError):
            tags = None
        try:
            actor_can_use_location = self.e._actor_can_enter_location_db(
                db, campaign_id, "character", actor_id, location_id
            )
        except (KeyError, TypeError, ValueError):
            actor_can_use_location = False
        if (
            actor_can_use_location
            and isinstance(tags, list)
            and station_tag in {str(tag) for tag in tags}
        ):
            return True

        rows = db.execute(
            """SELECT location_id,state_json FROM town_services
               WHERE campaign_id=? AND kind=? ORDER BY id""",
            (campaign_id, station_tag),
        ).fetchall()
        for row in rows:
            try:
                state = self.e._loads(row["state_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(state, Mapping):
                continue
            if (
                not is_publicly_visible(state)
                or state.get("active") is False
                or state.get("private") is True
            ):
                continue
            building = state.get("building")
            building = building if isinstance(building, Mapping) else None
            construction = state.get("construction")
            construction = construction if isinstance(construction, Mapping) else None
            # Registered services and project-completed services use different
            # existing receipt containers, but point to the same location system.
            interior_ids = {
                str(binding["interior_location_id"])
                for binding in (building, construction)
                if binding is not None and binding.get("interior_location_id")
            }
            if len(interior_ids) > 1:
                continue
            interior_id = next(iter(interior_ids), "")
            service_location = str(row["location_id"] or "")
            # A materialized building's station is inside it, not usable from
            # its parent location. Aggregate services remain at location_id.
            required_location = interior_id or service_location
            if required_location != location_id or not actor_can_use_location:
                continue

            accessible = True
            for authority in (state, building):
                if authority is None:
                    continue
                access = str(authority.get("access") or "public").strip().lower()
                if access in {"public", "visible"}:
                    continue
                if access in {"private", "private_owner"} and (
                    str(authority.get("owner_kind") or "").strip().lower() == "character"
                    and str(authority.get("owner_id") or "") == actor_id
                ):
                    continue
                accessible = False
                break
            if accessible:
                return True
        return False

    def _tool_available_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        item_id: str,
    ) -> bool:
        """Require one real, actor-owned, functional equipment unit."""

        from .equipment import EquipmentKernel
        from .equipment_maintenance import EquipmentMaintenanceKernel

        profile = db.execute(
            """SELECT charge_capacity,durability_max
               FROM equipment_item_profiles
               WHERE campaign_id=? AND item_id=? AND enabled=1""",
            (campaign_id, item_id),
        ).fetchone()
        if profile is None:
            return False
        equipment = EquipmentKernel(self.e)
        try:
            balance = equipment.physical_item_balance_db(
                db, campaign_id, "character", actor_id, item_id
            )
        except (KeyError, TypeError, ValueError):
            return False
        if float(balance["quantity"]) < 1.0 - _EPSILON:
            return False
        units = db.execute(
            """SELECT unit_id,charges_remaining,durability_remaining,state_json
               FROM equipment_units
               WHERE campaign_id=? AND owner_kind='character' AND owner_id=?
                 AND item_id=? ORDER BY unit_id""",
            (campaign_id, actor_id, item_id),
        ).fetchall()
        maintenance = EquipmentMaintenanceKernel(self.e)
        for unit in units:
            try:
                state = self.e._loads(unit["state_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(state, Mapping):
                continue
            if maintenance.unit_locked_db(db, campaign_id, str(unit["unit_id"])):
                continue
            charges = unit["charges_remaining"]
            durability = unit["durability_remaining"]
            try:
                charge_empty = charges is not None and int(charges) <= 0
                durability_empty = durability is not None and int(durability) <= 0
            except (TypeError, ValueError, OverflowError):
                continue
            if profile["charge_capacity"] is not None and (
                charges is None or charge_empty
            ):
                continue
            if profile["durability_max"] is not None and (
                durability is None or durability_empty
            ):
                continue
            if charge_empty or durability_empty:
                continue
            return True
        return False

    def _qualification_available_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        qualification_id: str,
    ) -> bool:
        """Resolve authored qualification ownership, never a fabricated roll."""

        if db.execute(
            "SELECT 1 FROM rule_objects WHERE campaign_id=? AND id=?",
            (campaign_id, qualification_id),
        ).fetchone():
            return db.execute(
                """SELECT 1 FROM rule_actor_objects
                   WHERE campaign_id=? AND actor_kind='character'
                     AND actor_id=? AND object_id=?""",
                (campaign_id, actor_id, qualification_id),
            ).fetchone() is not None
        profile = db.execute(
            """SELECT skill_proficiencies_json FROM rule_actor_profiles
               WHERE campaign_id=? AND actor_kind='character' AND actor_id=?""",
            (campaign_id, actor_id),
        ).fetchone()
        if profile is None:
            return False
        try:
            proficiencies = self.e._loads(profile["skill_proficiencies_json"] or "[]")
        except (TypeError, ValueError):
            return False
        return isinstance(proficiencies, list) and qualification_id in {
            str(value) for value in proficiencies
        }

    def _recipe_knowledge_object_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        recipe_id: str,
        *,
        recipe_metadata: Mapping[str, Any] | None = None,
    ) -> sqlite3.Row | None:
        """Resolve an optional, deliberately authored per-recipe Rules gate.

        The Rules ledger remains the sole progression store.  A recipe opts in
        through its own metadata, so deleting or retagging the referenced
        object can never silently turn a gated recipe into a legacy ungated
        one.  The object must independently carry both the generic knowledge
        tag and this exact recipe tag.
        """

        metadata = recipe_metadata
        if metadata is None:
            recipe = db.execute(
                "SELECT metadata_json FROM recipes WHERE campaign_id=? AND id=?",
                (campaign_id, recipe_id),
            ).fetchone()
            if recipe is None:
                raise PlayerCraftingError("recipe is unavailable")
            try:
                decoded = self.e._loads(recipe["metadata_json"] or "{}")
            except (TypeError, ValueError) as exc:
                raise PlayerCraftingError("recipe is unavailable") from exc
            if not isinstance(decoded, Mapping):
                raise PlayerCraftingError("recipe is unavailable")
            metadata = decoded
        raw_object_id = metadata.get("knowledge_rule_object_id")
        if raw_object_id is None:
            return None
        object_id = self._id(raw_object_id, "recipe knowledge")
        row = db.execute(
            """SELECT id,source_ref,tags_json FROM rule_objects
               WHERE campaign_id=? AND id=? AND object_kind='other'""",
            (campaign_id, object_id),
        ).fetchone()
        if row is None:
            raise PlayerCraftingError("recipe is unavailable")
        try:
            tags = self.e._loads(row["tags_json"] or "[]")
        except (TypeError, ValueError) as exc:
            raise PlayerCraftingError("recipe is unavailable") from exc
        if not isinstance(tags, list) or not {
            _RECIPE_KNOWLEDGE_TAG,
            _RECIPE_TAG_PREFIX + recipe_id,
        } <= {tag for tag in tags if isinstance(tag, str)}:
            raise PlayerCraftingError("recipe is unavailable")
        return row

    @staticmethod
    def _actor_owns_object_db(
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        object_id: str,
    ) -> bool:
        return db.execute(
            """SELECT 1 FROM rule_actor_objects
               WHERE campaign_id=? AND actor_kind='character'
                 AND actor_id=? AND object_id=?""",
            (campaign_id, actor_id, object_id),
        ).fetchone() is not None

    def _available_input_quantity_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        item_id: str,
    ) -> float:
        """Exclude equipment-bound and maintenance-reserved units from inputs."""

        from .equipment import EquipmentKernel

        try:
            balance = EquipmentKernel(self.e).physical_item_balance_db(
                db, campaign_id, "character", actor_id, item_id
            )
        except (KeyError, TypeError, ValueError):
            return 0.0
        return float(balance["available"])

    def _public_recipe_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        recipe_id: str,
        *,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        """Validate and project one deliberately public authored recipe."""
        recipe_id = self._id(recipe_id, "recipe_id")
        recipe = db.execute(
            "SELECT id,inputs_json,output_item_id,output_qty,skill,hours,station_tag,metadata_json "
            "FROM recipes WHERE campaign_id=? AND id=?",
            (campaign_id, recipe_id),
        ).fetchone()
        if recipe is None:
            raise PlayerCraftingError("recipe is unavailable")
        try:
            metadata = self.e._loads(recipe["metadata_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise PlayerCraftingError("recipe is unavailable") from exc
        # Exact opt-in prevents accidental exposure of generic producer recipes.
        if not isinstance(metadata, Mapping) or metadata.get("player_craftable") is not True:
            raise PlayerCraftingError("recipe is unavailable")
        station_tag = (
            self._id(recipe["station_tag"], "recipe station")
            if recipe["station_tag"] is not None
            else None
        )
        qualification_id = (
            self._id(recipe["skill"], "recipe qualification")
            if recipe["skill"] is not None
            else None
        )
        raw_tool_id = metadata.get("required_tool_item_id")
        tool_item_id = (
            self._id(raw_tool_id, "required_tool_item_id")
            if raw_tool_id is not None
            else None
        )
        try:
            raw_inputs = self.e._loads(recipe["inputs_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise PlayerCraftingError("recipe is unavailable") from exc
        if not isinstance(raw_inputs, Mapping) or not raw_inputs or len(raw_inputs) > 32:
            raise PlayerCraftingError("recipe is unavailable")
        inputs: list[dict[str, Any]] = []
        for raw_item_id, raw_qty in sorted(raw_inputs.items(), key=lambda item: str(item[0])):
            item_id = self._id(raw_item_id, "recipe input")
            qty = _finite_positive(raw_qty, "recipe input quantity")
            item = db.execute(
                "SELECT name FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, item_id)
            ).fetchone()
            if item is None:
                raise PlayerCraftingError("recipe is unavailable")
            inputs.append({"item_id": item_id, "name": str(item["name"]), "quantity": qty})
        if tool_item_id is not None and any(
            item["item_id"] == tool_item_id for item in inputs
        ):
            # A prerequisite tool is durable equipment, never a recipe input.
            raise PlayerCraftingError("recipe is unavailable")
        output_item_id = self._id(recipe["output_item_id"], "recipe output")
        output_qty = _finite_positive(recipe["output_qty"], "recipe output quantity")
        output = db.execute(
            "SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, output_item_id),
        ).fetchone()
        if output is None:
            raise PlayerCraftingError("recipe is unavailable")
        hours = _finite_positive(recipe["hours"], "recipe hours")
        duration_minutes = math.ceil(hours * 60.0)
        if not 1 <= duration_minutes <= 1440:
            raise PlayerCraftingError("recipe is unavailable")
        knowledge_object = self._recipe_knowledge_object_db(
            db, campaign_id, recipe_id, recipe_metadata=metadata
        )
        availability = True
        reason: str | None = None
        knowledge_learned = knowledge_object is None
        if actor_id is not None:
            actor = db.execute(
                "SELECT location FROM characters WHERE campaign_id=? AND id=?",
                (campaign_id, actor_id),
            ).fetchone()
            location_id = str(actor["location"] or "") if actor is not None else ""
            if knowledge_object is not None:
                knowledge_learned = self._actor_owns_object_db(
                    db, campaign_id, actor_id, str(knowledge_object["id"])
                )
            if not knowledge_learned:
                availability, reason = False, "missing_recipe_knowledge"
            elif station_tag is not None and not self._station_available_db(
                db, campaign_id, actor_id, location_id, station_tag
            ):
                availability, reason = False, "missing_station"
            elif tool_item_id is not None and not self._tool_available_db(
                db, campaign_id, actor_id, tool_item_id
            ):
                availability, reason = False, "missing_tool"
            elif qualification_id is not None and not self._qualification_available_db(
                db, campaign_id, actor_id, qualification_id
            ):
                availability, reason = False, "missing_qualification"
            else:
                for item in inputs:
                    owned = self._available_input_quantity_db(
                        db, campaign_id, actor_id, item["item_id"]
                    )
                    if owned + _EPSILON < item["quantity"]:
                        availability, reason = False, "insufficient_inputs"
                        break
        result = {
            "recipe_id": recipe_id,
            "inputs": inputs,
            "output": {
                "item_id": output_item_id,
                "name": str(output["name"]),
                "quantity": output_qty,
            },
            "duration_minutes": duration_minutes,
            "available": availability,
            "reason": reason,
        }
        if "craft_grades" in metadata:
            grades = metadata["craft_grades"]
            required = {"fail_percent", "fine_percent", "scrap_item_id", "fine_item_id"}
            if not isinstance(grades, dict) or set(grades) != required:
                raise PlayerCraftingError("recipe is unavailable")
            chances = [grades[k] for k in ("fail_percent", "fine_percent")]
            if any(type(n) is not int or n <= 0 for n in chances) or sum(chances) >= 100:
                raise PlayerCraftingError("recipe is unavailable")
            variants = {}
            used = {output_item_id, tool_item_id, *(v["item_id"] for v in inputs)}
            for grade in ("scrap", "fine"):
                item_id = self._id(grades[grade + "_item_id"], "grade output")
                item = db.execute("SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
                                  (campaign_id, item_id)).fetchone()
                if not item or item_id in used:
                    raise PlayerCraftingError("recipe is unavailable")
                used.add(item_id)
                variants[grade] = {"item_id": item_id, "name": str(item["name"]), "quantity": output_qty}
            result["grades"] = dict(variants, fail_percent=chances[0], fine_percent=chances[1])
        if knowledge_object is not None:
            result["knowledge_required"] = True
            result["knowledge_learned"] = knowledge_learned
        return result

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        with self.e._db() as db:
            actor = self._actor_db(db, campaign_id, actor_id)
            # Filter only the deliberate public candidate set *before* applying
            # the bound.  A large prefix of private/unsupported recipes must
            # neither starve a public recipe nor affect the public truncation
            # signal. ``json_valid`` protects this discovery path from a bad
            # legacy metadata blob.
            rows = db.execute(
                """SELECT id FROM recipes
                   WHERE campaign_id=?
                     AND json_valid(metadata_json)
                     AND json_type(metadata_json, '$.player_craftable')='true'
                   ORDER BY id""",
                (campaign_id,),
            )
            recipes: list[dict[str, Any]] = []
            for row in rows:
                try:
                    recipes.append(self._public_recipe_db(db, campaign_id, str(row["id"]), actor_id=actor_id))
                except (KeyError, PlayerCraftingError, ValueError, TypeError):
                    # Invalid, hidden, or unsupported authored recipes are not
                    # a public debugging surface.
                    continue
                if len(recipes) > MAX_PUBLIC_RECIPES:
                    break
            recipes_truncated = len(recipes) > MAX_PUBLIC_RECIPES
            return {
                "version": PLAYER_CRAFTING_VERSION,
                "action": "options",
                "location_id": str(actor["location"]),
                "recipes": recipes[:MAX_PUBLIC_RECIPES],
                "recipes_truncated": recipes_truncated,
            }

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        action = str(parameters.get("action") or "")
        actor = self._actor_db(db, campaign_id, actor_id)
        if action == "options":
            return {"action": action, "actor_id": str(actor["id"])}
        if action != "craft":
            raise PlayerCraftingError("crafting action is unavailable")
        self._require_not_in_combat_db(db, campaign_id, actor_id)
        recipe = self._public_recipe_db(
            db, campaign_id, str(parameters.get("recipe_id") or ""), actor_id=actor_id
        )
        if not recipe["available"]:
            raise PlayerCraftingError("recipe is unavailable")
        return {"action": action, "actor_id": str(actor["id"]), "recipe": recipe}

    def quote_duration(
        self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> int:
        if str(parameters.get("action") or "") == "options":
            return 0
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        with self.e._db() as db:
            self._actor_db(db, campaign_id, actor_id)
            recipe = self._public_recipe_db(
                db, campaign_id, str(parameters.get("recipe_id") or ""), actor_id=actor_id
            )
        return int(recipe["duration_minutes"])

    def dispatch(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise PlayerCraftingError("crafting requires a controlled character")
        parameters = dict(payload)
        action = str(parameters.pop("action", ""))
        execution_key = parameters.pop("_server_execution_key", None)
        if action == "options":
            if parameters:
                raise PlayerCraftingError("crafting parameters are not exact")
            return self.options_for_actor(campaign_id, actor_id)
        if action != "craft" or set(parameters) != {"recipe_id"}:
            raise PlayerCraftingError("crafting parameters are not exact")
        if not isinstance(execution_key, str) or not execution_key:
            raise PlayerCraftingError("crafting mutation requires a server execution key")
        campaign_id = self._id(campaign_id, "campaign_id")
        actor_id = self._id(actor_id, "actor_id")
        operation_id = self._id(execution_key, "server execution key")
        recipe_id = self._id(parameters["recipe_id"], "recipe_id")
        fingerprint = self.economy._canonical_fingerprint(
            {"action": "craft", "recipe_id": recipe_id}
        )
        with self.e._write_db() as db:
            prior = db.execute(
                "SELECT request_fingerprint,result_json FROM economy_transactions "
                "WHERE campaign_id=? AND actor_kind='character' AND actor_id=? AND tx_key=?",
                (campaign_id, actor_id, operation_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_fingerprint"] or "") != fingerprint:
                    raise PlayerCraftingError("PLAYER_CRAFTING_IDEMPOTENCY_CONFLICT")
                result = self.e._loads(prior["result_json"] or "{}")
                if not isinstance(result, dict):
                    raise PlayerCraftingError("crafting receipt is invalid")
                return result

            # Revalidate every mutable predicate inside the same immediate
            # transaction; the reference resolver is only an earlier hint.
            self._actor_db(db, campaign_id, actor_id)
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            recipe = self._public_recipe_db(db, campaign_id, recipe_id, actor_id=actor_id)
            if not recipe["available"]:
                raise PlayerCraftingError("recipe is unavailable")
            grade = None
            output = recipe["output"]
            if grades := recipe.get("grades"):
                roll = self.e.rng.randrange(100)
                grade = ("scrap" if roll < grades["fail_percent"] else
                         "fine" if roll >= 100 - grades["fine_percent"] else "standard")
                output = grades.get(grade, output)
            details = self.economy.recipe_once_for_owner_db(
                db, campaign_id, "character", actor_id, recipe_id, player_grade=grade
            )
            if details is None:
                raise PlayerCraftingError("recipe is unavailable")

            revision = self.e._next_revision(db, campaign_id)
            event_id = self.e._insert_event(
                db,
                campaign_id,
                revision,
                "player_crafting_completed",
                "A batch failed and yielded scrap." if grade == "scrap" else "A character completed a craft.",
                region=str(self._actor_db(db, campaign_id, actor_id)["location"]),
                actor_id=actor_id,
                payload={"recipe_id": recipe_id, "perceivable": False},
                sensitivity="PRIVATE",
                scope_type="ENTITY",
                principal_kind="character",
                principal_id=actor_id,
            )
            result = {
                "version": PLAYER_CRAFTING_VERSION,
                "action": "craft",
                "success": grade != "scrap",
                **({"quality": grade} if grade else {}),
                "recipe_id": recipe_id,
                "inputs": recipe["inputs"],
                "output": output,
                "duration_minutes": recipe["duration_minutes"],
                "revision": revision,
                "event_id": event_id,
            }
            world_time = str(
                db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()["world_time"]
            )
            self.economy._record_tx_db(
                db,
                campaign_id,
                revision,
                kind="player_crafting",
                world_time=world_time,
                tx_key=operation_id,
                actor_kind="character",
                actor_id=actor_id,
                request_fingerprint=fingerprint,
                item_id=str(details["output_item_id"] or ""),
                qty=float(details["output_qty"]),
                result=result,
                metadata={"recipe_id": recipe_id},
            )
            return result


__all__ = ["MAX_PUBLIC_RECIPES", "PLAYER_CRAFTING_VERSION", "PlayerCraftingError", "PlayerCraftingKernel"]
