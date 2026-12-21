"""Actor-local weather must not be shadowed by the campaign fallback in public context."""

import importlib

from world_engine import WorldEngine


def test_location_context_omits_campaign_weather_and_keeps_local_authority(tmp_path):
    engine = WorldEngine(tmp_path / "weather-authority.sqlite3")
    engine.ensure_campaign("c", "Weather authority", "1492-01-01T05:00:00+00:00")
    engine.upsert_location("c", "winter_gate", "Winter Gate", region="north")
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, ac=12, location="winter_gate"
    )
    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "winter_gate",
            "climate": "temperate",
            "season": "summer",
            "weather_weights": {"snow": 1.0},
            "state": {"auto_weather": True},
        },
    )
    engine.advance_world("c", 60, "generate location weather")

    context = engine.get_world_context("c", "winter_gate")
    cue = engine.build_image_cue(
        "c", trigger_type="new_location", location_id="winter_gate", force=True
    )
    local_weather = next(
        row["condition"]
        for row in context["environment"]["weather"]
        if row["scope_type"] == "location" and row["scope_id"] == "winter_gate"
    )

    assert engine.get_campaign("c")["weather"] == "clear"
    assert local_weather == "snow"
    assert "weather" not in context["campaign"]
    assert context["campaign"]["weather_authority"] == "environment.weather"
    assert cue["visual_context"]["weather"] == "snow"
    assert "Weather: snow." in cue["prompt"]


def test_locationless_context_labels_campaign_weather_as_world_fallback(tmp_path):
    engine = WorldEngine(tmp_path / "weather-fallback.sqlite3")
    engine.ensure_campaign("c", "Weather fallback", "1492-01-01T08:00:00+00:00")

    context = engine.get_world_context("c")

    assert "weather" not in context["campaign"]
    assert context["campaign"]["world_weather_fallback"] == "clear"
    assert context["campaign"]["weather_authority"] == "campaign.world_weather_fallback"


def test_public_context_only_uses_location_weather_authority_projection(tmp_path):
    engine = WorldEngine(tmp_path / "weather-turn-context.sqlite3")
    engine.ensure_campaign("c", "Weather turn context", "1492-01-01T05:00:00+00:00")
    engine.upsert_location("c", "winter_gate", "Winter Gate", region="north")
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, ac=12, location="winter_gate"
    )
    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "winter_gate",
            "climate": "temperate",
            "season": "summer",
            "weather_weights": {"snow": 1.0},
            "state": {"auto_weather": True},
        },
    )
    engine.advance_world("c", 60, "generate location weather")

    result = engine.resolve_turn(
        "c",
        actor_kind="character",
        actor_id="hero",
        mode="context_only",
        enforce_pbem=True,
    )
    public_campaign = next(
        item["payload"]
        for item in result["context_packet"]["context"]["HOT"]
        if item["kind"] == "campaign"
    )

    assert engine.get_campaign("c")["weather"] == "clear"
    assert "weather" not in public_campaign
    assert public_campaign["weather_authority"] == "environment.weather"


def test_public_resolve_turn_default_budget_uses_location_weather_authority(
    tmp_path, monkeypatch
):
    engine = WorldEngine(tmp_path / "weather-public-turn.sqlite3")
    engine.ensure_campaign("c", "Weather public turn", "1492-01-01T05:00:00+00:00")
    engine.upsert_location("c", "winter_gate", "Winter Gate", region="north")
    engine.upsert_character(
        "c", "hero", "Hero", hp=10, max_hp=10, ac=12, location="winter_gate"
    )
    engine.world_systems_dispatch(
        "set_climate",
        "c",
        {
            "scope_type": "location",
            "scope_id": "winter_gate",
            "climate": "temperate",
            "season": "summer",
            "weather_weights": {"snow": 1.0},
            "state": {"auto_weather": True},
        },
    )
    engine.advance_world("c", 60, "generate location weather")
    monkeypatch.setenv("WORLD_ENGINE_DB", str(tmp_path / "http.sqlite3"))
    monkeypatch.setenv("WORLD_ENGINE_DATA_DIR", str(tmp_path / "data"))
    api = importlib.import_module("app")
    monkeypatch.setattr(api, "engine", engine)

    result = api.resolve_turn(
        api.ResolveTurnRequest(
            campaign_id="c",
            actor_kind="character",
            actor_id="hero",
            mode="context_only",
        )
    )
    public_campaign = next(
        item["payload"]
        for item in result["context_packet"]["context"]["HOT"]
        if item["kind"] == "campaign"
    )

    assert api.ResolveTurnRequest().max_context_chars == 14_000
    assert engine.get_campaign("c")["weather"] == "clear"
    assert "weather" not in public_campaign
    assert public_campaign["weather_authority"] == "environment.weather"
