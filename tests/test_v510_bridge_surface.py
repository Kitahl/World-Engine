"""World Engine 5.4.0 — pywebview bridge export-surface and confidentiality gates.

Why this file exists
--------------------
``CompanionApi`` is handed to pywebview as ``js_api``. pywebview does not export
only the methods declared on that class: ``webview.util.inject_pywebview`` walks
the object with a nested ``get_functions`` helper that **recurses into any public
attribute that is a non-callable object with a ``__module__``**. A public
``self.engine`` therefore publishes every public ``WorldEngine`` method to
JavaScript as ``engine.<name>``.

Testing ``dir(CompanionApi)`` cannot see that, because the leak comes from
instance attributes, not the class. So these tests execute **pywebview's own
walker source**, extracted from the installed package at run time, rather than a
paraphrase of it. If upstream changes the algorithm, extraction fails loudly
instead of silently certifying a stale assumption.
"""

from __future__ import annotations

import ast
import inspect
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import world_engine_companion as companion  # noqa: E402

# The complete set of bridge functions JavaScript may reach. Anything else is a
# finding, not a preference.
ALLOWED_EXPORTS = frozenset(
    {
        "acknowledge_action_reimport",
        "authoring",
        "bootstrap",
        "campaigns",
        "connection_setup",
        "configure_ngrok",
        "open_external",
        "retry_endpoint",
        "save_gpt_entry_url",
        "select_character",
        "set_pbem_policy",
        "snapshot",
    }
)

# Substrings that must never appear as a key anywhere in a bridge result.
FORBIDDEN_RESULT_KEYS = (
    "internal_state",
    "npc_cognition",
    "beliefs",
    "goals",
    "memory",
    "settings_json",
    "bible_json",
    "notes_json",
    "policies",
    "weights",
    "api_key",
    "admin_key",
    "ngrok_token",
    "authtoken",
    "password",
    "secret",
    "db_path",
    "sql",
)


def _pywebview_export_walker():
    """Return pywebview's real ``get_functions``, extracted from the installed lib.

    ``get_functions`` is nested inside ``inject_pywebview``, which spawns a
    thread and needs a live Window, so it cannot simply be imported or called.
    Instead the two nested helpers are lifted out of the upstream source and
    executed verbatim - the algorithm under test is pywebview's, not ours.
    """
    import webview.util as util

    source = textwrap.dedent(inspect.getsource(util.inject_pywebview))
    tree = ast.parse(source)
    func_def = tree.body[0]
    wanted = {"get_args", "get_functions"}
    picked = [n for n in func_def.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
    if {n.name for n in picked} != wanted:
        raise AssertionError(
            "pywebview's export helpers were not found where expected; "
            "the installed pywebview changed and this gate must be re-derived"
        )
    module = ast.Module(body=picked, type_ignores=[])
    ast.fix_missing_locations(module)
    namespace: dict[str, object] = {"inspect": inspect, "logger": util.logger, "exposed_objects": []}
    exec(compile(module, "<pywebview-extract>", "exec"), namespace)  # noqa: S102
    return namespace["get_functions"], namespace


def exported_function_names(js_api: object) -> set[str]:
    """Exactly what pywebview would publish at ``window.pywebview.api``."""
    get_functions, namespace = _pywebview_export_walker()
    namespace["exposed_objects"].clear()
    return set(get_functions(js_api).keys())


def walk_keys(node, path="$"):
    if isinstance(node, dict):
        for key, value in node.items():
            yield path, str(key), value
            yield from walk_keys(value, f"{path}.{key}")
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from walk_keys(value, f"{path}[{index}]")


class BridgeExportSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.api = companion.CompanionApi(Path(self.tmp.name) / "surface.sqlite3", "default")

    def tearDown(self) -> None:
        try:
            self.tmp.cleanup()
        except OSError:
            pass

    def test_walker_extraction_matches_installed_pywebview(self) -> None:
        """The gate is only meaningful if it really ran upstream's algorithm."""
        get_functions, _ = _pywebview_export_walker()
        self.assertTrue(callable(get_functions))

    def test_exported_surface_is_exactly_the_allowlist(self) -> None:
        exported = exported_function_names(self.api)
        self.assertEqual(
            ALLOWED_EXPORTS,
            exported,
            f"pywebview export surface drifted; unexpected={sorted(exported - ALLOWED_EXPORTS)} "
            f"missing={sorted(ALLOWED_EXPORTS - exported)}",
        )

    def test_no_nested_engine_or_projection_namespace_is_reachable(self) -> None:
        exported = exported_function_names(self.api)
        leaked = sorted(n for n in exported if "." in n)
        self.assertEqual([], leaked, f"nested objects exported to JavaScript: {leaked}")

    def test_named_dangerous_methods_are_not_reachable(self) -> None:
        exported = exported_function_names(self.api)
        for banned in (
            "engine.get_internal_state_block",
            "projection.snapshot",
            "engine.snapshot",
            "engine.resolve_turn",
            "engine.rules_dispatch",
            "engine.world_systems_dispatch",
            "engine.advance_world",
            "engine.upsert_character",
            "engine.author_promote",
        ):
            self.assertNotIn(banned, exported)

    def test_engine_and_projection_are_private_attributes(self) -> None:
        public = {n for n in vars(self.api) if not n.startswith("_")}
        self.assertEqual(set(), public, f"public instance attributes leak to pywebview: {sorted(public)}")
        self.assertTrue(hasattr(self.api, "_engine"))
        self.assertTrue(hasattr(self.api, "_projection"))

    def test_a_public_attribute_would_be_caught(self) -> None:
        """Positive control.

        A gate that cannot fail proves nothing, so re-attach the engine publicly
        and confirm the walker reports the leak. Without this, the passing gate
        above could simply mean the walker returned nothing.
        """
        self.api.engine = self.api._engine  # type: ignore[attr-defined]
        try:
            exported = exported_function_names(self.api)
            leaked = [n for n in exported if n.startswith("engine.")]
            self.assertGreater(
                len(leaked), 20, "control failed: a public engine attribute did not leak, so the gate is blind"
            )
            self.assertIn("engine.get_internal_state_block", exported)
        finally:
            del self.api.engine


class BridgeResultConfidentialityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.api = companion.CompanionApi(Path(self.tmp.name) / "conf.sqlite3", "default")
        engine = self.api._engine  # type: ignore[attr-defined]
        engine.ensure_campaign("default", "Confidentiality")
        engine.upsert_location(
            "default", "keep", "Ash Keep", region="Marches", x=3.0, y=4.0,
            description="A keep.", state={"population": 900},
        )
        engine.upsert_character("default", "pc", "Wren", hp=12, max_hp=20, location="keep")
        engine.upsert_npc(
            "default", "spy", "Silent Ivo", location="keep", importance="major",
            beliefs=["CANARY_BELIEF_the steward is bought"],
            goals=["CANARY_GOAL_open the postern"],
            memory=[{"secret": "CANARY_MEMORY_tunnel under the chapel"}],
        )

    def tearDown(self) -> None:
        try:
            self.tmp.cleanup()
        except OSError:
            pass

    def _results(self) -> dict[str, object]:
        endpoint_unavailable = {
            "status": "UNAVAILABLE",
            "provider": "cloudflare_quick",
            "error_code": "ENDPOINT_UNAVAILABLE",
            "retryable": True,
        }
        with (
            mock.patch(
                "world_engine_startup.ensure_launcher_config",
                return_value=("test-only-key", False),
            ),
            mock.patch(
                "world_engine_startup.ensure_endpoint_outcome",
                return_value=endpoint_unavailable,
            ),
        ):
            retry_endpoint = self.api.retry_endpoint()
        return {
            "bootstrap": self.api.bootstrap(),
            "campaigns": self.api.campaigns("list", {"include_archived": True}),
            "snapshot": self.api.snapshot(),
            "select_character": self.api.select_character("pc"),
            "retry_endpoint": retry_endpoint,
        }

    def test_no_forbidden_key_in_any_bridge_result(self) -> None:
        for name, payload in self._results().items():
            for path, key, _value in walk_keys(payload):
                lowered = key.lower()
                for banned in FORBIDDEN_RESULT_KEYS:
                    self.assertNotIn(
                        banned, lowered, f"{name}: forbidden key {key!r} at {path}"
                    )

    def test_private_cognition_canaries_never_serialize(self) -> None:
        canaries = ("CANARY_BELIEF", "CANARY_GOAL", "CANARY_MEMORY")
        for name, payload in self._results().items():
            blob = json.dumps(payload, default=str)
            for canary in canaries:
                self.assertNotIn(canary, blob, f"{name} leaked private NPC cognition ({canary})")

    def test_results_are_json_serializable(self) -> None:
        """pywebview serializes results to JSON; a non-serializable object would
        surface as an error string carrying a traceback."""
        for name, payload in self._results().items():
            try:
                json.dumps(payload)
            except TypeError as exc:  # pragma: no cover - failure path
                self.fail(f"{name} is not JSON-serializable: {exc}")

    def test_pbem_policy_switch_is_finite_persistent_and_immediate(self) -> None:
        data = Path(self.tmp.name)
        with mock.patch("world_engine_companion.persistent_data_dir", return_value=data):
            initial = self.api.bootstrap()["pbem_policy"]
            enabled = self.api.set_pbem_policy(True)
            refreshed = self.api.bootstrap()["pbem_policy"]
            disabled = self.api.set_pbem_policy(False)
            rejected = self.api.set_pbem_policy("yes")  # type: ignore[arg-type]

        self.assertEqual(
            {"enabled": False, "default": False, "restart_required": False}, initial
        )
        self.assertEqual(
            {
                "ok": True,
                "enabled": True,
                "restart_required": False,
                "message": "PBEM compatibility policy enabled.",
            },
            enabled,
        )
        self.assertTrue(refreshed["enabled"])
        self.assertFalse(disabled["enabled"])
        self.assertEqual("INVALID_PBEM_POLICY_SETTING", rejected["code"])

    def test_cross_campaign_state_is_not_reachable(self) -> None:
        engine = self.api._engine  # type: ignore[attr-defined]
        engine.ensure_campaign("other", "Other Realm")
        engine.upsert_location("other", "faraway", "CANARY_OTHER_CAMPAIGN_TOWN", region="Elsewhere", x=1.0, y=1.0)
        for name, payload in self._results().items():
            blob = json.dumps(payload, default=str)
            self.assertNotIn("CANARY_OTHER_CAMPAIGN_TOWN", blob, f"{name} leaked another campaign")

    def test_invalid_campaign_id_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            companion.CompanionApi(Path(self.tmp.name) / "bad.sqlite3", "../escape")

    def test_campaign_bridge_is_finite_and_archive_is_reversible(self) -> None:
        create_request = {
            "display_name": "My New Adventure",
            "request_id": "new:12345678-1234-1234-1234-123456789abc",
        }
        created = self.api.campaigns("create", create_request)
        self.assertTrue(created["ok"])
        slot_id = created["slot"]["slot_id"]
        self.assertFalse(created["slot"]["started"])
        self.assertEqual("NEW_GAME", self.api.snapshot()["mode"])
        replayed = self.api.campaigns("create", create_request)
        self.assertEqual(slot_id, replayed["slot"]["slot_id"])

        listed = self.api.campaigns("list", {"include_archived": False})
        self.assertEqual(slot_id, listed["active_slot_id"])
        self.assertEqual([slot_id], [row["slot_id"] for row in listed["slots"]])

        archived = self.api.campaigns("archive", {"slot_id": slot_id})
        self.assertTrue(archived["ok"])
        self.assertEqual("archived", archived["slot"]["status"])
        self.assertEqual([], self.api.campaigns("list", {})["slots"])

        restored = self.api.campaigns("restore", {"slot_id": slot_id})
        self.assertTrue(restored["ok"])
        self.assertEqual("active", restored["slot"]["status"])
        selected = self.api.campaigns("select", {"slot_id": slot_id})
        self.assertTrue(selected["ok"])
        self.assertEqual(slot_id, selected["slot"]["slot_id"])

        for action, payload in (
            ("delete", {"slot_id": slot_id}),
            ("select", {"slot_id": "../escape"}),
            ("create", {"display_name": "x", "sql": "DROP TABLE campaigns"}),
            ("list", {"include_archived": "yes"}),
        ):
            rejected = self.api.campaigns(action, payload)
            self.assertFalse(rejected["ok"])
            self.assertNotIn("DROP TABLE", json.dumps(rejected))

    def test_projection_follows_selected_save_and_empty_slot_is_not_an_error(self) -> None:
        first = self.api.campaigns("create", {"display_name": "First Life"})["slot"]
        first_campaign = first["campaign_id"]
        engine = self.api._engine  # type: ignore[attr-defined]
        engine.upsert_location(
            first_campaign, "home", "Lantern Home", region="Vale", x=0.0, y=0.0
        )
        engine.upsert_character(
            first_campaign, "hero", "Mara", level=1, hp=9, max_hp=9, location="home"
        )
        engine.bind_save_slot_character(first["slot_id"], "hero")
        ready = self.api.snapshot()
        self.assertEqual("READY", ready["states"]["engine"])
        self.assertEqual("Mara", ready["player"]["name"])

        second = self.api.campaigns("create", {"display_name": "Second Life"})["slot"]
        empty = self.api.snapshot()
        self.assertEqual("NEW_GAME", empty["mode"])
        self.assertEqual("READY", empty["states"]["engine"])
        self.assertIsNone(empty["campaign"])

        self.assertTrue(self.api.campaigns("select", {"slot_id": first["slot_id"]})["ok"])
        resumed = self.api.snapshot()
        self.assertEqual(first_campaign, resumed["campaign_id"])
        self.assertEqual("Mara", resumed["player"]["name"])
        self.assertNotEqual(second["campaign_id"], resumed["campaign_id"])

    def test_authoring_stage_returns_only_allowlisted_counts(self) -> None:
        canary = "AUTHORING_MANIFEST_SECRET"
        staged = {
            "generation": {
                "manifest": {
                    "counts": {"locations": 4, "npcs": 2, "secret_rows": 99},
                    "ids": {"npcs": [canary]},
                    "content_digest": canary,
                    "config": {"private": canary},
                }
            },
            "batch": {"status": "staged", "replayed": False},
        }
        with (
            mock.patch.object(self.api._engine, "get_campaign", return_value={"revision": 0}),
            mock.patch.object(self.api._engine, "stage_generated_world", return_value=staged),
        ):
            result = self.api.authoring(
                "stage",
                "safe-batch",
                {"seed": "s", "namespace": "bootstrap", "mode": "bootstrap", "config": {}},
            )
        self.assertTrue(result["ok"])
        self.assertEqual({"counts"}, set(result["manifest"]))
        self.assertEqual(4, result["manifest"]["counts"]["locations"])
        self.assertEqual(2, result["manifest"]["counts"]["npcs"])
        self.assertNotIn("secret_rows", result["manifest"]["counts"])
        self.assertNotIn(canary, json.dumps(result, sort_keys=True))

    def test_authoring_validation_error_is_generic(self) -> None:
        canary = "C:/private/AUTHOR_CANARY.sqlite3"
        with mock.patch.object(
            self.api._engine,
            "get_campaign",
            side_effect=ValueError(canary),
        ):
            result = self.api.authoring(
                "stage",
                "safe-batch",
                {"seed": "s", "namespace": "bootstrap", "mode": "bootstrap", "config": {}},
            )
        self.assertFalse(result["ok"])
        self.assertEqual("AUTHORING_REJECTED", result["code"])
        self.assertNotIn(canary, json.dumps(result, sort_keys=True))

    def test_endpoint_receipt_canaries_never_reach_snapshot_or_retry_result(self) -> None:
        canaries = (
            "https://endpoint-canary.example.invalid",
            "C:/private/ENDPOINT_CANARY.json",
            "TOKEN_CANARY_123",
        )
        receipt = {
            "status": "READY",
            "provider": "cloudflare_quick",
            "public_url": canaries[0],
            "message": canaries[1] + canaries[2],
            "error_code": "ENDPOINT_FAILED",
            "nested": {"token": canaries[2]},
        }
        with mock.patch("world_engine_companion._endpoint_receipt", return_value=receipt):
            snapshot = self.api.snapshot()
        with (
            mock.patch("world_engine_startup.ensure_launcher_config", return_value=("api-key", False)),
            mock.patch("world_engine_startup.ensure_endpoint_outcome", return_value=receipt),
        ):
            retried = self.api.retry_endpoint()
        for payload in (snapshot, retried):
            encoded = json.dumps(payload, sort_keys=True)
            self.assertNotIn("public_url", encoded)
            self.assertNotIn("message", encoded)
            for canary in canaries:
                self.assertNotIn(canary, encoded)

    def test_unknown_endpoint_status_provider_and_code_fail_closed(self) -> None:
        result = companion._safe_endpoint_result(
            {
                "status": "TOKEN_CANARY_STATUS",
                "provider": "C:/private/PROVIDER_CANARY",
                "error_code": "TOKEN_CANARY_CODE",
            }
        )
        self.assertEqual("UNAVAILABLE", result["status"])
        self.assertIsNone(result["provider"])
        self.assertIsNone(result["error_code"])
        self.assertNotIn("CANARY", json.dumps(result))

    def test_authoring_validate_and_dry_run_strip_engine_diagnostics(self) -> None:
        canary = "C:/private/AUTHORING_CANARY.sqlite3"
        with mock.patch.object(
            self.api._engine,
            "author_validate",
            return_value={
                "valid": False,
                "counts": {"private_rows": 99},
                "errors": [{"path": canary, "message": canary}],
                "metrics": {"token": canary},
            },
        ):
            validated = self.api.authoring("validate", "safe-batch", {})
        with mock.patch.object(
            self.api._engine,
            "author_dry_run",
            return_value={
                "passed": False,
                "errors": [{"path": canary, "message": canary}],
                "metrics": {"token": canary},
                "before": {"path": canary},
            },
        ):
            dry_run = self.api.authoring("dry_run", "safe-batch", {"days": 30})
        self.assertEqual({"ok", "action", "batch_id", "status", "valid"}, set(validated))
        self.assertEqual({"ok", "action", "batch_id", "status", "passed", "days"}, set(dry_run))
        self.assertNotIn(canary, json.dumps({"validated": validated, "dry_run": dry_run}))

    def test_connection_setup_is_finite_copies_setup_material_without_reflection(self) -> None:
        canaries = (
            "https://endpoint-canary.example.invalid",
            "C:/private/CONNECTION_CANARY.json",
            "TOKEN_CANARY_456",
        )
        receipt = {
            "status": "READY",
            "provider": "cloudflare_quick",
            "public_url": canaries[0],
            "message": canaries[1],
            "error_code": "ENDPOINT_FAILED",
            "nested": {"token": canaries[2]},
        }
        schema_path = Path(self.tmp.name) / "openapi_actions_PERMANENT.json"
        schema_path.write_text(
            json.dumps({"openapi": "3.1.0", "servers": [{"url": canaries[0]}], "description": "x" * 20_000}),
            encoding="utf-8",
        )
        copied: list[str] = []
        key_canary = "WORLD_ENGINE_KEY_CANARY_456"

        def clipboard_write(value: str, *, limit: int) -> bool:
            copied.append(value)
            return len(value) <= limit

        with (
            mock.patch.object(self.api, "_current_endpoint_receipt", return_value=receipt),
            mock.patch("world_engine_companion.persistent_data_dir", return_value=Path(self.tmp.name)),
            mock.patch("world_engine_companion._clipboard_write_bounded", side_effect=clipboard_write),
            mock.patch("world_engine_permanent_endpoint.load_launcher_api_key", return_value=key_canary),
        ):
            diagnostic = self.api.connection_setup("diagnose")
            copied_url = self.api.connection_setup("copy_public_url")
            copied_schema = self.api.connection_setup("copy_action_schema")
            copied_key = self.api.connection_setup("copy_world_engine_key")
            copied_instructions = self.api.connection_setup("copy_gpt_instructions")
        self.assertEqual(
            {
                "ok",
                "action",
                "status",
                "provider",
                "error_code",
                "retryable",
                "permanent",
                "stable_hostname",
                "requires_account",
                "action_reimport_required",
                "message",
            },
            set(diagnostic),
        )
        encoded = json.dumps(diagnostic, sort_keys=True)
        for canary in canaries:
            self.assertNotIn(canary, encoded)
        self.assertTrue(copied_url["ok"])
        self.assertTrue(copied_schema["ok"])
        self.assertEqual(canaries[0], copied[0])
        self.assertGreater(len(copied[1]), 12_000)
        self.assertEqual(json.loads(schema_path.read_text(encoding="utf-8")), json.loads(copied[1]))
        self.assertEqual(key_canary, copied[2])
        self.assertEqual(
            (companion.ROOT / companion._GPT_INSTRUCTIONS_FILE).read_text(encoding="utf-8"),
            copied[3],
        )
        for result in (copied_url, copied_schema, copied_key, copied_instructions):
            encoded_result = json.dumps(result, sort_keys=True)
            self.assertNotIn("public_url", result)
            self.assertNotIn("schema", result)
            self.assertNotIn(key_canary, encoded_result)
            self.assertNotIn(str(companion.ROOT), encoded_result)
        rejected = self.api.connection_setup("copy_api_key")
        self.assertEqual("CONNECTION_ACTION_NOT_ALLOWED", rejected["code"])

    def test_world_engine_key_load_failure_is_generic_and_does_not_reflect_exception(self) -> None:
        canary = "C:/private/launcher_config.json KEY_CANARY"
        with mock.patch(
            "world_engine_permanent_endpoint.load_launcher_api_key",
            side_effect=RuntimeError(canary),
        ):
            result = self.api.connection_setup("copy_world_engine_key")
        self.assertFalse(result["ok"])
        self.assertNotIn(canary, json.dumps(result, sort_keys=True))

    def test_gpt_entry_url_persistence_bootstrap_and_open_targets_are_closed(self) -> None:
        data = Path(self.tmp.name)
        entry_url = "https://chatgpt.com/g/g-abc123-world-engine"
        with (
            mock.patch("world_engine_companion.persistent_data_dir", return_value=data),
            mock.patch.object(
                self.api,
                "_current_endpoint_receipt",
                return_value={"action_reimport_required": False},
            ),
            mock.patch("world_engine_companion.webbrowser.open", return_value=True) as opened,
        ):
            saved = self.api.save_gpt_entry_url(entry_url)
            bootstrap = self.api.bootstrap()
            played = self.api.open_external("gpt_play")
            built = self.api.open_external("gpt_builder")

        persisted = json.loads((data / "gpt_setup.json").read_text(encoding="utf-8"))
        self.assertEqual({"version": 2, "gpt_entry_url": entry_url}, persisted)
        self.assertEqual(
            {
                "has_gpt_entry_url": True,
                "gpt_setup_complete": False,
                "action_reimport_required": True,
            },
            {
                key: bootstrap[key]
                for key in (
                    "has_gpt_entry_url",
                    "gpt_setup_complete",
                    "action_reimport_required",
                )
            },
        )
        for result in (saved, bootstrap, played, built):
            encoded = json.dumps(result, sort_keys=True)
            self.assertNotIn(entry_url, encoded)
            self.assertNotIn(str(data), encoded)
        self.assertEqual(
            [
                mock.call(entry_url, new=2),
                mock.call("https://chatgpt.com/gpts/editor", new=2),
            ],
            opened.call_args_list,
        )

    def test_gpt_entry_url_reimport_state_and_invalid_urls_fail_closed(self) -> None:
        data = Path(self.tmp.name)
        invalid_urls = (
            "http://chatgpt.com/g/g-abc",
            "https://evil.example/g/g-abc",
            "https://chatgpt.com.evil.example/g/g-abc",
            "https://user@chatgpt.com/g/g-abc",
            "https://chatgpt.com:443/g/g-abc",
            "https://chatgpt.com/g/g-abc?secret=1",
            "https://chatgpt.com/g/g-abc#fragment",
            "https://chatgpt.com/gpts/editor",
            "https://chatgpt.com/g/g-abc/extra",
            "https://chatgpt.com/g/%2Fescape",
        )
        with (
            mock.patch("world_engine_companion.persistent_data_dir", return_value=data),
            mock.patch.object(
                self.api,
                "_current_endpoint_receipt",
                return_value={"action_reimport_required": True},
            ),
        ):
            saved = self.api.save_gpt_entry_url("https://chatgpt.com/g/g-valid")
            bootstrap = self.api.bootstrap()
            for value in invalid_urls:
                result = self.api.save_gpt_entry_url(value)
                self.assertEqual("INVALID_GPT_ENTRY_URL", result["code"])
                self.assertNotIn(value, json.dumps(result, sort_keys=True))

        self.assertTrue(saved["has_gpt_entry_url"])
        self.assertFalse(saved["gpt_setup_complete"])
        self.assertTrue(saved["action_reimport_required"])
        self.assertTrue(bootstrap["has_gpt_entry_url"])
        self.assertFalse(bootstrap["gpt_setup_complete"])
        self.assertTrue(bootstrap["action_reimport_required"])

        (data / "gpt_setup.json").write_text(
            json.dumps({"version": 1, "gpt_entry_url": "https://evil.example/g/g-canary"}),
            encoding="utf-8",
        )
        with (
            mock.patch("world_engine_companion.persistent_data_dir", return_value=data),
            mock.patch("world_engine_companion.webbrowser.open") as opened,
        ):
            missing = self.api.open_external("gpt_play")
            rejected = self.api.open_external("https://chatgpt.com/g/g-canary")
            rejected_type = self.api.open_external({})  # type: ignore[arg-type]
            rejected_action_type = self.api.connection_setup([])  # type: ignore[arg-type]
            rejected_url_type = self.api.save_gpt_entry_url(None)  # type: ignore[arg-type]
        self.assertEqual("GPT_ENTRY_NOT_CONFIGURED", missing["code"])
        self.assertEqual("TARGET_NOT_ALLOWED", rejected["code"])
        self.assertEqual("TARGET_NOT_ALLOWED", rejected_type["code"])
        self.assertEqual("CONNECTION_ACTION_NOT_ALLOWED", rejected_action_type["code"])
        self.assertEqual("INVALID_GPT_ENTRY_URL", rejected_url_type["code"])
        self.assertNotIn("g-canary", json.dumps(rejected, sort_keys=True))
        opened.assert_not_called()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
