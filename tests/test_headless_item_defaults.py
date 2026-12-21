"""Headless new-session parity for the current item-management profile."""

from __future__ import annotations

# ruff: noqa: I001 - world_engine must import before pytest/sqlite in this repository.

import json
from pathlib import Path

from world_engine import WorldEngine

import pytest

from scripts import headless_player_v511 as player


def _engine(session: Path) -> WorldEngine:
    return WorldEngine(session / player.DATABASE_NAME)


def _inventory_total(session: Path) -> float:
    with _engine(session)._db() as db:
        row = db.execute(
            "SELECT COALESCE(SUM(qty), 0) FROM inventories WHERE campaign_id='headless'"
        ).fetchone()
    return float(row[0])


def _private_markers(session: Path) -> list[str]:
    return player._private_canaries(_engine(session), "headless")


def test_new_headless_session_has_item_profile_without_minting_or_privacy_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = dict(player.DEFAULT_CONFIG)
    profiled = tmp_path / "profiled"
    created = player.controller_new(profiled, seed="headless-items", config=config)
    replay = player.controller_new(profiled, seed="headless-items", config=config)

    assert created["idempotent_replay"] is False
    assert replay["idempotent_replay"] is True
    assert created["observation"]["player"]["equipment"]["profile_available"] is True
    assert replay["observation"]["player"]["equipment"]["profile_available"] is True
    for marker in _private_markers(profiled):
        assert marker not in json.dumps([created, replay], sort_keys=True)

    # A deterministic pre-profile setup is a control for stock conservation and
    # also models an already-created explicit opt-out session.  The production
    # controller never revisits staging on replay, so restoring the current
    # default must reopen it without retrofit.
    opt_out = tmp_path / "opt-out"
    monkeypatch.setattr(player, "new_game_items", lambda: None)
    legacy = player.controller_new(opt_out, seed="headless-items", config=config)
    monkeypatch.undo()
    reopened = player.controller_new(opt_out, seed="headless-items", config=config)

    assert _inventory_total(profiled) == _inventory_total(opt_out)
    assert legacy["observation"]["player"]["equipment"]["profile_available"] is False
    assert reopened["idempotent_replay"] is True
    assert reopened["observation"]["player"]["equipment"]["profile_available"] is False
