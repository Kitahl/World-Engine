"""Provider-owned recovery proofs must bind every receipt identity component."""
from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from world_engine.public_action_providers import (
    CRAFTING_PROVIDER,
    JUSTICE_PROVIDER,
    SOCIAL_PROVIDER,
    SURVIVAL_PROVIDER,
)

_CASES = (
    pytest.param(
        SURVIVAL_PROVIDER,
        """CREATE TABLE player_survival_operations(
               campaign_id TEXT, character_id TEXT, operation_id TEXT,
               operation_type TEXT)""",
        "INSERT INTO player_survival_operations VALUES(?,?,?,?)",
        ("c", "hero", "wetp:turn:intent", "consume"),
        {"action": "consume"},
        {"action": "status"},
        id="survival",
    ),
    pytest.param(
        JUSTICE_PROVIDER,
        """CREATE TABLE justice_action_receipts(
               campaign_id TEXT, actor_kind TEXT, actor_id TEXT,
               request_key TEXT, operation TEXT)""",
        "INSERT INTO justice_action_receipts VALUES(?,?,?,?,?)",
        ("c", "character", "hero", "wetp:turn:intent", "negotiate_public"),
        {"action": "negotiate"},
        {"action": "surrender"},
        id="justice-negotiate-mapping",
    ),
    pytest.param(
        CRAFTING_PROVIDER,
        """CREATE TABLE economy_transactions(
               campaign_id TEXT, actor_kind TEXT, actor_id TEXT,
               tx_key TEXT, kind TEXT)""",
        "INSERT INTO economy_transactions VALUES(?,?,?,?,?)",
        ("c", "character", "hero", "wetp:turn:intent", "player_crafting"),
        {"action": "craft"},
        {"action": "options"},
        id="crafting",
    ),
    pytest.param(
        SOCIAL_PROVIDER,
        """CREATE TABLE player_social_operations(
               campaign_id TEXT, character_id TEXT, operation_id TEXT)""",
        "INSERT INTO player_social_operations VALUES(?,?,?)",
        ("c", "hero", "wetp:turn:intent"),
        {"action": "attempt"},
        {"action": "options"},
        id="social",
    ),
)


@pytest.mark.parametrize(
    "guard", ("control", "campaign", "actor", "key", "action", "missing")
)
@pytest.mark.parametrize(
    "provider,create_sql,insert_sql,row,action_result,wrong_action_result", _CASES
)
def test_router_time_receipt_verifier_fails_closed_on_identity_mismatch(
    provider: Any,
    create_sql: str,
    insert_sql: str,
    row: tuple[str, ...],
    action_result: dict[str, str],
    wrong_action_result: dict[str, str],
    guard: str,
) -> None:
    db = sqlite3.connect(":memory:")
    try:
        db.execute(create_sql)
        if guard != "missing":
            db.execute(insert_sql, row)

        campaign_id = "wrong-campaign" if guard == "campaign" else "c"
        actor_id = "wrong-actor" if guard == "actor" else "hero"
        execution_key = "wetp:wrong:key" if guard == "key" else "wetp:turn:intent"
        result = wrong_action_result if guard == "action" else action_result
        verifier = provider.time_recovery_receipt_exists

        assert verifier is not None
        assert bool(
            verifier(db, campaign_id, actor_id, execution_key, result)
        ) is (guard == "control")
    finally:
        db.close()
