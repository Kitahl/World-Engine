#!/usr/bin/env python3
"""Generate the maintainer index of admitted actions without opening a save."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.audit_player_action_connections import build_action_connection_audit
from scripts.ledger_reconcile import EVIDENCE, EVIDENCE_ROW, MASTER_ROW, reconcile
from scripts.plan_index import load_trace
from world_engine.action_contracts import action_input_schema
from world_engine.action_time import public_action_time_policy
from world_engine.personal_finance import FINANCE_ACTIONS
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
from world_engine.turn_router import DEFAULT_CAPABILITIES

OUTPUT_MD = Path("docs/ACTION_CONTROLLER_INDEX.md")
OUTPUT_JSON = Path("docs/action_controller_index.json")
MASTER = "PLAYER_LIFE_MASTER_CHECKLIST.md"
CHECKLIST_C2 = f"{MASTER}#c2--make-the-same-choices-usable-by-the-llm-and-desktop"
UNMEASURED = "runtime witness required"
UNKNOWN = "unknown"
STAGES = ("read", "suggest", "stage", "approve", "execute")

# Model use describes the controller mechanism. Operation availability and
# evidence for each mechanism are recorded separately in the stage trace.
MODEL_USE = {
    "local_desktop": dict.fromkeys(STAGES, "offline"),
    "desktop_llm": {
        "read": "offline bridge",
        "suggest": "model required for conversation",
        "stage": "offline bridge validation",
        "approve": "offline local review",
        "execute": "offline local engine",
    },
    "watch": dict.fromkeys(STAGES, "offline"),
    "http": {
        "read": "server catalog; no model required",
        "suggest": "optional client model",
        "stage": "unavailable",
        "approve": "caller confirmation and server guards; no model required",
        "execute": "server engine; no model required",
    },
    "autonomous_operator": dict.fromkeys(STAGES, "offline"),
}

# Shared controller entry points. Action rows identify which operations have
# evidence along these paths. The bridge has no direct approve or execute tool.
CONTROLLER_ENTRY_POINTS = {
    "local_desktop": {
        "read": ("standalone_player.py", "PlayerSession.get_state"),
        "suggest": ("standalone_player.py", "PlayerSession.suggest"),
        "stage": ("standalone_window.py", "_PlayerWindow._option_selected"),
        "approve": ("standalone_window.py", "_PlayerWindow._play_selected"),
        "execute": ("standalone_player.py", "PlayerSession._apply"),
    },
    "desktop_llm": {
        "read": ("plugins/world-engine-desktop/stdio_server.py", "_serve.get_state"),
        "stage": ("plugins/world-engine-desktop/stdio_server.py", "_serve.stage_turn"),
        "approve": ("standalone_window.py", "_PlayerWindow._decide"),
        "execute": ("standalone_player.py", "PlayerSession.approve"),
    },
    "watch": {
        "approve": ("standalone_window.py", "_PlayerWindow._start_watch"),
        "execute": ("standalone_player.py", "PlayerSession.watch_step"),
    },
    "http": {
        "read": ("app.py", "resolve_turn"),
        "execute": ("world_engine/turn_router.py", "TurnRouter.resolve_turn"),
    },
}

# Crosswalk to the nearest numbered requirements. A link records relevance;
# the checklist and its evidence ledger own their verdicts.
CHECKLIST_ROWS = {
    "actor.move": (15, 16, 17, 18, 19, 20, 21, 22, 111),
    "agency.affordance.execute": (14, 158),
    "combat.end": (102, 107, 108),
    "combat.next": (103, 106, 108),
    "combat.start": (102, 106),
    "economy.interact": (43, 45, 56, 59, 61),
    "environment.interact": (26, 27),
    "equipment.interact": (43, 47, 48, 49, 70, 103, 136),
    "institutions.interact": (30, 41, 51, 52, 53, 54, 133, 135, 138, 139, 140, 141),
    "npc.dialogue.context": (31, 37, 42, 157),
    "player.advancement.interact": (134, 136),
    "player.business.interact": (55, 57, 58, 60, 61, 71, 142),
    "player.companions.interact": (106, 109, 110, 111, 112, 147),
    "player.construction.interact": (17, 72, 73, 74, 75, 77, 78, 146),
    "player.crafting.interact": (66, 67, 68, 69),
    "player.discovery.interact": (8, 9, 10, 11, 12, 14, 155),
    "player.farming.interact": (80, 81, 142),
    "player.housing.interact": (72, 74, 78, 146),
    "player.interact": (8, 13, 36, 37, 46, 93, 94, 98, 99, 101),
    "player.justice.interact": (98, 99, 100, 101, 149),
    "player.knowledge.interact": (11, 12, 35, 157),
    "player.organization_civic.interact": (116, 121, 122, 127, 128, 144),
    "player.organization_office.interact": (114, 115, 120),
    "player.organization_warfare.interact": (129, 130, 131, 132, 144, 147),
    "player.organizations.interact": (50, 113, 114, 115, 116, 117, 118, 119, 144),
    "player.possessions.interact": (44, 45, 46, 47, 60, 66),
    "player.social.interact": (7, 31, 32, 33, 34, 37, 38, 39, 40, 41, 150),
    "player.survival.interact": (25,),
    "player.wilderness.interact": (62, 63, 64, 65, 66, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91),
    "population.inspect": (125, 126),
    "rules.check": (9, 14, 32),
    "rules.generic": (24, 28, 103, 104, 108, 136),
    "space.route": (18, 19, 20, 21, 22, 156),
    "visual.cue": (156,),
    "world.advance": (23, 27, 30, 61, 65, 81, 89, 92, 126, 132, 140, 157),
}

# These are reads traced to dispatch paths. Actions absent here can still be
# reads or zero-time operations. Time and a zero-input schema do not prove it.
READ_OPERATIONS = {
    "economy.interact": "inspect browse market quote finances",
    "environment.interact": "inspect",
    "equipment.interact": "snapshot",
    "institutions.interact": "mission_offers mission_status training_offerings get_teaching work_offers get_work_shift",
    "player.advancement.interact": "options status",
    "player.business.interact": "options status quote",
    "player.companions.interact": "options status duty_options",
    "player.construction.interact": "options quote status",
    "player.crafting.interact": "options",
    "player.discovery.interact": "options actions journal",
    "player.farming.interact": "status",
    "player.housing.interact": "options status",
    "player.interact": "options",
    "player.justice.interact": "options status",
    "player.knowledge.interact": "options journal",
    "player.organization_civic.interact": "options",
    "player.organization_office.interact": "options",
    "player.organization_warfare.interact": "options",
    "player.organizations.interact": "options members objective_options objective_status resource_status supply_status",
    "player.possessions.interact": "options status shipment_status",
    "player.social.interact": "options",
    "player.survival.interact": "status",
    "player.wilderness.interact": "options",
    "rules.generic": "list_effects get_actor_rules",
}

LEGACY_PURPOSES = {
    "actor.move": "Travel to a known location using the character's current travel and access rules.",
    "agency.affordance.execute": "Attempt a server-issued public affordance for the controlled actor.",
    "combat.end": "Resolve or withdraw from the active encounter when allowed.",
    "combat.next": "Advance an active combat turn and apply bounded server-owned NPC responses.",
    "combat.start": "Start a permitted encounter with local participants.",
    "rules.generic": "Dispatch the public subset of rule operations such as rest and tactical movement.",
    "world.advance": "Advance saved world time through the existing bounded scheduler.",
}

LOCAL_CONSUMERS = {
    "actor.move": "world_engine/travel_offers.py",
    "combat.next": "standalone_player.py",
    "equipment.interact": "standalone_adventure_offers.py",
    "environment.interact": "standalone_adventure_offers.py",
    "space.route": "standalone_adventure_offers.py",
    "economy.interact": "standalone_options.py",
    "institutions.interact": "standalone_options.py",
    "player.advancement.interact": "standalone_options.py",
    "player.business.interact": "standalone_production.py",
    "player.companions.interact": "standalone_options.py",
    "player.construction.interact": "standalone_building.py",
    "player.crafting.interact": "standalone_options.py",
    "player.discovery.interact": "standalone_options.py",
    "player.farming.interact": "standalone_options.py",
    "player.housing.interact": "standalone_building.py",
    "player.interact": "world_engine/interaction_offers.py",
    "visual.cue": "standalone_player.py",
    "player.justice.interact": "standalone_options.py",
    "player.knowledge.interact": "standalone_options.py",
    "player.organization_civic.interact": "standalone_civilization.py",
    "player.organization_office.interact": "standalone_civilization.py",
    "player.organization_warfare.interact": "standalone_civilization.py",
    "player.organizations.interact": "standalone_organization_offers.py",
    "player.possessions.interact": "standalone_options.py",
    "player.social.interact": "standalone_options.py",
    "player.survival.interact": "standalone_options.py",
    "player.wilderness.interact": "standalone_options.py",
    "population.inspect": "standalone_player.py",
    "rules.check": "standalone_player.py",
    "rules.generic": "standalone_options.py",
    "world.advance": "standalone_player.py",
}

LEGACY_TIME_POLICY_KEYS = {
    "actor.move": "move",
    "economy.interact": "economy",
    "environment.interact": "environment",
    "equipment.interact": "equipment",
    "npc.dialogue.context": "dialogue",
    "population.inspect": "population",
    "rules.check": "check",
    "rules.generic": "rules",
    "space.route": "route",
}

# These effects are scoped to the workshop scenario and existing stage tests.
COMMISSION_TRACE = {
    "place_commission": "Bind the authored local offer and record an order. Customer and workshop goods and balances remain unchanged at placement.",
    "prepare_commission": "Run the first supervised recipe stage. Revalidate the worker and local workshop, consume inputs, settle labor and record prepared status.",
    "finish_commission": "Run the second supervised recipe stage. Revalidate the worker and local workshop, settle labor and record finished status.",
    "dispatch_commission": "Revalidate the route, create freight and record in-transit status. The player collects only after delivery.",
    "collect_commission": "At the destination, transfer the delivery to the customer and settle the remaining fee.",
    "cancel_commission": "Record cancellation at an allowed stage. The provider retains payment already made for completed work.",
}

COMMISSION_TEST = "tests/test_commission_delivery.py::test_generated_commission_public_stages_dispatch_travel_and_local_pickup"
COMMISSION_CANCEL_TEST = "tests/test_commission_blockers.py::test_worker_withdrawal_cancel_reorder_and_keep_earned_wages"
DESKTOP_COMMISSION_TEST = "tests/test_commission_controller_parity.py::test_commission_menu_and_bridge_preserve_offer_authority_and_receipts"
BRIDGE_COMMISSION_TEST = "tests/test_c2_desktop_bridge.py::test_workshop_choice_through_desktop_stdio"
WATCH_TEST = "tests/test_watch_offline.py::test_offline_watch_matches_local_wait_and_play_resumes"
DIRECT_PLAY_TEST = "tests/test_c2_presentation.py::test_workshop_review_and_read_only_help"
DISCOVERY_TEST = "tests/test_c2_http_discovery.py::test_crowded_market_discovery_filter_and_ambiguity"
COMBAT_TEST = "tests/test_c2_combat_discovery.py::test_public_resume_exposes_a_combat_choice_that_executes"
FORAGE_TEST = "tests/test_c2_exhaustion.py::test_public_wilderness_choice_refreshes_after_exhaustion"
CRAFTING_TEST = "tests/test_public_player_crafting.py::test_public_crafting_options_conservation_time_replay_and_actor_boundaries"
SURVIVAL_TEST = "tests/test_public_registered_survival.py::test_registered_survival_public_contract_status_consume_replay_and_reopen"
SOCIAL_TEST = "tests/test_public_player_social.py::test_public_social_contract_boundaries_time_reactions_and_reopen"
CONSTRUCTION_TEST = "tests/test_public_player_construction.py::test_registered_public_path_is_strict_and_provider_owns_exact_work_time"
GIFT_TEST = "tests/test_public_player_interaction_loop.py::test_public_gift_is_real_conserved_once_and_one_minute"
INTERACTION_READ_TEST = "tests/test_public_player_interaction_loop.py::test_options_read_and_rejected_gift_preserve_state"

# These test functions assert both the HTTP result and the stated save effects.
ADDITIONAL_HTTP_SCENARIOS = {
    ("player.crafting.interact", "options"): {
        "visible_target": "Actor-scoped recipes with their stated availability and recipe terms.",
        "state_changes": "Read recipe choices. The tested request advances zero minutes and leaves campaign state unchanged.",
        "test_receipts": [CRAFTING_TEST],
    },
    ("player.crafting.interact", "craft"): {
        "visible_target": "Recipe published to the controlled character by the provider.",
        "knowledge": "Use the current advertised recipe ID with its quoted inputs, output and duration.",
        "consent_and_authority": "The controlled character acts on their own materials. The server binds the operation to an execution key.",
        "physical_requirements": "The provider checks current station, qualifications and available inputs before execution.",
        "cost_owner": "The character supplies the recipe inputs. The economy transaction debits the inputs and credits the output.",
        "time_owner": "The router charged the recipe's 240-minute quote once in the tested craft.",
        "state_changes": "The craft consumed one flour and two grain, produced one bread, and survived a replay and reopen.",
        "events": "The provider emits the actor-scoped player_crafting_completed event.",
        "test_receipts": [CRAFTING_TEST],
    },
    ("player.survival.interact", "status"): {
        "visible_target": "The controlled character's survival condition.",
        "state_changes": "Read survival metrics. The tested request advances zero minutes and leaves campaign state unchanged.",
        "test_receipts": [SURVIVAL_TEST],
    },
    ("player.survival.interact", "consume"): {
        "visible_target": "An item in the controlled character's inventory.",
        "knowledge": "The request identifies the owned item and exact quantity.",
        "consent_and_authority": "An actor-bound request and server execution key govern the debit. Foreign and missing rations are unavailable.",
        "physical_requirements": "The provider checks the character's current inventory and the item's survival effect.",
        "cost_owner": "The controlled character supplies the item. The tested debit removed one ration.",
        "time_owner": "The router advanced exactly one minute after the provider consumed the item.",
        "state_changes": "The provider debited one ration and changed hunger and thirst. Replay preserved the resulting inventory and clock.",
        "test_receipts": [SURVIVAL_TEST],
    },
    ("player.social.interact", "options"): {
        "visible_target": "Local, actor-visible NPCs. The test excludes the remote NPC.",
        "consent_and_authority": "A foreign active-save character cannot request the options.",
        "state_changes": "Read local NPC options with zero duration.",
        "test_receipts": [SOCIAL_TEST],
    },
    ("player.social.interact", "attempt"): {
        "visible_target": "A local NPC from the options. Remote and missing targets receive the same error.",
        "consent_and_authority": "The player requests the approach. The result is an NPC reaction and does not transfer control.",
        "physical_requirements": "A current local target and an out-of-combat actor are required in the tested requests.",
        "time_owner": "The router applied five minutes for the tested persuasion attempt.",
        "state_changes": "Controlled success and failure rolls changed the NPC's trust. Replay was idempotent and reopening retained the result.",
        "test_receipts": [SOCIAL_TEST],
    },
}

PUBLIC_ROUTER_SCENARIOS = {
    ("player.construction.interact", "options"): {
        "visible_target": "Construction rights returned to the active character.",
        "state_changes": "Read the right and blueprint references used by the next quote.",
        "test_receipts": [CONSTRUCTION_TEST],
    },
    ("player.construction.interact", "quote"): {
        "visible_target": "The current construction right and its blueprint.",
        "state_changes": "Return the quote ID used by the start request.",
        "test_receipts": [CONSTRUCTION_TEST],
    },
    ("player.construction.interact", "start"): {
        "visible_target": "The same right and blueprint with their quote ID.",
        "state_changes": "Return the new structure and its bound structure ID.",
        "test_receipts": [CONSTRUCTION_TEST],
    },
    ("player.construction.interact", "work"): {
        "visible_target": "The structure returned by the earlier start request.",
        "time_owner": "The construction provider applies work time. The observed advance was exactly 60 minutes.",
        "state_changes": "Finish the structure in the tested work interval. Replay returned the same result.",
        "test_receipts": [CONSTRUCTION_TEST],
    },
    ("player.interact", "gift"): {
        "visible_target": "The local recipient NPC and an item from the active character's inventory.",
        "physical_requirements": "The rejection fixture checks that insufficient stock leaves both inventories unchanged.",
        "cost_owner": "The active character supplies one apple. The recipient receives the same item.",
        "time_owner": "The observed public turn advanced one minute once.",
        "state_changes": "Transfer one item to the recipient. Replay preserved both inventories and the clock.",
        "test_receipts": [GIFT_TEST, INTERACTION_READ_TEST],
    },
    ("player.interact", "options"): {
        "state_changes": "The public options request completed without advancing the world clock.",
        "test_receipts": [INTERACTION_READ_TEST],
    },
}

_SHIFT = "tests/test_public_player_jobs_loop.py::test_public_offer_then_shift_pays_once_with_exact_time"
_TERMS = "tests/test_employment_222.py::test_piecework_terms_stale_denial_real_output_and_once_only_pay"
_INTERRUPTED = "tests/test_employment_222.py::test_unfinished_contract_reopens_and_releases_capacity"
_PAY = "tests/test_c1_earned_pay.py::test_collect_after_reopening_without_working_a_second_time"
_NEARBY = "tests/test_c3_nearby_work.py::test_reach_nearby_employer_and_keep_earned_pay"


def employment_trace(action):
    """Public work commands use the same character shift record and pay ledger."""
    if action not in {"work_offers", "work_shift", "accept_work_terms", "resume_work_shift",
                      "get_work_shift", "cancel_work_shift"}:
        return None
    start = action in {"work_shift", "accept_work_terms"}
    offers = action == "work_offers"
    resume = action == "resume_work_shift"
    cancels = action == "cancel_work_shift"
    changes = {
        "work_offers": "List local public vacancies. No labor, payment or reservation.",
        "work_shift": "Start the posted shift. A completed hour transferred 2 gp from the town to the worker once.",
        "accept_work_terms": "Accept the current term. In the piecework case four wood became four pegs. The employer paid 2 gp.",
        "get_work_shift": "Read the owned shift, payment status and any recorded interruption.",
        "resume_work_shift": "Work the remaining minutes or collect outstanding pay. A payment retry cannot repeat the work.",
        "cancel_work_shift": "End an unfinished shift and release its place without pay.",
    }
    references = {
        "work_offers": [_SHIFT, _NEARBY], "work_shift": [_SHIFT, _NEARBY],
        "accept_work_terms": [_TERMS, _INTERRUPTED], "resume_work_shift": [_INTERRUPTED, _PAY],
        "get_work_shift": [_INTERRUPTED, _PAY], "cancel_work_shift": [_INTERRUPTED],
    }
    purpose = {
        "work_offers": "Find a funded local job with an open position.",
        "work_shift": "Take the offered shift for the posted wage.",
        "accept_work_terms": "Check the current terms and work a contracted shift.",
        "get_work_shift": "Check how much of your shift you finished and whether you were paid.",
        "resume_work_shift": "Resume unfinished work at the job site or collect pay owed for completed work.",
        "cancel_work_shift": "Give up an unfinished shift without pay.",
    }
    trace = {
        "purpose": purpose[action],
        "evidence_scope": "Public character employment. NPCs share the available capacity and use separate reservations.",
        "visible_target": "A local public posting with room and funding." if offers or start else "The current character's shift.",
        "knowledge": ("Read local work offers." if offers else
                      "Use the posted job and exact current term." if action == "accept_work_terms" else
                      "Use the posted job with no separate contract." if start else "Use the shift ID from the work receipt."),
        "consent_and_authority": "The active character selects the request. The employer sets the terms. The player cannot set wages or time.",
        "physical_requirements": ("Capable local worker outside combat and a funded opening." if start or offers else
                                  "Interrupted work requires a capable worker on site outside combat. Collecting earned pay requires no new work." if resume else
                                  "Only active or interrupted shifts can be cancelled." if cancels else "No travel required for inspection."),
        "cost_owner": ("The employer funds the recorded wage. The character supplies the labor." if start or resume else
                       "No funds transferred by this operation."),
        "time_owner": ("The activity kernel applies the posted minutes." if start else
                       "The activity kernel applies only the remainder. Collection takes zero minutes." if resume else
                       "The work provider charges zero minutes."),
        "state_changes": changes[action],
        "events": ("Private player_employment_started. Settlement emits player_employment_payment on payment." if start else
                   "Private player_employment_payment on payment." if resume else
                   "Private player_employment_cancelled on cancellation." if cancels else "No employment event for this read."),
        "test_receipts": references[action],
    }
    return trace


# Source-backed terminal dispatch targets for older routes. Deeper mechanics
# and any controller equivalence still need their own evidence.
LEGACY_DISPATCH = {
    "actor.move": "WorldEngine.move_actor",
    "agency.affordance.execute": "AgencyKernel.execute_public_affordance",
    "combat.end": "WorldEngine.end_combat",
    "combat.next": "WorldEngine.next_turn",
    "combat.start": "WorldEngine.start_combat",
    "environment.interact": "WorldEngine.environment_dispatch",
    "equipment.interact": "EquipmentKernel.dispatch",
    "npc.dialogue.context": "TurnRouter._execute_capability (public NPC payload)",
    "player.interact": "PlayerInteractionKernel.dispatch",
    "population.inspect": "WorldEngine.population_dispatch (public_snapshot)",
    "rules.check": "prepare_player_check then WorldEngine.resolve_check",
    "rules.generic": "WorldEngine.rules_dispatch",
    "visual.cue": "WorldEngine.build_image_cue",
    "world.advance": "WorldEngine.advance_player_wait or WorldEngine.advance_world",
}

CONTROLLERS = {
    "local_desktop": {
        "source": "standalone_window.py",
        "server": "standalone_player.py",
        "read": "Read the selected save's scene, options and receipts.",
        "suggest": "Find actions ranks choices in the published scene.",
        "stage": "Select a choice to preview its terms in Play without creating a pending request.",
        "approve": "Select Take action to confirm the current Play choice. Use Approve action in Proposals to confirm a reviewed request.",
        "execute": "Approval revalidates the save binding and calls the public turn handler. The engine owns the result.",
        "model": "All local stages run offline.",
    },
    "desktop_llm": {
        "source": "plugins/world-engine-desktop/stdio_server.py",
        "server": "standalone_player.py",
        "read": "get_state can select a published capability schema. get_receipt reads the proposal result.",
        "suggest": "ChatGPT may suggest an available choice in conversation.",
        "stage": "stage_turn creates a proposal for local review in Proposals.",
        "approve": "The player reviews the proposal and selects Approve action locally.",
        "execute": "The local controller calls the engine after approval. The bridge has no execution tool.",
        "model": "Conversation uses a model. Bridge validation, recording and engine execution run locally without one. Turning ChatGPT access off blocks all three bridge tools.",
    },
    "watch": {
        "source": "standalone_window.py",
        "server": "standalone_player.py",
        "capability_ids": ["world.advance"],
        "read": "Show the current save's clock and local changes after each wait.",
        "suggest": "The player selects 1, 6 or 24 game hours.",
        "stage": "Create a fresh bound `world.advance` intent with 60 minutes for each wait.",
        "approve": "Start Watch is explicit and requires ChatGPT access off. Pending proposals require separate review.",
        "execute": "Wait advances this save and can affect the character. Stop between waits on request, changed binding, combat, interrupted work, unavailable wait, error or the selected limit.",
        "model": "All Watch stages run offline. Turning ChatGPT access off leaves the clock idle until the player starts Watch or chooses another timed action.",
    },
    "http": {
        "source": "app.py",
        "server": "world_engine/turn_router.py",
        "read": "POST /api/turn with mode=capabilities returns a compact catalog. capability_ids selects schemas.",
        "suggest": "Where plan mode is allowed, mode=plan with a character, text and no intents can return bounded candidates. In narrative enforcement use the advertised discovery actions.",
        "stage": "The desktop proposal inbox belongs to the local controller. HTTP has separate planning and execution modes.",
        "approve": "The HTTP caller submits its intended action subject to public guards and any applicable confirmation policy.",
        "execute": "mode=execute routes the requested intent through server validation and the engine.",
        "model": "Catalog, proposals and engine execution are server operations. A client may use a model to interpret or narrate them.",
    },
    "autonomous_operator": {
        "source": "world_engine/agency.py",
        "server": "world_engine/simulation.py",
        "read": "Use actor-scoped knowledge plus the state permitted by the operator's domain policy.",
        "suggest": "Existing planners and domain policies choose eligible goals at simulation boundaries.",
        "stage": "Domain-specific commitment state applies where implemented. The desktop inbox serves player proposals.",
        "approve": "Domain rules determine actor and asset authority, eligibility and consent.",
        "execute": "The domain scheduler dispatches eligible internal operations. Equivalence to each public action needs a runtime witness.",
        "model": "The existing scheduler and domain policies run without a model.",
    },
}


# Dispatch fields name operations. Other enums and nested alternatives are
# listed in the input variants instead of multiplying unrelated inputs.
SELECTORS = {"action", "operation", "trigger_type", "rest_type"}
SCHEMA_BRANCH_KEYS = ("oneOf", "anyOf", "allOf", "prefixItems")
DYNAMIC_FIELDS = {"destination", "location", "start", "goal", "center", "target", "topic", "path"}


def dereference(schema: dict, root: dict) -> dict:
    ref = schema.get("$ref")
    if ref is None:
        return schema
    if not ref.startswith("#/"):
        raise ValueError(f"Non-local action schema reference {ref}")
    node = root
    for segment in ref[2:].split("/"):
        node = node[segment.replace("~1", "/").replace("~0", "~")]
    return node


def input_details(node: dict, root: dict, path: str = "") -> dict:
    """Walk reachable schema positions, including nested branch and array inputs."""
    # A recursive schema has no finite leaf expansion. Circular references are
    # rejected explicitly so future schemas cannot silently disappear here.
    fields: set[str] = set()
    literals: list[dict] = []
    alternatives: list[dict] = []

    def walk(current: dict, field: str, parents: tuple[str, ...], location: str) -> None:
        ref = current.get("$ref")
        if ref in parents:
            raise ValueError(f"Recursive action schema reference {ref}")
        if ref:
            parents += (ref,)
            current = {**dereference(current, root), **current}
            location = ref
        if "const" in current or "enum" in current:
            values = [current["const"]] if "const" in current else current["enum"]
            literals.append({"path": field, "values": values, "schema_pointer": location})
        for name, child in current.get("properties", {}).items():
            child_path = f"{field}.{name}" if field else name
            fields.add(child_path)
            walk(child, child_path, parents, f"{location}/properties/{name}")
        child = current.get("items")
        if isinstance(child, dict):
            walk(child, f"{field}[]", parents, f"{location}/items")
        for keyword in SCHEMA_BRANCH_KEYS:
            branches = current.get(keyword, ())
            if not branches:
                continue
            alternatives.append({"path": field, "kind": keyword, "schema_pointer": f"{location}/{keyword}"})
            for index, branch in enumerate(branches):
                walk(branch, field, parents, f"{location}/{keyword}/{index}")

    walk(node, "", (), path)
    return {"alternatives": alternatives, "fields": sorted(fields), "literals": literals}


def contract_operations(capability_id: str, schema: dict) -> list[dict]:
    """Expand every top-level contract branch and each finite dispatch value."""
    branch_key = next((key for key in ("oneOf", "anyOf") if key in schema), None)
    branches = schema[branch_key] if branch_key else [schema]
    operations = []
    for number, branch in enumerate(branches):
        branch_pointer = f"#/{branch_key}/{number}" if branch_key else "#"
        details = input_details(branch, schema, branch_pointer)
        node = dereference(branch, schema)
        fields = node.get("properties", {})
        required = sorted(node.get("required", ()))
        selectors: dict[str, list] = defaultdict(list)
        declared_selector = schema.get("discriminator", {}).get("propertyName")
        for literal in details["literals"]:
            path = literal["path"]
            name = path.rsplit(".", 1)[-1]
            is_variant_mode = branch_key and path == "mode" and "mode" in fields
            if name in SELECTORS or path == declared_selector or is_variant_mode:
                selectors[path].extend(value for value in literal["values"] if value not in selectors[path])
        for values in product(*selectors.values()):
            dispatch = dict(zip(selectors, values))
            dispatch_label = " / ".join(str(value) for value in values)
            if capability_id == "rules.check":
                # Normal checks have two different required fields at the
                # same mode. FPC has a nested ability/skill input choice.
                dispatch_label = next(iter(required)).replace("pbem_fpc", "pbem_fpc (skill or ability)")
            if not dispatch_label and branch_key:
                dispatch_label = branch.get("$ref", branch_pointer).split("/")[-1]
            label = dispatch_label or "(whole capability)"
            target_fields = []
            for field in details["fields"]:
                name = field.rsplit(".", 1)[-1].removesuffix("[]")
                if name in DYNAMIC_FIELDS or name.endswith(("_id", "_ids", "_key")):
                    target_fields.append(field)
            operations.append({
                "action_id": f"{capability_id}:{label}" if dispatch_label else capability_id,
                "label": label,
                "dispatch": dispatch,
                "inputs": {
                    "schema_pointer": branch.get("$ref", branch_pointer),
                    "required": required,
                    "optional": sorted(fields.keys() - set(required)),
                    "variants": details["alternatives"],
                    "literals": details["literals"],
                },
                "dynamic_fields": target_fields,
            })
    action_ids = [operation["action_id"] for operation in operations]
    if len(action_ids) != len(set(action_ids)):
        raise ValueError(f"Non-unique action identifiers in {capability_id}: {action_ids}")
    return operations


def checklist_evidence(root: Path) -> dict[int, dict]:
    ledger = reconcile(root)
    if ledger["errors"]:
        raise ValueError("Checklist evidence reconciliation failed: " + "; ".join(ledger["errors"]))
    rows = {}
    for number, line in enumerate((root / "docs" / MASTER).read_text(encoding="utf-8-sig").splitlines(), 1):
        if match := MASTER_ROW.match(line):
            row_id = int(match[1])
            rows[row_id] = {"id": row_id, "requirement": f"{MASTER}#L{number}", "ledger_status": ledger["rows"][str(row_id)]}
    traces = load_trace(root, ledger["rows"])
    for name in EVIDENCE:
        for number, line in enumerate((root / "docs" / name).read_text(encoding="utf-8-sig").splitlines(), 1):
            if match := EVIDENCE_ROW.match(line):
                for row_id in range(int(match[1]), int(match[2] or match[1]) + 1):
                    trace, gap = traces[str(row_id)]
                    rows[row_id].update({"receipt": f"{name}#L{number}", "c0_trace": trace, "c0_scope": gap})
    return rows


def literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return None


def selector_key(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str"
            and len(node.args) == 1 and not node.keywords):
        value = node.args[0]
        if (isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or) and len(value.values) == 2
                and literal(value.values[1]) == ""):
            return selector_key(value.values[0])
    if isinstance(node, ast.Subscript):
        source, key = node.value, literal(node.slice)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
        if node.func.attr not in {"get", "pop"}:
            return None
        source, key = node.func.value, literal(node.args[0])
    else:
        return None
    if isinstance(key, str) and isinstance(source, ast.Name) and source.id in {
        "params", "parameters", "payload", "canonical",
    }:
        return key
    return None


def selector_matches(test: ast.AST, selectors: dict) -> bool:
    """Recognize exact selector alternatives in a tested expression."""
    if isinstance(test, ast.BoolOp):
        return any(selector_matches(item, selectors) for item in test.values)
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    name = selector_key(test.left)
    right = literal(test.comparators[0])
    if not isinstance(name, str) or name not in selectors or right is None:
        return False
    value = selectors[name]
    operator = test.ops[0]
    return (isinstance(operator, (ast.Eq, ast.NotEq)) and value == right
            or isinstance(operator, (ast.In, ast.NotIn))
            and isinstance(right, (set, tuple, list)) and value in right)


def selected_condition(node: ast.AST, selectors: dict, constants: dict | None = None) -> bool | None:
    """Evaluate dispatch comparisons only. Live world predicates stay unknown."""
    if isinstance(node, ast.BoolOp):
        values = [selected_condition(part, selectors, constants) for part in node.values]
        decisive = isinstance(node.op, ast.Or)
        if decisive in values:
            return decisive
        return None if None in values else not decisive
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        value = selected_condition(node.operand, selectors, constants)
        return None if value is None else not value
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return None
    key = selector_key(node.left)
    right = literal(node.comparators[0])
    if isinstance(node.comparators[0], ast.Name) and constants:
        right = constants.get(node.comparators[0].id)
    if not isinstance(key, str) or key not in selectors or right is None:
        return None
    value = selectors[key]
    comparison = node.ops[0]
    if isinstance(comparison, (ast.Eq, ast.NotEq)):
        return (value == right) == isinstance(comparison, ast.Eq)
    if isinstance(comparison, (ast.In, ast.NotIn)) and isinstance(right, (tuple, list, set)):
        return (value in right) == isinstance(comparison, ast.In)
    return None


def selected_nodes(statements: list[ast.stmt], selectors: dict, constants: dict | None = None):
    """Yield code that may run after selector checks and unconditional exits."""
    def visit(node):
        if isinstance(node, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(node, ast.If):
            yield from visit(node.test)
            decision = selected_condition(node.test, selectors, constants)
            if decision is not None:
                return (yield from visit_block(node.body if decision else node.orelse))
        if isinstance(node, ast.IfExp):
            yield from visit(node.test)
            decision = selected_condition(node.test, selectors, constants)
            if decision is not None:
                yield from visit(node.body if decision else node.orelse)
                return
        yield node
        for name, value in ast.iter_fields(node):
            if isinstance(value, ast.AST):
                if name != "test" or not isinstance(node, (ast.If, ast.IfExp)):
                    yield from visit(value)
            elif isinstance(value, list) and all(isinstance(part, ast.stmt) for part in value):
                yield from visit_block(value)
            elif isinstance(value, list):
                for part in value:
                    if isinstance(part, ast.AST):
                        yield from visit(part)

    def visit_block(block):
        for node in block:
            if (yield from visit(node)) or isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                return True
        return False

    yield from visit_block(statements)


TRACE_TERMS = {
    "eligible_actors": r"actor_kind|character|npc|member|operator",
    "visible_target": r"visible|reachab|accessib|local|actor.scope|target|location|public_(offer|recipe|option)",
    "knowledge": r"knowledge|known|discover|belief|reveal|public_(offer|recipe|option)|\b(?:offer|quote|term|fact)_id\b",
    "consent_and_authority": r"consent|authoriz|permission|control|owns?|owned|owner|leader|membership|bound|eligible",
    "physical_requirements": r"location|distance|route|reachable|stock|quantity|capacity|combat|station|tool|alive|health|space|material|equipment|skill|duration",
    "cost_owner": r"price|fee|wage|charge|payment|cost|funds|balance|debit|consume|deduct|inventory|recipe_once",
}
WRITE_CALL = re.compile(r"^_?(?:record_tx_db|recipe_once_for_owner_db|add_inventory_db|"
                        r"adjust_inventory_db|subtract_inventory_db|transfer_inventory_db)$")
COST_CALL = re.compile(r"^_?(?:transfer_balance_db|record_tx_db|recipe_once_for_owner_db|"
                       r"(?:add|adjust|subtract|transfer)_inventory_db)$")
VISIBILITY_CALL = re.compile(r"^_?(?:is_publicly_visible|public_visibility_sql|public_location|require_public_item_db|"
                             r"viewer_route_maps_db|visible_\w+_db|public_\w+_reference_db)$")
KNOWLEDGE_CALL = re.compile(r"^_?(?:belief|journal|discovery|(?:known|discover|mark_discovery|"
                            r"require_known|require_discovered)_\w+)_db$")
TIME_APPLY_CALL = {"_advance_world_db", "_advance_local_action_db", "advance_player_wait", "advance_world"}
TIME_RULES = {"NO_TIME", "EXPLICIT_TIME", "ROUTE_TIME", "CHECK_TIME", "ACTIVITY_TIME", "DIALOGUE_TIME",
              "MARKET_TRANSACTION_TIME", "ENVIRONMENT_TIME", "KERNEL_TIME", "AUTHORED_AFFORDANCE_TIME"}
SQL_WRITE = re.compile(
    r"^\s*((?:INSERT(?: OR \w+)?|REPLACE)\s+INTO|UPDATE|DELETE\s+FROM)\s+([A-Za-z_]\w*)",
    re.IGNORECASE,
)
KNOWLEDGE_TABLE = re.compile(
    r"\b(?:FROM|JOIN)\s+(spatial_discoveries|player_discovery_records|player_wilderness_discoveries|"
    r"we4_beliefs|knowledge_claims)\b", re.IGNORECASE,
)


def exclusion_kind(statement: ast.stmt) -> str | None:
    if isinstance(statement, ast.Raise):
        return "rejects if"
    if isinstance(statement, ast.Return) and isinstance(statement.value, ast.Dict):
        fields = {literal(key): literal(value) for key, value in zip(statement.value.keys, statement.value.values)
                  if isinstance(key, ast.Constant) and isinstance(key.value, str)}
        if fields.get("available") is False:
            return "reports unavailable if"
    if (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Tuple)
            and statement.value.elts and literal(statement.value.elts[0]) is False
            and any(isinstance(target, ast.Tuple) and target.elts and
                    isinstance(target.elts[0], ast.Name) and target.elts[0].id in {"available", "availability"}
                    for target in statement.targets)):
        return "marks unavailable if"
    return None


def operation_time(policy: dict, selectors: dict) -> dict:
    """Resolve published timing variants from outer operation to inner subtype."""
    terms = {key: value for key, value in policy.items() if key != "variants"}
    variants = policy.get("variants", {})
    for value in selectors.values():
        if value in variants:
            branch = variants[value]
            terms.update({key: item for key, item in branch.items() if key != "variants"})
            variants = branch.get("variants", {})
    return terms


class SourceEvidence:
    """Read bounded AST locations in the working tree without opening a save."""

    def __init__(self, root: Path):
        self.root = root
        self.modules = {}
        self.digests = {}
        self.scopes = {}
        self.choices = None
        self.facts = {}
        self.selector_constants = {}

    def module(self, path: str) -> ast.Module:
        if path not in self.modules:
            # Text normalization keeps the source identity stable across Git line ending settings.
            contents = (self.root / path).read_text(encoding="utf-8-sig")
            self.digests[path] = hashlib.sha256(contents.encode("utf-8")).hexdigest()
            self.modules[path] = ast.parse(contents, filename=path)
        return self.modules[path]

    def scope(self, path: str, symbol: str) -> ast.AST | None:
        key = (path, symbol)
        if key not in self.scopes:
            scope = self.module(path)
            for part in symbol.split("."):
                scope = next((node for node in scope.body
                              if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                              and node.name == part), None)
                if scope is None:
                    break
            self.scopes[key] = scope
        return self.scopes[key]

    @staticmethod
    def location(path: str, symbol: str, node: ast.AST) -> dict:
        return {"path": path, "line": node.lineno, "symbol": symbol}

    def reference(self, path: str, symbol: str) -> dict:
        scope = self.scope(path, symbol)
        if scope is None:
            raise ValueError(f"Missing action evidence source {path}::{symbol}")
        return self.location(path, symbol, scope)

    def branches(self, path: str, symbol: str, selectors: dict, *, within=None) -> list[dict]:
        scope = within or self.scope(path, symbol)
        if scope is None or not selectors:
            return []
        matches = [self.location(path, symbol, node.test) for node in ast.walk(scope)
                   if isinstance(node, (ast.If, ast.IfExp)) and selector_matches(node.test, selectors)]
        return sorted(matches, key=lambda match: match["line"])

    def constant_selectors(self, path: str) -> dict:
        """Recognize single module definitions of literal selector sets."""
        if path not in self.selector_constants:
            candidates = defaultdict(list)
            for node in self.module(path).body:
                if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name) and target.id.isupper():
                        candidates[target.id].append(node.value)
            constants = {}
            for name, values in candidates.items():
                if len(values) != 1:
                    continue
                value = values[0]
                if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                        and value.func.id == "frozenset" and len(value.args) == 1 and not value.keywords):
                    value = value.args[0]
                items = literal(value)
                if isinstance(items, (set, list, tuple)) and all(isinstance(item, str) for item in items):
                    constants[name] = tuple(items)
            self.selector_constants[path] = constants
        return self.selector_constants[path]

    def kernel_calls(self, path: str, symbol: str, *, within=None, selected=None) -> list[dict]:
        """Follow explicit Python call sites in the selected provider or router code."""
        scope = within or self.scope(path, symbol)
        if scope is None:
            return []
        package = path.rpartition("/")[0]
        classes = {node.name: (path, node.name) for node in self.module(path).body if isinstance(node, ast.ClassDef)}
        functions = {node.name: (path, node.name) for node in self.module(path).body
                     if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        imports = [node for node in self.module(path).body if isinstance(node, ast.ImportFrom)]
        nodes = list(ast.walk(scope)) if selected is None else selected
        imports.extend(node for node in nodes if isinstance(node, ast.ImportFrom))
        for node in imports:
            if node.level == 1 and node.module:
                destination = f"{package}/{node.module.replace('.', '/')}.py"
                if not (self.root / destination).is_file():
                    continue
                for name in node.names:
                    imported = self.scope(destination, name.name)
                    if isinstance(imported, ast.ClassDef):
                        classes[name.asname or name.name] = (destination, name.name)
                    elif isinstance(imported, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        functions[name.asname or name.name] = (destination, name.name)
        constructors = {target.id: node.value.func.id for node in nodes
                        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                        and isinstance(node.value.func, ast.Name) for target in node.targets
                        if isinstance(target, ast.Name) and node.value.func.id in classes}
        targets = {}
        for node in nodes:
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                if node.func.id not in functions:
                    continue
                destination, method = functions[node.func.id]
            elif isinstance(node.func, ast.Attribute):
                receiver = node.func.value
                owner = None
                if isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Name):
                    owner = receiver.func.id
                elif isinstance(receiver, ast.Name):
                    owner = constructors.get(receiver.id)
                    if selected is not None and receiver.id == "self" and "." in symbol:
                        owner = symbol.split(".", 1)[0]
                engine_receiver = (isinstance(receiver, ast.Name) and receiver.id == "engine"
                                   or isinstance(receiver, ast.Attribute) and isinstance(receiver.value, ast.Name)
                                   and receiver.value.id == "self" and receiver.attr == "e")
                if owner is None and engine_receiver:
                    classes["WorldEngine"] = ("world_engine/engine.py", "WorldEngine")
                    owner = "WorldEngine"
                if owner not in classes or (selected is None and node.func.attr.startswith("_")):
                    continue
                destination, class_name = classes[owner]
                method = f"{class_name}.{node.func.attr}"
            else:
                continue
            if not (self.root / destination).is_file():
                continue
            if target := self.scope(destination, method):
                targets.setdefault((destination, method), {
                    **self.location(destination, method, target), "called_from": self.location(path, symbol, node),
                })
        return list(targets.values())

    @staticmethod
    def time_value(node: ast.AST, selectors: dict):
        """Find possible quote returns. A dynamic branch can have several returns."""
        if isinstance(node, ast.IfExp):
            decision = selected_condition(node.test, selectors)
            if decision is not False:
                yield from SourceEvidence.time_value(node.body, selectors)
            if decision is not True:
                yield from SourceEvidence.time_value(node.orelse, selectors)
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            yield {"kind": "possible quoted minutes", "minutes": node.value}
        elif isinstance(node, ast.Subscript) and literal(node.slice) in {"duration_minutes", "cost_minutes"}:
            yield {"kind": "quote field", "expression": ast.unparse(node)}
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "int" and len(node.args) == 1:
            yield from SourceEvidence.time_value(node.args[0], selectors)

    @staticmethod
    def time_rules(node: ast.AST, selectors: dict):
        if isinstance(node, ast.IfExp):
            decision = selected_condition(node.test, selectors)
            if decision is not False:
                yield from SourceEvidence.time_rules(node.body, selectors)
            if decision is not True:
                yield from SourceEvidence.time_rules(node.orelse, selectors)
        elif isinstance(node, ast.Name) and node.id in TIME_RULES:
            yield node.id

    def operation_facts(self, path: str, symbol: str, role: str, selectors: tuple, depth: int = 0) -> dict:
        """Trace explicit handlers and selected branches. Unresolved conditions remain possible."""
        key = (path, symbol, role, selectors, depth)
        if key in self.facts:
            return self.facts[key]
        scope = self.scope(path, symbol)
        facts = defaultdict(list)
        if scope is None:
            return facts
        selected = dict(selectors)
        nodes = list(selected_nodes(scope.body, selected, self.constant_selectors(path)))
        for node in nodes:
            ref = self.location(path, symbol, node) if hasattr(node, "lineno") else None
            if isinstance(node, ast.If) and (kind := next(filter(None, map(exclusion_kind, node.body)), None)):
                check = ast.unparse(node.test)
                for field, words in TRACE_TERMS.items():
                    if re.search(words, check, re.IGNORECASE) and not (role == "execute" and field == "visible_target"):
                        facts[field].append({**ref, "kind": kind, "condition": check})
            if role == "time_quote" and isinstance(node, ast.Return):
                for value in self.time_value(node.value, selected):
                    facts["time_terms"].append({**ref, **value})
                if isinstance(node.value, ast.Tuple) and node.value.elts:
                    for rule in self.time_rules(node.value.elts[0], selected):
                        facts["time_owner"].append({**ref, "kind": "possible planner rule", "rule": rule})
            if not isinstance(node, ast.Call):
                continue
            called = ast.unparse(node.func)
            name = called.rsplit(".", 1)[-1]
            query = literal(node.args[0]) if name in {"execute", "executemany"} and node.args else None
            if name == "_insert_event":
                positioned = [*node.args[3:4], *(kw.value for kw in node.keywords if kw.arg in {"event_type", "kind"})]
                if positioned and isinstance(kind := literal(positioned[0]), str):
                    visibility = {kw.arg: value for kw in node.keywords
                                  if kw.arg in {"scope_type", "sensitivity", "principal_kind"}
                                  and isinstance(value := literal(kw.value), str)}
                    facts["events"].append({**ref, "kind": "may record", "event_type": kind, **visibility})
            if role == "execute":
                if isinstance(query, str) and (write := SQL_WRITE.match(query)):
                    facts["state_changes"].append({**ref, "kind": "possible write", "verb": write[1], "table": write[2]})
                if WRITE_CALL.match(name):
                    facts["state_changes"].append({**ref, "kind": "possible ledger mutation", "call": called})
                if name in TIME_APPLY_CALL:
                    facts["time_owner"].append({**ref, "kind": "possible clock advancement", "call": called})
                if COST_CALL.fullmatch(name) or (name == "_transfer_db" and path == "world_engine/player_possessions.py"):
                    cost = {**ref, "kind": "possible resource or payment call", "call": called}
                    parties = node.args[2:6]
                    if (name in {"_transfer_balance_db", "_transfer_db"} and len(parties) == 4
                            and all(not isinstance(item, ast.Starred) for item in node.args)):
                        cost["party_expressions"] = dict(zip(("source_kind", "source_id", "recipient_kind", "recipient_id"),
                                                              map(ast.unparse, parties)))
                    facts["cost_owner"].append(cost)
            if role in {"authority", "execute"} and VISIBILITY_CALL.fullmatch(name):
                facts["visible_target"].append({**ref, "kind": "possible visibility filter", "call": called})
            if role in {"authority", "execute"} and KNOWLEDGE_CALL.fullmatch(name):
                facts["knowledge"].append({**ref, "kind": "possible actor knowledge or journal call", "call": called})
            if (role in {"authority", "execute"} and isinstance(query, str) and query.lstrip().upper().startswith("SELECT")
                    and (table := KNOWLEDGE_TABLE.search(query))):
                facts["knowledge"].append({**ref, "kind": "possible knowledge read", "table": table[1]})
            if role == "time_quote" and ("duration" in name or name in {"quote", "public_affordance_quote"}):
                facts["time_owner"].append({**ref, "kind": "possible duration call", "call": called})
        if depth < 2:
            for target in self.kernel_calls(path, symbol, selected=nodes):
                target_path, target_symbol = target["path"], target["symbol"]
                # Shared infrastructure is not an operation-specific handler.
                if (target_path in {"world_engine/engine.py", "world_engine/turn_router.py"}
                        and target_symbol.rsplit(".", 1)[-1].startswith("_")):
                    continue
                for field, items in self.operation_facts(target_path, target_symbol, role, selectors, depth + 1).items():
                    for item in items:
                        if item not in facts[field]:
                            facts[field].append(item)
        self.facts[key] = facts
        return facts

    def public_route(self, provider, capability: str, selectors: dict) -> dict:
        path = "world_engine/turn_router.py"
        symbol = "TurnRouter._execute_capability"
        router = self.scope(path, symbol)
        if provider:
            invocation = next((node for node in ast.walk(router) if isinstance(node, ast.Call)
                               and ast.unparse(node.func) == "registered.executor"), None)
            if invocation is None:
                raise ValueError("Registered action executor call is absent from the router")
            route = {"kind": "registered hook", "router": self.location(path, symbol, invocation), "hooks": {}}
            for role, attribute in (("executor", "executor"), ("authority", "reference_resolver"),
                                    ("time_quote", "time_quote"), ("projection", "context_projector")):
                hook = getattr(provider, attribute)
                if not hook:
                    continue
                source = hook.__module__.replace(".", "/") + ".py"
                name = hook.__qualname__
                detail = {"hook": self.reference(source, name), "domain_calls": self.kernel_calls(source, name)}
                # Projectors publish family context. Their fixed literals do not imply an operation is offered.
                if role != "projection":
                    detail["selector_checks"] = self.branches(source, name, selectors)
                    for target in detail["domain_calls"]:
                        detail["selector_checks"].extend(self.branches(target["path"], target["symbol"], selectors))
                route["hooks"][role] = detail
            return route
        arm = next((node for node in router.body if isinstance(node, ast.If)
                    and selector_matches(node.test, {"capability_id": capability})), None)
        if arm is None:
            return {"kind": UNKNOWN}
        targets = self.kernel_calls(path, symbol, within=arm, selected=list(selected_nodes(arm.body, selectors)))
        route = {
            "kind": "legacy router arm",
            "router": self.location(path, symbol, arm.test),
            "possible_domain_calls": targets,
            "selector_checks": self.branches(path, symbol, selectors, within=arm),
        }
        for target in targets:
            if target["symbol"].rsplit(".", 1)[-1] in {"dispatch", "interact"}:
                route["selector_checks"].extend(self.branches(target["path"], target["symbol"], selectors))
        resolver_path = "world_engine/action_references.py"
        resolver_symbol = "resolve_action_references"
        resolver = self.scope(resolver_path, resolver_symbol)
        resolver_arm = next((node for node in ast.walk(resolver) if isinstance(node, ast.If)
                             and selector_matches(node.test, {"capability_id": capability})), None)
        if resolver_arm:
            authority = self.kernel_calls(resolver_path, resolver_symbol, within=resolver_arm,
                                          selected=list(selected_nodes(resolver_arm.body, selectors)))
            route["authority"] = {
                "router": self.location(resolver_path, resolver_symbol, resolver_arm.test),
                "possible_domain_calls": authority,
                "selector_checks": [check for target in authority for check in
                                    self.branches(target["path"], target["symbol"], selectors)],
            }
        time_path = "world_engine/action_time.py"
        if capability in {"player.interact", "agency.affordance.execute"}:
            time_symbol = "plan_action_times"
            plan = self.scope(time_path, time_symbol)
            time_arm = next(node for node in ast.walk(plan) if isinstance(node, ast.If)
                            and selector_matches(node.test, {"capability_id": capability}))
            route["time_plan"] = self.location(time_path, time_symbol, time_arm.test)
            route["time_quotes"] = self.kernel_calls(time_path, time_symbol, within=time_arm,
                                                     selected=list(selected_nodes(time_arm.body, selectors)))
        else:
            route["time_plan"] = self.reference(time_path, "_rule_for")
            route["time_quotes"] = [route["time_plan"]]
        return route

    def trace_operation(self, route: dict, selectors: dict, capability: str) -> dict:
        """Keep source facts separate from scenario observations and unknowns."""
        seeds = defaultdict(list)
        for name, hook in route.get("hooks", {}).items():
            if name != "projection":
                seeds[name].append(hook["hook"])
        seeds["executor"].extend(route.get("possible_domain_calls", ()))
        seeds["authority"].extend(route.get("authority", {}).get("possible_domain_calls", ()))
        seeds["time_quote"].extend(route.get("time_quotes", ()))
        facts = defaultdict(list)
        for ref in route.get("time_quotes", ()):
            if "called_from" in ref:
                facts["time_owner"].append({**ref, "role": "time_quote", "kind": "possible planner call"})
        for name, refs in seeds.items():
            role = "execute" if name == "executor" else name
            for ref in refs:
                selected = selectors
                if ref["path"] == "world_engine/action_time.py" and ref["symbol"] == "_rule_for":
                    selected = {**selectors, "capability_id": capability}
                items = self.operation_facts(ref["path"], ref["symbol"], role, tuple(selected.items()))
                for field, details in items.items():
                    facts[field].extend(
                        {**item, "role": role} for item in details if {**item, "role": role} not in facts[field]
                    )
        return dict(facts)

    def local_choices(self, capability: str, action: str | None) -> list[dict]:
        if self.choices is None:
            self.choices = self.collect_local_choices()
        return self.choices.get((capability, action), [])

    def local_choice_scopes(self) -> list[tuple[str, str]]:
        path = "standalone_options.py"
        definitions = {node.name for node in self.module(path).body if isinstance(node, ast.FunctionDef)}
        pending = ["local_options", "personal_status"]
        scopes = []
        visited = set()
        while pending:
            symbol = pending.pop(0)
            if symbol in visited:
                continue
            visited.add(symbol)
            scopes.append((path, symbol))
            for node in ast.walk(self.scope(path, symbol)):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in definitions:
                    pending.append(node.func.id)
        for file in ("standalone_trade_offers.py", "standalone_adventure_offers.py",
                     "standalone_organization_offers.py", "standalone_encounters.py", "standalone_party.py"):
            scopes.extend((file, fn.name) for fn in self.module(file).body if isinstance(fn, ast.FunctionDef))
        return [*scopes, ("world_engine/travel_offers.py", "travel_options"),
                ("world_engine/interaction_offers.py", "interaction_offers"),
                ("standalone_player.py", "PlayerSession._publish"),
                ("standalone_discovery.py", "observation_choices"),
                ("standalone_building.py", "building_options"),
                ("standalone_production.py", "production_options"),
                ("standalone_civilization.py", "civilization_options")]

    def collect_local_choices(self) -> dict:
        choices = defaultdict(list)
        # These scopes build the published options. Other references to an
        # action name, including result formatting, do not provide an offer.
        for path, symbol in self.local_choice_scopes():
            tree = self.scope(path, symbol)
            literals = defaultdict(set)
            for node in [*self.module(path).body, *ast.walk(tree)]:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            value = literal(node.value)
                            literals[target.id].add(value if isinstance(value, str) else None)

            def resolved(node, literals=literals):
                if isinstance(node, ast.Name) and len(literals[node.id]) == 1:
                    return next(iter(literals[node.id]))
                return literal(node)

            for node in ast.walk(tree):
                # A move has no action discriminator. Its selectable paces
                # are quoted dynamically, not separate contract operations.
                if path == "world_engine/travel_offers.py":
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
                        fields = {kw.arg: kw.value for kw in node.keywords}
                    elif isinstance(node, ast.Dict):
                        fields = {literal(k): v for k, v in zip(node.keys, node.values)
                                  if isinstance(k, ast.Constant)}
                    else:
                        continue
                    if {"parameters", "label", "capability"} <= fields.keys() and resolved(fields["capability"]) == "actor.move":
                        choices[("actor.move", None)].append(self.location(path, symbol, node))
                    continue
                if (path == "world_engine/interaction_offers.py" and isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name) and node.func.id == "offer" and len(node.args) >= 2):
                    pair = ("player.interact", resolved(node.args[1]))
                elif (path == "standalone_trade_offers.py" and isinstance(node, ast.Call)
                      and isinstance(node.func, ast.Name) and node.func.id == "_choice" and len(node.args) >= 2):
                    pair = (resolved(node.args[0]), resolved(node.args[1]))
                elif (path == "standalone_adventure_offers.py" and isinstance(node, ast.Call)
                      and isinstance(node.func, ast.Name) and node.func.id == "_choice" and len(node.args) >= 2):
                    pair = (resolved(node.args[1]), next((resolved(kw.value) for kw in node.keywords
                            if kw.arg in {"action", "operation", "trigger_type"}), None))
                elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == "add" and len(node.args) >= 3):
                    pair = (resolved(node.args[1]), resolved(node.args[2]))
                elif isinstance(node, ast.Dict):
                    fields = {key.value: value for key, value in zip(node.keys, node.values)
                              if isinstance(key, ast.Constant) and isinstance(key.value, str)}
                    parameters = fields.get("parameters")
                    if not isinstance(parameters, ast.Dict):
                        continue
                    field = "trigger_type" if resolved(fields.get("capability")) == "visual.cue" else "action"
                    action_value = next((value for key, value in zip(parameters.keys, parameters.values)
                                         if isinstance(key, ast.Constant) and key.value == field), None)
                    pair = (resolved(fields.get("capability")), resolved(action_value))
                else:
                    continue
                if all(isinstance(value, str) for value in pair):
                    choices[pair].append(self.location(path, symbol, node))
        return dict(choices)


def controller_stages(family: dict, operation: dict, action: str | None) -> dict:
    """Source admission and scenario evidence have different scopes."""
    cap = family["capability_id"]
    read = operation["behavior"] == "read"
    stages = {name: dict.fromkeys(STAGES, UNKNOWN) for name in CONTROLLERS}
    stages["http"].update(read="schema admitted", stage="unavailable", approve="guarded request")
    if family["admission"]["routing"]["kind"] == "registered":
        stages["http"]["execute"] = "registered hook"
    discoverable = family["admission"].get("discovery", {}).get("entries", ())
    if any(entry["action"] == action for entry in discoverable):
        for name in ("local_desktop", "desktop_llm", "http"):
            stages[name]["read"] = "registered discovery entry"
    if cap == "player.business.interact" and action in {"place_commission", "prepare_commission"}:
        stages["local_desktop"].update(read="scenario", stage="scenario", approve="scenario", execute="scenario")
        stages["desktop_llm"].update(
            read="scripted scenario", stage="scripted scenario",
            approve="local review", execute="local engine",
        )
        if action == "place_commission":
            stages["local_desktop"]["suggest"] = "deterministic ranking scenario"
            stages["desktop_llm"]["suggest"] = "deterministic ranking scenario"
    if cap == "player.discovery.interact" and action == "actions":
        stages["http"]["read"] = "scenario"
    if cap == "actor.move":
        stages["http"].update(read="text plan", suggest="text plan", execute="HTTP travel scenario")
        stages["local_desktop"].update(read="quoted routes", suggest="ranked pace scenario",
                                       approve="local review scenario", execute="paid travel scenario")
        stages["desktop_llm"].update(read="scripted travel search", suggest="scripted travel search",
                                     stage="scripted toll proposal", approve="local review", execute="local engine")
    if cap == "institutions.interact":
        if action in {"work_offers", "work_shift", "resume_work_shift"}:
            stages["local_desktop"].update(read="desktop session scenario", execute="desktop session scenario")
        if action == "resume_work_shift":
            stages["local_desktop"]["suggest"] = "earned pay search scenario"
            stages["desktop_llm"].update(read="scripted pay search", suggest="scripted pay search")
    if cap == "combat.next":
        stages["http"].update(read="scenario", approve="scenario", execute="scenario")
    if cap == "player.wilderness.interact" and action == "forage":
        stages["http"].update(approve="scenario", execute="scenario")
    if (cap, action) in ADDITIONAL_HTTP_SCENARIOS:
        stages["http"].update(read="scenario", execute="scenario")
        if not read:
            stages["http"]["approve"] = "scenario"
    if read:
        stages["http"]["approve"] = "read route"
        if stages["http"]["execute"] != "scenario":
            stages["http"]["execute"] = "read route"
    # These stages belong to the local Proposals view after a bridge request.
    for stage in ("approve", "execute"):
        if stages["desktop_llm"][stage] == UNKNOWN:
            stages["desktop_llm"][stage] = "unavailable in bridge"
    if cap == "world.advance":
        stages["watch"].update(dict.fromkeys(STAGES, "bounded wait scenario"))
        stages["local_desktop"].update(suggest="direct Play scenario", stage="direct Play scenario", approve="direct Play scenario",
                                       execute="direct Play scenario")
        stages["desktop_llm"].update(read="scripted stale receipt", stage="scripted local proposal")
    else:
        stages["watch"].update(dict.fromkeys(STAGES, "outside Watch scope"))
    return stages


def action_path(family: dict, operation: dict, evidence: SourceEvidence, provider) -> dict:
    cap = family["capability_id"]
    action = operation["dispatch"].get("action") or operation["dispatch"].get("operation")
    read = family["mode"] == "READ" or action in READ_OPERATIONS.get(cap, "").split()
    operation.update({
        "purpose": f"{operation['label'].replace('_', ' ').capitalize()} within {cap}."
        if action else family["purpose"],
        "behavior": "read" if read else "provider resolves outcome",
        "runtime_evidence": UNKNOWN,
    })
    declared_time = family["time"] or {}
    timing_terms = operation_time(declared_time, operation["dispatch"])
    trace = {
        "evidence_scope": "Family declarations and exact input branch. Operation-specific conditions need a trace.",
        "eligible_actors": family["eligible_actors"],
        "visible_target": UNKNOWN,
        "knowledge": UNKNOWN,
        "consent_and_authority": UNKNOWN,
        "physical_requirements": UNKNOWN,
        "cost_owner": UNKNOWN,
        "time_owner": timing_terms.get("application", UNKNOWN),
        "time_terms": timing_terms or UNKNOWN,
        "executor": family["executor"],
        "state_changes": UNKNOWN,
        "events": UNKNOWN,
        "consumers": {},
        "test_receipts": [],
    }
    if cap == "space.route":
        targets = {
            "travel": "preview_actor_travel",
            "map": "WorldSystemsKernel.find_path or WorldEngine.world_systems_dispatch",
        }
        operation_mode = operation["dispatch"].get("mode")
        trace["executor"] = {**trace["executor"], "target": targets.get(operation_mode, UNKNOWN)}
    if cap == "economy.interact":
        target = "personal_finance.finance" if action in FINANCE_ACTIONS else "WorldEngine.economy_dispatch (interact)"
        trace["executor"] = {**trace["executor"], "target": target}
    if cap == "actor.move":
        trace.update({
            "evidence_scope": "Desktop toll scenario, scripted bridge and in-process HTTP. Generated work trip tested separately.",
            "visible_target": "An accessible exit. Search uses the displayed place name and the specified pace.",
            "knowledge": "Use a current visible route. Resolve name collisions before selecting a destination.",
            "consent_and_authority": "Player selects the controlled character's offer and accepts the exact quoted toll and fare.",
            "physical_requirements": "A reachable route, permitted mode, current access and available travel resources.",
            "time_owner": "Journey terms quote minutes. Movement applies elapsed travel and rechecks the route before arrival.",
            "cost_owner": "Travel settlement checks the character's funds. In the toll example the destination received 2 gp.",
            "state_changes": "The character reached North Gate in 45 minutes at a cost of 2 gp. Repeating approval did not charge again.",
            "events": "Movement records the change of location. Character arrival updates observations and checks companion following.",
            "test_receipts": [
                "tests/test_c2_travel_language.py::test_typing_a_faster_pace_quotes_then_charges_once",
                "tests/test_public_proposal_execution.py::test_http_text_plan_discovery_and_travel_execute_without_guessed_verbs",
                _NEARBY,
            ],
        })
    elif cap == "player.business.interact" and action in COMMISSION_TRACE:
        operation["purpose"] = COMMISSION_TRACE[action].split(". ", 1)[0] + "."
        trace.update({
            "evidence_scope": "Workshop scenario. Later stages have narrower controller coverage than placement and preparation.",
            "state_changes": COMMISSION_TRACE[action],
            "source": "world_engine/commissions.py",
            "visible_target": "The current public offer, bound order or pending delivery for the controlled customer.",
            "knowledge": "Use the current public offer and exact returned quantity, destination and terms.",
            "consent_and_authority": "The bound customer must have the current order or commissioned offer. Supervised work uses current worker eligibility.",
            "physical_requirements": "The provider rechecks stage status and the applicable customer location, worker, stock or route.",
            "cost_owner": "The customer pays the workshop under the quoted terms. The workshop pays the worker for completed labor.",
            "time_owner": "Commission provider, through the existing simulation clock for preparation and finishing.",
            "events": "An actor-scoped workshop_commission event records the order's new status.",
            "receipt": f"{MASTER}#c1--connect-player-actions-to-existing-mechanics",
            "test_receipts": [COMMISSION_CANCEL_TEST if action == "cancel_commission" else COMMISSION_TEST],
        })
        if action in {"place_commission", "prepare_commission"}:
            trace["test_receipts"].append(DESKTOP_COMMISSION_TEST)
        if action == "place_commission":
            trace["test_receipts"].append(BRIDGE_COMMISSION_TEST)
            trace.update(cost_owner="No charge at placement.", time_owner="Commission provider. Placement takes zero minutes.")
    elif cap == "world.advance":
        trace.update({
            "evidence_scope": "Copied-save Watch comparison and direct Play from the local window. Both cover a wait without an activity ID.",
            "visible_target": "The currently bound save clock and the controlled character's visible scene.",
            "knowledge": "The current scene supplies the wait option and its save binding.",
            "consent_and_authority": "Take action confirms the chosen wait in Play. Start Watch separately confirms bounded waits and checks the save binding, combat and pending proposals.",
            "physical_requirements": "The save must permit waiting at initiation and between waits.",
            "time_owner": "The simulation scheduler advances the requested interval up to an interruption or limit.",
            "state_changes": "Advance time and apply scheduled changes. The witnessed scene includes resource regrowth and an alarm.",
            "test_receipts": [WATCH_TEST, DIRECT_PLAY_TEST],
        })
    elif cap == "player.discovery.interact" and action == "actions":
        trace.update({
            "evidence_scope": "HTTP target filtering, ambiguity and former option bounds in a crowded market.",
            "visible_target": "Current actor-scoped public choices matching the selected capability and filters.",
            "knowledge": "Current public knowledge governs the returned choices.",
            "state_changes": "Read actor-scoped choices.",
            "test_receipts": [DISCOVERY_TEST],
        })
    elif cap == "combat.next":
        trace.update({
            "evidence_scope": "In-process HTTP resume, discovery and execution using the returned public combat reference.",
            "visible_target": "The controlled character's active combat.",
            "knowledge": "Use the combat choice returned during resume discovery.",
            "consent_and_authority": "The HTTP caller submits the offered choice. The engine binds it to the controlled character.",
            "physical_requirements": "The character must be in the active encounter.",
            "state_changes": "Advance the encounter round or turn position and apply any bounded NPC response.",
            "test_receipts": [COMBAT_TEST],
        })
    elif cap == "player.wilderness.interact" and action == "forage":
        trace.update({
            "evidence_scope": "In-process HTTP forage, replay and exhausted-stock refresh for the same visible resource.",
            "visible_target": "A resource exposed by the current public wilderness observation.",
            "knowledge": "Use the returned discovery ID, allowed method and available quantity.",
            "consent_and_authority": "The HTTP caller uses the controlled character and an actor-scoped discovery.",
            "physical_requirements": "The resource must still be reachable and have available stock.",
            "time_owner": "Provider. The witnessed forage advances 60 minutes.",
            "state_changes": "Transfer gathered stock to the character. A replay leaves quantities unchanged.",
            "test_receipts": [FORAGE_TEST],
        })
    elif cap == "institutions.interact" and (employment := employment_trace(action)):
        operation["purpose"] = employment.pop("purpose")
        trace.update(employment)
    elif scenario := ADDITIONAL_HTTP_SCENARIOS.get((cap, action)):
        trace.update(evidence_scope="In-process HTTP fixture, including actor-bound validation and recorded save effects.",
                     **scenario)
    elif scenario := PUBLIC_ROUTER_SCENARIOS.get((cap, action)):
        trace.update(evidence_scope="Public turn router with an active save and PBEM enforcement. Transport controllers need separate evidence.",
                     **scenario)
    if trace["test_receipts"]:
        operation["runtime_evidence"] = "scoped scenario"
    operation["trace"] = trace
    operation["controller_stages"] = controller_stages(family, operation, action)
    selectors = {key: value for key, value in operation["dispatch"].items() if "." not in key}
    # Several older adapters pass the contract's `action` as a kernel `operation` argument.
    if action is not None:
        selectors.update(action=action, operation=action)
    route = evidence.public_route(provider, cap, selectors)
    choices = evidence.local_choices(cap, operation["dispatch"].get("trigger_type", action))
    if choices and operation["controller_stages"]["local_desktop"]["read"] == UNKNOWN:
        operation["controller_stages"]["local_desktop"]["read"] = "static offer construction"
    if choices:
        menu = operation["controller_stages"]["local_desktop"]
        if menu["stage"] == UNKNOWN:
            menu["stage"] = "preview through published offer"
    facts = evidence.trace_operation(route, selectors, cap)
    trace["consumers"] = {
        name: {
            "traced_stages": [stage for stage, result in stages.items()
                              if result not in {UNKNOWN, "outside Watch scope", "unavailable in bridge", "unavailable"}],
            "source_scope": "operation route; see controller stages and their evidence",
        } if any(result not in {UNKNOWN, "outside Watch scope", "unavailable in bridge", "unavailable"}
                 for result in stages.values()) else UNKNOWN
        for name, stages in operation["controller_stages"].items()
    }
    for field, items in facts.items():
        if trace[field] == UNKNOWN:
            trace[field] = {"status": "partial static evidence", "source_fact_count": len(items)}
    if trace["state_changes"] == UNKNOWN and read:
        trace["state_changes"] = {"status": "declared read", "scope": "Public behavior classification"}
    operation["source_evidence"] = {
        "route": route,
        "local_offer_construction": choices,
        "operation_facts": facts,
        "scenario_tests": [evidence.reference(*receipt.split("::", 1)) for receipt in trace["test_receipts"]],
    }
    operation["open_evidence"] = {
        "trace_fields": [field for field in ("visible_target", "knowledge", "consent_and_authority",
                         "physical_requirements", "cost_owner", "time_owner", "time_terms", "state_changes", "events")
                         if trace[field] == UNKNOWN],
        "partial_trace_fields": [field for field, value in trace.items() if isinstance(value, dict)
                                 and value.get("status") == "partial static evidence"],
        "controller_stages": {name: [stage for stage, result in stages.items() if result == UNKNOWN]
                              for name, stages in operation["controller_stages"].items()
                              if UNKNOWN in stages.values()},
        "runtime_scenario": not bool(trace["test_receipts"]),
    }
    return operation


def build_index(root: Path = ROOT) -> dict[str, Any]:
    audit = build_action_connection_audit()
    if audit["hard_failures"]:
        detail = json.dumps(audit["hard_failures"], sort_keys=True)
        raise ValueError(f"Action connection audit failed: {detail}")
    manifests = {item["capability_id"]: item for item in DEFAULT_CAPABILITIES}
    providers = {provider.capability_id: provider for provider in PUBLIC_ACTION_REGISTRY}
    timing = public_action_time_policy()
    evidence = checklist_evidence(root)
    source_evidence = SourceEvidence(root)
    for file in ("standalone_presentation.py", "standalone_receipts.py", "world_engine/choice_discovery.py",
                 "standalone_civic_terms.py", "standalone_life_terms.py", "standalone_encounter_terms.py"):
        source_evidence.module(file)
    row_families: dict[int, list[str]] = defaultdict(list)
    families = []
    for record in audit["capabilities"]:
        cap = record["capability_id"]
        provider = providers.get(cap)
        manifest = manifests[cap]
        metadata = manifest["metadata"]
        schema = action_input_schema(cap)
        operations = contract_operations(cap, schema)
        rows = CHECKLIST_ROWS.get(cap, ())
        for row in rows:
            row_families[row].append(cap)
        provider_source = provider.executor.__module__.replace(".", "/") + ".py" if provider else "world_engine/turn_router.py"
        source_symbol = provider.executor.__qualname__ if provider else "TurnRouter._execute_capability"
        family = {
            "capability_id": cap,
            "purpose": metadata.get("description") or LEGACY_PURPOSES.get(cap, cap),
            "domain": manifest["engine_domain"],
            "mode": manifest["mode"],
            "admission": record,
            "executor": {
                "source": provider_source,
                "symbol": source_symbol,
                "declared_name": manifest["provider"],
                "target": source_symbol if provider else LEGACY_DISPATCH.get(cap, UNKNOWN),
            },
            "eligible_actors": "Controlled character. Campaign, life state and operation eligibility are checked at runtime."
            if provider else "Public requests with an actor ID bind a character. Actorless access and route-specific eligibility need their own evidence.",
            "knowledge": metadata.get("discovery", UNMEASURED),
            "visible_target": metadata.get("projection", UNMEASURED),
            "consent_and_authority": metadata.get("player_workflow", "Per-operation consent, permissions and ownership require a runtime witness."),
            "physical_requirements": UNMEASURED,
            "combat_availability": metadata.get("combat_availability", UNMEASURED),
            "cost_owner": "The domain controls charges and balances. Operation-specific payer, amount and resource ownership require evidence.",
            "time": timing["registered_capabilities"].get(cap) or timing["baselines"].get(LEGACY_TIME_POLICY_KEYS.get(cap)),
            "time_notes": metadata.get("time", UNMEASURED),
            "declared_write_domains": manifest["writes"],
            "events": "Event writes declared at family scope. Per-operation event and consumer require evidence."
            if "events" in {domain.removesuffix("?") for domain in manifest["writes"]} else UNMEASURED,
            "consumers": {
                "local_desktop_menu_source": LOCAL_CONSUMERS.get(cap),
                "desktop_llm": "Schema and staging depend on current published capability and binding. Per-operation discoverability requires a witness.",
                "watch": "Explicitly bound 60-minute wait with no activity ID." if cap == "world.advance" else None,
                "http": "Statically admitted. Campaign settings, actor binding and public guards apply.",
                "autonomous_operator": "Public-operation equivalence requires a runtime witness.",
            },
            "checklist_rows": rows,
            "checklist_crosswalk": "related requirement; see historical evidence and its scope" if rows else UNMEASURED,
            "input_contract": schema,
        }
        if cap == "world.advance":
            family["time"] = {**timing["baselines"]["advance_time"], "application": "simulation"}
            family["time_notes"] = "The player requests a bounded interval. The scheduler owns actual advancement and consequences."
        family["operations"] = [action_path(family, operation, source_evidence, provider) for operation in operations]
        families.append(family)

    authority_sources = [
        "docs/PLAYER_LIFE_MASTER_CHECKLIST.md",
        "scripts/audit_player_action_connections.py",
        "scripts/plan_index.py",
        "world_engine/public_turn_contract.py",
        "world_engine/action_contracts.py",
        "world_engine/public_action_providers.py",
        "world_engine/public_action_registry.py",
        "world_engine/action_time.py",
    ]
    controllers = {
        name: {**controller, "model_by_stage": MODEL_USE[name], "source_by_stage": {
            stage: source_evidence.reference(*entry)
            for stage, entry in CONTROLLER_ENTRY_POINTS.get(name, {}).items()
        }}
        for name, controller in CONTROLLERS.items()
    }
    operations = [operation for family in families for operation in family["operations"]]
    route_counts = defaultdict(int)
    trace_gaps = defaultdict(int)
    partial_fields = defaultdict(int)
    for operation in operations:
        route_counts[operation["source_evidence"]["route"]["kind"]] += 1
        for field in operation["open_evidence"]["trace_fields"]:
            trace_gaps[field] += 1
        for field in operation["open_evidence"]["partial_trace_fields"]:
            partial_fields[field] += 1
    return {
        "schema_version": "WE-ACTION-CONTROLLER-INDEX-1.3",
        "scope": "Developer source index. Campaign availability, target visibility, authorization, feasibility and controller parity need runtime evidence.",
        "authority_sources": authority_sources,
        "working_source_sha256": source_evidence.digests,
        "contract_version": audit["contract_version"],
        "audit_version": audit["audit_version"],
        "summary": {
            **audit["summary"],
            "operation_count": sum(len(family["operations"]) for family in families),
            "operations_with_dynamic_fields": sum(
                bool(operation["dynamic_fields"])
                for family in families for operation in family["operations"]
            ),
            "operations_with_scenario_evidence": sum(
                bool(operation["trace"]["test_receipts"])
                for family in families for operation in family["operations"]
            ),
            "operations_by_static_route": dict(route_counts),
            "operations_with_static_selector_checks": sum(
                bool(route.get("selector_checks") or route.get("authority", {}).get("selector_checks")
                     or any(hook.get("selector_checks") for hook in route.get("hooks", {}).values()))
                for route in (operation["source_evidence"]["route"] for operation in operations)
            ),
            "operations_with_static_local_offers": sum(
                bool(operation["source_evidence"]["local_offer_construction"]) for operation in operations
            ),
            "operations_without_runtime_scenario": sum(operation["open_evidence"]["runtime_scenario"]
                                                        for operation in operations),
            "operations_with_unknown_trace_field": dict(trace_gaps),
            "operations_with_partial_trace_field": dict(partial_fields),
            "linked_checklist_rows": len(row_families),
        },
        "controllers": controllers,
        "families": families,
        "checklist_backlinks": [
            {**evidence[row], "families": caps} for row, caps in sorted(row_families.items())
        ],
    }


def anchor(capability_id: str) -> str:
    return "capability-" + re.sub(r"[^a-z0-9]+", "-", capability_id)


def code_list(values: list[str]) -> str:
    return ", ".join(f"`{value}`" for value in values) if values else "—"


def variant_display(operation: dict) -> str:
    dispatch = operation["dispatch"]
    values_by_field: dict[str, list[Any]] = defaultdict(list)
    for literal in operation["inputs"]["literals"]:
        field = literal["path"]
        if field not in dispatch:
            values_by_field[field].extend(value for value in literal["values"] if value not in values_by_field[field])
    fields = [f"`{field}` ({', '.join(map(str, values))})" for field, values in values_by_field.items()]
    variant_fields = sorted({variant["path"] for variant in operation["inputs"]["variants"] if variant["path"]})
    fields.extend(f"`{field}` schema alternatives" for field in variant_fields if field not in values_by_field)
    return "; ".join(fields) if fields else "—"


def render_markdown(index: dict) -> str:
    summary = index["summary"]
    routes = summary["operations_by_static_route"]
    lines = [
        "# Action and controller index",
        "",
        (f"Generated from the current contracts and providers for the [C2 checklist]({CHECKLIST_C2}). "
        "Run `python -B scripts/action_controller_index.py` to check both files. "
        "Run `python -B scripts/action_controller_index.py --write` to regenerate them."),
        "",
        (f"**{summary['admitted_capability_count']} capability families** and **{summary['operation_count']} operation entries**. "
        f"{summary['registered_capability_count']} families have registered provider hooks. "
        f"{summary['legacy_runtime_witness_required_count']} families use older dispatch routes and require runtime witnesses."),
        "",
        (f"The [developer JSON](action_controller_index.json) links each exact input branch to working source. "
        f"It records {routes.get('registered hook', 0)} registered-hook operations and "
        f"{routes.get('legacy router arm', 0)} legacy-router operations. "
        f"{routes.get(UNKNOWN, 0)} have an unresolved static route. "
        f"{summary['operations_with_static_selector_checks']} entries link to exact selector checks. "
        f"{summary['operations_with_static_local_offers']} link to a literal desktop offer constructor."),
        "",
        (f"{summary['operations_with_scenario_evidence']} entries have scoped test references. "
        f"{summary['operations_without_runtime_scenario']} need an operation-specific runtime scenario. "
        "A source link shows a declaration, possible call, selector check or offer constructor. "
        "A test reference identifies the checked scenario. See the test result for the revision under review."),
        "",
        "## Open operation evidence",
        "",
        ("The developer JSON lists unknown and partially traced fields under `open_evidence`. "
        "Each operation's source facts identify the precise guard, possible write or event and its location. "
        "Replay an admitted operation with visible prerequisites, then check its refusal case, receipt and state effect. "
        "Capture desktop and autonomous handoffs separately where the operation is eligible."),
        "",
        "| Trace field | Unknown | Partial static evidence |",
        "|---|---:|---:|",
        *(f"| {field.replace('_', ' ')} | {summary['operations_with_unknown_trace_field'].get(field, 0)} | "
          f"{summary['operations_with_partial_trace_field'].get(field, 0)} |"
          for field in sorted(summary["operations_with_unknown_trace_field"].keys()
                              | summary["operations_with_partial_trace_field"].keys())),
        "",
        "## Controllers",
        "",
        "| Controller | Read | Suggest | Stage | Approve | Execute | Model use |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, controller in index["controllers"].items():
        label = {"local_desktop": "Local desktop", "desktop_llm": "Desktop LLM", "watch": "Watch", "http": "HTTP",
                 "autonomous_operator": "Autonomous operator"}[name]
        columns = [controller[stage] for stage in ("read", "suggest", "stage", "approve", "execute", "model")]
        lines.append(f"| [{label}](../{controller['source']}) | {' | '.join(columns)} |")

    lines.extend(["", "## Capabilities", "", "| Capability | Operations | Dispatch | Checklist rows |", "|---|---:|---|---|"])
    for family in index["families"]:
        cap = family["capability_id"]
        links = ", ".join(f"[{row}](#checklist-row-{row})" for row in family["checklist_rows"]) or "Unknown"
        lines.append(f"| [`{cap}`](#{anchor(cap)}) | {len(family['operations'])} | {family['admission']['routing']['kind']} | {links} |")

    for family in index["families"]:
        cap = family["capability_id"]
        executor = family["executor"]
        timing = family["time"] or {}
        time_owner = timing.get("application")
        time_note = family["time_notes"]
        local = family["consumers"]["local_desktop_menu_source"]
        menu = f"[Local menu source](../{local})" if local else "Local menu route requires a runtime witness."
        writes = code_list(family["declared_write_domains"])
        lines.extend([
            "", f'<a id="{anchor(cap)}"></a>', f"### `{cap}`", "", family["purpose"], "",
            (f"Executor [`{executor['declared_name']}`](../{executor['source']}). "
            f"Domain `{family['domain']}`. {menu}"),
            family["eligible_actors"],
            (f"Declared writes {writes}. "
            f"{f'Time owner `{time_owner}`. ' if time_owner else ''}"
            f"{time_note if time_note != UNMEASURED else 'Use the action time policy and confirm the outcome in a runtime receipt.'}"),
            "", "| Operation | Required inputs | Optional inputs | Input variants and values | Behavior | Runtime inputs | Source route | Scenario evidence |",
            "|---|---|---|---|---|---|---|---|",
        ])
        for operation in family["operations"]:
            inputs = operation["inputs"]
            route = operation["source_evidence"]["route"]
            source = route["kind"]
            if router := route.get("router"):
                source = f"[{source}](../{router['path']}#L{router['line']})"
            lines.append(
                f"| `{operation['label']}` | {code_list(inputs['required'])} | {code_list(inputs['optional'])} | "
                f"{variant_display(operation)} | {operation['behavior']} | {code_list(operation['dynamic_fields'])} | "
                f"{source} | {operation['runtime_evidence']} |"
            )
        if any(operation["trace"]["test_receipts"] for operation in family["operations"]):
            lines.append("")
        for operation in family["operations"]:
            trace = operation["trace"]
            if trace["test_receipts"]:
                links = []
                for test in operation["source_evidence"]["scenario_tests"]:
                    links.append(f"[{test['symbol']}](../{test['path']}#L{test['line']})")
                if receipt := trace.get("receipt"):
                    links.append(f"[Checklist evidence]({receipt})")
                lines.append(
                    f"- `{operation['action_id']}`. {trace['state_changes']} {trace['evidence_scope']} "
                    + " · ".join(links)
                )

    lines.extend([
        "", "## Checklist backlinks", "",
        ("Each row links back to its related capability sections. The historical status and C0 trace describe the recorded row scope. "
        "Each operation and controller still needs evidence for its own scenario."),
        "", "| Row | Related capabilities | Historical ledger | C0 source and scope |", "|---:|---|---|---|",
    ])
    for row in index["checklist_backlinks"]:
        links = ", ".join(f"[`{cap}`](#{anchor(cap)})" for cap in row["families"])
        lines.append(
            f"| <a id=\"checklist-row-{row['id']}\"></a>[{row['id']}]({row['requirement']}) | {links} | "
            f"[{row['ledger_status']}]({row['receipt']}) | {row['c0_trace']} · {row['c0_scope']} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate Markdown and JSON")
    args = parser.parse_args(argv)
    try:
        index = build_index()
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    outputs = {
        OUTPUT_MD: render_markdown(index),
        OUTPUT_JSON: json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    }
    stale = []
    for relative, contents in outputs.items():
        target = ROOT / relative
        if args.write:
            target.write_text(contents, encoding="utf-8", newline="\n")
        elif not target.is_file() or target.read_text(encoding="utf-8") != contents:
            stale.append(relative.as_posix())
    if stale:
        print(f"Stale action index: {', '.join(stale)}. Run scripts/action_controller_index.py --write.", file=sys.stderr)
        return 1
    summary = index["summary"]
    print(f"Action index has {summary['admitted_capability_count']} families and {summary['operation_count']} operations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
