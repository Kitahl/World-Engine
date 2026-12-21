from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from .action_contracts import (
    ACTION_CONTRACT_VERSION,
    PUBLIC_ACTION_CAPABILITIES,
    action_input_schema,
    validate_action,
)
from .action_errors import ActionContractError, ContextBudgetError
from .action_references import resolve_action_references
from .action_time import (
    MAX_PLAYER_TIME_ADVANCE_MINUTES,
    ActionTimeError,
    active_combat_id,
    plan_action_times,
    replan_route_from_actual,
)
from .activities import ActivityError
from .agency import AgencyKernel
from .context.authorization import authorize_candidate, resolve_principal
from .context.scoring import fixed_point_score
from .pbem import (
    DIRECT_CONSEQUENCE_CAPABILITIES,
    LEGACY_UNSAFE_PUBLIC_CAPABILITIES,
    PBEM_VERSION,
    PLAYER_SAFE_RULE_OPERATIONS,
    PBEMPolicy,
    explicit_step_success,
)
from .player_checks import prepare_player_check
from .public_turn_contract import (
    PUBLIC_TURN_ALIAS_TO_ACTION,
    PUBLIC_TURN_ALIAS_TO_CAPABILITY,
    PUBLIC_TURN_ALLOWED_CAPABILITIES,
    available_public_capabilities_db,
    public_action_discovery_db,
)
from .public_action_providers import PUBLIC_ACTION_REGISTRY
from .quests import QuestRuntimeKernel
from .rules import RulesKernel
from .simulation import SimulationKernel
from .training import TrainingKernel

logger = logging.getLogger(__name__)

# The engine's per-path lock coordinates local threads and processes. The
# advisory file lock is not recursive. Nested context compilation and the
# same thread's turn callbacks must reuse the outer reservation.
_TURN_SCOPE = threading.local()


@contextmanager
def _shared_turn_lock(engine: "WorldEngine"):
    from .engine import _database_init_lock

    path = engine.db_path.resolve()
    key = (os.getpid(), path)
    held = getattr(_TURN_SCOPE, "held", frozenset())
    if key in held:
        yield
        return
    # Use the same sidecar as schema installation. A worker cannot observe
    # half a turn or enter time recovery while the original worker is alive.
    with _database_init_lock(path):
        _TURN_SCOPE.held = held | {key}
        try:
            yield
        finally:
            _TURN_SCOPE.held = held


# Public turns may execute already-authored gameplay rules, but they may not
# author or reconfigure the rules kernel. Keep this guard in the router as
# defense in depth for callers that bypass the HTTP request model.
PUBLIC_RULES_GENERIC_OPERATIONS = PLAYER_SAFE_RULE_OPERATIONS

# Bump when the model-facing read-only context projection changes.  This is
# deliberately separate from execution idempotency: persisted context/plan
# responses are safe to recompile after a projection change, while execution
# records must retain their original replay identity.
CONTEXT_COMPILER_VERSION = "WECC-1.2"

# Detail retrieval is deliberately bounded.  The full semantic catalog remains
# the source of its catalog_hash even when a caller asks for only some schemas.
CAPABILITY_CATALOG_SELECTION_LIMIT = 16

if TYPE_CHECKING:
    from .engine import WorldEngine


TURN_ROUTER_SCHEMA = r"""
CREATE TABLE IF NOT EXISTS we4_capability_manifests (
    campaign_id TEXT NOT NULL,
    capability_id TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('READ','RESOLVED','SIMULATED','NARRATED','AUTHOR')),
    provider TEXT NOT NULL,
    engine_domain TEXT NOT NULL,
    version TEXT NOT NULL,
    requires_json TEXT NOT NULL DEFAULT '[]',
    writes_json TEXT NOT NULL DEFAULT '[]',
    context_tiers_json TEXT NOT NULL DEFAULT '[]',
    input_schema_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 100,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, capability_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_capability_manifests_enabled
    ON we4_capability_manifests(campaign_id, enabled, priority DESC, capability_id);

CREATE TABLE IF NOT EXISTS we4_entities (
    campaign_id TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    source_table TEXT,
    components_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, entity_key),
    UNIQUE(campaign_id, entity_type, entity_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_entities_type
    ON we4_entities(campaign_id, entity_type, status, canonical_name, entity_id);
CREATE INDEX IF NOT EXISTS idx_we4_entities_id
    ON we4_entities(campaign_id, entity_id, entity_type);

CREATE TABLE IF NOT EXISTS we4_relations (
    campaign_id TEXT NOT NULL,
    relation_id TEXT NOT NULL,
    source_key TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    target_key TEXT NOT NULL,
    strength REAL NOT NULL DEFAULT 1,
    directed INTEGER NOT NULL DEFAULT 1,
    valid_from TEXT,
    valid_to TEXT,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, relation_id),
    FOREIGN KEY(campaign_id, source_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id, target_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_relations_source
    ON we4_relations(campaign_id, source_key, relation_type, valid_to);
CREATE INDEX IF NOT EXISTS idx_we4_relations_target
    ON we4_relations(campaign_id, target_key, relation_type, valid_to);

CREATE TABLE IF NOT EXISTS we4_facts (
    campaign_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    subject_key TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_type TEXT NOT NULL DEFAULT 'literal' CHECK(object_type IN ('literal','entity')),
    object_value_json TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 1 CHECK(confidence BETWEEN 0 AND 1),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','disputed','retracted')),
    source_event_id INTEGER,
    valid_from TEXT,
    valid_to TEXT,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, fact_id),
    FOREIGN KEY(campaign_id, subject_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_facts_subject
    ON we4_facts(campaign_id, subject_key, predicate, status);

CREATE TABLE IF NOT EXISTS we4_beliefs (
    campaign_id TEXT NOT NULL,
    believer_key TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    belief_value_json TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.5 CHECK(confidence BETWEEN 0 AND 1),
    source_key TEXT,
    acquired_world_time TEXT NOT NULL,
    last_confirmed_world_time TEXT,
    status TEXT NOT NULL DEFAULT 'believes' CHECK(status IN ('believes','doubts','rejects','unknown')),
    provenance_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, believer_key, fact_id),
    FOREIGN KEY(campaign_id, believer_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id, fact_id) REFERENCES we4_facts(campaign_id, fact_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id, source_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_we4_beliefs_believer
    ON we4_beliefs(campaign_id, believer_key, status, confidence DESC);

CREATE TABLE IF NOT EXISTS we4_information_transfers (
    campaign_id TEXT NOT NULL,
    transfer_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    sender_key TEXT,
    receiver_key TEXT NOT NULL,
    world_time TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT 'speech',
    credibility REAL NOT NULL DEFAULT 1 CHECK(credibility BETWEEN 0 AND 1),
    distortion REAL NOT NULL DEFAULT 0 CHECK(distortion BETWEEN 0 AND 1),
    parent_transfer_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, transfer_id),
    FOREIGN KEY(campaign_id, fact_id) REFERENCES we4_facts(campaign_id, fact_id) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id, sender_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE SET NULL,
    FOREIGN KEY(campaign_id, receiver_key) REFERENCES we4_entities(campaign_id, entity_key) ON DELETE CASCADE,
    FOREIGN KEY(campaign_id, parent_transfer_id) REFERENCES we4_information_transfers(campaign_id, transfer_id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_we4_information_transfers_receiver
    ON we4_information_transfers(campaign_id, receiver_key, world_time DESC);
CREATE INDEX IF NOT EXISTS idx_we4_information_transfers_fact
    ON we4_information_transfers(campaign_id, fact_id, world_time, transfer_id);

CREATE TABLE IF NOT EXISTS we4_context_compilations (
    campaign_id TEXT NOT NULL,
    compilation_id TEXT NOT NULL,
    turn_id TEXT,
    actor_key TEXT,
    location_id TEXT,
    requested_capabilities_json TEXT NOT NULL DEFAULT '[]',
    budget_chars INTEGER NOT NULL,
    used_chars INTEGER NOT NULL,
    estimated_tokens INTEGER NOT NULL,
    included_json TEXT NOT NULL DEFAULT '[]',
    omitted_json TEXT NOT NULL DEFAULT '[]',
    digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, compilation_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_context_compilations_turn
    ON we4_context_compilations(campaign_id, turn_id, created_at DESC);

CREATE TABLE IF NOT EXISTS we4_turn_records (
    campaign_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    actor_key TEXT,
    expected_revision INTEGER,
    revision_before INTEGER,
    revision_after INTEGER,
    raw_player_text TEXT NOT NULL DEFAULT '',
    intents_json TEXT NOT NULL DEFAULT '[]',
    capability_plan_json TEXT NOT NULL DEFAULT '[]',
    context_digest TEXT,
    result_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','planned','completed','partial_failed','failed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, turn_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_turn_records_campaign
    ON we4_turn_records(campaign_id, created_at DESC, turn_id);

-- The provider action and router-owned time charge intentionally commit in
-- separate transactions.  This durable receipt makes the narrow recovery
-- window idempotent without ever re-running the provider action.
CREATE TABLE IF NOT EXISTS we4_router_time_recovery_receipts (
    campaign_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    intent_id TEXT NOT NULL,
    planned_minutes INTEGER NOT NULL CHECK(planned_minutes > 0),
    world_time_before TEXT NOT NULL,
    world_time_after TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','charging','applied')),
    claim_token TEXT,
    claimed_at TEXT,
    applied_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, turn_id, intent_id),
    FOREIGN KEY(campaign_id, turn_id)
        REFERENCES we4_turn_records(campaign_id, turn_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_we4_router_time_recovery_pending
    ON we4_router_time_recovery_receipts(campaign_id, state, updated_at);

-- Schema 14: authorization-first epistemic claim store and compiler receipts.
CREATE TABLE IF NOT EXISTS knowledge_claims (
    campaign_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    subject_key TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_json TEXT NOT NULL,
    authority TEXT NOT NULL CHECK(authority IN ('WORLD_TRUTH','PLAYER_KNOWLEDGE','NPC_BELIEF','NPC_MEMORY','RUMOR','GM_SECRET')),
    principal_scope_type TEXT NOT NULL DEFAULT 'WORLD' CHECK(principal_scope_type IN ('WORLD','PLAYER','ENTITY','GM')),
    principal_kind TEXT,
    principal_id TEXT,
    valid_from TEXT,
    valid_until TEXT,
    learned_revision INTEGER NOT NULL DEFAULT 0,
    superseded_revision INTEGER,
    source_event_id INTEGER,
    confidence REAL NOT NULL DEFAULT 1 CHECK(confidence BETWEEN 0 AND 1),
    sensitivity TEXT NOT NULL DEFAULT 'NORMAL' CHECK(sensitivity IN ('NORMAL','PRIVATE','SECRET')),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','disputed','retracted')),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, claim_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_knowledge_claims_lookup
    ON knowledge_claims(campaign_id, subject_key, predicate, status, superseded_revision);
CREATE INDEX IF NOT EXISTS idx_knowledge_claims_principal
    ON knowledge_claims(campaign_id, principal_scope_type, principal_kind, principal_id, sensitivity);

CREATE TABLE IF NOT EXISTS context_compile_receipts (
    campaign_id TEXT NOT NULL,
    compile_id TEXT NOT NULL,
    compiler_version TEXT NOT NULL,
    snapshot_revision INTEGER NOT NULL,
    index_revision INTEGER NOT NULL,
    plan_hash TEXT NOT NULL,
    principal_json TEXT NOT NULL,
    requested_budget INTEGER NOT NULL,
    usable_budget INTEGER NOT NULL,
    used_chars INTEGER NOT NULL,
    compile_hash TEXT NOT NULL,
    counts_json TEXT NOT NULL,
    timing_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(campaign_id, compile_id),
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS context_compile_items (
    campaign_id TEXT NOT NULL,
    compile_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    source_revision INTEGER NOT NULL DEFAULT 0,
    authorized INTEGER NOT NULL,
    included INTEGER NOT NULL,
    tier TEXT NOT NULL,
    kind TEXT NOT NULL,
    fixed_point_score INTEGER NOT NULL DEFAULT 0,
    char_count INTEGER NOT NULL DEFAULT 0,
    exclusion_reason TEXT,
    dependencies_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY(campaign_id, compile_id, candidate_id),
    FOREIGN KEY(campaign_id, compile_id) REFERENCES context_compile_receipts(campaign_id, compile_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS context_index_state (
    campaign_id TEXT PRIMARY KEY,
    campaign_revision INTEGER NOT NULL DEFAULT 0,
    fts_revision INTEGER NOT NULL DEFAULT 0,
    vector_revision INTEGER NOT NULL DEFAULT 0,
    embedding_model TEXT,
    embedding_version TEXT,
    embedding_checksum TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
    campaign_id UNINDEXED, event_id UNINDEXED, revision UNINDEXED, event_type, summary, region, actor_id
);
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    campaign_id UNINDEXED, claim_id UNINDEXED, subject_key, predicate, object_text
);
CREATE VIRTUAL TABLE IF NOT EXISTS world_bible_fts USING fts5(
    campaign_id UNINDEXED, canon_version UNINDEXED, text
);
"""


CAPABILITY_MODES = {"READ", "RESOLVED", "SIMULATED", "NARRATED", "AUTHOR"}
ENTITY_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
PREDICATE_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,79}$")
RELATION_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,79}$")


# These manifests reuse the existing v3.9.x kernels rather than replacing them.
DEFAULT_CAPABILITIES: tuple[dict[str, Any], ...] = (
    {
        "capability_id": "context.compile", "mode": "READ", "provider": "turn_router",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["campaign", "intent", "actor?", "location?"], "writes": ["context_compilation"],
        "context_tiers": ["HOT", "WARM", "COLD", "ARCHIVE"], "priority": 1000,
        "metadata": {"foundation": 8, "description": "Budgeted deterministic context packet with activation inspector."},
    },
    {
        "capability_id": "entity.graph.read", "mode": "READ", "provider": "turn_router",
        "engine_domain": "we4_relationship_graph", "version": "4.0.0",
        "requires": ["entity_ref?"], "writes": [], "context_tiers": ["HOT", "WARM"], "priority": 970,
        "metadata": {"foundation": 1},
    },
    {
        "capability_id": "entity.relation.write", "mode": "RESOLVED", "provider": "turn_router",
        "engine_domain": "we4_relationship_graph", "version": "4.0.0",
        "requires": ["source", "relation_type", "target"], "writes": ["we4_relations"],
        "context_tiers": ["HOT", "WARM"], "priority": 900, "metadata": {"foundation": 1},
    },
    {
        "capability_id": "knowledge.read", "mode": "READ", "provider": "turn_router",
        "engine_domain": "agent_knowledge", "version": "4.0.0",
        "requires": ["believer?", "subject?"], "writes": [], "context_tiers": ["HOT", "WARM", "ARCHIVE"],
        "priority": 960, "metadata": {"foundation": 7},
    },
    {
        "capability_id": "knowledge.fact.assert", "mode": "RESOLVED", "provider": "turn_router",
        "engine_domain": "agent_knowledge", "version": "4.0.0",
        "requires": ["subject", "predicate", "object_value"], "writes": ["we4_facts"],
        "context_tiers": ["HOT", "WARM"], "priority": 900, "metadata": {"foundation": 7},
    },
    {
        "capability_id": "knowledge.belief.set", "mode": "RESOLVED", "provider": "turn_router",
        "engine_domain": "agent_knowledge", "version": "4.0.0",
        "requires": ["believer", "fact_id"], "writes": ["we4_beliefs"],
        "context_tiers": ["HOT", "WARM"], "priority": 900, "metadata": {"foundation": 7},
    },
    {
        "capability_id": "knowledge.transfer", "mode": "RESOLVED", "provider": "turn_router",
        "engine_domain": "agent_knowledge", "version": "4.0.0",
        "requires": ["fact_id", "receiver", "sender?"],
        "writes": ["we4_information_transfers", "we4_beliefs"],
        "context_tiers": ["HOT", "WARM", "ARCHIVE"], "priority": 890,
        "metadata": {"foundation": 7, "description": "Traceable information transfer and rumor genealogy."},
    },
    {
        "capability_id": "actor.move", "mode": "RESOLVED", "provider": "engine.move_actor",
        "engine_domain": "space_geography", "version": "4.0.0",
        "requires": ["destination"], "writes": ["actor.location", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 850, "metadata": {"foundation": 2},
    },
    {
        "capability_id": "space.route", "mode": "READ", "provider": "world_systems.find_path",
        "engine_domain": "space_geography", "version": "5.7.0",
        "requires": [], "writes": [], "context_tiers": ["HOT", "WARM"],
        "priority": 850, "metadata": {
            "foundation": 2,
            "description": "Read-only routing: mode=map uses start/goal map points; mode=travel previews the actual character's canonical route to a known destination. Conditional fields are defined by input_schema.",
            "travel_provider": "spatial.preview_actor_travel",
        },
    },
    {
        "capability_id": "rules.check", "mode": "RESOLVED", "provider": "engine.resolve_check",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["ability?", "skill?", "dc?", "pbem_fpc?"], "writes": ["rng_ledger"],
        "context_tiers": ["HOT"], "priority": 860,
        "metadata": {
            "foundation": 8,
            "public_parameters": {
                "preferred": "ability or skill; modifier is derived from the controlled actor",
                "dc": {"type": "integer", "minimum": 1, "maximum": 30, "default_with_ability_or_skill": 10},
                "fpc": "separate constrained-check policy; severity determines DC, never arbitrary success",
            },
        },
    },
    {
        "capability_id": "rules.attack", "mode": "RESOLVED", "provider": "engine.resolve_attack",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["attacker", "target", "attack_bonus", "damage_expression"],
        "writes": ["hp", "effects", "resources", "events"], "context_tiers": ["HOT"],
        "priority": 870, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "rules.generic", "mode": "RESOLVED", "provider": "engine.rules_dispatch",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["operation", "payload?"], "writes": ["rules_state", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 840, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "actor.condition", "mode": "RESOLVED", "provider": "engine.set_condition",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["actor", "condition", "active"], "writes": ["conditions", "events"],
        "context_tiers": ["HOT"], "priority": 830, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "actor.resources", "mode": "RESOLVED", "provider": "engine.update_character_resources",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["character_id"], "writes": ["resources", "inventory", "events"],
        "context_tiers": ["HOT"], "priority": 820, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "social.relationship.adjust", "mode": "RESOLVED", "provider": "engine.adjust_relationship",
        "engine_domain": "we4_relationship_graph", "version": "4.0.0",
        "requires": ["source_id", "target_id"], "writes": ["relationships", "relationship_events", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 820, "metadata": {"foundation": 1},
    },
    {
        "capability_id": "npc.state.update", "mode": "RESOLVED", "provider": "engine.update_npc_state",
        "engine_domain": "agent_planning_knowledge", "version": "4.0.0",
        "requires": ["npc_id"], "writes": ["npc_state", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 810, "metadata": {"foundation": 7},
    },
    {
        "capability_id": "npc.dialogue.context", "mode": "RESOLVED", "provider": "context_compiler",
        "engine_domain": "agent_planning_knowledge", "version": "4.0.0",
        "requires": ["npc_id", "topic?"], "writes": ["events"], "context_tiers": ["HOT", "WARM", "ARCHIVE"],
        "priority": 900, "metadata": {
            "foundation": 7,
            "description": "Facts for model-authored natural dialogue; no hidden chain of thought.",
            "target": "npc_id of a living, available NPC at the controlled character's current location",
            "example_parameters": {"npc_id": "use_a_local_npc_id", "topic": "Ask about local work"},
        },
    },
    {
        "capability_id": "npc.plan", "mode": "RESOLVED", "provider": "npc_life.plan",
        "engine_domain": "agent_planning_knowledge", "version": "4.0.0",
        "requires": ["start", "goal", "actions"], "writes": [], "context_tiers": ["HOT", "WARM"],
        "priority": 800, "metadata": {"foundation": 7},
    },
    {
        "capability_id": "faction.adjust", "mode": "RESOLVED", "provider": "engine.adjust_faction",
        "engine_domain": "politics_law_warfare", "version": "4.0.0",
        "requires": ["faction_id"], "writes": ["faction_state", "events"],
        "context_tiers": ["HOT", "WARM", "COLD"], "priority": 800, "metadata": {"foundation": 5},
    },
    {
        "capability_id": "quest.update", "mode": "RESOLVED", "provider": "engine.upsert_quest",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["quest_id", "title"], "writes": ["quests", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 800, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "world.state.set", "mode": "RESOLVED", "provider": "engine.set_world_state",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["scope_type", "scope_id", "state_key", "value"],
        "writes": ["world_state", "events"], "context_tiers": ["HOT", "WARM", "COLD"],
        "priority": 790, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "environment.interact", "mode": "RESOLVED", "provider": "environment.interact",
        "engine_domain": "ecology_environment", "version": "4.5.0",
        "requires": ["action", "target", "source?"],
        "writes": ["environment_targets", "environment_effects", "world_state", "terrain?", "events"],
        "context_tiers": ["HOT", "WARM", "COLD"], "priority": 895,
        "metadata": {
            "foundation": 3,
            "description": "Actor-local, server-derived physical interaction with sparse authoritative environmental state.",
            "actions": ["inspect", "ignite", "extinguish", "douse"],
            "target": {
                "type": "object",
                "canonical_locator_variants": {
                    "location": ["type", "id"],
                    "tile": ["type", "map_id", "x", "y", "z?"],
                    "scene_feature": ["type", "scene_id", "id"],
                    "actor": ["type", "actor_kind", "actor_id"],
                },
                "restriction": "Existing local locator only; no material, state or outcome overrides",
            },
            "example_parameters": {"action": "inspect", "target": {"type": "location", "id": "use_current_location_id"}},
            "source": "Ignition/extinguishing require a permitted available source; inspection does not.",
        },
    },
    {
        "capability_id": "economy.interact", "mode": "RESOLVED", "provider": "economy.interact",
        "engine_domain": "economy_production_logistics", "version": "4.7.0",
        "requires": ["action", "market_id?", "item_id?", "qty?", "obligation_id?"],
        "writes": ["inventories?", "owner_balances?", "economy_transactions?", "events?"],
        "context_tiers": ["HOT", "WARM", "COLD"], "priority": 894,
        "metadata": {
            "foundation": 4,
            "description": "Actor-bound finite-stock market interaction with server-derived idempotency.",
            "actions": ["inspect", "browse", "market", "quote", "buy", "sell", "barter",
                        "finances", "borrow", "lend", "repay", "collect", "pay_tax"],
            "conditional_required": {"quote": ["item_id"], "buy": ["item_id"], "sell": ["item_id"], "barter": ["item_id", "offer_item_id", "offer_qty"]},
            "market_id": "Existing active public market at the actor's location",
            "qty": {"default": 1, "exclusive_minimum": 0, "maximum": 1000000000000},
            "read_actions": ["inspect", "browse", "market", "quote", "finances"],
        },
    },
    {
        "capability_id": "population.inspect", "mode": "READ", "provider": "population.public_snapshot",
        "engine_domain": "population_lifecycle_settlement", "version": "4.7.0",
        "requires": ["location_id?"], "writes": [],
        "context_tiers": ["HOT", "WARM", "COLD"], "priority": 893,
        "metadata": {"foundation": 3, "description": "Read-only aggregate population and settlement inspection, restricted to the actor-local location."},
    },
    {
        "capability_id": "world.event.commit", "mode": "RESOLVED", "provider": "engine.commit_event",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["event_type", "summary"], "writes": ["events"],
        "context_tiers": ["HOT", "WARM", "ARCHIVE"], "priority": 790, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "world.advance", "mode": "SIMULATED", "provider": "engine.advance_world",
        "engine_domain": "population_economy_politics_ecology", "version": "4.0.0",
        "requires": ["minutes"], "writes": ["world_time", "simulation_state", "events"],
        "context_tiers": ["HOT", "WARM", "COLD"], "priority": 880,
        "metadata": {"foundations": [3, 4, 5, 6, 7, 8]},
    },
    {
        "capability_id": "combat.start", "mode": "RESOLVED", "provider": "engine.start_combat",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["combat_id", "location", "participants"], "writes": ["combat", "rng_ledger", "events"],
        "context_tiers": ["HOT"], "priority": 880, "metadata": {"foundation": 8, "player_workflow": "The controlled character and 1..8 local NPC opponents; the server adds consenting combat companions and stages missing tactical positions."},
    },
    {
        "capability_id": "combat.next", "mode": "RESOLVED", "provider": "engine.next_turn",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["combat_id"], "writes": ["combat", "effects", "death_saves", "events"],
        "context_tiers": ["HOT"], "priority": 880, "metadata": {"foundation": 8, "player_workflow": "End the controlled character's turn and resolve bounded server-owned NPC turns until your next turn or terminal combat. Inspect npc_responses; never invent actions for an unsupported configuration."},
    },
    {
        "capability_id": "combat.end", "mode": "RESOLVED", "provider": "engine.end_combat",
        "engine_domain": "rules", "version": "4.0.0",
        "requires": ["combat_id"], "writes": ["combat", "scene", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 870, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "progression.manage", "mode": "RESOLVED", "provider": "world_systems.progression",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["operation", "payload"], "writes": ["progression", "rewards", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 830, "metadata": {"foundation": 8},
    },
    {
        "capability_id": "author.content", "mode": "AUTHOR", "provider": "authoring_kernel",
        "engine_domain": "state_event_memory", "version": "4.0.0",
        "requires": ["action"], "writes": ["staging", "validated_content", "canon"],
        "context_tiers": ["HOT", "WARM", "COLD", "ARCHIVE"], "priority": 700,
        "metadata": {"foundation": 8, "pipeline": ["stage", "validate", "dry_run", "promote"]},
    },
    {
        "capability_id": "narrative.manage", "mode": "AUTHOR", "provider": "narrative_kernel",
        "engine_domain": "presentation", "version": "4.5.0",
        "requires": ["operation", "payload?"],
        "writes": ["narrative_config?", "voice_profile?", "storylet?", "motif?", "quality_receipt?", "semantic_dialogue_state?"],
        "context_tiers": ["HOT", "WARM", "ARCHIVE"], "priority": 520,
        "metadata": {
            "description": "Typed narrative director, semantic dialogue plan, voice/motif compiler, render packet and deterministic quality gate.",
            "authority_boundary": "Presentation only; never resolves or overwrites mechanics/world truth.",
            "migration_modes": ["off", "shadow", "compare", "enforce"],
        },
    },
    {
        "capability_id": "visual.cue", "mode": "NARRATED", "provider": "engine.build_image_cue",
        "engine_domain": "presentation", "version": "4.0.0",
        "requires": ["trigger_type"], "writes": ["image_generation_record?"],
        "context_tiers": ["HOT", "WARM"], "priority": 500,
        "metadata": {"description": "Presentation directive only; never mechanical authority."},
    },
    {
        "capability_id": "player.interact", "mode": "SIMULATED",
        "provider": "player.interact", "engine_domain": "local_interactions", "version": "5.7.0",
        "requires": ["action"], "writes": ["inventories", "balances", "events", "world_time"],
        "context_tiers": ["HOT", "WARM"], "priority": 894,
        "metadata": {
            "description": "Local social interactions, authored lodging, and explicitly public reachable scene objects. Server owns outcomes, inventory, state and costs.",
            "discovery": "action=options is read-only and returns current local people, lodging terms and public reachable object affordances; use exact returned IDs.",
            "time": "server-authored exact duration; caller estimates forbidden",
        },
    },
    {
        "capability_id": "equipment.interact", "mode": "SIMULATED",
        "provider": "equipment.interact", "engine_domain": "rules_inventory", "version": "5.7.0",
        "requires": ["action"], "writes": ["inventories", "equipment_units", "equipment_maintenance_jobs", "rules", "events"],
        "context_tiers": ["HOT", "WARM"], "priority": 893,
        "metadata": {
            "description": "Inspect owned item options, equip, unequip or execute an authored physical-item action. The server owns compatibility, quantities and effects.",
            "discovery": "Use action=snapshot for actor-owned compatible items and exact use_action names.",
            "time": "snapshot is read-only; out-of-combat changes/use follow bounded activity time; combat use follows Rules action economy",
        },
    },
    {
        "capability_id": "agency.affordance.execute", "mode": "SIMULATED",
        "provider": "agency.public_affordance",
        "engine_domain": "agent_planning_knowledge", "version": "5.6.0",
        "requires": ["affordance_id"],
        "writes": ["world_state", "events", "world_time"],
        "context_tiers": ["HOT", "WARM"], "priority": 892,
        "metadata": {
            "description": "Actor-bound activation of a local authored investigation affordance.",
            "execution_profile": "procedural_investigation_v1",
            "allowed_effect_ops": ["world_state.set"],
            "parameters": {
                "required": ["affordance_id"],
                "affordance_id": "use an ID returned by agency.available_affordances",
            },
            "time": "exact ceil(stored operator cost_hours * 60); caller estimates are forbidden",
        },
    },
) + tuple(provider.manifest() for provider in PUBLIC_ACTION_REGISTRY)

# The stored/public schema is generated from the same executable definition
# used at admission. Trusted-only manifests retain their historical schema.
DEFAULT_CAPABILITIES = tuple(
    {
        **manifest,
        "input_schema": action_input_schema(manifest["capability_id"]),
    }
    if manifest["capability_id"] in PUBLIC_ACTION_CAPABILITIES
    else manifest
    for manifest in DEFAULT_CAPABILITIES
)



INTENT_ALIASES: dict[str, str] = {
    "affordance": "agency.affordance.execute",
    "equipment": "equipment.interact",
    "observe": "context.compile",
    "look": "context.compile",
    "inspect": "context.compile",
    "read_context": "context.compile",
    "interact": "npc.dialogue.context",
    "talk": "npc.dialogue.context",
    "dialogue": "npc.dialogue.context",
    "move": "actor.move",
    "travel": "actor.move",
    "route": "space.route",
    "check": "rules.check",
    "attack": "rules.attack",
    "rules": "rules.generic",
    "condition": "actor.condition",
    "resources": "actor.resources",
    "relationship": "social.relationship.adjust",
    "npc_state": "npc.state.update",
    "npc_plan": "npc.plan",
    "faction": "faction.adjust",
    "quest": "quest.update",
    "world_state": "world.state.set",
    "environment": "environment.interact",
    "ignite": "environment.interact",
    "extinguish": "environment.interact",
    "douse": "environment.interact",
    "economy": "economy.interact",
    "market": "economy.interact",
    "shop": "economy.interact",
    "trade": "economy.interact",
    "buy": "economy.interact",
    "sell": "economy.interact",
    "quote": "economy.interact",
    "barter": "economy.interact",
    "population": "population.inspect",
    "settlement": "population.inspect",
    "census": "population.inspect",
    "demography": "population.inspect",
    "community": "population.inspect",
    "event": "world.event.commit",
    "advance_time": "world.advance",
    "combat_start": "combat.start",
    "combat_next": "combat.next",
    "combat_end": "combat.end",
    "progression": "progression.manage",
    "author": "author.content",
    "relation": "entity.relation.write",
    "fact": "knowledge.fact.assert",
    "belief": "knowledge.belief.set",
    "inform": "knowledge.transfer",
    "knowledge": "knowledge.read",
    "graph": "entity.graph.read",
    "image": "visual.cue",
    "narrative": "narrative.manage",
    "prose": "narrative.manage",
    "institutions": "institutions.interact",
}


TIER_ORDER = {"HOT": 0, "WARM": 1, "COLD": 2, "ARCHIVE": 3}
MUTATING_MODES = {"RESOLVED", "SIMULATED", "AUTHOR"}
def _public_step_error(exc: Exception) -> dict[str, Any]:
    """Map failures to stable public codes without reflecting exception text."""
    if isinstance(exc, ActionContractError):
        return exc.public_detail()
    from .player_wilderness import WildernessError
    if isinstance(exc, WildernessError) and exc.code == "WILDERNESS_STOCK_UNAVAILABLE":
        # Only reached after an actor-owned, local discovery has been resolved.
        # Do not report whether the node disappeared or the amount changed.
        return ActionContractError("WILDERNESS_STOCK_UNAVAILABLE", stage="feasibility").public_detail()
    if isinstance(exc, (ActionTimeError, ActivityError)):
        code = exc.code
    elif isinstance(exc, KeyError):
        code = "RESOURCE_NOT_FOUND"
    elif isinstance(exc, PermissionError):
        code = "ACTION_NOT_AUTHORIZED"
    elif isinstance(exc, TimeoutError):
        code = "ACTION_TIMEOUT"
    elif isinstance(exc, ValueError):
        code = "ACTION_REJECTED"
    elif isinstance(exc, RuntimeError):
        code = "ACTION_RUNTIME_FAILED"
    else:
        code = "ACTION_FAILED"
    stage = (
        "availability" if isinstance(exc, KeyError)
        else "authorization" if isinstance(exc, PermissionError)
        else "feasibility"
    )
    detail = ActionContractError(code, stage=stage).public_detail()
    detail["retryable"] = isinstance(exc, (TimeoutError, ConnectionError))
    return detail




class TurnRouter:
    """Unified turn router for World Engine 4.0.

    ChatGPT normalizes natural-language intent into bounded capability requests.
    This router validates the plan, compiles only the relevant authoritative
    context, executes existing deterministic kernels, records idempotency, and
    returns a structured result packet for narration.
    """

    def __init__(self, engine: "WorldEngine"):
        self.e = engine

    # ------------------------------------------------------------------
    # Generic helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _clamp(value: float, low: float, high: float) -> float:
        return max(low, min(high, float(value)))

    @staticmethod
    def _canonical(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)

    @classmethod
    def _digest(cls, value: Any) -> str:
        return hashlib.sha256(cls._canonical(value).encode("utf-8")).hexdigest()

    @classmethod
    def _stable_payload(cls, value: Any) -> Any:
        """Remove infrastructure timestamps that change during idempotent index refreshes.

        World time, event time, validity windows, revisions, and gameplay dates are
        retained. Database maintenance timestamps are not context semantics.
        """
        if isinstance(value, dict):
            return {
                str(k): cls._stable_payload(v)
                for k, v in value.items()
                if str(k) not in {"updated_at", "created_at"}
            }
        if isinstance(value, list):
            return [cls._stable_payload(v) for v in value]
        if isinstance(value, tuple):
            return [cls._stable_payload(v) for v in value]
        return value


    @staticmethod
    def _clean_label(value: str, pattern: re.Pattern[str], label: str) -> str:
        value = str(value or "").strip().lower()
        if not pattern.fullmatch(value):
            raise ValueError(f"invalid {label}: {value!r}")
        return value

    def _world_time_db(self, db: "sqlite3.Connection", campaign_id: str) -> str:
        row = db.execute("SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        if not row:
            raise KeyError(f"unknown campaign: {campaign_id}")
        return str(row["world_time"])

    def _campaign_revision(self, campaign_id: str) -> int:
        return int(self.e.get_campaign(campaign_id)["revision"])

    def _entity_key(self, entity_type: str, entity_id: str) -> str:
        entity_type = self._clean_label(entity_type, ENTITY_TYPE_RE, "entity_type")
        entity_id = self.e._clean_id(str(entity_id))
        return f"{entity_type}:{entity_id}"

    def _decode_entity_row(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        data["components"] = self.e._loads(data.pop("components_json"))
        return data

    def _decode_relation_row(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        data["directed"] = bool(data["directed"])
        data["provenance"] = self.e._loads(data.pop("provenance_json"))
        data["metadata"] = self.e._loads(data.pop("metadata_json"))
        return data

    def _decode_fact_row(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        data["object_value"] = self.e._loads(data.pop("object_value_json"))
        data["provenance"] = self.e._loads(data.pop("provenance_json"))
        return data

    def _decode_belief_row(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        data["belief_value"] = self.e._loads(data.pop("belief_value_json"))
        data["provenance"] = self.e._loads(data.pop("provenance_json"))
        return data

    # ------------------------------------------------------------------
    # Capability registry
    # ------------------------------------------------------------------

    def seed_defaults_db(self, db: "sqlite3.Connection", campaign_id: str) -> int:
        now = self.e._now()
        count = 0
        for manifest in DEFAULT_CAPABILITIES:
            db.execute(
                """INSERT INTO we4_capability_manifests(
                       campaign_id,capability_id,mode,provider,engine_domain,version,
                       requires_json,writes_json,context_tiers_json,input_schema_json,
                       enabled,priority,metadata_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,1,?,?,?)
                   ON CONFLICT(campaign_id,capability_id) DO UPDATE SET
                       mode=excluded.mode,provider=excluded.provider,engine_domain=excluded.engine_domain,
                       version=excluded.version,requires_json=excluded.requires_json,writes_json=excluded.writes_json,
                       context_tiers_json=excluded.context_tiers_json,input_schema_json=excluded.input_schema_json,
                       priority=excluded.priority,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at
                   WHERE we4_capability_manifests.mode IS NOT excluded.mode
                      OR we4_capability_manifests.provider IS NOT excluded.provider
                      OR we4_capability_manifests.engine_domain IS NOT excluded.engine_domain
                      OR we4_capability_manifests.version IS NOT excluded.version
                      OR we4_capability_manifests.requires_json IS NOT excluded.requires_json
                      OR we4_capability_manifests.writes_json IS NOT excluded.writes_json
                      OR we4_capability_manifests.context_tiers_json IS NOT excluded.context_tiers_json
                      OR we4_capability_manifests.input_schema_json IS NOT excluded.input_schema_json
                      OR we4_capability_manifests.priority IS NOT excluded.priority
                      OR we4_capability_manifests.metadata_json IS NOT excluded.metadata_json""",
                (
                    campaign_id,
                    manifest["capability_id"],
                    manifest["mode"],
                    manifest["provider"],
                    manifest["engine_domain"],
                    manifest["version"],
                    self.e._dumps(manifest.get("requires", [])),
                    self.e._dumps(manifest.get("writes", [])),
                    self.e._dumps(manifest.get("context_tiers", [])),
                    self.e._dumps(manifest.get("input_schema", {})),
                    int(manifest.get("priority", 100)),
                    self.e._dumps(manifest.get("metadata", {})),
                    now,
                ),
            )
            count += 1
        return count

    def seed_defaults(self, campaign_id: str) -> dict[str, Any]:
        self.e._ensure_campaign_exists(campaign_id)
        with self.e._write_db() as db:
            count = self.seed_defaults_db(db, campaign_id)
        return {"campaign_id": campaign_id, "seeded": count}

    def _manifest_from_row(self, row: Any) -> dict[str, Any]:
        data = dict(row)
        data["requires"] = self.e._loads(data.pop("requires_json"))
        data["writes"] = self.e._loads(data.pop("writes_json"))
        data["context_tiers"] = self.e._loads(data.pop("context_tiers_json"))
        data["input_schema"] = self.e._loads(data.pop("input_schema_json"))
        data["metadata"] = self.e._loads(data.pop("metadata_json"))
        data["enabled"] = bool(data["enabled"])
        return data

    def list_capabilities(self, campaign_id: str, *, enabled_only: bool = True) -> list[dict[str, Any]]:
        self.seed_defaults(campaign_id)
        sql = "SELECT * FROM we4_capability_manifests WHERE campaign_id=?"
        params: list[Any] = [campaign_id]
        if enabled_only:
            sql += " AND enabled=1"
        sql += " ORDER BY priority DESC,capability_id"
        with self.e._db() as db:
            return [self._manifest_from_row(r) for r in db.execute(sql, params).fetchall()]

    def get_capability(self, campaign_id: str, capability_id: str) -> dict[str, Any]:
        self.seed_defaults(campaign_id)
        capability_id = str(capability_id or "").strip().lower()
        with self.e._db() as db:
            row = db.execute(
                "SELECT * FROM we4_capability_manifests WHERE campaign_id=? AND capability_id=?",
                (campaign_id, capability_id),
            ).fetchone()
        if not row:
            raise KeyError(f"unknown capability: {capability_id}")
        return self._manifest_from_row(row)

    def set_capability_enabled(self, campaign_id: str, capability_id: str, enabled: bool) -> dict[str, Any]:
        capability_id = str(capability_id or "").strip().lower()
        self.seed_defaults(campaign_id)
        with self.e._write_db() as db:
            cur = db.execute(
                "UPDATE we4_capability_manifests SET enabled=?,updated_at=? WHERE campaign_id=? AND capability_id=?",
                (int(bool(enabled)), self.e._now(), campaign_id, capability_id),
            )
            if cur.rowcount != 1:
                raise KeyError(f"unknown capability: {capability_id}")
        return self.get_capability(campaign_id, capability_id)

    # ------------------------------------------------------------------
    # Universal entity + relation graph
    # ------------------------------------------------------------------

    def _upsert_entity_db(
        self,
        db: "sqlite3.Connection",
        campaign_id: str,
        entity_type: str,
        entity_id: str,
        canonical_name: str,
        *,
        status: str = "active",
        source_table: str | None = None,
        components: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        key = self._entity_key(entity_type, entity_id)
        now = self.e._now()
        db.execute(
            """INSERT INTO we4_entities(
                   campaign_id,entity_key,entity_type,entity_id,canonical_name,status,source_table,components_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,entity_key) DO UPDATE SET
                   canonical_name=excluded.canonical_name,status=excluded.status,source_table=excluded.source_table,
                   components_json=excluded.components_json,updated_at=excluded.updated_at""",
            (
                campaign_id, key, entity_type, entity_id, str(canonical_name or entity_id)[:300],
                str(status or "active")[:80], source_table,
                self.e._dumps(components or {}), now, now,
            ),
        )
        row = db.execute(
            "SELECT * FROM we4_entities WHERE campaign_id=? AND entity_key=?",
            (campaign_id, key),
        ).fetchone()
        return self._decode_entity_row(row)

    def register_entity(
        self,
        campaign_id: str,
        entity_type: str,
        entity_id: str,
        canonical_name: str,
        *,
        status: str = "active",
        source_table: str | None = None,
        components: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.e._ensure_campaign_exists(campaign_id)
        with self.e._write_db() as db:
            entity = self._upsert_entity_db(
                db, campaign_id, entity_type, entity_id, canonical_name,
                status=status, source_table=source_table, components=components,
            )
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db, campaign_id, revision, "entity_registered",
                f"Entity registered: {entity['entity_key']}",
                actor_id=entity['entity_key'], payload={"entity": entity},
            )
        entity["revision"] = revision
        return entity

    def _ensure_entity_key_db(
        self,
        db: "sqlite3.Connection",
        campaign_id: str,
        ref: str | dict[str, Any],
        *,
        create_generic: bool = False,
    ) -> str:
        if isinstance(ref, dict):
            entity_type = str(ref.get("type") or ref.get("entity_type") or "").strip().lower()
            entity_id = str(ref.get("id") or ref.get("entity_id") or "").strip()
            if not entity_type or not entity_id:
                raise ValueError("entity reference object requires type and id")
            key = self._entity_key(entity_type, entity_id)
        else:
            value = str(ref or "").strip()
            if not value:
                raise ValueError("entity reference is required")
            direct = db.execute(
                "SELECT entity_key FROM we4_entities WHERE campaign_id=? AND entity_key=?",
                (campaign_id, value),
            ).fetchone()
            if direct:
                return str(direct["entity_key"])
            matches = db.execute(
                "SELECT entity_key FROM we4_entities WHERE campaign_id=? AND entity_id=? ORDER BY entity_type",
                (campaign_id, value),
            ).fetchall()
            if len(matches) == 1:
                return str(matches[0]["entity_key"])
            if len(matches) > 1:
                raise ValueError(f"ambiguous entity id {value!r}; use type:id")
            if ":" in value:
                entity_type, entity_id = value.split(":", 1)
                key = self._entity_key(entity_type, entity_id)
            else:
                if not create_generic:
                    raise KeyError(f"unknown entity reference: {value}")
                key = self._entity_key("external", value)
        row = db.execute(
            "SELECT entity_key FROM we4_entities WHERE campaign_id=? AND entity_key=?",
            (campaign_id, key),
        ).fetchone()
        if row:
            return key
        if not create_generic:
            raise KeyError(f"unknown entity reference: {key}")
        entity_type, entity_id = key.split(":", 1)
        self._upsert_entity_db(
            db, campaign_id, entity_type, entity_id, entity_id,
            status="external", source_table=None, components={"auto_registered": True},
        )
        return key

    @staticmethod
    def _source_status(row: Any, *, default: str = "active") -> str:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        if "status" in keys:
            return str(row["status"] or default)
        if "enabled" in keys:
            return "active" if bool(row["enabled"]) else "disabled"
        return default

    def sync_existing_entities_db(self, db: "sqlite3.Connection", campaign_id: str) -> dict[str, int]:
        """Project existing typed tables into the universal entity graph.

        The original typed tables remain authoritative for their domains. This
        graph is a normalized cross-domain index and relation layer.
        """
        counts: dict[str, int] = defaultdict(int)

        source_specs: tuple[tuple[str, str, str, str, Sequence[str]], ...] = (
            ("characters", "character", "id", "name", ("level", "hp", "max_hp", "ac", "location", "status")),
            ("npcs", "npc", "id", "name", ("hp", "max_hp", "ac", "location", "faction_id", "importance", "status", "archetype_id")),
            ("factions", "faction", "id", "name", ("region", "reputation", "reserve_score", "leader_id")),
            ("locations", "location", "id", "name", ("region", "realm_id", "x", "y")),
            ("quests", "quest", "id", "title", ("status", "owner_id", "region")),
            ("item_defs", "item", "id", "name", ("base_price", "effect_dice")),
            ("scenes", "scene", "id", "id", ("location_id", "scene_type", "status", "radius_m")),
            ("combats", "combat", "id", "id", ("location", "status", "round", "turn_index")),
            ("directors", "director", "id", "name", ("director_kind", "scope_type", "scope_id", "source_kind", "source_id", "authority", "enabled")),
            ("spatial_maps", "spatial_map", "id", "name", ("scope_type", "scope_id", "min_x", "max_x", "min_y", "max_y", "min_z", "max_z")),
            ("homesteads", "homestead", "id", "id", ("owner_kind", "owner_id", "location_id")),
            ("town_services", "service", "id", "name", ("location_id", "kind", "operator_id")),
            ("encounter_templates", "encounter_template", "id", "name", ("difficulty",)),
            ("rumors", "rumor", "id", "claim", ("origin_location", "truth_confidence", "distortion")),
            ("crimes", "crime", "id", "offense", ("offender_kind", "offender_id", "jurisdiction", "severity", "evidence", "bounty", "status")),
        )

        existing_tables = {
            str(r["name"])
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for table, entity_type, id_col, name_col, component_cols in source_specs:
            if table not in existing_tables:
                continue
            columns = {str(r["name"]) for r in db.execute(f"PRAGMA table_info({table})").fetchall()}
            selected = [id_col, name_col, *[c for c in component_cols if c in columns]]
            # De-duplicate columns while preserving order.
            selected = list(dict.fromkeys(selected))
            rows = db.execute(
                f"SELECT {','.join(selected)} FROM {table} WHERE campaign_id=? ORDER BY {id_col}",
                (campaign_id,),
            ).fetchall()
            for row in rows:
                components = {c: row[c] for c in selected if c not in {id_col, name_col}}
                self._upsert_entity_db(
                    db, campaign_id, entity_type, str(row[id_col]), str(row[name_col]),
                    status=self._source_status(row), source_table=table, components=components,
                )
                counts[entity_type] += 1

        # String-valued realms are promoted to entities when referenced by locations.
        if "locations" in existing_tables:
            for row in db.execute(
                "SELECT DISTINCT realm_id FROM locations WHERE campaign_id=? AND realm_id IS NOT NULL AND TRIM(realm_id)<>'' ORDER BY realm_id",
                (campaign_id,),
            ).fetchall():
                realm_id = str(row["realm_id"])
                self._upsert_entity_db(db, campaign_id, "realm", realm_id, realm_id, source_table="locations", components={"inferred": True})
                counts["realm"] += 1

        self._sync_builtin_relations_db(db, campaign_id)
        return dict(counts)

    def sync_existing_entities(self, campaign_id: str) -> dict[str, Any]:
        self.e._ensure_campaign_exists(campaign_id)
        with self.e._write_db() as db:
            counts = self.sync_existing_entities_db(db, campaign_id)
        return {"campaign_id": campaign_id, "entity_counts": counts, "total": sum(counts.values())}

    def _relation_id(self, source_key: str, relation_type: str, target_key: str, namespace: str = "relation") -> str:
        digest = hashlib.sha256(f"{namespace}|{source_key}|{relation_type}|{target_key}".encode("utf-8")).hexdigest()[:24]
        return f"rel_{digest}"

    def _upsert_relation_db(
        self,
        db: "sqlite3.Connection",
        campaign_id: str,
        source_key: str,
        relation_type: str,
        target_key: str,
        *,
        relation_id: str | None = None,
        strength: float = 1.0,
        directed: bool = True,
        valid_from: str | None = None,
        valid_to: str | None = None,
        provenance: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        relation_type = self._clean_label(relation_type, RELATION_RE, "relation_type")
        relation_id = self.e._clean_id(relation_id) if relation_id else self._relation_id(source_key, relation_type, target_key)
        if valid_from:
            datetime.fromisoformat(valid_from)
        if valid_to:
            datetime.fromisoformat(valid_to)
        now = self.e._now()
        db.execute(
            """INSERT INTO we4_relations(
                   campaign_id,relation_id,source_key,relation_type,target_key,strength,directed,
                   valid_from,valid_to,provenance_json,metadata_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,relation_id) DO UPDATE SET
                   source_key=excluded.source_key,relation_type=excluded.relation_type,target_key=excluded.target_key,
                   strength=excluded.strength,directed=excluded.directed,valid_from=excluded.valid_from,
                   valid_to=excluded.valid_to,provenance_json=excluded.provenance_json,
                   metadata_json=excluded.metadata_json,updated_at=excluded.updated_at""",
            (
                campaign_id, relation_id, source_key, relation_type, target_key,
                float(strength), int(bool(directed)), valid_from, valid_to,
                self.e._dumps(provenance or {}), self.e._dumps(metadata or {}), now, now,
            ),
        )
        row = db.execute(
            "SELECT * FROM we4_relations WHERE campaign_id=? AND relation_id=?",
            (campaign_id, relation_id),
        ).fetchone()
        return self._decode_relation_row(row)

    def upsert_relation(
        self,
        campaign_id: str,
        source: str | dict[str, Any],
        relation_type: str,
        target: str | dict[str, Any],
        *,
        relation_id: str | None = None,
        strength: float = 1.0,
        directed: bool = True,
        valid_from: str | None = None,
        valid_to: str | None = None,
        provenance: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        create_missing: bool = False,
    ) -> dict[str, Any]:
        self.sync_existing_entities(campaign_id)
        with self.e._write_db() as db:
            source_key = self._ensure_entity_key_db(db, campaign_id, source, create_generic=create_missing)
            target_key = self._ensure_entity_key_db(db, campaign_id, target, create_generic=create_missing)
            relation = self._upsert_relation_db(
                db, campaign_id, source_key, relation_type, target_key,
                relation_id=relation_id, strength=strength, directed=directed,
                valid_from=valid_from, valid_to=valid_to,
                provenance=provenance, metadata=metadata,
            )
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db, campaign_id, revision, "entity_relation",
                f"{source_key} {relation['relation_type']} {target_key}",
                actor_id=source_key, target_id=target_key, payload={"relation": relation},
            )
        relation["revision"] = revision
        return relation

    def _sync_relation_if_entities_db(
        self,
        db: "sqlite3.Connection",
        campaign_id: str,
        source_ref: str | dict[str, Any],
        relation_type: str,
        target_ref: str | dict[str, Any],
        *,
        strength: float = 1.0,
        directed: bool = True,
        namespace: str,
        metadata: dict[str, Any] | None = None,
    ) -> bool:
        try:
            source_key = self._ensure_entity_key_db(db, campaign_id, source_ref)
            target_key = self._ensure_entity_key_db(db, campaign_id, target_ref)
        except (KeyError, ValueError):
            return False
        relation_id = self._relation_id(source_key, relation_type, target_key, namespace)
        valid_from = None
        actor_location_sync = (
            relation_type == "located_in"
            and namespace in {"character_location", "npc_location"}
            and target_key.startswith("location:")
            and (
                (namespace == "character_location" and source_key.startswith("character:"))
                or (namespace == "npc_location" and source_key.startswith("npc:"))
            )
        )
        if actor_location_sync:
            world_time = str(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"]
            )
            active_rows = db.execute(
                """SELECT relation_id,target_key FROM we4_relations
                   WHERE campaign_id=? AND source_key=? AND relation_type='located_in'
                     AND target_key LIKE 'location:%' AND valid_to IS NULL
                   ORDER BY created_at,relation_id""",
                (campaign_id, source_key),
            ).fetchall()
            active_current = [
                row for row in active_rows if str(row["target_key"]) == target_key
            ]
            stale_ids = [
                str(row["relation_id"])
                for row in active_rows
                if str(row["target_key"]) != target_key
            ]
            if stale_ids:
                marks = ",".join("?" for _ in stale_ids)
                db.execute(
                    f"""UPDATE we4_relations SET valid_to=?,updated_at=?
                        WHERE campaign_id=? AND relation_id IN ({marks})
                          AND valid_to IS NULL""",
                    (world_time, self.e._now(), campaign_id, *stale_ids),
                )
            if active_current:
                return True
            valid_from = world_time
            prior_periods = int(
                db.execute(
                    """SELECT COUNT(*) FROM we4_relations
                       WHERE campaign_id=? AND source_key=?
                         AND relation_type='located_in' AND target_key=?""",
                    (campaign_id, source_key, target_key),
                ).fetchone()[0]
            )
            if prior_periods:
                relation_id = self._relation_id(
                    source_key,
                    relation_type,
                    target_key,
                    f"{namespace}:period:{prior_periods + 1}",
                )
        self._upsert_relation_db(
            db, campaign_id, source_key, relation_type, target_key,
            relation_id=relation_id, strength=strength, directed=directed,
            valid_from=valid_from,
            provenance={"source": "typed_table_sync", "namespace": namespace}, metadata=metadata or {},
        )
        return True

    def _unique_actor_ref_db(self, db: "sqlite3.Connection", campaign_id: str, actor_id: str) -> dict[str, str] | None:
        rows = db.execute(
            "SELECT entity_type,entity_id FROM we4_entities WHERE campaign_id=? AND entity_id=? AND entity_type IN ('character','npc') ORDER BY entity_type",
            (campaign_id, actor_id),
        ).fetchall()
        if len(rows) != 1:
            return None
        return {"type": str(rows[0]["entity_type"]), "id": str(rows[0]["entity_id"])}

    def _sync_builtin_relations_db(self, db: "sqlite3.Connection", campaign_id: str) -> int:
        count = 0
        tables = {str(r["name"]) for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        if "characters" in tables:
            for row in db.execute("SELECT id,location FROM characters WHERE campaign_id=? AND location<>'unknown'", (campaign_id,)).fetchall():
                count += int(self._sync_relation_if_entities_db(
                    db, campaign_id, {"type": "character", "id": row["id"]}, "located_in",
                    {"type": "location", "id": row["location"]}, namespace="character_location",
                ))
        if "npcs" in tables:
            for row in db.execute("SELECT id,location,faction_id FROM npcs WHERE campaign_id=?", (campaign_id,)).fetchall():
                if row["location"] and str(row["location"]) != "unknown":
                    count += int(self._sync_relation_if_entities_db(
                        db, campaign_id, {"type": "npc", "id": row["id"]}, "located_in",
                        {"type": "location", "id": row["location"]}, namespace="npc_location",
                    ))
                if row["faction_id"]:
                    count += int(self._sync_relation_if_entities_db(
                        db, campaign_id, {"type": "npc", "id": row["id"]}, "member_of",
                        {"type": "faction", "id": row["faction_id"]}, namespace="npc_faction",
                    ))
        if "factions" in tables:
            for row in db.execute("SELECT id,leader_id FROM factions WHERE campaign_id=? AND leader_id IS NOT NULL", (campaign_id,)).fetchall():
                actor_ref = self._unique_actor_ref_db(db, campaign_id, str(row["leader_id"]))
                if actor_ref:
                    count += int(self._sync_relation_if_entities_db(
                        db, campaign_id, actor_ref, "leads", {"type": "faction", "id": row["id"]},
                        namespace="faction_leader",
                    ))
        if "quests" in tables:
            for row in db.execute("SELECT id,owner_id FROM quests WHERE campaign_id=? AND owner_id IS NOT NULL", (campaign_id,)).fetchall():
                actor_ref = self._unique_actor_ref_db(db, campaign_id, str(row["owner_id"]))
                if actor_ref:
                    count += int(self._sync_relation_if_entities_db(
                        db, campaign_id, actor_ref, "assigned_to", {"type": "quest", "id": row["id"]},
                        namespace="quest_owner",
                    ))
        if "locations" in tables:
            for row in db.execute("SELECT id,realm_id FROM locations WHERE campaign_id=? AND realm_id IS NOT NULL", (campaign_id,)).fetchall():
                count += int(self._sync_relation_if_entities_db(
                    db, campaign_id, {"type": "location", "id": row["id"]}, "located_in",
                    {"type": "realm", "id": row["realm_id"]}, namespace="location_realm",
                ))
        if "location_links" in tables:
            for row in db.execute("SELECT from_id,to_id,travel_hours,road_quality FROM location_links WHERE campaign_id=?", (campaign_id,)).fetchall():
                count += int(self._sync_relation_if_entities_db(
                    db, campaign_id, {"type": "location", "id": row["from_id"]}, "connected_to",
                    {"type": "location", "id": row["to_id"]},
                    strength=1.0 / max(1.0, float(row["travel_hours"] or 1.0)), directed=True,
                    namespace="location_link", metadata={"travel_hours": row["travel_hours"], "road_quality": row["road_quality"]},
                ))
        if "ownership" in tables:
            for row in db.execute("SELECT asset_kind,asset_id,owner_kind,owner_id,since,metadata_json FROM ownership WHERE campaign_id=?", (campaign_id,)).fetchall():
                owner_ref = {"type": str(row["owner_kind"]), "id": str(row["owner_id"])}
                asset_type = str(row["asset_kind"] or "asset").strip().lower().replace("-", "_")
                if not ENTITY_TYPE_RE.fullmatch(asset_type):
                    asset_type = "asset"
                asset_key = self._entity_key(asset_type, str(row["asset_id"]))
                if not db.execute("SELECT 1 FROM we4_entities WHERE campaign_id=? AND entity_key=?", (campaign_id, asset_key)).fetchone():
                    self._upsert_entity_db(db, campaign_id, asset_type, str(row["asset_id"]), str(row["asset_id"]), source_table="ownership", components={"inferred": True})
                count += int(self._sync_relation_if_entities_db(
                    db, campaign_id, owner_ref, "owns", asset_key,
                    namespace="ownership", metadata={"since": row["since"], **self.e._loads(row["metadata_json"])},
                ))
        if "relationships" in tables:
            for row in db.execute("SELECT * FROM relationships WHERE campaign_id=?", (campaign_id,)).fetchall():
                source_ref = self._unique_actor_ref_db(db, campaign_id, str(row["source_id"]))
                target_ref = self._unique_actor_ref_db(db, campaign_id, str(row["target_id"]))
                if not source_ref or not target_ref:
                    continue
                strength = max(
                    abs(float(row["trust"])), abs(float(row["fear"])),
                    abs(float(row["respect"])), abs(float(row["affection"])),
                ) / 100.0
                count += int(self._sync_relation_if_entities_db(
                    db, campaign_id, source_ref, "social_state", target_ref,
                    strength=strength, directed=True, namespace="relationship",
                    metadata={
                        "trust": row["trust"], "fear": row["fear"],
                        "respect": row["respect"], "affection": row["affection"],
                    },
                ))
        if "faction_relations" in tables:
            for row in db.execute("SELECT * FROM faction_relations WHERE campaign_id=?", (campaign_id,)).fetchall():
                count += int(self._sync_relation_if_entities_db(
                    db, campaign_id, {"type": "faction", "id": row["faction_a"]}, "faction_stance",
                    {"type": "faction", "id": row["faction_b"]},
                    strength=max(abs(float(row["tension"])), abs(float(row["trust"]))) / 100.0,
                    directed=False, namespace="faction_relation",
                    metadata={"stance": row["stance"], "tension": row["tension"], "trust": row["trust"]},
                ))
        return count

    def list_entities(
        self,
        campaign_id: str,
        *,
        entity_type: str | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        self.sync_existing_entities(campaign_id)
        limit = max(1, min(int(limit), 500))
        sql = "SELECT * FROM we4_entities WHERE campaign_id=?"
        params: list[Any] = [campaign_id]
        if entity_type:
            sql += " AND entity_type=?"
            params.append(self._clean_label(entity_type, ENTITY_TYPE_RE, "entity_type"))
        if status:
            sql += " AND status=?"
            params.append(str(status))
        if search:
            sql += " AND (canonical_name LIKE ? OR entity_id LIKE ? OR entity_key LIKE ?)"
            needle = f"%{str(search).strip()}%"
            params.extend([needle, needle, needle])
        sql += " ORDER BY entity_type,canonical_name,entity_id LIMIT ?"
        params.append(limit)
        with self.e._db() as db:
            return [self._decode_entity_row(r) for r in db.execute(sql, params).fetchall()]

    def get_entity(self, campaign_id: str, ref: str | dict[str, Any]) -> dict[str, Any]:
        self.sync_existing_entities(campaign_id)
        with self.e._db() as db:
            key = self._ensure_entity_key_db(db, campaign_id, ref)
            row = db.execute("SELECT * FROM we4_entities WHERE campaign_id=? AND entity_key=?", (campaign_id, key)).fetchone()
            relations = self._relations_db(db, campaign_id, key, direction="both", limit=100)
        return {"entity": self._decode_entity_row(row), "relations": relations}

    def _relations_db(
        self,
        db: "sqlite3.Connection",
        campaign_id: str,
        entity_key: str,
        *,
        direction: str = "both",
        relation_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        direction = str(direction or "both").lower()
        if direction not in {"out", "in", "both"}:
            raise ValueError("direction must be out, in, or both")
        conditions: list[str] = []
        params: list[Any] = [campaign_id]
        if direction == "out":
            conditions.append("source_key=?")
            params.append(entity_key)
        elif direction == "in":
            conditions.append("target_key=?")
            params.append(entity_key)
        else:
            conditions.append("(source_key=? OR target_key=?)")
            params.extend([entity_key, entity_key])
        if relation_type:
            conditions.append("relation_type=?")
            params.append(self._clean_label(relation_type, RELATION_RE, "relation_type"))
        sql = "SELECT * FROM we4_relations WHERE campaign_id=? AND " + " AND ".join(conditions)
        sql += " AND (valid_to IS NULL OR valid_to>(SELECT world_time FROM campaigns WHERE id=?))"
        params.append(campaign_id)
        sql += " ORDER BY strength DESC,relation_type,relation_id LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        return [self._decode_relation_row(r) for r in db.execute(sql, params).fetchall()]

    def relations_for(
        self,
        campaign_id: str,
        ref: str | dict[str, Any],
        *,
        direction: str = "both",
        relation_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        self.sync_existing_entities(campaign_id)
        with self.e._db() as db:
            key = self._ensure_entity_key_db(db, campaign_id, ref)
            return self._relations_db(db, campaign_id, key, direction=direction, relation_type=relation_type, limit=limit)

    def graph_path(
        self,
        campaign_id: str,
        source: str | dict[str, Any],
        target: str | dict[str, Any],
        *,
        relation_types: Sequence[str] = (),
        max_depth: int = 6,
        max_expanded: int = 5000,
    ) -> dict[str, Any]:
        self.sync_existing_entities(campaign_id)
        max_depth = max(1, min(int(max_depth), 20))
        max_expanded = max(1, min(int(max_expanded), 100_000))
        allowed = {self._clean_label(x, RELATION_RE, "relation_type") for x in relation_types}
        with self.e._db() as db:
            source_key = self._ensure_entity_key_db(db, campaign_id, source)
            target_key = self._ensure_entity_key_db(db, campaign_id, target)
            rows = db.execute(
                "SELECT source_key,target_key,relation_id,relation_type,directed,strength FROM we4_relations WHERE campaign_id=? AND (valid_to IS NULL OR valid_to>(SELECT world_time FROM campaigns WHERE id=?)) ORDER BY relation_id",
                (campaign_id, campaign_id),
            ).fetchall()
        adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        for row in rows:
            if allowed and row["relation_type"] not in allowed:
                continue
            edge = dict(row)
            adjacency[row["source_key"]].append((row["target_key"], edge))
            if not bool(row["directed"]):
                adjacency[row["target_key"]].append((row["source_key"], edge))
        for key in adjacency:
            adjacency[key].sort(key=lambda x: (x[1]["relation_type"], -float(x[1]["strength"]), x[0], x[1]["relation_id"]))
        queue = deque([(source_key, 0)])
        parent: dict[str, tuple[str, dict[str, Any]]] = {}
        seen = {source_key}
        expanded = 0
        found = source_key == target_key
        while queue and not found and expanded < max_expanded:
            node, depth = queue.popleft()
            expanded += 1
            if depth >= max_depth:
                continue
            for neighbor, edge in adjacency.get(node, []):
                if neighbor in seen:
                    continue
                seen.add(neighbor)
                parent[neighbor] = (node, edge)
                if neighbor == target_key:
                    found = True
                    break
                queue.append((neighbor, depth + 1))
        if not found:
            return {"found": False, "source_key": source_key, "target_key": target_key, "path": [], "expanded": expanded}
        nodes = [target_key]
        edges: list[dict[str, Any]] = []
        cur = target_key
        while cur != source_key:
            prev, edge = parent[cur]
            edges.append(edge)
            nodes.append(prev)
            cur = prev
        nodes.reverse()
        edges.reverse()
        return {
            "found": True, "source_key": source_key, "target_key": target_key,
            "nodes": nodes, "edges": edges, "depth": len(edges), "expanded": expanded,
        }

    # ------------------------------------------------------------------
    # Knowledge, beliefs, and information provenance
    # ------------------------------------------------------------------

    def _upsert_world_claim_db(self, db: "sqlite3.Connection", campaign_id: str, fact: dict[str, Any], revision: int) -> None:
        db.execute(
            """INSERT INTO knowledge_claims(campaign_id,claim_id,subject_key,predicate,object_json,authority,principal_scope_type,principal_kind,principal_id,valid_from,valid_until,learned_revision,superseded_revision,source_event_id,confidence,sensitivity,status,updated_at)
               VALUES(?,?,?,?,?,'WORLD_TRUTH','WORLD',NULL,NULL,?,?,?,?,?,?,'NORMAL',?,?)
               ON CONFLICT(campaign_id,claim_id) DO UPDATE SET object_json=excluded.object_json,valid_from=excluded.valid_from,valid_until=excluded.valid_until,learned_revision=excluded.learned_revision,source_event_id=excluded.source_event_id,confidence=excluded.confidence,status=excluded.status,updated_at=excluded.updated_at""",
            (campaign_id, f"fact:{fact['fact_id']}", fact['subject_key'], fact['predicate'], self.e._dumps(fact['object_value']), fact.get('valid_from'), fact.get('valid_to'), revision, None, fact.get('source_event_id'), float(fact.get('confidence', 1.0)), fact.get('status', 'active'), self.e._now()),
        )

    def _upsert_belief_claim_db(self, db: "sqlite3.Connection", campaign_id: str, belief: dict[str, Any], fact: Any, revision: int) -> None:
        believer_key = str(belief['believer_key'])
        kind, ident = believer_key.split(':', 1)
        authority = 'NPC_BELIEF' if kind == 'npc' else 'PLAYER_KNOWLEDGE'
        status = 'active' if belief.get('status') == 'believes' else 'disputed'
        db.execute(
            """INSERT INTO knowledge_claims(campaign_id,claim_id,subject_key,predicate,object_json,authority,principal_scope_type,principal_kind,principal_id,valid_from,valid_until,learned_revision,superseded_revision,source_event_id,confidence,sensitivity,status,updated_at)
               VALUES(?,?,?,?,?,?,'ENTITY',?,?,?,?,?,NULL,?,?,'PRIVATE',?,?)
               ON CONFLICT(campaign_id,claim_id) DO UPDATE SET object_json=excluded.object_json,authority=excluded.authority,principal_kind=excluded.principal_kind,principal_id=excluded.principal_id,valid_from=excluded.valid_from,learned_revision=excluded.learned_revision,confidence=excluded.confidence,status=excluded.status,updated_at=excluded.updated_at""",
            (campaign_id, f"belief:{believer_key}:{belief['fact_id']}", fact['subject_key'], fact['predicate'], self.e._dumps(belief['belief_value']), authority, kind, ident, belief.get('acquired_world_time'), None, revision, fact['source_event_id'], float(belief.get('confidence', 0.5)), status, self.e._now()),
        )

    def assert_fact(
        self,
        campaign_id: str,
        subject: str | dict[str, Any],
        predicate: str,
        object_value: Any,
        *,
        object_type: str = "literal",
        fact_id: str | None = None,
        confidence: float = 1.0,
        status: str = "active",
        source_event_id: int | None = None,
        valid_from: str | None = None,
        valid_to: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.sync_existing_entities(campaign_id)
        predicate = self._clean_label(predicate, PREDICATE_RE, "predicate")
        object_type = str(object_type or "literal").lower()
        if object_type not in {"literal", "entity"}:
            raise ValueError("object_type must be literal or entity")
        if status not in {"active", "disputed", "retracted"}:
            raise ValueError("fact status must be active, disputed, or retracted")
        if valid_from:
            datetime.fromisoformat(valid_from)
        if valid_to:
            datetime.fromisoformat(valid_to)
        with self.e._write_db() as db:
            subject_key = self._ensure_entity_key_db(db, campaign_id, subject)
            normalized_object = object_value
            if object_type == "entity":
                normalized_object = {"entity_key": self._ensure_entity_key_db(db, campaign_id, object_value)}
            if fact_id:
                fact_id = self.e._clean_id(fact_id)
            else:
                digest = self._digest([subject_key, predicate, object_type, normalized_object])[:24]
                fact_id = f"fact_{digest}"
            now = self.e._now()
            db.execute(
                """INSERT INTO we4_facts(
                       campaign_id,fact_id,subject_key,predicate,object_type,object_value_json,
                       confidence,status,source_event_id,valid_from,valid_to,provenance_json,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,fact_id) DO UPDATE SET
                       subject_key=excluded.subject_key,predicate=excluded.predicate,object_type=excluded.object_type,
                       object_value_json=excluded.object_value_json,confidence=excluded.confidence,status=excluded.status,
                       source_event_id=excluded.source_event_id,valid_from=excluded.valid_from,valid_to=excluded.valid_to,
                       provenance_json=excluded.provenance_json,updated_at=excluded.updated_at""",
                (
                    campaign_id, fact_id, subject_key, predicate, object_type,
                    self.e._dumps(normalized_object), self._clamp(confidence, 0, 1), status,
                    source_event_id, valid_from, valid_to, self.e._dumps(provenance or {}), now, now,
                ),
            )
            row = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=?", (campaign_id, fact_id)).fetchone()
            fact = self._decode_fact_row(row)
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db, campaign_id, revision, "canonical_fact",
                f"Fact asserted: {subject_key} {predicate}",
                actor_id=subject_key, payload={"fact": fact},
            )
            self._upsert_world_claim_db(db, campaign_id, fact, revision)
        fact["revision"] = revision
        return fact

    def retract_fact(self, campaign_id: str, fact_id: str, *, provenance: dict[str, Any] | None = None) -> dict[str, Any]:
        fact_id = self.e._clean_id(fact_id)
        with self.e._write_db() as db:
            row = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=?", (campaign_id, fact_id)).fetchone()
            if not row:
                raise KeyError(f"unknown fact: {fact_id}")
            current_provenance = self.e._loads(row["provenance_json"])
            current_provenance["retraction"] = provenance or {}
            db.execute(
                "UPDATE we4_facts SET status='retracted',provenance_json=?,updated_at=? WHERE campaign_id=? AND fact_id=?",
                (self.e._dumps(current_provenance), self.e._now(), campaign_id, fact_id),
            )
            row = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=?", (campaign_id, fact_id)).fetchone()
            fact = self._decode_fact_row(row)
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db, campaign_id, revision, "canonical_fact_retracted",
                f"Fact retracted: {fact_id}", actor_id=fact["subject_key"],
                payload={"fact": fact},
            )
            db.execute("UPDATE knowledge_claims SET status='retracted',superseded_revision=?,updated_at=? WHERE campaign_id=? AND claim_id=?", (revision, self.e._now(), campaign_id, f"fact:{fact_id}"))
        fact["revision"] = revision
        return fact

    def set_belief(
        self,
        campaign_id: str,
        believer: str | dict[str, Any],
        fact_id: str,
        *,
        belief_value: Any | None = None,
        confidence: float = 0.5,
        source: str | dict[str, Any] | None = None,
        acquired_world_time: str | None = None,
        last_confirmed_world_time: str | None = None,
        status: str = "believes",
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.sync_existing_entities(campaign_id)
        if status not in {"believes", "doubts", "rejects", "unknown"}:
            raise ValueError("invalid belief status")
        fact_id = self.e._clean_id(fact_id)
        with self.e._write_db() as db:
            believer_key = self._ensure_entity_key_db(db, campaign_id, believer)
            fact = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=?", (campaign_id, fact_id)).fetchone()
            if not fact:
                raise KeyError(f"unknown fact: {fact_id}")
            source_key = self._ensure_entity_key_db(db, campaign_id, source) if source is not None else None
            world_time = acquired_world_time or self._world_time_db(db, campaign_id)
            datetime.fromisoformat(world_time)
            if last_confirmed_world_time:
                datetime.fromisoformat(last_confirmed_world_time)
            value = self.e._loads(fact["object_value_json"]) if belief_value is None else belief_value
            db.execute(
                """INSERT INTO we4_beliefs(
                       campaign_id,believer_key,fact_id,belief_value_json,confidence,source_key,
                       acquired_world_time,last_confirmed_world_time,status,provenance_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,believer_key,fact_id) DO UPDATE SET
                       belief_value_json=excluded.belief_value_json,confidence=excluded.confidence,
                       source_key=excluded.source_key,acquired_world_time=excluded.acquired_world_time,
                       last_confirmed_world_time=excluded.last_confirmed_world_time,status=excluded.status,
                       provenance_json=excluded.provenance_json,updated_at=excluded.updated_at""",
                (
                    campaign_id, believer_key, fact_id, self.e._dumps(value),
                    self._clamp(confidence, 0, 1), source_key, world_time,
                    last_confirmed_world_time, status, self.e._dumps(provenance or {}), self.e._now(),
                ),
            )
            row = db.execute(
                "SELECT * FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
                (campaign_id, believer_key, fact_id),
            ).fetchone()
            belief = self._decode_belief_row(row)
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db, campaign_id, revision, "belief_updated",
                f"Belief updated: {believer_key} / {fact_id}",
                actor_id=believer_key, payload={"belief": belief},
            )
            self._upsert_belief_claim_db(db, campaign_id, belief, fact, revision)
        belief["revision"] = revision
        return belief

    def transfer_information_db(self, db, campaign_id, fact_id, receiver, **kwargs):
        """Strict sender-belief transfer inside the caller's transaction."""
        from .knowledge_transfer import transfer_information_db
        return transfer_information_db(self, db, campaign_id, fact_id, receiver, **kwargs)

    def transfer_information(
        self,
        campaign_id: str,
        fact_id: str,
        receiver: str | dict[str, Any],
        *,
        sender: str | dict[str, Any] | None = None,
        transfer_id: str | None = None,
        channel: str = "speech",
        credibility: float = 1.0,
        distortion: float = 0.0,
        parent_transfer_id: str | None = None,
        payload: dict[str, Any] | None = None,
        require_sender_belief: bool = False,
        minimum_sender_confidence: float = 0.1,
    ) -> dict[str, Any]:
        fact_id = self.e._clean_id(fact_id)
        if require_sender_belief:
            if sender is None or not transfer_id:
                raise ValueError("strict transfer requires a sender and stable transfer_id")
            with self.e._write_db() as db:
                return self.transfer_information_db(
                    db, campaign_id, fact_id, receiver, sender=sender, transfer_id=transfer_id,
                    channel=channel, credibility=credibility, distortion=distortion,
                    minimum_sender_confidence=minimum_sender_confidence,
                    parent_transfer_id=parent_transfer_id, payload=payload,
                )
        self.sync_existing_entities(campaign_id)
        with self.e._write_db() as db:
            fact = db.execute("SELECT * FROM we4_facts WHERE campaign_id=? AND fact_id=?", (campaign_id, fact_id)).fetchone()
            if not fact:
                raise KeyError(f"unknown fact: {fact_id}")
            receiver_key = self._ensure_entity_key_db(db, campaign_id, receiver)
            sender_key = self._ensure_entity_key_db(db, campaign_id, sender) if sender is not None else None
            if parent_transfer_id:
                parent_transfer_id = self.e._clean_id(parent_transfer_id)
                if not db.execute(
                    "SELECT 1 FROM we4_information_transfers WHERE campaign_id=? AND transfer_id=?",
                    (campaign_id, parent_transfer_id),
                ).fetchone():
                    raise KeyError(f"unknown parent transfer: {parent_transfer_id}")
            world_time = self._world_time_db(db, campaign_id)
            if transfer_id:
                transfer_id = self.e._clean_id(transfer_id)
            else:
                digest = self._digest([fact_id, sender_key, receiver_key, world_time, channel, parent_transfer_id, payload or {}])[:24]
                transfer_id = f"info_{digest}"
            base_confidence = float(fact["confidence"])
            transmitted_value = self.e._loads(fact["object_value_json"])
            if sender_key:
                sender_belief = db.execute(
                    "SELECT confidence,belief_value_json FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
                    (campaign_id, sender_key, fact_id),
                ).fetchone()
                if sender_belief:
                    base_confidence = float(sender_belief["confidence"])
                    transmitted_value = self.e._loads(sender_belief["belief_value_json"])
            credibility = self._clamp(credibility, 0, 1)
            distortion = self._clamp(distortion, 0, 1)
            receiver_confidence = self._clamp(base_confidence * credibility * (1.0 - distortion), 0, 1)
            transfer_payload = dict(payload or {})
            belief_value = transfer_payload.get("belief_value", transmitted_value)
            now = self.e._now()
            db.execute(
                """INSERT INTO we4_information_transfers(
                       campaign_id,transfer_id,fact_id,sender_key,receiver_key,world_time,channel,
                       credibility,distortion,parent_transfer_id,payload_json,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(campaign_id,transfer_id) DO NOTHING""",
                (
                    campaign_id, transfer_id, fact_id, sender_key, receiver_key, world_time,
                    str(channel or "speech")[:80], credibility, distortion, parent_transfer_id,
                    self.e._dumps(transfer_payload), now,
                ),
            )
            db.execute(
                """INSERT INTO we4_beliefs(
                       campaign_id,believer_key,fact_id,belief_value_json,confidence,source_key,
                       acquired_world_time,last_confirmed_world_time,status,provenance_json,updated_at)
                   VALUES(?,?,?,?,?,?,?,NULL,'believes',?,?)
                   ON CONFLICT(campaign_id,believer_key,fact_id) DO UPDATE SET
                       belief_value_json=excluded.belief_value_json,confidence=MAX(we4_beliefs.confidence,excluded.confidence),
                       source_key=excluded.source_key,acquired_world_time=excluded.acquired_world_time,
                       status='believes',provenance_json=excluded.provenance_json,updated_at=excluded.updated_at""",
                (
                    campaign_id, receiver_key, fact_id, self.e._dumps(belief_value), receiver_confidence,
                    sender_key, world_time,
                    self.e._dumps({"transfer_id": transfer_id, "channel": channel, "distortion": distortion}), now,
                ),
            )
            transfer = db.execute(
                "SELECT * FROM we4_information_transfers WHERE campaign_id=? AND transfer_id=?",
                (campaign_id, transfer_id),
            ).fetchone()
            belief = db.execute(
                "SELECT * FROM we4_beliefs WHERE campaign_id=? AND believer_key=? AND fact_id=?",
                (campaign_id, receiver_key, fact_id),
            ).fetchone()
            t = dict(transfer)
            t.pop("request_digest", None)
            t.pop("result_json", None)
            t["payload"] = self.e._loads(t.pop("payload_json"))
            decoded_belief = self._decode_belief_row(belief)
            revision = self.e._next_revision(db, campaign_id)
            self.e._insert_event(
                db, campaign_id, revision, "information_transfer",
                f"Information transferred: {fact_id} -> {receiver_key}",
                actor_id=sender_key, target_id=receiver_key,
                payload={"transfer": t, "receiver_belief": decoded_belief},
            )
        return {"transfer": t, "receiver_belief": decoded_belief, "revision": revision}

    def knowledge_snapshot(
        self,
        campaign_id: str,
        *,
        believer: str | dict[str, Any] | None = None,
        fact_view: str = "canonical",
        subject: str | dict[str, Any] | None = None,
        fact_id: str | None = None,
        include_retracted: bool = False,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Return canonical knowledge or an explicitly believer-scoped view.

        ``fact_view="canonical"`` preserves the pre-v4.3 contract: ``facts``
        contains canonical fact rows even when ``believer`` is supplied to
        select beliefs and transfers.  ``fact_view="believer"`` is the safe
        rendering/context view.  Its ``facts`` projection contains only facts
        for which that believer has a belief row, and substitutes the belief
        value/confidence/status/provenance for canonical truth.
        """
        self.sync_existing_entities(campaign_id)
        fact_view = str(fact_view or "canonical").strip().lower()
        if fact_view not in {"canonical", "believer"}:
            raise ValueError("fact_view must be canonical or believer")
        if fact_view == "believer" and believer is None:
            raise ValueError("believer is required when fact_view=believer")
        limit = max(1, min(int(limit), 500))
        with self.e._db() as db:
            believer_key = self._ensure_entity_key_db(db, campaign_id, believer) if believer is not None else None
            subject_key = self._ensure_entity_key_db(db, campaign_id, subject) if subject is not None else None
            fact_conditions = ["campaign_id=?"]
            fact_params: list[Any] = [campaign_id]
            if subject_key:
                fact_conditions.append("subject_key=?")
                fact_params.append(subject_key)
            if fact_id:
                fact_conditions.append("fact_id=?")
                fact_params.append(self.e._clean_id(fact_id))
            if fact_view == "believer" and believer_key:
                fact_conditions.append(
                    "fact_id IN (SELECT fact_id FROM we4_beliefs WHERE campaign_id=? AND believer_key=?)"
                )
                fact_params.extend([campaign_id, believer_key])
            if not include_retracted:
                fact_conditions.append("status<>'retracted'")
            fact_params.append(limit)
            facts = [
                self._decode_fact_row(r)
                for r in db.execute(
                    "SELECT * FROM we4_facts WHERE " + " AND ".join(fact_conditions) +
                    " ORDER BY updated_at DESC,fact_id LIMIT ?",
                    fact_params,
                ).fetchall()
            ]
            beliefs: list[dict[str, Any]] = []
            if believer_key:
                sql = "SELECT * FROM we4_beliefs WHERE campaign_id=? AND believer_key=?"
                params: list[Any] = [campaign_id, believer_key]
                if fact_id:
                    sql += " AND fact_id=?"
                    params.append(self.e._clean_id(fact_id))
                if subject_key:
                    sql += " AND fact_id IN (SELECT fact_id FROM we4_facts WHERE campaign_id=? AND subject_key=?)"
                    params.extend([campaign_id, subject_key])
                sql += " ORDER BY confidence DESC,updated_at DESC,fact_id LIMIT ?"
                params.append(limit)
                beliefs = [self._decode_belief_row(r) for r in db.execute(sql, params).fetchall()]
            if fact_view == "believer":
                canonical_by_id = {item["fact_id"]: item for item in facts}
                epistemic_facts: list[dict[str, Any]] = []
                for belief in beliefs:
                    canonical = canonical_by_id.get(belief["fact_id"])
                    if canonical is None:
                        continue
                    epistemic_facts.append({
                        "campaign_id": campaign_id,
                        "fact_id": belief["fact_id"],
                        "subject_key": canonical["subject_key"],
                        "predicate": canonical["predicate"],
                        "object_type": canonical["object_type"],
                        "object_value": belief["belief_value"],
                        "confidence": belief["confidence"],
                        "status": belief["status"],
                        "provenance": belief["provenance"],
                        "believer_key": believer_key,
                        "epistemic_authority": "BELIEF",
                    })
                facts = epistemic_facts
            transfers: list[dict[str, Any]] = []
            if believer_key or fact_id:
                sql = "SELECT * FROM we4_information_transfers WHERE campaign_id=?"
                params = [campaign_id]
                if believer_key:
                    sql += " AND receiver_key=?"
                    params.append(believer_key)
                if fact_id:
                    sql += " AND fact_id=?"
                    params.append(self.e._clean_id(fact_id))
                sql += " ORDER BY world_time DESC,transfer_id DESC LIMIT ?"
                params.append(limit)
                for row in db.execute(sql, params).fetchall():
                    data = dict(row)
                    data.pop("request_digest", None)
                    data.pop("result_json", None)
                    data["payload"] = self.e._loads(data.pop("payload_json"))
                    transfers.append(data)
        return {
            "campaign_id": campaign_id,
            "believer_key": believer_key,
            "fact_view": fact_view,
            "subject_key": subject_key,
            "facts": facts,
            "beliefs": beliefs,
            "transfers": transfers,
        }

    # ------------------------------------------------------------------
    # Intent normalization and capability planning
    # ------------------------------------------------------------------

    def _normalize_intents(
        self,
        campaign_id: str,
        intents: Sequence[dict[str, Any]],
        *,
        enforce_action_contracts: bool = False,
    ) -> list[dict[str, Any]]:
        if len(intents) > 20:
            if enforce_action_contracts:
                raise ActionContractError("ACTION_INTENT_LIMIT_EXCEEDED", field="intents")
            raise ValueError("a turn may contain at most 20 intents")
        available = {m["capability_id"]: m for m in self.list_capabilities(campaign_id, enabled_only=True)}
        normalized: list[dict[str, Any]] = []
        ids: set[str] = set()
        for index, raw in enumerate(intents):
            if not isinstance(raw, dict):
                if enforce_action_contracts:
                    raise ActionContractError("ACTION_INTENT_INVALID", field=f"intents.{index}")
                raise ValueError(f"intent {index+1} must be an object")
            intent_id = str(raw.get("intent_id") or f"intent_{index+1}").strip()
            intent_id = self.e._clean_id(intent_id)
            if intent_id in ids:
                if enforce_action_contracts:
                    raise ActionContractError(
                        "ACTION_INTENT_ID_DUPLICATE", field="intent_id", intent_id=intent_id,
                    )
                raise ValueError(f"duplicate intent_id: {intent_id}")
            ids.add(intent_id)
            capability = str(raw.get("capability") or "").strip().lower()
            capability_was_explicit = bool(capability)
            intent_type = str(raw.get("type") or raw.get("intent_type") or "").strip().lower()
            if not capability:
                aliases = PUBLIC_TURN_ALIAS_TO_CAPABILITY if enforce_action_contracts else INTENT_ALIASES
                capability = aliases.get(intent_type, intent_type)
            if capability not in available:
                if enforce_action_contracts:
                    raise ActionContractError(
                        "ACTION_CAPABILITY_UNAVAILABLE", stage="availability",
                        field="capability", intent_id=intent_id,
                    )
                raise ValueError(f"intent {intent_id} routes to unavailable capability: {capability}")
            params = raw.get("parameters", raw.get("params", {}))
            if not enforce_action_contracts and not isinstance(params, dict):
                raise ValueError(f"intent {intent_id} parameters must be an object")
            depends_on = raw.get("depends_on", [])
            if not isinstance(depends_on, list) or not all(isinstance(x, str) for x in depends_on):
                if enforce_action_contracts:
                    raise ActionContractError(
                        "DEPENDENCY_INVALID", stage="dependency", field="depends_on",
                        intent_id=intent_id,
                    )
                raise ValueError(f"intent {intent_id} depends_on must be a list of intent IDs")
            requires_success_of = raw.get("requires_success_of", [])
            if not isinstance(requires_success_of, list) or not all(isinstance(x, str) for x in requires_success_of):
                if enforce_action_contracts:
                    raise ActionContractError(
                        "DEPENDENCY_INVALID", stage="dependency",
                        field="requires_success_of", intent_id=intent_id,
                    )
                raise ValueError(f"intent {intent_id} requires_success_of must be a list of intent IDs")
            clean_depends = [self.e._clean_id(x) for x in depends_on]
            clean_success = [self.e._clean_id(x) for x in requires_success_of]
            for ref in clean_success:
                if ref not in clean_depends:
                    clean_depends.append(ref)
            if enforce_action_contracts:
                implied_action = (
                    PUBLIC_TURN_ALIAS_TO_ACTION.get(intent_type)
                    if not capability_was_explicit
                    else None
                )
                if implied_action is not None and isinstance(params, Mapping):
                    supplied_action = params.get("action")
                    if supplied_action is not None and supplied_action != implied_action:
                        raise ActionContractError(
                            "ACTION_SCHEMA_INVALID",
                            field="action",
                            intent_id=intent_id,
                        )
                    params = {**params, "action": implied_action}
                try:
                    clean_params = validate_action(capability, params)
                except ActionContractError as exc:
                    raise ActionContractError(
                        exc.code, stage=exc.stage, field=exc.field, intent_id=intent_id,
                    ) from None
            else:
                clean_params = dict(params)
            estimated_minutes = raw.get("estimated_minutes")
            if estimated_minutes is not None and (
                isinstance(estimated_minutes, bool) or not isinstance(estimated_minutes, int)
            ):
                if enforce_action_contracts:
                    raise ActionContractError(
                        "ACTION_ESTIMATED_TIME_INVALID", field="estimated_minutes",
                        intent_id=intent_id,
                    )
                raise ValueError(f"intent {intent_id} estimated_minutes must be an integer")
            if not enforce_action_contracts and capability == "environment.interact" and not clean_params.get("action"):
                clean_params["action"] = intent_type if intent_type in {"ignite", "extinguish", "douse", "inspect"} else "inspect"
            if not enforce_action_contracts and capability == "economy.interact" and not clean_params.get("action"):
                clean_params["action"] = (
                    "market" if intent_type in {"shop", "trade"}
                    else intent_type if intent_type in {"buy", "sell", "quote", "market"}
                    else "inspect"
                )
            normalized.append({
                "intent_id": intent_id,
                "intent_type": intent_type or capability,
                "capability_id": capability,
                "parameters": clean_params,
                "depends_on": clean_depends,
                "requires_success_of": clean_success,
                "optional": bool(raw.get("optional", False)),
                "estimated_minutes": estimated_minutes,
                "manifest": available[capability],
            })
        known = {x["intent_id"] for x in normalized}
        for intent in normalized:
            missing = [x for x in intent["depends_on"] if x not in known]
            if missing:
                if enforce_action_contracts:
                    raise ActionContractError(
                        "DEPENDENCY_INVALID", stage="dependency", field="depends_on",
                        intent_id=intent["intent_id"],
                    )
                raise ValueError(f"intent {intent['intent_id']} has unknown dependencies: {missing}")
        return self._topological_order(
            normalized, enforce_action_contracts=enforce_action_contracts,
        )

    @staticmethod
    def _topological_order(
        intents: list[dict[str, Any]], *, enforce_action_contracts: bool = False,
    ) -> list[dict[str, Any]]:
        by_id = {x["intent_id"]: x for x in intents}
        indegree = {x["intent_id"]: 0 for x in intents}
        children: dict[str, list[str]] = defaultdict(list)
        for intent in intents:
            for dep in intent["depends_on"]:
                indegree[intent["intent_id"]] += 1
                children[dep].append(intent["intent_id"])
        order_index = {x["intent_id"]: i for i, x in enumerate(intents)}
        ready = sorted([k for k, v in indegree.items() if v == 0], key=lambda x: order_index[x])
        result: list[dict[str, Any]] = []
        while ready:
            current = ready.pop(0)
            result.append(by_id[current])
            for child in sorted(children.get(current, []), key=lambda x: order_index[x]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
                    ready.sort(key=lambda x: order_index[x])
        if len(result) != len(intents):
            if enforce_action_contracts:
                raise ActionContractError(
                    "DEPENDENCY_CYCLE", stage="dependency", field="depends_on",
                )
            raise ValueError("intent dependency graph contains a cycle")
        return result

    def capability_plan(
        self,
        campaign_id: str,
        intents: Sequence[dict[str, Any]],
        *,
        enforce_action_contracts: bool = False,
    ) -> list[dict[str, Any]]:
        normalized = self._normalize_intents(
            campaign_id, intents, enforce_action_contracts=enforce_action_contracts,
        )
        plan = []
        for order, intent in enumerate(normalized, start=1):
            manifest = intent["manifest"]
            plan.append({
                "order": order,
                "intent_id": intent["intent_id"],
                "intent_type": intent["intent_type"],
                "capability_id": intent["capability_id"],
                "mode": manifest["mode"],
                "provider": manifest["provider"],
                "engine_domain": manifest["engine_domain"],
                "requires": manifest["requires"],
                "writes": manifest["writes"],
                "context_tiers": manifest["context_tiers"],
                "depends_on": intent["depends_on"],
                "requires_success_of": intent["requires_success_of"],
                "optional": intent["optional"],
                "estimated_minutes": intent.get("estimated_minutes"),
                "parameters": intent["parameters"],
            })
        return plan
    # ------------------------------------------------------------------
    # Bounded context compiler + activation inspector
    # ------------------------------------------------------------------

    @staticmethod
    def _shrink_payload(payload: Any, max_chars: int) -> Any:
        if max_chars <= 80:
            return {"truncated": True}
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        if len(text) <= max_chars:
            return payload
        # Keep structural information and a deterministic bounded preview.
        if isinstance(payload, dict):
            result: dict[str, Any] = {"_truncated": True}
            for key in sorted(payload):
                value = payload[key]
                candidate = dict(result)
                candidate[key] = value
                if len(json.dumps(candidate, ensure_ascii=False, default=str)) <= max_chars:
                    result[key] = value
                else:
                    preview = str(value)
                    allowance = max(20, max_chars - len(json.dumps(result, ensure_ascii=False, default=str)) - len(str(key)) - 30)
                    result[key] = preview[:allowance]
                    break
            return result
        if isinstance(payload, list):
            result = []
            for value in payload:
                candidate = [*result, value]
                if len(json.dumps(candidate, ensure_ascii=False, default=str)) <= max_chars - 30:
                    result.append(value)
                else:
                    break
            return [*result, {"_truncated": True, "omitted": max(0, len(payload) - len(result))}]
        return {"value_preview": str(payload)[: max(20, max_chars - 40)], "_truncated": True}

    def _actor_ref_from_request(self, actor_kind: str | None, actor_id: str | None) -> dict[str, str] | None:
        if not actor_kind or not actor_id:
            return None
        return {"type": str(actor_kind), "id": str(actor_id)}

    def _target_refs_from_intents(self, intents: Sequence[dict[str, Any]]) -> list[str | dict[str, Any]]:
        refs: list[str | dict[str, Any]] = []
        for intent in intents:
            p = intent.get("parameters") or {}
            for key in ("entity", "subject", "believer", "receiver", "sender", "source", "target"):
                value = p.get(key)
                if isinstance(value, (str, dict)) and value:
                    refs.append(value)
            if p.get("target_kind") and p.get("target_id"):
                refs.append({"type": p["target_kind"], "id": p["target_id"]})
            if p.get("npc_id"):
                refs.append({"type": "npc", "id": p["npc_id"]})
            if p.get("faction_id"):
                refs.append({"type": "faction", "id": p["faction_id"]})
            if p.get("quest_id"):
                refs.append({"type": "quest", "id": p["quest_id"]})
            if p.get("location_id"):
                refs.append({"type": "location", "id": p["location_id"]})
            if p.get("location"):
                refs.append({"type": "location", "id": p["location"]})
        return refs

    def _resolve_location(
        self,
        campaign_id: str,
        actor_kind: str | None,
        actor_id: str | None,
        explicit_location: str | None,
    ) -> str | None:
        if explicit_location:
            return str(explicit_location)
        if actor_kind in {"character", "npc"} and actor_id:
            try:
                actor = self.e.get_actor(campaign_id, actor_kind, actor_id)
                value = actor.get("location")
                if value and value != "unknown":
                    return str(value)
            except (KeyError, ValueError):
                return None
        return None

    @staticmethod
    def _public_npc_payload(npc: dict[str, Any]) -> dict[str, Any]:
        private = {
            "beliefs",
            "goals",
            "routine",
            "memory",
            "cognition",
            "hp",
            "max_hp",
            "ac",
            "faction_id",
        }
        result = {k: v for k, v in npc.items() if k not in private}
        if isinstance(result.get("stats"), dict):
            result["stats"] = {k: v for k, v in result["stats"].items() if k != "population_embedding"}
        return result

    @staticmethod
    def _public_faction_payload(faction: dict[str, Any]) -> dict[str, Any]:
        private = {"goals", "state"}
        return {k: v for k, v in faction.items() if k not in private}

    @staticmethod
    def _public_active_scene_payload(
        scene: Any, actor_kind: str | None, actor_id: str | None
    ) -> dict[str, Any] | None:
        """Project scene geometry without leaking arbitrary authored feature state.

        Public scene-object discovery is capability-owned by ``player.interact``.
        A generic context packet consequently never promotes hidden features or
        author notes into player knowledge just because an active scene exists.
        """
        if not isinstance(scene, Mapping):
            return None
        result = {
            key: copy.deepcopy(scene.get(key))
            for key in ("id", "location_id", "scene_type", "status", "radius_m", "entity_limit")
            if key in scene
        }
        if actor_kind == "character" and actor_id:
            result["controlled_entity"] = next(
                (
                    {
                        key: copy.deepcopy(entity.get(key))
                        for key in ("actor_kind", "actor_id", "x", "y", "z", "zone", "stance")
                        if key in entity
                    }
                    for entity in scene.get("entities", [])
                    if isinstance(entity, Mapping)
                    and entity.get("actor_kind") == actor_kind
                    and entity.get("actor_id") == actor_id
                ),
                None,
            )
        return result

    def _sync_safe_knowledge_fts(self, db: "sqlite3.Connection", campaign_id: str, snapshot_revision: int) -> int:
        """Index only public/world, non-secret knowledge claims.

        Private entity beliefs and GM secrets never enter the searchable corpus.
        The operation is deterministic and version-pinned by context_index_state.
        """
        row = db.execute("SELECT fts_revision FROM context_index_state WHERE campaign_id=?", (campaign_id,)).fetchone()
        current = int(row["fts_revision"]) if row else -1
        if current != snapshot_revision:
            db.execute("DELETE FROM knowledge_fts WHERE campaign_id=?", (campaign_id,))
            rows = db.execute(
                """SELECT claim_id,subject_key,predicate,object_json FROM knowledge_claims
                   WHERE campaign_id=? AND status='active' AND superseded_revision IS NULL
                     AND sensitivity='NORMAL' AND principal_scope_type='WORLD'
                   ORDER BY claim_id""",
                (campaign_id,),
            ).fetchall()
            for claim in rows:
                db.execute(
                    "INSERT INTO knowledge_fts(campaign_id,claim_id,subject_key,predicate,object_text) VALUES(?,?,?,?,?)",
                    (campaign_id, claim["claim_id"], claim["subject_key"], claim["predicate"], claim["object_json"]),
                )
            db.execute(
                """INSERT INTO context_index_state(campaign_id,campaign_revision,fts_revision,vector_revision,updated_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(campaign_id) DO UPDATE SET
                     campaign_revision=excluded.campaign_revision,fts_revision=excluded.fts_revision,updated_at=excluded.updated_at""",
                (campaign_id, snapshot_revision, snapshot_revision, 0, self.e._now()),
            )
        return snapshot_revision

    def _fts_claim_candidates(self, db: "sqlite3.Connection", campaign_id: str, search_text: str, limit: int = 20) -> list[dict[str, Any]]:
        tokens = re.findall(r"[A-Za-z0-9_]{2,}", str(search_text or "").lower())[:8]
        if not tokens:
            return []
        query = " OR ".join(tokens)
        try:
            ids = [r["claim_id"] for r in db.execute(
                "SELECT claim_id FROM knowledge_fts WHERE campaign_id=? AND knowledge_fts MATCH ? ORDER BY bm25(knowledge_fts),claim_id LIMIT ?",
                (campaign_id, query, max(1, min(int(limit), 100))),
            ).fetchall()]
        except sqlite3.OperationalError as exc:
            logger.warning("Safe knowledge FTS query unavailable for campaign %s: %s", campaign_id, exc)
            return []
        out: list[dict[str, Any]] = []
        for claim_id in ids:
            row = db.execute(
                "SELECT * FROM knowledge_claims WHERE campaign_id=? AND claim_id=?",
                (campaign_id, claim_id),
            ).fetchone()
            if row:
                d = dict(row)
                d["object"] = self.e._loads(d.pop("object_json"))
                out.append(d)
        return out

    def _quest_projection_freshness(self, campaign_id: str) -> dict[str, Any]:
        """Describe only whether the bounded quest cursor has due work.

        Event identifiers and counts remain private. Callers invoke this only
        when a public quest projection is already present, so the marker cannot
        disclose the existence or activity of private quests.
        """

        with self.e._db() as db:
            active_work = db.execute(
                """SELECT 1 FROM quests q JOIN quest_nodes n
                     ON n.campaign_id=q.campaign_id AND n.quest_id=q.id
                   WHERE q.campaign_id=? AND q.status='active'
                     AND n.status IN ('inactive','active') LIMIT 1""",
                (campaign_id,),
            ).fetchone()
            if active_work is None:
                return {
                    "freshness": "fresh",
                    "backlog_remaining": False,
                    "bounded": True,
                }
            campaign = db.execute(
                "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if campaign is None:
                raise KeyError(f"unknown campaign: {campaign_id}")
            cursor = db.execute(
                "SELECT last_event_id FROM quest_event_cursors WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()
            last_event_id = int(cursor["last_event_id"]) if cursor else 0
            next_event = db.execute(
                """SELECT world_time FROM events
                   WHERE campaign_id=? AND id>? ORDER BY id LIMIT 1""",
                (campaign_id, last_event_id),
            ).fetchone()
        backlog_remaining = bool(
            next_event is not None
            and datetime.fromisoformat(str(next_event["world_time"]))
            <= datetime.fromisoformat(str(campaign["world_time"]))
        )
        return {
            "freshness": "stale" if backlog_remaining else "fresh",
            "backlog_remaining": backlog_remaining,
            "bounded": True,
        }

    @staticmethod
    def _quest_freshness_from_context(context: Mapping[str, Any]) -> dict[str, Any]:
        for tier in ("HOT", "WARM", "COLD", "ARCHIVE"):
            for item in context.get("context", {}).get(tier, []):
                if item.get("kind") == "quest_projection_freshness":
                    payload = item.get("payload")
                    if isinstance(payload, Mapping):
                        return dict(payload)
        return {"freshness": "fresh", "backlog_remaining": False, "bounded": True}

    def _public_actor_quest_context(
        self,
        campaign_id: str,
        actor_id: str,
        location_id: str | None,
        location_record: Mapping[str, Any] | None,
        *,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Return a bounded public quest window owned by or local to the actor."""

        limit = max(1, min(int(limit), 50))
        region = (
            location_record.get("region")
            if isinstance(location_record, Mapping)
            else location_id
        )
        visibility_join = """LEFT JOIN quest_runtime_instances r
                                  ON r.campaign_id=q.campaign_id AND r.quest_id=q.id"""
        public_filter = "COALESCE(r.visibility,'public')='public'"
        runtime = QuestRuntimeKernel(self.e)
        with self.e._db() as db:
            owned_total = int(
                db.execute(
                    f"""SELECT COUNT(*) FROM quests q {visibility_join}
                         WHERE q.campaign_id=? AND q.status='active'
                           AND q.owner_id=? AND {public_filter}""",
                    (campaign_id, actor_id),
                ).fetchone()[0]
            )
            owned_rows = db.execute(
                f"""SELECT q.id FROM quests q {visibility_join}
                     WHERE q.campaign_id=? AND q.status='active'
                       AND q.owner_id=? AND {public_filter}
                     ORDER BY q.updated_at DESC,q.id LIMIT ?""",
                (campaign_id, actor_id, limit),
            ).fetchall()
            owned = [
                runtime.public_projection_db(db, campaign_id, str(row["id"]))
                for row in owned_rows
            ]

            remaining = max(0, limit - len(owned))
            local_total = 0
            local: list[dict[str, Any]] = []
            if location_id is not None:
                local_total = int(
                    db.execute(
                        f"""SELECT COUNT(*) FROM quests q {visibility_join}
                             WHERE q.campaign_id=? AND q.status='active'
                               AND q.owner_id IS NULL
                               AND (q.region=? OR q.region IS NULL)
                               AND {public_filter}""",
                        (campaign_id, region),
                    ).fetchone()[0]
                )
                if remaining:
                    local_rows = db.execute(
                        f"""SELECT q.id FROM quests q {visibility_join}
                             WHERE q.campaign_id=? AND q.status='active'
                               AND q.owner_id IS NULL
                               AND (q.region=? OR q.region IS NULL)
                               AND {public_filter}
                             ORDER BY q.updated_at DESC,q.id LIMIT ?""",
                        (campaign_id, region, remaining),
                    ).fetchall()
                    local = [
                        runtime.public_projection_db(db, campaign_id, str(row["id"]))
                        for row in local_rows
                    ]

        returned = len(owned) + len(local)
        total = owned_total + local_total
        return {
            "owned": owned,
            "local_unowned": local,
            "window": {
                "limit": limit,
                "total_count": total,
                "returned_count": returned,
                "owned_total_count": owned_total,
                "local_unowned_total_count": local_total,
                "truncated": total > returned,
            },
        }

    def compile_context(
        self,
        campaign_id: str,
        *,
        actor_kind: str | None = None,
        actor_id: str | None = None,
        viewer_kind: str | None = None,
        viewer_id: str | None = None,
        location_id: str | None = None,
        intents: Sequence[dict[str, Any]] = (),
        capability_ids: Sequence[str] = (),
        max_chars: int = 14_000,
        include_archive: bool = False,
        turn_id: str | None = None,
        enforce_action_contracts: bool = False,
    ) -> dict[str, Any]:
        """Compile a deterministic, authorization-first context packet.

        HOT mandatory state is exact and never summarized. If that projection
        cannot fit, compilation fails with CONTEXT_BUDGET_UNSAT. Unauthorized
        candidates are rejected before ranking and their payloads are not stored
        in receipts.
        """
        started = time.perf_counter()
        self.e._ensure_campaign_exists(campaign_id)
        if enforce_action_contracts and actor_kind == "character" and actor_id:
            if not self._public_save_matches(campaign_id, actor_id):
                # An execute rejection still needs a receipt digest, never a
                # character sheet or actor-scoped provider projections.
                if intents and turn_id:
                    return {
                        "actor_key": self._entity_key(actor_kind, actor_id),
                        "context": {}, "digest": self._digest({}),
                    }
                raise ActionContractError(
                    "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization"
                )
        max_chars = max(2_000, min(int(max_chars), 60_000))
        principal = resolve_principal(viewer_kind, viewer_id, actor_kind=actor_kind, actor_id=actor_id)
        privileged_view = principal.kind in {"gm", "system"}

        # Trusted callers retain legacy projection synchronization. Public action
        # admission must remain read-only and happens before context compilation.
        if not enforce_action_contracts:
            self.sync_existing_entities(campaign_id)
        normalized_intents = (
            self._normalize_intents(
                campaign_id,
                intents,
                enforce_action_contracts=enforce_action_contracts,
            )
            if intents
            else []
        )
        requested_caps = list(dict.fromkeys([*(capability_ids or []), *[x["capability_id"] for x in normalized_intents]]))
        # Public/player context is always anchored to the controlled actor's
        # authoritative location.  A caller-supplied location is only a trusted
        # inspector hint; it cannot become a remote/private scene oracle and it
        # cannot leave post-move narration stuck at the departed location.
        location_id = self._resolve_location(
            campaign_id,
            actor_kind,
            actor_id,
            None if enforce_action_contracts and actor_kind in {"character", "npc"} else location_id,
        )
        actor_ref = self._actor_ref_from_request(actor_kind, actor_id)
        plan_hash = self._digest({
            "intents": [
                {k: intent[k] for k in ("intent_id", "intent_type", "capability_id", "parameters", "depends_on", "optional")}
                for intent in normalized_intents
            ],
            "capabilities": requested_caps,
            "location_id": location_id,
        })

        candidates: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        seen: set[str] = set()

        def add(
            tier: str, kind: str, item_id: str, priority: int, payload: Any, reason: str, *,
            mandatory: bool = False, authority: str = "CANONICAL_STATE", sensitivity: str = "NORMAL",
            scope_type: str = "PUBLIC", scope_kind: str | None = None, scope_id: str | None = None,
            dependencies: Sequence[str] = (), source: str = "world_engine", source_revision: int | None = None,
        ) -> None:
            tier = tier.upper()
            if tier not in TIER_ORDER or item_id in seen or payload in (None, {}, []):
                return
            if tier == "ARCHIVE" and not include_archive:
                return
            seen.add(item_id)
            candidates.append({
                "tier": tier, "kind": kind, "item_id": item_id, "candidate_id": item_id,
                "priority": int(priority), "payload": self._stable_payload(payload),
                "activation_reason": reason, "mandatory": bool(mandatory), "authority": authority,
                "sensitivity": sensitivity.upper(), "scope_type": scope_type.upper(),
                "scope_kind": scope_kind, "scope_id": scope_id, "dependencies": list(dependencies),
                "source": source, "source_revision": int(source_revision if source_revision is not None else snapshot_revision),
            })

        with _shared_turn_lock(self.e), self.e._turn_lock:
            with self.e._db() as snapshot_db:
                crow = snapshot_db.execute("SELECT revision FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
                if not crow:
                    raise KeyError(f"unknown campaign: {campaign_id}")
                snapshot_revision = int(crow["revision"])
                if enforce_action_contracts and actor_kind == "character" and actor_id:
                    from .creature_access import current
                    creature = current(snapshot_db, self.e, campaign_id, actor_id)
                    if creature is not None:
                        # No human memory, town, inventory or quest projections.
                        packet = {"campaign_id": campaign_id, "actor_key": self._entity_key(actor_kind, actor_id),
                                  "snapshot_revision": snapshot_revision, "location_id": location_id,
                                  "context": {"HOT": [{"kind": "creature", "payload": creature}],
                                              "WARM": [], "COLD": [], "ARCHIVE": []}}
                        digest = self._digest(packet)
                        return {**packet, "digest": digest, "compile_hash": digest}
                available_public = (
                    available_public_capabilities_db(snapshot_db, campaign_id)
                    if enforce_action_contracts else frozenset()
                )
                # Zero means no shared search index participated in this
                # compilation. Until knowledge search has a principal-scoped
                # index, only privileged inspectors may use the WORLD corpus.
                index_revision = 0

            world_context = self.e.get_world_context(
                campaign_id,
                location_id,
                event_limit=20,
                entity_limit=40,
                public_only=enforce_action_contracts,
                viewer_kind=(
                    actor_kind
                    if enforce_action_contracts and actor_kind in {"character", "npc"}
                    else None
                ),
                viewer_id=(
                    actor_id
                    if enforce_action_contracts and actor_kind in {"character", "npc"}
                    else None
                ),
            )
            add(
                "HOT", "campaign", f"campaign:{campaign_id}", 1000,
                world_context.get("campaign"),
                "public campaign clock/revision with weather authority declared",
                mandatory=True, scope_type="WORLD",
            )

            if requested_caps:
                manifests = []
                for cap in requested_caps:
                    m = self.get_capability(campaign_id, cap)
                    manifests.append({k: m[k] for k in ("capability_id", "mode", "provider", "engine_domain", "version", "requires", "writes", "context_tiers")})
                add("HOT", "capability_plan", "capabilities:requested", 995, manifests, "activated capability contracts", mandatory=True)
            if {"narrative.manage", "npc.dialogue.context"}.intersection(requested_caps):
                add(
                    "HOT", "narrative_config", "narrative:config", 992,
                    self.e.get_narrative_config(campaign_id),
                    "narrative rendering, agency and quality contract requested",
                    scope_type="WORLD",
                )
                add(
                    "WARM", "narrative_director_state", "narrative:director_state", 808,
                    self.e.narrative_dispatch("get_director_state", campaign_id, {}),
                    "recent accepted beat/tension history",
                    scope_type="WORLD",
                )

            if actor_ref:
                try:
                    actor_sheet = (
                        self.e.get_character_sheet(campaign_id, actor_id, public_only=enforce_action_contracts)
                        if actor_kind == "character" else self.e.get_npc_sheet(campaign_id, actor_id)
                    )
                    if actor_kind == "npc" and principal.kind not in {"gm", "system", "npc"}:
                        actor_sheet = self._public_npc_payload(actor_sheet)
                    add("HOT", "actor", f"actor:{actor_kind}:{actor_id}", 990, actor_sheet, "acting entity exact state", mandatory=True,
                        sensitivity="PRIVATE", scope_type="ENTITY", scope_kind=actor_kind, scope_id=actor_id)
                except (KeyError, ValueError):
                    pass

            if actor_kind == "character" and actor_id:
                from .equipment import EquipmentKernel

                with self.e._db() as db:
                    equipment_snapshot = EquipmentKernel(self.e).snapshot_db(
                        db,
                        campaign_id,
                        "character",
                        actor_id,
                        limit=16,
                        public_actor_kind="character" if enforce_action_contracts else None,
                        public_actor_id=actor_id if enforce_action_contracts else None,
                    )
                equipment_requested = "equipment.interact" in requested_caps
                # Exact equipped-unit state is already present in the mandatory
                # actor sheet.  Keep this companion projection focused on the
                # canonical operation contract and currently usable item options.
                equipment_context = {
                    "contract_version": equipment_snapshot["contract_version"],
                    "actor_kind": "character",
                    "actor_id": actor_id,
                    "profile_available": equipment_snapshot["profile_available"],
                    "operations": equipment_snapshot["operations"],
                    "options": equipment_snapshot["options"],
                    "maintenance": equipment_snapshot.get("maintenance", {}),
                    "truncated": equipment_snapshot["truncated"],
                    "limit": equipment_snapshot["limit"],
                    "equipped_units_basis": "actor_sheet.equipment.units",
                }
                add(
                    "HOT" if equipment_requested else "WARM",
                    "equipment_options",
                    f"equipment:character:{actor_id}",
                    956 if equipment_requested else 825,
                    equipment_context,
                    "controlled character's bounded canonical equipment operations and owned item options",
                    mandatory=equipment_requested,
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    scope_kind="character",
                    scope_id=actor_id,
                )

            target_refs = self._target_refs_from_intents(normalized_intents)
            if "npc.dialogue.context" in requested_caps:
                for intent in normalized_intents:
                    params = intent.get("parameters") or {}
                    npc_id = params.get("npc_id") or params.get("target_id")
                    if not npc_id:
                        continue
                    try:
                        voice = self.e.narrative_dispatch("get_voice", campaign_id, {"npc_id": npc_id})
                        add(
                            "HOT", "npc_voice_profile", f"narrative:voice:{npc_id}", 988, voice,
                            "dialogue target voice profile and original anchors",
                            scope_type="WORLD",
                        )
                    except (KeyError, ValueError):
                        pass
            resolved_target_keys: list[str] = []
            with self.e._db() as db:
                actor_key = None
                if actor_ref:
                    try: actor_key = self._ensure_entity_key_db(db, campaign_id, actor_ref)
                    except (KeyError, ValueError): actor_key = None
                for ref in target_refs:
                    try: key = self._ensure_entity_key_db(db, campaign_id, ref)
                    except (KeyError, ValueError): continue
                    if key not in resolved_target_keys:
                        resolved_target_keys.append(key)
                        row = db.execute("SELECT * FROM we4_entities WHERE campaign_id=? AND entity_key=?", (campaign_id, key)).fetchone()
                        if row:
                            add("HOT", "target_entity", f"target:{key}", 980, self._decode_entity_row(row), "explicit target in player intent", mandatory=False)
                for key in [x for x in [actor_key, *resolved_target_keys] if x]:
                    add("WARM", "we4_relations", f"relations:{key}", 790, self._relations_db(db, campaign_id, key, direction="both", limit=60), f"relations connected to {key}")

            # `get_world_context` is also used by trusted/internal callers and
            # therefore carries rule state for every local actor.  A player
            # turn must receive only its controlled character's exact rule
            # resources, effects, and action economy; nearby actors' pools
            # would disclose private tactical state (and, after a rest,
            # recovery policy) without an authored observation.
            public_rules_state = copy.deepcopy(world_context.get("rules_state") or {})
            if actor_kind == "character" and actor_id:
                public_rules_state["actors"] = [
                    row for row in public_rules_state.get("actors", [])
                    if isinstance(row, Mapping)
                    and row.get("kind") == "character"
                    and row.get("id") == actor_id
                ]
                public_rules_state["turn_states"] = [
                    row for row in public_rules_state.get("turn_states", [])
                    if isinstance(row, Mapping)
                    and row.get("actor_kind") == "character"
                    and row.get("actor_id") == actor_id
                ]

            public_scene = (
                world_context.get("active_scene")
                if privileged_view
                else self._public_active_scene_payload(
                    world_context.get("active_scene"), actor_kind, actor_id
                )
            )
            add("HOT", "location", f"location:{location_id or 'none'}", 970, world_context.get("location_record"), "active/requested location", mandatory=bool(location_id))
            add("HOT", "scene", "scene:active", 965, public_scene, "active scene player-safe geometry", mandatory=bool(public_scene))
            add("HOT", "combat", "combat:active", 960, world_context.get("active_combats"), "active combat exact state", mandatory=bool(world_context.get("active_combats")))
            add("HOT", "rules_state", "rules:local", 955, public_rules_state, "controlled character deterministic rules state", mandatory=any(c.startswith("rules.") or c.startswith("combat.") for c in requested_caps))

            raw_player_scene = world_context.get("player_scene")
            if actor_kind == "character" and actor_id and isinstance(raw_player_scene, Mapping):
                actor_scenes = [
                    copy.deepcopy(scene)
                    for scene in raw_player_scene.get("actor_scenes", [])
                    if isinstance(scene, Mapping)
                    and isinstance(scene.get("actor"), Mapping)
                    and scene["actor"].get("kind") == "character"
                    and scene["actor"].get("id") == actor_id
                ][:1]
                if actor_scenes:
                    action_candidates = actor_scenes[0].pop("action_candidates", [])
                    details = {
                        key: copy.deepcopy(raw_player_scene.get(key))
                        for key in ("detail_contract", "epistemic_basis", "layout", "features", "service_discovery")
                        if raw_player_scene.get(key) is not None
                    }
                    details["action_candidates"] = action_candidates
                    add(
                        "WARM", "local_scene_detail", f"scene_detail:character:{actor_id}",
                        830, details, "persisted local map and authored visible features; options do not grant authority",
                        sensitivity="PRIVATE", scope_type="ENTITY", scope_kind="character", scope_id=actor_id,
                    )
                    player_scene = {
                        "contract_version": raw_player_scene.get("contract_version"),
                        "location_id": raw_player_scene.get("location_id"),
                        "actor_scenes": actor_scenes,
                        "exits": copy.deepcopy(raw_player_scene.get("exits", [])),
                        "buildings": copy.deepcopy(raw_player_scene.get("buildings", [])),
                        "services": copy.deepcopy(raw_player_scene.get("services", [])),
                        "limits": copy.deepcopy(raw_player_scene.get("limits", {})),
                    }
                    # Keep route inputs and the layout/route namespace boundary
                    # in the mandatory player packet.  Full local geometry stays
                    # WARM in ``local_scene_detail``; a local layout is never a
                    # tactical grid or a ``space.route`` map reference.
                    layout = raw_player_scene.get("layout")
                    if isinstance(layout, Mapping):
                        player_scene["layout_route_contract"] = {
                            "routable": bool(layout.get("routable", False)),
                            "route_map_id": layout.get("route_map_id"),
                            "coordinates_interchangeable_with_combat": bool(
                                layout.get("coordinates_interchangeable_with_combat", False)
                            ),
                        }
                    player_scene["route_maps"] = copy.deepcopy(
                        actor_scenes[0].get("route_maps", [])
                    )
                    add(
                        "HOT",
                        "player_scene",
                        f"player_scene:character:{actor_id}",
                        958,
                        player_scene,
                        "controlled actor's bounded local affordances, exits, buildings and services",
                        mandatory=True,
                        sensitivity="PRIVATE",
                        scope_type="ENTITY",
                        scope_kind="character",
                        scope_id=actor_id,
                    )

            if enforce_action_contracts and actor_kind == "character" and actor_id:
                for registered_provider in PUBLIC_ACTION_REGISTRY:
                    if registered_provider.capability_id not in available_public:
                        continue
                    if registered_provider.context_projector is None:
                        continue
                    try:
                        registered_projection = registered_provider.context_projector(
                            self.e, campaign_id, actor_kind, actor_id
                        )
                    except (KeyError, PermissionError, TypeError, ValueError):
                        continue
                    if not isinstance(registered_projection, Mapping):
                        continue
                    is_requested = registered_provider.capability_id in requested_caps
                    add(
                        "HOT" if is_requested else "WARM",
                        "player_domain",
                        f"player_domain:{registered_provider.capability_id}:{actor_id}",
                        registered_provider.priority,
                        registered_projection,
                        registered_provider.discovery.projection,
                        mandatory=is_requested,
                        sensitivity="PRIVATE",
                        scope_type="ENTITY",
                        scope_kind="character",
                        scope_id=actor_id,
                    )

            add("WARM", "local_characters", "actors:characters", 820, world_context.get("characters"), "local living characters")
            public_npcs = [self._public_npc_payload(x) for x in (world_context.get("npcs") or [])]
            add("WARM", "local_npcs", "actors:npcs", 815, public_npcs, "local living NPC public state")
            for cognition in world_context.get("npc_cognition") or []:
                npc_id = cognition.get("npc_id") or cognition.get("id")
                if npc_id:
                    add("WARM", "npc_cognition", f"npc:cognition:{npc_id}", 810, cognition, "private NPC cognition", sensitivity="PRIVATE", scope_type="ENTITY", scope_kind="npc", scope_id=str(npc_id))
            active_quests = world_context.get("active_quests") or []
            if enforce_action_contracts and actor_kind == "character" and actor_id:
                actor_quests = self._public_actor_quest_context(
                    campaign_id,
                    actor_id,
                    location_id,
                    world_context.get("location_record"),
                )
                owned_quests = actor_quests["owned"]
                local_quests = actor_quests["local_unowned"]
                add(
                    "HOT", "quests", f"quests:owned:character:{actor_id}", 957,
                    owned_quests, "controlled actor's public active quests across regions",
                    sensitivity="PRIVATE", scope_type="ENTITY",
                    scope_kind="character", scope_id=actor_id,
                )
                add(
                    "WARM", "quests", "quests:active", 805,
                    local_quests, "local unowned public active quest branches",
                )
                add(
                    "WARM", "quest_window", f"quests:window:character:{actor_id}", 804,
                    actor_quests["window"], "bounded actor-owned and local public quest window",
                    sensitivity="PRIVATE", scope_type="ENTITY",
                    scope_kind="character", scope_id=actor_id,
                )
                public_quests = [*owned_quests, *local_quests]
            else:
                add("WARM", "quests", "quests:active", 805, active_quests, "active quest branches")
                public_quests = [
                    quest
                    for quest in active_quests
                    if isinstance(quest, Mapping)
                    and quest.get("visibility") == "public"
                    and not quest.get("redacted")
                ]
            if actor_kind == "character" and actor_id and public_quests:
                add(
                    "HOT",
                    "quest_projection_freshness",
                    f"quests:freshness:character:{actor_id}",
                    959,
                    self._quest_projection_freshness(campaign_id),
                    "controlled actor's bounded public quest projection freshness",
                    mandatory=True,
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    scope_kind="character",
                    scope_id=actor_id,
                )
            add("WARM", "directors", "directors:active", 800, world_context.get("directors"), "internal regional authority stack", sensitivity="PRIVATE", scope_type="GM")
            add("WARM", "world_graph", "world:graph", 795, world_context.get("world_graph"), "nearby geography and route data")
            add("WARM", "world_state", "world:location_state", 785, world_context.get("location_world_state"), "current location state")
            add("HOT" if "environment.interact" in requested_caps else "WARM", "environment", "world:environment", 900 if "environment.interact" in requested_caps else 788, world_context.get("environment"), "player-safe local weather and location-level environmental effects", mandatory="environment.interact" in requested_caps)
            if world_context.get("economy") or "economy.interact" in requested_caps:
                add("HOT" if "economy.interact" in requested_caps else "WARM", "economy", "world:economy", 899 if "economy.interact" in requested_caps else 787, world_context.get("economy"), "local public markets, finite stock, quotes, and logistics", mandatory="economy.interact" in requested_caps)
            if world_context.get("population") or "population.inspect" in requested_caps:
                add("HOT" if "population.inspect" in requested_caps else "WARM", "population", "world:population", 898 if "population.inspect" in requested_caps else 786, world_context.get("population"), "actor-local aggregate cohorts, labor, services, and settlement state", mandatory="population.inspect" in requested_caps)
            add("WARM", "social_history", "social:recent", 775, world_context.get("recent_social_history"), "causal relationship history")
            if privileged_view:
                add(
                    "WARM", "events", "events:recent", 770,
                    world_context.get("recent_events"),
                    "recent authoritative events for privileged inspector",
                    sensitivity="PRIVATE", scope_type="GM",
                )
            add("WARM", "content_gaps", "authoring:gaps", 720, world_context.get("open_content_gaps"), "internal lazy-authoring gaps", sensitivity="PRIVATE", scope_type="GM")
            factions = [self._public_faction_payload(x) for x in (world_context.get("factions") or [])]
            add("COLD", "factions", "factions:regional", 620, factions, "regional public faction state")
            add("COLD", "market", "economy:market", 610, world_context.get("market_prices"), "internal resource-reserve estimates; not market quotes or purchasable stock", sensitivity="PRIVATE", scope_type="GM")
            add("COLD", "lifecycle", "population:lifecycle", 600, world_context.get("npc_lifecycle"), "local lifecycle state", sensitivity="PRIVATE", scope_type="GM")
            add("COLD", "tracking", "world:tracking", 590, world_context.get("world_tracking"), "aggregate world tracking")
            add("COLD", "world_bible", "world:bible", 580, world_context.get("world_bible"), "setting canon and constraints")

            if actor_ref:
                try:
                    knowledge = self.knowledge_snapshot(
                        campaign_id,
                        believer=actor_ref,
                        fact_view="believer",
                        limit=100,
                        include_retracted=include_archive,
                    )
                    add("WARM", "knowledge", "knowledge:actor", 830, knowledge, "controlled actor beliefs and provenance", sensitivity="PRIVATE", scope_type="ENTITY", scope_kind=actor_kind, scope_id=actor_id)
                except (KeyError, ValueError):
                    pass

            # The current FTS corpus contains global WORLD truth and has no
            # principal partition. Fail closed for players/entities until a
            # per-principal index exists; their explicit belief snapshot above
            # remains the only knowledge candidate source.
            if privileged_view:
                search_text = " ".join(str(v) for i in normalized_intents for v in (i.get("parameters") or {}).values() if isinstance(v, (str, int, float)))
                with self.e._write_db() as db:
                    index_revision = self._sync_safe_knowledge_fts(db, campaign_id, snapshot_revision)
                    for claim in self._fts_claim_candidates(db, campaign_id, search_text, limit=20):
                        add("WARM", "knowledge_claim", f"claim:{claim['claim_id']}", 760, claim, "FTS5 privileged WORLD knowledge match", authority=claim["authority"], sensitivity="PRIVATE", scope_type="GM", source_revision=int(claim["learned_revision"] or 0))

            # Events have no visibility model. Do not create even redacted
            # event candidates for non-privileged viewers.
            if include_archive and privileged_view:
                with self.e._db() as db:
                    archive_events = []
                    for row in db.execute("SELECT * FROM events WHERE campaign_id=? ORDER BY revision DESC,id DESC LIMIT 100 OFFSET 20", (campaign_id,)).fetchall():
                        data = dict(row)
                        data["payload"] = self.e._loads(data.pop("payload_json"))
                        archive_events.append(data)
                    add("ARCHIVE", "events", "events:archive", 300, archive_events, "older event history for privileged inspector", scope_type="GM", sensitivity="PRIVATE")

            # Authorization happens before scoring/ranking. Unauthorized payloads
            # are discarded and only redacted exclusion metadata survives.
            authorized: list[dict[str, Any]] = []
            for candidate in candidates:
                ok, reason_code = authorize_candidate(candidate, principal)
                if not ok:
                    if candidate.get("mandatory"):
                        raise ValueError(f"CONTEXT_AUTH_UNSAT: mandatory candidate {candidate['item_id']} is not authorized ({reason_code})")
                    excluded.append({"item_id": candidate["item_id"], "tier": candidate["tier"], "kind": candidate["kind"], "reason": reason_code, "authorized": False})
                    continue
                components = {
                    "intent": 10000 if candidate["tier"] == "HOT" else (8500 if candidate["tier"] == "WARM" else 5000),
                    "importance": max(0, min(10000, candidate["priority"] * 10)),
                    "proximity": 10000 if candidate["tier"] in {"HOT", "WARM"} else 5000,
                    "recency": 10000 if candidate["source_revision"] >= snapshot_revision else 7000,
                    "continuity": 9000 if candidate["kind"] in {"actor", "scene", "combat", "knowledge"} else 6000,
                }
                candidate["score_components"] = components
                candidate["fixed_point_score"] = fixed_point_score(components)
                authorized.append(candidate)

            authorized.sort(key=lambda x: (TIER_ORDER[x["tier"]], 0 if x["mandatory"] else 1, -x["fixed_point_score"], -x["source_revision"], x["item_id"]))

            def envelope(candidate: dict[str, Any]) -> tuple[dict[str, Any], int]:
                out = {k: v for k, v in candidate.items() if k not in {"payload", "priority", "scope_type", "scope_kind", "scope_id", "sensitivity"}}
                out["principal_scope"] = {"type": candidate["scope_type"], "entity_kind": candidate["scope_kind"], "entity_id": candidate["scope_id"]}
                out["sensitivity"] = candidate["sensitivity"]
                out["payload"] = candidate["payload"]
                out["char_count"] = 0
                for _ in range(4):
                    n = len(self._canonical(out))
                    if out["char_count"] == n: break
                    out["char_count"] = n
                n = len(self._canonical(out)); out["char_count"] = n
                return out, len(self._canonical(out))

            prepared = [(c, *envelope(c)) for c in authorized]
            mandatory_cost = sum(size for c, _e, size in prepared if c["mandatory"])
            if mandatory_cost > max_chars:
                if enforce_action_contracts:
                    raise ContextBudgetError(max_chars)
                raise ValueError(f"CONTEXT_BUDGET_UNSAT: mandatory exact projection requires {mandatory_cost} chars but budget is {max_chars}")

            included: list[dict[str, Any]] = []
            used = 0
            for candidate, env, size in prepared:
                if candidate["mandatory"] or used + size <= max_chars:
                    included.append(env); used += size
                else:
                    excluded.append({"item_id": candidate["item_id"], "tier": candidate["tier"], "kind": candidate["kind"], "reason": "BUDGET", "authorized": True, "char_count": size})

            end_revision = self._campaign_revision(campaign_id)
            if end_revision != snapshot_revision:
                raise ValueError(f"CONTEXT_SNAPSHOT_CHANGED: revision moved from {snapshot_revision} to {end_revision}")

            grouped = {tier: [x for x in included if x["tier"] == tier] for tier in TIER_ORDER}
            compile_basis = {"compiler_version": CONTEXT_COMPILER_VERSION, "campaign_id": campaign_id, "snapshot_revision": snapshot_revision, "plan_hash": plan_hash, "principal": principal.as_dict(), "budget_chars": max_chars, "included": included}
            compile_hash = self._digest(compile_basis)
            compilation_id = f"ctx_{compile_hash[:24]}"
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            counts = {"generated": len(candidates), "authorized": len(authorized), "included": len(included), "excluded": len(excluded)}

            with self.e._write_db() as db:
                db.execute(
                    """INSERT INTO context_compile_receipts(campaign_id,compile_id,compiler_version,snapshot_revision,index_revision,plan_hash,principal_json,requested_budget,usable_budget,used_chars,compile_hash,counts_json,timing_json,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(campaign_id,compile_id) DO UPDATE SET used_chars=excluded.used_chars,counts_json=excluded.counts_json,timing_json=excluded.timing_json""",
                    (campaign_id, compilation_id, CONTEXT_COMPILER_VERSION, snapshot_revision, index_revision, plan_hash, self.e._dumps(principal.as_dict()), max_chars, max_chars, used, compile_hash, self.e._dumps(counts), self.e._dumps({"total": elapsed_ms}), self.e._now()),
                )
                db.execute("DELETE FROM context_compile_items WHERE campaign_id=? AND compile_id=?", (campaign_id, compilation_id))
                included_ids = {x["item_id"] for x in included}
                excluded_map = {x["item_id"]: x for x in excluded}
                for candidate in candidates:
                    ex = excluded_map.get(candidate["item_id"])
                    db.execute(
                        """INSERT INTO context_compile_items(campaign_id,compile_id,candidate_id,source_revision,authorized,included,tier,kind,fixed_point_score,char_count,exclusion_reason,dependencies_json)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (campaign_id, compilation_id, candidate["item_id"], int(candidate.get("source_revision", 0)), 0 if ex and ex.get("authorized") is False else 1, int(candidate["item_id"] in included_ids), candidate["tier"], candidate["kind"], int(candidate.get("fixed_point_score", 0)), int((ex or {}).get("char_count", 0)), (ex or {}).get("reason"), self.e._dumps(candidate.get("dependencies") or [])),
                    )
                db.execute(
                    """INSERT INTO we4_context_compilations(campaign_id,compilation_id,turn_id,actor_key,location_id,requested_capabilities_json,budget_chars,used_chars,estimated_tokens,included_json,omitted_json,digest,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(campaign_id,compilation_id) DO UPDATE SET turn_id=COALESCE(excluded.turn_id,we4_context_compilations.turn_id),used_chars=excluded.used_chars,estimated_tokens=excluded.estimated_tokens,included_json=excluded.included_json,omitted_json=excluded.omitted_json,digest=excluded.digest""",
                    (campaign_id, compilation_id, turn_id, self._entity_key(actor_kind, actor_id) if actor_ref else None, location_id, self.e._dumps(requested_caps), max_chars, used, math.ceil(used / 4), self.e._dumps(included), self.e._dumps(excluded), compile_hash, self.e._now()),
                )

            return {
                "campaign_id": campaign_id, "compilation_id": compilation_id, "turn_id": turn_id,
                "actor_key": self._entity_key(actor_kind, actor_id) if actor_ref else None, "location_id": location_id,
                "requested_capabilities": requested_caps, "snapshot_revision": snapshot_revision, "index_revision": index_revision,
                "principal": principal.as_dict(), "plan_hash": plan_hash,
                "budget": {"max_chars": max_chars, "used_chars": used, "remaining_chars": max_chars - used, "estimated_tokens": math.ceil(used / 4), "mandatory_chars": mandatory_cost},
                "digest": compile_hash, "compile_hash": compile_hash, "context": grouped,
                "activation_inspector": {"candidate_count": len(candidates), "authorized_count": len(authorized), "included_count": len(included), "omitted_count": len(excluded),
                    "included": [{"item_id": x["item_id"], "tier": x["tier"], "kind": x["kind"], "char_count": x.get("char_count"), "activation_reason": x["activation_reason"], "fixed_point_score": x.get("fixed_point_score", 0)} for x in included],
                    "omitted": excluded, "timing_ms": {"total": elapsed_ms}},
            }

    # ------------------------------------------------------------------
    # Unified resolveTurn execution
    # ------------------------------------------------------------------

    def _turn_id(
        self,
        campaign_id: str,
        actor_kind: str | None,
        actor_id: str | None,
        expected_revision: int,
        raw_player_text: str,
        intents: Sequence[dict[str, Any]],
        idempotency_key: str | None,
        mode: str,
        enforce_pbem: bool = False,
    ) -> str:
        is_read_only_projection = mode in {"context_only", "plan"}
        if idempotency_key:
            cleaned = self.e._clean_id(idempotency_key)
            digest_basis = [
                "PBEM" if enforce_pbem else "TRUSTED", PBEM_VERSION if enforce_pbem else "1",
                campaign_id, actor_kind, actor_id, mode,
            ]
            if is_read_only_projection:
                digest_basis.extend(["context_projection", CONTEXT_COMPILER_VERSION])
            digest_basis.append(cleaned)
            digest = self._digest(digest_basis)[:24]
            return f"turn_{'pbem22_' if enforce_pbem else ''}{digest}"
        digest_basis = [
            campaign_id, actor_kind, actor_id, expected_revision,
            str(raw_player_text or ""), intents, mode, bool(enforce_pbem),
        ]
        if is_read_only_projection:
            digest_basis.extend(["context_projection", CONTEXT_COMPILER_VERSION])
            if mode == "context_only" and enforce_pbem:
                digest_basis.extend(["action_contract", ACTION_CONTRACT_VERSION])
        digest = self._digest(digest_basis)[:24]
        return f"turn_{digest}"

    def _author_action(self, campaign_id: str, params: dict[str, Any]) -> Any:
        action = str(params.get("action") or "").strip().lower()
        if action == "stage":
            return self.e.author_stage(campaign_id, params["batch_id"], params.get("payload") or {}, mode=params.get("mode", "bootstrap"))
        if action == "validate":
            return self.e.author_validate(campaign_id, params["batch_id"])
        if action == "dry_run":
            return self.e.author_dry_run(campaign_id, params["batch_id"], days=int(params.get("days", 365)))
        if action == "promote":
            return self.e.author_promote(campaign_id, params["batch_id"])
        if action == "materialization_brief":
            return self.e.author_materialization_brief(campaign_id, params["location_id"])
        if action == "digest":
            return self.e.author_world_digest(campaign_id)
        if action == "lock":
            return self.e.author_lock(campaign_id, params["object_kind"], params["object_id"], reason=params.get("reason", "player touched"))
        if action == "log_gap":
            return self.e.author_log_gap(
                campaign_id, params["gap_key"], params["kind"], params["summary"],
                scope_id=params.get("scope_id"), context=params.get("context") or {},
            )
        if action == "list_gaps":
            return self.e.author_list_gaps(campaign_id, int(params.get("limit", 20)))
        if action == "resolve_gap":
            return self.e.author_resolve_gap(campaign_id, params["gap_key"], status=params.get("status", "resolved"))
        raise ValueError(f"unknown author action: {action}")

    def _execute_capability(
        self,
        campaign_id: str,
        actor_kind: str | None,
        actor_id: str | None,
        capability_id: str,
        params: dict[str, Any],
        *,
        enforce_pbem: bool = False,
        automatic_minutes: int = 0,
        automatic_reason: str | None = None,
    ) -> Any:
        p = dict(params)
        if capability_id == "context.compile":
            return {"status": "context_compiled_by_turn_router"}
        if capability_id == "entity.graph.read":
            if p.get("source") is not None and p.get("target") is not None:
                return self.graph_path(
                    campaign_id, p["source"], p["target"],
                    relation_types=p.get("relation_types") or [],
                    max_depth=int(p.get("max_depth", 6)),
                    max_expanded=int(p.get("max_expanded", 5000)),
                )
            if p.get("entity") is not None:
                return self.get_entity(campaign_id, p["entity"])
            return {"entities": self.list_entities(
                campaign_id, entity_type=p.get("entity_type"), status=p.get("status"),
                search=p.get("search"), limit=int(p.get("limit", 100)),
            )}
        if capability_id == "entity.relation.write":
            return self.upsert_relation(
                campaign_id, p["source"], p["relation_type"], p["target"],
                relation_id=p.get("relation_id"), strength=float(p.get("strength", 1.0)),
                directed=bool(p.get("directed", True)), valid_from=p.get("valid_from"),
                valid_to=p.get("valid_to"), provenance=p.get("provenance") or {},
                metadata=p.get("metadata") or {}, create_missing=bool(p.get("create_missing", False)),
            )
        if capability_id == "knowledge.read":
            believer = p.get("believer")
            fact_view = "canonical"
            if actor_kind in {"character", "npc"} and actor_id:
                expected_believer = f"{actor_kind}:{actor_id}"
                if believer is not None and str(believer) != expected_believer:
                    raise PermissionError("KNOWLEDGE_PRINCIPAL_MISMATCH")
                believer = expected_believer
                fact_view = "believer"
            return self.knowledge_snapshot(
                campaign_id, believer=believer, subject=p.get("subject"),
                fact_id=p.get("fact_id"), include_retracted=bool(p.get("include_retracted", False)),
                limit=int(p.get("limit", 100)), fact_view=fact_view,
            )
        if capability_id == "knowledge.fact.assert":
            return self.assert_fact(
                campaign_id, p["subject"], p["predicate"], p.get("object_value"),
                object_type=p.get("object_type", "literal"), fact_id=p.get("fact_id"),
                confidence=float(p.get("confidence", 1.0)), status=p.get("status", "active"),
                source_event_id=p.get("source_event_id"), valid_from=p.get("valid_from"),
                valid_to=p.get("valid_to"), provenance=p.get("provenance") or {},
            )
        if capability_id == "knowledge.belief.set":
            return self.set_belief(
                campaign_id, p["believer"], p["fact_id"], belief_value=p.get("belief_value"),
                confidence=float(p.get("confidence", 0.5)), source=p.get("source"),
                acquired_world_time=p.get("acquired_world_time"),
                last_confirmed_world_time=p.get("last_confirmed_world_time"),
                status=p.get("status", "believes"), provenance=p.get("provenance") or {},
            )
        if capability_id == "knowledge.transfer":
            return self.transfer_information(
                campaign_id, p["fact_id"], p["receiver"], sender=p.get("sender"),
                transfer_id=p.get("transfer_id"), channel=p.get("channel", "speech"),
                credibility=float(p.get("credibility", 1.0)), distortion=float(p.get("distortion", 0.0)),
                parent_transfer_id=p.get("parent_transfer_id"), payload=p.get("payload") or {},
            )
        if capability_id == "actor.move":
            kind = p.get("kind") or actor_kind
            entity_id = p.get("actor_id") or actor_id
            if not kind or not entity_id:
                raise ValueError("actor.move requires kind/actor_id or a turn actor")
            destination = p.get("location") or p.get("destination")
            if not destination:
                raise ValueError("actor.move requires location/destination")
            if str(destination) != "unknown":
                try:
                    self.e.get_location(campaign_id, str(destination))
                except KeyError as exc:
                    raise ValueError(f"actor.move destination is not a registered location: {destination}") from exc
            return self.e.move_actor(
                campaign_id,
                kind,
                entity_id,
                destination,
                p.get("reason", "moved"),
                require_reachable=enforce_pbem,
                travel_minutes=automatic_minutes,
                travel_reason=automatic_reason,
                pace=p.get("pace"),
                accepted_toll_gp=p.get("accepted_toll_gp", 0),
            )
        if capability_id == "space.route":
            if p.get("mode") == "travel":
                from .spatial import preview_actor_travel

                if actor_kind != "character" or not actor_id:
                    raise ActionContractError(
                        "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability",
                    )
                return preview_actor_travel(
                    self.e, campaign_id, actor_kind, actor_id, p["destination"],
                )
            if actor_kind in {"character", "npc"} and actor_id:
                from .world_systems import WorldSystemsKernel

                return WorldSystemsKernel(self.e).find_path(
                    campaign_id,
                    p["start"],
                    p["goal"],
                    max_expanded=p.get("max_expanded", 50_000),
                    allow_diagonal=p.get("allow_diagonal", False),
                    viewer_kind=actor_kind,
                    viewer_id=actor_id,
                )
            return self.e.world_systems_dispatch(
                "find_path", campaign_id, {key: value for key, value in p.items() if key != "mode"},
            )
        if capability_id == "rules.check":
            return self.e.resolve_check(int(p["modifier"]), int(p["dc"]), p.get("mode", "normal"), campaign_id)
        if capability_id == "rules.attack":
            attacker_kind = p.get("attacker_kind") or actor_kind
            attacker_id = p.get("attacker_id") or actor_id
            if not attacker_kind or not attacker_id:
                raise ValueError("rules.attack requires attacker or a turn actor")
            return self.e.resolve_attack(
                campaign_id, attacker_kind, attacker_id, p["target_kind"], p["target_id"],
                attack_bonus=int(p["attack_bonus"]), damage_expression=p["damage_expression"],
                mode=p.get("mode", "normal"), attack_name=p.get("attack_name", "attack"),
                combat_id=p.get("combat_id"), range_cells=p.get("range_cells"),
                ignore_cover=bool(p.get("ignore_cover", False)), damage_type=p.get("damage_type", "untyped"),
            )
        if capability_id == "rules.generic":
            operation = str(p.get("operation") or "").strip().lower()
            if operation not in PUBLIC_RULES_GENERIC_OPERATIONS:
                raise PermissionError("PUBLIC_RULES_OPERATION_NOT_ALLOWED")
            public_actor = (
                {"public_actor_kind": actor_kind, "public_actor_id": actor_id}
                if enforce_pbem and operation == "resolve_activity" else {}
            )
            return self.e.rules_dispatch(operation, campaign_id, p.get("payload") or {}, **public_actor)
        if capability_id == "actor.condition":
            kind = p.get("kind") or actor_kind
            entity_id = p.get("actor_id") or actor_id
            if not kind or not entity_id:
                raise ValueError("actor.condition requires actor")
            return self.e.set_condition(
                campaign_id, kind, entity_id, p["condition"], bool(p["active"]),
                p.get("reason", "condition changed"),
            )
        if capability_id == "actor.resources":
            character_id = p.get("character_id") or (actor_id if actor_kind == "character" else None)
            if not character_id:
                raise ValueError("actor.resources requires character_id")
            return self.e.update_character_resources(
                campaign_id, character_id,
                resource_delta=p.get("resource_delta") or {},
                add_inventory=p.get("add_inventory") or [],
                remove_inventory_indexes=p.get("remove_inventory_indexes") or [],
                reason=p.get("reason", "resources updated"),
            )
        if capability_id == "social.relationship.adjust":
            source_id = p.get("source_id") or actor_id
            if not source_id:
                raise ValueError("relationship adjustment requires source_id or turn actor")
            return self.e.adjust_relationship(
                campaign_id, source_id, p["target_id"],
                trust_delta=int(p.get("trust_delta", 0)), fear_delta=int(p.get("fear_delta", 0)),
                respect_delta=int(p.get("respect_delta", 0)), affection_delta=int(p.get("affection_delta", 0)),
                reason=p.get("reason", "relationship changed"),
            )
        if capability_id == "npc.state.update":
            return self.e.update_npc_state(
                campaign_id, p["npc_id"], attitude_delta=int(p.get("attitude_delta", 0)),
                add_beliefs=p.get("add_beliefs") or [], remove_beliefs=p.get("remove_beliefs") or [],
                add_goals=p.get("add_goals") or [], remove_goals=p.get("remove_goals") or [],
                add_memory=p.get("add_memory") or [], reason=p.get("reason", "NPC state changed"),
            )
        if capability_id == "npc.dialogue.context":
            npc_id = p.get("npc_id") or p.get("target_id")
            if not npc_id:
                raise ValueError("npc.dialogue.context requires npc_id")
            def require_local_dialogue(db):
                from .public_visibility import PERSON_STATS_SQL, public_visibility_sql
                if not enforce_pbem:
                    return
                actor = db.execute(
                    "SELECT location FROM characters WHERE campaign_id=? AND id=?",
                    (campaign_id, actor_id),
                ).fetchone()
                target = db.execute(
                    f"""SELECT location,status,hp FROM npcs WHERE campaign_id=? AND id=?
                        AND {public_visibility_sql('stats_json')} AND {PERSON_STATS_SQL}""",
                    (campaign_id, npc_id),
                ).fetchone()
                slot = db.execute(
                    "SELECT active_character_id,status FROM save_slots WHERE campaign_id=?",
                    (campaign_id,),
                ).fetchone()
                if (
                    actor_kind != "character" or actor is None or target is None
                    or not actor["location"] or actor["location"] != target["location"]
                    or str(target["status"] or "alive") != "alive"
                    or int(target["hp"]) <= 0
                    or (slot is not None and (
                        slot["status"] != "active"
                        or slot["active_character_id"] not in {None, actor_id}
                    ))
                ):
                    raise ActionContractError("ACTION_REFERENCE_NOT_AVAILABLE", stage="availability")
            with self.e._db() as dialogue_db:
                require_local_dialogue(dialogue_db)
            topic = p.get("topic") or "general"
            dialogue_hint = dict(p.get("dialogue_hint") or {})
            for key in ("speech_act", "objective", "facts_to_reveal", "facts_to_conceal", "subtext", "desired_effect", "emotion", "dominant_motive", "status_difference", "interruptibility"):
                if key in p and key not in dialogue_hint:
                    dialogue_hint[key] = p[key]
            plan = self.e.narrative_dispatch(
                "plan_dialogue", campaign_id,
                {
                    "speaker_id": npc_id,
                    "listener_kind": actor_kind,
                    "listener_id": actor_id,
                    "topic": topic,
                    "hint": dialogue_hint,
                },
            )
            npc = self.e.get_npc_sheet(campaign_id, npc_id)
            with self.e._write_db() as db:
                require_local_dialogue(db)
                revision = self.e._next_revision(db, campaign_id)
                event_id = self.e._insert_event(
                    db,
                    campaign_id,
                    revision,
                    "npc_interaction",
                    f"{actor_kind}:{actor_id} spoke with npc:{npc_id}",
                    region=npc.get("location"),
                    actor_id=actor_id,
                    target_id=npc_id,
                    payload={
                        "interaction": "dialogue",
                        "listener_kind": actor_kind,
                        "topic": str(topic)[:200],
                    },
                )
            return {
                "npc": self._public_npc_payload(npc),
                "topic": topic,
                "dialogue_plan": plan,
                "event_id": event_id,
                "revision": revision,
                "narration_required": True,
                "authority_note": "facts/cognition remain backend state; the plan supplies only bounded semantic intent and exact wording is model-authored",
            }
        if capability_id == "npc.plan":
            return self.e.npc_life_dispatch("plan", campaign_id, p)
        if capability_id == "faction.adjust":
            return self.e.adjust_faction(
                campaign_id, p["faction_id"], reputation_delta=int(p.get("reputation_delta", 0)),
                reserve_delta=int(p.get("reserve_delta", 0)), state_patch=p.get("state_patch") or {},
                add_goals=p.get("add_goals") or [], remove_goals=p.get("remove_goals") or [],
                reason=p.get("reason", "faction state changed"),
            )
        if capability_id == "quest.update":
            return self.e.upsert_quest(
                campaign_id, p["quest_id"], p["title"], status=p.get("status", "active"),
                owner_id=p.get("owner_id"), region=p.get("region"), objectives=p.get("objectives") or [],
                state=p.get("state") or {}, reason=p.get("reason", "quest updated"),
            )
        if capability_id == "world.state.set":
            return self.e.set_world_state(
                campaign_id, p["scope_type"], p["scope_id"], p["state_key"], p.get("value"),
                p.get("reason", "world state changed"),
            )
        if capability_id == "environment.interact":
            target=dict(p.get("target") or {})
            if not target:
                target={k.replace("target_",""):v for k,v in p.items() if k.startswith("target_") and v is not None}
                if "type" not in target and p.get("target_type"): target["type"]=p.get("target_type")
            return self.e.environment_dispatch("interact",campaign_id,{
                "action":p.get("action") or p.get("_intent_type") or "inspect",
                "target":target,
                "actor_kind":actor_kind,"actor_id":actor_id,
                "source":p.get("source"),"method":p.get("method"),
                "reason":p.get("reason","player environmental interaction"),
            })
        if capability_id == "economy.interact":
            from .personal_finance import FINANCE_ACTIONS, finance
            if p.get("action") in FINANCE_ACTIONS:
                if actor_kind != "character":
                    raise ValueError("Personal account requires a character")
                return finance(self.e, campaign_id, actor_id, p)
            return self.e.economy_dispatch("interact", campaign_id, {
                "action": p.get("action") or p.get("_intent_type") or "inspect",
                "actor_kind": actor_kind, "actor_id": actor_id,
                "market_id": p.get("market_id") or p.get("market") or p.get("target_id"),
                "item_id": p.get("item_id") or p.get("item"),
                "qty": p.get("qty", p.get("quantity", 1)),
                "offer_item_id": p.get("offer_item_id"),
                "offer_qty": p.get("offer_qty"),
                "transaction_key": p.get("_server_transaction_key"),
                "reason": p.get("reason", "player market interaction"),
            })
        if capability_id == "player.interact":
            from .player_interactions import PlayerInteractionKernel
            return PlayerInteractionKernel(self.e).dispatch(
                campaign_id, actor_kind=actor_kind, actor_id=actor_id,
                payload={k: v for k, v in p.items() if k != "_server_execution_key"},
            )
        if capability_id == "equipment.interact":
            from .equipment import EquipmentKernel
            if actor_kind != "character" or not actor_id:
                raise ValueError("public equipment operations require a controlled character")
            operation = p.pop("action")
            request_id = p.pop("_server_execution_key", None)
            p.update(actor_kind=actor_kind, actor_id=actor_id)
            if operation != "snapshot":
                p["request_id"] = str(request_id or "")
            return EquipmentKernel(self.e).dispatch(
                operation, campaign_id, p,
                public_actor_kind=actor_kind, public_actor_id=actor_id,
            )
        if capability_id == "agency.affordance.execute":
            if actor_kind != "character" or not actor_id:
                raise ValueError("public affordance execution requires a character actor")
            execution_key = p.pop("_server_execution_key", None)
            return AgencyKernel(self.e).execute_public_affordance(
                campaign_id,
                actor_kind,
                actor_id,
                str(p["affordance_id"]),
                server_execution_key=str(execution_key or ""),
            )
        registered = PUBLIC_ACTION_REGISTRY.get(capability_id)
        if registered is not None:
            if registered.executor is None:
                raise RuntimeError("registered capability has no executor")
            return registered.executor(
                self.e, campaign_id, actor_kind, actor_id, p
            )
        if capability_id == "population.inspect":
            location_id = p.get("location_id") or p.get("location") or p.get("target_id")
            if actor_kind not in {"character", "npc"} or not actor_id:
                raise ValueError("population inspection requires an actor")
            table = "characters" if actor_kind == "character" else "npcs"
            with self.e._db() as db:
                row = db.execute(
                    f"SELECT location FROM {table} WHERE campaign_id=? AND id=?",
                    (campaign_id, actor_id),
                ).fetchone()
            actor_location = row["location"] if row else None
            if location_id and location_id != actor_location:
                raise PermissionError("population inspection is restricted to the actor location")
            return self.e.population_dispatch(
                "public_snapshot", campaign_id,
                {"location_id": actor_location, "limit": int(p.get("limit", 50))},
            )
        if capability_id == "world.event.commit":
            return self.e.commit_event(
                campaign_id, p["event_type"], p["summary"], region=p.get("region"),
                actor_id=p.get("actor_id") or actor_id, target_id=p.get("target_id"),
                payload=p.get("payload") or {},
            )
        if capability_id == "world.advance":
            execution_key = p.pop("_server_activity_execution_key", None)
            if actor_kind == "character" and actor_id and execution_key:
                return self.e.advance_player_wait(
                    campaign_id,
                    actor_kind,
                    actor_id,
                    int(p["minutes"]),
                    execution_key=str(execution_key),
                    activity_id=p.get("activity_id"),
                    reason=p.get("reason", "elapsed time"),
                )
            return self.e.advance_world(
                campaign_id, int(p["minutes"]), p.get("reason", "elapsed time"),
                weather=p.get("weather"), simulate=bool(p.get("simulate", True)), season=p.get("season"),
            )
        if capability_id == "combat.start":
            return self.e.start_combat(
                campaign_id, p["combat_id"], p.get("location", "unknown"), p["participants"],
                grid_width=int(p.get("grid_width", 20)), grid_height=int(p.get("grid_height", 20)),
                positions=p.get("positions") or [], terrain=p.get("terrain") or [], scene_id=p.get("scene_id"),
                require_player_authority=enforce_pbem, controlled_actor_id=actor_id,
            )
        if capability_id == "combat.next":
            return self.e.next_turn(campaign_id, p["combat_id"], require_player_authority=enforce_pbem, controlled_actor_id=actor_id)
        if capability_id == "combat.end":
            return self.e.end_combat(campaign_id, p["combat_id"], p.get("reason", "combat ended"), require_player_authority=enforce_pbem, controlled_actor_id=actor_id, disposition=p.get("disposition", "resolved"))
        if capability_id == "progression.manage":
            operation = p.get("operation")
            payload = p.get("payload") or {k: v for k, v in p.items() if k != "operation"}
            if not operation:
                raise ValueError("progression.manage requires operation")
            return self.e.world_systems_dispatch(operation, campaign_id, payload)
        if capability_id == "author.content":
            return self._author_action(campaign_id, p)
        if capability_id == "narrative.manage":
            operation = p.pop("operation", None) or p.pop("action", None)
            payload = p.pop("payload", None)
            if not operation:
                raise ValueError("narrative.manage requires operation")
            if payload is None:
                payload = p
            elif p:
                payload = {**dict(payload), **p}
            return self.e.narrative_dispatch(str(operation), campaign_id, dict(payload or {}))
        if capability_id == "visual.cue":
            return self.e.build_image_cue(campaign_id, **p)
        raise ValueError(f"capability has no executor: {capability_id}")

    def _turn_record(self, campaign_id: str, turn_id: str) -> dict[str, Any] | None:
        with self.e._db() as db:
            row = db.execute("SELECT * FROM we4_turn_records WHERE campaign_id=? AND turn_id=?", (campaign_id, turn_id)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["intents"] = self.e._loads(data.pop("intents_json"))
        data["capability_plan"] = self.e._loads(data.pop("capability_plan_json"))
        data["result"] = self.e._loads(data.pop("result_json"))
        return data

    def _public_save_matches(self, campaign_id: str, actor_id: str) -> bool:
        """Preserve legacy campaigns without slots, never bypass an archive."""
        with self.e._db() as db:
            return self._public_save_matches_db(db, campaign_id, actor_id)

    @staticmethod
    def _public_save_matches_db(db, campaign_id: str, actor_id: str) -> bool:
        slot = db.execute(
            "SELECT status,active_character_id FROM save_slots WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        return slot is None or (
            slot["status"] == "active" and slot["active_character_id"] == actor_id
        )

    @staticmethod
    def _check_provider_binding_db(db, campaign_id: str, actor_id: str, revision: int) -> None:
        if not TurnRouter._public_save_matches_db(db, campaign_id, actor_id):
            raise ActionContractError("ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization")
        row = db.execute(
            "SELECT c.revision FROM campaigns c JOIN characters a ON a.campaign_id=c.id "
            "WHERE c.id=? AND a.id=?", (campaign_id, actor_id),
        ).fetchone()
        if row is None:
            raise ActionContractError("ACTION_REFERENCE_NOT_AVAILABLE", stage="availability")
        if row["revision"] != revision:
            raise ActionContractError("ACTION_REVISION_CONFLICT", stage="revision", field="expected_revision")

    def _refresh_public_step_db(
        self, db, *, campaign_id, actor_id, intent, admitted, pbem_policy,
        successful_fpc, planned_minutes, planned_route,
    ) -> None:
        """Repeat the public checks on the write snapshot, before domain mutation."""
        capability = intent["capability_id"]
        if capability not in available_public_capabilities_db(db, campaign_id):
            raise ActionContractError("ACTION_CAPABILITY_UNAVAILABLE", stage="availability")
        current = self._public_action_parameters(
            campaign_id, "character", actor_id, capability, intent["parameters"],
        )
        if pbem_policy is not None:
            decision = pbem_policy.evaluate(
                campaign_id, actor_kind="character", actor_id=actor_id,
                capability_id=capability, parameters=intent["parameters"],
                successful_prerequisite=successful_fpc,
            )
            if not decision.allowed:
                raise ActionContractError(decision.code, stage="authorization")
            current = decision.effective_parameters
        # The executor has already received its arguments. A different
        # resolution must never silently substitute another target or roll.
        if current != admitted:
            raise ActionContractError("ACTION_REFERENCE_NOT_AVAILABLE", stage="availability")
        quote = plan_action_times(
            self.e, campaign_id, "character", actor_id, [intent],
            effective_parameters={intent["intent_id"]: current},
        )["entries"][0]
        if planned_route is not None:
            if quote["mode"] == "combat_clock":
                raise ActionContractError("PBEM_WORLD_MOVE_NOT_ALLOWED_IN_COMBAT", stage="authorization")
            if quote.get("route") != planned_route or quote["planned_minutes"] != planned_minutes:
                raise ActionContractError("ACTION_TRAVEL_ROUTE_CHANGED", stage="feasibility")
        if quote["planned_minutes"] != planned_minutes:
            raise ActionContractError("ACTION_TIME_QUOTE_CHANGED", stage="feasibility")
        if planned_minutes and quote["mode"] != "explicit_wait":
            busy_through = TrainingKernel(self.e)._actor_training_busy_through_db(
                db, campaign_id, "character", actor_id,
            )
            if busy_through is not None and (
                datetime.fromisoformat(str(busy_through))
                > datetime.fromisoformat(self._world_time_db(db, campaign_id))
            ):
                raise ActionTimeError(
                    "ACTION_TIME_ACTOR_TRAINING_BUSY",
                    "A time-bearing action cannot overlap an active teaching session.",
                )

    def _succession_acknowledgement(self, campaign_id, actor_id, record, intents):
        """Confirm a completed transfer without returning the predecessor's private receipt."""
        from .households import HANDOFF

        packet = record["result"]
        steps = packet.get("steps", [])
        if (len(intents) != 1 or len(steps) != 1 or record["status"] != "completed"
                or packet.get("status") != "completed" or not packet.get("public_boundary_enforced")):
            return None
        step = steps[0]
        effect = step.get("result") or {}
        if (step.get("capability_id") != "player.social.interact" or step.get("status") != "completed"
                or not isinstance(effect, dict) or effect.get("action") not in HANDOFF):
            return None
        heir = effect.get("successor_id")
        cause = "retired" if effect["action"] == "retire" else "dead"
        if not heir or effect.get("status") != cause or not effect.get("revision"):
            return None
        with self.e._db() as db:
            confirmed = db.execute(
                """SELECT 1 FROM player_successions p
                   JOIN save_slots s ON s.campaign_id=p.campaign_id AND s.active_character_id=p.successor_id
                   JOIN save_slot_selection sel ON sel.singleton_id=1 AND sel.active_slot_id=s.slot_id
                   WHERE s.status='active' AND p.campaign_id=? AND p.character_id=? AND p.successor_id=?
                     AND p.cause=? AND p.revision=?""",
                (campaign_id, actor_id, heir, cause, effect["revision"]),
            ).fetchone()
        if not confirmed:
            return None
        return {"turn_id": record["turn_id"], "mode": "execute", "status": "completed",
                "turn_record_status": "completed", "public_boundary_enforced": True,
                "idempotent_replay": True, "succession_confirmed": True,
                "recovery": {"action": "resume"}, "steps": [], "context_packet": {"context": {}}}

    def _public_action_parameters(
        self,
        campaign_id: str,
        actor_kind: str | None,
        actor_id: str | None,
        capability_id: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Apply non-PBEM public authority, reference, and adapter checks."""

        if actor_kind != "character" or not actor_id:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            )
        if not self._public_save_matches(campaign_id, actor_id):
            raise ActionContractError(
                "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization"
            )
        try:
            self.e.get_character(campaign_id, actor_id)
        except KeyError:
            raise ActionContractError(
                "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
            ) from None

        # Custody is authoritative world state, not optional PBEM policy.  The
        # justice domain owns the allowlist and the router applies it before
        # reference resolution or time quotation can expose another action.
        from .justice import JusticeKernel

        justice_capability = capability_id
        if capability_id == "player.justice.interact":
            justice_capability = f"player.justice.{parameters.get('action', '')}"
        with self.e._db() as db:
            from .creature_access import current, permits
            view = current(db, self.e, campaign_id, actor_id)
            if view is not None and not permits(view, capability_id, parameters):
                raise ActionContractError("ACTION_CAPABILITY_UNAVAILABLE", stage="authorization")
            custody = JusticeKernel(self.e).custody_authorization_db(
                db,
                campaign_id,
                actor_kind="character",
                actor_id=actor_id,
                capability=justice_capability,
            )
        if not custody["allowed"]:
            raise ActionContractError(
                "ACTION_CAPABILITY_UNAVAILABLE", stage="authorization"
            )

        # Combat locality is an action-availability invariant, not optional
        # PBEM policy. Reject incompatible public action families before the
        # time planner quotes their out-of-combat duration. Otherwise a valid
        # two-hour affordance can be misclassified as a combat-clock action (or
        # raise from time planning) before the public boundary gets to deny it.
        # Keep the error actor-safe: callers learn only that the capability is
        # unavailable in the current authorized state.
        combat_id = active_combat_id(
            self.e, campaign_id, "character", actor_id
        )
        registered = PUBLIC_ACTION_REGISTRY.get(capability_id)
        if registered is not None:
            if combat_id and registered.combat_availability == "unavailable":
                raise ActionContractError(
                    "ACTION_CAPABILITY_UNAVAILABLE", stage="availability"
                )
            if not combat_id and registered.combat_availability == "combat_only":
                raise ActionContractError(
                    "ACTION_CAPABILITY_UNAVAILABLE", stage="availability"
                )
        if combat_id and capability_id in {
            "agency.affordance.execute",
            "economy.interact",
            "environment.interact",
            "npc.dialogue.context",
            "player.interact",
        }:
            raise ActionContractError(
                "ACTION_CAPABILITY_UNAVAILABLE", stage="availability"
            )

        resolved = resolve_action_references(
            self.e,
            campaign_id,
            actor_kind=actor_kind,
            actor_id=actor_id,
            capability_id=capability_id,
            parameters=parameters,
        )
        effective = dict(resolved.parameters)

        # These are canonical provider adapters, not optional PBEM policy. The
        # public contract never accepts caller-owned check modifiers or actor
        # identity, so the server must derive them even when PBEM is disabled.
        if capability_id == "rules.check":
            prepared = prepare_player_check(
                self.e, campaign_id, actor_id, effective
            )
            if not prepared.allowed:
                raise ActionContractError(prepared.code, stage="authorization")
            effective = dict(prepared.effective_parameters)
        elif capability_id == "rules.generic":
            operation = str(effective.get("operation") or "").strip().lower()
            payload = dict(effective.get("payload") or {})
            if operation in {
                "resolve_activity", "move", "rest", "death_save",
                "get_actor_rules", "list_effects",
            }:
                payload["actor_kind"] = "character"
                payload["actor_id"] = actor_id
            effective = {"operation": operation, "payload": payload}

        if capability_id == "actor.move":
            current = str(self.e.get_character(campaign_id, actor_id).get("location") or "")
            destination = str(effective.get("destination") or "")
            if not destination or (
                destination != current
                and not self.e.route_locations_for_actor(
                    campaign_id, "character", actor_id, current, destination
                ).get("reachable")
            ):
                raise ActionContractError(
                    "PBEM_MOVE_ROUTE_UNREACHABLE", stage="feasibility"
                )
        return effective

    # Providers commit authoritative, idempotent domain receipts in their own
    # transactions. These helpers close the remaining gap: normal execution
    # and recovery both commit simulation time plus a router receipt together,
    # and deliberately never restart an arbitrary pending provider action.
    @staticmethod
    def _recovery_minutes_between(before: str, after: str) -> int | None:
        """Return a whole non-negative minute delta, or ``None`` if invalid."""

        try:
            seconds = (
                datetime.fromisoformat(str(after))
                - datetime.fromisoformat(str(before))
            ).total_seconds()
        except (TypeError, ValueError):
            return None
        if seconds < 0 or seconds % 60:
            return None
        return int(seconds // 60)

    @staticmethod
    def _recovery_time_after(before: str, minutes: int) -> str | None:
        try:
            return (datetime.fromisoformat(str(before)) + timedelta(minutes=minutes)).isoformat()
        except (TypeError, ValueError, OverflowError):
            return None

    def _registered_provider_receipt_exists_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        turn_id: str,
        intent_id: str,
        actor_key: str | None,
        capability_id: str,
        action_result: Mapping[str, Any] | None,
    ) -> bool:
        """Prove the registered provider committed once, without invoking it.

        The server derives this key; a checkpoint alone is not enough evidence
        to charge time after a process interruption.  Each currently registered
        mutating provider already owns one durable, idempotent receipt table.
        Unknown future providers fail closed until they add an explicit receipt
        adapter in their registry declaration.
        """

        if (
            not isinstance(actor_key, str)
            or not actor_key.startswith("character:")
            or not isinstance(action_result, Mapping)
        ):
            return False
        actor_id = actor_key.split(":", 1)[1]
        if not actor_id:
            return False
        provider = PUBLIC_ACTION_REGISTRY.get(capability_id)
        if (
            provider is None
            or provider.time_application != "router"
            or provider.time_recovery_receipt_exists is None
        ):
            return False
        return bool(provider.time_recovery_receipt_exists(
            db, campaign_id, actor_id, f"wetp:{turn_id}:{intent_id}", action_result,
        ))

    def _registered_time_recovery_spec(
        self,
        *,
        campaign_id: str,
        turn_id: str,
        actor_key: str | None,
        packet: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        """Decode one *provably registered* interrupted time checkpoint.

        ``None`` means this is a legacy/generic pending record and retains its
        established fail-closed behavior.  A record which claims to be a
        registered recovery checkpoint but is malformed raises rather than
        guessing how much time to apply.
        """

        checkpoint = packet.get("execution_checkpoint")
        if not isinstance(checkpoint, Mapping):
            return None
        phase = str(checkpoint.get("phase") or "")
        if phase not in {
            "action_committed_time_pending",
            "time_committed_verification_pending",
        }:
            return None
        intent_id = checkpoint.get("intent_id")
        if not isinstance(intent_id, str) or not intent_id:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        matches = [
            step for step in (packet.get("steps") or [])
            if isinstance(step, Mapping) and step.get("intent_id") == intent_id
        ]
        if len(matches) != 1:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        step = dict(matches[0])
        capability_id = str(step.get("capability_id") or "")
        provider = PUBLIC_ACTION_REGISTRY.get(capability_id)
        # This branch is intentionally narrow: a generic capability has no
        # provider receipt contract, so its old fail-closed pending behavior is
        # preserved rather than inferred from elapsed time.
        if provider is None or provider.time_application != "router":
            return None
        time_entry = step.get("action_time")
        if not isinstance(time_entry, Mapping):
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        action_result = step.get("result")
        if not isinstance(action_result, Mapping):
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        top_action_time = packet.get("action_time")
        top_entries = (
            top_action_time.get("entries")
            if isinstance(top_action_time, Mapping)
            else None
        )
        top_matches = [
            entry for entry in (top_entries or [])
            if isinstance(entry, Mapping) and entry.get("intent_id") == intent_id
        ]
        if len(top_matches) != 1:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        top_entry = top_matches[0]
        # The step and top-level ledger are two persisted views of one exact
        # quote.  Do not recover if a partial write, duplicate, or tampering
        # makes them disagree about any field that affects the time charge.
        for field in (
            "intent_id", "planned_minutes", "automatic", "mode", "basis",
            "status", "application_state", "world_time_before", "world_time_after",
        ):
            if top_entry.get(field) != time_entry.get(field):
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_INCONSISTENT",
                    "A prior registered action has an invalid recovery checkpoint.",
                )
        expected_checkpoint_state = (
            ("time_application_unknown_if_interrupted", "unknown_if_interrupted")
            if phase == "action_committed_time_pending"
            else ("time_committed_verification_pending", "committed")
        )
        if (
            time_entry.get("status") != expected_checkpoint_state[0]
            or time_entry.get("application_state") != expected_checkpoint_state[1]
            or time_entry.get("automatic") is not True
        ):
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        try:
            planned_minutes = int(time_entry.get("planned_minutes"))
        except (TypeError, ValueError):
            planned_minutes = -1
        if (
            isinstance(time_entry.get("planned_minutes"), bool)
            or planned_minutes <= 0
            or planned_minutes > MAX_PLAYER_TIME_ADVANCE_MINUTES
        ):
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        before = time_entry.get("world_time_before")
        expected_after = self._recovery_time_after(str(before), planned_minutes)
        if not isinstance(before, str) or expected_after is None:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        if phase == "time_committed_verification_pending":
            recorded_after = time_entry.get("world_time_after")
            if not isinstance(recorded_after, str) or recorded_after != expected_after:
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_INCONSISTENT",
                    "A prior registered action has an invalid recovery checkpoint.",
                )
        return {
            "campaign_id": campaign_id,
            "turn_id": turn_id,
            "actor_key": actor_key,
            "packet": dict(packet),
            "phase": phase,
            "intent_id": intent_id,
            "capability_id": capability_id,
            "step": step,
            "action_result": dict(action_result),
            "planned_minutes": planned_minutes,
            "world_time_before": before,
            "world_time_after": expected_after,
        }

    def _registered_time_charge_spec_from_execution(
        self,
        *,
        campaign_id: str,
        turn_id: str,
        actor_key: str | None,
        intent_id: str,
        capability_id: str,
        action_result: Mapping[str, Any],
        planned_minutes: int,
        world_time_before: str,
    ) -> dict[str, Any]:
        """Build the same receipt-backed time spec used by normal execution.

        The caller has already checkpointed the provider mutation.  This helper
        deliberately accepts no caller-owned duration or result fields.
        """

        provider = PUBLIC_ACTION_REGISTRY.get(capability_id)
        expected_after = self._recovery_time_after(world_time_before, planned_minutes)
        if (
            provider is None
            or provider.time_application != "router"
            or planned_minutes <= 0
            or expected_after is None
            or not isinstance(action_result, Mapping)
        ):
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A registered action did not produce a recoverable exact-time checkpoint.",
            )
        return {
            "campaign_id": campaign_id,
            "turn_id": turn_id,
            "actor_key": actor_key,
            "intent_id": intent_id,
            "capability_id": capability_id,
            "action_result": dict(action_result),
            "planned_minutes": int(planned_minutes),
            "world_time_before": world_time_before,
            "world_time_after": expected_after,
        }

    def _finalize_registered_time_recovery(
        self,
        spec: Mapping[str, Any],
        *,
        world_time_after: str,
    ) -> None:
        """Terminally persist a recovered checkpoint without provider replay."""

        campaign_id = str(spec["campaign_id"])
        turn_id = str(spec["turn_id"])
        intent_id = str(spec["intent_id"])
        planned_minutes = int(spec["planned_minutes"])
        packet = copy.deepcopy(dict(spec["packet"]))
        before = str(spec["world_time_before"])
        if self._recovery_minutes_between(before, world_time_after) != planned_minutes:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an inconsistent world-time recovery state.",
            )
        completed_time: dict[str, Any] | None = None
        for entry in (packet.get("action_time") or {}).get("entries", []):
            if isinstance(entry, dict) and entry.get("intent_id") == intent_id:
                entry.update({
                    "status": "completed",
                    "application_state": "committed",
                    "applied_minutes": planned_minutes,
                    "world_time_before": before,
                    "world_time_after": world_time_after,
                })
                entry.pop("recovery", None)
                completed_time = dict(entry)
        if completed_time is None:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        steps = packet.get("steps")
        if not isinstance(steps, list):
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        found = False
        for entry in steps:
            if isinstance(entry, dict) and entry.get("intent_id") == intent_id:
                entry["status"] = "completed"
                entry["action_time"] = dict(completed_time)
                entry["recovered_automatic_time_charge"] = True
                found = True
        if not found:
            raise ActionTimeError(
                "ACTION_TIME_RECOVERY_INCONSISTENT",
                "A prior registered action has an invalid recovery checkpoint.",
            )
        action_time = packet.get("action_time")
        if isinstance(action_time, dict) and action_time.get("enabled"):
            entries = [entry for entry in action_time.get("entries", []) if isinstance(entry, Mapping)]
            action_time["aggregate_current_planned_minutes"] = sum(
                int(entry.get("planned_minutes", 0)) for entry in entries
            )
            action_time["aggregate_applied_minutes"] = sum(
                int(entry.get("applied_minutes", 0)) for entry in entries
            )
            action_time["recovery_required"] = False
            action_time["recoveries"] = []
        try:
            original_intents = self._turn_record(campaign_id, turn_id)["intents"]
        except (KeyError, TypeError):
            original_intents = []
        completed_ids = sorted(
            str(entry["intent_id"])
            for entry in steps
            if isinstance(entry, Mapping) and entry.get("status") == "completed"
            and isinstance(entry.get("intent_id"), str)
        )
        failed_ids = sorted(
            str(entry["intent_id"])
            for entry in steps
            if isinstance(entry, Mapping)
            and str(entry.get("status") or "").startswith("failed")
            and isinstance(entry.get("intent_id"), str)
        )
        # We must not execute any following intents after an interruption.  A
        # fully checkpointed one-intent turn is completed; a multi-intent turn
        # is terminal but transparently partial, never silently resumed.
        status = (
            "completed"
            if len(steps) >= len(original_intents) and not failed_ids
            else "partial_failed"
        )
        revision_after = self._campaign_revision(campaign_id)
        packet.update({
            "status": status,
            "revision_after": revision_after,
            "revision_delta": revision_after - int(packet.get("revision_before") or revision_after),
            "completed_intents": completed_ids,
            "failed_intents": failed_ids,
            "authoritative": True,
            "context_phase": "recovery_checkpoint",
            "context_refresh_required": True,
            "recovery": {
                "automatic": True,
                "provider_reexecuted": False,
                "time_charge": "applied_once",
            },
        })
        with self.e._write_db() as db:
            db.execute(
                """UPDATE we4_turn_records
                   SET revision_after=?,result_json=?,status=?,updated_at=?
                   WHERE campaign_id=? AND turn_id=? AND status='pending'""",
                (
                    revision_after,
                    self.e._dumps(packet),
                    status,
                    self.e._now(),
                    campaign_id,
                    turn_id,
                ),
            )

    def _apply_registered_time_charge(self, spec: Mapping[str, Any]) -> str:
        """Atomically apply one registered checkpoint's exact time charge.

        ``SimulationKernel.advance_db`` and the time-receipt state transition
        share this transaction.  A process death therefore rolls both back, or
        commits both; unlike a time-limited lease, no slow simulation can be
        reclaimed and double-charged by a second process.
        """

        campaign_id = str(spec["campaign_id"])
        turn_id = str(spec["turn_id"])
        intent_id = str(spec["intent_id"])
        expected_before = str(spec["world_time_before"])
        expected_after = str(spec["world_time_after"])
        with self.e._write_db() as db:
            if not self._registered_provider_receipt_exists_db(
                db, campaign_id, turn_id, intent_id, spec.get("actor_key"),
                str(spec["capability_id"]), spec.get("action_result"),
            ):
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_INCONSISTENT",
                    "A prior registered action cannot be safely recovered.",
                )
            now = self.e._now()
            receipt = db.execute(
                """SELECT * FROM we4_router_time_recovery_receipts
                   WHERE campaign_id=? AND turn_id=? AND intent_id=?""",
                (campaign_id, turn_id, intent_id),
            ).fetchone()
            if receipt is None:
                db.execute(
                    """INSERT INTO we4_router_time_recovery_receipts(
                           campaign_id,turn_id,intent_id,planned_minutes,
                           world_time_before,world_time_after,state,
                           created_at,updated_at)
                       VALUES(?,?,?,?,?,?, 'pending', ?,?)""",
                    (
                        campaign_id, turn_id, intent_id, spec["planned_minutes"],
                        expected_before, expected_after, now, now,
                    ),
                )
                receipt = db.execute(
                    """SELECT * FROM we4_router_time_recovery_receipts
                       WHERE campaign_id=? AND turn_id=? AND intent_id=?""",
                    (campaign_id, turn_id, intent_id),
                ).fetchone()
            if (
                int(receipt["planned_minutes"]) != int(spec["planned_minutes"])
                or str(receipt["world_time_before"]) != expected_before
                or str(receipt["world_time_after"]) != expected_after
            ):
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_INCONSISTENT",
                    "A prior registered action has inconsistent recovery receipt data.",
                )
            state = str(receipt["state"])
            current_time = str(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"]
            )
            if state == "applied":
                # A preceding atomic recovery already proved and committed the
                # charge.  The turn-record finalizer may have crashed afterwards;
                # an unrelated later clock change must not turn that fact into a
                # second charge or a false corruption report.
                return expected_after
            if state == "charging":
                # No new code writes this state, but retain fail-closed handling
                # for an interrupted prerelease build rather than reclaiming a
                # possibly still-running cross-process simulation.
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_IN_PROGRESS",
                    "A prior registered action is being safely recovered.",
                )
            if current_time != expected_before:
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_INCONSISTENT",
                    "A prior registered action has an inconsistent world-time recovery state.",
                )
            # This is the critical atomic pairing: both simulation consequences
            # and ``state='applied'`` commit or roll back together.
            SimulationKernel(self.e).advance_db(
                db,
                campaign_id,
                int(spec["planned_minutes"]),
                reason=f"recovered elapsed time for player intent {intent_id}",
            )
            RulesKernel(self.e)._expire_world_time_db(db, campaign_id)
            applied_time = str(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"]
            )
            if applied_time != expected_after:
                raise ActionTimeError(
                    "ACTION_TIME_RECOVERY_INCONSISTENT",
                    "A prior registered action has an inconsistent world-time recovery state.",
                )
            db.execute(
                """UPDATE we4_router_time_recovery_receipts
                   SET state='applied',applied_at=?,updated_at=?
                   WHERE campaign_id=? AND turn_id=? AND intent_id=? AND state='pending'""",
                (now, now, campaign_id, turn_id, intent_id),
            )
            return applied_time

    def _reconcile_registered_action_times(self, campaign_id: str) -> None:
        """Finish safe router-time receipts left pending by an interrupted turn.

        This runs before a new resolve request is admitted.  It uses only a
        prior registered-provider receipt plus an exact checkpoint; it never
        invokes the provider executor or attempts generic/legacy recovery.
        """

        with self.e._db() as db:
            records = [
                dict(row) for row in db.execute(
                    """SELECT campaign_id,turn_id,actor_key,result_json
                       FROM we4_turn_records
                       WHERE campaign_id=? AND status='pending'
                       ORDER BY created_at,turn_id""",
                    (campaign_id,),
                ).fetchall()
            ]
        for record in records:
            try:
                packet = self.e._loads(str(record["result_json"] or "{}"))
            except (TypeError, ValueError, json.JSONDecodeError):
                # An unclassifiable legacy record cannot be proven to be a
                # registered action checkpoint, so leave its existing behavior.
                logger.warning("unreadable pending turn record %s", record["turn_id"])
                continue
            if not isinstance(packet, Mapping):
                continue
            spec: dict[str, Any] | None = None
            try:
                spec = self._registered_time_recovery_spec(
                    campaign_id=campaign_id,
                    turn_id=str(record["turn_id"]),
                    actor_key=record.get("actor_key"),
                    packet=packet,
                )
                if spec is None:
                    continue
                self._finalize_registered_time_recovery(
                    spec,
                    world_time_after=self._apply_registered_time_charge(spec),
                )
            except ActionTimeError as exc:
                logger.warning(
                    "registered time recovery rejected campaign=%s turn=%s intent=%s code=%s",
                    campaign_id,
                    record["turn_id"],
                    (spec or {}).get("intent_id"),
                    exc.code,
                )
                raise ActionContractError(
                    exc.code,
                    stage="recovery",
                    intent_id=(str(spec["intent_id"]) if spec is not None else None),
                ) from exc

    def resolve_turn(
        self,
        campaign_id: str,
        *,
        actor_kind: str | None = None,
        actor_id: str | None = None,
        raw_player_text: str = "",
        intents: Sequence[dict[str, Any]] = (),
        expected_revision: int | None = None,
        expected_catalog_hash: str | None = None,
        idempotency_key: str | None = None,
        mode: str = "execute",
        capability_ids: Sequence[str] | None = None,
        max_context_chars: int = 14_000,
        include_archive: bool = False,
        continue_on_error: bool = False,
        retry_failed: bool = False,
        location_id: str | None = None,
        enforce_pbem: bool = False,
        pbem_policy_enabled: bool = False,
    ) -> dict[str, Any]:
        pbem_policy_enabled = bool(enforce_pbem and pbem_policy_enabled)
        mode = str(mode or "execute").lower()
        if mode not in {"execute", "plan", "context_only", "capabilities"}:
            raise ValueError("mode must be execute, plan, context_only, or capabilities")
        if capability_ids is not None and mode != "capabilities":
            raise ActionContractError(
                "ACTION_CAPABILITY_CATALOG_SELECTION_MODE_INVALID",
                field="capability_ids",
            )
        self.e._ensure_campaign_exists(campaign_id)
        self.seed_defaults(campaign_id)
        if mode == "capabilities":
            capabilities = self.list_capabilities(campaign_id)
            aliases = INTENT_ALIASES
            if enforce_pbem:
                with self.e._db() as db:
                    allowed = available_public_capabilities_db(db, campaign_id)
                capabilities = [c for c in capabilities if c["capability_id"] in allowed]
                # Campaign identity is already on the envelope; storage update
                # timestamps are not action rules. Keep every capability and
                # its full executable schema within GPT Actions' payload limit.
                capabilities = [
                    {key: value for key, value in c.items() if key not in {"campaign_id", "updated_at"}}
                    for c in capabilities
                ]
                available = {c["capability_id"] for c in capabilities}
                aliases = {
                    alias: capability for alias, capability in PUBLIC_TURN_ALIAS_TO_CAPABILITY.items()
                    if capability in available
                }
            alias_defaults = {
                alias: {"action": action}
                for alias, action in PUBLIC_TURN_ALIAS_TO_ACTION.items()
                if alias in aliases
            }
            # Hash semantic contracts, not per-campaign storage timestamps or
            # world revision. A hot upgrade must invalidate a client's catalog.
            contract_fields = (
                "capability_id", "mode", "provider", "engine_domain", "version",
                "requires", "writes", "context_tiers", "input_schema", "metadata",
            )
            contract = {
                "capabilities": sorted(
                    [{k: c[k] for k in contract_fields if k in c} for c in capabilities],
                    key=lambda c: c["capability_id"],
                ),
                "intent_aliases": dict(sorted(aliases.items())),
                "alias_defaults": dict(sorted(alias_defaults.items())),
                "pbem_version": PBEM_VERSION if pbem_policy_enabled else None,
                "action_contract_version": ACTION_CONTRACT_VERSION if enforce_pbem else None,
            }
            catalog_hash = hashlib.sha256(
                json.dumps(contract, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()

            selected_ids: set[str] | None = None
            if capability_ids is not None:
                if (
                    isinstance(capability_ids, (str, bytes, bytearray, Mapping))
                    or not isinstance(capability_ids, Sequence)
                    or not capability_ids
                ):
                    raise ActionContractError(
                        "ACTION_CAPABILITY_CATALOG_SELECTION_INVALID",
                        field="capability_ids",
                    )
                if len(capability_ids) > CAPABILITY_CATALOG_SELECTION_LIMIT:
                    raise ActionContractError(
                        "ACTION_CAPABILITY_CATALOG_SELECTION_LIMIT_EXCEEDED",
                        field="capability_ids",
                    )
                selected_ids = set()
                for capability_id in capability_ids:
                    if (
                        not isinstance(capability_id, str)
                        or not capability_id
                        or len(capability_id) > 100
                        or not re.fullmatch(r"[a-z][a-z0-9_.]{0,99}", capability_id)
                    ):
                        raise ActionContractError(
                            "ACTION_CAPABILITY_CATALOG_SELECTION_INVALID",
                            field="capability_ids",
                        )
                    selected_ids.add(capability_id)
                available_ids = {capability["capability_id"] for capability in capabilities}
                if not selected_ids.issubset(available_ids):
                    raise ActionContractError(
                        "ACTION_CAPABILITY_UNAVAILABLE",
                        stage="availability",
                        field="capability_ids",
                    )

            returned_capabilities = (
                [
                    capability
                    for capability in capabilities
                    if capability["capability_id"] in selected_ids
                ]
                if selected_ids is not None
                else capabilities
            )
            return {
                "campaign_id": campaign_id,
                "mode": mode,
                "capabilities": returned_capabilities,
                "catalog_delivery": "selected" if selected_ids is not None else "full",
                "intent_aliases": contract["intent_aliases"],
                "alias_defaults": contract["alias_defaults"],
                "schema_version": self.e.SCHEMA_VERSION,
                "action_contract_version": ACTION_CONTRACT_VERSION if enforce_pbem else None,
                "catalog_scope": "public_player" if enforce_pbem else "trusted_internal",
                "catalog_hash": catalog_hash,
                "eligibility": "Available contract surface only; actor, state, locality and resource checks still apply.",
                "protocol_version": "WETP-1.0",
                "public_boundary_enforced": bool(enforce_pbem),
                "action_boundary": {
                    "version": ACTION_CONTRACT_VERSION,
                    "enforced": bool(enforce_pbem),
                    "rejections": [],
                },
                "pbem": {
                    "version": PBEM_VERSION,
                    "enforced": pbem_policy_enabled,
                },
            }

        if enforce_pbem:
            # Validation, planning, execution and the durable receipt must
            # all observe the same nested caller-owned request.
            intents = copy.deepcopy(list(intents))

        def current_discovery(result: dict[str, Any]) -> dict[str, Any]:
            # A receipt freezes outcomes, not the current command menu. Refresh
            # only this read-only projection, without replaying any action.
            if enforce_pbem and actor_kind == "character" and actor_id:
                with self.e._db() as db:
                    result["action_discovery"] = public_action_discovery_db(db, campaign_id)
                    from .creature_access import current, permits
                    if self._public_save_matches_db(db, campaign_id, actor_id):
                        view = current(db, self.e, campaign_id, actor_id)
                        if view:
                            menu = result["action_discovery"]
                            menu["entries"] = [entry for entry in menu["entries"]
                                               if permits(view, entry["capability"], entry["parameters"])]
            return result

        with _shared_turn_lock(self.e), self.e._turn_lock:
            # Never charge a previous command's outstanding time on a plan,
            # context read, or an unauthorized actor's request.
            wrong_save = (
                enforce_pbem and actor_kind == "character" and actor_id
                and not self._public_save_matches(campaign_id, actor_id)
            )
            if wrong_save and (mode != "execute" or not intents):
                raise ActionContractError(
                    "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization"
                )
            if enforce_pbem and actor_kind == "character" and actor_id and not wrong_save:
                # Legacy campaigns may have no slot. An unknown character
                # still cannot recover a clock charge or inspect a receipt.
                try:
                    self.e.get_character(campaign_id, actor_id)
                except KeyError:
                    raise ActionContractError(
                        "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
                    ) from None

            def replay(turn_id: str) -> dict[str, Any] | None:
                existing = self._turn_record(campaign_id, turn_id)
                if not existing:
                    return None
                result = dict(existing.get("result") or {})
                exact_request = bool(idempotency_key) and (
                    existing.get("actor_key") == (self._entity_key(actor_kind, actor_id) if actor_kind and actor_id else None)
                    and self._canonical(existing.get("intents")) == self._canonical(list(intents))
                    and str(existing.get("raw_player_text") or "") == str(raw_player_text or "")[:20_000]
                    and str(result.get("mode") or "") == mode
                    and bool(result.get("public_boundary_enforced", (result.get("pbem") or {}).get("enforced"))) == bool(enforce_pbem)
                )
                if enforce_pbem and actor_kind == "character" and actor_id and not self._public_save_matches(campaign_id, actor_id):
                    if exact_request and mode == "execute":
                        ack = self._succession_acknowledgement(campaign_id, actor_id, existing, intents)
                        if ack:
                            return ack
                    raise ActionContractError(
                        "ACTION_ACTIVE_SAVE_CHARACTER_MISMATCH", stage="authorization"
                    )
                if idempotency_key and not exact_request:
                    raise ValueError("IDEMPOTENCY_KEY_CONFLICT")
                status = existing["status"]
                if status in {"failed", "partial_failed"}:
                    # Public retries need a fresh decision and key. A partial
                    # failure may already include committed commands.
                    if retry_failed and not enforce_pbem:
                        return None
                    result["retry_blocked"] = True
                if status == "pending":
                    result["status"] = "pending_recovery"
                    result["retry_blocked"] = True
                    result["recovery_required"] = True
                    result["recovery"] = {
                        "code": "PENDING_TURN_RECONCILIATION_REQUIRED",
                        "automatic_reexecution": False,
                        "reason": "A prior process stopped before the turn ledger reached a terminal state.",
                    }
                result["idempotent_replay"] = True
                result["turn_record_status"] = status
                result["pbem_policy_current"] = {
                    "version": PBEM_VERSION,
                    "enabled": pbem_policy_enabled,
                }
                return current_discovery(result)

            # A committed execute receipt survives catalog changes. Check its
            # actor and exact request before applying today's admission rules
            # or charging time for any unrelated pending command.
            can_recover = not enforce_pbem or (
                actor_kind == "character" and actor_id and not wrong_save
            )
            keyed_id = None
            if enforce_pbem and mode == "execute" and idempotency_key:
                # An explicit key is independent of campaign revision.
                keyed_id = self._turn_id(
                    campaign_id, actor_kind, actor_id, 0,
                    raw_player_text, intents, idempotency_key, mode, True,
                )
                prior = replay(keyed_id)
                if prior is not None:
                    if prior["turn_record_status"] == "pending" and can_recover:
                        self._reconcile_registered_action_times(campaign_id)
                        return replay(keyed_id) or prior
                    return prior

            if enforce_pbem and expected_catalog_hash is not None:
                current_catalog = self.resolve_turn(
                    campaign_id,
                    mode="capabilities",
                    enforce_pbem=True,
                    pbem_policy_enabled=pbem_policy_enabled,
                )
                if expected_catalog_hash != current_catalog["catalog_hash"]:
                    raise ActionContractError(
                        "ACTION_CONTRACT_STALE", stage="schema",
                        field="expected_catalog_hash",
                    )
            # Schema admission is pure and precedes projection synchronization,
            # reference resolution, PBEM policy, or gameplay-provider work.
            prevalidated = (
                self._normalize_intents(
                    campaign_id,
                    intents,
                    enforce_action_contracts=True,
                )
                if enforce_pbem
                else None
            )
            if mode == "execute" and can_recover:
                self._reconcile_registered_action_times(campaign_id)
            if not enforce_pbem:
                self.sync_existing_entities(campaign_id)
            revision_before = self._campaign_revision(campaign_id)
            effective_expected = revision_before if expected_revision is None else int(expected_revision)
            turn_id = keyed_id or self._turn_id(
                campaign_id, actor_kind, actor_id, effective_expected,
                raw_player_text, intents, idempotency_key, mode, bool(enforce_pbem),
            )

            if keyed_id is None:
                prior = replay(turn_id)
                if prior is not None:
                    return prior

            def check_claim(db: "sqlite3.Connection") -> dict[str, Any] | None:
                # BEGIN IMMEDIATE has acquired the write reservation. An
                # independent engine may have won during preflight. Never
                # replace its pending checkpoint or terminal receipt.
                if db.execute(
                    "SELECT 1 FROM we4_turn_records WHERE campaign_id=? AND turn_id=?",
                    (campaign_id, turn_id),
                ).fetchone():
                    prior = replay(turn_id)
                    if prior is not None:
                        return prior
                if enforce_pbem and mode in {"plan", "context_only"} and actor_kind == "character" and actor_id:
                    # A save can change characters without advancing campaign
                    # revision. Check the prepared read under the receipt lock.
                    self._check_provider_binding_db(db, campaign_id, actor_id, revision_before)
                    return None
                if enforce_pbem and expected_revision is not None and db.execute(
                    "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()[0] != effective_expected:
                    raise ActionContractError(
                        "ACTION_REVISION_CONFLICT", stage="revision", field="expected_revision"
                    )
                return None

            if effective_expected != revision_before:
                if enforce_pbem:
                    raise ActionContractError(
                        "ACTION_REVISION_CONFLICT",
                        stage="revision",
                        field="expected_revision",
                    )
                raise ValueError(
                    f"revision conflict: expected {effective_expected}, current {revision_before}; re-read context before acting"
                )

            normalized = (
                prevalidated
                if prevalidated is not None
                else self._normalize_intents(campaign_id, intents)
            )
            plan = self.capability_plan(
                campaign_id,
                intents,
                enforce_action_contracts=enforce_pbem,
            )
            context = self.compile_context(
                campaign_id,
                actor_kind=actor_kind,
                actor_id=actor_id,
                location_id=location_id,
                intents=intents,
                capability_ids=[x["capability_id"] for x in normalized],
                max_chars=max_context_chars,
                include_archive=include_archive,
                turn_id=turn_id,
                enforce_action_contracts=enforce_pbem,
            )
            actor_key = context.get("actor_key")
            base_result = {
                "protocol_version": "WETP-1.0",
                "campaign_id": campaign_id,
                "turn_id": turn_id,
                "mode": mode,
                "actor_key": actor_key,
                "revision_before": revision_before,
                "expected_revision": effective_expected,
                "capability_plan": plan,
                "context_packet": context,
                "commit_model": "atomic_per_command; ordered turn stops on first required failure",
                "commit_model_detail": "action/time partial commits emit a recovery receipt and are never automatically re-executed",
                "idempotent_replay": False,
                "public_boundary_enforced": bool(enforce_pbem),
                "action_boundary": {
                    "version": ACTION_CONTRACT_VERSION,
                    "enforced": bool(enforce_pbem),
                    "rejections": [],
                },
                "pbem": {
                    "version": PBEM_VERSION,
                    "enforced": pbem_policy_enabled,
                    "decisions": [],
                    "rejected_intents": [],
                },
                "pbem_policy_current": {
                    "version": PBEM_VERSION,
                    "enabled": pbem_policy_enabled,
                },
                "action_time": {"enabled": False},
            }
            base_result["quest_projection_freshness"] = (
                self._quest_freshness_from_context(context)
            )
            current_discovery(base_result)

            pbem_policy = PBEMPolicy(self.e) if pbem_policy_enabled else None
            preflight_effective_parameters: dict[str, dict[str, Any]] = {}
            preflight_denied: dict[str, str] = {}
            if enforce_pbem:
                for intent in normalized:
                    intent_id = intent["intent_id"]
                    try:
                        effective = self._public_action_parameters(
                            campaign_id,
                            actor_kind,
                            actor_id,
                            intent["capability_id"],
                            intent["parameters"],
                        )
                    except ActionContractError as exc:
                        preflight_denied[intent_id] = exc.code
                        base_result["action_boundary"]["rejections"].append({
                            "intent_id": intent_id,
                            "capability_id": intent["capability_id"],
                            "error": exc.public_detail(),
                        })
                        continue
                    preflight_effective_parameters[intent_id] = effective
                    if pbem_policy is None:
                        continue
                    decision = pbem_policy.evaluate(
                        campaign_id, actor_kind=actor_kind, actor_id=actor_id,
                        capability_id=intent["capability_id"], parameters=intent["parameters"],
                    )
                    entry = {"intent_id": intent["intent_id"], "capability_id": intent["capability_id"], **decision.public()}
                    base_result["pbem"]["decisions"].append(entry)
                    if not decision.allowed:
                        base_result["pbem"]["rejected_intents"].append(intent["intent_id"])
                        preflight_denied[intent_id] = decision.code
                    else:
                        preflight_effective_parameters[intent_id] = dict(
                            decision.effective_parameters
                        )

                if actor_kind == "character" and actor_id and not wrong_save:
                    action_time = plan_action_times(
                        self.e,
                        campaign_id,
                        actor_kind,
                        actor_id,
                        normalized,
                        effective_parameters=preflight_effective_parameters,
                        preflight_denied=preflight_denied,
                    )
                    action_time["enabled"] = True
                    action_time["initial_aggregate_planned_minutes"] = action_time["aggregate_planned_minutes"]
                    planned_entries = action_time.pop("entries")
                    action_time["plan_entries"] = planned_entries
                    action_time["entries"] = copy.deepcopy(planned_entries)
                    for entry in action_time["entries"]:
                        entry["status"] = "planned"
                        entry["applied_minutes"] = 0
                    base_result["action_time"] = action_time
                else:
                    base_result["action_time"] = {
                        "enabled": False,
                        "reason": "unauthorized_actor" if wrong_save else "actorless_public_read",
                    }

            if mode in {"plan", "context_only"}:
                status = "planned"
                if mode == "context_only":
                    base_result["capability_plan"] = []
                if (
                    mode == "plan"
                    and enforce_pbem
                    and not intents
                    and actor_kind == "character"
                    and actor_id
                ):
                    from .action_proposals import (
                        ACTION_PROPOSAL_VERSION,
                        MAX_PLAYER_TEXT,
                        propose_actions,
                    )

                    proposal_text = raw_player_text or ""
                    if not isinstance(proposal_text, str):
                        raise TypeError("raw_player_text must be text")
                    if len(proposal_text) > MAX_PLAYER_TEXT:
                        base_result["action_proposals"] = {
                            "version": ACTION_PROPOSAL_VERSION,
                            "candidates": [],
                            "discovery_actions": [],
                            "missing_inputs": [],
                            "ambiguous_targets": [],
                            "recommendation": None,
                            "error": {
                                "code": "ACTION_PROPOSAL_TEXT_TOO_LONG",
                                "stage": "boundedness",
                                "message": (
                                    "Action suggestions accept at most "
                                    f"{MAX_PLAYER_TEXT} characters of player text."
                                ),
                                "retryable": True,
                                "recovery": {
                                    "action": "shorten_player_text_and_replan",
                                    "max_characters": MAX_PLAYER_TEXT,
                                },
                            },
                        }
                    else:
                        base_result["action_proposals"] = propose_actions(
                            self.e,
                            campaign_id,
                            actor_id,
                            proposal_text,
                        )
                base_result.update({"status": status, "steps": [], "revision_after": revision_before})
                with self.e._write_db() as db:
                    prior = check_claim(db)
                    if prior is not None:
                        return prior
                    now = self.e._now()
                    db.execute(
                        """INSERT INTO we4_turn_records(
                               campaign_id,turn_id,actor_key,expected_revision,revision_before,revision_after,
                               raw_player_text,intents_json,capability_plan_json,context_digest,result_json,status,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                           ON CONFLICT(campaign_id,turn_id) DO UPDATE SET
                               result_json=excluded.result_json,status=excluded.status,updated_at=excluded.updated_at""",
                        (
                            campaign_id, turn_id, actor_key, effective_expected, revision_before, revision_before,
                            str(raw_player_text or "")[:20_000], self.e._dumps(list(intents)), self.e._dumps(plan),
                            context["digest"], self.e._dumps(base_result), status, now, now,
                        ),
                    )
                return base_result

            with self.e._write_db() as db:
                prior = check_claim(db)
                if prior is not None:
                    return prior
                now = self.e._now()
                db.execute(
                    """INSERT INTO we4_turn_records(
                           campaign_id,turn_id,actor_key,expected_revision,revision_before,revision_after,
                           raw_player_text,intents_json,capability_plan_json,context_digest,result_json,status,created_at,updated_at)
                       VALUES(?,?,?,?,?,NULL,?,?,?,?,?,'pending',?,?)
                       ON CONFLICT(campaign_id,turn_id) DO UPDATE SET
                           expected_revision=excluded.expected_revision,revision_before=excluded.revision_before,
                           raw_player_text=excluded.raw_player_text,intents_json=excluded.intents_json,
                           capability_plan_json=excluded.capability_plan_json,context_digest=excluded.context_digest,
                           result_json=excluded.result_json,status='pending',updated_at=excluded.updated_at""",
                    (
                        campaign_id, turn_id, actor_key, effective_expected, revision_before,
                        str(raw_player_text or "")[:20_000], self.e._dumps(list(intents)),
                        self.e._dumps(plan), context["digest"], self.e._dumps(base_result), now, now,
                    ),
                )

            def persist_pending_checkpoint(
                phase: str,
                checkpoint_steps: list[dict[str, Any]],
                *,
                checkpoint_intent_id: str | None = None,
            ) -> None:
                packet = copy.deepcopy(base_result)
                ledger_by_id = {
                    entry["intent_id"]: entry
                    for entry in (packet.get("action_time") or {}).get("entries", [])
                }
                for checkpoint_step in checkpoint_steps:
                    checkpoint_time = checkpoint_step.get("action_time")
                    checkpoint_id = checkpoint_step.get("intent_id")
                    if checkpoint_id in ledger_by_id and isinstance(checkpoint_time, dict):
                        ledger_by_id[checkpoint_id].update(copy.deepcopy(checkpoint_time))
                packet.update({
                    "status": "pending",
                    "steps": copy.deepcopy(checkpoint_steps),
                    "revision_after": self._campaign_revision(campaign_id),
                    "execution_checkpoint": {
                        "phase": phase,
                        "intent_id": checkpoint_intent_id,
                        "recovery_required_if_interrupted": True,
                    },
                })
                with self.e._write_db() as checkpoint_db:
                    checkpoint_db.execute(
                        "UPDATE we4_turn_records SET result_json=?,updated_at=? WHERE campaign_id=? AND turn_id=? AND status='pending'",
                        (self.e._dumps(packet), self.e._now(), campaign_id, turn_id),
                    )

            steps: list[dict[str, Any]] = []
            step_by_id: dict[str, dict[str, Any]] = {}
            failed_required = False
            completed_ids: set[str] = set()
            failed_ids: set[str] = set()
            pbem_decisions = {item["intent_id"]: item for item in base_result["pbem"].get("decisions", [])}
            time_by_id = {
                item["intent_id"]: item
                for item in (base_result.get("action_time") or {}).get("entries", [])
            }
            for intent in normalized:
                intent_id = intent["intent_id"]
                time_entry = time_by_id.get(intent_id)
                blocked_by = [x for x in intent["depends_on"] if x in failed_ids]
                if blocked_by:
                    step = {
                        "intent_id": intent_id, "capability_id": intent["capability_id"],
                        "status": "skipped_dependency_failed", "blocked_by": blocked_by,
                        "error": ActionContractError(
                            "ACTION_DEPENDENCY_FAILED", stage="dependency", intent_id=intent_id,
                        ).public_detail(),
                        "revision_before": self._campaign_revision(campaign_id),
                        "revision_after": self._campaign_revision(campaign_id),
                    }
                    if time_entry is not None:
                        time_entry.update({"status": "skipped", "skip_reason": "dependency_failed"})
                        step["action_time"] = dict(time_entry)
                    steps.append(step); step_by_id[intent_id] = step; failed_ids.add(intent_id)
                    if not intent["optional"]:
                        failed_required = True
                        if not continue_on_error: break
                    continue

                success_failed: list[str] = []
                success_missing: list[str] = []
                for ref in intent["requires_success_of"]:
                    outcome = explicit_step_success(step_by_id.get(ref, {}))
                    if outcome is False: success_failed.append(ref)
                    elif outcome is None: success_missing.append(ref)
                if success_failed or success_missing:
                    step = {
                        "intent_id": intent_id, "capability_id": intent["capability_id"],
                        "status": "skipped_success_condition_failed" if success_failed else "skipped_success_signal_missing",
                        "requires_success_of": intent["requires_success_of"],
                        "failed_success_dependencies": success_failed,
                        "missing_success_signals": success_missing,
                        "error": ActionContractError(
                            "ACTION_DEPENDENCY_SUCCESS_MISSING" if success_missing else "ACTION_DEPENDENCY_UNSATISFIED",
                            stage="dependency", intent_id=intent_id,
                        ).public_detail(),
                        "revision_before": self._campaign_revision(campaign_id),
                        "revision_after": self._campaign_revision(campaign_id),
                    }
                    if time_entry is not None:
                        time_entry.update({"status": "skipped", "skip_reason": "success_condition_failed"})
                        step["action_time"] = dict(time_entry)
                    steps.append(step); step_by_id[intent_id] = step; failed_ids.add(intent_id)
                    if not intent["optional"]:
                        failed_required = True
                        if not continue_on_error: break
                    continue

                try:
                    effective_parameters = (
                        self._public_action_parameters(
                            campaign_id,
                            actor_kind,
                            actor_id,
                            intent["capability_id"],
                            intent["parameters"],
                        )
                        if enforce_pbem
                        else dict(intent["parameters"])
                    )
                except ActionContractError as exc:
                    step_revision = self._campaign_revision(campaign_id)
                    if not any(
                        item.get("intent_id") == intent_id
                        for item in base_result["action_boundary"]["rejections"]
                    ):
                        base_result["action_boundary"]["rejections"].append({
                            "intent_id": intent_id,
                            "capability_id": intent["capability_id"],
                            "error": exc.public_detail(),
                        })
                    step = {
                        "intent_id": intent_id,
                        "intent_type": intent["intent_type"],
                        "capability_id": intent["capability_id"],
                        "mode": intent["manifest"]["mode"],
                        "status": "rejected_by_action_boundary",
                        "optional": intent["optional"],
                        "revision_before": step_revision,
                        "revision_after": step_revision,
                        "revision_delta": 0,
                        "error": exc.public_detail(),
                    }
                    if time_entry is not None:
                        time_entry.update({
                            "status": "skipped",
                            "skip_reason": "rejected_by_action_boundary",
                        })
                        step["action_time"] = dict(time_entry)
                    steps.append(step)
                    step_by_id[intent_id] = step
                    failed_ids.add(intent_id)
                    if not intent["optional"]:
                        failed_required = True
                        if not continue_on_error:
                            break
                    continue
                pbem_public: dict[str, Any] | None = None
                successful_fpc = False
                if pbem_policy is not None:
                    successful_fpc = bool(intent["requires_success_of"]) and all(
                        bool(((step_by_id.get(ref, {}).get("pbem") or {}).get("audit") or {}).get("fpc"))
                        for ref in intent["requires_success_of"]
                    )
                    decision = pbem_policy.evaluate(
                        campaign_id, actor_kind=actor_kind, actor_id=actor_id,
                        capability_id=intent["capability_id"], parameters=intent["parameters"],
                        successful_prerequisite=successful_fpc,
                    )
                    pbem_public = decision.public()
                    pbem_decisions[intent_id] = {"intent_id": intent_id, "capability_id": intent["capability_id"], **pbem_public}
                    if not decision.allowed:
                        step_revision = self._campaign_revision(campaign_id)
                        step = {
                            "intent_id": intent_id, "intent_type": intent["intent_type"],
                            "capability_id": intent["capability_id"], "mode": intent["manifest"]["mode"],
                            "status": "rejected_by_pbem", "optional": intent["optional"],
                            "revision_before": step_revision, "revision_after": step_revision,
                            "revision_delta": 0, "pbem": pbem_public,
                            "error": pbem_public.get("error") or {"code": decision.code, "retryable": False},
                        }
                        if time_entry is not None:
                            time_entry.update({"status": "skipped", "skip_reason": "rejected_by_pbem"})
                            step["action_time"] = dict(time_entry)
                        steps.append(step); step_by_id[intent_id] = step; failed_ids.add(intent_id)
                        if not intent["optional"]:
                            failed_required = True
                            if not continue_on_error: break
                        continue
                    effective_parameters = decision.effective_parameters

                # Keep the public resolution separate from private replay keys
                # and executor-only metadata added below.
                admitted = copy.deepcopy(effective_parameters) if enforce_pbem else None
                if intent["capability_id"] == "environment.interact":
                    effective_parameters = dict(effective_parameters)
                    effective_parameters.setdefault("_intent_type", intent["intent_type"])
                elif intent["capability_id"] == "economy.interact":
                    effective_parameters = dict(effective_parameters)
                    effective_parameters.setdefault("_intent_type", intent["intent_type"])
                    # Never trust a caller-provided replay key. The turn ledger
                    # derives a stable actor-scoped key from canonical turn data.
                    effective_parameters.pop("transaction_key", None)
                    effective_parameters.pop("idempotency_key", None)
                    effective_parameters["_server_transaction_key"] = f"wetp:{turn_id}:{intent_id}"
                elif intent["capability_id"] == "world.advance":
                    effective_parameters = dict(effective_parameters)
                    effective_parameters.pop("_server_activity_execution_key", None)
                    effective_parameters["_server_activity_execution_key"] = (
                        f"wetp:{turn_id}:{intent_id}"
                    )
                elif intent["capability_id"] in ({"agency.affordance.execute", "equipment.interact", "player.interact"} | {provider.capability_id for provider in PUBLIC_ACTION_REGISTRY}):
                    effective_parameters = dict(effective_parameters)
                    effective_parameters.pop("_server_execution_key", None)
                    effective_parameters["_server_execution_key"] = (
                        f"wetp:{turn_id}:{intent_id}"
                    )
                step_revision_before = self._campaign_revision(campaign_id)
                world_time_before = str(self.e.get_campaign(campaign_id)["world_time"])
                action_completed = False
                action_result: Any = None
                try:
                    # An earlier action can make a previously unavailable target
                    # local. Authorization has now succeeded; derive its time
                    # from current state instead of executing a zero-cost denial.
                    if time_entry is not None and time_entry.get("mode") == "policy_denied":
                        refreshed = plan_action_times(
                            self.e, campaign_id, actor_kind, actor_id, [intent],
                            effective_parameters={intent_id: effective_parameters},
                        )["entries"][0]
                        other_minutes = sum(
                            int(entry.get("planned_minutes", 0))
                            if entry.get("status") == "planned"
                            else int(entry.get("applied_minutes", 0))
                            for entry in time_by_id.values() if entry is not time_entry
                        )
                        if other_minutes + int(refreshed["planned_minutes"]) > MAX_PLAYER_TIME_ADVANCE_MINUTES:
                            raise ActionTimeError(
                                "ACTION_TIME_TURN_TOTAL_OUT_OF_RANGE",
                                "The newly available action exceeds the turn duration limit.",
                            )
                        time_entry.update(refreshed)
                        time_entry["replanned_after_authorization"] = True
                    if time_entry is not None and time_entry.get("route"):
                        actual_location = str(self.e.get_actor(campaign_id, actor_kind, actor_id).get("location") or "")
                        expected_location = str(time_entry["route"].get("from") or "")
                        if actual_location != expected_location:
                            replanned = replan_route_from_actual(
                                self.e,
                                campaign_id,
                                time_entry,
                                actual_location,
                                actor_kind=actor_kind,
                                actor_id=actor_id,
                            )
                            other_minutes = sum(
                                int(entry.get("applied_minutes", 0))
                                if entry.get("status") not in {"planned"}
                                else int(entry.get("planned_minutes", 0))
                                for entry in time_by_id.values()
                                if entry is not time_entry
                            )
                            if other_minutes + int(replanned["planned_minutes"]) > MAX_PLAYER_TIME_ADVANCE_MINUTES:
                                raise ActionTimeError(
                                    "ACTION_TIME_TURN_TOTAL_OUT_OF_RANGE",
                                    "The authoritative route replan exceeds the turn duration limit.",
                                )
                            time_entry.update(replanned)

                    planned_minutes = (
                        int(time_entry.get("planned_minutes", 0))
                        if time_entry is not None
                        else 0
                    )
                    capability_applies_automatic_time = bool(
                        time_entry is not None
                        and time_entry.get("automatic")
                        and intent["capability_id"] == "actor.move"
                    )
                    # Direct engine writes can race a turn even under the
                    # shared turn lock. Check again inside the provider's own
                    # write reservation, before it changes any gameplay state.
                    guard = self.e._guard_provider_writes(
                        campaign_id, actor_id, steps[-1]["revision_after"] if steps else revision_before,
                        partial(
                            self._refresh_public_step_db, campaign_id=campaign_id, actor_id=actor_id,
                            intent=intent, admitted=admitted, pbem_policy=pbem_policy,
                            successful_fpc=successful_fpc, planned_minutes=planned_minutes,
                            planned_route=(time_entry or {}).get("route"),
                        ),
                    ) if enforce_pbem else nullcontext()
                    with guard:
                        action_result = self._execute_capability(
                            campaign_id, actor_kind, actor_id, intent["capability_id"], effective_parameters,
                            enforce_pbem=enforce_pbem,
                            automatic_minutes=(planned_minutes if capability_applies_automatic_time else 0),
                            automatic_reason=f"elapsed time for player intent {intent_id}",
                        )
                    action_completed = True
                    world_time_after_action = str(self.e.get_campaign(campaign_id)["world_time"])

                    if time_entry is not None:
                        if bool(time_entry.get("automatic")) and not capability_applies_automatic_time:
                            if world_time_after_action != world_time_before:
                                raise ActionTimeError(
                                    "ACTION_TIME_DOUBLE_COUNT_GUARD",
                                    "The action changed world time before its router-owned time charge.",
                                )
                            if planned_minutes:
                                pending_time = dict(time_entry)
                                pending_time.update({
                                    "status": "time_application_unknown_if_interrupted",
                                    "application_state": "unknown_if_interrupted",
                                    "applied_minutes": None,
                                    "world_time_before": world_time_before,
                                    "world_time_after": None,
                                })
                                persist_pending_checkpoint(
                                    "action_committed_time_pending",
                                    [
                                        *steps,
                                        {
                                            "intent_id": intent_id,
                                            "intent_type": intent["intent_type"],
                                            "capability_id": intent["capability_id"],
                                            "status": "action_committed_time_pending",
                                            "revision_before": step_revision_before,
                                            "revision_after": self._campaign_revision(campaign_id),
                                            "result": action_result,
                                            "action_time": pending_time,
                                        },
                                    ],
                                    checkpoint_intent_id=intent_id,
                                )
                                registered_provider = PUBLIC_ACTION_REGISTRY.get(
                                    intent["capability_id"]
                                )
                                if (
                                    registered_provider is not None
                                    and registered_provider.time_application == "router"
                                ):
                                    # Normal execution and crash recovery share
                                    # the same atomic simulation+receipt path.
                                    # The provider has already committed its own
                                    # idempotent receipt; this never reruns it.
                                    world_time_after_charge = self._apply_registered_time_charge(
                                        self._registered_time_charge_spec_from_execution(
                                            campaign_id=campaign_id,
                                            turn_id=turn_id,
                                            actor_key=actor_key,
                                            intent_id=intent_id,
                                            capability_id=intent["capability_id"],
                                            action_result=action_result,
                                            planned_minutes=planned_minutes,
                                            world_time_before=world_time_before,
                                        )
                                    )
                                else:
                                    self.e.advance_world(
                                        campaign_id,
                                        planned_minutes,
                                        reason=f"elapsed time for player intent {intent_id}",
                                        simulate=True,
                                    )
                                    world_time_after_charge = str(
                                        self.e.get_campaign(campaign_id)["world_time"]
                                    )
                                charge_seconds = (
                                    datetime.fromisoformat(world_time_after_charge)
                                    - datetime.fromisoformat(world_time_before)
                                ).total_seconds()
                                charge_minutes = int(charge_seconds // 60) if charge_seconds >= 0 else 0
                                committed_time = dict(time_entry)
                                committed_time.update({
                                    "status": "time_committed_verification_pending",
                                    "application_state": "committed",
                                    "applied_minutes": charge_minutes,
                                    "world_time_before": world_time_before,
                                    "world_time_after": world_time_after_charge,
                                })
                                persist_pending_checkpoint(
                                    "time_committed_verification_pending",
                                    [
                                        *steps,
                                        {
                                            "intent_id": intent_id,
                                            "intent_type": intent["intent_type"],
                                            "capability_id": intent["capability_id"],
                                            "status": "time_committed_verification_pending",
                                            "revision_before": step_revision_before,
                                            "revision_after": self._campaign_revision(campaign_id),
                                            "result": action_result,
                                            "action_time": committed_time,
                                        },
                                    ],
                                    checkpoint_intent_id=intent_id,
                                )

                        world_time_after = str(self.e.get_campaign(campaign_id)["world_time"])
                        elapsed_seconds = (
                            datetime.fromisoformat(world_time_after) - datetime.fromisoformat(world_time_before)
                        ).total_seconds()
                        if elapsed_seconds < 0 or elapsed_seconds % 60:
                            raise ActionTimeError(
                                "ACTION_TIME_LEDGER_INVALID",
                                "World time did not resolve to a non-negative whole-minute duration.",
                            )
                        applied_minutes = int(elapsed_seconds // 60)
                        activity = (
                            action_result.get("activity")
                            if isinstance(action_result, Mapping)
                            and isinstance(action_result.get("activity"), Mapping)
                            else None
                        )
                        interrupted_wait = (
                            (time_entry.get("mode") == "explicit_wait" or (
                                intent["capability_id"] == "institutions.interact"
                                and effective_parameters.get("action") in {"work_shift", "accept_work_terms", "resume_work_shift"}
                            ) or (
                                intent["capability_id"] == "player.housing.interact"
                                and effective_parameters.get("action") == "work"
                            ) or (
                                intent["capability_id"] == "player.construction.interact"
                                and effective_parameters.get("action") == "work"
                            ))
                            and activity is not None
                            and activity.get("status") == "interrupted"
                            and 0 <= applied_minutes < planned_minutes
                            and int(activity.get("remaining_minutes", -1))
                            == planned_minutes - applied_minutes
                        )
                        if applied_minutes != planned_minutes and not interrupted_wait:
                            raise ActionTimeError(
                                "ACTION_TIME_LEDGER_MISMATCH",
                                "The committed world-time delta did not match the prevalidated duration.",
                            )
                        time_entry.update({
                            "status": (
                                "interrupted" if interrupted_wait
                                else "applied" if applied_minutes
                                else "observed_no_time"
                            ),
                            "applied_minutes": applied_minutes,
                            "world_time_before": world_time_before,
                            "world_time_after": world_time_after,
                        })
                        if activity is not None:
                            time_entry.update({
                                "activity_id": activity.get("id"),
                                "remaining_minutes": activity.get("remaining_minutes"),
                                "activity_status": activity.get("status"),
                            })

                    step_revision_after = self._campaign_revision(campaign_id)
                    step = {
                        "intent_id": intent_id, "intent_type": intent["intent_type"],
                        "capability_id": intent["capability_id"], "mode": intent["manifest"]["mode"],
                        "status": "completed", "revision_before": step_revision_before,
                        "revision_after": step_revision_after,
                        "revision_delta": step_revision_after - step_revision_before, "result": action_result,
                    }
                    if time_entry is not None: step["action_time"] = dict(time_entry)
                    if pbem_public is not None: step["pbem"] = pbem_public
                    steps.append(step); step_by_id[intent_id] = step; completed_ids.add(intent_id)
                    persist_pending_checkpoint(
                        "intent_complete",
                        steps,
                        checkpoint_intent_id=intent_id,
                    )
                except Exception as exc:
                    step_revision_after = self._campaign_revision(campaign_id)
                    if not action_completed and isinstance(exc, ActionContractError) and exc.stage == "revision":
                        # A competing writer's revision and time are not a
                        # partial commit by this rejected step.
                        step_revision_before = step_revision_after
                        world_time_before = str(self.e.get_campaign(campaign_id)["world_time"])
                    if time_entry is not None:
                        world_time_after = str(self.e.get_campaign(campaign_id)["world_time"])
                        elapsed_seconds = (
                            datetime.fromisoformat(world_time_after) - datetime.fromisoformat(world_time_before)
                        ).total_seconds()
                        applied_minutes = int(elapsed_seconds // 60) if elapsed_seconds >= 0 else 0
                        time_entry.update({
                            "status": "failed_after_action" if action_completed else "skipped",
                            "skip_reason": "time_commit_failed" if action_completed else "action_failed",
                            "applied_minutes": applied_minutes,
                            "world_time_before": world_time_before,
                            "world_time_after": world_time_after,
                        })
                        if action_completed:
                            remaining_minutes = max(
                                0,
                                int(time_entry.get("planned_minutes", 0)) - applied_minutes,
                            )
                            time_entry["recovery"] = {
                                "required": remaining_minutes > 0,
                                "code": "ACTION_TIME_ADMIN_REPAIR_REQUIRED",
                                "minutes_remaining": remaining_minutes,
                                "plan_digest": (base_result.get("action_time") or {}).get("plan_digest"),
                            }
                    public_error = _public_step_error(exc)
                    if action_completed and not isinstance(exc, ActionTimeError):
                        public_error = {"code": "ACTION_TIME_COMMIT_FAILED", "retryable": False}
                    step = {
                        "intent_id": intent_id, "intent_type": intent["intent_type"],
                        "capability_id": intent["capability_id"], "mode": intent["manifest"]["mode"],
                        "status": "failed_time_commit" if action_completed else "failed", "optional": intent["optional"],
                        "revision_before": step_revision_before, "revision_after": step_revision_after,
                        "revision_delta": step_revision_after - step_revision_before,
                        "error": public_error,
                    }
                    if action_completed: step["result"] = action_result
                    if time_entry is not None: step["action_time"] = dict(time_entry)
                    if pbem_public is not None: step["pbem"] = pbem_public
                    steps.append(step); step_by_id[intent_id] = step; failed_ids.add(intent_id)
                    if action_completed or not intent["optional"]:
                        failed_required = True
                        if not continue_on_error: break

            committed_mutation = any(
                int(step.get("revision_delta", 0)) > 0
                for step in steps
            )
            if committed_mutation:
                try:
                    quest_sync = self.e.quest_runtime_dispatch(
                        "step_if_active", campaign_id, {"max_batches": 4}
                    )
                    if quest_sync.get("more_events"):
                        base_result.setdefault("runtime_warnings", []).append(
                            {"code": "QUEST_RUNTIME_BACKLOG_REMAINS", "retryable": True}
                        )
                except Exception:
                    logger.exception("quest runtime synchronization failed after turn %s", turn_id)
                    base_result.setdefault("runtime_warnings", []).append(
                        {"code": "QUEST_RUNTIME_SYNC_FAILED", "retryable": True}
                    )

            if pbem_policy is not None:
                ordered_decisions = [pbem_decisions[x["intent_id"]] for x in normalized if x["intent_id"] in pbem_decisions]
                base_result["pbem"]["decisions"] = ordered_decisions
                base_result["pbem"]["rejected_intents"] = [x["intent_id"] for x in ordered_decisions if x.get("decision") == "deny"]

            action_time_packet = base_result.get("action_time") or {}
            for entry in action_time_packet.get("entries", []):
                if entry.get("status") == "planned":
                    entry.update({"status": "skipped", "skip_reason": "turn_stopped_before_execution"})
            if action_time_packet.get("enabled"):
                # The original aggregate and digest describe plan_entries.
                # Execution may replan; expose that ledger total separately.
                action_time_packet["aggregate_current_planned_minutes"] = sum(
                    int(entry.get("planned_minutes", 0))
                    for entry in action_time_packet.get("entries", [])
                )
                action_time_packet["aggregate_applied_minutes"] = sum(
                    int(entry.get("applied_minutes", 0))
                    for entry in action_time_packet.get("entries", [])
                )
                recoveries = [
                    {"intent_id": entry["intent_id"], **entry["recovery"]}
                    for entry in action_time_packet.get("entries", [])
                    if isinstance(entry.get("recovery"), dict) and entry["recovery"].get("required")
                ]
                action_time_packet["recovery_required"] = bool(recoveries)
                action_time_packet["recoveries"] = recoveries

            revision_after = self._campaign_revision(campaign_id)
            if failed_required:
                status = "partial_failed" if any(
                    x["status"] == "completed" or int(x.get("revision_delta", 0)) > 0
                    for x in steps
                ) else "failed"
            else:
                status = "completed"
            result_packet = dict(base_result)
            result_packet.update({
                "status": status,
                "steps": steps,
                "revision_after": revision_after,
                "revision_delta": revision_after - revision_before,
                "completed_intents": sorted(completed_ids),
                "failed_intents": sorted(failed_ids),
                "authoritative": True,
            })
            # Re-sync the graph after typed-table mutations. RESOLVED/SIMULATED/
            # AUTHOR turns return a post-commit context packet so narration is
            # compiled from committed state rather than the pre-action snapshot.
            self.sync_existing_entities(campaign_id)
            mutating_turn = any(intent["manifest"]["mode"] in MUTATING_MODES for intent in normalized)
            if mutating_turn:
                try:
                    post_context = self.compile_context(
                        campaign_id, actor_kind=actor_kind, actor_id=actor_id, location_id=location_id,
                        intents=intents, capability_ids=[x["capability_id"] for x in normalized],
                        max_chars=max_context_chars, include_archive=include_archive, turn_id=turn_id,
                        enforce_action_contracts=enforce_pbem,
                    )
                except ActionContractError as exc:
                    if not enforce_pbem or exc.code not in {"ACTION_CAPABILITY_UNAVAILABLE", "CONTEXT_BUDGET_UNSAT"}:
                        raise
                    # Preserve the receipt even if the committed scene no
                    # longer fits. Never present pre-commit state as current.
                    if exc.code == "CONTEXT_BUDGET_UNSAT":
                        result_packet["context_refresh_required"] = True
                    post_context = {"actor_key": actor_key, "context": {}, "digest": self._digest({})}
                result_packet["context_packet"] = post_context
                result_packet["quest_projection_freshness"] = (
                    self._quest_freshness_from_context(post_context)
                )
                result_packet["context_phase"] = "post_commit"
            else:
                result_packet["context_phase"] = "read_snapshot"
            with self.e._write_db() as db:
                if (enforce_pbem and actor_kind == "character" and actor_id
                        and not self._public_save_matches_db(db, campaign_id, actor_id)):
                    result_packet["context_packet"] = {
                        "actor_key": actor_key, "context": {}, "digest": self._digest({}),
                    }
                db.execute(
                    "UPDATE we4_turn_records SET revision_after=?,context_digest=?,result_json=?,status=?,updated_at=? WHERE campaign_id=? AND turn_id=?",
                    (
                        revision_after, result_packet["context_packet"]["digest"], self.e._dumps(result_packet), status,
                        self.e._now(), campaign_id, turn_id,
                    ),
                )
            return result_packet

    def get_turn(self, campaign_id: str, turn_id: str) -> dict[str, Any]:
        turn_id = self.e._clean_id(turn_id)
        record = self._turn_record(campaign_id, turn_id)
        if not record:
            raise KeyError(f"unknown turn: {turn_id}")
        return record

    def dispatch(self, operation: str, campaign_id: str, payload: dict[str, Any] | None = None) -> Any:
        p = dict(payload or {})
        operation = str(operation or "").strip().lower()
        if operation == "capabilities":
            return self.list_capabilities(campaign_id, enabled_only=bool(p.get("enabled_only", True)))
        if operation == "sync_entities":
            return self.sync_existing_entities(campaign_id)
        if operation == "list_entities":
            return self.list_entities(campaign_id, **p)
        if operation == "get_entity":
            return self.get_entity(campaign_id, p["entity"])
        if operation == "upsert_relation":
            return self.upsert_relation(campaign_id, **p)
        if operation == "relations_for":
            entity = p.pop("entity")
            return self.relations_for(campaign_id, entity, **p)
        if operation == "graph_path":
            return self.graph_path(campaign_id, **p)
        if operation == "assert_fact":
            return self.assert_fact(campaign_id, **p)
        if operation == "retract_fact":
            return self.retract_fact(campaign_id, **p)
        if operation == "set_belief":
            return self.set_belief(campaign_id, **p)
        if operation == "transfer_information":
            return self.transfer_information(campaign_id, **p)
        if operation == "knowledge":
            return self.knowledge_snapshot(campaign_id, **p)
        if operation == "compile_context":
            return self.compile_context(campaign_id, **p)
        if operation == "resolve_turn":
            return self.resolve_turn(campaign_id, **p)
        if operation == "get_turn":
            return self.get_turn(campaign_id, p["turn_id"])
        raise ValueError(f"unknown turn-router operation: {operation}")
