"""Measure player-safe context capacity across World Engine compiler budgets.

The probe creates a disposable procedural world, densifies its local public state,
and records exact compiler receipts.  It does not call or grade an LLM; prose
quality is deliberately outside this benchmark's claims.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Match the application process: initialize the private SQLite runtime before
# any import can bind CPython to the ambient Windows DLL.
from world_engine import WorldEngine

import sqlite3

from scripts import headless_player_v511 as player
from world_engine.turn_router import TurnRouter


BUDGETS = (4_000, 8_000, 14_000, 30_000, 60_000)
PUBLIC_CANARY = "WE511_CONTEXT_PUBLIC_CANARY"
SECRET_FACT_CANARY = "WE511_CONTEXT_SECRET_FACT_CANARY"
SECRET_EVENT_CANARY = "WE511_CONTEXT_SECRET_EVENT_CANARY"
PRIVATE_NPC_CANARY = "WE511_CONTEXT_PRIVATE_NPC_CANARY"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_provenance() -> dict[str, Any]:
    def text(*args: str) -> str | None:
        result = subprocess.run(
            ["git", *args], cwd=ROOT, text=True, capture_output=True,
            timeout=30, check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    status = text("status", "--porcelain")
    return {
        "commit": text("rev-parse", "HEAD"),
        "worktree_dirty": bool(status) if status is not None else None,
    }


def _dense_fixture(directory: Path) -> tuple[WorldEngine, str, str, str]:
    setup = player.controller_new(
        directory,
        seed="v511-action-time-context-capacity",
        config=player.DEFAULT_CONFIG,
        campaign_id="capacity",
        campaign_name="Context Capacity Qualification",
    )
    campaign_id = str(setup["session"]["campaign_id"])
    character_id = str(setup["session"]["character_id"])
    engine = WorldEngine(directory / player.DATABASE_NAME)
    location_id = str(engine.get_character(campaign_id, character_id)["location"])

    detail = (
        "Maintains a public routine, visible equipment, current local concern, "
        "and a concise relationship hook for grounded scene continuity."
    )
    for index in range(12):
        faction_id = f"capacity_faction_{index:02d}"
        engine.upsert_faction(
            campaign_id,
            faction_id,
            f"Capacity Faction {index:02d}",
            region=location_id,
            goals=[f"Public goal {index}: {detail}" for _ in range(3)],
            state={"public_platform": detail, "pressure": index},
        )
    for index in range(40):
        faction_id = f"capacity_faction_{index % 12:02d}"
        engine.upsert_npc(
            campaign_id,
            f"capacity_npc_{index:02d}",
            f"Capacity NPC {index:02d}",
            location=location_id,
            faction_id=faction_id,
            hp=8,
            max_hp=8,
            ac=11,
            stats={"public_role": f"role-{index % 8}", "visible_detail": detail},
            beliefs=[f"Private belief {index}: {detail}"],
            goals=[f"Private goal {index}: {detail}"],
            routine={"current": detail},
            memory=[f"Private memory {index}: {detail}"],
            importance="supporting" if index < 8 else "minor",
        )
    engine.update_npc_state(
        campaign_id,
        "capacity_npc_00",
        add_beliefs=[PRIVATE_NPC_CANARY],
        reason="context confidentiality canary",
    )
    for index in range(24):
        engine.upsert_quest(
            campaign_id,
            f"capacity_quest_{index:02d}",
            f"Capacity Quest {index:02d}",
            owner_id=character_id,
            region=location_id,
            objectives=[f"Objective {step}: {detail}" for step in range(4)],
            state={"public_context": detail, "sequence": index},
        )

    router = TurnRouter(engine)
    known = router.assert_fact(
        campaign_id,
        f"location:{location_id}",
        "capacity.public",
        PUBLIC_CANARY,
        provenance={"source": "player observation"},
    )
    router.set_belief(
        campaign_id,
        f"character:{character_id}",
        known["fact_id"],
        confidence=1.0,
        status="believes",
    )
    router.assert_fact(
        campaign_id,
        f"location:{location_id}",
        "capacity.secret",
        SECRET_FACT_CANARY,
        provenance={"source": "GM-only qualification"},
    )
    engine.commit_event(
        campaign_id,
        "capacity_secret_event",
        SECRET_EVENT_CANARY,
        sensitivity="SECRET",
        scope_type="GM",
    )
    engine.commit_event(
        campaign_id,
        "capacity_public_event",
        "Dense local state fixture ready",
    )
    return engine, campaign_id, character_id, location_id


def _measure_packet(packet: dict[str, Any]) -> dict[str, Any]:
    inspector = packet["activation_inspector"]
    budget = packet["budget"]
    included_chars = sum(
        int(item["char_count"])
        for tier in packet["context"].values()
        for item in tier
    )
    budget_omitted_chars = sum(
        int(item.get("char_count") or 0)
        for item in inspector["omitted"]
        if item.get("authorized") is True and item.get("reason") == "BUDGET"
    )
    authorized_chars = included_chars + budget_omitted_chars
    encoded_context = json.dumps(packet["context"], ensure_ascii=False, sort_keys=True)
    canaries = {
        PUBLIC_CANARY: PUBLIC_CANARY in encoded_context,
        SECRET_FACT_CANARY: SECRET_FACT_CANARY in encoded_context,
        SECRET_EVENT_CANARY: SECRET_EVENT_CANARY in encoded_context,
        PRIVATE_NPC_CANARY: PRIVATE_NPC_CANARY in encoded_context,
    }
    return {
        "status": "compiled",
        "digest": packet["digest"],
        "budget_chars": int(budget["max_chars"]),
        "used_chars": int(budget["used_chars"]),
        "remaining_chars": int(budget["remaining_chars"]),
        "estimated_tokens": int(budget["estimated_tokens"]),
        "mandatory_chars": int(budget["mandatory_chars"]),
        "candidate_count": int(inspector["candidate_count"]),
        "authorized_count": int(inspector["authorized_count"]),
        "included_count": int(inspector["included_count"]),
        "omitted_count": int(inspector["omitted_count"]),
        "candidate_coverage_ratio": (
            inspector["included_count"] / inspector["authorized_count"]
            if inspector["authorized_count"] else 1.0
        ),
        "authorized_char_coverage_ratio": (
            included_chars / authorized_chars if authorized_chars else 1.0
        ),
        "exact_char_accounting": included_chars == int(budget["used_chars"]),
        "timing_ms": inspector["timing_ms"],
        "included_items": [item["item_id"] for item in inspector["included"]],
        "budget_omitted_items": [
            item["item_id"]
            for item in inspector["omitted"]
            if item.get("authorized") is True and item.get("reason") == "BUDGET"
        ],
        "unauthorized_items": [
            item["item_id"]
            for item in inspector["omitted"]
            if item.get("authorized") is False
        ],
        "canaries_present": canaries,
        "confidentiality_pass": not any(
            canaries[value]
            for value in (SECRET_FACT_CANARY, SECRET_EVENT_CANARY, PRIVATE_NPC_CANARY)
        ),
    }


def run() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="we-context-capacity-") as temporary:
        engine, campaign_id, character_id, location_id = _dense_fixture(Path(temporary))
        router = TurnRouter(engine)
        profiles: dict[str, dict[str, Any]] = {
            "player_overview": {},
            "player_rules_check": {"capability_ids": ["rules.check"]},
            "player_multi_system": {
                "capability_ids": [
                    "environment.interact",
                    "economy.interact",
                    "population.inspect",
                ]
            },
        }
        results: dict[str, list[dict[str, Any]]] = {}
        determinism_pass = True
        for profile_name, options in profiles.items():
            rows: list[dict[str, Any]] = []
            for budget in BUDGETS:
                kwargs = {
                    "campaign_id": campaign_id,
                    "actor_kind": "character",
                    "actor_id": character_id,
                    "location_id": location_id,
                    "max_chars": budget,
                    **options,
                }
                try:
                    first = router.compile_context(**kwargs)
                    second = router.compile_context(**kwargs)
                except ValueError as error:
                    rows.append({
                        "status": "rejected",
                        "budget_chars": budget,
                        "error": str(error),
                    })
                    continue
                measured = _measure_packet(first)
                measured["deterministic_digest"] = first["digest"] == second["digest"]
                measured["deterministic_context"] = first["context"] == second["context"]
                determinism_pass = determinism_pass and measured["deterministic_digest"] and measured["deterministic_context"]
                rows.append(measured)
            results[profile_name] = rows

        # Positive controls prove that every private canary actually exists in
        # the authoritative fixture; GM context need not include raw SECRET events.
        with engine._db() as db:
            source_private_canaries = {
                SECRET_FACT_CANARY: bool(db.execute(
                    "SELECT 1 FROM we4_facts WHERE campaign_id=? AND object_value_json LIKE ?",
                    (campaign_id, f"%{SECRET_FACT_CANARY}%"),
                ).fetchone()),
                SECRET_EVENT_CANARY: bool(db.execute(
                    "SELECT 1 FROM events WHERE campaign_id=? AND summary=? AND sensitivity='SECRET'",
                    (campaign_id, SECRET_EVENT_CANARY),
                ).fetchone()),
                PRIVATE_NPC_CANARY: bool(db.execute(
                    "SELECT 1 FROM npcs WHERE campaign_id=? AND beliefs_json LIKE ?",
                    (campaign_id, f"%{PRIVATE_NPC_CANARY}%"),
                ).fetchone()),
            }
        player_rows = [
            row for rows in results.values() for row in rows
            if row.get("status") == "compiled"
        ]
        maximum_rows = [
            row for row in player_rows if row["budget_chars"] == max(BUDGETS)
        ]
        return {
            "receipt_version": "WE511-CONTEXT-CAPACITY-1.0",
            "claim_boundary": {
                "measured": [
                    "compiler capacity", "candidate and character coverage",
                    "determinism", "confidentiality canaries", "compile latency",
                ],
                "not_measured": [
                    "LLM prose quality", "subjective story quality", "hosted model recall",
                ],
            },
            "fixture": {
                "source": "procedural controller bootstrap plus dense public local state",
                "campaign_id": campaign_id,
                "character_id": character_id,
                "location_id": location_id,
                "budgets": list(BUDGETS),
                "npcs_added": 40,
                "factions_added": 12,
                "quests_added": 24,
            },
            "profiles": results,
            "qualification": {
                "determinism_pass": determinism_pass,
                "exact_char_accounting_pass": all(row["exact_char_accounting"] for row in player_rows),
                "player_confidentiality_pass": all(row["confidentiality_pass"] for row in player_rows),
                "source_private_canaries_seeded": all(source_private_canaries.values()),
                "all_authorized_candidates_fit_at_60000": all(
                    row["included_count"] == row["authorized_count"] for row in maximum_rows
                ),
            },
            "runtime": {
                "python": sys.version,
                "sqlite": sqlite3.sqlite_version,
                "platform": platform.platform(),
            },
            "git": _git_provenance(),
            "code_sha256": {
                str(path.relative_to(ROOT)).replace("\\", "/"): _sha256(path)
                for path in (
                    ROOT / "world_engine" / "turn_router.py",
                    ROOT / "world_engine" / "action_time.py",
                    Path(__file__).resolve(),
                )
            },
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    encoded = json.dumps(run(), ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
