"""Standalone Windows desktop companion for World Engine 5.7.0.

The UI is a bundled local application hosted on an ephemeral 127.0.0.1 port
inside a pywebview/EdgeChromium window. The JavaScript bridge is closed: it
offers a safe snapshot, explicit authoring stages, one-time ngrok setup, and a
small external-link allowlist. It never exposes SQL, files, API keys, or a
generic engine dispatcher.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import webbrowser
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from world_engine import WorldEngine
from world_engine.desktop import DESKTOP_PROJECTION_VERSION, DesktopProjectionKernel
from world_engine_connection_guard import (
    atomic_json,
    load_json,
    pbem_policy_enabled,
    persistent_data_dir,
    save_pbem_policy_preference,
)

ROOT = Path(__file__).resolve().parent
ASSET_ROOT = ROOT / "companion_ui"
DEFAULT_DB = persistent_data_dir() / "world_engine.sqlite3"
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_AUTHOR_ACTIONS = frozenset({"stage", "validate", "dry_run", "promote"})
_CAMPAIGN_ACTIONS = frozenset({"list", "create", "select", "archive", "restore"})
_CONNECTION_SETUP_ACTIONS = frozenset(
    {
        "copy_public_url",
        "copy_action_schema",
        "copy_world_engine_key",
        "copy_gpt_instructions",
        "diagnose",
    }
)
_EXTERNAL_TARGETS = frozenset({"ngrok_dashboard", "gpt_builder", "gpt_play"})
_GPT_BUILDER_URL = "https://chatgpt.com/gpts/editor"
_GPT_SETUP_FILE = "gpt_setup.json"
_GPT_INSTRUCTIONS_FILE = "CUSTOM_GPT_INSTRUCTIONS_V570.txt"
_GPT_ENTRY_PATH_RE = re.compile(r"^/g/[A-Za-z0-9][A-Za-z0-9_-]{0,255}/?$")
_CONNECTION_STATUSES = frozenset(
    {"READY", "AUTH_REQUIRED", "INSTALL_REQUIRED", "RECOVERY_REQUIRED", "UNAVAILABLE", "FAILED", "NOT_CONFIGURED"}
)
_CONNECTION_PROVIDERS = frozenset(
    {"ngrok_user", "cloudflare_quick", "cloudflare_named", "tailscale_funnel"}
)
_CONNECTION_ERROR_CODES = frozenset(
    {
        "ENDPOINT_FAILED",
        "ENDPOINT_RECOVERY_REQUIRED",
        "ENDPOINT_UNAVAILABLE",
        "ENDPOINT_VERIFICATION_FAILED",
        "NGROK_AUTH_CONFIGURATION_FAILED",
        "NGROK_AUTH_INVALID",
        "NGROK_AUTH_REQUIRED",
        "NGROK_AUTH_TIMEOUT",
        "NGROK_CONFIG_ROLLBACK_FAILED",
        "NGROK_INSTALL_REQUIRED",
        "NGROK_SWITCH_FAILED",
    }
)
_AUTHORING_STATUSES = frozenset(
    {"staged", "validated", "rejected", "dry_run_passed", "dry_run_failed", "promoted"}
)
_PUBLIC_GENERATION_COUNT_KEYS = (
    "locations",
    "location_links",
    "factions",
    "npcs",
    "characters",
    "items",
    "resource_nodes",
    "quests",
)
_SPEC_KEYS = frozenset({"seed", "namespace", "mode", "config", "days"})
_ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/ambient_audio.js": ("ambient_audio.js", "text/javascript; charset=utf-8"),
}
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; connect-src 'none'; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def _bounded_json(path: Path, limit: int = 1_000_000) -> dict[str, Any]:
    try:
        if not path.is_file() or path.stat().st_size > limit:
            return {}
        value = load_json(path)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _safe_endpoint_result(value: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return only finite, non-secret endpoint state to JavaScript.

    Endpoint receipts deliberately retain URLs, schema paths, diagnostics, and
    provider messages for trusted local startup code. The webview has no need
    for any of those values: it receives only this small state-machine shape.
    """
    endpoint = value if isinstance(value, Mapping) else {}
    requested_status = str(endpoint.get("status") or "NOT_CONFIGURED")
    status = requested_status if requested_status in _CONNECTION_STATUSES else "UNAVAILABLE"
    requested_provider = str(endpoint.get("provider") or "")
    provider = requested_provider if requested_provider in _CONNECTION_PROVIDERS else None
    requested_code = str(endpoint.get("error_code") or "")
    error_code = requested_code if requested_code in _CONNECTION_ERROR_CODES else None
    return {
        "status": status,
        "provider": provider,
        "error_code": error_code,
        "retryable": bool(endpoint.get("retryable", status != "READY")),
        "permanent": bool(endpoint.get("permanent", False)),
        "stable_hostname": bool(endpoint.get("stable_hostname", False)),
        "requires_account": bool(endpoint.get("requires_account", False)),
        "action_reimport_required": bool(endpoint.get("action_reimport_required", False)),
    }


def _safe_fingerprint(value: Any) -> str | None:
    candidate = str(value or "").strip().casefold()
    return candidate if re.fullmatch(r"[0-9a-f]{12}", candidate) else None


def _endpoint_receipt() -> dict[str, Any]:
    """Read the private endpoint receipt for trusted local bridge actions."""
    data = persistent_data_dir()
    startup = _bounded_json(data / "last_startup_result.json")
    supervisor = _bounded_json(data / "supervisor_status.json")
    endpoint = supervisor.get("endpoint") if isinstance(supervisor.get("endpoint"), dict) else None
    if endpoint is None:
        endpoint = startup.get("endpoint") if isinstance(startup.get("endpoint"), dict) else {}
    else:
        endpoint = dict(endpoint)
    if not isinstance(endpoint, dict):
        endpoint = {}

    # Startup/supervisor receipts are historical observations and can retain a
    # now-acknowledged re-import warning.  The bounded current endpoint receipt
    # is authoritative for only the public connection fields below.  Overlaying
    # this strict allowlist keeps acknowledgement sticky across restarts without
    # allowing credentials or helper-process metadata into the bridge.
    current = _bounded_json(data / "permanent_endpoint.json")
    for key in (
        "provider",
        "public_url",
        "permanent",
        "stable_hostname",
        "requires_account",
        "action_reimport_required",
    ):
        if key in current:
            endpoint[key] = current[key]
    schema_state = _bounded_json(data / "action_schema_state.json")
    endpoint["action_reimport_required"] = bool(
        endpoint.get("action_reimport_required")
        or schema_state.get("action_reimport_required")
    )
    return endpoint


def _endpoint_state() -> dict[str, Any]:
    return _safe_endpoint_result(_endpoint_receipt())


def _safe_authoring_status(value: Any, fallback: str) -> str:
    status = str(value or fallback)
    return status if status in _AUTHORING_STATUSES else fallback


def _safe_counts(value: Any) -> dict[str, int]:
    raw_counts = value if isinstance(value, Mapping) else {}
    return {
        key: max(0, int(raw_counts.get(key, 0)))
        for key in _PUBLIC_GENERATION_COUNT_KEYS
        if isinstance(raw_counts.get(key, 0), int)
        and not isinstance(raw_counts.get(key, 0), bool)
    }


def _trusted_public_url(value: Any) -> str | None:
    """Accept only a bounded HTTPS endpoint for an explicit clipboard action."""
    candidate = str(value or "").strip()
    if not candidate or len(candidate) > 2_048:
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return None
    return candidate


def _trusted_gpt_entry_url(value: Any) -> str | None:
    """Accept one canonical ChatGPT Custom GPT play URL."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or len(candidate) > 2_048:
        return None
    try:
        parsed = urlsplit(candidate)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "chatgpt.com"
        or parsed.netloc.casefold() != "chatgpt.com"
        or port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not _GPT_ENTRY_PATH_RE.fullmatch(parsed.path)
    ):
        return None
    return candidate


def _load_gpt_setup() -> dict[str, Any]:
    return _bounded_json(persistent_data_dir() / _GPT_SETUP_FILE, limit=16_384)


def _load_gpt_entry_url() -> str | None:
    return _trusted_gpt_entry_url(_load_gpt_setup().get("gpt_entry_url"))


def _write_gpt_entry_url(value: str) -> None:
    trusted = _trusted_gpt_entry_url(value)
    if trusted is None:
        raise ValueError("invalid GPT entry URL")
    setup = _load_gpt_setup()
    setup.update({"version": 2, "gpt_entry_url": trusted})
    atomic_json(persistent_data_dir() / _GPT_SETUP_FILE, setup)


def _bounded_text(path: Path, limit: int = 1_000_000) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > limit:
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _clipboard_write_bounded(value: str, *, limit: int) -> bool:
    """Copy one explicitly selected setup artifact without reflecting it."""
    if not isinstance(value, str) or len(value) > limit:
        return False
    try:
        from world_engine_startup import clipboard_write

        return bool(clipboard_write(value))
    except Exception:
        return False


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "code": code, "message": message[:500]}


class CompanionApi:
    """Exact local operator bridge exposed to the bundled webview."""

    def __init__(
        self,
        db_path: Path,
        campaign_id: str = "default",
        character_id: str | None = None,
    ) -> None:
        if not _ID_RE.fullmatch(campaign_id):
            raise ValueError("invalid campaign id")
        # PRIVATE by contract, not by convention. pywebview's exporter
        # (webview.util.inject_pywebview -> get_functions) recurses into any
        # PUBLIC attribute that is a non-callable object with a __module__, and
        # publishes its methods to JavaScript as "<attr>.<method>". With these
        # two attributes public, 595 unintended engine/projection methods were
        # reachable from the webview, including get_internal_state_block.
        # The leading underscore is what stops that walk.
        self._engine = WorldEngine(db_path)
        self._configured_campaign_id = campaign_id
        self._projection = DesktopProjectionKernel(self._engine, campaign_id, character_id)
        self._projection_lock = threading.RLock()
        self._campaign_lock = threading.Lock()
        self._slot_lifecycle_seen = False
        self._endpoint_lock = threading.Lock()
        self._gpt_setup_lock = threading.Lock()
        self._authoring_lock = threading.Lock()
        self._endpoint_override: dict[str, Any] | None = None
        self._endpoint_receipt_override: dict[str, Any] | None = None

    def _campaign_id(self) -> str:
        with self._projection_lock:
            if self._projection is not None:
                return self._projection.campaign_id
            try:
                slot = self._engine.get_active_save_slot()
            except Exception:
                slot = None
            if isinstance(slot, Mapping):
                candidate = str(slot.get("campaign_id") or "")
                if _ID_RE.fullmatch(candidate):
                    return candidate
            return self._configured_campaign_id

    @staticmethod
    def _safe_slot(value: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """Project one save slot into the finite, player-safe bridge shape."""
        if not isinstance(value, Mapping):
            return None
        slot_id = str(value.get("slot_id") or "")
        campaign_id = str(value.get("campaign_id") or "")
        if not _ID_RE.fullmatch(slot_id) or not _ID_RE.fullmatch(campaign_id):
            return None
        status = str(value.get("status") or "active")
        if status not in {"active", "archived"}:
            status = "active"
        display_name = str(value.get("display_name") or "Untitled campaign").strip()[:120]
        character = value.get("active_character")
        safe_character = None
        if isinstance(character, Mapping):
            character_id = str(character.get("id") or "")
            if _ID_RE.fullmatch(character_id):
                level = character.get("level")
                safe_character = {
                    "id": character_id,
                    "name": str(character.get("name") or "Adventurer").strip()[:120],
                    "level": max(1, min(100, int(level)))
                    if isinstance(level, int) and not isinstance(level, bool)
                    else 1,
                    "status": str(character.get("status") or "active")[:40],
                    "location": str(character.get("location") or "")[:100] or None,
                }

        def bounded_time(key: str) -> str | None:
            raw = value.get(key)
            return None if raw is None else str(raw)[:64]

        return {
            "slot_version": str(value.get("slot_version") or "WESAVE-1.0")[:32],
            "slot_id": slot_id,
            "campaign_id": campaign_id,
            "display_name": display_name or "Untitled campaign",
            "status": status,
            "started": bool(value.get("started", False)),
            "selected": bool(value.get("selected", False)),
            "world_time": bounded_time("world_time"),
            "revision": max(0, int(value.get("revision", 0)))
            if isinstance(value.get("revision", 0), int)
            and not isinstance(value.get("revision", 0), bool)
            else 0,
            "created_at": bounded_time("created_at"),
            "updated_at": bounded_time("updated_at"),
            "last_played_at": bounded_time("last_played_at"),
            "active_character": safe_character,
        }

    def _active_slot(self) -> dict[str, Any] | None:
        try:
            slot = self._engine.get_active_save_slot()
        except Exception:
            return None
        safe = self._safe_slot(slot)
        if safe is not None:
            self._slot_lifecycle_seen = True
        return safe

    def _sync_projection(self) -> dict[str, Any] | None:
        """Follow the selected save without retaining a stale campaign kernel."""
        slot = self._active_slot()
        with self._projection_lock:
            if slot is not None:
                if not slot["started"]:
                    self._projection = None
                    return slot
                character = slot.get("active_character")
                character_id = character.get("id") if isinstance(character, Mapping) else None
                if (
                    self._projection is None
                    or self._projection.campaign_id != slot["campaign_id"]
                    or (character_id and self._projection.character_id != character_id)
                ):
                    self._projection = DesktopProjectionKernel(
                        self._engine, slot["campaign_id"], character_id
                    )
                return slot
            if self._slot_lifecycle_seen:
                self._projection = None
                return None
            try:
                self._engine.get_campaign(self._configured_campaign_id)
            except Exception:
                self._projection = None
                return None
            if self._projection is None:
                self._projection = DesktopProjectionKernel(
                    self._engine, self._configured_campaign_id, None
                )
            return None

    def _snapshot_projection(self) -> dict[str, Any]:
        self._sync_projection()
        with self._projection_lock:
            if self._projection is None:
                raise LookupError("no active started campaign")
            return self._projection.snapshot()

    def _select_projected_character(self, character_id: str) -> dict[str, str]:
        with self._projection_lock:
            if self._projection is None:
                raise LookupError("no active started campaign")
            return self._projection.select_character(character_id)

    def _current_endpoint(self) -> dict[str, Any]:
        with self._endpoint_lock:
            return dict(self._endpoint_override or _endpoint_state())

    def _current_endpoint_receipt(self) -> dict[str, Any]:
        with self._endpoint_lock:
            receipt = dict(self._endpoint_receipt_override or {})
            current = _endpoint_receipt()
            for key in (
                "provider", "public_url", "permanent", "stable_hostname",
                "requires_account", "action_reimport_required",
            ):
                if key in current:
                    receipt[key] = current[key]
            return receipt or current

    def _refresh_action_schema(self) -> tuple[str, str] | None:
        """Regenerate and validate the exact current schema before exposing it."""
        try:
            from world_engine_permanent_endpoint import (
                ACTION_SCHEMA_DIGEST_FIELD,
                VERSION,
                action_schema_sha256,
                action_schema_supports_bootstrap,
                endpoint_operation_lock,
                write_permanent_schema,
            )

            data = persistent_data_dir()
            with endpoint_operation_lock(data):
                receipt = self._current_endpoint_receipt()
                public_url = _trusted_public_url(receipt.get("public_url"))
                if public_url is None:
                    return None
                write_permanent_schema(ROOT, public_url, data=data)
            value = _bounded_text(data / "openapi_actions_PERMANENT.json")
            schema = json.loads(value) if value is not None else None
            if not isinstance(schema, dict) or not action_schema_supports_bootstrap(schema):
                return None
            if str(schema.get("info", {}).get("version") or "") != VERSION:
                return None
            digest = action_schema_sha256(schema)
            if schema.get(ACTION_SCHEMA_DIGEST_FIELD) != digest:
                return None
            return value, digest
        except (OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError):
            return None

    def _endpoint_receipt_unlocked(self) -> dict[str, Any]:
        return dict(self._endpoint_receipt_override or _endpoint_receipt())

    def bootstrap(self) -> dict[str, Any]:
        with self._gpt_setup_lock:
            has_gpt_entry_url = _load_gpt_entry_url() is not None
        schema_ready = self._refresh_action_schema() is not None
        action_reimport_required = bool(
            self._current_endpoint_receipt().get("action_reimport_required", False)
        ) or bool(has_gpt_entry_url and not schema_ready)
        return {
            "ok": True,
            "desktop_version": DESKTOP_PROJECTION_VERSION,
            "campaign_id": self._campaign_id(),
            "operator_authoring": True,
            "pbem_policy": {
                "enabled": pbem_policy_enabled(persistent_data_dir()),
                "default": False,
                "restart_required": False,
            },
            "has_gpt_entry_url": has_gpt_entry_url,
            "gpt_setup_complete": has_gpt_entry_url and not action_reimport_required,
            "action_reimport_required": action_reimport_required,
            "generation_defaults": {
                "seed": "my-world",
                "namespace": "bootstrap",
                "mode": "bootstrap",
                "config": {
                    "location_count": 6,
                    "faction_count": 3,
                    "npcs_per_faction": 2,
                    "resource_count": 6,
                    "quest_count": 2,
                },
            },
            "active_save_slot": self._active_slot(),
        }

    def set_pbem_policy(self, enabled: bool) -> dict[str, Any]:
        """Set the local compatibility policy; the public boundary stays on."""

        if type(enabled) is not bool:
            return _error("INVALID_PBEM_POLICY_SETTING", "PBEM policy must be on or off.")
        try:
            save_pbem_policy_preference(persistent_data_dir(), enabled)
        except (OSError, TypeError, ValueError):
            return _error("PBEM_POLICY_SETTING_FAILED", "The PBEM policy setting could not be saved.")
        return {
            "ok": True,
            "enabled": pbem_policy_enabled(persistent_data_dir()),
            "restart_required": False,
            "message": (
                "PBEM compatibility policy enabled."
                if enabled
                else "PBEM compatibility policy disabled; normal game rules remain active."
            ),
        }

    def snapshot(self) -> dict[str, Any]:
        active_slot = self._active_slot()
        self._sync_projection()
        with self._projection_lock:
            has_projection = self._projection is not None
        try:
            if not has_projection:
                raise LookupError("no active started campaign")
            value = self._snapshot_projection()
            active_slot = self._active_slot()
            engine_state = "READY"
        except Exception:
            value = {
                "schema": DESKTOP_PROJECTION_VERSION,
                "campaign_id": self._campaign_id(),
                "campaign": None,
                "mode": "NEW_GAME" if not has_projection else "DISCONNECTED",
                "presentation": {"narration": "", "choices": []},
                "player": None,
                "location": None,
                "world_map": {"locations": [], "links": [], "current_location_id": None},
                "combat": None,
                "quests": [],
                "inventory": [],
                "known_npcs": [],
                "known_factions": [],
                "known_relationships": [],
                "journal": {"quests": [], "accepted_presentation_id": None},
                "investigation": {
                    "leads": [],
                    "note": "Create or select a game to begin."
                    if not has_projection
                    else "Local campaign is not ready.",
                },
            }
            engine_state = "READY" if not has_projection else "OFFLINE"
        value["save_slot"] = active_slot
        endpoint = self._current_endpoint()
        value["states"] = {
            "engine": engine_state,
            "desktop": "READY",
            "gpt_link": endpoint.get("status", "NOT_CONFIGURED"),
        }
        value["connection"] = endpoint
        return value

    def campaigns(self, action: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Finite local save-menu bridge: no delete, reset, SQL, or dispatch."""
        if not isinstance(action, str) or action not in _CAMPAIGN_ACTIONS:
            return _error("CAMPAIGN_ACTION_NOT_ALLOWED", "That campaign action is not available.")
        if payload is None:
            payload = {}
        if not isinstance(payload, Mapping):
            return _error("INVALID_CAMPAIGN_INPUT", "Campaign input must be an object.")
        supplied = dict(payload)
        allowed = {
            "list": {"include_archived"},
            "create": {"display_name", "request_id"},
            "select": {"slot_id"},
            "archive": {"slot_id"},
            "restore": {"slot_id"},
        }[action]
        if set(supplied) - allowed:
            return _error("INVALID_CAMPAIGN_INPUT", "Campaign input contains unsupported fields.")
        try:
            if len(json.dumps(supplied, ensure_ascii=False).encode("utf-8")) > 2_048:
                raise ValueError("payload too large")
        except (TypeError, ValueError):
            return _error("INVALID_CAMPAIGN_INPUT", "Campaign input is invalid.")
        if not self._campaign_lock.acquire(blocking=False):
            return _error("CAMPAIGN_BUSY", "Another campaign operation is still running.")
        try:
            if action == "list":
                include_archived = supplied.get("include_archived", False)
                if not isinstance(include_archived, bool):
                    return _error("INVALID_CAMPAIGN_INPUT", "Archive visibility must be true or false.")
                result = self._engine.list_save_slots(include_archived=include_archived, limit=50)
                slots = [
                    projected for projected in (
                        self._safe_slot(slot) for slot in result.get("slots", [])
                    ) if projected is not None
                ]
                return {
                    "ok": True,
                    "action": action,
                    "active_slot_id": str(result.get("active_slot_id") or "")[:100] or None,
                    "slots": slots,
                    "count": len(slots),
                    "truncated": bool(result.get("truncated", False)),
                }

            if action == "create":
                name = supplied.get("display_name")
                if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
                    return _error("INVALID_CAMPAIGN_NAME", "Enter a campaign name from 1 to 120 characters.")
                request_id = supplied.get("request_id")
                if request_id is not None and (
                    not isinstance(request_id, str) or not _ID_RE.fullmatch(request_id)
                ):
                    return _error("INVALID_CAMPAIGN_INPUT", "The New Game request is invalid.")
                result = self._engine.create_save_slot(
                    name.strip(),
                    activate=True,
                    idempotency_key=f"companion:{request_id}" if request_id else None,
                )
            else:
                slot_id = supplied.get("slot_id")
                if not isinstance(slot_id, str) or not _ID_RE.fullmatch(slot_id):
                    return _error("INVALID_SAVE_SLOT", "That save slot is not available.")
                if action == "select":
                    result = self._engine.select_save_slot(slot_id)
                else:
                    result = self._engine.set_save_slot_archived(
                        slot_id, archived=action == "archive"
                    )
            self._slot_lifecycle_seen = True
            slot = self._safe_slot(result)
            self._sync_projection()
            if slot is None:
                return _error("CAMPAIGN_OPERATION_FAILED", "The campaign operation did not complete.")
            return {"ok": True, "action": action, "slot": slot}
        except Exception:
            return _error("CAMPAIGN_OPERATION_FAILED", "The campaign operation did not complete.")
        finally:
            self._campaign_lock.release()

    def select_character(self, character_id: str) -> dict[str, Any]:
        try:
            return {"ok": True, **self._select_projected_character(str(character_id))}
        except Exception:
            return _error("INVALID_CHARACTER", "That character is not available.")

    def open_external(self, target: str) -> dict[str, Any]:
        if not isinstance(target, str) or target not in _EXTERNAL_TARGETS:
            return _error("TARGET_NOT_ALLOWED", "That external target is not allowed.")
        try:
            if target == "ngrok_dashboard":
                from world_engine_startup import AUTHTOKEN_URL

                url = AUTHTOKEN_URL
                opened_message = "Opened the official ngrok dashboard."
            elif target == "gpt_builder":
                url = _GPT_BUILDER_URL
                opened_message = "Opened the GPT Builder."
            else:
                with self._gpt_setup_lock:
                    url = _load_gpt_entry_url()
                if url is None:
                    return _error("GPT_ENTRY_NOT_CONFIGURED", "Save a valid GPT play URL first.")
                opened_message = "Opened the saved GPT."

            opened = bool(webbrowser.open(url, new=2))
            return {
                "ok": opened,
                "message": opened_message if opened else "Could not open the browser.",
            }
        except Exception:
            return _error("OPEN_FAILED", "Could not open the requested setup page.")

    def save_gpt_entry_url(self, url: str) -> dict[str, Any]:
        """Persist one validated GPT play URL without returning it to JavaScript."""
        trusted = _trusted_gpt_entry_url(url)
        if trusted is None:
            return _error("INVALID_GPT_ENTRY_URL", "Enter a valid ChatGPT GPT play URL.")
        try:
            with self._gpt_setup_lock:
                _write_gpt_entry_url(trusted)
        except (OSError, ValueError):
            return _error("GPT_SETUP_SAVE_FAILED", "The GPT play URL could not be saved.")
        action_reimport_required = bool(
            self._current_endpoint_receipt().get("action_reimport_required", False)
        )
        return {
            "ok": True,
            "has_gpt_entry_url": True,
            "gpt_setup_complete": not action_reimport_required,
            "action_reimport_required": action_reimport_required,
            "message": "GPT play URL saved.",
        }

    def connection_setup(self, action: str) -> dict[str, Any]:
        """Perform an explicit, finite GPT setup action from Settings.

        The user gesture may copy one fixed setup artifact. Values, including
        the World Engine Bearer key, are loaded server-side and written only to
        the native clipboard; no copied value is returned to JavaScript.
        """
        if not isinstance(action, str) or action not in _CONNECTION_SETUP_ACTIONS:
            return _error("CONNECTION_ACTION_NOT_ALLOWED", "That connection action is not available.")
        receipt = self._current_endpoint_receipt()
        public = _safe_endpoint_result(receipt)
        if action == "diagnose":
            return {
                "ok": public["status"] == "READY",
                "action": action,
                **public,
                "message": "Connection status checked.",
            }

        limit = 1_000_000
        if action == "copy_public_url":
            value = _trusted_public_url(receipt.get("public_url"))
            limit = 2_048
            if value is None:
                return {
                    "ok": False,
                    "action": action,
                    **public,
                    "message": "The public URL is not ready.",
                }
        elif action == "copy_action_schema":
            refreshed = self._refresh_action_schema()
            if refreshed is None:
                return {
                    "ok": False,
                    "action": action,
                    **public,
                    "message": "The current bootstrap-capable Action schema is not ready.",
                }
            value, _digest = refreshed
            receipt = self._current_endpoint_receipt()
            public = _safe_endpoint_result(receipt)
        elif action == "copy_world_engine_key":
            try:
                from world_engine_permanent_endpoint import load_launcher_api_key

                value = load_launcher_api_key(persistent_data_dir())
            except Exception:
                value = None
            limit = 512
            if not isinstance(value, str) or not value or len(value) > limit:
                return {
                    "ok": False,
                    "action": action,
                    **public,
                    "message": "The World Engine key is not ready.",
                }
        else:
            value = _bounded_text(ROOT / _GPT_INSTRUCTIONS_FILE, limit=16_000)
            limit = 16_000
            if value is None or not value or len(value.encode("utf-8")) > limit:
                return {
                    "ok": False,
                    "action": action,
                    **public,
                    "message": "The GPT instructions are not ready.",
                }

        copied = _clipboard_write_bounded(value, limit=limit)
        return {
            "ok": copied,
            "action": action,
            **public,
            "message": "Setup material copied." if copied else "Copy was unavailable.",
        }

    def configure_ngrok(self, token: str) -> dict[str, Any]:
        if not isinstance(token, str) or len(token) > 512:
            return _error("INVALID_TOKEN", "The ngrok token format is invalid.")
        if not self._endpoint_lock.acquire(blocking=False):
            return _error("ENDPOINT_BUSY", "Another endpoint operation is still running.")
        try:
            return self._configure_ngrok_unlocked(token)
        finally:
            self._endpoint_lock.release()

    def _configure_ngrok_unlocked(self, token: str) -> dict[str, Any]:
        if not isinstance(token, str) or len(token) > 512:
            return _error("INVALID_TOKEN", "The ngrok token format is invalid.")
        try:
            from world_engine_startup import (
                EndpointStatus,
                configure_ngrok_token_once,
                ensure_launcher_config,
                switch_to_ngrok_endpoint_outcome,
            )

            configured = configure_ngrok_token_once(token)
            if configured.get("status") != EndpointStatus.READY.value:
                current = _safe_endpoint_result(_endpoint_receipt())
                requested_code = str(configured.get("error_code") or "")
                current["error_code"] = (
                    requested_code if requested_code in _CONNECTION_ERROR_CODES else "NGROK_AUTH_INVALID"
                )
                self._endpoint_override = current
                return {"ok": False, **current}
            data = persistent_data_dir()
            api_key, _created = ensure_launcher_config(data)
            outcome = switch_to_ngrok_endpoint_outcome(
                ROOT,
                data,
                api_key,
                allow_download=True,
            )
            switched = outcome.get(
                "status"
            ) == EndpointStatus.READY.value and outcome.get("provider") == "ngrok_user"
            safe_outcome = _safe_endpoint_result(outcome)
            self._endpoint_override = safe_outcome
            self._endpoint_receipt_override = dict(outcome)
            return {
                "ok": switched,
                **safe_outcome,
                "token_fingerprint": _safe_fingerprint(configured.get("token_fingerprint")),
            }
        except Exception:
            return _error(
                "NGROK_SETUP_FAILED",
                "ngrok setup did not complete; local World Engine remains available.",
            )

    def retry_endpoint(self) -> dict[str, Any]:
        if not self._endpoint_lock.acquire(blocking=False):
            return _error("ENDPOINT_BUSY", "Another endpoint operation is still running.")
        try:
            return self._retry_endpoint_unlocked()
        finally:
            self._endpoint_lock.release()

    def _retry_endpoint_unlocked(self) -> dict[str, Any]:
        try:
            from world_engine_startup import (
                EndpointStatus,
                ensure_endpoint_outcome,
                ensure_launcher_config,
            )

            data = persistent_data_dir()
            api_key, _created = ensure_launcher_config(data)
            outcome = ensure_endpoint_outcome(
                ROOT,
                data,
                api_key,
                interactive=False,
                allow_download=True,
                status=lambda _message: None,
            )
            safe_outcome = _safe_endpoint_result(outcome)
            self._endpoint_override = safe_outcome
            self._endpoint_receipt_override = dict(outcome)
            return {"ok": outcome.get("status") == EndpointStatus.READY.value, **safe_outcome}
        except Exception:
            return _error("ENDPOINT_RETRY_FAILED", "The GPT link is still unavailable; local play is unaffected.")

    def acknowledge_action_reimport(self) -> dict[str, Any]:
        if not self._endpoint_lock.acquire(blocking=False):
            return _error("ENDPOINT_BUSY", "Another endpoint operation is still running.")
        try:
            from world_engine_permanent_endpoint import acknowledge_action_reimport
            acknowledge_action_reimport(data=persistent_data_dir())
            receipt = _endpoint_receipt()
            current = _safe_endpoint_result(receipt)
            self._endpoint_override = current
            self._endpoint_receipt_override = receipt
            return {"ok": True, **current}
        except Exception:
            return _error("ACKNOWLEDGE_FAILED", "The schema reminder could not be acknowledged.")
        finally:
            self._endpoint_lock.release()

    @staticmethod
    def _closed_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
        supplied = dict(spec)
        unknown = sorted(set(supplied) - _SPEC_KEYS)
        if unknown:
            raise ValueError(f"unknown generation fields: {', '.join(unknown)}")
        encoded = json.dumps(supplied, separators=(",", ":"), ensure_ascii=False)
        if len(encoded.encode("utf-8")) > 16_000:
            raise ValueError("generation request is too large")
        return supplied

    def authoring(self, action: str, batch_id: str, spec: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if action not in _AUTHOR_ACTIONS:
            return _error("ACTION_NOT_ALLOWED", "Unknown authoring action.")
        if not isinstance(batch_id, str) or not _ID_RE.fullmatch(batch_id):
            return _error("INVALID_BATCH", "Batch IDs use 1-100 letters, digits, dot, colon, dash, or underscore.")
        if not isinstance(spec, Mapping):
            return _error("INVALID_SPEC", "Generation settings must be an object.")
        if not self._authoring_lock.acquire(blocking=False):
            return _error("AUTHORING_BUSY", "Another authoring stage is still running.")
        try:
            closed = self._closed_spec(spec)
            campaign_id = self._campaign_id()
            if action == "stage":
                seed = closed.get("seed", "my-world")
                namespace = str(closed.get("namespace") or "bootstrap")
                mode = str(closed.get("mode") or "bootstrap")
                config = closed.get("config") or {}
                if not isinstance(config, dict):
                    raise ValueError("config must be an object")
                revision = self._engine.get_campaign(campaign_id)["revision"]
                result = self._engine.stage_generated_world(
                    campaign_id,
                    batch_id,
                    seed,
                    config,
                    namespace=namespace,
                    mode=mode,
                    expected_revision=int(revision),
                )
                manifest = result["generation"]["manifest"]
                batch = result["batch"]
                raw_counts = manifest.get("counts") if isinstance(manifest, Mapping) else {}
                return {
                    "ok": True,
                    "action": action,
                    "batch_id": batch_id,
                    "status": _safe_authoring_status(batch.get("status"), "staged"),
                    "replayed": bool(batch.get("replayed", False)),
                    "manifest": {"counts": _safe_counts(raw_counts)},
                }
            if action == "validate":
                result = self._engine.author_validate(campaign_id, batch_id)
                valid = bool(result.get("valid"))
                return {
                    "ok": valid,
                    "action": action,
                    "batch_id": batch_id,
                    "status": "validated" if valid else "rejected",
                    "valid": valid,
                }
            if action == "dry_run":
                days = int(closed.get("days", 30))
                if not 1 <= days <= 365:
                    raise ValueError("dry-run days must be 1..365")
                result = self._engine.author_dry_run(campaign_id, batch_id, days=days)
                passed = bool(result.get("passed"))
                return {
                    "ok": passed,
                    "action": action,
                    "batch_id": batch_id,
                    "status": "dry_run_passed" if passed else "dry_run_failed",
                    "passed": passed,
                    "days": days,
                }
            result = self._engine.author_promote(campaign_id, batch_id)
            return {
                "ok": result.get("status") == "promoted",
                "action": action,
                "batch_id": batch_id,
                "status": _safe_authoring_status(result.get("status"), "rejected"),
            }
        except (KeyError, TypeError, ValueError):
            return _error("AUTHORING_REJECTED", "Authoring input or staged state was rejected.")
        except Exception:
            return _error("AUTHORING_FAILED", "Authoring did not complete; no success is claimed.")
        finally:
            self._authoring_lock.release()


class AssetHandler(BaseHTTPRequestHandler):
    server_version = "WorldEngineCompanion/5.7.0"

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        asset = _ASSETS.get(route)
        if asset is None:
            self.send_error(404)
            return
        name, content_type = asset
        path = ASSET_ROOT / name
        try:
            body = path.read_bytes()
        except OSError:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", _CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *args: Any) -> None:
        return


def main() -> int:
    parser = argparse.ArgumentParser(description="World Engine 5.7.0 standalone desktop companion")
    parser.add_argument("--campaign", default=os.environ.get("WORLD_ENGINE_CAMPAIGN", "default"))
    parser.add_argument("--character", default=os.environ.get("WORLD_ENGINE_CHARACTER"))
    args = parser.parse_args()
    db_path = Path(os.environ.get("WORLD_ENGINE_DB", str(DEFAULT_DB)))
    if not ASSET_ROOT.is_dir():
        raise SystemExit("Companion UI assets are missing.")

    data = persistent_data_dir()
    from world_engine_startup import (
        claim_companion_instance,
        release_companion_instance,
    )
    claim = claim_companion_instance(
        data,
        entrypoint=Path(__file__),
        executable=Path(sys.executable),
    )
    if claim is None:
        return 0
    server: ThreadingHTTPServer | None = None
    try:
        try:
            import webview
        except ImportError as exc:
            raise SystemExit("Install requirements-companion.txt (pywebview) first.") from exc
        api = CompanionApi(db_path, args.campaign, args.character)
        server = ThreadingHTTPServer(("127.0.0.1", 0), AssetHandler)
        host, port = server.server_address[:2]
        thread = threading.Thread(target=server.serve_forever, name="world-engine-ui-assets", daemon=True)
        thread.start()
        storage = data / "companion_webview"
        storage.mkdir(parents=True, exist_ok=True)
        webview.create_window(
            "World Engine Companion",
            f"http://{host}:{port}/",
            js_api=api,
            width=1320,
            height=840,
            min_size=(760, 560),
            background_color="#0a0d12",
        )
        webview.start(
            gui="edgechromium" if os.name == "nt" else None,
            debug=False,
            private_mode=False,
            storage_path=str(storage),
        )
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        release_companion_instance(claim)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
