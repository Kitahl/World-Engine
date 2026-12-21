"""World Engine 5.3.2 — static companion UI gates.

The companion renders inside WebView2 with ``connect-src 'none'``. These tests
guard the properties that make that boundary real: no executable DOM sinks, no
browser networking, no remote assets, no credential surfaces, and a renderer
that refuses a projection schema it does not understand.

They read the shipped assets as text on purpose. A rule that is only honoured
by convention is not a boundary; this is what makes a regression fail loudly.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from world_engine.desktop import SUPPORTED_PROJECTION_VERSIONS  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "companion_ui"
HTML = (UI / "index.html").read_text(encoding="utf-8")
CSS = (UI / "app.css").read_text(encoding="utf-8")
JS = (UI / "app.js").read_text(encoding="utf-8")


class ExecutableSinkTests(unittest.TestCase):
    def test_no_html_injection_sinks(self) -> None:
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "srcdoc"):
            self.assertNotIn(sink, JS, f"{sink} must not appear in the companion renderer")

    def test_no_dynamic_code_evaluation(self) -> None:
        self.assertNotIn("eval(", JS)
        self.assertFalse(re.search(r"\bnew\s+Function\s*\(", JS))

    def test_no_string_valued_timers(self) -> None:
        """A string first argument to a timer is an eval in disguise."""
        self.assertFalse(re.search(r"set(?:Timeout|Interval)\s*\(\s*[\"']", JS))

    def test_projected_text_goes_through_textcontent(self) -> None:
        self.assertIn("textContent", JS)


class NetworkBoundaryTests(unittest.TestCase):
    def test_no_browser_networking(self) -> None:
        for api in ("fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "navigator.sendBeacon"):
            self.assertNotIn(api, JS, f"{api} would breach connect-src 'none'")

    def test_only_svg_namespace_urls_appear(self) -> None:
        """Any absolute URL left in the renderer must be a namespace, not a host."""
        for match in re.findall(r"https?://[^\"')\s]+", JS):
            self.assertIn("www.w3.org", match, f"unexpected remote URL in renderer: {match}")

    def test_html_loads_no_remote_assets(self) -> None:
        for match in re.findall(r"(?:src|href)\s*=\s*[\"']([^\"']+)[\"']", HTML):
            self.assertFalse(
                match.startswith("http://") or match.startswith("https://") or match.startswith("//"),
                f"remote asset referenced from the companion shell: {match}",
            )

    def test_css_loads_no_remote_assets(self) -> None:
        for match in re.findall(r"url\(([^)]+)\)", CSS):
            cleaned = match.strip("'\" ")
            self.assertFalse(
                cleaned.startswith("http://") or cleaned.startswith("https://") or cleaned.startswith("//"),
                f"remote asset referenced from the companion stylesheet: {cleaned}",
            )

    def test_no_browser_connection_flow(self) -> None:
        """The webview may collect only the nonsecret saved-GPT entry URL."""
        for control in re.findall(r"<input\b[^>]*>", HTML, re.IGNORECASE):
            lowered = control.lower()
            for banned in ("api_key", "api-key", "apikey", "bearer", "base_url",
                           "base-url", "baseurl", "server_url", "endpoint_url"):
                self.assertNotIn(banned, lowered, f"connection-credential input present: {control}")

    def test_only_saved_gpt_entry_uses_a_url_input(self) -> None:
        url_controls = [control for control in re.findall(r"<input\b[^>]*>", HTML, re.IGNORECASE)
                        if 'type="url"' in control.lower()]
        self.assertEqual(1, len(url_controls))
        self.assertIn('id="gpt-entry-url"', url_controls[0])

    def test_no_web_storage_of_credentials(self) -> None:
        for store in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
            self.assertNotIn(store, JS, f"{store} must not hold companion state")


class ProjectionGuardTests(unittest.TestCase):
    def test_renderer_pins_the_supported_schema(self) -> None:
        for version in SUPPORTED_PROJECTION_VERSIONS:
            self.assertIn(version, JS, "renderer must declare the schema it accepts")

    def test_renderer_refuses_unknown_schema(self) -> None:
        self.assertIn("SUPPORTED_SCHEMAS", JS)
        self.assertIn("indexOf(schema)", JS)

    def test_renderer_guards_stale_snapshots(self) -> None:
        for marker in ("requestGeneration", "appliedGeneration", "appliedSequence", "projection_sequence"):
            self.assertIn(marker, JS, f"ordering guard missing: {marker}")

    def test_renderer_prevents_overlapping_polls(self) -> None:
        self.assertIn("refreshInFlight", JS)
        self.assertIn("refreshQueued", JS)

    def test_scene_art_is_local_and_deterministic(self) -> None:
        self.assertIn("mulberry32", JS, "procedural art must use the seeded generator")
        self.assertIn("terrain_seed", JS, "scene art must derive from the projected seed")
        self.assertNotIn("image_ref", JS, "the companion must not dereference stored image references")
        self.assertNotIn("new Image(", JS, "the companion must not load external images")

    def test_renderer_parses_in_a_real_javascript_runtime(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is not installed for JavaScript syntax verification")
        result = subprocess.run([node, "--check", str(UI / "app.js")], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_snapshot_ordering_gate_executes_and_never_rewinds_sequence(self) -> None:
        """Run the shipped gate itself, not a reimplementation of its rule."""
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is not installed for JavaScript behavior verification")
        harness = r'''
const fs = require("fs");
const source = fs.readFileSync(process.argv[1], "utf8");
const signature = "function applySnapshot(data, generation)";
const start = source.indexOf(signature);
if (start < 0) { throw new Error("snapshot gate not found"); }
const body = source.indexOf("{", start);
let depth = 0;
let end = -1;
for (let index = body; index < source.length; index += 1) {
  if (source[index] === "{") { depth += 1; }
  if (source[index] === "}") { depth -= 1; if (depth === 0) { end = index + 1; break; } }
}
if (end < 0) { throw new Error("snapshot gate is not balanced"); }
let appliedGeneration = -1;
let appliedSequence = -1;
const SUPPORTED_SCHEMAS = ["WE-DESKTOP-5.1.0"];
const renders = [];
function safeObject(value) { return value && typeof value === "object" && !Array.isArray(value) ? value : {}; }
function showNotice() {}
function render(value) { renders.push(value.projection_sequence); }
eval(source.slice(start, end));
function send(sequence, generation) {
  applySnapshot({ schema: "WE-DESKTOP-5.1.0", projection_sequence: sequence }, generation);
}
send(0, 1);   // initial zero is valid
send(0, 2);   // same revision may carry a newer endpoint state
send(9, 3);   // newer authoritative state is valid
send(9, 4);   // same revision remains valid for a newer request
send(8, 5);   // rewind must be rejected even for the latest request
send(10, 6);  // strict advance is valid
if (JSON.stringify(renders) !== JSON.stringify([0, 0, 9, 9, 10])) {
  throw new Error("unexpected render sequence: " + JSON.stringify(renders));
}
if (appliedSequence !== 10 || appliedGeneration !== 6) {
  throw new Error("gate state was not monotonic");
}
'''
        result = subprocess.run([node, "-e", harness, str(UI / "app.js")], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_map_is_local_interactive_and_keyboard_selectable(self) -> None:
        for marker in ("mapView", "pointerdown", "wheel", "setPointerCapture", "map-location-list", "aria-pressed"):
            self.assertIn(marker, JS, f"map interaction marker missing: {marker}")
        self.assertNotIn("select_location(", JS, "map selection must not invoke a world-changing bridge method")

    def test_chronicle_only_reads_allowlisted_presentation_fields(self) -> None:
        chronicle = JS[JS.index('sectionTitle("Chronicle")'):JS.index('sectionTitle("Available world actions")')]
        for field in ("entry.id", "entry.title", "entry.narration", "entry.accepted_at", "entry.world_time"):
            self.assertIn(field, chronicle)
        for forbidden in ("private", "secret", "memory", "raw_event"):
            self.assertNotIn("entry." + forbidden, chronicle)


class AccessibilityTests(unittest.TestCase):
    def test_icon_only_controls_have_accessible_names(self) -> None:
        for match in re.findall(r"<button\b[^>]*>", HTML):
            if 'class="icon-button' in match or 'class="rail-toggle' in match:
                self.assertIn("aria-label", match, f"icon-only control without a name: {match}")

    def test_reduced_motion_is_honoured(self) -> None:
        self.assertIn("prefers-reduced-motion", CSS)

    def test_small_label_colour_meets_contrast(self) -> None:
        """--muted carries every small label; it must clear WCAG AA on --bg.

        Computed rather than asserted from a comment: a recorded ratio is the
        author's intention, not a measurement.
        """
        def channel(value: int) -> float:
            srgb = value / 255
            return srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4

        def luminance(hex_colour: str) -> float:
            hex_colour = hex_colour.lstrip("#")
            r, g, b = (int(hex_colour[i:i + 2], 16) for i in (0, 2, 4))
            return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)

        # Take the LAST definition of each token: the 5.1.0 layer is appended.
        muted = re.findall(r"--muted:\s*(#[0-9a-fA-F]{6})", CSS)[-1]
        background = re.findall(r"--bg:\s*(#[0-9a-fA-F]{6})", CSS)[-1]
        light, dark = sorted((luminance(muted), luminance(background)), reverse=True)
        ratio = (light + 0.05) / (dark + 0.05)
        self.assertGreaterEqual(round(ratio, 2), 4.5, f"--muted on --bg is {ratio:.2f}:1, below WCAG AA")

    def test_stage_is_reachable_and_labelled(self) -> None:
        self.assertIn('class="skip-link"', HTML)
        self.assertIn('id="stage"', HTML)

    def test_chatgpt_setup_is_labelled_scrollable_and_focus_managed(self) -> None:
        setup = HTML[HTML.index('<dialog id="gpt-setup-dialog"'):HTML.index('<dialog id="forge-dialog"')]
        self.assertIn('aria-labelledby="gpt-setup-title"', setup)
        self.assertIn('aria-describedby="gpt-setup-description"', setup)
        self.assertIn('aria-live="polite"', setup)
        self.assertIn('aria-label="Close ChatGPT setup"', setup)
        self.assertIn('byId("gpt-setup-title").focus()', JS)
        self.assertIn(".gpt-setup-body", CSS)
        self.assertIn("overflow: auto", CSS[CSS.index(".gpt-setup-body"):])
        self.assertIn("100dvh", CSS)

    def test_compact_layout_keeps_context_drawer_usable(self) -> None:
        self.assertIn('window.matchMedia("(max-width: 980px)")', JS)
        self.assertIn('setContextDrawer(!compact.matches)', JS)
        self.assertNotIn("rail-modes", HTML)
        compact_css = CSS[CSS.rfind("@media (max-width: 760px)"):]
        self.assertIn(".session-bar", compact_css)
        self.assertIn(".gate-track", compact_css)


class ShellIdentityTests(unittest.TestCase):
    def test_release_identity_is_updated(self) -> None:
        self.assertIn("World Engine 5.7.0 Companion", HTML)
        self.assertIn("WE-DESKTOP-5.1.0", HTML)
        self.assertNotIn("World Engine 5.0.1 Companion", HTML)

    def test_reimport_warning_is_visible_outside_dialog_and_actionable(self) -> None:
        self.assertIn('id="reimport-banner"', HTML)
        self.assertIn('id="open-reimport-setup"', HTML)
        self.assertIn('byId("reimport-banner").hidden = !reimportRequired', JS)
        self.assertIn('openOverlay("gpt-setup-dialog"', JS)

    def test_operator_surfaces_are_unreachable_from_normal_ui(self) -> None:
        self.assertIn('id="forge-dialog"', HTML)
        self.assertNotIn('id="forge-button"', HTML)
        for control in ("ngrok-token", "configure-ngrok", "open-ngrok", "connect-button"):
            self.assertNotIn(f'id="{control}"', HTML)
        normal_shell = HTML[:HTML.index('<dialog id="forge-dialog"')]
        for clutter in ("ngrok", "tunnel", "provider"):
            self.assertNotIn(clutter, normal_shell.lower())

    def test_session_is_the_persistent_default_without_mode_navigation(self) -> None:
        self.assertIn('<h1 id="session-title">Session</h1>', HTML)
        self.assertIn('id="session-feed"', HTML)
        for obsolete in ("var MODES", "currentMode", "renderDialogue", "Companion modes", "rail-modes"):
            self.assertNotIn(obsolete, JS + HTML)
        self.assertNotIn(">Dialogue<", HTML)
        self.assertNotIn('id="combat-button"', HTML)
        self.assertNotIn(">Send<", HTML)

    def test_contextual_workspaces_are_overlays_and_combat_is_inline(self) -> None:
        for dialog in ("map-dialog", "character-dialog", "journal-dialog", "settings-dialog"):
            self.assertIn(f'<dialog id="{dialog}"', HTML)
        self.assertIn('id="combat-context"', HTML)
        self.assertIn('id="combat-content"', HTML)

    def test_context_does_not_keep_character_card_visible_and_settings_header_is_aligned(self) -> None:
        context_renderer = JS[JS.index("  function renderContext(data)"):JS.index("  function renderCharacter(data)")]
        self.assertNotIn("data.player", context_renderer)
        self.assertNotIn("player-context", context_renderer)
        settings = HTML[HTML.index('<dialog id="settings-dialog"'):HTML.index('<dialog id="gpt-setup-dialog"')]
        self.assertIn('<header class="dialog-header">', settings)

    def test_settings_is_compact_and_routes_to_chatgpt_setup(self) -> None:
        settings = HTML[HTML.index('<dialog id="settings-dialog"'):HTML.index('<dialog id="gpt-setup-dialog"')]
        for marker in ("ambience-profile", "ambience-volume", "settings-gpt-status", "settings-gpt-setup",
                       "pbem-policy-toggle", "pbem-policy-status"):
            self.assertIn(marker, settings)
        self.assertIn("not a local chat client", settings)
        self.assertIn("normal game rules", settings)
        self.assertIn("window.pywebview.api.set_pbem_policy", JS)
        self.assertNotIn("forge-button", settings)
        self.assertNotIn("ngrok", settings.lower())

    def test_connection_setup_has_only_the_finite_wizard_actions(self) -> None:
        self.assertNotIn("copy_api_key", HTML + JS)
        self.assertNotIn("window.pywebview.api.copy_text", JS)
        self.assertIn("window.pywebview.api.connection_setup(action)", JS)
        for allowed in ("copy_gpt_instructions", "copy_public_url", "copy_action_schema", "copy_world_engine_key", "diagnose"):
            self.assertIn(allowed, JS)

    def test_one_screen_chatgpt_setup_has_exact_controls_and_honest_copy(self) -> None:
        setup = HTML[HTML.index('<dialog id="gpt-setup-dialog"'):HTML.index('<dialog id="forge-dialog"')]
        for control in ("prepare-gpt-link", "open-gpt-builder", "gpt-entry-url", "gpt-setup-confirm", "save-play-chatgpt"):
            self.assertIn(f'id="{control}"', setup)
        for label in ("Play World Engine in ChatGPT", "No OpenAI API key or API billing is required",
                      "Prepare", "Try again", "Open GPT Builder", "A. Copy → paste in Instructions",
                      "Copy server URL (only if asked)", "B. Copy → paste in Action Schema", "C. Copy → paste in Bearer API Key",
                      "Save &amp; play in ChatGPT"):
            self.assertIn(label, setup + JS)
        self.assertIn("never displayed in Companion", setup)
        self.assertNotIn("API key copied", setup)
        for instruction_marker in ("list your campaigns", "resume the selected game", "bootstrap the empty save",
                                   "returned actor_id", "World Engine own canon"):
            self.assertIn(instruction_marker, setup)

    def test_primary_play_routes_by_local_completion_without_exposing_setup_material(self) -> None:
        self.assertIn('id="play-chatgpt-button"', HTML)
        self.assertIn('window.pywebview.api.save_gpt_entry_url(value)', JS)
        self.assertIn('openGptExternal("gpt_builder"', JS)
        self.assertIn('openGptExternal("gpt_play"', JS)
        self.assertIn('openOverlay("gpt-setup-dialog"', JS)
        self.assertIn("gptSetupComplete", JS)
        self.assertNotIn("connection.public_url", JS)

    def test_shipped_gpt_entry_validator_accepts_only_direct_chatgpt_gpt_links(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is not installed for GPT URL validation")
        harness = r'''
const fs=require("fs"),source=fs.readFileSync(process.argv[1],"utf8"),sig="function validGptEntry(value)";
const start=source.indexOf(sig);if(start<0)throw Error("validator missing");const body=source.indexOf("{",start);let depth=0,end=-1;
for(let i=body;i<source.length;i+=1){if(source[i]==="{")depth+=1;if(source[i]==="}"){depth-=1;if(depth===0){end=i+1;break;}}}
eval(source.slice(start,end));
for(const value of ["https://chatgpt.com/g/g-abc123","https://chatgpt.com/g/g-abc123-world-engine"]){if(!validGptEntry(value))throw Error("valid link rejected: "+value);}
for(const value of ["http://chatgpt.com/g/g-abc123","https://evil.example/g/g-abc123","https://chatgpt.com/gpts","https://chatgpt.com/g/"]){if(validGptEntry(value))throw Error("unsafe link accepted: "+value);}
'''
        result = subprocess.run([node, "-e", harness, str(UI / "app.js")], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_forge_enforces_return_driven_order_and_confirmation(self) -> None:
        for state in ("initial", "staged", "validated", "dry_run_passed", "promoted"):
            self.assertIn(state, JS)
        self.assertIn('id="promote-confirm"', HTML)
        self.assertIn('result.status === "staged"', JS)
        self.assertIn("result.valid === true", JS)
        self.assertIn("result.passed === true", JS)
        self.assertIn('result.status === "promoted"', JS)
        self.assertIn("#forge-dialog", CSS)
        self.assertIn("100dvh", CSS)

    def test_map_has_deterministic_noncanonical_terrain_below_svg(self) -> None:
        self.assertIn('node("canvas", "map-art")', JS)
        self.assertIn("drawMapTerrain", JS)
        self.assertIn("terrain_seed", JS)
        self.assertIn("Decorative cartography only", JS)
        self.assertNotIn("new Image(", JS)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
