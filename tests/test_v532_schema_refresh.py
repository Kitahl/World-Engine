"""World Engine 5.3.2 stale Action-schema refresh and bootstrap-contract gates."""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import app as api
import world_engine_companion as companion
import world_engine_permanent_endpoint as endpoint

ROOT = Path(__file__).resolve().parents[1]
CURRENT_SCHEMA = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
PUBLIC_URL = "https://world-engine.example.test"
GPT_URL = "https://chatgpt.com/g/g-world-engine-test"


def _install_root(tmp_path: Path, schema: dict | None = None) -> Path:
    root = tmp_path / "world_engine_v5_3_2"
    root.mkdir()
    (root / "openapi_actions.json").write_text(
        json.dumps(schema or CURRENT_SCHEMA, indent=2) + "\n", encoding="utf-8"
    )
    return root


def _stale_schema() -> dict:
    stale = json.loads(json.dumps(CURRENT_SCHEMA))
    stale["info"]["version"] = "5.2.0"
    request = stale["components"]["schemas"]["ResolveTurnRequest"]
    request["properties"]["mode"]["enum"] = [
        "execute", "plan", "context_only", "capabilities"
    ]
    request["properties"].pop("campaign_setup", None)
    return stale


def _bridge() -> companion.CompanionApi:
    bridge = object.__new__(companion.CompanionApi)
    bridge._endpoint_lock = threading.Lock()
    bridge._gpt_setup_lock = threading.Lock()
    bridge._endpoint_override = None
    bridge._endpoint_receipt_override = {
        "status": "READY",
        "provider": "cloudflare_named",
        "public_url": PUBLIC_URL,
        "permanent": True,
        "stable_hostname": True,
        "requires_account": True,
        "action_reimport_required": False,
    }
    return bridge


def test_source_schema_exposes_exact_bootstrap_shape() -> None:
    request = api.ResolveTurnRequest(
        campaign_id="default",
        save_slot_id="slot:bootstrap_contract",
        mode="bootstrap",
        player_text="",
        intents=[],
        campaign_setup={
            "seed": "stable-seed",
            "namespace": "lowercase",
            "title": "Test Realm",
            "premise": "A new frontier.",
            "tone": "adventurous",
            "magic": "high",
            "player_name": "Ari",
            "player_concept": "A novice ranger",
        },
    )
    api._validate_public_turn_request(request)
    assert request.mode == "bootstrap"
    assert request.actor_kind is None and request.actor_id is None and request.intents == []
    assert request.campaign_setup is not None
    assert request.campaign_setup.enable_autonomous_items is True
    bootstrap = CURRENT_SCHEMA["components"]["schemas"]["CampaignBootstrapRequest"]
    autonomous_items = bootstrap["properties"]["enable_autonomous_items"]
    assert autonomous_items["type"] == "boolean"
    assert autonomous_items["default"] is True
    spatial_mode = bootstrap["properties"]["spatial_mode"]
    assert spatial_mode["type"] == "string"
    assert set(spatial_mode["enum"]) == {"original", "custom", "canonical"}
    setting = bootstrap["properties"]["setting"]
    assert {"$ref": "#/components/schemas/CampaignSettingBrief"} in setting["anyOf"]
    assert {"type": "null"} in setting["anyOf"]
    assert endpoint.action_schema_supports_bootstrap(CURRENT_SCHEMA)
    assert CURRENT_SCHEMA["info"]["version"] == endpoint.VERSION == "5.7.0"
    assert len((ROOT / "CUSTOM_GPT_INSTRUCTIONS_V532.txt").read_bytes()) <= 8_000


def test_stale_520_schema_is_replaced_and_same_url_requires_reimport(tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "openapi_actions_PERMANENT.json").write_text(
        json.dumps(_stale_schema()), encoding="utf-8"
    )
    (data / "gpt_setup.json").write_text(
        json.dumps({"version": 1, "gpt_entry_url": GPT_URL}), encoding="utf-8"
    )
    (data / endpoint.PERMANENT_CONFIG).write_text(
        json.dumps({
            "provider": endpoint.CLOUDFLARE_PROVIDER,
            "public_url": PUBLIC_URL,
            "permanent": True,
            "action_reimport_required": False,
        }),
        encoding="utf-8",
    )

    output = endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)
    generated = json.loads(output.read_text(encoding="utf-8"))
    persistent = json.loads((data / "openapi_actions_PERMANENT.json").read_text(encoding="utf-8"))
    state = json.loads((data / endpoint.ACTION_SCHEMA_STATE).read_text(encoding="utf-8"))

    assert generated == persistent
    assert generated["info"]["version"] == endpoint.VERSION == "5.7.0"
    assert generated["servers"] == [{"url": PUBLIC_URL}]
    assert endpoint.action_schema_supports_bootstrap(generated)
    digest = endpoint.action_schema_sha256(generated)
    assert generated[endpoint.ACTION_SCHEMA_DIGEST_FIELD] == digest
    assert state["schema_changed"] is True
    assert state["action_reimport_required"] is True

    config = json.loads(endpoint.save_permanent_config(
        endpoint.CLOUDFLARE_PROVIDER, PUBLIC_URL, "k" * 32, data=data
    ).read_text(encoding="utf-8"))
    assert config["action_reimport_required"] is True
    assert config["action_schema_sha256"] == digest

    endpoint.acknowledge_action_reimport(data=data)
    acknowledged = endpoint.load_permanent_config(data)
    saved_setup = json.loads((data / "gpt_setup.json").read_text(encoding="utf-8"))
    assert acknowledged["action_reimport_required"] is False
    assert acknowledged["action_schema_acknowledged_sha256"] == digest
    assert saved_setup["version"] == 2
    assert saved_setup["action_schema_acknowledged_sha256"] == digest

    endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)
    assert json.loads((data / endpoint.ACTION_SCHEMA_STATE).read_text(encoding="utf-8"))[
        "action_reimport_required"
    ] is False


def test_quick_and_permanent_configs_preserve_contract_reimport(tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    for provider in (endpoint.CLOUDFLARE_QUICK_PROVIDER, endpoint.CLOUDFLARE_PROVIDER):
        data = tmp_path / provider
        data.mkdir()
        (data / "gpt_setup.json").write_text(
            json.dumps({"version": 1, "gpt_entry_url": GPT_URL}), encoding="utf-8"
        )
        (data / "openapi_actions_PERMANENT.json").write_text(
            json.dumps(_stale_schema()), encoding="utf-8"
        )
        endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)
        if provider == endpoint.CLOUDFLARE_QUICK_PROVIDER:
            path = endpoint.save_quick_tunnel_config(
                PUBLIC_URL, "k" * 32, data=data, pid=42, previous_url=PUBLIC_URL
            )
        else:
            path = endpoint.save_permanent_config(provider, PUBLIC_URL, "k" * 32, data=data)
        assert json.loads(path.read_text(encoding="utf-8"))["action_reimport_required"] is True


def test_companion_copy_regenerates_current_schema_before_clipboard(monkeypatch, tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "openapi_actions_PERMANENT.json").write_text(
        json.dumps(_stale_schema()), encoding="utf-8"
    )
    (data / "gpt_setup.json").write_text(
        json.dumps({"version": 1, "gpt_entry_url": GPT_URL}), encoding="utf-8"
    )
    (data / endpoint.PERMANENT_CONFIG).write_text(
        json.dumps({"provider": endpoint.CLOUDFLARE_PROVIDER, "public_url": PUBLIC_URL}),
        encoding="utf-8",
    )
    copied: list[str] = []
    monkeypatch.setattr(companion, "ROOT", root)
    monkeypatch.setattr(companion, "persistent_data_dir", lambda: data)
    monkeypatch.setattr(
        companion, "_clipboard_write_bounded", lambda value, *, limit: copied.append(value) or True
    )

    result = _bridge().connection_setup("copy_action_schema")
    assert result["ok"] is True
    assert "schema" not in result and "public_url" not in result
    assert len(copied) == 1
    schema = json.loads(copied[0])
    assert schema["info"]["version"] == endpoint.VERSION == "5.7.0"
    assert endpoint.action_schema_supports_bootstrap(schema)
    assert result["action_reimport_required"] is True


def test_companion_copy_fails_closed_when_current_source_is_invalid(monkeypatch, tmp_path: Path) -> None:
    root = _install_root(tmp_path, _stale_schema())
    data = tmp_path / "data"
    data.mkdir()
    copied: list[str] = []
    monkeypatch.setattr(companion, "ROOT", root)
    monkeypatch.setattr(companion, "persistent_data_dir", lambda: data)
    monkeypatch.setattr(
        companion, "_clipboard_write_bounded", lambda value, *, limit: copied.append(value) or True
    )

    result = _bridge().connection_setup("copy_action_schema")
    assert result["ok"] is False
    assert copied == []


def test_capability_discovery_advertises_bootstrap_as_special_mode(monkeypatch) -> None:
    monkeypatch.setattr(api, "_with_receipt", lambda _op, _campaign, fn: fn())
    monkeypatch.setattr(api.engine, "resolve_turn", lambda *_args, **_kwargs: {"capability_plan": []})
    result = api.resolve_turn(api.ResolveTurnRequest(mode="capabilities"))
    bootstrap = result["special_public_modes"]["bootstrap"]
    assert bootstrap == {
        "kind": "resolveTurn_mode",
        "is_capability": False,
        "request_field": "campaign_setup",
        "actor_fields": "omit",
        "intents": "must_be_empty",
        "instruction": (
            "Call resolveTurn directly with mode=bootstrap and top-level campaign_setup; "
            "never send campaign_setup as an intent or capability."
        ),
    }

def test_stale_schema_without_companion_gpt_state_still_requires_reimport(tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "openapi_actions_PERMANENT.json").write_text(
        json.dumps(_stale_schema()), encoding="utf-8"
    )
    endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)
    state = json.loads((data / endpoint.ACTION_SCHEMA_STATE).read_text(encoding="utf-8"))
    assert state["schema_changed"] is True
    assert state["action_reimport_required"] is True


def test_server_url_drift_requires_reimport_even_when_contract_digest_matches(tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    old_url = "https://old-world-engine.example.test"
    current = json.loads(json.dumps(CURRENT_SCHEMA))
    digest = endpoint.action_schema_sha256(current)
    current["servers"] = [{"url": old_url}]
    current[endpoint.ACTION_SCHEMA_DIGEST_FIELD] = digest
    (data / "openapi_actions_PERMANENT.json").write_text(
        json.dumps(current), encoding="utf-8"
    )
    (data / "gpt_setup.json").write_text(
        json.dumps({
            "version": 2,
            "gpt_entry_url": GPT_URL,
            "action_schema_acknowledged_sha256": digest,
            "action_schema_acknowledged_public_url": old_url,
        }),
        encoding="utf-8",
    )
    (data / endpoint.PERMANENT_CONFIG).write_text(
        json.dumps({
            "provider": endpoint.CLOUDFLARE_PROVIDER,
            "public_url": PUBLIC_URL,
            "action_schema_acknowledged_sha256": digest,
            "action_schema_acknowledged_public_url": old_url,
            "action_reimport_required": False,
        }),
        encoding="utf-8",
    )

    endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)
    state = json.loads((data / endpoint.ACTION_SCHEMA_STATE).read_text(encoding="utf-8"))
    assert state["schema_changed"] is False
    assert state["server_changed"] is True
    assert state["previous_public_url"] == old_url
    assert state["public_url"] == PUBLIC_URL
    assert state["action_reimport_required"] is True


def test_schema_validator_rejects_malformed_mode_and_campaign_setup() -> None:
    malformed_mode = json.loads(json.dumps(CURRENT_SCHEMA))
    malformed_mode["components"]["schemas"]["ResolveTurnRequest"]["properties"]["mode"]["enum"] = "bootstrap"
    assert endpoint.action_schema_supports_bootstrap(malformed_mode) is False

    malformed_setup = json.loads(json.dumps(CURRENT_SCHEMA))
    malformed_setup["components"]["schemas"]["ResolveTurnRequest"]["properties"]["campaign_setup"] = {"type": "string"}
    assert endpoint.action_schema_supports_bootstrap(malformed_setup) is False

    unresolved_setup = json.loads(json.dumps(CURRENT_SCHEMA))
    del unresolved_setup["components"]["schemas"]["CampaignBootstrapRequest"]
    assert endpoint.action_schema_supports_bootstrap(unresolved_setup) is False


def test_schema_validator_rejects_missing_current_bootstrap_controls() -> None:
    for field in ("spatial_mode", "setting", "enable_autonomous_items"):
        stale = json.loads(json.dumps(CURRENT_SCHEMA))
        stale["components"]["schemas"]["CampaignBootstrapRequest"]["properties"].pop(field)
        assert endpoint.action_schema_supports_bootstrap(stale) is False

    stale_spatial_mode = json.loads(json.dumps(CURRENT_SCHEMA))
    stale_spatial_mode["components"]["schemas"]["CampaignBootstrapRequest"]["properties"]["spatial_mode"]["enum"].remove("custom")
    assert endpoint.action_schema_supports_bootstrap(stale_spatial_mode) is False


def test_concurrent_schema_refreshes_use_unique_atomic_files_and_lock(tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    with ThreadPoolExecutor(max_workers=8) as workers:
        futures = [workers.submit(endpoint.write_permanent_schema, root, PUBLIC_URL, data=data) for _ in range(40)]
        paths = [future.result(timeout=30) for future in futures]
    assert len(paths) == 40
    for path in (root / "openapi_actions_PERMANENT.json", data / "openapi_actions_PERMANENT.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        assert endpoint.action_schema_supports_bootstrap(schema)
        assert schema["servers"] == [{"url": PUBLIC_URL}]
    assert list(data.glob(".*.tmp")) == []
    assert not (data / endpoint.ACTION_SCHEMA_LOCK).exists()


def test_refresh_and_acknowledgement_are_serialized(tmp_path: Path) -> None:
    root = _install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "gpt_setup.json").write_text(
        json.dumps({"version": 1, "gpt_entry_url": GPT_URL}), encoding="utf-8"
    )
    endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)
    endpoint.save_permanent_config(endpoint.CLOUDFLARE_PROVIDER, PUBLIC_URL, "k" * 32, data=data)
    endpoint.acknowledge_action_reimport(data=data)

    def refresh() -> None:
        endpoint.write_permanent_schema(root, PUBLIC_URL, data=data)

    def acknowledge() -> None:
        endpoint.acknowledge_action_reimport(data=data)

    with ThreadPoolExecutor(max_workers=6) as workers:
        futures = [workers.submit(refresh if index % 2 else acknowledge) for index in range(30)]
        for future in futures:
            future.result(timeout=30)

    state = json.loads((data / endpoint.ACTION_SCHEMA_STATE).read_text(encoding="utf-8"))
    config = endpoint.load_permanent_config(data)
    digest = endpoint.action_schema_sha256(CURRENT_SCHEMA)
    assert state["action_schema_sha256"] == digest
    assert state["action_reimport_required"] is False
    assert config["action_schema_acknowledged_sha256"] == digest
    assert config["action_schema_acknowledged_public_url"] == PUBLIC_URL
    assert not (data / endpoint.ACTION_SCHEMA_LOCK).exists()


def test_checked_in_openapi_matches_runtime_schema() -> None:
    runtime = json.loads(json.dumps(api.app.openapi()))
    checked_in = json.loads(json.dumps(CURRENT_SCHEMA))
    checked_in.pop("servers", None)
    assert runtime == checked_in
