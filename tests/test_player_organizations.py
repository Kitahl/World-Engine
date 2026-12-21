from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from world_engine import WorldEngine
from world_engine.organizations import OrganizationKernel
from world_engine.player_organizations import (
    INVITATION_MINUTES,
    PlayerOrganizationError,
    PlayerOrganizationKernel,
)
from world_engine.politics import PoliticsKernel
from world_engine.save_slots import SaveSlotKernel
from world_engine.world_systems import WorldSystemsKernel


def _world(path: Path) -> tuple[WorldEngine, PlayerOrganizationKernel]:
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Player organizations", "1492-01-01T08:00:00+00:00")
    engine.ensure_campaign("other", "Other", "1492-01-01T08:00:00+00:00")
    engine.upsert_location("c", "town", "Town", region="heartland")
    engine.upsert_location("c", "far", "Far", region="border")
    engine.upsert_location("other", "town", "Other town", region="elsewhere")
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, location="town"
    )
    engine.upsert_character(
        "c", "friend", "Friend", hp=10, max_hp=10, location="town"
    )
    engine.upsert_character(
        "other", "hero", "Other Hero", hp=10, max_hp=10, location="town"
    )
    engine.upsert_npc("c", "willing", "Willing", hp=8, max_hp=8, location="town",
                      stats={"player_organization_willingness": {"version": 1, "status": "willing"}})
    engine.upsert_npc("c", "unwilling", "Unwilling", hp=8, max_hp=8, location="town",
                      stats={"player_organization_willingness": {"version": 1, "status": "unwilling"}})
    engine.upsert_npc("c", "generated", "Generated", hp=8, max_hp=8, location="town",
                      stats={"generated_namespace": "test-generation"})
    engine.upsert_npc("c", "remote", "Remote", hp=8, max_hp=8, location="far",
                      stats={"player_organization_willingness": {"version": 1, "status": "willing"}})
    engine.upsert_npc("other", "foreign", "Foreign", hp=8, max_hp=8, location="town",
                      stats={"player_organization_willingness": {"version": 1, "status": "willing"}})
    SaveSlotKernel(engine).ensure_slot_for_campaign(
        "c", active_character_id="hero", activate=True
    )
    kernel = PlayerOrganizationKernel(engine)
    with engine._write_db() as db:
        kernel.install_schema_db(db)
    return engine, kernel


def _form(kernel: PlayerOrganizationKernel, *, key: str = "form") -> dict:
    return kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={
            "action": "form",
            "name": "Lantern Circle",
            "purpose": "Help neighbours after dark.",
            "_server_execution_key": key,
        },
    )


def _invite(
    kernel: PlayerOrganizationKernel,
    faction_id: str,
    npc_id: str,
    *,
    key: str,
) -> dict:
    return kernel.dispatch(
        "c",
        actor_kind="character",
        actor_id="hero",
        payload={
            "action": "invite",
            "faction_id": faction_id,
            "npc_id": npc_id,
            "_server_execution_key": key,
        },
    )


def test_form_persists_only_canonical_zero_asset_association(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    result = _form(kernel)
    faction_id = result["organization"]["faction_id"]

    with engine._db() as db:
        faction = db.execute(
            "SELECT * FROM factions WHERE campaign_id='c' AND id=?", (faction_id,)
        ).fetchone()
        profile = db.execute(
            "SELECT * FROM organization_profiles WHERE campaign_id='c' AND faction_id=?",
            (faction_id,),
        ).fetchone()
        role = db.execute(
            "SELECT * FROM organization_roles WHERE campaign_id='c' AND faction_id=? AND id='founder'",
            (faction_id,),
        ).fetchone()
        membership = db.execute(
            "SELECT * FROM organization_memberships WHERE campaign_id='c' AND faction_id=? AND actor_kind='character' AND actor_id='hero'",
            (faction_id,),
        ).fetchone()
        balances = db.execute(
            "SELECT COUNT(*) FROM owner_balances WHERE campaign_id='c' AND owner_kind='faction' AND owner_id=?",
            (faction_id,),
        ).fetchone()[0]
        inventory = db.execute(
            "SELECT COUNT(*) FROM inventories WHERE campaign_id='c' AND owner_kind='faction' AND owner_id=?",
            (faction_id,),
        ).fetchone()[0]
    assert faction_id.startswith("player-org:")
    assert faction["reserve_score"] == 0
    assert engine._loads(faction["goals_json"]) == []
    assert engine._loads(faction["state_json"]) == {}
    assert profile["kind"] == "informal_association"
    assert engine._loads(profile["objectives_json"]) == []
    assert set(engine._loads(profile["state_json"])) == {"player_founded_association"}
    assert (role["holder_kind"], role["holder_id"]) == ("character", "hero")
    assert membership["status"] == "active"
    assert balances == inventory == 0


def test_form_receipt_is_idempotent_and_rejects_key_reuse(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    first = _form(kernel, key="same")
    revision = first["revision"]
    assert _form(kernel, key="same") == first
    with engine._db() as db:
        assert db.execute(
            "SELECT revision FROM campaigns WHERE id='c'"
        ).fetchone()[0] == revision
        assert db.execute(
            "SELECT COUNT(*) FROM player_organization_commands WHERE campaign_id='c'"
        ).fetchone()[0] == 1
    with pytest.raises(PlayerOrganizationError, match="IDEMPOTENCY_CONFLICT"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "form", "name": "Different", "purpose": "Different",
                     "_server_execution_key": "same"},
        )


def test_form_accepts_bounded_multiline_purpose_but_rejects_whitespace_only(
    tmp_path: Path,
) -> None:
    _engine, kernel = _world(tmp_path / "world.sqlite3")
    formed = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "form", "name": "Notes Circle",
                 "purpose": "Share field notes.\nMeet after sunset.",
                 "_server_execution_key": "multiline"},
    )
    assert formed["organization"]["purpose"] == (
        "Share field notes.\nMeet after sunset."
    )
    with pytest.raises(PlayerOrganizationError, match="purpose"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "form", "name": "Blank Circle", "purpose": " \n\t ",
                     "_server_execution_key": "blank-purpose"},
        )


def test_authored_willingness_invite_advances_atomically_and_members_are_public(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    formed = _form(kernel)
    faction_id = formed["organization"]["faction_id"]
    before = engine.get_campaign("c")["world_time"]
    assert kernel.quote_duration(
        "c", "hero", {"action": "invite", "faction_id": faction_id, "npc_id": "willing"}
    ) == INVITATION_MINUTES
    accepted = _invite(kernel, faction_id, "willing", key="invite-willing")
    assert accepted["accepted"] is True
    assert accepted["outcome"] == "authored_willing"
    assert accepted["duration_minutes"] == 5
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - datetime.fromisoformat(before) == timedelta(minutes=5)
    members = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "members", "faction_id": faction_id},
    )
    assert [(m["actor_kind"], m["actor_id"]) for m in members["members"]] == [
        ("character", "hero"), ("npc", "willing")
    ]
    assert all(set(member) == {"actor_kind", "actor_id", "name", "leader"} for member in members["members"])


def test_refusal_is_authoritative_and_same_day_cooldown_costs_no_time(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    refused = _invite(kernel, faction_id, "unwilling", key="unwilling-one")
    assert refused["accepted"] is False
    assert refused["outcome"] == "authored_unwilling"
    after_attempt = engine.get_campaign("c")["world_time"]
    assert kernel.quote_duration(
        "c", "hero", {"action": "invite", "faction_id": faction_id, "npc_id": "unwilling"}
    ) == 0
    cooldown = _invite(kernel, faction_id, "unwilling", key="unwilling-two")
    assert cooldown["outcome"] == "invite_cooldown"
    assert cooldown["duration_minutes"] == 0
    assert engine.get_campaign("c")["world_time"] == after_attempt
    with engine._db() as db:
        assert db.execute(
            "SELECT COUNT(*) FROM player_organization_commands WHERE campaign_id='c' AND action='invite' AND faction_id=? AND target_npc_id='unwilling' AND duration_minutes=5",
            (faction_id,),
        ).fetchone()[0] == 1


def test_generated_neutral_npc_can_join_without_admin_rapport_and_hostility_refuses(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    accepted = _invite(kernel, faction_id, "generated", key="generated-neutral")
    assert accepted["accepted"] is True
    assert accepted["outcome"] == "generated_neutral_willing"

    engine.upsert_npc(
        "c", "generated-hostile", "Generated Hostile", hp=8, max_hp=8,
        location="town", stats={"generated_namespace": "test-generation"},
    )
    engine.adjust_relationship("c", "generated-hostile", "hero", trust_delta=-1)
    refused = _invite(kernel, faction_id, "generated-hostile", key="generated-refused")
    assert refused["outcome"] == "generated_relationship_trust_low"
    assert "trust" in refused["reason"].lower()


def test_client_cannot_forge_consent_or_recruit_remote_or_foreign_npc(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    engine.upsert_npc(
        "c", "forged", "Forged", hp=8, max_hp=8, location="town",
        stats={"player_organization_willingness": {"version": 1, "status": True}},
    )
    forged = _invite(kernel, faction_id, "forged", key="forged-consent")
    assert forged["accepted"] is False
    assert forged["outcome"] == "willingness_metadata_invalid"
    with pytest.raises(PlayerOrganizationError, match="not available"):
        _invite(kernel, faction_id, "remote", key="remote")
    with pytest.raises(PlayerOrganizationError, match="not available"):
        _invite(kernel, faction_id, "foreign", key="foreign")


def test_invitation_failure_rolls_back_time_membership_and_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    before = engine.get_campaign("c")["world_time"]

    def fail(*_args, **_kwargs):
        raise RuntimeError("injected membership failure")

    monkeypatch.setattr(kernel.organizations, "_set_membership_db", fail)
    with pytest.raises(RuntimeError, match="injected membership failure"):
        _invite(kernel, faction_id, "willing", key="rollback")
    assert engine.get_campaign("c")["world_time"] == before
    with engine._db() as db:
        assert db.execute(
            "SELECT 1 FROM organization_memberships WHERE campaign_id='c' AND faction_id=? AND actor_kind='npc' AND actor_id='willing'",
            (faction_id,),
        ).fetchone() is None
        assert db.execute(
            "SELECT 1 FROM player_organization_commands WHERE campaign_id='c' AND action='invite' AND target_npc_id='willing'",
        ).fetchone() is None


def test_selected_save_and_combat_are_rechecked_for_mutations(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id='friend' WHERE campaign_id='c'"
        )
    with pytest.raises(PermissionError, match="SELECTED_SAVE"):
        _form(kernel, key="wrong-save")
    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id='hero' WHERE campaign_id='c'"
        )
    engine.start_combat(
        "c", "duel", "town",
        [{"kind": "character", "id": "hero"}, {"kind": "npc", "id": "willing"}],
    )
    with pytest.raises(PlayerOrganizationError, match="active combat"):
        _form(kernel, key="combat")


def test_private_existing_groups_are_not_exposed_and_leave_is_actor_owned(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    formed = _form(kernel)
    faction_id = formed["organization"]["faction_id"]
    engine.upsert_faction("c", "private", "Private")
    org = OrganizationKernel(engine)
    org.save_profile("c", "private", kind="secret", visibility="private")
    org.set_membership("c", "private", "character", "hero", eligible_role_ids=[])
    options = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero", payload={"action": "options"}
    )
    assert [group["faction_id"] for group in options["organizations"]] == [faction_id]

    org.set_membership(
        "c", faction_id, "character", "friend", eligible_role_ids=[], visibility="public"
    )
    with pytest.raises(PlayerOrganizationError, match="leader must use disband"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "leave", "faction_id": faction_id,
                     "_server_execution_key": "leader-leave"},
        )
    with engine._write_db() as db:
        db.execute(
            "UPDATE save_slots SET active_character_id='friend' WHERE campaign_id='c'"
        )
    left = kernel.dispatch(
        "c", actor_kind="character", actor_id="friend",
        payload={"action": "leave", "faction_id": faction_id,
                 "_server_execution_key": "friend-leave"},
    )
    assert left["membership_status"] == "ended"
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM organization_memberships WHERE campaign_id='c' AND faction_id=? AND actor_kind='character' AND actor_id='hero'",
            (faction_id,),
        ).fetchone()[0] == "active"


def _public_act(
    engine: WorldEngine, parameters: dict, key: str, *, mode: str = "execute"
) -> dict:
    return engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode=mode,
        intents=[
            {
                "capability": "player.organizations.interact",
                "parameters": parameters,
            }
        ],
        enforce_pbem=True,
        idempotency_key=key,
    )


def test_public_resolve_turn_forms_and_invites_with_kernel_owned_time(
    tmp_path: Path,
) -> None:
    engine, _kernel = _world(tmp_path / "world.sqlite3")
    formed_turn = _public_act(
        engine,
        {"action": "form", "name": "Public Circle", "purpose": "Mutual aid."},
        "public-form",
    )
    assert formed_turn["status"] == "completed", formed_turn
    formed = formed_turn["steps"][0]["result"]
    faction_id = formed["organization"]["faction_id"]
    before = engine.get_campaign("c")["world_time"]
    invited_turn = _public_act(
        engine,
        {"action": "invite", "faction_id": faction_id, "npc_id": "willing"},
        "public-invite",
    )
    assert invited_turn["status"] == "completed", invited_turn
    step = invited_turn["steps"][0]
    assert step["result"]["accepted"] is True
    assert step["action_time"]["mode"] == "kernel_owned"
    assert step["action_time"]["applied_minutes"] == 5
    assert datetime.fromisoformat(engine.get_campaign("c")["world_time"]) - datetime.fromisoformat(before) == timedelta(minutes=5)
    after = engine.get_campaign("c")
    replay = _public_act(
        engine,
        {"action": "invite", "faction_id": faction_id, "npc_id": "willing"},
        "public-invite",
    )
    assert replay["idempotent_replay"] is True
    assert engine.get_campaign("c") == after


def test_public_organization_options_and_invites_do_not_reveal_hidden_local_npcs(
    tmp_path: Path,
) -> None:
    engine, _kernel = _world(tmp_path / "world.sqlite3")
    formed = _public_act(
        engine,
        {"action": "form", "name": "Public Circle", "purpose": "Mutual aid."},
        "visibility-form",
    )
    assert formed["status"] == "completed", formed
    faction_id = formed["steps"][0]["result"]["organization"]["faction_id"]
    for npc_id, stats in (
        ("hidden", {"hidden": True}),
        ("private", {"visibility": "private"}),
    ):
        engine.upsert_npc(
            "c", npc_id, "ORGANIZATION-HIDDEN-CANARY", hp=8, max_hp=8,
            location="town", stats=stats,
        )

    options = _public_act(engine, {"action": "options"}, "visibility-options")
    assert options["status"] == "completed", options
    assert "ORGANIZATION-HIDDEN-CANARY" not in str(options)
    before = engine.get_campaign("c")
    for npc_id in ("hidden", "private"):
        rejected = _public_act(
            engine,
            {"action": "invite", "faction_id": faction_id, "npc_id": npc_id},
            f"visibility-invite-{npc_id}",
        )
        assert rejected["status"] == "failed", rejected
        assert rejected["steps"][0]["error"]["code"] == "ACTION_REFERENCE_NOT_AVAILABLE"
        assert engine.get_campaign("c")["world_time"] == before["world_time"]
        assert engine.get_campaign("c")["revision"] == before["revision"]
    with engine._db() as db:
        assert db.execute(
            """SELECT COUNT(*) FROM player_organization_commands
               WHERE campaign_id='c' AND action='invite' AND target_npc_id IN ('hidden','private')"""
        ).fetchone()[0] == 0


def test_public_join_leave_form_and_disband_are_actor_bound_and_persist(
    tmp_path: Path,
) -> None:
    """One public lifecycle proves the bounded organization adapter, not admin access."""
    engine, _kernel = _world(tmp_path / "world.sqlite3")
    engine.upsert_faction("c", "open-circle", "Open Circle", region="heartland", leader_id="friend")
    organizations = OrganizationKernel(engine)
    organizations.save_profile(
        "c", "open-circle", kind="informal_association", visibility="public",
        state={"player_founded_association": {
            "version": 1, "founder_kind": "character", "founder_id": "friend",
            "location_id": "town", "name": "Open Circle", "purpose": "Mutual aid.",
        }},
    )
    organizations.save_role("c", "open-circle", "founder", title="Founder", rank=1)
    organizations.set_membership(
        "c", "open-circle", "character", "friend", eligible_role_ids=["founder"],
        visibility="public", state={"founder": True},
    )
    joined = _public_act(engine, {"action": "join", "faction_id": "open-circle"}, "public-join")
    assert joined["status"] == "completed", joined
    assert joined["steps"][0]["result"]["membership_status"] == "active"
    left = _public_act(engine, {"action": "leave", "faction_id": "open-circle"}, "public-leave")
    assert left["status"] == "completed", left
    assert left["steps"][0]["result"]["membership_status"] == "ended"
    formed = _public_act(
        engine, {"action": "form", "name": "Short-lived Circle", "purpose": "Test dissolution."}, "public-form-disband"
    )
    faction_id = formed["steps"][0]["result"]["organization"]["faction_id"]
    dissolved = _public_act(engine, {"action": "disband", "faction_id": faction_id}, "public-disband")
    assert dissolved["status"] == "completed", dissolved
    assert dissolved["steps"][0]["result"]["status"] == "inactive"
    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        joined_membership = db.execute(
            "SELECT status FROM organization_memberships WHERE campaign_id='c' AND faction_id='open-circle' AND actor_id='hero'"
        ).fetchone()
        profile = db.execute(
            "SELECT status FROM organization_profiles WHERE campaign_id='c' AND faction_id=?", (faction_id,)
        ).fetchone()
    assert joined_membership["status"] == "ended"
    assert profile["status"] == "inactive"


def test_public_leader_roles_rules_replay_and_reopen_are_bounded(tmp_path: Path) -> None:
    engine, _kernel = _world(tmp_path / "world.sqlite3")
    formed = _public_act(engine, {"action": "form", "name": "Builders", "purpose": "Repair roads."}, "roles-form")
    faction_id = formed["steps"][0]["result"]["organization"]["faction_id"]
    invited = _public_act(engine, {"action": "invite", "faction_id": faction_id, "npc_id": "willing"}, "roles-invite")
    assert invited["status"] == "completed"
    created = _public_act(engine, {
        "action": "create_role", "faction_id": faction_id, "role_id": "foreman",
        "title": "Foreman", "rank": 2, "succession_enabled": True,
    }, "roles-create")
    assert created["status"] == "completed", created
    assert created["steps"][0]["result"]["role"]["id"] == "foreman"
    assigned = _public_act(engine, {
        "action": "assign_role", "faction_id": faction_id, "role_id": "foreman", "npc_id": "willing",
    }, "roles-assign")
    assert assigned["status"] == "completed", assigned
    rules = _public_act(engine, {
        "action": "set_rules", "faction_id": faction_id, "rules": ["Pay members fairly.", "Keep routes safe."],
    }, "roles-rules")
    assert rules["status"] == "completed", rules
    assert rules["steps"][0]["result"]["rules"] == ["Pay members fairly.", "Keep routes safe."]
    assert _public_act(engine, {
        "action": "set_rules", "faction_id": faction_id, "rules": ["Pay members fairly.", "Keep routes safe."],
    }, "roles-rules")["idempotent_replay"] is True
    with engine._write_db() as db:
        db.execute("UPDATE save_slots SET active_character_id='friend' WHERE campaign_id='c'")
    denied = engine.resolve_turn("c", actor_kind="character", actor_id="friend", enforce_pbem=True,
        pbem_policy_enabled=False, idempotency_key="roles-nonleader", intents=[{
            "capability": "player.organizations.interact", "parameters": {
                "action": "create_role", "faction_id": faction_id, "role_id": "rogue", "title": "Rogue", "rank": 1, "succession_enabled": False,
            }}])
    assert denied["status"] == "failed"
    with engine._write_db() as db:
        db.execute("UPDATE save_slots SET active_character_id='hero' WHERE campaign_id='c'")
    foreign = _public_act(engine, {
        "action": "assign_role", "faction_id": faction_id, "role_id": "foreman", "npc_id": "remote",
    }, "roles-foreign")
    assert foreign["status"] == "failed"
    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        role = db.execute("SELECT holder_id,succession_enabled FROM organization_roles WHERE campaign_id='c' AND faction_id=? AND id='foreman'", (faction_id,)).fetchone()
        profile = db.execute("SELECT state_json FROM organization_profiles WHERE campaign_id='c' AND faction_id=?", (faction_id,)).fetchone()
    assert (role["holder_id"], role["succession_enabled"]) == ("willing", 1)
    assert reopened._loads(profile["state_json"])["player_founded_association"]["rules"] == ["Pay members fairly.", "Keep routes safe."]


def test_public_role_rules_and_step_down_preserve_members_and_authority(tmp_path: Path) -> None:
    engine, _kernel = _world(tmp_path / "handoff.sqlite3")
    formed = _public_act(engine, {"action": "form", "name": "Wardens", "purpose": "Guard the town."}, "handoff-form")
    faction_id = formed["steps"][0]["result"]["organization"]["faction_id"]
    assert _public_act(engine, {"action": "invite", "faction_id": faction_id, "npc_id": "willing"}, "handoff-invite")["status"] == "completed"
    assert _public_act(engine, {"action": "create_role", "faction_id": faction_id, "role_id": "captain", "title": "Captain", "rank": 2, "succession_enabled": True}, "handoff-role")["status"] == "completed"
    assert _public_act(engine, {"action": "assign_role", "faction_id": faction_id, "role_id": "captain", "npc_id": "willing"}, "handoff-assign")["status"] == "completed"
    assert _public_act(engine, {"action": "set_rules", "faction_id": faction_id, "rules": ["Protect civilians."]}, "handoff-rules")["status"] == "completed"
    before = engine.resolve_turn("c", actor_kind="character", actor_id="hero", mode="context_only", enforce_pbem=True, pbem_policy_enabled=False)["pbem"]
    handoff = _public_act(engine, {"action": "step_down", "faction_id": faction_id, "npc_id": "willing"}, "handoff-step")
    assert handoff["status"] == "completed" and handoff["pbem"]["enforced"] is False
    assert handoff["steps"][0]["result"]["leader"] == {"actor_kind": "npc", "actor_id": "willing"}
    assert _public_act(engine, {"action": "step_down", "faction_id": faction_id, "npc_id": "willing"}, "handoff-step")["idempotent_replay"] is True
    old_leader = _public_act(engine, {"action": "set_rules", "faction_id": faction_id, "rules": ["Forged."]}, "handoff-old-leader")
    assert old_leader["status"] == "failed" and before["enforced"] is False
    reopened = WorldEngine(engine.db_path)
    with reopened._db() as db:
        leader = db.execute("SELECT holder_kind,holder_id FROM organization_roles WHERE campaign_id='c' AND faction_id=? AND id='founder'", (faction_id,)).fetchone()
        members = db.execute("SELECT COUNT(*) FROM organization_memberships WHERE campaign_id='c' AND faction_id=? AND status='active'", (faction_id,)).fetchone()[0]
        rules = reopened._loads(db.execute("SELECT state_json FROM organization_profiles WHERE campaign_id='c' AND faction_id=?", (faction_id,)).fetchone()[0])
    assert (leader["holder_kind"], leader["holder_id"], members) == ("npc", "willing", 2)
    assert rules["player_founded_association"]["rules"] == ["Protect civilians."]


def test_public_plan_quotes_invitation_without_mutation_or_time(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    before = engine.get_campaign("c")
    planned = _public_act(
        engine,
        {"action": "invite", "faction_id": faction_id, "npc_id": "willing"},
        "plan-invite",
        mode="plan",
    )
    assert planned["status"] == "planned", planned
    assert planned["action_time"]["entries"][0]["planned_minutes"] == 5
    assert engine.get_campaign("c") == before
    assert OrganizationKernel(engine).list_actor_memberships("c", "npc", "willing") == []


def test_disband_requires_leadership_and_zero_canonical_collateral(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    _invite(kernel, faction_id, "willing", key="disband-member")
    with engine._write_db() as db:
        db.execute(
            "INSERT INTO owner_balances(campaign_id,owner_kind,owner_id,currency_key,amount,updated_at) VALUES('c','faction',?,'gp',2,?)",
            (faction_id, engine._now()),
        )
    with pytest.raises(PlayerOrganizationError, match="balance"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "disband", "faction_id": faction_id,
                     "_server_execution_key": "blocked-disband"},
        )
    with engine._write_db() as db:
        db.execute(
            "UPDATE owner_balances SET amount=0 WHERE campaign_id='c' AND owner_kind='faction' AND owner_id=?",
            (faction_id,),
        )
    result = kernel.dispatch(
        "c", actor_kind="character", actor_id="hero",
        payload={"action": "disband", "faction_id": faction_id,
                 "_server_execution_key": "clean-disband"},
    )
    assert result["status"] == "inactive"
    assert result["memberships_ended"] == 2
    with engine._db() as db:
        assert db.execute(
            "SELECT status FROM organization_profiles WHERE campaign_id='c' AND faction_id=?",
            (faction_id,),
        ).fetchone()[0] == "inactive"
        assert db.execute(
            "SELECT COUNT(*) FROM organization_memberships WHERE campaign_id='c' AND faction_id=? AND status='active'",
            (faction_id,),
        ).fetchone()[0] == 0


def test_disband_refuses_and_preserves_faction_owned_homestead(tmp_path: Path) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    WorldSystemsKernel(engine).save_homestead(
        "c", "circle-home", "faction", faction_id, "town",
        facilities={"meeting_hall": 1}, storage={"blankets": 3},
    )
    with pytest.raises(PlayerOrganizationError, match="homestead"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "disband", "faction_id": faction_id,
                     "_server_execution_key": "homestead-blocked"},
        )
    with engine._db() as db:
        homestead = db.execute(
            "SELECT owner_kind,owner_id,facilities_json,storage_json FROM homesteads WHERE campaign_id='c' AND id='circle-home'"
        ).fetchone()
        profile = db.execute(
            "SELECT status FROM organization_profiles WHERE campaign_id='c' AND faction_id=?",
            (faction_id,),
        ).fetchone()
        receipt = db.execute(
            "SELECT 1 FROM player_organization_commands WHERE campaign_id='c' AND action='disband' AND faction_id=?",
            (faction_id,),
        ).fetchone()
    assert (homestead["owner_kind"], homestead["owner_id"]) == (
        "faction", faction_id
    )
    assert engine._loads(homestead["facilities_json"]) == {"meeting_hall": 1}
    assert engine._loads(homestead["storage_json"]) == {"blankets": 3}
    assert profile["status"] == "active"
    assert receipt is None


def test_disband_refuses_and_preserves_pending_beneficiary_obligation(
    tmp_path: Path,
) -> None:
    engine, kernel = _world(tmp_path / "world.sqlite3")
    faction_id = _form(kernel)["organization"]["faction_id"]
    engine.upsert_faction("c", "debtor", "Debtor")
    with engine._write_db() as db:
        revision = engine._next_revision(db, "c")
        when = datetime.fromisoformat(
            db.execute(
                "SELECT world_time FROM campaigns WHERE id='c'"
            ).fetchone()[0]
        )
        PoliticsKernel(engine).create_treaty_db(
            db,
            "c",
            "circle-treaty",
            treaty_type="aid",
            name="Aid owed to the circle",
            parties=["debtor", faction_id],
            clauses=[],
            obligations=[
                {
                    "id": "circle-receivable",
                    "type": "payment",
                    "debtor_faction_id": "debtor",
                    "beneficiary_faction_id": faction_id,
                    "amount": 3,
                    "resource_kind": "currency",
                    "resource_key": "gp",
                }
            ],
            revision=revision,
            when=when,
        )
    with pytest.raises(PlayerOrganizationError, match="pending_obligation"):
        kernel.dispatch(
            "c", actor_kind="character", actor_id="hero",
            payload={"action": "disband", "faction_id": faction_id,
                     "_server_execution_key": "receivable-blocked"},
        )
    with engine._db() as db:
        obligation = db.execute(
            "SELECT debtor_faction_id,beneficiary_faction_id,amount,status FROM politics_obligations WHERE campaign_id='c' AND id='circle-receivable'"
        ).fetchone()
        status = db.execute(
            "SELECT status FROM organization_profiles WHERE campaign_id='c' AND faction_id=?",
            (faction_id,),
        ).fetchone()[0]
    assert tuple(obligation) == ("debtor", faction_id, 3.0, "pending")
    assert status == "active"
