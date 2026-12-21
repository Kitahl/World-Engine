from __future__ import annotations

import json

from scripts import headless_player_v511 as player


def test_new_civilization_headless_map_is_bounded_and_remains_playable(tmp_path):
    result = player.controller_new(tmp_path / "player", seed="postpublish-fault",
                                   config=player.DEFAULT_CONFIG, campaign_id="headless",
                                   campaign_name="Headless World")
    assert result["ok"] is True
    assert len(player._canonical(result)) <= player.OUTPUT_CHAR_LIMIT
    observation = result["observation"]
    spatial = observation["world_map"]["spatial"]
    assert spatial["available"] is True
    assert spatial["artwork_omitted"] is True
    assert "regional_svg" not in spatial and "local_svg" not in spatial
    assert "svg_text" not in spatial["regional"]
    assert "svg_text" not in spatial.get("selected_local", {})
    assert spatial["locations"] and spatial["regional"]["miles_per_unit"] > 0
    assert observation["projection_sha256"] == player._fingerprint({
        key: value for key, value in observation.items() if key != "projection_sha256"
    })
    replay = player.controller_new(tmp_path / "player", seed="postpublish-fault",
                                   config=player.DEFAULT_CONFIG, campaign_id="headless",
                                   campaign_name="Headless World")
    assert replay["idempotent_replay"] is True
    assert replay["session"] == result["session"]


def test_output_overflow_is_a_failed_cli_status(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(player, "player_observe", lambda *_: {"ok": True, "payload": "x" * player.OUTPUT_CHAR_LIMIT})
    assert player.main(["observe", "--session-dir", str(tmp_path)]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False
    assert result["error"]["code"] == "PLAYER_OUTPUT_LIMIT_EXCEEDED"
