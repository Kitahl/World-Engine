#!/usr/bin/env python3
"""Exercise the production 5.3.2 stale Action-schema refresh lifecycle."""

from __future__ import annotations

import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import world_engine_permanent_endpoint as endpoint

PUBLIC_URL = "https://world-engine.release-probe.test"
GPT_URL = "https://chatgpt.com/g/g-schema-refresh-probe"


def main() -> int:
    current = json.loads((ROOT / "openapi_actions.json").read_text(encoding="utf-8"))
    stale = json.loads(json.dumps(current))
    stale["info"]["version"] = "5.2.0"
    request = stale["components"]["schemas"]["ResolveTurnRequest"]
    request["properties"]["mode"]["enum"] = [
        "execute", "plan", "context_only", "capabilities"
    ]
    request["properties"].pop("campaign_setup", None)

    with tempfile.TemporaryDirectory(prefix="world-engine-v532-schema-") as temporary:
        base = Path(temporary)
        install = base / "install"
        data = base / "data"
        install.mkdir()
        data.mkdir()
        (install / "openapi_actions.json").write_text(
            json.dumps(current, indent=2) + "\n", encoding="utf-8"
        )
        (data / "openapi_actions_PERMANENT.json").write_text(
            json.dumps(stale), encoding="utf-8"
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

        generated_path = endpoint.write_permanent_schema(install, PUBLIC_URL, data=data)
        generated = json.loads(generated_path.read_text(encoding="utf-8"))
        state_before = json.loads((data / endpoint.ACTION_SCHEMA_STATE).read_text(encoding="utf-8"))
        saved_path = endpoint.save_permanent_config(
            endpoint.CLOUDFLARE_PROVIDER, PUBLIC_URL, "p" * 32, data=data
        )
        config_before = json.loads(saved_path.read_text(encoding="utf-8"))
        endpoint.acknowledge_action_reimport(data=data)
        config_after = endpoint.load_permanent_config(data)
        digest = endpoint.action_schema_sha256(generated)

        legacy_data = base / "legacy-data"
        legacy_data.mkdir()
        (legacy_data / "openapi_actions_PERMANENT.json").write_text(
            json.dumps(stale), encoding="utf-8"
        )
        endpoint.write_permanent_schema(install, PUBLIC_URL, data=legacy_data)
        legacy_state = endpoint.load_json(legacy_data / endpoint.ACTION_SCHEMA_STATE)

        old_url = "https://old-world-engine.release-probe.test"
        url_data = base / "url-data"
        url_data.mkdir()
        prior = json.loads(json.dumps(current))
        prior["servers"] = [{"url": old_url}]
        prior[endpoint.ACTION_SCHEMA_DIGEST_FIELD] = digest
        (url_data / "openapi_actions_PERMANENT.json").write_text(
            json.dumps(prior), encoding="utf-8"
        )
        (url_data / "gpt_setup.json").write_text(
            json.dumps({
                "version": 2,
                "gpt_entry_url": GPT_URL,
                "action_schema_acknowledged_sha256": digest,
                "action_schema_acknowledged_public_url": old_url,
            }),
            encoding="utf-8",
        )
        endpoint.write_permanent_schema(install, PUBLIC_URL, data=url_data)
        url_state = endpoint.load_json(url_data / endpoint.ACTION_SCHEMA_STATE)

        concurrent_data = base / "concurrent-data"
        concurrent_data.mkdir()
        with ThreadPoolExecutor(max_workers=4) as workers:
            futures = [
                workers.submit(
                    endpoint.write_permanent_schema,
                    install,
                    PUBLIC_URL,
                    data=concurrent_data,
                )
                for _ in range(16)
            ]
            concurrent_paths = [future.result(timeout=30) for future in futures]
        concurrent_schema = endpoint.load_json(
            concurrent_data / "openapi_actions_PERMANENT.json"
        )

        checks = {
            "release_identity": generated.get("info", {}).get("version") == "5.3.2",
            "server_current": generated.get("servers") == [{"url": PUBLIC_URL}],
            "bootstrap_contract": endpoint.action_schema_supports_bootstrap(generated),
            "fingerprint_embedded": generated.get(endpoint.ACTION_SCHEMA_DIGEST_FIELD) == digest,
            "persistent_matches": generated == json.loads(
                (data / "openapi_actions_PERMANENT.json").read_text(encoding="utf-8")
            ),
            "stale_detected": state_before.get("schema_changed") is True,
            "reimport_sticky": config_before.get("action_reimport_required") is True,
            "ack_exact_digest": config_after.get("action_schema_acknowledged_sha256") == digest,
            "ack_clears_pending": config_after.get("action_reimport_required") is False,
            "legacy_stale_schema_detected": legacy_state.get("schema_changed") is True
            and legacy_state.get("action_reimport_required") is True,
            "server_url_drift_detected": url_state.get("server_changed") is True
            and url_state.get("action_reimport_required") is True,
            "concurrent_refreshes": len(concurrent_paths) == 16
            and endpoint.action_schema_supports_bootstrap(concurrent_schema),        }
        result = {"release": "5.3.2", "checks": checks, "passed": all(checks.values())}
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())