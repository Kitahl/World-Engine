"""Qualify a real v5.6 original-world save against the current v5.7 schema.

This probe intentionally never opens a user save.  It verifies the supplied
archive digest, extracts it into a fresh temporary directory with zip-slip and
symlink checks, builds a small original WESPACE world in an isolated old-code
subprocess, then reopens that database with this checkout.  The sole durable
output is a no-overwrite bounded JSON review record.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
ARCHIVE = ROOT.parent.parent / "deliverables" / "v560_qualification_03" / "world_engine_v5_6_0_EMERGENT_LIFE_WINDOWS_FULL.zip"
ARCHIVE_SHA256 = "3f76ba969e7d6f3205bb16033ccce64033bd79dda788772e540a582e3032f70b"
ARCHIVE_ROOT = "world_engine_v5_6_0_EMERGENT_LIFE_WINDOWS_FULL"
DEFAULT_OUTPUT = ROOT / "reviews" / "v570_old_save_02.json"
MAX_MEMBERS = 2_000
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
CONFIG = {
    "location_count": 3,
    "faction_count": 2,
    "npcs_per_faction": 2,
    "resource_count": 6,
    "quest_count": 1,
}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_extract(archive: Path, destination: Path) -> Path:
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if not 1 <= len(members) <= MAX_MEMBERS:
            raise RuntimeError("archive member count is outside qualification bounds")
        total = 0
        for info in members:
            raw = info.filename.replace("\\", "/")
            parts = Path(raw).parts
            if not raw or raw.startswith("/") or ".." in parts or parts[0] != ARCHIVE_ROOT:
                raise RuntimeError("archive has an unsafe or unexpected member path")
            mode = info.external_attr >> 16
            if stat.S_IFMT(mode) == stat.S_IFLNK:
                raise RuntimeError("archive symlink members are not permitted")
            if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES:
                raise RuntimeError("archive member is outside qualification size bounds")
            total += info.file_size
            if total > MAX_UNCOMPRESSED_BYTES:
                raise RuntimeError("archive total is outside qualification size bounds")
        root = destination / ARCHIVE_ROOT
        for info in members:
            target = (destination / Path(info.filename.replace("\\", "/"))).resolve()
            if os.path.commonpath((str(destination.resolve()), str(target))) != str(destination.resolve()):
                raise RuntimeError("archive member escapes extraction directory")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, target.open("xb") as sink:
                shutil.copyfileobj(source, sink, length=1024 * 1024)
    if not (root / "world_engine" / "__init__.py").is_file():
        raise RuntimeError("archive does not contain an importable old world_engine")
    return root


OLD_BUILD = r'''
import json
import sys
from pathlib import Path

old_root = Path(sys.argv[1]).resolve()
db_path = Path(sys.argv[2]).resolve()
snapshot_path = Path(sys.argv[3]).resolve()
sys.path.insert(0, str(old_root))
import world_engine
assert Path(world_engine.__file__).resolve().is_relative_to(old_root)
from world_engine import WorldEngine
from world_engine.economy import EconomyKernel
from world_engine.organizations import OrganizationKernel

engine = WorldEngine(db_path)
campaign_id = "legacy"
engine.ensure_campaign(campaign_id, "v5.6 migration qualification", "1492-01-01T08:00:00+00:00")
staged = engine.stage_generated_world(
    campaign_id, "legacy_original", "v570-old-save", {
        "location_count": 3, "faction_count": 2, "npcs_per_faction": 2,
        "resource_count": 6, "quest_count": 1,
    }, namespace="legacy", spatial_spec={"mode": "original"},
)
assert engine.author_validate(campaign_id, "legacy_original")["valid"]
assert engine.author_dry_run(campaign_id, "legacy_original", days=1)["passed"]
assert engine.author_promote(campaign_id, "legacy_original")["status"] == "promoted"
payload = staged["generation"]["payload"]
location_id = payload["locations"][0]["id"]
faction_id = payload["factions"][0]["id"]
character_id = "legacy_hero"
engine.upsert_character(campaign_id, character_id, "Legacy Hero", hp=17, max_hp=17, location=location_id)
organization = OrganizationKernel(engine).save_profile(
    campaign_id, faction_id, kind="guild", objectives=["preserve old save"],
    visibility="private", state={"qualification_marker": "v570-old-save"},
)
with engine._write_db() as db:
    EconomyKernel(engine)._set_balance_db(db, campaign_id, "character", character_id, "gp", 17)
save_slot = engine.ensure_save_slot_for_campaign(
    campaign_id,
    display_name="Legacy Original",
    active_character_id=character_id,
    activate=True,
)

with engine._db() as db:
    balance = db.execute("SELECT amount FROM owner_balances WHERE campaign_id=? AND owner_kind='character' AND owner_id=? AND currency_key='gp'", (campaign_id, character_id)).fetchone()
    cohorts = [dict(row) for row in db.execute("SELECT id,location_id,age_band,count FROM population_cohorts WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()]
    snapshots = {
        "schema_version": int(db.execute("PRAGMA user_version").fetchone()[0]),
        "campaign": engine.get_campaign(campaign_id),
        "character": engine.get_character(campaign_id, character_id),
        "organization": organization,
        "save_slot": save_slot,
        "assets": {"character_gp": float(balance["amount"])},
        "cohorts": cohorts,
        "generated_ids": {
            "locations": [row["id"] for row in db.execute("SELECT id FROM locations WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()],
            "factions": [row["id"] for row in db.execute("SELECT id FROM factions WHERE campaign_id=? ORDER BY id", (campaign_id,)).fetchall()],
        },
    }
assert snapshots["schema_version"] == 27
assert snapshots["cohorts"] and snapshots["assets"]["character_gp"] == 17.0
assert snapshots["save_slot"]["selected"] is True
assert snapshots["save_slot"]["active_character"]["id"] == character_id
snapshot_path.write_text(json.dumps(snapshots, sort_keys=True, separators=(",", ":")), encoding="utf-8")
print(json.dumps({"old_module": str(Path(world_engine.__file__).resolve()), "schema_version": snapshots["schema_version"]}, sort_keys=True))
'''


def _current_snapshot(db_path: Path) -> dict[str, Any]:
    from world_engine import WorldEngine
    from world_engine.organizations import OrganizationKernel

    engine = WorldEngine(db_path)  # constructor performs the additive 27 -> 28 migration
    resumed = engine.resume_save_slot(touch=False)
    with engine._db() as db:
        schema_version = int(db.execute("PRAGMA user_version").fetchone()[0])
        campaign = engine.get_campaign("legacy")
        character = engine.get_character("legacy", "legacy_hero")
        organization = OrganizationKernel(engine).get_profile("legacy", "legacy__faction_01")
        balance = db.execute(
            "SELECT amount FROM owner_balances WHERE campaign_id='legacy' AND owner_kind='character' AND owner_id='legacy_hero' AND currency_key='gp'"
        ).fetchone()
        cohorts = [dict(row) for row in db.execute(
            "SELECT id,location_id,age_band,count FROM population_cohorts WHERE campaign_id='legacy' ORDER BY id"
        ).fetchall()]
        generated_ids = {
            "locations": [row["id"] for row in db.execute("SELECT id FROM locations WHERE campaign_id='legacy' ORDER BY id").fetchall()],
            "factions": [row["id"] for row in db.execute("SELECT id FROM factions WHERE campaign_id='legacy' ORDER BY id").fetchall()],
        }
        policy_counts = {
            table: int(db.execute(f"SELECT COUNT(*) FROM {table} WHERE campaign_id='legacy'").fetchone()[0])
            for table in ("civilization_scopes", "civilization_decisions")
        }
        integrity = str(db.execute("PRAGMA integrity_check").fetchone()[0])
        foreign_keys = len(db.execute("PRAGMA foreign_key_check").fetchall())
    return {
        "schema_version": schema_version,
        "campaign": campaign,
        "character": character,
        "organization": organization,
        "resume": resumed,
        "assets": {"character_gp": float(balance["amount"]) if balance else None},
        "cohorts": cohorts,
        "generated_ids": generated_ids,
        "policy_counts": policy_counts,
        "integrity": integrity,
        "foreign_key_violations": foreign_keys,
    }


def _checks(old: dict[str, Any], current: dict[str, Any]) -> dict[str, bool]:
    organization_fields = ("campaign_id", "faction_id", "kind", "objectives", "visibility", "state")
    old_slot = old["save_slot"]
    resumed = current["resume"]
    return {
        "migrated_27_to_28": old["schema_version"] == 27 and current["schema_version"] == 28,
        "identity_preserved": old["character"] == current["character"],
        "clock_preserved": old["campaign"]["world_time"] == current["campaign"]["world_time"],
        "assets_preserved": old["assets"] == current["assets"],
        "cohorts_preserved": old["cohorts"] == current["cohorts"],
        "organization_preserved": all(
            old["organization"].get(field) == current["organization"].get(field)
            for field in organization_fields
        ),
        "v560_slot_created_selected": (
            old_slot.get("selected") is True
            and old_slot.get("active_character", {}).get("id") == "legacy_hero"
        ),
        "resume_selected_legacy_slot": (
            resumed.get("slot_id") == old_slot.get("slot_id")
            and resumed.get("campaign_id") == "legacy"
            and resumed.get("selected") is True
        ),
        "resume_character_preserved": (
            resumed.get("active_character") == old_slot.get("active_character")
            and resumed.get("ready_to_play") is True
        ),
        "resume_touch_suppressed": all(
            resumed.get(field) == old_slot.get(field)
            for field in ("created_at", "updated_at", "last_played_at")
        ),
        "no_regeneration": old["generated_ids"] == current["generated_ids"],
        "no_automatic_policies": current["policy_counts"] == {"civilization_scopes": 0, "civilization_decisions": 0},
        "integrity_ok": current["integrity"].lower() == "ok",
        "foreign_keys_ok": current["foreign_key_violations"] == 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    archive = args.archive.resolve()
    output = args.output.resolve()
    if output.exists():
        raise SystemExit(f"refusing to overwrite qualification record: {output}")
    if not archive.is_file():
        raise SystemExit(f"required v5.6 archive is absent: {archive}")
    actual_hash = _sha256(archive)
    if actual_hash != ARCHIVE_SHA256:
        raise SystemExit("v5.6 archive SHA-256 does not match the qualified input")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="we-v570-old-save-") as temporary:
        workspace = Path(temporary)
        old_root = _safe_extract(archive, workspace / "archive")
        database = workspace / "old-v560.sqlite3"
        old_snapshot_path = workspace / "old-snapshot.json"
        completed = subprocess.run(
            [sys.executable, "-I", "-c", OLD_BUILD, str(old_root), str(database), str(old_snapshot_path)],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"old subprocess failed ({completed.returncode}): {completed.stderr[-2000:]}")
        old = json.loads(old_snapshot_path.read_text(encoding="utf-8"))
        current = _current_snapshot(database)
    checks = _checks(old, current)
    result = {
        "qualification": "v570_old_save_02",
        "archive": {"path": str(archive), "sha256": actual_hash},
        "old_subprocess_stdout": completed.stdout.strip()[-1000:],
        "checks": checks,
        "old": {
            "schema_version": old["schema_version"],
            "cohort_count": len(old["cohorts"]),
            "save_slot_id": old["save_slot"]["slot_id"],
            "active_character_id": old["save_slot"]["active_character"]["id"],
        },
        "current": {
            "schema_version": current["schema_version"],
            "cohort_count": len(current["cohorts"]),
            "resumed_slot_id": current["resume"]["slot_id"],
            "active_character_id": current["resume"]["active_character"]["id"],
            "ready_to_play": current["resume"]["ready_to_play"],
            "policy_counts": current["policy_counts"],
            "integrity": current["integrity"],
            "foreign_key_violations": current["foreign_key_violations"],
        },
        "passed": all(checks.values()),
    }
    if not result["passed"]:
        raise RuntimeError("old-save qualification checks failed: " + ", ".join(key for key, value in checks.items() if not value))
    output.write_text(_canonical(result) + "\n", encoding="utf-8")
    print(_canonical(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
